"""R13-S02 approved POSIX file labels; original R8 generator stays unchanged.

Reuse its helpers against the frozen Oracle. Only file-label emission is owned
here: no captured stdout rewriting, Oracle patching or expected-byte updates.
"""
import json
from pathlib import Path
import runpy
import sys


def file_label(path, root):
    return path.relative_to(root).as_posix()


def candidates(data):
    if not isinstance(data, dict):
        return []
    rows = list(data.get("intents", []))
    request = data.get("provider_request")
    if isinstance(request, dict):
        semantic = data.get("runtime_result", {}).get("semantic_hash")
        if semantic and request.get("arguments") is not None:
            rows.append(dict(
                tenant_id=request["tenant_id"],
                business_operation_id=request["business_operation_id"],
                node_id=request["node_id"], tool_ref=request["tool_ref"],
                tool_id=request["tool_id"], approval_id=request["approval_id"],
                skill_semantic_hash=semantic, canonical_arguments=request["arguments"],
                payload_hash=request["payload_hash"], write_intent_hash=request["write_intent_hash"],
            ))
    return rows


def collect(root, h):
    print("# Python Oracle " + h["PIN"])
    for path in sorted(root.rglob("*.json"), key=lambda p: file_label(p, root)):
        for index, item in enumerate(candidates(json.loads(path.read_text(encoding="utf-8")))):
            arguments = {
                k: h["ValueEnvelope"](
                    h["decode_value"](v["value"]),
                    h["TypeRef"].from_data(v.get("type_info", v.get("type"))),
                    h["Presence"](v["presence"]), h["Completeness"](v["completeness"]),
                    h["DataClassification"](v["classification"]), tuple(v["provenance_refs"]),
                ) for k, v in item["canonical_arguments"].items()
            }
            intent = h["WriteIntent"](**dict(item, canonical_arguments=arguments))
            result = h["hashes"](arguments, intent.skill_semantic_hash, intent.node_id, intent.tool_id)
            assert result["payload_hash"] == item["payload_hash"]
            assert result["write_intent_hash"] == item["write_intent_hash"]
            h["emit"](file_label(path, root), str(index), h["canonical_json"](item).hex(), observed=["ok", result])


def main():
    helpers = runpy.run_path(str(Path(__file__).with_name("generate_write_intents.py")))
    collect(Path(__file__).resolve().parents[5] / "compatibility/v0_2_1", helpers)


if __name__ == "__main__":
    main()
