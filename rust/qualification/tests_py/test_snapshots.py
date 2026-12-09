from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import snapshots as s


class SnapshotProtocol(unittest.TestCase):
    def fixture(self, root):
        source = root / "model.rs"
        before = b"pub fn production() {}\n#[cfg(test)] mod old_tests {}\n"
        addition = b"\n#[cfg(test)]\nmod r13_s04_tests {}\n"
        source.write_bytes(before + addition)
        (root / "original.json").write_bytes(b"original")
        (root / "qualified.json").write_bytes(b"qualified")
        (root / "gate.py").write_bytes(b"reviewed wiring")
        a = dict(slice="R13-S04", base_commit=s.BASE,
                 originals={"original.json": s.digest(b"original")},
                 append_only_tests={"model.rs": dict(base_bytes=len(before), base_sha256=s.digest(before),
                     addition_sha256=s.digest(addition), sha256=s.digest(before + addition))},
                 wiring={"gate.py": dict(sha256=s.digest(b"reviewed wiring"))},
                 qualified={"qualified.json": s.digest(b"qualified")})
        (root / "addendum.json").write_text(json.dumps(a))
        return a

    def test_original_production_and_old_tests_must_be_exact_prefix(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); a = self.fixture(root)
            expected = s.digest((root / "addendum.json").read_bytes())
            with patch.object(s, "ROOT", root), patch.object(s, "DIRECTORY", root), patch.object(s, "ADDENDUM_SHA", expected):
                self.assertEqual(s.validate(), a)
                for name in ("model.rs", "original.json", "qualified.json", "gate.py", "addendum.json"):
                    p = root / name; before = p.read_bytes(); p.write_bytes(b"changed" + before)
                    with self.assertRaises(s.SnapshotFailure): s.validate()
                    p.write_bytes(before)
                changed = deepcopy(a); changed["base_commit"] = "0" * 40
                with self.assertRaises(s.SnapshotFailure): s.validate(changed)
                changed = deepcopy(a); changed["append_only_tests"]["model.rs"]["base_bytes"] -= 1
                with self.assertRaises(s.SnapshotFailure): s.validate(changed)

    def test_plain_production_suffix_is_rejected_even_with_matching_hash(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); a = self.fixture(root)
            expected = s.digest((root / "addendum.json").read_bytes())
            raw = (root / "model.rs").read_bytes(); n = a["append_only_tests"]["model.rs"]["base_bytes"]
            addition = b"\npub fn unguarded() {}\n"; raw = raw[:n] + addition
            (root / "model.rs").write_bytes(raw)
            a["append_only_tests"]["model.rs"].update(sha256=s.digest(raw), addition_sha256=s.digest(addition))
            with patch.object(s, "ROOT", root), patch.object(s, "DIRECTORY", root), patch.object(s, "ADDENDUM_SHA", expected):
                with self.assertRaises(s.SnapshotFailure): s.validate(a)


if __name__ == "__main__": unittest.main()
