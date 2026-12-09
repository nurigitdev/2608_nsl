"""R13-S04 immutable inputs and release evidence admission (no threshold waiver)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_coverage as coverage
import snapshots
import supply_chain

ROOT = coverage.ROOT
BASELINE = Path(__file__).resolve().parent / "release-baseline.json"


def validate_inputs():
    snapshots.select()
    m = json.loads(BASELINE.read_bytes())
    if m["slice"] != "R13-S04" or m["thresholds"] != coverage.REQUIRED or m["minimum_denominators"] != coverage.MINIMUM:
        raise coverage.CoverageFailure("release scope/threshold changed")
    expected = set(m["files"])
    actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "rust/qualification").rglob("*")
              if p.is_file() and "target" not in p.parts and "__pycache__" not in p.parts
              and p.suffix in (".py", ".rs", ".toml", ".lock", ".json") and p != BASELINE
              and p.name != "verification.json"}
    actual.update(m["frozen_inputs"])
    if actual != expected:
        raise coverage.CoverageFailure("release input inventory changed")
    for name, digest in m["files"].items():
        if coverage.sha((ROOT / name).read_bytes()) != digest:
            raise coverage.CoverageFailure("release input fingerprint changed: " + name)
    native = coverage.native_inputs()
    if m["coverage_inputs"] != sorted(native) or any(m["files"].get(p) != h for p, h in native.items()):
        raise coverage.CoverageFailure("native producer inventory is not complete/current")
    return m


def validate_coverage(report, baseline):
    if (report.get("slice") != "R13-S04" or report.get("phase") != "coverage"
            or report.get("status") != "PASS" or type(report.get("llvm_warnings")) is not int or report["llvm_warnings"] != 0
            or report.get("toolchain") != coverage.NIGHTLY
            or report.get("thresholds") != coverage.REQUIRED
            or report.get("minimum_denominators") != coverage.MINIMUM):
        raise coverage.CoverageFailure("unqualified coverage producer")
    source = {p.relative_to(ROOT).as_posix(): coverage.sha(p.read_bytes())
              for p in (ROOT / "rust/crates").glob("*/src/**/*.rs")}
    if report.get("source_sha256") != source:
        raise coverage.CoverageFailure("stale/missing/extra measured source")
    expected_inputs = baseline["coverage_inputs"]
    if report.get("producer_inputs_sha256") != {p: baseline["files"][p] for p in expected_inputs}:
        raise coverage.CoverageFailure("stale/missing native test or collector inputs")
    if set(report.get("files", {})) != set(baseline["measured_files"]):
        raise coverage.CoverageFailure("measured file inventory changed")
    for values in report["files"].values():
        coverage.threshold(values, minimum={"lines": 0, "branches": 0}, required={"lines": 0, "branches": 0})
    counts = [sum(v[i] for v in report["files"].values()) for i in range(4)]
    if report.get("counts") != counts:
        raise coverage.CoverageFailure("coverage summary disagrees with files")
    coverage.threshold(counts)
    tests = {key: value["names"] for key, value in report["executions"].items()}
    if tests != baseline["native_tests"] or set(report["objects"]) != set(tests):
        raise coverage.CoverageFailure("native test/object inventory reduced")
    for key, e in report["executions"].items():
        if ((e["names"] is not None and type(e["tests"]) is not int)
                or e["tests"] != (len(e["names"]) if e["names"] is not None else None)
                or type(e["profiles"]) is not int or e["profiles"] < 1):
            raise coverage.CoverageFailure("native tests/profile evidence missing: " + key)
    return counts


def validate_supply(report):
    if (report.get("status") != "PASS" or report.get("phase") != "dependency-and-unsafe"
            or report.get("advisory_commit") != supply_chain.ADVISORY_COMMIT
            or len(report.get("external_packages", [])) != 55 or report.get("new_external_packages") != []
            or report.get("external_features_unchanged") is not True or report.get("architecture") != "PASS"
            or len(report.get("unsafe_controls", {})) != 4
            or any(v.get("status") != "PASS" for v in report["unsafe_controls"].values())
            or not all(v.get("not_affected") for v in report.get("advisory_records", []))
            or len(report.get("advisory_records", [])) != 25):
        raise coverage.CoverageFailure("dependency/advisory/unsafe evidence failed")
    for name, path in (("production_lock_sha256", "rust/Cargo.lock"),
                       ("qualification_lock_sha256", "rust/qualification/Cargo.lock")):
        if report.get(name) != coverage.sha((ROOT / path).read_bytes()):
            raise coverage.CoverageFailure("stale dependency lock evidence")
    actual = supply_chain.lock_inventory(ROOT / "rust/Cargo.lock")
    packages = {(p["name"], p["version"]): {k: p[k] for k in ("source", "checksum")}
                for p in report["external_packages"]}
    if packages != actual:
        raise coverage.CoverageFailure("dependency evidence differs from actual lock inventory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", type=Path, required=True)
    parser.add_argument("--supply", type=Path, required=True)
    parser.add_argument("--security", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    a = parser.parse_args()
    baseline = validate_inputs()
    report = json.loads(a.coverage.read_bytes())
    counts = validate_coverage(report, baseline)
    validate_supply(json.loads(a.supply.read_bytes()))
    import check_security as security
    s = json.loads(a.security.read_bytes())
    if (s.get("status") != "PASS" or s.get("slice") != "R13-S03"
            or s.get("oracle_commit") != security.PIN
            or s.get("manifest_sha256") != coverage.sha(security.MANIFEST.read_bytes())
            or type(s.get("unapproved_differences")) is not int or s["unapproved_differences"] != 0
            or type(s.get("independent_archives")) is not int or s["independent_archives"] != 2
            or s.get("identical_bytes_and_sha256") is not True or s.get("regenerated_outputs") != 47):
        raise coverage.CoverageFailure("fresh qualified security/Oracle evidence required")
    expected_outputs = security.expected_outputs(security.registry())
    if (s.get("oracle_outputs") != expected_outputs
            or s.get("aggregate_sha256") != coverage.sha(security.canonical(expected_outputs))
            or s.get("prerequisites") != security.prerequisites(a.security.parent)):
        raise coverage.CoverageFailure("current complete Oracle/prerequisite identity required")
    result = dict(slice="R13-S04", status="PASS", oracle_commit=security.PIN,
                  statement_percent=round(100 * counts[0] / counts[1], 2),
                  branch_percent=round(100 * counts[2] / counts[3], 2), counts=counts,
                  coverage_host="Linux x86_64 ELF; exact portable inputs revalidated on this host",
                  llvm_warnings=0, next_slice_started=False,
                  evidence={name: coverage.sha(path.read_bytes()) for name, path in
                            (("coverage", a.coverage), ("supply", a.supply), ("security", a.security))})
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except (coverage.CoverageFailure, snapshots.SnapshotFailure, OSError, ValueError, KeyError, TypeError) as e:
        print("R13-S04 release gate failed: " + str(e), file=sys.stderr)
        raise SystemExit(1)
