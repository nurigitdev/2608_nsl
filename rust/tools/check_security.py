"""R13-S03 fail-closed Security / Worst-Case / Fault full gate.

No production changes or new waivers. Existing Oracle observations, native
assertions and real OS boundary tests execute under an exact reviewed registry.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import importlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_compiler as compiler
import check_runtime as runtime
import check_crypto as crypto

ROOT = compiler.ROOT
PIN = compiler.PIN
GateFailure = compiler.GateFailure
REGISTRY = ROOT / "rust/crates/nsl-integration/security-full-cases.json"
REGISTRY_SHA = "7273b9ef91a833c0f0ee5b3c9647274e0b3cf93cecb1ba639332bdcea14f5764"
MANIFEST = ROOT / "rust/crates/nsl-integration/security-full-baseline.json"
FAMILIES = ("tamper", "wrong_trust", "cross_tenant", "credential_leakage", "oversize",
            "resource_exhaustion", "timeout", "crash", "duplicate_resume",
            "idempotency_conflict", "unknown_commit", "replay_side_effect_attempts")
SUMMARY = re.compile(r"test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out;")
COMPLETED = re.compile(r"^test (.+) \.\.\. (ok|FAILED|ignored[^\r\n]*)\r?$", re.MULTILINE)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return compiler.canonical(value)


def read_json(path):
    return compiler.load_manifest(path.read_bytes())


def suite_key(ref):
    return ref["crate"] + "/" + ref["kind"] + "/" + ref["target"]


def registry():
    raw = REGISTRY.read_bytes()
    if digest(raw) != REGISTRY_SHA:
        raise GateFailure("security registry fingerprint changed")
    value = compiler.load_manifest(raw)
    if value["slice"] != "R13-S03" or value["oracle_commit"] != PIN or tuple(value["families"]) != FAMILIES:
        raise GateFailure("security registry identity/families changed")
    return value


def selection(value):
    selected = defaultdict(set)
    for family in value["families"].values():
        for ref in family["native"]:
            selected[suite_key(ref)].add(ref["test"])
    return {key: sorted(names) for key, names in sorted(selected.items())}


def oracle_steps(value):
    names = sorted({ref for f in value["families"].values() for ref in f["oracle_outputs"]})
    result = {}
    for ref in names:
        owner, name = ref.split(":", 1)
        module = {"compiler": compiler, "runtime": runtime}[owner]
        steps = [step for step in module.STEPS if step.name == name]
        if len(steps) != 1 or getattr(steps[0], "formatted", False):
            raise GateFailure("invalid security Oracle selection: " + ref)
        result[ref] = (module, steps[0])
    return result


def input_paths():
    # The preceding 720 identities stay unchanged; orchestration has separate
    # ownership so adding this gate does not rebaseline earlier corpus/source.
    paths = set(runtime.input_paths())
    paths.update((runtime.MANIFEST, REGISTRY, Path(__file__).resolve(),
                  ROOT / "rust/tools/test_check_security.py",
                  ROOT / "rust/tools/check_runtime.py", ROOT / "rust/tools/test_check_runtime.py",
                  ROOT / ".github/workflows/nsl-rust-quality.yml"))
    return sorted(paths, key=compiler.relative)


def expected_outputs(value):
    return {name: dict(sha256=digest(step.path().read_bytes()), bytes=step.path().stat().st_size)
            for name, (_, step) in oracle_steps(value).items()}


def validate_manifest(m, value):
    keys = {"slice", "oracle_commit", "registry_sha256", "files", "suite_tests",
            "oracle_outputs", "new_approved_differences"}
    if not isinstance(m, dict) or set(m) != keys or m["slice"] != "R13-S03" or m["oracle_commit"] != PIN:
        raise GateFailure("invalid security manifest identity")
    if m["registry_sha256"] != REGISTRY_SHA or m["new_approved_differences"] != []:
        raise GateFailure("unapproved security registry/difference policy")
    paths = {compiler.relative(p): p for p in input_paths()}
    if not isinstance(m["files"], dict) or set(m["files"]) != set(paths):
        raise GateFailure("missing/extra security source or corpus inputs")
    for name, path in paths.items():
        if m["files"][name] != digest(path.read_bytes()):
            raise GateFailure("security input fingerprint mismatch: " + name)
    if m["oracle_outputs"] != expected_outputs(value):
        raise GateFailure("security Oracle output inventory changed")
    selected = selection(value)
    if not isinstance(m["suite_tests"], dict) or set(m["suite_tests"]) != set(selected):
        raise GateFailure("security native target inventory changed")
    for key, names in m["suite_tests"].items():
        if (not isinstance(names, list) or not all(isinstance(n, str) for n in names)
                or names != sorted(set(names)) or not set(selected[key]) <= set(names)):
            raise GateFailure("missing/duplicate security native assertion: " + key)
    compiler.validate_manifest(read_json(compiler.MANIFEST))
    runtime.validate_manifest(read_json(runtime.MANIFEST))


def report_outputs(module):
    return {step.name: dict(sha256=digest(step.path().read_bytes()), bytes=step.path().stat().st_size)
            for step in module.STEPS}


def prerequisites(directory):
    # Includes six actual Audit/Replay/process/bridge reports and the compiler.
    prior = runtime.prerequisite_reports(directory)
    result = {}
    for name, module, filename, slice_id in (
            ("compiler", compiler, "r13-s01-compiler-report.json", "R13-S01"),
            ("runtime", runtime, "r13-s02-runtime-report.json", "R13-S02")):
        path = directory / filename
        raw = path.read_bytes(); report = compiler.load_manifest(raw)
        outputs = report_outputs(module)
        if (not isinstance(report, dict) or report.get("slice") != slice_id or report.get("status") != "PASS"
                or report.get("oracle_commit") != PIN
                or report.get("cargo_lock_sha256") != digest((ROOT / "rust/Cargo.lock").read_bytes())
                or report.get("manifest_sha256") != digest(module.MANIFEST.read_bytes())
                or report.get("outputs") != outputs or report.get("aggregate_sha256") != digest(canonical(outputs))
                or type(report.get("regenerated_outputs")) is not int or report["regenerated_outputs"] != len(module.STEPS)
                or type(report.get("independent_archives")) is not int or report["independent_archives"] != 2
                or report.get("identical_bytes_and_sha256") is not True
                or type(report.get("unapproved_differences")) is not int or report["unapproved_differences"] != 0):
            raise GateFailure("stale/reduced/failed security prerequisite: " + name)
        if name == "compiler":
            if (report.get("existing_boundaries") != compiler.EXISTING_BOUNDARIES or report.get("new_approved_differences") != []
                    or type(report.get("semantic_changes")) is not int or report["semantic_changes"] != 0):
                raise GateFailure("compiler exception policy changed")
        else:
            if (report.get("existing_rules") != runtime.EXISTING_RULES
                    or report.get("new_approved_differences") != runtime.APPROVED_DIFFERENCES
                    or report.get("approved_collection_rules") != runtime.COLLECTION_RULES
                    or report.get("prerequisites") != prior
                    or report.get("collection_evidence") != runtime.path_label_evidence()
                    or report.get("synthetic_zip_evidence") != runtime.synthetic_zip_evidence()
                    or report.get("oracle_environment") != runtime.oracle_environment()
                    or type(report.get("semantic_changes")) is not int or report["semantic_changes"] != 1
                    or type(report.get("live_write_provider_calls")) is not int or report["live_write_provider_calls"] != 0
                    or report.get("controlled_write") != runtime.controlled_inventory((ROOT / "rust/crates/nsl-runtime/tests/fixtures/controlled-write-gate-oracle.tsv").read_bytes())):
                raise GateFailure("runtime exception/effect/collection policy changed")
        result[name] = dict(status="PASS", report_sha256=digest(raw), outputs=len(outputs))
    return dict(full_corpus=result, component_reports=prior)


def regenerate(repository, value):
    steps = oracle_steps(value); observations = []
    for iteration in range(2):
        outputs = {}
        with tempfile.TemporaryDirectory(prefix="nsl-r13-security-oracle-") as t:
            archive = Path(t).resolve(); compiler.export(repository, archive)
            for ref, (module, step) in steps.items():
                command = [sys.executable, *compiler.GENERATOR_PYTHON_FLAGS, str(Path(module.__file__).resolve()),
                           "--generate", step.name, "--archive", str(archive)]
                if module is compiler:
                    command += ["--compiler-input", str(ROOT / "rust/crates/nsl-compiler/tests/fixtures/compiler-oracle.tsv")]
                raw = subprocess.check_output(command, timeout=120)
                if raw != step.path().read_bytes():
                    raise GateFailure("unapproved security Oracle bytes: " + ref)
                outputs[ref] = dict(sha256=digest(raw), bytes=len(raw))
                print(f"R13-S03 Oracle {iteration + 1}/2: {ref} PASS", file=sys.stderr, flush=True)
        observations.append(outputs)
    if observations[0] != observations[1]:
        raise GateFailure("security independent archive bytes/hash differ")
    return observations[0]


def live_crypto(repository):
    with tempfile.TemporaryDirectory(prefix="nsl-r13-security-crypto-") as t:
        report = Path(t) / "crypto.json"
        subprocess.run([sys.executable, *compiler.GENERATOR_PYTHON_FLAGS, str(Path(crypto.__file__).resolve()),
                        "--oracle-repository", str(repository), "--output", str(report)], check=True, timeout=180)
        raw = report.read_bytes()
    if raw != crypto.CURRENT.read_bytes():
        raise GateFailure("live crypto observations or approved differences changed")
    value = compiler.load_manifest(raw)
    return dict(status="PASS", cases=value["case_count"], existing_approved_differences=value["approved_difference_count"],
                report_sha256=digest(raw))


def parse_listing(raw):
    lines = raw.decode("utf-8").splitlines()
    if any(line and not line.endswith(": test") for line in lines):
        raise GateFailure("unexpected native test listing")
    names = [line[:-6] for line in lines if line]
    if len(names) != len(set(names)):
        raise GateFailure("duplicated native test listing")
    return sorted(names)


def build_binaries(selected):
    metadata = json.loads(subprocess.check_output(["cargo", "metadata", "--locked", "--no-deps", "--format-version", "1"], cwd=ROOT / "rust"))
    packages = {p["id"]: p["name"] for p in metadata["packages"]}
    target_dir = Path(metadata["target_directory"]).resolve()
    built = subprocess.check_output(["cargo", "test", "--locked", "--workspace", "--all-targets", "--all-features", "--no-run", "--message-format=json"], cwd=ROOT / "rust")
    binaries = {}
    for line in built.splitlines():
        row = json.loads(line)
        if row.get("reason") != "compiler-artifact" or not row.get("executable") or row.get("profile", {}).get("test") is not True:
            continue
        target = row["target"]
        kind = target["kind"][0] if len(target["kind"]) == 1 else "unknown"
        crate = packages.get(row["package_id"], "dependency")
        key = crate + "/" + kind + "/" + target["name"]
        if key not in selected:
            continue
        path = Path(row["executable"]).resolve()
        if key in binaries or not path.is_file() or not path.is_relative_to(target_dir):
            raise GateFailure("ambiguous/outside native test executable: " + key)
        binaries[key] = path
    if set(binaries) != set(selected):
        raise GateFailure("missing security native executable")
    return binaries


def validate_test_run(stdout, selected, listed):
    text = stdout.decode("utf-8")
    summaries = SUMMARY.findall(text)
    expected = (len(selected), 0, 0, 0, len(listed) - len(selected))
    if len(summaries) != 1 or tuple(map(int, summaries[0])) != expected:
        raise GateFailure("native tests missing/failed/ignored or filter count changed")
    completed = COMPLETED.findall(text)
    if len(completed) != len(selected) or {name for name, status in completed if status == "ok"} != set(selected):
        raise GateFailure("native exact assertion completion changed")


def native_tests(value, manifest):
    selected = selection(value); binaries = build_binaries(selected); results = {}
    for key, path in sorted(binaries.items()):
        # Match Cargo's package-local test working directory, including the
        # existing filesystem/profile boundary fixtures.
        cwd = ROOT / "rust/crates" / key.split("/", 1)[0]
        listed = parse_listing(subprocess.check_output([str(path), "--list", "--format", "terse"], cwd=cwd, timeout=30))
        if listed != manifest["suite_tests"][key]:
            raise GateFailure("native source/features/listing changed: " + key)
        command = [str(path), "--exact", *selected[key], "--color", "never", "--test-threads", "1"]
        run = subprocess.run(command, cwd=cwd, capture_output=True, timeout=180)
        if run.returncode != 0:
            raise GateFailure("security native assertion failed: " + key)
        validate_test_run(run.stdout, selected[key], listed)
        results[key] = dict(status="PASS", tests=selected[key],
                            stdout_sha256=digest(run.stdout), stderr_sha256=digest(run.stderr))
        print(f"R13-S03 native: {key} ({len(selected[key])}) PASS", file=sys.stderr, flush=True)
    return results


def host_tests(value):
    expected = sorted({"test_bridge_harness.BridgeHarnessTests." + name
                       for family in value["families"].values() for name in family["host_tests"]})
    module = importlib.import_module("test_bridge_harness")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(module.BridgeHarnessTests)
    actual = sorted(test.id() for test in suite)
    if actual != expected:
        raise GateFailure("real OS host test inventory changed")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if (not result.wasSuccessful() or result.testsRun != len(expected) or result.skipped
            or result.expectedFailures or result.unexpectedSuccesses):
        raise GateFailure("real OS crash/timeout/protocol assertion failed or skipped")
    return dict(status="PASS", tests=actual, actual_os_child_processes=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle-repository", type=Path, default=ROOT)
    parser.add_argument("--prior-reports", type=Path, default=ROOT / "test")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    environment = runtime.oracle_environment()
    value = registry(); manifest = read_json(MANIFEST); validate_manifest(manifest, value)
    prior = prerequisites(args.prior_reports)
    outputs = regenerate(args.oracle_repository.resolve(), value)
    crypto_report = live_crypto(args.oracle_repository.resolve())
    native = native_tests(value, manifest); host = host_tests(value)
    subprocess.run([sys.executable, "-I", "-B", str(ROOT / "rust/tools/check_architecture.py")], check=True)
    report = dict(slice="R13-S03", status="PASS", oracle_commit=PIN, oracle_environment=environment,
                  families={name: dict(status="PASS", invariant=f["invariant"], native_assertion_references=len(f["native"]),
                                       oracle_outputs=f["oracle_outputs"], host_test_references=len(f["host_tests"]))
                            for name, f in value["families"].items()},
                  manifest_sha256=digest(MANIFEST.read_bytes()), registry_sha256=REGISTRY_SHA,
                  cargo_lock_sha256=digest((ROOT / "rust/Cargo.lock").read_bytes()),
                  input_files=len(manifest["files"]), prerequisites=prior,
                  oracle_outputs=outputs, regenerated_outputs=len(outputs), independent_archives=2,
                  identical_bytes_and_sha256=True, aggregate_sha256=digest(canonical(outputs)),
                  native_targets=native, native_test_functions=sum(len(v["tests"]) for v in native.values()),
                  host=host, live_crypto=crypto_report, architecture="PASS", new_approved_differences=[],
                  unapproved_differences=0, semantic_changes=0,
                  effect_assertions=dict(live_replay_write_provider_calls=0, automatic_write_retries=0,
                                         evidence="fingerprinted native port/tripwire assertions; not a process-wide business-call interceptor"),
                  release_coverage_and_new_fuzz_campaign="R13-S04")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(json.dumps(report, indent=2).encode() + b"\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (GateFailure, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print("R13-S03 security gate failed: " + str(error), file=sys.stderr)
        raise SystemExit(1)
