"""Portable fixture identity, preserving all Oracle inputs and result fields."""
from copy import deepcopy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path, PurePosixPath, PureWindowsPath
import runpy
import tempfile
import unittest

COLLECTOR = Path(__file__).resolve().parents[1] / "crates/nsl-write/tests/fixtures/collect_write_goldens_posix.py"
c = runpy.run_path(str(COLLECTOR))


class WriteGoldenCollectorTests(unittest.TestCase):
    def test_relative_labels_are_identical_on_both_path_flavours(self):
        for relative in ("scenario.json", "a/scenario.json", "a/b/scenario.json", "가 😀/a.json"):
            self.assertEqual(c["file_label"](PurePosixPath("/repo") / relative, PurePosixPath("/repo")), relative)
            self.assertEqual(c["file_label"](PureWindowsPath("C:/repo") / relative, PureWindowsPath("C:/repo")), relative)
        for path, root in ((PurePosixPath("/other/a.json"), PurePosixPath("/repo")),
                           (PureWindowsPath("D:/repo/a.json"), PureWindowsPath("C:/repo"))):
            with self.assertRaises(ValueError):
                c["file_label"](path, root)

    def test_empty_single_and_multiple_candidates_preserve_original_data(self):
        for data in (None, [], {}, {"provider_request": {}}):
            self.assertEqual(c["candidates"](data), [])
        for count in (0, 1, 2, 64):
            rows = [{"id": i, "text": "literal\\path"} for i in range(count)]
            data = {"intents": rows}
            before = deepcopy(data)
            self.assertEqual(c["candidates"](data), rows)
            self.assertIsNot(c["candidates"](data), rows)
            self.assertEqual(data, before)

    def test_provider_request_is_added_after_intents_without_rewriting_fields(self):
        request = {k: "literal\\" + k for k in ("tenant_id", "business_operation_id", "node_id", "tool_ref", "tool_id", "approval_id", "payload_hash", "write_intent_hash")}
        request["arguments"] = {"x": {"value": "literal\\path"}}
        data = {"intents": [{"first": True}], "provider_request": request, "runtime_result": {"semantic_hash": "semantic"}}
        before = deepcopy(data)
        rows = c["candidates"](data)
        self.assertEqual(rows[0], {"first": True})
        self.assertEqual(rows[1], {**{k: v for k, v in request.items() if k != "arguments"}, "canonical_arguments": request["arguments"], "skill_semantic_hash": "semantic"})
        self.assertEqual(data, before)
        for field in ("semantic_hash",):
            broken = deepcopy(data); del broken["runtime_result"][field]
            self.assertEqual(c["candidates"](broken), [{"first": True}])
        broken = deepcopy(data); del broken["provider_request"]["arguments"]
        self.assertEqual(c["candidates"](broken), [{"first": True}])
        broken = deepcopy(data); del broken["provider_request"]["tool_id"]
        with self.assertRaises(KeyError):
            c["candidates"](broken)

    def test_empty_collection_and_invalid_json_cannot_fabricate_observations(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            with redirect_stdout(io.StringIO()) as output:
                c["collect"](root, {"PIN": "frozen"})
            self.assertEqual(output.getvalue(), "# Python Oracle frozen\n")
            (root / "bad.json").write_text("{", encoding="utf-8")
            with redirect_stdout(io.StringIO()), self.assertRaises(json.JSONDecodeError):
                c["collect"](root, {"PIN": "frozen"})
