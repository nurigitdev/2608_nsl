"""R13-S04 fresh ELF-owned coverage, with LLVM-native instantiation summaries.

Profiles are never mixed between executable build IDs. Native per-function
summaries are grouped by definition location, using LLVM's max-then-sum rule.
No coverage warning, missing test/profile, or smaller denominator is waived.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
NIGHTLY = "nightly-2026-11-15"
MINIMUM = {"lines": 22759, "branches": 3146}
REQUIRED = {"lines": 99, "branches": 98}


class CoverageFailure(Exception):
    pass


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def command(args, *, cwd=ROOT / "rust", env=None, timeout=180):
    run = subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                         capture_output=True, timeout=timeout)
    if run.returncode:
        raise CoverageFailure(f"command failed ({run.returncode}): {args[0]}\n" + run.stderr.decode(errors="replace")[-3000:])
    return run


def llvm_command(args):
    run = command(args)
    if run.stderr.strip():
        raise CoverageFailure("LLVM diagnostic is not waived: " + run.stderr.decode(errors="replace")[:2000])
    return run.stdout


def tools():
    sysroot = Path(command(["rustc", "+" + NIGHTLY, "--print", "sysroot"]).stdout.decode().strip())
    version = command(["rustc", "+" + NIGHTLY, "-vV"]).stdout.decode()
    host = next(line.split(": ", 1)[1] for line in version.splitlines() if line.startswith("host: "))
    if host != "x86_64-unknown-linux-gnu":
        raise CoverageFailure("coverage collector is qualified for Linux x86_64 ELF")
    base = sysroot / "lib/rustlib" / host / "bin"
    return {name: base / name for name in ("llvm-cov", "llvm-profdata", "llvm-readobj")}, version


def binary_id(executable, llvm):
    notes = llvm_command([llvm["llvm-readobj"], "--notes", executable]).decode()
    ids = re.findall(r"Build ID: ([0-9a-f]+)", notes)
    if len(ids) != 1:
        raise CoverageFailure("missing/ambiguous ELF executable build ID")
    return ids[0]


def profile_id(profile, llvm):
    raw = llvm_command([llvm["llvm-profdata"], "show", "--binary-ids", profile]).decode()
    if raw.count("Binary IDs:") != 1:
        raise CoverageFailure("missing profile binary identity")
    ids = raw.split("Binary IDs:", 1)[1].split()
    if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]+", ids[0]):
        raise CoverageFailure("missing/ambiguous profile build ID")
    return ids[0]


def max_summary(left, right):
    return [max(a, b) for a, b in zip(left, right, strict=True)]


def totals(groups):
    files = defaultdict(lambda: [0, 0, 0, 0])
    for (filename, _line, _column), values in groups.items():
        files[filename] = [a + b for a, b in zip(files[filename], values, strict=True)]
    return dict(sorted(files.items()))


def function_summaries(text):
    """Pinned native report columns: name; region triple; line triple; branch triple."""
    result = {}
    filename = None
    for line in text.splitlines():
        if line.startswith("File '") and line.endswith("':"):
            filename = str(Path(line[6:-2]).resolve())
        fields = line.split()
        if len(fields) != 10 or fields[0] in ("Name", "TOTAL"):
            continue
        if not all(fields[i].isdigit() for i in (1, 2, 4, 5, 7, 8)):
            raise CoverageFailure("invalid LLVM native summary row")
        if not filename:
            raise CoverageFailure("LLVM function row lacks file identity")
        key = filename, fields[0]
        if key in result:
            raise CoverageFailure("duplicate native function summary")
        line_total, line_miss, branch_total, branch_miss = (int(fields[i]) for i in (4, 5, 7, 8))
        if line_miss > line_total or branch_miss > branch_total:
            raise CoverageFailure("invalid native covered/total counts")
        result[key] = [line_total - line_miss, line_total, branch_total - branch_miss, branch_total]
    return result


def groups_from_export(export, native_text, scope):
    if export.get("type") != "llvm.coverage.json.export" or len(export.get("data", [])) != 1:
        raise CoverageFailure("invalid LLVM JSON export")
    data = export["data"][0]
    native = function_summaries(native_text)
    expected = {}
    for row in data["files"]:
        name = str(Path(row["filename"]).resolve())
        if name in scope:
            s = row["summary"]
            expected[name] = [s["lines"]["covered"], s["lines"]["count"],
                              s["branches"]["covered"], s["branches"]["count"]]
    groups = {}
    seen = set()
    for function in data["functions"]:
        regions = function["regions"]
        if not regions:
            continue
        expanded = {r[6] for r in regions if r[7] == 1}
        ids = [i for i in range(len(function["filenames"])) if i not in expanded]
        if not ids:
            continue
        main = ids[0]
        name = str(Path(function["filenames"][main]).resolve())
        if name not in scope:
            continue
        identity = name, function["name"]
        if identity not in native or identity in seen:
            raise CoverageFailure("missing/duplicate native function identity")
        seen.add(identity)
        location = min((r[0], r[1]) for r in regions if r[5] == main)
        key = name, *location
        groups[key] = max_summary(groups.get(key, [0] * 4), native[identity])
    if seen != set(native) or totals(groups) != dict(sorted(expected.items())):
        raise CoverageFailure("definition-group aggregation differs from native LLVM file summary")
    return groups


def export_one(executable, profile, llvm, scope, *, allow_empty=False):
    if profile_id(profile, llvm) != binary_id(executable, llvm):
        raise CoverageFailure("profile/executable build IDs differ")
    sections = llvm_command([llvm["llvm-readobj"], "--sections", executable])
    has_map, has_functions = b"llvm_covmap" in sections, b"llvm_covfun" in sections
    if not has_map and not has_functions:
        info = llvm_command([llvm["llvm-profdata"], "show", profile]).decode()
        if not allow_empty or not re.search(r"^Total functions: 0$", info, re.MULTILINE):
            raise CoverageFailure("unqualified empty coverage mapping")
        return {}, sha(b"empty mapping; zero native tests; zero profile functions"), sha(b"")
    if not has_map or not has_functions:
        raise CoverageFailure("incomplete executable coverage mapping")
    raw = llvm_command([llvm["llvm-cov"], "export", "--skip-expansions",
                        "--instr-profile=" + str(profile), executable])
    value = json.loads(raw)
    files = sorted(str(Path(f["filename"]).resolve()) for f in value["data"][0]["files"]
                   if str(Path(f["filename"]).resolve()) in scope)
    if not files:
        return {}, sha(raw), sha(b"")
    text = llvm_command([llvm["llvm-cov"], "report", "--show-functions",
                         "--instr-profile=" + str(profile), executable, *files]).decode()
    return groups_from_export(value, text, scope), sha(raw), sha(text.encode())


def owned_profile(raw, directory, started_ns, known_ids, llvm):
    if raw.is_symlink() or not raw.resolve().is_relative_to(directory.resolve()):
        raise CoverageFailure("profile path escaped owned run")
    if raw.stat().st_mtime_ns < started_ns:
        raise CoverageFailure("stale profile predates invocation")
    bid = profile_id(raw, llvm)
    if bid not in known_ids:
        raise CoverageFailure("profile belongs to an unknown executable")
    return bid


def build_artifacts(target, environment, output):
    result = {}
    for owner, manifest in (("workspace", ROOT / "rust/Cargo.toml"),
                            ("qualification", ROOT / "rust/qualification/Cargo.toml")):
        meta = json.loads(command(["cargo", "+" + NIGHTLY, "metadata", "--locked", "--offline",
                                   "--no-deps", "--format-version", "1", "--manifest-path", manifest], env=environment).stdout)
        members = {p["id"]: p for p in meta["packages"] if p["id"] in meta["workspace_members"]}
        args = ["cargo", "+" + NIGHTLY, "test", "--locked", "--offline", "--all-targets", "--all-features",
                "--no-run", "--message-format=json", "--manifest-path", manifest, "--target-dir", target]
        if owner == "workspace":
            args += ["--workspace"]
        run = command(args, env=environment, timeout=600)
        (output / (owner + "-build.jsonl")).write_bytes(run.stdout)
        (output / (owner + "-build.log")).write_bytes(run.stderr)
        for line in run.stdout.splitlines():
            row = json.loads(line)
            if row.get("reason") != "compiler-artifact" or not row.get("executable") or row["package_id"] not in members:
                continue
            path = Path(row["executable"]).resolve()
            if not path.is_relative_to(target.resolve()) or not path.is_file():
                raise CoverageFailure("executable outside owned target directory")
            package = members[row["package_id"]]
            key = owner + "/" + package["name"] + "/" + row["target"]["name"] + "/" + str(row["profile"]["test"])
            if key in result:
                raise CoverageFailure("duplicate owned executable")
            result[key] = dict(path=path, cwd=Path(package["manifest_path"]).parent,
                               test=row["profile"]["test"], sha256=sha(path.read_bytes()))
    return dict(sorted(result.items()))


def test_completion(stdout, expected=None):
    text = stdout.decode()
    matches = re.findall(r"test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored; (\d+) measured; (\d+) filtered out;", text)
    if len(matches) != 1 or any(int(n) for n in matches[0][1:]):
        raise CoverageFailure("test failure/skip/reduced selection")
    count = int(matches[0][0])
    names = re.findall(r"^test (.+) \.\.\. ok\r?$", text, re.MULTILINE)
    if len(names) != count or len(set(names)) != count:
        raise CoverageFailure("test completion count mismatch")
    if expected is not None and sorted(names) != sorted(expected):
        raise CoverageFailure("exact native test inventory mismatch")
    return count


def threshold(values, minimum=MINIMUM, required=REQUIRED):
    covered_l, total_l, covered_b, total_b = values
    for name, covered, total in (("lines", covered_l, total_l), ("branches", covered_b, total_b)):
        if type(covered) is not int or type(total) is not int or not 0 <= covered <= total:
            raise CoverageFailure("invalid coverage counters")
        if total < minimum[name]:
            raise CoverageFailure("coverage denominator shrank: " + name)
        if 100 * covered < required[name] * total:
            raise CoverageFailure("coverage threshold unmet: " + name)


def native_inputs():
    pinned = json.loads((ROOT / "rust/crates/nsl-integration/security-full-baseline.json").read_bytes())["files"]
    paths = {ROOT / p for p in pinned}
    for pattern in ("*/src/**/*.rs", "*/tests/**/*.rs"):
        paths.update((ROOT / "rust/crates").glob(pattern))
    paths.update((ROOT / "rust/qualification").glob("src/**/*.rs"))
    paths.update((ROOT / "rust/qualification").glob("tests/**/*.rs"))
    paths.update((Path(__file__).resolve(), ROOT / "rust/qualification/Cargo.toml", ROOT / "rust/qualification/Cargo.lock"))
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in sorted(paths)}


def collect(output, target):
    output.mkdir(parents=True, exist_ok=False)
    llvm, version = tools()
    scope = {str(p.resolve()): sha(p.read_bytes()) for p in (ROOT / "rust/crates").glob("*/src/**/*.rs")}
    producer_inputs = native_inputs()
    environment = os.environ.copy()
    environment["RUSTFLAGS"] = "-C instrument-coverage -Z coverage-options=branch"
    environment["CARGO_TARGET_DIR"] = str(target)
    environment["LLVM_PROFILE_FILE"] = str(output / "build-profiles/%m-%p.profraw")
    artifacts = build_artifacts(target, environment, output)
    by_id = {}
    for key, artifact in artifacts.items():
        bid = binary_id(artifact["path"], llvm)
        if bid in by_id:
            raise CoverageFailure("duplicate executable build identity")
        artifact["build_id"] = bid
        by_id[bid] = key
    profiles = defaultdict(list)
    executions = {}
    for index, (key, artifact) in enumerate(artifacts.items()):
        directory = output / "raw" / str(index)
        directory.mkdir(parents=True)
        env = environment | {"LLVM_PROFILE_FILE": str(directory / "%m-%p.profraw")}
        args = [artifact["path"], "--test-threads=1", "--color=never"] if artifact["test"] else [artifact["path"], "--help"]
        # Compare timestamps from the same filesystem clock. Kernel timestamps
        # can lag Python's high-resolution realtime clock even for a new file.
        marker = directory / ".invocation-start"
        marker.write_text(artifact["sha256"])
        started_ns = marker.stat().st_mtime_ns
        expected = None
        if artifact["test"]:
            listing = command([artifact["path"], "--list", "--format=terse"], cwd=artifact["cwd"], env=env).stdout.decode()
            rows = [line for line in listing.splitlines() if line]
            if any(not line.endswith(": test") for line in rows):
                raise CoverageFailure("unexpected native test listing")
            expected = [line[:-6] for line in rows]
            if len(expected) != len(set(expected)):
                raise CoverageFailure("duplicate native test listing")
        run = subprocess.run([str(a) for a in args], cwd=artifact["cwd"], env=env, capture_output=True, timeout=180)
        (output / f"{index}-stdout.log").write_bytes(run.stdout)
        (output / f"{index}-stderr.log").write_bytes(run.stderr)
        count = test_completion(run.stdout, expected) if artifact["test"] and run.returncode == 0 else None
        if artifact["test"] and count is None:
            raise CoverageFailure("owned test executable failed: " + key)
        if not artifact["test"] and (run.returncode != 1 or run.stdout):
            raise CoverageFailure("normal runner usage negative control changed")
        raw_files = sorted(directory.rglob("*.profraw"))
        if not raw_files:
            raise CoverageFailure("missing fresh profile: " + key)
        observed = set()
        for raw in raw_files:
            bid = owned_profile(raw, directory, started_ns, by_id, llvm)
            profiles[bid].append(raw)
            observed.add(bid)
        if artifact["build_id"] not in observed or sha(artifact["path"].read_bytes()) != artifact["sha256"]:
            raise CoverageFailure("missing own profile or executable changed during test")
        executions[key] = dict(tests=count, names=expected, profiles=len(raw_files), stdout_sha256=sha(run.stdout), stderr_sha256=sha(run.stderr))
        print("R13-S04 isolated: " + key + " PASS", flush=True)
    all_groups = {}
    reports = {}
    for index, (bid, key) in enumerate(by_id.items()):
        if not profiles[bid]:
            raise CoverageFailure("unprofiled owned executable")
        profile = output / f"{index}.profdata"
        llvm_command([llvm["llvm-profdata"], "merge", *profiles[bid], "-o", profile])
        groups, export_sha, summary_sha = export_one(artifacts[key]["path"], profile, llvm, scope,
                                                   allow_empty=executions[key]["tests"] == 0)
        for location, values in groups.items():
            all_groups[location] = max_summary(all_groups.get(location, [0] * 4), values)
        reports[key] = dict(build_id=bid, binary_sha256=artifacts[key]["sha256"],
                            profile_sha256=sha(profile.read_bytes()), export_sha256=export_sha,
                            native_summary_sha256=summary_sha, groups=len(groups))
    if any(sha(Path(p).read_bytes()) != h for p, h in scope.items()):
        raise CoverageFailure("source changed during collection")
    if native_inputs() != producer_inputs:
        raise CoverageFailure("native test, corpus, lock or collector changed during collection")
    files = totals(all_groups)
    values = [sum(v[i] for v in files.values()) for i in range(4)]
    relative = lambda p: Path(p).relative_to(ROOT).as_posix()
    missing = [dict(file=relative(p), line=line, column=column, counts=v)
               for (p, line, column), v in sorted(all_groups.items())
               if v[0] < v[1] or v[2] < v[3]]
    (output / "missing-groups.json").write_text(json.dumps(missing, indent=2) + "\n")
    report = dict(slice="R13-S04", phase="coverage", toolchain=NIGHTLY, compiler=version,
                  policy="LLVM definition-location max-then-sum, per executable build ID; no exclusions",
                  producer_inputs_sha256=producer_inputs,
                  source_sha256={relative(p): h for p, h in scope.items()}, executions=executions, objects=reports, llvm_warnings=0,
                  files={relative(p): v for p, v in files.items()}, counts=values, thresholds=REQUIRED, minimum_denominators=MINIMUM,
                  statement_percent=round(100 * values[0] / values[1], 2),
                  branch_percent=round(100 * values[2] / values[3], 2), status="FAIL")
    try:
        threshold(values)
    except CoverageFailure as error:
        report["failure"] = str(error)
    else:
        report["status"] = "PASS"
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "counts", "statement_percent", "branch_percent")}))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = collect(args.output.resolve(), args.target.resolve())
        raise SystemExit(0 if result["status"] == "PASS" else 1)
    except (CoverageFailure, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print("R13-S04 coverage failed: " + str(error), flush=True)
        raise SystemExit(1)
