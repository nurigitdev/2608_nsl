from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from traceback import format_exception
from typing import Any, Callable

from .audit import (
    RUNTIME_VERSION,
    AuditRecorder,
    AuditSink,
    SnapshotStore,
    value_hash,
)
from .builtins import BuiltinError, V0_1_BUILTINS
from .checkpoints import CheckpointCoordinator, CheckpointedExecution
from .core import (
    CHECK_RESULT,
    DATE,
    DATETIME,
    DECIMAL,
    ApprovalStatus,
    Completeness,
    DataClassification,
    ExecutionStatus,
    Money,
    MoneyError,
    Presence,
    PreWriteEligibility,
    TypeRef,
    ValueEnvelope,
    VerificationStatus,
    classification_allows,
    encode_value,
    highest_classification,
    value_conforms_to_type,
)
from .diagnostics import DiagnosticCode
from .data_protection import collect_sensitive_text, redact_text
from .ir import (
    ApprovalStatement,
    BinaryExpr,
    CallExpr,
    CheckStatement,
    EmitStatement,
    Expression,
    FieldExpr,
    ForeachStatement,
    LetStatement,
    LiteralExpr,
    ProjectionExpr,
    ReadExpr,
    RequiredTool,
    SkillObject,
    Statement,
    SymbolRefExpr,
    WriteExpression,
)
from .runtime_models import (
    ApprovalSummary,
    EmitRecord,
    ExecutionRequest,
    ExecutionResult,
    ImmutableBindingError,
    LimitExceeded,
    MAX_FOREACH_NESTING_DEPTH,
    ResourceUsage,
    RuntimeClock,
    RuntimeErrorInfo,
    SystemRuntimeClock,
    ValidationSummary,
    ExecutionContext,
    highest_declared_classification,
    project_declared_context,
    project_declared_inputs,
)
from .security import (
    AuthorizationError,
    ExecutionPrincipal,
    RuntimeEnvironment,
    StaticAuthorizer,
)
from .tools import (
    ToolCallRequest,
    ToolContract,
    ToolContractValidator,
    ToolExecutionError,
    ToolExecutionPort,
    ToolMeasurementSink,
    ToolRegistry,
    MeasuringToolExecutor,
    NullToolMeasurementSink,
    UnknownToolContractError,
    IncompatibleToolVersionError,
    execute_with_timeout,
)
from .validation import CheckEvaluationError, StrictRuleEvaluator
from .verification import VerificationResult
from .write_execution import WriteCommitDecision, WriteCommitted
from .write_intent import WriteIntent, WriteIntentBuilder


class RuntimeContractError(RuntimeError):
    """A controlled runtime validation error that is safe to return to callers."""


@dataclass(frozen=True, slots=True)
class ControlledExecutionPlan:
    """Top-level execution partition for one approved WRITE."""

    approval: ApprovalStatement
    write_statement: LetStatement
    prefix: tuple[Statement, ...]
    suffix: tuple[Statement, ...]

    @property
    def write_expression(self) -> WriteExpression:
        value = self.write_statement.value
        if not isinstance(value, WriteExpression):
            raise RuntimeContractError(
                "controlled execution plan WRITE statement is invalid"
            )
        return value

    @classmethod
    def from_skill(cls, skill: SkillObject) -> ControlledExecutionPlan:
        if not isinstance(skill, SkillObject):
            raise TypeError("skill must be a SkillObject")
        if (skill.ir_version, skill.language_version) != ("1.1", "0.2"):
            raise RuntimeContractError(
                "controlled execution requires NSL 0.2 and IR 1.1"
            )
        approvals = tuple(
            (index, statement)
            for index, statement in enumerate(skill.body)
            if isinstance(statement, ApprovalStatement)
        )
        writes = tuple(
            (index, statement)
            for index, statement in enumerate(skill.body)
            if isinstance(statement, LetStatement)
            and isinstance(statement.value, WriteExpression)
        )
        if len(approvals) != 1 or len(writes) != 1:
            raise RuntimeContractError(
                "controlled execution requires exactly one top-level Approval "
                "and WRITE"
            )
        approval_index, approval = approvals[0]
        write_index, write_statement = writes[0]
        write_expression = write_statement.value
        if (
            approval_index >= write_index
            or write_expression.approval_ref != approval.approval_id
        ):
            raise RuntimeContractError(
                "controlled execution Approval/WRITE binding is invalid"
            )
        return cls(
            approval=approval,
            write_statement=write_statement,
            prefix=skill.body[:approval_index],
            suffix=skill.body[write_index + 1 :],
        )


_SUPPORTED_RUNTIME_PROFILES = {
    ("1.0", "0.1"): "NSL-0.1-STRICT",
    ("1.1", "0.2"): "NSL-0.2-STRICT",
}


def _contains_write_expression(expression: Expression) -> bool:
    if isinstance(expression, WriteExpression):
        return True
    if isinstance(expression, (FieldExpr, ProjectionExpr)):
        return _contains_write_expression(expression.source)
    if isinstance(expression, CallExpr):
        return any(_contains_write_expression(item) for item in expression.arguments)
    if isinstance(expression, BinaryExpr):
        return _contains_write_expression(
            expression.left
        ) or _contains_write_expression(expression.right)
    if isinstance(expression, ReadExpr):
        return any(
            _contains_write_expression(value) for _, value in expression.arguments
        )
    if isinstance(expression, (LiteralExpr, SymbolRefExpr)):
        return False
    raise RuntimeContractError(
        f"unsupported expression in runtime preflight: {type(expression).__name__}"
    )


def _contains_controlled_operation(statements: tuple[Statement, ...]) -> bool:
    for statement in statements:
        if isinstance(statement, ApprovalStatement):
            return True
        if isinstance(statement, LetStatement):
            if _contains_write_expression(statement.value):
                return True
        elif isinstance(statement, ForeachStatement):
            if _contains_write_expression(
                statement.collection
            ) or _contains_controlled_operation(statement.body):
                return True
        elif isinstance(statement, CheckStatement):
            if _contains_write_expression(statement.condition):
                return True
        elif isinstance(statement, EmitStatement):
            if any(
                _contains_write_expression(value) for _, value in statement.fields
            ):
                return True
        else:
            raise RuntimeContractError(
                f"unsupported statement in runtime preflight: "
                f"{type(statement).__name__}"
            )
    return False


class ExpressionEvaluationError(RuntimeContractError):
    def __init__(
        self,
        node_id: str,
        detail_code: str = "EXPRESSION_EVALUATION_ERROR",
        message: str = "expression evaluation failed",
    ) -> None:
        self.node_id = node_id
        self.detail_code = detail_code
        super().__init__(f"{message} at {node_id}")


_UNEXPECTED_RUNTIME_MESSAGE = "An unexpected runtime error occurred."


@dataclass(frozen=True, slots=True)
class _ExecutionServices:
    audit: AuditRecorder | None = None
    snapshots: SnapshotStore | None = None

    def emit(
        self,
        event_type: str,
        payload: dict[str, Any],
        *args,
        **kwargs,
    ) -> None:
        if self.audit is not None:
            self.audit.emit(event_type, payload, *args, **kwargs)


class RuntimeEngine:
    def __init__(
        self,
        tool_catalog: ToolRegistry,
        authorizer: StaticAuthorizer | None = None,
        debug_mode: bool = False,
        debug_trace_sink: Callable[[str], None] | None = None,
        runtime_clock: RuntimeClock | None = None,
        environment: RuntimeEnvironment = RuntimeEnvironment.PRODUCTION,
        tool_measurement_sink: ToolMeasurementSink | None = None,
    ) -> None:
        self.tool_catalog = tool_catalog
        self.tool_validator = ToolContractValidator()
        self.authorizer = authorizer or StaticAuthorizer()
        self.debug_mode = debug_mode
        self.debug_trace_sink = debug_trace_sink
        self.check_evaluator = StrictRuleEvaluator()
        self.runtime_clock = (
            runtime_clock if runtime_clock is not None else SystemRuntimeClock()
        )
        self.tool_measurement_sink = (
            tool_measurement_sink
            if tool_measurement_sink is not None
            else NullToolMeasurementSink()
        )
        if not isinstance(environment, RuntimeEnvironment):
            raise ValueError("environment must be a RuntimeEnvironment")
        self.environment = environment

    def validate_execution_request(
        self, skill: SkillObject, request: ExecutionRequest
    ) -> None:
        """Validate a request without constructing or invoking a Tool executor."""
        self._validate_execution_principal(request.principal)
        self.authorizer.authorize(
            request.principal,
            f"skill:{skill.skill_id}:execute",
            frozenset({"nsl:skill:execute"}),
        )
        self._preflight(skill)
        self._validated_input_context_bindings(
            skill,
            request,
            lambda size: self._validate_collection_size(skill, size),
        )
        for required in skill.required_tools:
            contract = self.tool_catalog.resolve(required.tool_id, required.version)
            self._validate_required_tool_metadata(required, contract)
            self.authorizer.authorize(
                request.principal,
                f"tool:{required.tool_id}:execute",
                frozenset({contract.required_scope}),
            )

    def validate_controlled_execution_request(
        self, skill: SkillObject, request: ExecutionRequest
    ) -> None:
        """Validate a v0.2 controlled request without executing its prefix."""
        self._validate_execution_principal(request.principal)
        self.authorizer.authorize(
            request.principal,
            f"skill:{skill.skill_id}:execute",
            frozenset({"nsl:skill:execute"}),
        )
        self._preflight(skill, allow_controlled=True)
        self._validated_input_context_bindings(
            skill,
            request,
            lambda size: self._validate_collection_size(skill, size),
        )
        for required in skill.required_tools:
            contract = self.tool_catalog.resolve(required.tool_id, required.version)
            self._validate_required_tool_metadata(required, contract)
            self.authorizer.authorize(
                request.principal,
                f"tool:{required.tool_id}:execute",
                frozenset({contract.required_scope}),
            )

    async def execute(
        self,
        skill: SkillObject,
        request: ExecutionRequest,
        tools: ToolExecutionPort,
        audit_sink: AuditSink,
        snapshot_store: SnapshotStore | None = None,
    ) -> ExecutionResult:
        result, _ = await self._execute_with_context(
            skill,
            request,
            tools,
            audit_sink,
            snapshot_store,
        )
        return result

    async def execute_checkpointed(
        self,
        skill: SkillObject,
        request: ExecutionRequest,
        tools: ToolExecutionPort,
        audit_sink: AuditSink,
        snapshot_store: SnapshotStore | None = None,
        checkpoint_coordinator: CheckpointCoordinator | None = None,
    ) -> CheckpointedExecution:
        """Execute a READ/CHECK prefix and seal completed state for suspension."""
        if request.business_operation_id is None:
            raise RuntimeContractError(
                "checkpointed execution requires a business operation identity"
            )
        if checkpoint_coordinator is not None and not isinstance(
            checkpoint_coordinator, CheckpointCoordinator
        ):
            raise TypeError(
                "checkpoint_coordinator must be a CheckpointCoordinator"
            )
        result, context = await self._execute_with_context(
            skill,
            request,
            tools,
            audit_sink,
            snapshot_store,
        )
        if result.status is not ExecutionStatus.COMPLETED:
            return CheckpointedExecution(result, None)
        if context is None:
            raise RuntimeContractError("completed execution context is unavailable")
        coordinator = checkpoint_coordinator or CheckpointCoordinator()
        return CheckpointedExecution(result, coordinator.capture(context))

    async def execute_controlled_prefix(
        self,
        skill: SkillObject,
        request: ExecutionRequest,
        tools: ToolExecutionPort,
        audit_sink: AuditSink,
        snapshot_store: SnapshotStore | None = None,
        checkpoint_coordinator: CheckpointCoordinator | None = None,
    ) -> CheckpointedExecution:
        """Execute and seal only the READ/CHECK prefix of a v0.2 WRITE Skill."""
        if request.business_operation_id is None:
            raise RuntimeContractError(
                "controlled execution requires a business operation identity"
            )
        if checkpoint_coordinator is not None and not isinstance(
            checkpoint_coordinator, CheckpointCoordinator
        ):
            raise TypeError(
                "checkpoint_coordinator must be a CheckpointCoordinator"
            )
        plan = ControlledExecutionPlan.from_skill(skill)
        result, context = await self._execute_with_context(
            skill,
            request,
            tools,
            audit_sink,
            snapshot_store,
            statements=plan.prefix,
            allow_controlled=True,
        )
        if result.status is not ExecutionStatus.COMPLETED:
            return CheckpointedExecution(result, None)
        if context is None:
            raise RuntimeContractError("completed execution context is unavailable")
        coordinator = checkpoint_coordinator or CheckpointCoordinator()
        return CheckpointedExecution(result, coordinator.capture(context))

    async def prepare_controlled_write_intent(
        self,
        context: ExecutionContext,
        tools: ToolExecutionPort,
    ) -> WriteIntent:
        """Evaluate the canonical WRITE payload against restored prefix state."""
        if not isinstance(context, ExecutionContext):
            raise TypeError("context must be an ExecutionContext")
        plan = ControlledExecutionPlan.from_skill(context.skill)
        expression = plan.write_expression
        arguments = {
            name: await self._evaluate(context, value, tools)
            for name, value in expression.arguments
        }
        return WriteIntentBuilder().build(expression, arguments, context)

    async def complete_controlled_execution(
        self,
        *,
        context: ExecutionContext,
        approval_request_id: str,
        commit: WriteCommitDecision,
        verification: VerificationResult | None,
        tools: ToolExecutionPort,
        audit_sink: AuditSink,
        snapshot_store: SnapshotStore | None = None,
    ) -> ExecutionResult:
        """Project a durable WRITE outcome into the Skill result and suffix."""
        if not isinstance(context, ExecutionContext):
            raise TypeError("context must be an ExecutionContext")
        if not isinstance(approval_request_id, str) or not approval_request_id.strip():
            raise TypeError("approval_request_id must be a non-empty string")
        if not isinstance(commit, WriteCommitDecision):
            raise TypeError("commit must be a WriteCommitDecision")
        plan = ControlledExecutionPlan.from_skill(context.skill)
        expression = plan.write_expression
        if (
            context.approvals.records.get(plan.approval.approval_id)
            is not ApprovalStatus.APPROVED
        ):
            raise RuntimeContractError("controlled WRITE requires valid Approval")
        if commit.outcome.identity.approval_request_id != approval_request_id:
            raise RuntimeContractError("Approval and WRITE request binding mismatch")
        if commit.outcome.identity.node_id != expression.node_id:
            raise RuntimeContractError("WRITE outcome node binding mismatch")

        final_status = commit.execution_status
        if isinstance(commit.outcome, WriteCommitted):
            if not isinstance(verification, VerificationResult):
                raise TypeError("committed WRITE requires VerificationResult")
            if verification.identity != commit.outcome.identity:
                raise RuntimeContractError("verification identity binding mismatch")
            should_emit = verification.status in {
                VerificationStatus.NOT_REQUESTED,
                VerificationStatus.VERIFIED,
            }
            if not should_emit:
                final_status = ExecutionStatus.RECONCILIATION_REQUIRED
            if should_emit:
                value = commit.outcome.result.value
                if value.type_info != expression.type_info:
                    raise RuntimeContractError("WRITE result type mismatch")
                context.bind(plan.write_statement.target_symbol_id, value)
                audit = AuditRecorder(
                    audit_sink,
                    context.request.data_policy,
                    execution_id=context.identity.execution_id,
                    skill_id=context.skill.skill_id,
                    skill_version=context.skill.skill_version,
                    semantic_hash=context.skill.semantic_hash,
                    runtime_version=RUNTIME_VERSION,
                    principal=context.request.principal,
                )
                await self._execute_block(
                    context,
                    plan.suffix,
                    tools,
                    _ExecutionServices(audit, snapshot_store),
                )
        elif verification is not None:
            raise RuntimeContractError(
                "non-committed WRITE cannot contain verification evidence"
            )

        base = self._result(context, final_status)
        if base.error is not None:
            if isinstance(commit.outcome, WriteCommitted):
                base = replace(
                    base,
                    status=ExecutionStatus.RECONCILIATION_REQUIRED,
                    completeness=context.result_completeness(
                        ExecutionStatus.RECONCILIATION_REQUIRED
                    ),
                )
            audit = AuditRecorder(
                audit_sink,
                context.request.data_policy,
                execution_id=context.identity.execution_id,
                skill_id=context.skill.skill_id,
                skill_version=context.skill.skill_version,
                semantic_hash=context.skill.semantic_hash,
                runtime_version=RUNTIME_VERSION,
                principal=context.request.principal,
            )
            self._emit_failed_result(
                context, _ExecutionServices(audit, snapshot_store), base
            )
        return replace(
            base,
            pre_write_eligibility=PreWriteEligibility.ALLOWED,
            approval=ApprovalSummary(
                status=ApprovalStatus.APPROVED,
                approval_id=plan.approval.approval_id,
                approval_request_id=approval_request_id,
            ),
            write=commit.write_summary,
            verification=(
                None if verification is None else verification.to_summary()
            ),
        )

    async def _execute_with_context(
        self,
        skill: SkillObject,
        request: ExecutionRequest,
        tools: ToolExecutionPort,
        audit_sink: AuditSink,
        snapshot_store: SnapshotStore | None = None,
        *,
        statements: tuple[Statement, ...] | None = None,
        allow_controlled: bool = False,
    ) -> tuple[ExecutionResult, ExecutionContext | None]:
        principal = (
            request.principal
            if isinstance(request.principal, ExecutionPrincipal)
            else None
        )
        audit = AuditRecorder(
            audit_sink,
            request.data_policy,
            execution_id=request.execution_id,
            skill_id=skill.skill_id,
            skill_version=skill.skill_version,
            semantic_hash=skill.semantic_hash,
            runtime_version=RUNTIME_VERSION,
            principal=principal,
        )
        services = _ExecutionServices(audit, snapshot_store)
        try:
            self._validate_execution_principal(request.principal)
            skill_decision = self.authorizer.authorize(
                request.principal,
                f"skill:{skill.skill_id}:execute",
                frozenset({"nsl:skill:execute"}),
            )
        except AuthorizationError as error:
            return (
                self._reject_execution(
                    skill,
                    request,
                    audit,
                    str(error),
                    error.decision_ref,
                ),
                None,
            )
        ctx = ExecutionContext(
            skill,
            request,
            self.runtime_clock,
        )
        try:
            ctx.resource_guard.check_deadline()
            self._preflight(skill, allow_controlled=allow_controlled)
            self._bind_inputs_and_contexts(ctx)
            declared_inputs = project_declared_inputs(skill, request.inputs)
            input_classification = highest_declared_classification(skill.inputs)
            if declared_inputs != dict(request.inputs):
                input_classification = DataClassification.RESTRICTED
            declared_context = project_declared_context(
                skill, request.runtime_context
            )
            context_classification = highest_declared_classification(skill.contexts)
            if declared_context != dict(request.runtime_context):
                context_classification = DataClassification.RESTRICTED
            input_ref = None
            context_ref = None
            if snapshot_store is not None:
                input_ref = snapshot_store.put(
                    request.principal.tenant_id,
                    dict(request.inputs),
                    input_classification,
                    request.data_policy.snapshot_retention_days,
                )
                context_ref = snapshot_store.put(
                    request.principal.tenant_id,
                    dict(request.runtime_context),
                    context_classification,
                    request.data_policy.snapshot_retention_days,
                )
            audit.emit(
                "EXECUTION_STARTED",
                {
                    "execution_id": request.execution_id,
                    "skill_id": skill.skill_id,
                    "skill_version": skill.skill_version,
                    "semantic_hash": skill.semantic_hash,
                    "runtime_version": RUNTIME_VERSION,
                    "tenant_id": request.principal.tenant_id,
                    "subject_id": request.principal.subject_id,
                    "auth_context_ref": request.principal.auth_context_ref,
                    "authorization_decision_ref": skill_decision.decision_id,
                    "input_snapshot_ref": None
                    if input_ref is None
                    else input_ref.snapshot_id,
                    "input_hash": value_hash(dict(request.inputs)),
                    "input": {
                        "snapshot_ref": None
                        if input_ref is None
                        else input_ref.snapshot_id,
                        "value_hash": value_hash(dict(request.inputs)),
                        "classification": input_classification.value,
                    },
                    "context_snapshot_ref": None
                    if context_ref is None
                    else context_ref.snapshot_id,
                    "context_hash": value_hash(dict(request.runtime_context)),
                    "context": {
                        "snapshot_ref": None
                        if context_ref is None
                        else context_ref.snapshot_id,
                        "value_hash": value_hash(dict(request.runtime_context)),
                        "classification": context_classification.value,
                    },
                },
            )
            measured_tools = MeasuringToolExecutor(
                tools,
                self.runtime_clock,
                self.tool_measurement_sink,
            )
            await self._execute_block(
                ctx,
                skill.body if statements is None else statements,
                measured_tools,
                services,
            )
            ctx.resource_guard.check_deadline()
            result = self._result(ctx, ExecutionStatus.COMPLETED)
            if result.error is not None:
                self._emit_failed_result(
                    ctx, services, result, skill_decision.decision_id
                )
                return result, ctx
            audit.emit(
                "EXECUTION_COMPLETED",
                {
                    "execution_id": request.execution_id,
                    "status": result.status.value,
                    "completeness": result.completeness.value,
                    "output_count": len(result.outputs),
                    "check_count": len(result.checks),
                    "authorization_decision_ref": skill_decision.decision_id,
                },
            )
            return result, ctx
        except AuthorizationError as error:
            return (
                self._failed(
                    ctx,
                    services,
                    DiagnosticCode.AUTHORIZATION_DENIED,
                    "AUTHORIZATION",
                    str(error),
                    authorization_decision_ref=error.decision_ref,
                ),
                ctx,
            )
        except PermissionError as error:
            return (
                self._failed(
                    ctx,
                    services,
                    DiagnosticCode.REPLAY_ACCESS_DENIED,
                    "AUTHORIZATION",
                    str(error),
                ),
                ctx,
            )
        except ToolExecutionError as error:
            code = (
                DiagnosticCode.SEM_UNKNOWN_TOOL_CONTRACT
                if error.code == "TOOL_CONTRACT_MISMATCH"
                else DiagnosticCode.TOOL_EXECUTION_FAILURE
            )
            return (
                self._failed(
                    ctx,
                    services,
                    code,
                    "TOOL",
                    str(error),
                    ExecutionStatus.TOOL_ERROR,
                    detail_code=error.code,
                ),
                ctx,
            )
        except LimitExceeded as error:
            return (
                self._failed(
                    ctx,
                    services,
                    DiagnosticCode.RESOURCE_LIMIT_EXCEEDED,
                    "RESOURCE",
                    str(error),
                    ExecutionStatus.LIMIT_EXCEEDED,
                ),
                ctx,
            )
        except ImmutableBindingError as error:
            return (
                self._failed(
                    ctx,
                    services,
                    DiagnosticCode.RUNTIME_EVALUATION,
                    "RUNTIME",
                    str(error),
                    detail_code=error.detail_code,
                ),
                ctx,
            )
        except ExpressionEvaluationError as error:
            return (
                self._failed(
                    ctx,
                    services,
                    DiagnosticCode.RUNTIME_EVALUATION,
                    "RUNTIME",
                    str(error),
                    detail_code=error.detail_code,
                    node_id=error.node_id,
                ),
                ctx,
            )
        except (RuntimeContractError, MoneyError) as error:
            return (
                self._failed(
                    ctx,
                    services,
                    DiagnosticCode.RUNTIME_EVALUATION,
                    "RUNTIME",
                    str(error),
                ),
                ctx,
            )
        except Exception as error:
            self._write_debug_trace(error, self._sensitive_values(ctx))
            return (
                self._failed(
                    ctx,
                    services,
                    DiagnosticCode.RUNTIME_UNEXPECTED,
                    "RUNTIME",
                    _UNEXPECTED_RUNTIME_MESSAGE,
                ),
                ctx,
            )

    def _validate_execution_principal(self, principal: object) -> None:
        if not isinstance(principal, ExecutionPrincipal):
            raise AuthorizationError("verified execution principal is required")
        principal.validate(
            require_verified=self.environment is RuntimeEnvironment.PRODUCTION
        )

    def _reject_execution(
        self,
        skill: SkillObject,
        request: ExecutionRequest,
        audit: AuditRecorder,
        message: str,
        authorization_decision_ref: str | None,
    ) -> ExecutionResult:
        message = redact_text(message)
        audit.emit(
            "EXECUTION_REJECTED",
            {
                "execution_id": request.execution_id,
                "skill_id": skill.skill_id,
                "skill_version": skill.skill_version,
                "semantic_hash": skill.semantic_hash,
                "runtime_version": RUNTIME_VERSION,
                "error_code": DiagnosticCode.AUTHORIZATION_DENIED.value,
                "category": "AUTHORIZATION",
                "message": message,
                "location": {"phase": "AUTHORIZATION", "node_id": None},
                "cause": {
                    "error_code": DiagnosticCode.AUTHORIZATION_DENIED.value,
                    "detail_code": None,
                },
                "authorization_decision_ref": authorization_decision_ref,
                "authorization_decision_status": (
                    "NOT_EVALUATED"
                    if authorization_decision_ref is None
                    else "DENY"
                ),
            },
        )
        return ExecutionResult(
            execution_id=request.execution_id,
            skill_id=skill.skill_id,
            skill_version=skill.skill_version,
            semantic_hash=skill.semantic_hash,
            status=ExecutionStatus.FAILED,
            completeness=Completeness.UNKNOWN,
            checks=(),
            outputs=(),
            resources=ResourceUsage(0, 0, 0, 0),
            error=RuntimeErrorInfo(
                code=DiagnosticCode.AUTHORIZATION_DENIED.value,
                category="AUTHORIZATION",
                message=message,
            ),
        )

    def _write_debug_trace(
        self, error: Exception, sensitive_values: tuple[str, ...] = ()
    ) -> None:
        if not self.debug_mode or self.debug_trace_sink is None:
            return
        trace = redact_text(
            "".join(format_exception(type(error), error, error.__traceback__)),
            sensitive_values,
        )
        try:
            self.debug_trace_sink(trace)
        except Exception:
            return

    def _preflight(
        self,
        skill: SkillObject,
        *,
        allow_controlled: bool = False,
    ) -> None:
        expected_profile = _SUPPORTED_RUNTIME_PROFILES.get(
            (skill.ir_version, skill.language_version)
        )
        if expected_profile is None:
            raise RuntimeContractError("unsupported IR or language version")
        if skill.semantics_profile != expected_profile:
            raise RuntimeContractError("unsupported semantics profile")
        if skill.with_computed_hash().semantic_hash != skill.semantic_hash:
            raise RuntimeContractError("semantic hash mismatch")
        if not skill.analysis.bounded:
            raise RuntimeContractError("unbounded skill")
        contains_controlled = _contains_controlled_operation(skill.body)
        if contains_controlled and not allow_controlled:
            raise RuntimeContractError(
                "Approval and WRITE require the controlled v0.2 execution pipeline"
            )
        if allow_controlled:
            ControlledExecutionPlan.from_skill(skill)
        for required in skill.required_tools:
            try:
                contract = self.tool_catalog.resolve(
                    required.tool_id, required.version
                )
            except (
                UnknownToolContractError,
                IncompatibleToolVersionError,
            ) as error:
                raise RuntimeContractError(str(error)) from error
            if contract.contract_hash != required.contract_hash:
                raise RuntimeContractError(
                    f"tool contract mismatch: {required.tool_id}"
                )
            self._validate_required_tool_metadata(required, contract)
            if required.capability != "READ" and not (
                allow_controlled and required.capability == "WRITE"
            ):
                raise RuntimeContractError("WRITE capability is forbidden")

    @staticmethod
    def _validate_required_tool_metadata(
        required: RequiredTool,
        contract: ToolContract,
        *,
        read_only: bool = False,
    ) -> None:
        """Bind untrusted IR authority claims to the resolved contract."""
        if (
            required.capability != contract.capability
            or required.required_scope != contract.required_scope
            or (read_only and contract.capability != "READ")
        ):
            if read_only:
                raise ToolExecutionError(
                    "TOOL_CONTRACT_MISMATCH",
                    f"read contract metadata mismatch: {required.tool_id}",
                )
            raise RuntimeContractError(
                f"tool contract metadata mismatch: {required.tool_id}"
            )

    def _bind_inputs_and_contexts(self, ctx: ExecutionContext) -> None:
        inputs, contexts = self._validated_input_context_bindings(
            ctx.skill,
            ctx.request,
            ctx.resource_guard.observe_collection,
        )
        for spec, value in inputs:
            ctx.bind_input(
                spec.symbol_id,
                ValueEnvelope.complete(value, spec.type_info, spec.classification),
            )
        for spec, value in contexts:
            ctx.bind_context(
                spec.symbol_id,
                ValueEnvelope.complete(value, spec.type_info, spec.classification),
            )

    def _validated_input_context_bindings(
        self,
        skill: SkillObject,
        request: ExecutionRequest,
        observe_collection: Callable[[int], None],
    ) -> tuple[tuple[tuple[Any, Any], ...], tuple[tuple[Any, Any], ...]]:
        inputs: list[tuple[Any, Any]] = []
        for spec in skill.inputs:
            if spec.required and spec.name not in request.inputs:
                raise RuntimeContractError(f"missing required input: {spec.name}")
            value = request.inputs[spec.name]
            if spec.type_info.kind == "list" and isinstance(value, list):
                observe_collection(len(value))
            self._validate_runtime_type(value, spec.type_info, spec.name)
            inputs.append((spec, value))
        contexts: list[tuple[Any, Any]] = []
        for spec in skill.contexts:
            value: Any = request.runtime_context
            for part in spec.path:
                try:
                    value = value[part]
                except (KeyError, TypeError) as error:
                    raise RuntimeContractError(
                        f"missing runtime context path: {'.'.join(spec.path)}"
                    ) from error
            if spec.type_info.kind == "list" and isinstance(value, list):
                observe_collection(len(value))
            self._validate_runtime_type(value, spec.type_info, spec.name)
            contexts.append((spec, value))
        return tuple(inputs), tuple(contexts)

    @staticmethod
    def _validate_collection_size(skill: SkillObject, size: int) -> None:
        if size > skill.limits.collection_size:
            raise LimitExceeded("collection size limit exceeded")

    def _validate_runtime_type(self, value: Any, type_info: TypeRef, name: str) -> None:
        if not value_conforms_to_type(value, type_info):
            raise RuntimeContractError(f"runtime type mismatch for {name}")

    async def _execute_block(
        self,
        ctx: ExecutionContext,
        statements: tuple[Statement, ...],
        tools: ToolExecutionPort,
        services: _ExecutionServices | None = None,
    ) -> None:
        services = services or _ExecutionServices()
        for statement in statements:
            ctx.resource_guard.check_deadline()
            previous_node_id = ctx.current_node_id
            ctx.current_node_id = statement.node_id
            services.emit(
                "STATEMENT_STARTED",
                {"node_id": statement.node_id, "kind": type(statement).__name__},
            )
            if isinstance(statement, LetStatement):
                await self._execute_let(ctx, statement, tools, services)
            elif isinstance(statement, ForeachStatement):
                await self._execute_foreach(ctx, statement, tools, services)
            elif isinstance(statement, CheckStatement):
                await self._execute_check(ctx, statement, tools, services)
            elif isinstance(statement, EmitStatement):
                await self._execute_emit(ctx, statement, tools, services)
            else:
                raise TypeError(statement)
            services.emit(
                "STATEMENT_COMPLETED",
                {"node_id": statement.node_id, "kind": type(statement).__name__},
            )
            ctx.current_node_id = previous_node_id

    async def _execute_emit(
        self,
        ctx: ExecutionContext,
        statement: EmitStatement,
        tools: ToolExecutionPort,
        services: _ExecutionServices,
    ) -> None:
        ctx.resource_guard.before_emit()
        declared = {field.name: field for field in ctx.skill.outputs}
        field_names = tuple(name for name, _ in statement.fields)
        if (
            len(declared) != len(ctx.skill.outputs)
            or len(field_names) != len(declared)
            or len(field_names) != len(set(field_names))
            or set(field_names) != set(declared)
        ):
            raise RuntimeContractError(
                "EMIT fields do not match output schema"
            )
        evaluated: dict[str, ValueEnvelope] = {}
        values: dict[str, Any] = {}
        maximum = DataClassification.PUBLIC
        for name, expression in statement.fields:
            output = declared[name]
            if expression.type_info != output.type_info:
                raise RuntimeContractError(
                    f"EMIT type does not match output schema: {name}"
                )
            result = await self._evaluate(ctx, expression, tools, services)
            self._validate_runtime_type(
                result.value, output.type_info, f"output {name}"
            )
            if not classification_allows(
                result.classification, output.classification
            ):
                raise RuntimeContractError(
                    f"EMIT classification exceeds output schema: {name}"
                )
            evaluated[name] = result
            values[name] = result.value
            maximum = highest_classification(maximum, result.classification)
        fields = {field.name: evaluated[field.name] for field in ctx.skill.outputs}
        ctx.outputs.append(EmitRecord(fields))
        ctx.resource_guard.record_emit()
        emit_ref = None
        if services.snapshots is not None:
            emit_ref = services.snapshots.put(
                ctx.request.principal.tenant_id,
                values,
                maximum,
                ctx.request.data_policy.snapshot_retention_days,
            )
        services.emit(
            "EMIT_COMPLETED",
            {"node_id": statement.node_id, "values": values},
            maximum,
            secure_snapshot_ref=emit_ref,
            redacted_metadata={
                "node_id": statement.node_id,
                "field_names": list(values),
            },
        )

    async def _execute_check(
        self,
        ctx: ExecutionContext,
        statement: CheckStatement,
        tools: ToolExecutionPort,
        services: _ExecutionServices,
    ) -> None:
        predicate = await self._evaluate(
            ctx, statement.condition, tools, services
        )
        try:
            check = self.check_evaluator.evaluate(statement, predicate)
        except CheckEvaluationError as error:
            raise RuntimeContractError(str(error)) from error
        ctx.checks.append(check)
        ctx.bind_check(
            statement.result_symbol_id,
            ValueEnvelope.complete(
                {"status": check.status.value},
                CHECK_RESULT,
                DataClassification.INTERNAL,
                predicate.provenance_refs,
            ),
        )
        services.emit(
            "CHECK_COMPLETED",
            {
                "node_id": statement.node_id,
                "check_id": statement.check_id,
                "status": check.status.value,
                "condition_node_id": check.condition_node_id,
                "presence": check.presence.value,
                "completeness": check.completeness.value,
                "reason": check.reason_code,
                "provenance_refs": list(check.provenance_refs),
            },
        )

    async def _execute_foreach(
        self,
        ctx: ExecutionContext,
        statement: ForeachStatement,
        tools: ToolExecutionPort,
        services: _ExecutionServices,
    ) -> None:
        if ctx.foreach_depth >= MAX_FOREACH_NESTING_DEPTH:
            raise LimitExceeded(
                f"foreach nesting depth exceeds {MAX_FOREACH_NESTING_DEPTH}"
            )
        ctx.foreach_depth += 1
        try:
            await self._execute_foreach_body(
                ctx, statement, tools, services
            )
        finally:
            ctx.foreach_depth -= 1

    async def _execute_foreach_body(
        self,
        ctx: ExecutionContext,
        statement: ForeachStatement,
        tools: ToolExecutionPort,
        services: _ExecutionServices,
    ) -> None:
        collection = await self._evaluate(
            ctx, statement.collection, tools, services
        )
        if (
            collection.type_info.kind != "list"
            or not value_conforms_to_type(collection.value, collection.type_info)
        ):
            raise ExpressionEvaluationError(
                statement.node_id, "EXPRESSION_TYPE_MISMATCH", "expression type mismatch"
            )
        values = collection.value
        if len(values) > statement.max_iterations:
            raise LimitExceeded(
                f"foreach {statement.node_id} exceeds max {statement.max_iterations}"
            )
        for value in values:
            ctx.resource_guard.before_loop_iteration()
            ctx.push_frame()
            try:
                ctx.bind(
                    statement.iterator_symbol_id,
                    ValueEnvelope(
                        value,
                        collection.type_info.item,
                        Presence.PRESENT,
                        collection.completeness,
                        collection.classification,
                        collection.provenance_refs,
                    ),
                )
                await self._execute_block(
                    ctx, statement.body, tools, services
                )
            finally:
                ctx.pop_frame()

    async def _execute_let(
        self,
        ctx: ExecutionContext,
        statement: LetStatement,
        tools: ToolExecutionPort,
        services: _ExecutionServices,
    ) -> None:
        value = await self._evaluate(
            ctx, statement.value, tools, services
        )
        ctx.bind(statement.target_symbol_id, value)

    async def _evaluate(
        self,
        ctx: ExecutionContext,
        expression: Expression,
        tools: ToolExecutionPort,
        services: _ExecutionServices | None = None,
    ) -> ValueEnvelope:
        services = services or _ExecutionServices()
        if not isinstance(
            expression,
            (
                LiteralExpr,
                SymbolRefExpr,
                FieldExpr,
                ProjectionExpr,
                CallExpr,
                BinaryExpr,
                ReadExpr,
            ),
        ):
            raise TypeError(expression)
        try:
            ctx.resource_guard.check_deadline()
            result = await self._evaluate_ir(
                ctx, expression, tools, services
            )
        except (
            AuthorizationError,
            ToolExecutionError,
            LimitExceeded,
            RuntimeContractError,
            MoneyError,
        ):
            raise
        except (ArithmeticError, LookupError, TypeError, ValueError) as error:
            if isinstance(expression, ReadExpr):
                raise
            raise ExpressionEvaluationError(expression.node_id) from error
        if result.type_info != expression.type_info:
            raise ExpressionEvaluationError(
                expression.node_id,
                "EXPRESSION_TYPE_MISMATCH",
                "expression type mismatch",
            )
        ctx.observe_completeness(result.completeness)
        ctx.resource_guard.check_deadline()
        if isinstance(result.value, list):
            ctx.resource_guard.check_collection(len(result.value))
        if not value_conforms_to_type(result.value, expression.type_info):
            raise ExpressionEvaluationError(
                expression.node_id, "EXPRESSION_TYPE_MISMATCH", "expression type mismatch"
            )
        return result

    async def _evaluate_ir(
        self,
        ctx: ExecutionContext,
        expression: Expression,
        tools: ToolExecutionPort,
        services: _ExecutionServices,
    ) -> ValueEnvelope:
        if isinstance(expression, LiteralExpr):
            return ValueEnvelope.complete(
                expression.value, expression.type_info, DataClassification.PUBLIC
            )
        if isinstance(expression, SymbolRefExpr):
            return ctx.resolve(expression.symbol_id)
        if isinstance(expression, FieldExpr):
            source = await self._evaluate(
                ctx, expression.source, tools, services
            )
            value = source.value[expression.field]
            return ValueEnvelope(
                value,
                expression.type_info,
                Presence.PRESENT,
                source.completeness,
                source.classification,
                source.provenance_refs,
            )
        if isinstance(expression, ProjectionExpr):
            source = await self._evaluate(
                ctx, expression.source, tools, services
            )
            value = [item[expression.field] for item in source.value]
            return ValueEnvelope(
                value,
                expression.type_info,
                Presence.EMPTY if not value else Presence.PRESENT,
                source.completeness,
                source.classification,
                source.provenance_refs,
            )
        if isinstance(expression, CallExpr):
            arguments = tuple(
                [
                    await self._evaluate(ctx, item, tools, services)
                    for item in expression.arguments
                ]
            )
            try:
                value = V0_1_BUILTINS.evaluate(
                    expression.function,
                    tuple(item.value for item in arguments),
                    tuple(item.type_info for item in arguments),
                    expression.type_info,
                )
            except BuiltinError as error:
                raise RuntimeContractError(str(error)) from error
            argument = arguments[0]
            return ValueEnvelope(
                value,
                expression.type_info,
                Presence.PRESENT,
                argument.completeness,
                argument.classification,
                argument.provenance_refs,
            )
        if isinstance(expression, BinaryExpr):
            left = await self._evaluate(
                ctx, expression.left, tools, services
            )
            right = await self._evaluate(
                ctx, expression.right, tools, services
            )
            if (
                expression.operator == "DIV"
                and type(left.value) is int
                and type(right.value) is int
                and expression.type_info != DECIMAL
            ):
                raise ExpressionEvaluationError(
                    expression.node_id, "EXPRESSION_TYPE_MISMATCH", "expression type mismatch"
                )
            operations = {
                "ADD": lambda: left.value + right.value,
                "SUB": lambda: left.value - right.value,
                "MUL": lambda: left.value * right.value,
                "DIV": lambda: left.value / right.value,
                "LT": lambda: left.value < right.value,
                "LE": lambda: left.value <= right.value,
                "GT": lambda: left.value > right.value,
                "GE": lambda: left.value >= right.value,
                "EQ": lambda: left.value == right.value,
                "NE": lambda: left.value != right.value,
            }
            completeness = self._combine_completeness(
                left.completeness, right.completeness
            )
            value = (
                Decimal(left.value) / Decimal(right.value)
                if expression.operator == "DIV" and expression.type_info == DECIMAL
                else operations[expression.operator]()
            )
            return ValueEnvelope(
                value,
                expression.type_info,
                Presence.PRESENT,
                completeness,
                highest_classification(left.classification, right.classification),
                tuple(dict.fromkeys(left.provenance_refs + right.provenance_refs)),
            )
        return await self._execute_read(
            ctx, expression, tools, services
        )

    async def _execute_read(
        self,
        ctx: ExecutionContext,
        expression: ReadExpr,
        tools: ToolExecutionPort,
        services: _ExecutionServices,
    ) -> ValueEnvelope:
        required = next(
            (
                item
                for item in ctx.skill.required_tools
                if item.tool_ref == expression.tool_ref
            ),
            None,
        )
        if required is None:
            raise RuntimeContractError(
                f"read references unregistered tool: {expression.tool_ref}"
            )
        contract = self.tool_catalog.resolve(required.tool_id, required.version)
        self._validate_required_tool_metadata(required, contract, read_only=True)
        argument_names = tuple(name for name, _ in expression.arguments)
        expected_names = {name for name, _ in contract.input_types}
        if (
            set(argument_names) != expected_names
            or len(argument_names) != len(set(argument_names))
        ):
            raise ToolExecutionError(
                "TOOL_ARGUMENT_MISMATCH",
                f"argument names do not match contract: {required.tool_id}",
            )
        decision = self.authorizer.authorize(
            ctx.request.principal,
            f"tool:{required.tool_id}:execute",
            frozenset({contract.required_scope}),
        )
        arguments = {
            name: await self._evaluate(ctx, value, tools, services)
            for name, value in expression.arguments
        }
        ctx.resource_guard.before_tool_call()
        ctx.invocation_counter += 1
        invocation_id = f"inv{ctx.invocation_counter:04d}"
        argument_values = {
            name: envelope.value for name, envelope in arguments.items()
        }
        argument_hash = value_hash(argument_values)
        argument_classification = DataClassification.PUBLIC
        for envelope in arguments.values():
            argument_classification = highest_classification(
                argument_classification, envelope.classification
            )
        argument_ref = None
        if services.snapshots is not None:
            argument_ref = services.snapshots.put(
                ctx.request.principal.tenant_id,
                argument_values,
                argument_classification,
                ctx.request.data_policy.snapshot_retention_days,
            )
        services.emit(
            "TOOL_STARTED",
            {
                "node_id": expression.node_id,
                "invocation_id": invocation_id,
                "tool_id": required.tool_id,
                "argument_hash": argument_hash,
                "input": {
                    "argument_names": list(arguments),
                    "argument_hash": argument_hash,
                    "snapshot_ref": None
                    if argument_ref is None
                    else argument_ref.snapshot_id,
                    "classification": argument_classification.value,
                },
                "authorization_decision_ref": decision.decision_id,
            },
        )
        request = ToolCallRequest(
            execution_id=ctx.request.execution_id,
            invocation_id=invocation_id,
            node_id=expression.node_id,
            tool_id=required.tool_id,
            tool_version=required.version,
            contract_hash=required.contract_hash,
            arguments=arguments,
            principal=ctx.request.principal,
            authorization_decision_ref=decision.decision_id,
        )
        remaining_duration_ms = ctx.resource_guard.remaining_duration_ms()
        timeout_ms = min(contract.timeout_ms, remaining_duration_ms)
        duration_limited = remaining_duration_ms <= contract.timeout_ms
        try:
            self.tool_validator.validate_request(request, contract)
            raw_result = await execute_with_timeout(
                tools, request, timeout_ms
            )
            result = self.tool_validator.validate_result_structure(
                raw_result, request
            )
            self.tool_validator.validate_result(result, contract)
            self.tool_validator.validate_result_hash(result)
            if (
                expression.result_policy.required
                and result.presence is Presence.EMPTY
                and not expression.result_policy.empty_is_valid
            ):
                raise ToolExecutionError(
                    "REQUIRED_TOOL_RESULT_MISSING",
                    f"required tool result is missing: {required.tool_id}",
                )
            ctx.resource_guard.check_deadline()
        except LimitExceeded:
            services.emit(
                "TOOL_FAILED",
                {
                    "node_id": expression.node_id,
                    "invocation_id": invocation_id,
                    "tool_id": required.tool_id,
                    "error_code": "RESOURCE_LIMIT_EXCEEDED",
                    "authorization_decision_ref": decision.decision_id,
                    "cause": {
                        "error_code": "RESOURCE_LIMIT_EXCEEDED",
                        "detail_code": None,
                    },
                    "output": {
                        "status": "LIMIT_EXCEEDED",
                        "error_code": "RESOURCE_LIMIT_EXCEEDED",
                    },
                },
            )
            raise
        except ToolExecutionError as error:
            if error.code == "TOOL_TIMEOUT" and duration_limited:
                services.emit(
                    "TOOL_FAILED",
                    {
                        "node_id": expression.node_id,
                        "invocation_id": invocation_id,
                        "tool_id": required.tool_id,
                        "error_code": "RESOURCE_LIMIT_EXCEEDED",
                        "authorization_decision_ref": decision.decision_id,
                        "cause": {
                            "error_code": "RESOURCE_LIMIT_EXCEEDED",
                            "detail_code": "TOOL_TIMEOUT",
                        },
                        "output": {
                            "status": "LIMIT_EXCEEDED",
                            "error_code": "RESOURCE_LIMIT_EXCEEDED",
                        },
                    },
                )
                raise LimitExceeded(
                    "execution duration limit exceeded"
                ) from error
            services.emit(
                "TOOL_FAILED",
                {
                    "node_id": expression.node_id,
                    "invocation_id": invocation_id,
                    "tool_id": required.tool_id,
                    "error_code": error.code,
                    "authorization_decision_ref": decision.decision_id,
                    "cause": {
                        "error_code": error.code,
                        "detail_code": error.code,
                    },
                    "output": {
                        "status": "TOOL_ERROR",
                        "error_code": error.code,
                    },
                },
            )
            raise
        except Exception:
            services.emit(
                "TOOL_FAILED",
                {
                    "node_id": expression.node_id,
                    "invocation_id": invocation_id,
                    "tool_id": required.tool_id,
                    "error_code": "UNEXPECTED_TOOL_ERROR",
                    "authorization_decision_ref": decision.decision_id,
                    "cause": {
                        "error_code": "UNEXPECTED_TOOL_ERROR",
                        "detail_code": None,
                    },
                    "output": {
                        "status": "FAILED",
                        "error_code": "UNEXPECTED_TOOL_ERROR",
                    },
                },
            )
            raise
        result_snapshot_ref = result.snapshot_ref
        if result_snapshot_ref is None and services.snapshots is not None:
            stored_result = services.snapshots.put(
                ctx.request.principal.tenant_id,
                result.value,
                result.classification,
                ctx.request.data_policy.snapshot_retention_days,
            )
            result_snapshot_ref = stored_result.snapshot_id
        services.emit(
            "TOOL_COMPLETED",
            {
                "node_id": expression.node_id,
                "invocation_id": invocation_id,
                "tool_id": required.tool_id,
                "authorization_decision_ref": decision.decision_id,
                "result_hash": result.result_hash,
                "snapshot_ref": result_snapshot_ref,
                "presence": result.presence.value,
                "completeness": result.completeness.value,
                "output": {
                    "result_hash": result.result_hash,
                    "snapshot_ref": result_snapshot_ref,
                    "type": result.type_info.to_data(),
                    "presence": result.presence.value,
                    "completeness": result.completeness.value,
                    "classification": result.classification.value,
                },
            },
        )
        if (
            result.completeness != Completeness.COMPLETE
            and not expression.result_policy.accept_partial
        ):
            # Preserve the partial value so strict CHECK semantics can yield UNKNOWN.
            pass
        if isinstance(result.value, list):
            ctx.resource_guard.observe_collection(len(result.value))
        provenance_ref = f"prov:{invocation_id}:{result.result_hash[7:19]}"
        return result.to_value(provenance_ref)

    def _combine_completeness(
        self, left: Completeness, right: Completeness
    ) -> Completeness:
        if Completeness.UNKNOWN in {left, right}:
            return Completeness.UNKNOWN
        if Completeness.PARTIAL in {left, right}:
            return Completeness.PARTIAL
        return Completeness.COMPLETE

    def _result(
        self,
        ctx: ExecutionContext,
        status: ExecutionStatus,
        error: RuntimeErrorInfo | None = None,
    ) -> ExecutionResult:
        validation = None
        if (ctx.skill.ir_version, ctx.skill.language_version) == ("1.1", "0.2"):
            try:
                validation = ValidationSummary.from_checks(tuple(ctx.checks))
            except (TypeError, ValueError):
                if error is None:
                    if status is ExecutionStatus.COMPLETED:
                        status = ExecutionStatus.FAILED
                    error = RuntimeErrorInfo(
                        str(DiagnosticCode.RUNTIME_EVALUATION),
                        "RUNTIME",
                        "Runtime validation summary could not be constructed.",
                        detail_code="VALIDATION_SUMMARY_UNAVAILABLE",
                    )
        return ExecutionResult(
            execution_id=ctx.request.execution_id,
            skill_id=ctx.skill.skill_id,
            skill_version=ctx.skill.skill_version,
            semantic_hash=ctx.skill.semantic_hash,
            status=status,
            completeness=ctx.result_completeness(status),
            checks=tuple(ctx.checks),
            outputs=tuple(ctx.outputs),
            resources=ctx.usage(),
            error=error,
            validation=validation,
        )

    def _failed(
        self,
        ctx: ExecutionContext,
        services: _ExecutionServices,
        code: str | DiagnosticCode,
        category: str,
        message: str,
        status: ExecutionStatus = ExecutionStatus.FAILED,
        detail_code: str | None = None,
        node_id: str | None = None,
        authorization_decision_ref: str | None = None,
    ) -> ExecutionResult:
        normalized_code = str(code)
        sensitive_values = self._sensitive_values(ctx)
        message = redact_text(message, sensitive_values)
        if detail_code is not None:
            detail_code = redact_text(detail_code, sensitive_values)
        result = self._result(
            ctx,
            status,
            RuntimeErrorInfo(
                normalized_code,
                category,
                message,
                node_id=node_id,
                detail_code=detail_code,
            ),
        )
        self._emit_failed_result(
            ctx, services, result, authorization_decision_ref
        )
        return result

    def _emit_failed_result(
        self,
        ctx: ExecutionContext,
        services: _ExecutionServices,
        result: ExecutionResult,
        authorization_decision_ref: str | None = None,
    ) -> None:
        error = result.error
        assert error is not None
        resolved_node_id = (
            error.node_id if error.node_id is not None else ctx.current_node_id
        )
        services.emit(
            "EXECUTION_FAILED",
            {
                "execution_id": ctx.request.execution_id,
                "status": result.status.value,
                "completeness": result.completeness.value,
                "error_code": error.code,
                "category": error.category,
                "message": error.message,
                "detail_code": error.detail_code,
                "node_id": resolved_node_id,
                "location": {
                    "phase": error.category,
                    "node_id": resolved_node_id,
                },
                "cause": {
                    "error_code": error.code,
                    "detail_code": error.detail_code,
                },
                "authorization_decision_ref": authorization_decision_ref,
            },
        )

    def _sensitive_values(self, ctx: ExecutionContext) -> tuple[str, ...]:
        values: list[str] = []
        namespaces = (
            ctx.input_values,
            ctx.context_values,
            *ctx.frames,
            *ctx.check_frames,
        )
        for namespace in namespaces:
            for envelope in namespace.values():
                if envelope.classification in {
                    DataClassification.CONFIDENTIAL,
                    DataClassification.RESTRICTED,
                }:
                    values.extend(
                        collect_sensitive_text(encode_value(envelope.value))
                    )
        for record in ctx.outputs:
            for envelope in record.fields.values():
                if envelope.classification in {
                    DataClassification.CONFIDENTIAL,
                    DataClassification.RESTRICTED,
                }:
                    values.extend(
                        collect_sensitive_text(encode_value(envelope.value))
                    )
        return tuple(dict.fromkeys(values))
