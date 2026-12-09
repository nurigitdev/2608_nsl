from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_gate as g


class ReleaseAdmission(unittest.TestCase):
    def test_coverage_rejects_stale_missing_reduced_rounded_and_false_evidence(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); p = root / "rust/crates/model/src/lib.rs"; p.parent.mkdir(parents=True)
            p.write_text("pub fn model() {}\n"); name = p.relative_to(root).as_posix(); digest = g.coverage.sha(p.read_bytes())
            report = dict(slice="R13-S04", phase="coverage", status="PASS", llvm_warnings=0,
                toolchain=g.coverage.NIGHTLY, thresholds=g.coverage.REQUIRED, minimum_denominators=g.coverage.MINIMUM,
                source_sha256={name: digest}, producer_inputs_sha256={name: digest}, files={name: [22900,23000,3100,3150]},
                counts=[22900,23000,3100,3150], executions={"native":dict(names=["test"], tests=1, profiles=1)}, objects={"native": {}})
            baseline = dict(coverage_inputs=[name], files={name:digest}, measured_files=[name], native_tests={"native":["test"]})
            with patch.object(g, "ROOT", root):
                self.assertEqual(g.validate_coverage(report, baseline), report["counts"])
                for field, bad in [("status","FAIL"),("llvm_warnings",1),("llvm_warnings",False),
                        ("toolchain","other"),("thresholds",{}),("source_sha256",{}),
                        ("producer_inputs_sha256",{}),("files",{}),("counts",[1,1,1,1]),("objects",{})]:
                    value = deepcopy(report); value[field] = bad
                    with self.assertRaises(g.coverage.CoverageFailure): g.validate_coverage(value, baseline)
                for field, bad in [("tests",0),("tests",True),("profiles",0),("profiles",True),("names",[])]:
                    value = deepcopy(report); value["executions"]["native"][field] = bad
                    with self.assertRaises(g.coverage.CoverageFailure): g.validate_coverage(value, baseline)
                for counts in ([22759,22759,3145,3145],[22758,22758,3146,3146],[22400,23000,3000,3150],[-1,23000,3100,3150]):
                    value=deepcopy(report);value["files"][name]=counts;value["counts"]=counts
                    with self.assertRaises(g.coverage.CoverageFailure):g.validate_coverage(value,baseline)
                p.write_text("changed")
                with self.assertRaises(g.coverage.CoverageFailure):g.validate_coverage(report,baseline)

    def test_dependency_evidence_cannot_be_replaced_by_summary_pass(self):
        for report in ({},dict(status="PASS"),dict(status="PASS",phase="dependency-and-unsafe",advisory_commit="wrong")):
            with self.assertRaises(g.coverage.CoverageFailure): g.validate_supply(report)


if __name__ == "__main__": unittest.main()
