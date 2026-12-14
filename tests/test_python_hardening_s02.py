"""PYH-S02: real public preparation paths, frozen bytes, and synthetic ports."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from copy import copy, deepcopy
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import pickle
from threading import Barrier, Lock

import pytest

from tests import test_v0_2_write_execution as fixtures
from nsl.api import PreparedWriteCall, WriteCallPreparation, WritePreparationKind
from nsl.core import PreWriteEligibility, ValueEnvelope, encode_value
from nsl.idempotency import (
    IdempotencyConflictError,
    IdempotencyCoordinator,
    IdempotencyDisposition,
    IdempotencyReservation,
    ProviderIdempotencyEvidence,
)
from nsl.ir import canonical_json
from nsl.validation import WriteGuardDecision, WriteEligibilityError
from nsl.write_execution import (
    CommitAwareWriteExecutor,
    ProviderInvocationUncertainError,
    TrustedCommitAwareWriteExecutor,
    TrustedWriteExecutionCoordinator,
    WriteAttemptRecord,
    WriteCallRequestBuilder,
    WriteExecutionCoordinator,
    WriteExecutionError,
    WriteOutcomeCoordinator,
)
from nsl.write_intent import compute_payload_hash, compute_write_intent_hash


ROOT = Path(__file__).resolve().parents[1]
NOW = fixtures.NOW
DISPOSITIONS = (
    (IdempotencyDisposition.CREATED, None, WritePreparationKind.CREATED),
    (IdempotencyDisposition.CREATED, "result:created", WritePreparationKind.CREATED),
    (IdempotencyDisposition.REUSED, None, WritePreparationKind.PENDING),
    (IdempotencyDisposition.REUSED, "result:original", WritePreparationKind.REUSED),
)


def _values(disposition=IdempotencyDisposition.CREATED, reference=None):
    intent = fixtures._intent()
    contract = fixtures._contract_evidence()
    return dict(
        intent=intent,
        context=fixtures._context(),
        contract_evidence=contract,
        reservation=replace(fixtures._reservation(intent, contract),
                            disposition=disposition, business_result_ref=reference),
        approval_request_id="approval-request-0053",
        invocation_id="invoke-0053",
        business_preconditions=fixtures._precondition(intent, contract),
        trace_refs=("trace:0053",),
    )


def _plain(value):
    if isinstance(value, ValueEnvelope):
        return dict(value=encode_value(_thaw(value.value)),
                    type=value.type_info.to_data(), presence=value.presence,
                    completeness=value.completeness, classification=value.classification,
                    provenance_refs=list(value.provenance_refs))
    if is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _thaw(value):
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw(v) for v in value]
    return value


def _oracle(label):
    fixture = ROOT / "rust/crates/nsl-write/tests/fixtures/write-requested-dispositions-oracle.tsv"
    for line in fixture.read_text().splitlines():
        if not line.startswith("#"):
            name, raw_input, raw_result = line.split("\t")
            if name == label:
                return json.loads(bytes.fromhex(raw_result))[1]
    raise AssertionError(label)


def _execute(prepared, context, events, *, evidence=None, provider=None):
    return WriteExecutionCoordinator(
        provider or fixtures._WritePort(events),
        evidence or fixtures._EvidencePort(events),
    ).execute(
        prepared=prepared, context=context, requested_at=NOW,
        decision=WriteGuardDecision(PreWriteEligibility.ALLOWED),
    )


@pytest.mark.parametrize(("disposition", "reference", "kind"), DISPOSITIONS)
def test_pyh_02_preparation_branches_and_original_created_bytes(disposition, reference, kind):
    values = _values(disposition, reference)
    prep = WriteCallRequestBuilder().build(**values)
    assert isinstance(prep, WriteCallPreparation)
    assert prep.kind is kind
    assert prep.reservation is values["reservation"]
    assert prep.reservation.business_result_ref == reference
    assert "tenant-a" not in repr(prep)
    events = []
    if kind is WritePreparationKind.CREATED:
        prepared = prep.require_created()
        result = asyncio.run(_execute(prepared, values["context"], events))
        label = "CREATED-None" if reference is None else "CREATED-result:created"
        expected = _oracle(label)
        assert canonical_json(_plain(prepared.request)) == canonical_json(expected["request"])
        assert result == expected["result"]
        assert events == expected["events"]
        record = WriteAttemptRecord.from_request(prepared.request, NOW)
        original = expected["request"]
        keys = ("tenant_id", "execution_id", "business_operation_id", "invocation_id",
                "node_id", "tool_id", "contract_hash", "approval_request_id",
                "idempotency_key", "payload_hash", "write_intent_hash")
        material = {k: original[k] for k in keys}
        material.update(precondition_evidence_id=original["business_preconditions"]["evidence_id"],
                        requested_at=NOW.isoformat())
        assert record.record_hash == "sha256:" + sha256(
            b"NSL-WRITE-REQUESTED-V1\0" + canonical_json(material)
        ).hexdigest()
    else:
        assert prep.prepared is None
        with pytest.raises(WriteExecutionError, match="does not permit"):
            prep.require_created()
        with pytest.raises(TypeError, match="prepared"):
            asyncio.run(_execute(prep, values["context"], events))
        assert events == []
        assert values["context"].checkpoint.write_request_durable is False


def test_pyh_02_conflict_rejected_without_state_or_new_evidence():
    values = _values(IdempotencyDisposition.CONFLICT)
    before = dict(values["context"].idempotency.keys_by_write_node)
    with pytest.raises(IdempotencyConflictError) as error:
        WriteCallRequestBuilder().build(**values)
    assert error.value.detail_code == "IDEMPOTENCY_CONFLICT"
    assert values["context"].idempotency.keys_by_write_node == before
    assert values["context"].checkpoint.write_request_durable is False
    assert _oracle("CONFLICT-None")["provider_calls"] == 1  # preserved old defect


@pytest.mark.parametrize(("disposition", "reference"), [
    (IdempotencyDisposition.REUSED, None),
    (IdempotencyDisposition.REUSED, "result:original"),
    (IdempotencyDisposition.CONFLICT, None),
])
@pytest.mark.parametrize("field", [
    "tenant_id", "business_operation_id", "write_node_id", "tool_id",
    "contract_hash", "payload_hash",
])
def test_pyh_02_foreign_reservation_rejected_before_noncreated_handoff(
    disposition, reference, field,
):
    values = _values(disposition, reference)
    bad = "sha256:" + "e" * 64 if field.endswith("hash") else "other"
    values["reservation"] = replace(
        values["reservation"],
        evidence=replace(values["reservation"].evidence, **{field: bad}),
    )
    with pytest.raises(WriteExecutionError, match="binding mismatch"):
        WriteCallRequestBuilder().build(**values)
    assert values["context"].checkpoint.write_request_durable is False


@pytest.mark.parametrize("field", [
    "context", "contract_evidence", "business_preconditions",
    "approval_request_id", "invocation_id", "trace_refs",
])
def test_pyh_02_reuse_does_not_bypass_other_existing_admission(field):
    values = _values(IdempotencyDisposition.REUSED, "result:original")
    if field == "context":
        values[field] = fixtures._context(tenant_id="foreign")
    elif field == "contract_evidence":
        values[field] = replace(values[field], tool_id="FOREIGN.TOOL")
    elif field == "business_preconditions":
        values[field] = replace(values[field], payload_hash="sha256:" + "e" * 64)
    elif field == "trace_refs":
        values[field] = ("Bearer synthetic-only",)
    else:
        values[field] = ""
    with pytest.raises((ValueError, WriteExecutionError)):
        WriteCallRequestBuilder().build(**values)


@pytest.mark.parametrize("boundary", ["invocation", "trusted", "commit", "trusted_commit"])
@pytest.mark.parametrize("value_kind", ["raw", "reused", "pending", "none"])
def test_pyh_02_all_live_boundaries_reject_noncreated_inputs(boundary, value_kind):
    values = _values()
    created = WriteCallRequestBuilder().build(**values).require_created()
    if value_kind == "raw":
        invalid = created.request
    elif value_kind in {"reused", "pending"}:
        invalid = WriteCallRequestBuilder().build(
            **_values(IdempotencyDisposition.REUSED,
                      "result:original" if value_kind == "reused" else None)
        )
    else:
        invalid = None
    events = []
    outcomes = fixtures._OutcomePort(events)
    invocation = WriteExecutionCoordinator(fixtures._WritePort(events), fixtures._EvidencePort(events))
    trusted = TrustedWriteExecutionCoordinator(invocation)
    target = {"invocation": invocation, "trusted": trusted,
              "commit": CommitAwareWriteExecutor(invocation, WriteOutcomeCoordinator(outcomes)),
              "trusted_commit": TrustedCommitAwareWriteExecutor(
                  trusted, WriteOutcomeCoordinator(outcomes))}[boundary]
    arguments = dict(prepared=invalid, context=values["context"], requested_at=NOW,
                     decision=WriteGuardDecision(PreWriteEligibility.ALLOWED))
    if "trusted" in boundary:
        arguments.update(artifact=object(), profile=object(), trust_checked_at=NOW)
    if "commit" in boundary:
        arguments["recorded_at"] = NOW
    with pytest.raises(TypeError, match="prepared"):
        asyncio.run(target.execute(**arguments))
    assert events == outcomes.records == []


def test_pyh_02_handoff_is_immutable_copy_shared_and_not_serializable():
    values = _values()
    preparation = WriteCallRequestBuilder().build(**values)
    prepared = preparation.require_created()
    assert copy(prepared) is deepcopy(prepared) is prepared
    assert deepcopy(preparation).require_created() is prepared
    assert repr(prepared) == "<PreparedWriteCall>"
    for cls in (PreparedWriteCall, WriteCallPreparation):
        with pytest.raises(TypeError, match="request builder"):
            cls()
    with pytest.raises(FrozenInstanceError):
        prepared.request = fixtures._request()
    with pytest.raises(FrozenInstanceError):
        preparation.prepared = None
    with pytest.raises(TypeError, match="cannot be serialized"):
        pickle.dumps(prepared)
    events = []
    asyncio.run(_execute(copy(prepared), values["context"], events))
    with pytest.raises(WriteExecutionError, match="consumed"):
        asyncio.run(_execute(deepcopy(prepared), values["context"], events))
    assert events == ["WRITE_REQUESTED", "PROVIDER_WRITE"]


def test_pyh_02_guard_and_context_rejection_preserve_unused_preparation():
    values = _values()
    prepared = WriteCallRequestBuilder().build(**values).require_created()
    events = []
    invocation = WriteExecutionCoordinator(fixtures._WritePort(events), fixtures._EvidencePort(events))
    with pytest.raises(WriteEligibilityError):
        asyncio.run(invocation.execute(
            prepared=prepared, context=values["context"], requested_at=NOW,
            decision=WriteGuardDecision(PreWriteEligibility.BLOCKED, "DENIED"),
        ))
    with pytest.raises(WriteExecutionError, match="tenant"):
        asyncio.run(_execute(prepared, fixtures._context(tenant_id="foreign"), events))
    assert events == []
    asyncio.run(_execute(prepared, values["context"], events))
    assert events == ["WRITE_REQUESTED", "PROVIDER_WRITE"]


@pytest.mark.parametrize("count", [0, 1, 2, 8, 32])
def test_pyh_02_one_preparation_is_consumed_atomically_across_threads(count):
    values = _values()
    prepared = WriteCallRequestBuilder().build(**values).require_created()
    events = []
    barrier = Barrier(count) if count else None

    def run(_):
        barrier.wait()
        try:
            asyncio.run(_execute(prepared, values["context"], events))
            return "invoked"
        except WriteExecutionError as error:
            assert "consumed" in str(error)
            return "blocked"

    with ThreadPoolExecutor(max_workers=max(1, count)) as pool:
        results = list(pool.map(run, range(count)))
    assert results.count("invoked") == min(1, count)
    assert events.count("WRITE_REQUESTED") == events.count("PROVIDER_WRITE") == min(1, count)


class AtomicReservationPort:
    """Synthetic in-memory storage; no production durability claim."""

    def __init__(self):
        self.lock = Lock()
        self.records = {}

    async def reserve(self, evidence):
        with self.lock:
            existing = self.records.get(evidence.idempotency_key)
            if existing is None:
                self.records[evidence.idempotency_key] = evidence
                kind = IdempotencyDisposition.CREATED
            elif existing.payload_hash == evidence.payload_hash:
                kind = IdempotencyDisposition.REUSED
            else:
                kind = IdempotencyDisposition.CONFLICT
            return IdempotencyReservation(kind, evidence)


def _different_payload(intent):
    arguments = {"detail": ValueEnvelope.complete(
        {"amount": Decimal("84001")}, intent.canonical_arguments["detail"].type_info,
        intent.canonical_arguments["detail"].classification,
    )}
    payload = compute_payload_hash(arguments)
    return replace(intent, canonical_arguments=arguments, payload_hash=payload,
                   write_intent_hash=compute_write_intent_hash(
                       skill_semantic_hash=intent.skill_semantic_hash,
                       write_node_id=intent.node_id, tool_id=intent.tool_id, payload_hash=payload))


@pytest.mark.parametrize("count", [0, 1, 7, 8, 9, 32])
@pytest.mark.parametrize("competing_payloads", [False, True])
def test_pyh_02_real_coordinator_atomic_duplicates_and_payload_conflicts(count, competing_payloads):
    port = AtomicReservationPort()
    events = []
    barrier = Barrier(count) if count else None
    contract = fixtures._tool_contract()

    def run(index):
        intent = fixtures._intent()
        if competing_payloads and index % 2:
            intent = _different_payload(intent)
        context = fixtures._context()
        barrier.wait()

        async def execute():
            try:
                reservation = await IdempotencyCoordinator(port).reserve(
                    intent=intent, context=context, contract=contract,
                    provider_evidence=ProviderIdempotencyEvidence(
                        contract.tool_id, contract.contract_hash, "PROVIDER_DEFINED",
                        "provider:synthetic", NOW, NOW + timedelta(days=30), True),
                    now=NOW, required_until=NOW + timedelta(days=7),
                )
            except IdempotencyConflictError:
                assert context.idempotency.keys_by_write_node == {}
                return "conflict"
            values = _values()
            values.update(intent=intent, context=context, reservation=reservation,
                          business_preconditions=fixtures._precondition(
                              intent, values["contract_evidence"]))
            prep = WriteCallRequestBuilder().build(**values)
            if prep.kind is WritePreparationKind.CREATED:
                await _execute(prep.require_created(), context, events)
            else:
                assert prep.kind is WritePreparationKind.PENDING
            return prep.kind.value

        return asyncio.run(execute())

    with ThreadPoolExecutor(max_workers=max(1, count)) as pool:
        results = list(pool.map(run, range(count)))
    assert results.count("CREATED") == min(1, count)
    assert events.count("WRITE_REQUESTED") == events.count("PROVIDER_WRITE") == min(1, count)
    assert len(port.records) == min(1, count)
    if count > 1 and competing_payloads:
        assert "conflict" in results
    else:
        assert "conflict" not in results


@pytest.mark.parametrize("phase", ["before_acceptance", "after_acceptance", "provider_ack_lost"])
def test_pyh_02_uncertain_acceptance_or_ack_does_not_repeat_write(phase):
    values = _values()
    prep = WriteCallRequestBuilder().build(**values).require_created()
    events = []

    class Storage:
        async def record_requested(self, record):
            if phase == "before_acceptance":
                raise OSError("synthetic storage rejection")
            events.append("WRITE_REQUESTED")
            if phase == "after_acceptance":
                raise OSError("synthetic storage acknowledgement lost")
            return fixtures.WriteRequestedReceipt(record.record_hash, "evidence:synthetic", NOW, True)

    provider = fixtures._WritePort(events, fail=True)
    error = ProviderInvocationUncertainError if phase == "provider_ack_lost" else OSError
    with pytest.raises(error):
        asyncio.run(_execute(prep, values["context"], events, evidence=Storage(), provider=provider))
    before = list(events)
    with pytest.raises(WriteExecutionError, match="consumed"):
        asyncio.run(_execute(prep, values["context"], events, evidence=Storage(), provider=provider))
    pending = WriteCallRequestBuilder().build(**_values(IdempotencyDisposition.REUSED))
    assert pending.kind is WritePreparationKind.PENDING
    with pytest.raises(TypeError, match="prepared"):
        asyncio.run(_execute(pending, values["context"], events))
    assert events == before
    assert events.count("PROVIDER_WRITE") == int(phase == "provider_ack_lost")
