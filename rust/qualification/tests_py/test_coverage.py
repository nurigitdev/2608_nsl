"""Native known-count controls plus fail-closed collector protocol tests."""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect_coverage as c


class NativeCalibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="nsl-r13-s04-calibration-")
        cls.root = Path(cls.temp.name)
        cls.llvm, _ = c.tools()
        (cls.root / "model.rs").write_text(
            '#![forbid(unsafe_code)]\n#[inline(never)]\npub fn choose(flag: bool) -> u32 {\n'
            '    if flag {\n        11\n    } else {\n        22\n    }\n}\n')
        (cls.root / "main.rs").write_text(
            '#![forbid(unsafe_code)]\nmod model;\nfn main() {\n'
            '    let yes = std::env::args().nth(1).unwrap() == "yes";\n'
            '    println!("{}", model::choose(yes));\n}\n')
        cls.scope = {str((cls.root / "model.rs").resolve())}
        for name in ("a", "b"):
            c.command(["rustc", "+" + c.NIGHTLY, "-C", "instrument-coverage", "-Z", "coverage-options=branch",
                       "--edition", "2024", "--crate-name", "fixture_" + name,
                       cls.root / "main.rs", "-o", cls.root / name])
        (cls.root / "empty.rs").write_text("#![forbid(unsafe_code)]\n")
        c.command(["rustc", "+" + c.NIGHTLY, "-C", "instrument-coverage", "-Z", "coverage-options=branch",
                   "--edition", "2024", "--test", cls.root / "empty.rs", "-o", cls.root / "empty"])
        cls.profiles = {}
        for name, mode in (("a", "yes"), ("a", "no"), ("b", "no")):
            directory = cls.root / (name + "-" + mode)
            directory.mkdir()
            env = os.environ | {"LLVM_PROFILE_FILE": str(directory / "%m-%p.profraw")}
            c.command([cls.root / name, mode], env=env)
            files = list(directory.glob("*.profraw"))
            assert len(files) == 1
            cls.profiles[name + "-" + mode] = files[0]
        directory = cls.root / "empty-profile"
        directory.mkdir()
        c.command([cls.root / "empty"], env=os.environ | {"LLVM_PROFILE_FILE": str(directory / "%m-%p.profraw")})
        cls.profiles["empty"] = next(directory.glob("*.profraw"))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def indexed(self, name, raw):
        path = self.root / (name + ".profdata")
        c.llvm_command([self.llvm["llvm-profdata"], "merge", *raw, "-o", path])
        return path

    def test_known_five_lines_two_branches_and_complementary_same_binary_runs(self):
        for mode in ("yes", "no"):
            profile = self.indexed(mode, [self.profiles["a-" + mode]])
            groups, *_ = c.export_one(self.root / "a", profile, self.llvm, self.scope)
            self.assertEqual(list(c.totals(groups).values()), [[4, 5, 1, 2]])
        profile = self.indexed("both", [self.profiles["a-yes"], self.profiles["a-no"]])
        groups, *_ = c.export_one(self.root / "a", profile, self.llvm, self.scope)
        self.assertEqual(list(c.totals(groups).values()), [[5, 5, 2, 2]])

    def test_distinct_binary_instantiations_use_native_max_not_artificial_union(self):
        groups = {}
        for name, mode in (("a", "yes"), ("b", "no")):
            profile = self.indexed(name + "-single", [self.profiles[name + "-" + mode]])
            current, *_ = c.export_one(self.root / name, profile, self.llvm, self.scope)
            for key, values in current.items():
                groups[key] = c.max_summary(groups.get(key, [0] * 4), values)
        self.assertEqual(list(c.totals(groups).values()), [[4, 5, 1, 2]])
        both = self.indexed("two-binaries", [self.profiles["a-yes"], self.profiles["b-no"]])
        raw = c.llvm_command([self.llvm["llvm-cov"], "export", "--summary-only", "--instr-profile=" + str(both),
                              self.root / "a", "--object", self.root / "b"])
        native = next(f["summary"] for f in json.loads(raw)["data"][0]["files"]
                      if str(Path(f["filename"]).resolve()) in self.scope)
        self.assertEqual([native["lines"]["covered"], native["lines"]["count"],
                          native["branches"]["covered"], native["branches"]["count"]], [4, 5, 1, 2])

    def test_missing_truncated_stale_wrong_owner_and_symlink_profiles_fail(self):
        with self.assertRaises((c.CoverageFailure, FileNotFoundError)):
            c.profile_id(self.root / "missing.profraw", self.llvm)
        broken = self.root / "broken.profraw"
        broken.write_bytes(b"invalid")
        with self.assertRaises(c.CoverageFailure):
            c.profile_id(broken, self.llvm)
        profile = self.indexed("wrong-owner", [self.profiles["a-yes"]])
        with self.assertRaisesRegex(c.CoverageFailure, "build IDs differ"):
            c.export_one(self.root / "b", profile, self.llvm, self.scope)
        raw = self.profiles["a-yes"]
        with self.assertRaisesRegex(c.CoverageFailure, "stale"):
            c.owned_profile(raw, raw.parent, time.time_ns(), {}, self.llvm)
        with self.assertRaisesRegex(c.CoverageFailure, "unknown"):
            c.owned_profile(raw, raw.parent, 0, {}, self.llvm)
        link = self.root / "linked.profraw"
        link.symlink_to(raw)
        with self.assertRaisesRegex(c.CoverageFailure, "escaped"):
            c.owned_profile(link, self.root, 0, {}, self.llvm)

    def test_actual_zero_exit_hash_mismatch_warning_is_rejected(self):
        text=self.root/"hash-mismatch.proftext"
        c.llvm_command([self.llvm["llvm-profdata"],"merge","--text",self.profiles["a-yes"],"-o",text])
        value,changes=re.subn(r"(# Func Hash:\n)(\d+)",lambda m:m[1]+str(int(m[2])^65536),text.read_text())
        self.assertGreater(changes,0)
        text.write_text(value)
        profile=self.indexed("hash-mismatch",[text])
        args = [self.llvm["llvm-cov"], "export", "--summary-only", "--instr-profile=" + str(profile), self.root / "a"]
        run = c.command(args)
        self.assertIn(b"mismatched data", run.stderr)
        with self.assertRaisesRegex(c.CoverageFailure, "LLVM diagnostic"):
            c.llvm_command(args)

    def test_empty_zero_test_crate_requires_zero_profile_functions_and_no_mapping(self):
        profile = self.indexed("empty", [self.profiles["empty"]])
        with self.assertRaisesRegex(c.CoverageFailure, "empty coverage mapping"):
            c.export_one(self.root / "empty", profile, self.llvm, self.scope)
        groups, *_ = c.export_one(self.root / "empty", profile, self.llvm, self.scope, allow_empty=True)
        self.assertEqual(groups, {})

    def test_mapping_summary_disagreement_is_rejected(self):
        profile = self.indexed("summary-mismatch", [self.profiles["a-yes"]])
        raw = c.llvm_command([self.llvm["llvm-cov"], "export", "--skip-expansions", "--instr-profile=" + str(profile), self.root / "a"])
        text = c.llvm_command([self.llvm["llvm-cov"], "report", "--show-functions", "--instr-profile=" + str(profile),
                               self.root / "a", self.root / "model.rs"]).decode()
        value = json.loads(raw)
        next(f for f in value["data"][0]["files"] if str(Path(f["filename"]).resolve()) in self.scope)["summary"]["lines"]["covered"] = 0
        with self.assertRaisesRegex(c.CoverageFailure, "differs from native"):
            c.groups_from_export(value, text, self.scope)

    def test_current_filesystem_marker_accepts_fresh_profile_and_rejects_old_timestamp(self):
        directory=self.root/"filesystem-marker"
        directory.mkdir()
        marker=directory/".start";marker.write_text("new run")
        started=marker.stat().st_mtime_ns
        c.command([self.root/"a","yes"],env=os.environ|{"LLVM_PROFILE_FILE":str(directory/"%m-%p.profraw")})
        raw=next(directory.glob("*.profraw"));bid=c.binary_id(self.root/"a",self.llvm)
        self.assertEqual(c.owned_profile(raw,directory,started,{bid},self.llvm),bid)
        os.utime(raw,ns=(0,0))
        with self.assertRaisesRegex(c.CoverageFailure,"stale"):
            c.owned_profile(raw,directory,started,{bid},self.llvm)


class CollectorProtocol(unittest.TestCase):
    def test_unrounded_thresholds_and_unchanged_denominator_minima(self):
        c.threshold([99, 100, 98, 100], {"lines": 1, "branches": 1})
        for values in ([989999, 1000000, 98, 100], [99, 100, 979999, 1000000], [True, 100, 98, 100]):
            with self.assertRaises(c.CoverageFailure):
                c.threshold(values, {"lines": 1, "branches": 1})
        with self.assertRaisesRegex(c.CoverageFailure, "denominator"):
            c.threshold([22758, 22758, 3146, 3146])

    def test_zero_exit_with_llvm_warning_fails(self):
        with patch.object(c, "command", return_value=subprocess.CompletedProcess([], 0, b"{}", b"warning: mismatched data")):
            with self.assertRaises(c.CoverageFailure):
                c.llvm_command(["llvm-cov"])

    def test_native_text_rejects_missing_identity_duplicates_and_bad_counts(self):
        row = "File '/tmp/model.rs':\nf 1 0 100.00% 5 1 80.00% 2 1 50.00%\n"
        self.assertEqual(list(c.function_summaries(row).values()), [[4, 5, 1, 2]])
        for text in (row + row, row.split("\n", 1)[1], row.replace("5 1", "5 6")):
            with self.assertRaises(c.CoverageFailure):
                c.function_summaries(text)

    def test_no_failed_ignored_filtered_or_duplicate_test_completions(self):
        raw = b"test a ... ok\ntest result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;"
        self.assertEqual(c.test_completion(raw), 1)
        self.assertEqual(c.test_completion(raw,["a"]),1)
        with self.assertRaisesRegex(c.CoverageFailure,"inventory"):
            c.test_completion(raw,["b"])
        for data in (raw.replace(b"0 ignored", b"1 ignored"), raw.replace(b"0 filtered", b"1 filtered"),
                     b"test a ... ok\n" + raw, raw.replace(b"test a ... ok", b"test a ... ignored")):
            with self.assertRaises(c.CoverageFailure):
                c.test_completion(data)


if __name__ == "__main__":
    unittest.main()
