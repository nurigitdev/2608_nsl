"""PYH-S06: reject changed/missing retry bindings before every effect."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from pathlib import Path

import pytest

from nsl.approval import ApprovalRequest, ApprovalSuspensionCoordinator
from nsl.checkpoints import CheckpointCoordinator, ExecutionCheckpoint, _state_payload
from nsl.core import (
    ApprovalRequestId, ApprovalStatus, BusinessOperationId, CheckStatus, Completeness,
    DataClassification, PayloadHash, Presence, RiskLevel,
)
from nsl.ir import NsoCodec
from nsl.runtime_models import CheckResult, ExecutionContext, ExecutionRequest, ValidationSummary
from nsl.security import DataHandlingPolicy, ExecutionPrincipal, PrincipalVerification
from nsl.validation import PreWriteEvidence


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "rust/crates/nsl-runtime/tests/fixtures"
ROWS = {}
for line in (FIXTURES / "suspensions-oracle.tsv").read_text().splitlines()[1:]:
    version, case, encoded = line.split("\t")
    ROWS[version, case] = json.loads(bytes.fromhex(encoded))
EXCEPTIONS = {}
for line in (FIXTURES / "suspensions-exceptions.tsv").read_text().splitlines()[1:]:
    version, case, encoded = line.split("\t")
    EXCEPTIONS[version, case] = json.loads(bytes.fromhex(encoded))
CONTROLS = (
    "runtime_preflight_passed", "trust_valid", "current_policy_allowed",
    "tool_preconditions_passed", "business_preconditions_passed", "intent_binding_valid",
    "idempotency_ready", "durability_ready", "replay_live_write_allowed",
)
MAPS = (
    "approval_request_ids_by_write_node", "payload_hashes_by_write_node",
    "write_intent_hashes_by_write_node",
)


class Clock:
    def monotonic_ns(self):
        return 1_000_000_000


def execution_request():
    return ExecutionRequest(
        "exec-checkpoint", {"year": 2026}, {"user": {"team_id": "TEAM-FINANCE"}},
        ExecutionPrincipal(
            "tenant-a", "subject-a", "USER", frozenset({"z", "a"}),
            frozenset({"write", "read"}), "auth:reference", PrincipalVerification.VERIFIED,
        ),
        business_operation_id=BusinessOperationId("business-a"),
    )


def context(version, *, populated=False):
    skill = NsoCodec.decode((ROOT / f"compatibility/v0_2_1/nso/ir-{version}-canonical/expected.nso").read_bytes())
    if populated:
        # Original immutable Oracle checkpoint includes frames, CHECK, EMIT,
        # resources and unrelated approval/WRITE/idempotency bindings.
        cp = ExecutionCheckpoint.from_bytes(bytes.fromhex(ROWS[version, "populated"][0]["saved"][0]))
        return CheckpointCoordinator().restore(cp, skill, execution_request(), Clock())
    ctx = ExecutionContext(skill, execution_request(), Clock())
    ctx.checks.append(CheckResult(
        "rule", CheckStatus.PASS, "ERROR", "reviewed", "condition", Presence.PRESENT,
        Completeness.COMPLETE, (), None,
    ))
    ctx.data_completeness = Completeness.COMPLETE
    return ctx


def request(ctx):
    return ApprovalRequest(
        ctx.tenant_id, ctx.identity.execution_id, ctx.identity.business_operation_id,
        "PROJECT_DEACTIVATE", ApprovalRequestId("request-a"), ctx.skill.skill_id,
        ctx.skill.skill_version, ctx.skill.semantic_hash, "write0001", "project.deactivate",
        PayloadHash("sha256:" + "b" * 64), "intent-a", RiskLevel.R2, "Review draft", None,
        {"line_count": 1}, None, DataClassification.INTERNAL,
    )


def evidence(ctx):
    return PreWriteEvidence(ValidationSummary.from_checks(tuple(ctx.checks)), **dict.fromkeys(CONTROLS, True))


class Captures(CheckpointCoordinator):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def capture(self, ctx):
        self.calls += 1
        return super().capture(ctx)


class Ports:
    def __init__(self, mode="ok"):
        self.mode = mode
        self.events = []
        self.saved = []
        self.published = {}
        self.publish_calls = 0

    def fail(self, mode):
        if self.mode == mode:
            self.mode = "ok"
            raise RuntimeError("synthetic transport failure")

    async def save(self, cp):
        self.events.append("save")
        self.fail("save-before")
        cp.verify()
        self.saved.append(cp)
        self.fail("save-after")

    async def publish(self, req):
        self.events.append("publish")
        self.publish_calls += 1
        self.fail("publish-before")
        prior = self.published.setdefault(req.approval_request_id, req)
        if prior != req:
            raise RuntimeError("ApprovalRequestId collision")
        self.fail("publish-after")


def suspend(ctx, req, ports, captures=None, ev=None):
    return asyncio.run(ApprovalSuspensionCoordinator(captures).suspend(
        ctx, req, ports, ports, evidence(ctx) if ev is None else ev,
    ))


def state(ctx):
    return _state_payload(ctx, ctx.checkpoint.checkpoint_version)


def map_ids(ctx):
    return tuple(id(getattr(ctx.checkpoint, name)) for name in MAPS) + (
        id(ctx.approvals.records), id(ctx.checks), id(ctx.outputs),
    )


@pytest.mark.parametrize("version", ["1-0", "1-1"])
@pytest.mark.parametrize("case", ["pass", "retry"])
def test_oracle_normal_result_checkpoint_and_state_bytes(version, case):
    ctx = context(version)
    req, ports, captures = request(ctx), Ports(), Captures()
    for expected in ROWS[version, case]:
        result = suspend(ctx, req, ports, captures)
        assert ["ok", result.result.to_data(), result.result.semantic_view(), result.checkpoint.to_bytes().hex()] == expected["outcome"]
        assert state(ctx).hex() == expected["state"]
        assert [cp.to_bytes().hex() for cp in ports.saved] == expected["saved"]
        assert ports.events == expected["events"]
        assert ports.publish_calls == expected["publish_calls"]
        assert [r.to_data() for _, r in sorted(ports.published.items())] == expected["published"]
        assert ctx.checkpoint.checkpoint_version == expected["version"]
        assert ctx.checkpoint.approval_request_published == expected["published_flag"]
    assert captures.calls == len(ROWS[version, case])


@pytest.mark.parametrize("version", ["1-0", "1-1"])
@pytest.mark.parametrize("published", [False, True])
@pytest.mark.parametrize("prior_version", [1, 2, 10**40])
@pytest.mark.parametrize("field", MAPS[1:])
@pytest.mark.parametrize("damage", ["missing", "none", "empty", "changed", "credential"])
def test_bad_retry_preserves_all_state_and_never_captures_saves_or_publishes(
    version, published, prior_version, field, damage,
):
    ctx = context(version, populated=True)
    req = request(ctx)
    ctx.checkpoint.checkpoint_version = prior_version
    ctx.checkpoint.approval_request_published = published
    target = getattr(ctx.checkpoint, field)
    if damage == "missing":
        del target[req.write_node_id]
    else:
        target[req.write_node_id] = {
            "none": None, "empty": "", "changed": "original-different-binding",
            "credential": "Bearer SYNTHETIC_TEST_ONLY",
        }[damage]
    before, identities = state(ctx), map_ids(ctx)
    captures, ports = Captures(), Ports()
    with pytest.raises(ValueError) as caught:
        suspend(ctx, req, ports, captures)
    assert str(caught.value) == (
        f"$.checkpoint.{field}: approval retry requires the original payload and intent bindings"
    )
    assert "SYNTHETIC_TEST_ONLY" not in str(caught.value)
    assert state(ctx) == before
    assert map_ids(ctx) == identities
    assert captures.calls == ports.publish_calls == 0
    assert ports.saved == ports.events == []
    assert ports.published == {}


@pytest.mark.parametrize("version", ["1-0", "1-1"])
@pytest.mark.parametrize("case", ["changed-payload", "changed-intent", "missing-payload", "missing-intent"])
def test_original_exception_observations_now_reject_before_rebinding(version, case):
    ctx, ports, captures = context(version), Ports(), Captures()
    req = request(ctx)
    first = suspend(ctx, req, ports, captures)
    original = EXCEPTIONS[version, case]
    assert first.checkpoint.to_bytes().hex() == original[0]["outcome"][3]
    assert state(ctx).hex() == original[0]["state"]
    if case == "changed-payload":
        req = replace(req, payload_hash=PayloadHash("sha256:" + "c" * 64))
    elif case == "changed-intent":
        req = replace(req, write_intent_hash="intent-b")
    else:
        target = ctx.checkpoint.payload_hashes_by_write_node if case == "missing-payload" else ctx.checkpoint.write_intent_hashes_by_write_node
        del target[req.write_node_id]
    before, identities = state(ctx), map_ids(ctx)
    with pytest.raises(ValueError, match="original payload and intent bindings"):
        suspend(ctx, req, ports, captures)
    assert state(ctx) == before
    assert map_ids(ctx) == identities
    assert captures.calls == len(ports.saved) == ports.publish_calls == len(ports.published) == 1
    assert ports.events == ["save", "publish"]
    assert ctx.checkpoint.checkpoint_version == 1
    # Preserve the original evidence of the bug; never rewrite old expectations.
    assert original[1]["version"] == 2
    assert original[1]["publish_calls"] == 2


@pytest.mark.parametrize("version", ["1-0", "1-1"])
@pytest.mark.parametrize("failure", ["save-before", "save-after", "publish-before", "publish-after"])
def test_partial_acceptance_keeps_staging_and_allows_identical_explicit_retry(version, failure):
    ctx = context(version)
    req, ports, captures = request(ctx), Ports(failure), Captures()
    with pytest.raises(RuntimeError, match="synthetic transport failure"):
        suspend(ctx, req, ports, captures)
    assert captures.calls == ctx.checkpoint.checkpoint_version == 1
    assert ctx.checkpoint.approval_request_published is False
    assert ctx.approvals.records[req.approval_id] is ApprovalStatus.PENDING
    assert ctx.checkpoint.payload_hashes_by_write_node[req.write_node_id] == req.payload_hash
    assert ctx.checkpoint.write_intent_hashes_by_write_node[req.write_node_id] == req.write_intent_hash
    assert len(ports.saved) == (0 if failure == "save-before" else 1)
    assert len(ports.published) == (1 if failure == "publish-after" else 0)
    assert ports.publish_calls == (1 if failure.startswith("publish") else 0)
    before, identities = state(ctx), map_ids(ctx)
    counts = captures.calls, len(ports.events), len(ports.saved), ports.publish_calls
    with pytest.raises(ValueError, match="original payload and intent bindings"):
        suspend(ctx, replace(req, write_intent_hash="changed-intent"), ports, captures)
    assert state(ctx) == before and map_ids(ctx) == identities
    assert (captures.calls, len(ports.events), len(ports.saved), ports.publish_calls) == counts
    result = suspend(ctx, req, ports, captures)
    assert ctx.checkpoint.checkpoint_version == result.checkpoint.checkpoint_version == 2
    assert ctx.checkpoint.approval_request_published is True
    assert len(ports.published) == 1
    assert ports.events[-2:] == ["save", "publish"]
    assert ports.publish_calls == (2 if failure.startswith("publish") else 1)


@pytest.mark.parametrize("version", ["1-0", "1-1"])
@pytest.mark.parametrize("published_before_failure", [False, True])
def test_restore_unpublished_checkpoint_recovers_same_request(version, published_before_failure):
    ctx = context(version)
    req = request(ctx)
    ports = Ports("publish-after" if published_before_failure else "publish-before")
    with pytest.raises(RuntimeError):
        suspend(ctx, req, ports)
    restored = CheckpointCoordinator().restore(ports.saved[0], ctx.skill, ctx.request, Clock())
    assert restored.checkpoint.approval_request_published is False
    before = state(restored)
    with pytest.raises(ValueError):
        suspend(restored, replace(req, payload_hash=PayloadHash("sha256:" + "c" * 64)), ports)
    assert state(restored) == before
    result = suspend(restored, req, ports)
    assert result.checkpoint.checkpoint_version == 2
    assert len(ports.published) == 1
    assert ports.publish_calls == 2


@pytest.mark.parametrize("version", ["1-0", "1-1"])
def test_rebinding_and_validation_precedence_remain_existing_value_errors(version):
    ctx, ports, captures = context(version, populated=True), Ports(), Captures()
    req = request(ctx)
    ctx.checkpoint.approval_request_ids_by_write_node[req.write_node_id] = "other-request"
    before = state(ctx)
    with pytest.raises(ValueError, match="another ApprovalRequestId"):
        suspend(ctx, req, ports, captures)
    assert state(ctx) == before
    if version == "1-1":
        with pytest.raises(ValueError, match="validation binding mismatch"):
            suspend(ctx, req, ports, captures, replace(evidence(ctx), validation=ValidationSummary.from_checks(())))
    with pytest.raises(ValueError, match="ApprovalRequest.tenant_id binding mismatch"):
        suspend(ctx, replace(req, tenant_id="another-tenant"), ports, captures)
    assert state(ctx) == before
    assert captures.calls == ports.publish_calls == 0
    assert ports.events == ports.saved == []
