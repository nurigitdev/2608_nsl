"""An exit gate must not silently waive missing evidence or broaden a delta."""
from copy import deepcopy
import json
import unittest
from check_audit_replay import GOLDEN, GateFailure, validate_rows


class AuditReplayGateTests(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in GOLDEN.read_bytes().splitlines()]

    def check_rejected(self, rows):
        with self.assertRaises(GateFailure):
            validate_rows(b"\n".join(json.dumps(row).encode() for row in rows))

    def test_missing_duplicate_and_unknown_observations_cannot_pass(self):
        self.check_rejected(self.rows[:-1])
        rows = deepcopy(self.rows)
        rows[-1] = rows[0]
        self.check_rejected(rows)
        rows[-1]["name"] = "new-unreviewed-case"
        self.check_rejected(rows)

    def test_first_error_delta_cannot_be_broadened_or_removed(self):
        i = next(i for i, r in enumerate(self.rows) if r.get("mode") == "provider-failure")
        for replacement in (None, {"kind": "Runtime", "path": "$.execution"},
                            {"kind": "ExtraCall", "path": "$.calls[999]"}):
            rows = deepcopy(self.rows)
            rows[i]["rust_rejection"] = replacement
            self.check_rejected(rows)
        rows = deepcopy(self.rows)
        rows[i]["oracle_report"]["matches"] = False
        self.check_rejected(rows)

    def test_live_write_and_changed_side_effect_policy_cannot_pass(self):
        for index, key in [(0, "live_write_provider_calls"), (-1, "automatic_retry_allowed"),
                           (-1, "side_effect_performed")]:
            rows = deepcopy(self.rows)
            target = rows[index] if key == "live_write_provider_calls" else rows[index]["payload"]
            target[key] = 1 if key == "live_write_provider_calls" else True
            self.check_rejected(rows)
