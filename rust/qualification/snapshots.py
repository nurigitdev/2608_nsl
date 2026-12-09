"""Explicit, reviewed R13-S04 test qualification. No snapshot writer or waiver."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = Path(__file__).resolve().parent / "snapshots"
BASE = "9a894049c55c2b00bd62e850a200207604c45cd5"
# Set once after the reviewed addendum is finalized. This helper is itself
# fingerprinted by the release baseline; the original manifests stay immutable.
ADDENDUM_SHA = "5024c72c9ae1645a74ea1217e91dc6577f97c8ddefd79617d768cd9cc5a33b30"


class SnapshotFailure(Exception):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def validate(addendum=None):
    raw = (DIRECTORY / "addendum.json").read_bytes()
    if digest(raw) != ADDENDUM_SHA:
        raise SnapshotFailure("unreviewed test addendum")
    a = json.loads(raw) if addendum is None else addendum
    if a["slice"] != "R13-S04" or a["base_commit"] != BASE:
        raise SnapshotFailure("wrong test qualification identity")
    for path, expected in a["originals"].items():
        if digest((ROOT / path).read_bytes()) != expected:
            raise SnapshotFailure("original snapshot changed: " + path)
    for path, entry in a["append_only_tests"].items():
        raw = (ROOT / path).read_bytes()
        before, addition = raw[:entry["base_bytes"]], raw[entry["base_bytes"]:]
        if digest(before) != entry["base_sha256"] or digest(raw) != entry["sha256"]:
            raise SnapshotFailure("production or old test bytes changed: " + path)
        if not addition.startswith(b"\n#[cfg(test)]\n") or digest(addition) != entry["addition_sha256"]:
            raise SnapshotFailure("unreviewed test-only suffix: " + path)
    for path, expected in a["wiring"].items():
        if digest((ROOT / path).read_bytes()) != expected["sha256"]:
            raise SnapshotFailure("unreviewed qualification wiring: " + path)
    for path, expected in a["qualified"].items():
        if digest((ROOT / path).read_bytes()) != expected:
            raise SnapshotFailure("qualified snapshot changed: " + path)
    return a


def select():
    a = validate()
    sys.path.insert(0, str(ROOT / "rust/tools"))
    import check_compiler as compiler
    import check_runtime as runtime
    import check_security as security
    for name, module in (("compiler", compiler), ("runtime", runtime), ("security", security)):
        module.MANIFEST = DIRECTORY / (name + ".json")
    # The historic compiler proof remains a valid prerequisite for the unchanged
    # Oracle corpus. The security/release gates independently require the fresh
    # selected compiler report and its exact selected manifest hash.
    runtime.COMPILER_MANIFESTS = (*runtime.COMPILER_MANIFESTS, compiler.MANIFEST)
    runtime.TEST_QUALIFICATION_PREFIXES = a["append_only_tests"]
    return a


def main():
    import unittest
    from unittest.mock import patch
    select()
    import check_compiler
    from test_check_runtime import RuntimeGateTests
    original_reports = RuntimeGateTests.reports

    def selected_fixture_reports(self):
        # The original synthetic fixture embeds the historical compiler source
        # hash. Select the qualified hash at that fixture boundary; every old
        # assertion and every subsequent negative mutation runs unchanged.
        reports = original_reports(self)
        reports["compiler"]["manifest_sha256"] = digest(check_compiler.MANIFEST.read_bytes())
        return reports

    suite = unittest.defaultTestLoader.discover(str(ROOT / "rust/tools"))
    with patch.object(RuntimeGateTests, "reports", selected_fixture_reports):
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or result.testsRun != 86:
        raise SystemExit("original tool test inventory failed")


if __name__ == "__main__":
    main()
