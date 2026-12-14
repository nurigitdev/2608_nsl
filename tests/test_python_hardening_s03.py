"""PYH-S03: validated READ responses precede Snapshot puts and call records."""
from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path

import pytest

from nsl.audit import InMemoryAuditSink, InMemorySnapshotStore
from nsl.compiler import NslCompiler
from nsl.core import (
    INT, STRING, Completeness, DataClassification, Presence, TypeRef, ValueEnvelope,
    decode_value, encode_value,
)
from nsl.ir import NsoCodec, canonical_json
from nsl.protected_snapshots import ProtectedSnapshotStore
from nsl.replay import RecordingToolExecutor, ReplayToolExecutor
from nsl.runtime import ExecutionRequest, RuntimeEngine
from nsl.security import DataHandlingPolicy, ExecutionPrincipal, PrincipalVerification
from nsl.tools import (
    IncompatibleToolVersionError, ToolCallRequest, ToolContract, ToolContractCatalog,
    ToolExecutionError, ToolResultEnvelope, UnknownToolContractError, tool_result_hash,
)
from tests.test_protected_snapshot_and_replay import VaultProtector
from tests.test_read_contract_security import _contract as authority_contract


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 1, 1, tzinfo=UTC)
POLICY = DataHandlingPolicy()
PRINCIPAL = ExecutionPrincipal(
    "tenant-a", "subject-a", "USER", frozenset({"reader"}),
    frozenset({"read", "nsl:skill:execute", "nsl:replay:read"}),
    "auth:reference", PrincipalVerification.VERIFIED,
)
CORPUS = ROOT / "rust/crates/nsl-replay/tests/fixtures/replay-oracle.jsonl"
ROWS = [json.loads(line) for line in CORPUS.read_text().splitlines()]
RECORD_ROWS = [row for row in ROWS if row["kind"] == "record"]
REJECTIONS = {
    "invocation": ("TOOL_RESULT_IDENTITY_MISMATCH", {"invocation_id": "wrong"}),
    "tool": ("TOOL_RESULT_IDENTITY_MISMATCH", {"tool_id": "OTHER"}),
    "version": ("TOOL_RESULT_IDENTITY_MISMATCH", {"tool_version": "2.0.0"}),
    "classification": ("OUTPUT_CONTRACT_VIOLATION", {"classification": DataClassification.PUBLIC}),
    "type": ("OUTPUT_CONTRACT_VIOLATION", {"type_info": STRING}),
    "value": ("OUTPUT_CONTRACT_VIOLATION", {"value": True}),
    "hash": ("TOOL_RESULT_HASH_MISMATCH", {"result_hash": "sha256:" + "0" * 64}),
    "snapshot": ("MALFORMED_TOOL_RESULT", {"snapshot_ref": ""}),
}


def contract(ty=INT, classification=DataClassification.CONFIDENTIAL):
    return ToolContract("TEST.READ", "1.0.0", "READ", (("x", INT),), ty, "read", classification)


def request(c):
    return ToolCallRequest(
        "exec-a", "inv-a", "read0001", c.tool_id, c.version, c.contract_hash,
        {"x": ValueEnvelope.complete(1, INT)}, PRINCIPAL, "authz:a",
    )


def envelope(c, value=7):
    return ToolResultEnvelope(
        "inv-a", c.tool_id, c.version, value, c.output_type,
        Presence.EMPTY if value == [] or value == {} else Presence.PRESENT,
        Completeness.COMPLETE, c.output_classification, tool_result_hash(value),
    )


class Provider:
    def __init__(self, result):
        self.result = result
        self.count = 0

    async def execute(self, req):
        self.count += 1
        return self.result


class Store(InMemorySnapshotStore):
    def __init__(self):
        super().__init__(lambda: NOW)
        self.puts = []

    def put(self, *args, **kwargs):
        self.puts.append(kwargs.get("value", args[1] if len(args) > 1 else None))
        return super().put(*args, **kwargs)


def summary(result):
    return dict(
        value=encode_value(result.value), type=result.type_info.to_data(),
        presence=result.presence.value, completeness=result.completeness.value,
        classification=result.classification.value, result_hash=result.result_hash,
        snapshot_ref=result.snapshot_ref, invocation_id=result.invocation_id,
        tool_id=result.tool_id, tool_version=result.tool_version,
    )


def record_observation(row):
    c = contract(TypeRef.from_data(row["type"]), DataClassification(row["classification"]))
    value = decode_value(row["value"])
    response = replace(envelope(c, value), completeness=Completeness(row["completeness"]))
    provider = Provider(response)
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    result = asyncio.run(recorder.execute(request(c)))
    assert len(store.puts) == 1
    return dict(result=summary(result), calls=[asdict(call) for call in recorder.calls],
                provider_calls=provider.count)


@pytest.mark.parametrize("row", RECORD_ROWS, ids=lambda row: row["name"])
def test_pyh_03_valid_recordings_match_all_168_frozen_bytes_and_hashes(row):
    assert canonical_json(record_observation(row)) == canonical_json(row["expected"])


@pytest.mark.parametrize("mutation", REJECTIONS)
def test_pyh_03_original_eight_invalid_responses_never_reach_storage(mutation):
    c = contract()
    code, changes = REJECTIONS[mutation]
    provider = Provider(replace(envelope(c), **changes))
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(ToolExecutionError) as error:
        asyncio.run(recorder.execute(request(c)))
    assert error.value.code == code
    assert provider.count == 1
    assert store.puts == recorder.calls == []
    assert store._counter == 0 and store._items == {}
    original = next(row for row in ROWS
                    if row["kind"] == "approved-record-rejection" and row["name"] == mutation)
    assert original["expected"]["oracle_records"] == 1


@pytest.mark.parametrize("changes", [
    {"presence": "PRESENT"}, {"completeness": "COMPLETE"},
    {"classification": "CONFIDENTIAL"}, {"type_info": "Int"}, {"snapshot_ref": 17},
])
def test_pyh_03_malformed_metadata_is_rejected_before_any_put(changes):
    c = contract()
    provider = Provider(replace(envelope(c), **changes))
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(ToolExecutionError) as error:
        asyncio.run(recorder.execute(request(c)))
    assert error.value.code == "MALFORMED_TOOL_RESULT"
    assert provider.count == 1 and store.puts == recorder.calls == []


@pytest.mark.parametrize("raw", [None, 7, {"value": 7}])
def test_pyh_03_unstructured_response_is_rejected_without_result_snapshot(raw):
    c = contract()
    provider = Provider(raw)
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(ToolExecutionError) as error:
        asyncio.run(recorder.execute(request(c)))
    assert error.value.code == "MALFORMED_TOOL_RESULT"
    assert provider.count == 1 and store.puts == recorder.calls == []


@pytest.mark.parametrize(("ty", "value"), [
    (TypeRef("list", item=INT), [True]),
    (TypeRef("list", item=INT), "ab"),
    (TypeRef("record", name="R", fields=(("a", INT),)), {"a": "bad"}),
    (TypeRef("record", name="R", fields=(("a", INT),)), {"a": 1, "extra": 2}),
])
def test_pyh_03_contract_recursive_value_validation_runs_before_storage(ty, value):
    c = contract(ty)
    provider = Provider(envelope(c, value))
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(ToolExecutionError) as error:
        asyncio.run(recorder.execute(request(c)))
    assert error.value.code == "OUTPUT_CONTRACT_VIOLATION"
    assert provider.count == 1 and store.puts == recorder.calls == []


@pytest.mark.parametrize("kind", [
    "unknown", "version", "hash", "argument_names", "argument_type", "argument_value",
    "write", "transaction", "custom", "foreign_tool", "foreign_version", "malformed_contract",
])
def test_pyh_03_invalid_request_or_actual_contract_cannot_invoke_provider(kind):
    c = contract()
    req = request(c)
    catalog = ToolContractCatalog((c,))
    expected = ToolExecutionError
    if kind == "unknown":
        catalog = ToolContractCatalog(())
        expected = UnknownToolContractError
    elif kind == "version":
        req = replace(req, tool_version="2.0.0")
        expected = IncompatibleToolVersionError
    elif kind == "hash":
        req = replace(req, contract_hash="sha256:" + "0" * 64)
    elif kind == "argument_names":
        req = replace(req, arguments={})
    elif kind == "argument_type":
        req = replace(req, arguments={"x": ValueEnvelope.complete("1", STRING)})
    elif kind == "argument_value":
        req = replace(req, arguments={"x": ValueEnvelope.complete(True, INT)})
    elif kind in {"write", "transaction", "custom"}:
        c = authority_contract(kind.upper(), "read", arguments=(("x", INT),))
        catalog = ToolContractCatalog((c,))
        req = request(c)
    else:
        reply = (replace(c, tool_id="OTHER") if kind == "foreign_tool" else
                 replace(c, version="2.0.0") if kind == "foreign_version" else None)

        class FaultyRegistry:
            def resolve(self, tool_id, version):
                return reply

        catalog = FaultyRegistry()
        if reply is not None:
            req = replace(req, contract_hash=reply.contract_hash)
    provider = Provider(envelope(c))
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=catalog)
    with pytest.raises(expected):
        asyncio.run(recorder.execute(req))
    assert provider.count == 0 and store.puts == recorder.calls == []


def test_pyh_03_catalog_is_required_explicitly_and_request_must_be_structured():
    c = contract()
    provider = Provider(envelope(c))
    store = Store()
    with pytest.raises(TypeError, match="catalog"):
        RecordingToolExecutor(provider, store, POLICY)
    with pytest.raises(TypeError, match="resolve"):
        RecordingToolExecutor(provider, store, POLICY, catalog=object())
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(TypeError, match="ToolCallRequest"):
        asyncio.run(recorder.execute(object()))
    assert provider.count == 0 and store.puts == recorder.calls == []


@pytest.mark.parametrize("exception", [RuntimeError("synthetic provider failure"), asyncio.CancelledError()])
def test_pyh_03_delegate_failure_and_cancellation_propagate_without_recording(exception):
    c = contract()

    class FailedProvider(Provider):
        async def execute(self, req):
            self.count += 1
            raise exception

    provider = FailedProvider(envelope(c))
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(type(exception)) as caught:
        asyncio.run(recorder.execute(request(c)))
    assert caught.value is exception
    assert provider.count == 1 and store.puts == recorder.calls == []


@pytest.mark.parametrize("after_acceptance", [False, True])
def test_pyh_03_store_failure_does_not_append_or_retry_a_call(after_acceptance):
    c = contract()

    class FailedStore(Store):
        def put(self, *args, **kwargs):
            if after_acceptance:
                super().put(*args, **kwargs)
            raise OSError("synthetic Snapshot failure")

    provider = Provider(envelope(c))
    store = FailedStore()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(OSError):
        asyncio.run(recorder.execute(request(c)))
    assert recorder.calls == []
    assert provider.count == 1 and len(store._items) == int(after_acceptance)


@pytest.mark.parametrize("classification", [
    DataClassification.CONFIDENTIAL, DataClassification.RESTRICTED,
])
def test_pyh_03_valid_sensitive_result_uses_protected_port_and_replays_without_provider(classification):
    c = contract(classification=classification)
    provider = Provider(envelope(c))
    protector = VaultProtector()
    store = ProtectedSnapshotStore(protector, lambda: NOW)
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=ToolContractCatalog((c,)))
    result = asyncio.run(recorder.execute(request(c)))
    assert protector.seal_calls == [("tenant-a", classification)]
    assert store._items[result.snapshot_ref].plaintext is None
    replay = ReplayToolExecutor(tuple(recorder.calls), store)
    replayed = asyncio.run(replay.execute(replace(request(c), invocation_id="replay-a")))
    replay.assert_consumed()
    assert replayed.value == result.value and replayed.invocation_id == "replay-a"
    assert provider.count == 1


def test_pyh_03_captured_contract_and_argument_hash_do_not_follow_delegate_mutation():
    original = contract()
    replacement = replace(original, output_type=STRING)

    class Registry:
        current = original
        count = 0

        def resolve(self, tool_id, version):
            self.count += 1
            return self.current

    registry = Registry()

    class MutatingProvider(Provider):
        async def execute(self, req):
            self.count += 1
            registry.current = replacement
            req.arguments["x"] = ValueEnvelope.complete(2, INT)
            return self.result

    req = request(original)
    provider = MutatingProvider(envelope(original))
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=registry)
    asyncio.run(recorder.execute(req))
    assert registry.count == provider.count == 1
    assert recorder.calls[0].argument_hash == "sha256:" + sha256(canonical_json({"x": 1})).hexdigest()
    with pytest.raises(ToolExecutionError) as error:
        asyncio.run(recorder.execute(request(original)))
    assert error.value.code == "TOOL_CONTRACT_MISMATCH"
    assert provider.count == len(store.puts) == len(recorder.calls) == 1


@pytest.mark.parametrize("language", ["0.1", "0.2"])
def test_pyh_03_runtime_classification_downgrade_leaves_no_result_snapshot(language):
    c = contract()
    catalog = ToolContractCatalog((c,))
    risk = "READ_VALIDATE" if language == "0.1" else "READ_ONLY"
    source = f'''language NSL "{language}"; skill TEST.RECORD_SAFETY {{
      version "1.0.0"; risk {risk};
      requires {{ tool TEST.READ version "1.0.0"; }}
      limits {{ tool_calls 1; loop_iterations 1; emitted_rows 1; collection_size 10; }}
      output {{ value: Int classification CONFIDENTIAL; }}
      let v = read TEST.READ(x: 1);
      emit {{ value: v; }}
    }}'''
    compiled = NslCompiler(catalog).compile(source)
    skill = NsoCodec.decode(compiled.nso_bytes)

    class DowngradeProvider(Provider):
        async def execute(self, req):
            self.count += 1
            return replace(self.result, invocation_id=req.invocation_id,
                           classification=DataClassification.PUBLIC)

    provider = DowngradeProvider(envelope(c))
    store = Store()
    recorder = RecordingToolExecutor(provider, store, POLICY, catalog=catalog)
    result = asyncio.run(RuntimeEngine(catalog).execute(
        skill, ExecutionRequest("exec-a", {}, {}, PRINCIPAL, POLICY),
        recorder, InMemoryAuditSink(), store,
    ))
    assert result.status.value == "TOOL_ERROR"
    assert result.error.detail_code == "OUTPUT_CONTRACT_VIOLATION"
    assert provider.count == result.resources.tool_calls == 1
    assert recorder.calls == [] and not result.outputs
    # Runtime Input/Context/argument snapshots are separate from result snapshots.
    assert not any(isinstance(value, ToolResultEnvelope) for value in store.puts)
