"""PYH-S04: credential rejection precedes Audit effects and Result publication."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import asdict, is_dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import nsl.audit as audit_module
import nsl.cli as cli_module
import nsl.integration as integration_module
from nsl.audit import AuditEvent, AuditRecorder, InMemoryAuditSink, SnapshotRef, value_hash
from nsl.core import (
    STRING, ApprovalStatus, CheckStatus, CommitState, Completeness, DataClassification,
    ExecutionStatus, IdempotencyKey, Money, PayloadHash, PreWriteEligibility, Presence,
    TypeRef, ValueEnvelope, VerificationStatus, decode_value, encode_value,
)
from nsl.data_protection import (
    REDACTED, CredentialMaterialError, ensure_no_credential_material, redact_data,
)
from nsl.integration import IntegrationContractError, RuntimeResultEnvelope
from nsl.ir import NsoCodec, canonical_json
from nsl.replay import RecordingToolExecutor, create_replay_bundle
from nsl.runtime import ExecutionRequest, RuntimeEngine
from nsl.runtime_models import (
    ApprovalSummary, CheckResult, EmitRecord, ExecutionResult, ResourceUsage,
    RuntimeErrorInfo, SuspensionInfo, ValidationSummary, ValidationSummaryStatus,
    VerificationSummary, WriteSummary,
)
from nsl.security import DataHandlingPolicy, ExecutionPrincipal, PrincipalVerification
from nsl.tools import ToolContract, ToolContractCatalog, ToolResultEnvelope, tool_result_hash


ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC = "Bearer SYNTHETIC_TEST_ONLY"
SAFE = "ordinary business text"
POLICY = DataHandlingPolicy()
PRINCIPAL = ExecutionPrincipal(
    "tenant-a", "subject-a", "USER", frozenset({"reader", "reviewer"}),
    frozenset({"read", "nsl:skill:execute"}), "auth:reference", PrincipalVerification.VERIFIED,
)
AUDIT_ROWS = []
for line in (ROOT / "rust/crates/nsl-audit/tests/fixtures/audit-oracle.tsv").read_text().splitlines()[1:]:
    name, encoded = line.split("\t")
    AUDIT_ROWS.append((name, json.loads(bytes.fromhex(encoded))))
WIRE_ROWS = [json.loads(line) for line in
             (ROOT / "rust/crates/nsl-integration/tests/fixtures/wire-oracle.jsonl").read_text().splitlines()]
RESULT_ROWS = [row for row in WIRE_ROWS if row["kind"] == "result"]


def inflate(value):
    """Decode only the immutable fixture's test transport, including raw numbers."""
    if isinstance(value, dict):
        if set(value) == {"$raw_number"}:
            s = value["$raw_number"]
            return (float(s) if any(c in s for c in ".eE") or s in
                    {"NaN", "Infinity", "-Infinity"} else int(s))
        if set(value) == {"$pairs"}:
            return {k: inflate(v) for k, v in value["$pairs"]}
        if "$nsl" in value:
            kind, text = value["$nsl"], value["value"]
            return {"Decimal": lambda: Decimal(text),
                    "Money": lambda: Money(Decimal(text), value["currency"]),
                    "Date": lambda: date.fromisoformat(text),
                    "DateTime": lambda: datetime.fromisoformat(text)}[kind]()
        return {k: inflate(v) for k, v in value.items()}
    if isinstance(value, list):
        return [inflate(v) for v in value]
    return value


def observe_audit(row):
    kind, data = row["kind"], row["input"]
    if kind == "hash":
        value = inflate(data)
        material = asdict(value) if is_dataclass(value) else value
        return ["ok", value_hash(value), canonical_json(encode_value(material)).hex()]
    if kind == "redact":
        return ["ok", canonical_json(encode_value(redact_data(inflate(data)))).hex()]
    if kind == "create":
        args = deepcopy(data)
        args["classification"] = DataClassification(args["classification"])
        args["payload"] = inflate(args["payload"])
        event = AuditEvent.create(**args)
        event.verify()
        return ["ok", canonical_json(event.to_data()).hex()]
    if kind == "decode":
        return ["ok", canonical_json(AuditEvent.from_data(inflate(data)).to_data()).hex()]
    sink = InMemoryAuditSink()
    config = deepcopy(data.get("correlation", {}))
    principal = config.pop("principal", None)
    if principal is not None:
        config["principal"] = replace(PRINCIPAL, **principal, verification=PrincipalVerification.UNVERIFIED)
    policy = deepcopy(data.get("policy", {}))
    if "max_trace_classification" in policy:
        policy["max_trace_classification"] = DataClassification(policy["max_trace_classification"])
    recorder = AuditRecorder(sink, DataHandlingPolicy(**policy), **config)
    for item in data["events"]:
        snapshot = item.get("snapshot")
        if snapshot is not None:
            snapshot = SimpleNamespace(**{**snapshot, "classification": DataClassification(snapshot["classification"])})
        recorder.emit(item.get("event_type", "TEST"), inflate(item.get("payload", {})),
                      DataClassification(item.get("classification", "INTERNAL")),
                      secure_snapshot_ref=snapshot,
                      redacted_metadata=None if "metadata" not in item else inflate(item["metadata"]))
    return ["ok", [canonical_json(e.to_data()).hex() for e in sink.events],
            recorder.sequence, recorder.previous_event_hash]


@pytest.mark.parametrize(("name", "row"), AUDIT_ROWS, ids=[name for name, _ in AUDIT_ROWS])
def test_pyh_04_all_216_audit_observations_keep_normal_bytes_and_number_policy(name, row):
    if row["approved_difference"] == "audit-metadata-credential":
        with pytest.raises(CredentialMaterialError) as error:
            observe_audit(row)
        assert row["rust_error_path"] in str(error.value)
        assert "SYNTHETIC_AUDIT_SENTINEL" not in str(error.value)
        assert row["oracle"][0] == "ok"
        return
    try:
        result = observe_audit(row)
    except ValueError as error:
        result = ["error", type(error).__name__]
    assert result == row["oracle"]


def restore_result(data):
    """Construct native models from original result observations, not a new decoder."""
    args = deepcopy(data)
    args.pop("schema_version")
    args["status"] = ExecutionStatus(args["status"])
    args["completeness"] = Completeness(args["completeness"])
    args["resources"] = ResourceUsage(**args["resources"])
    args["error"] = None if args["error"] is None else RuntimeErrorInfo(**args["error"])
    args["checks"] = tuple(CheckResult(**{
        **c, "status": CheckStatus(c["status"]), "presence": Presence(c["presence"]),
        "completeness": Completeness(c["completeness"]), "provenance_refs": tuple(c["provenance_refs"]),
    }) for c in args["checks"])
    args["outputs"] = tuple(EmitRecord({f["name"]: ValueEnvelope(
        decode_value(f["value"]), TypeRef.from_data(f["type"]), Presence(f["presence"]),
        Completeness(f["completeness"]), DataClassification(f["classification"]), tuple(f["provenance_refs"]),
    ) for f in record["fields"]}) for record in args["outputs"])
    if "validation" in args:
        constructors = {
            "validation": (ValidationSummary, {"status": ValidationSummaryStatus,
                "failed_check_ids": tuple, "unknown_check_ids": tuple}),
            "approval": (ApprovalSummary, {"status": ApprovalStatus}),
            "write": (WriteSummary, {"commit_state": CommitState,
                "idempotency_key": IdempotencyKey, "payload_hash": PayloadHash}),
            "verification": (VerificationSummary, {"status": VerificationStatus}),
            "suspension": (SuspensionInfo, {}),
        }
        for field, (constructor, conversions) in constructors.items():
            value = args[field]
            if value is not None:
                args[field] = constructor(**{k: conversions[k](v) if k in conversions else v for k, v in value.items()})
        if args["pre_write_eligibility"] is not None:
            args["pre_write_eligibility"] = PreWriteEligibility(args["pre_write_eligibility"])
    return ExecutionResult(**args)


SURFACES = ("data", "json", "semantic", "envelope-data", "envelope-json", "envelope-bytes")


def project(result, surface):
    return {
        "data": result.to_data, "json": result.to_json, "semantic": result.semantic_view,
        "envelope-data": RuntimeResultEnvelope(result).to_data,
        "envelope-json": RuntimeResultEnvelope(result).to_json,
        "envelope-bytes": RuntimeResultEnvelope(result).to_bytes,
    }[surface]()


@pytest.mark.parametrize("row", RESULT_ROWS, ids=lambda row: row["name"])
@pytest.mark.parametrize("surface", SURFACES)
def test_pyh_04_all_51_frozen_results_at_every_public_projection(row, surface):
    result = restore_result(row["result"])
    before = repr(result)
    if row["rust_rejection_path"] is not None:
        error_type = IntegrationContractError if surface.startswith("envelope-") else CredentialMaterialError
        with pytest.raises(error_type) as error:
            project(result, surface)
        assert "SYNTHETIC_TEST_ONLY" not in str(error.value)
        assert "$" in str(error.value)
        assert not hasattr(error.value, "code")
        assert repr(result) == before
        return
    actual = project(result, surface)
    expected_envelope = {"format": "NEX-NSL-RUNTIME-RESULT", "schema_version": "1.0", "runtime_result": row["result"]}
    if surface == "semantic":
        expected = {k: v for k, v in row["result"].items()
                    if k not in {"schema_version", "execution_id", "outputs", "checks"}}
        expected["checks"] = [{k: v for k, v in c.items() if k != "provenance_refs"} for c in row["result"]["checks"]]
        expected["outputs"] = [{f["name"]: f["value"] for f in record["fields"]} for record in row["result"]["outputs"]]
        assert actual == expected
    elif surface in {"data", "envelope-data"}:
        assert actual == (row["result"] if surface == "data" else expected_envelope)
    else:
        actual = actual.encode() if isinstance(actual, str) else actual
        assert actual == canonical_json(row["result"] if surface == "json" else expected_envelope)
    raw = RuntimeResultEnvelope(result).to_bytes()
    assert len(raw) == row["expected"]["size"] and sha256(raw).hexdigest() == row["expected"]["sha256"]
    assert repr(result) == before


AUDIT_FIELDS = ("execution_id", "skill_id", "skill_version", "semantic_hash", "runtime_version",
                "tenant_id", "subject_id", "auth_context_ref", "previous_event_hash",
                "event_type", "snapshot_ref", "snapshot_hash")


@pytest.mark.parametrize("field", AUDIT_FIELDS)
@pytest.mark.parametrize("maximum", [DataClassification.PUBLIC, DataClassification.RESTRICTED])
def test_pyh_04_audit_rejects_metadata_before_hash_sink_and_state(field, maximum, monkeypatch):
    sink = InMemoryAuditSink()
    recorder = AuditRecorder(sink, DataHandlingPolicy(max_trace_classification=maximum))
    recorder.emit("FIRST", {})
    before = (recorder.sequence, recorder.previous_event_hash, list(sink.events))
    monkeypatch.setattr(audit_module, "value_hash", lambda value: pytest.fail("hash must not be computed"))
    event_type, snapshot = "NEXT", None
    if field == "event_type":
        event_type = SYNTHETIC
    elif field.startswith("snapshot_"):
        snapshot = SnapshotRef("snapshot-1", "tenant-a", DataClassification.RESTRICTED, "sha256:opaque")
        snapshot = replace(snapshot, **{("snapshot_id" if field == "snapshot_ref" else "value_hash"): SYNTHETIC})
    else:
        setattr(recorder, field, SYNTHETIC)
    with pytest.raises(CredentialMaterialError) as error:
        recorder.emit(event_type, {"nested": [1]}, DataClassification.CONFIDENTIAL, secure_snapshot_ref=snapshot)
    assert f"$.{field}" in str(error.value) and "SYNTHETIC_TEST_ONLY" not in str(error.value)
    assert recorder.sequence == before[0] and sink.events == before[2]
    # The deliberately corrupted previous reference is the caller's mutation;
    # rejection must preserve that exact value, not restore or advance it.
    assert recorder.previous_event_hash == (SYNTHETIC if field == "previous_event_hash" else before[1])


MASKED = [REDACTED, "token=[REDACTED]",
          "Bearer [REDACTED]", "token=[REDACTED]; NSL_MASKED_REFERENCE NSL_MASKED_REFERENCE_"]
# Rust's exact projection comparison also rejects quoting that redaction would
# remove; this is not an additional allowance for arbitrary mask spellings.
UNSAFE_MASKS = ['password="[REDACTED]"', "token=[REDACTED]tail", "token=prefix[REDACTED]", "token=[REDACTE]",
                "token=NSL_MASKED_REFERENCE", "Bearer SYNTHETIC_TEST_ONLY [REDACTED]",
                "token=[REDACTED]; password=SYNTHETIC_TEST_ONLY"]


@pytest.mark.parametrize("value", MASKED + UNSAFE_MASKS)
def test_pyh_04_audit_complete_masks_are_preserved_and_partial_or_forged_masks_rejected(value):
    sink = InMemoryAuditSink()
    recorder = AuditRecorder(sink, POLICY, execution_id=value)
    if value in UNSAFE_MASKS:
        with pytest.raises(CredentialMaterialError):
            recorder.emit("TEST", {})
        assert recorder.sequence == 0 and recorder.previous_event_hash is None and sink.events == []
    else:
        recorder.emit("TEST", {})
        assert sink.events[0].execution_id == value
        sink.events[0].verify()
        assert AuditEvent.from_data(sink.events[0].to_data()) == sink.events[0]


@pytest.mark.parametrize("field", ["execution_id", "event_type", "tenant_id", "previous_event_hash", "event_hash"])
@pytest.mark.parametrize("boundary", ["create", "verify", "encode", "decode"])
def test_pyh_04_direct_audit_models_cannot_bypass_metadata_guards(field, boundary, monkeypatch):
    sink = InMemoryAuditSink()
    AuditRecorder(sink, POLICY).emit("TEST", {})
    event = sink.events[0]
    data = event.to_data()
    data[field] = SYNTHETIC
    monkeypatch.setattr(audit_module, "value_hash", lambda _: pytest.fail("hash must follow credential screening"))
    with pytest.raises(CredentialMaterialError):
        if boundary == "create":
            data.pop("schema_version")
            data.pop("event_hash")
            # event_hash is generated; exercise the opaque previous reference
            # when this particular boundary has no event_hash input.
            if field == "event_hash":
                data["previous_event_hash"] = SYNTHETIC
            data["classification"] = DataClassification(data["classification"])
            AuditEvent.create(**data)
        elif boundary == "decode":
            AuditEvent.from_data(data)
        elif boundary == "verify":
            replace(event, **{field: SYNTHETIC}).verify()
        else:
            replace(event, **{field: SYNTHETIC}).to_data()


def test_pyh_04_nonstring_metadata_reuses_core_and_never_exposes_nested_key_material():
    recorder = AuditRecorder(InMemoryAuditSink(), POLICY)
    recorder.execution_id = {SYNTHETIC: "safe"}
    with pytest.raises(CredentialMaterialError) as error:
        recorder.emit("TEST", {})
    assert "SYNTHETIC_TEST_ONLY" not in str(error.value) and REDACTED in str(error.value)


@pytest.mark.parametrize("accepted", [False, True])
def test_pyh_04_sink_failure_does_not_advance_state_or_infer_nonacceptance(accepted):
    class Sink:
        calls = 0
        events = []

        def append(self, event):
            self.calls += 1
            if accepted:
                self.events.append(event)
            raise OSError("synthetic adapter failure")

    sink = Sink()
    recorder = AuditRecorder(sink, POLICY)
    with pytest.raises(OSError):
        recorder.emit("TEST", {})
    assert sink.calls == 1 and len(sink.events) == int(accepted)
    assert recorder.sequence == 0 and recorder.previous_event_hash is None


@pytest.mark.parametrize("surface", SURFACES)
def test_pyh_04_mutated_nested_result_is_rechecked_and_committed_state_is_preserved(surface):
    row = next(r for r in RESULT_ROWS if r["name"] == "extensions-VERIFIED")
    result = restore_result(row["result"])
    mutable = {"nested": [SAFE]}
    result = replace(result, outputs=(EmitRecord({"value": ValueEnvelope.complete(mutable, STRING)}),))
    project(result, surface)
    mutable["nested"][0] = SYNTHETIC
    before = repr(result)
    with pytest.raises(IntegrationContractError if surface.startswith("envelope-") else CredentialMaterialError):
        project(result, surface)
    assert repr(result) == before
    assert result.write.commit_state is CommitState.COMMITTED
    assert result.verification.status is VerificationStatus.VERIFIED


@pytest.mark.parametrize("field", ["format", "schema_version"])
def test_pyh_04_entire_integration_wire_is_screened_before_canonical_encoding(field, monkeypatch):
    result = restore_result(RESULT_ROWS[0]["result"])
    constant = "NEX_RUNTIME_RESULT_FORMAT" if field == "format" else "NEX_RUNTIME_RESULT_SCHEMA_VERSION"
    monkeypatch.setattr(integration_module, constant, SYNTHETIC)
    monkeypatch.setattr(integration_module, "_bounded_canonical_json", lambda *_: pytest.fail("bytes must not be encoded"))
    with pytest.raises(IntegrationContractError) as error:
        RuntimeResultEnvelope(result).to_bytes()
    assert "SYNTHETIC_TEST_ONLY" not in str(error.value) and f"$.{field}" in str(error.value)


@pytest.mark.parametrize("surface", SURFACES)
@pytest.mark.parametrize("location", ["validation", "approval", "write", "verification", "suspension", "type"])
def test_pyh_04_result_extensions_and_type_metadata_are_screened_at_publication(location, surface):
    result = restore_result(next(r["result"] for r in RESULT_ROWS if r["name"] == "extensions-VERIFIED"))
    if location == "validation":
        result = replace(result, validation=ValidationSummary(ValidationSummaryStatus.HAS_FAIL, 1, 0, 1, 0, (SYNTHETIC,), ()))
    elif location == "type":
        result = replace(result, outputs=(EmitRecord({"value": ValueEnvelope.complete(
            SAFE, TypeRef("record", name=SYNTHETIC, fields=(("inner", STRING),)),
        )}),))
    else:
        field = {"approval": "approval_id", "write": "business_reference",
                 "verification": "evidence_ref", "suspension": "reason"}[location]
        # Model constructors already screen most extensions. Simulate a faulty
        # dependency's post-admission mutation to prove the final screen remains.
        object.__setattr__(getattr(result, location), field, SYNTHETIC)
    before = repr(result)
    with pytest.raises(IntegrationContractError if surface.startswith("envelope-") else CredentialMaterialError) as error:
        project(result, surface)
    assert "SYNTHETIC_TEST_ONLY" not in str(error.value) and repr(result) == before


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_pyh_04_existing_eight_mib_result_boundary_remains_inclusive(offset):
    base = restore_result(RESULT_ROWS[0]["result"])
    base = replace(base, outputs=(EmitRecord({"value": ValueEnvelope.complete("", STRING)}),))
    header = len(RuntimeResultEnvelope(base).to_bytes())
    target = integration_module.MAX_INTEGRATION_DOCUMENT_BYTES + offset
    value = "x" * (target - header)
    result = replace(base, outputs=(EmitRecord({"value": ValueEnvelope.complete(value, STRING)}),))
    if offset <= 0:
        assert len(RuntimeResultEnvelope(result).to_bytes()) == target
    else:
        with pytest.raises(IntegrationContractError, match="8 MiB"):
            RuntimeResultEnvelope(result).to_bytes()


class Provider:
    def __init__(self, value):
        self.value, self.calls = value, 0

    async def execute(self, request):
        self.calls += 1
        return ToolResultEnvelope(request.invocation_id, request.tool_id, request.tool_version,
            self.value, STRING, Presence.PRESENT, Completeness.COMPLETE,
            DataClassification.PUBLIC, tool_result_hash(self.value))


def runtime_case(language, sensitive):
    row = next(r for r in RESULT_ROWS if r["name"] == f"runtime-{language}-{sensitive}")
    skill = NsoCodec.decode(bytes.fromhex(row["nso_hex"]))
    catalog = ToolContractCatalog((ToolContract("TEST.READ", "1.0.0", "READ", (), STRING, "read", DataClassification.PUBLIC),))
    provider = Provider(SYNTHETIC if sensitive else SAFE)
    request = ExecutionRequest("exec-a", {}, {}, PRINCIPAL, POLICY)
    audit = InMemoryAuditSink()
    result = asyncio.run(RuntimeEngine(catalog).execute(skill, request, provider, audit))
    return row, skill, catalog, provider, request, audit, result


@pytest.mark.parametrize("language", ["0.1", "0.2"])
@pytest.mark.parametrize("sensitive", [False, True])
def test_pyh_04_real_runtime_keeps_execution_and_read_counts_but_blocks_unsafe_result(language, sensitive):
    row, _, _, provider, _, audit, result = runtime_case(language, sensitive)
    assert result.status is ExecutionStatus.COMPLETED and provider.calls == 1
    assert result.resources.tool_calls == 1
    assert "SYNTHETIC_TEST_ONLY" not in repr(audit.events)
    if sensitive:
        for surface in SURFACES:
            with pytest.raises(IntegrationContractError if surface.startswith("envelope-") else CredentialMaterialError):
                project(result, surface)
    else:
        raw = RuntimeResultEnvelope(result).to_bytes()
        assert sha256(raw).hexdigest() == row["expected"]["sha256"]
    assert provider.calls == 1 and result.status is ExecutionStatus.COMPLETED


def test_pyh_04_replay_evidence_cannot_serialize_an_unsafe_result_or_issue_another_read():
    _, skill, catalog, provider, request, _, result = runtime_case("0.1", True)
    class Snapshots:
        puts = 0

        def put(self, *args, **kwargs):
            self.puts += 1
            return SnapshotRef(f"snapshot-{self.puts}", "tenant-a", DataClassification.PUBLIC, "sha256:opaque")

    snapshots = Snapshots()
    recorder = RecordingToolExecutor(provider, snapshots, POLICY, catalog=catalog)
    with pytest.raises(CredentialMaterialError):
        create_replay_bundle(skill, request, result, recorder, snapshots)
    assert snapshots.puts == 0 and recorder.calls == [] and provider.calls == 1


@pytest.mark.parametrize("sensitive", [False, True])
def test_pyh_04_cli_maps_serializer_rejection_without_stdout_or_result_file(sensitive, tmp_path, monkeypatch):
    _, _, _, _, _, _, result = runtime_case("0.1", sensitive)
    # Use an actual CLI compile/principal path and an injected READ result from
    # the real Runtime above, rather than a credential-bearing fixture document.
    from tests.test_command_line_interface import VALID_SOURCE, PRINCIPAL as CLI_PRINCIPAL
    program, principal = tmp_path / "skill.ns", tmp_path / "principal.json"
    program.write_text(VALID_SOURCE, encoding="utf-8")
    principal.write_text(json.dumps(CLI_PRINCIPAL), encoding="utf-8")
    async def execute(*args, **kwargs):
        return SimpleNamespace(result=result, audit=InMemoryAuditSink(), timing=None)
    monkeypatch.setattr(cli_module, "execute_skill", execute)
    stdout, stderr = StringIO(), StringIO()
    target, audit_target = tmp_path / "result.json", tmp_path / "audit.jsonl"
    code = cli_module.main(["run", str(program), "--principal", str(principal),
        "--result-out", str(target), "--audit-out", str(audit_target)], stdout=stdout, stderr=stderr)
    if sensitive:
        assert code == cli_module.CLIExitCode.VALIDATION_ERROR
        assert stdout.getvalue() == "" and not target.exists() and not audit_target.exists()
        assert json.loads(stderr.getvalue())["error"]["code"] == "CLI_VALIDATION_ERROR"
        assert "SYNTHETIC_TEST_ONLY" not in stderr.getvalue()
    else:
        assert code == cli_module.CLIExitCode.SUCCESS and stderr.getvalue() == ""
        assert target.exists() and audit_target.exists()


def test_pyh_04_global_core_policy_and_audit_number_policy_are_not_relaxed_or_expanded():
    with pytest.raises(CredentialMaterialError):
        ensure_no_credential_material("token=[REDACTED]", "ordinary Core surface")
    for value in [1.25, -0.0, float("nan"), float("inf"), float("-inf")]:
        sink = InMemoryAuditSink()
        AuditRecorder(sink, POLICY).emit("NUMBER", {"nested": [value]})
        assert len(sink.events) == 1
    # The Audit-only exception must not relax the approved complete Result screen.
    base = restore_result(RESULT_ROWS[0]["result"])
    with pytest.raises(CredentialMaterialError):
        replace(base, error=RuntimeErrorInfo("NSL-E8002", "RUNTIME", "token=[REDACTED]")).to_data()
