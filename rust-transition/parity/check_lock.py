"""R13-S06 exact-source semantic parity candidate freeze admission."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "8352c9eefd89d28ca242198fc2d14316a342b5fd"
TREE = "dd7653766cf3f7ade750cc3369aa8d91ca55e679"
ORACLE = "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
EVIDENCE_COMMIT = "8738b34be00913bc8b607e1ad7113e283d02c5b5"
REPOSITORY = "nurigitdev/2608_nsl"
BASE_PATH = f"rust-transition/bundles/{SOURCE}/ci-evidence.json"
BASE_SHA = "11e4fd53bfbb4933e0542082877b009b13fe4882c5d28a4621481d5bbc690c67"
LOCK_PATH = ROOT / "rust-transition/baseline/rust-parity-lock.json"
REVALIDATION_PATH = Path(__file__).resolve().parent / "revalidation.json"
REVALIDATION_SHA = "faebb6e8d86ff85f846947e191907ad16aff3a9471264a0a163b24a7834369e6"
MAX_JSON = 2 * 1024 * 1024
MAX_DOWNLOAD = 32 * 1024 * 1024
METADATA = ("rust-transition/bundles/", "rust-transition/parity/", "rust-transition/baseline/rust-parity-lock.json", ".github/workflows/nsl-rust-parity.yml")
QUALITY = ("Check formatting", "Check crate dependency boundaries", "Run Clippy", "Run workspace tests")
PYTHON_QUALITY = ("Run authoritative NSL quality gate",)
WHEEL = "Build and verify NSL v0.2 wheel"
COMPILER = "Run the R13 Compiler full corpus gate"
RUNTIME = "Run the R13 Runtime full corpus gate"
SECURITY = "Run the R13 Security Worst-Case and Fault full gate"
PROPERTY = "Run deterministic properties and bounded campaigns"
GATES = {
    "GATE-R01": ("Python all-green Oracle baseline", []),
    "GATE-R02": ("Rust workspace/build quality", list(QUALITY)),
    "GATE-R03": ("Core/Money properties", [PROPERTY]),
    "GATE-R04": ("Compiler golden/differential", [COMPILER]),
    "GATE-R05": ("Canonical NSO byte equality", [COMPILER, "Run workspace tests"]),
    "GATE-R06": ("Required hash equality", [COMPILER, RUNTIME]),
    "GATE-R07": ("Runtime READ/CHECK/EMIT", [RUNTIME]),
    "GATE-R08": ("Approval/Checkpoint", [RUNTIME]),
    "GATE-R09": ("Idempotency", [RUNTIME]),
    "GATE-R10": ("Controlled WRITE safety", [RUNTIME, SECURITY]),
    "GATE-R11": ("UNKNOWN_COMMIT_STATE faults", [RUNTIME, SECURITY]),
    "GATE-R12": ("Post-write verification", [RUNTIME, SECURITY]),
    "GATE-R13": ("Package/Trust/Crypto", [RUNTIME, "Run the live cross-language crypto gate"]),
    "GATE-R14": ("Audit/Replay", ["Run the R11 Audit and Replay exit gate", RUNTIME]),
    "GATE-R15": ("Transitional runner integration", ["Run the one-job runner and mock host boundary gate", "Run the process failure classification and deadline gate", "Run the Worker and safe progress boundary gate", "Run the Python to Rust bridge and R12 exit gate"]),
    "GATE-R16": ("Coverage/Clippy/Fmt/Fuzz release", [*QUALITY, "Check qualification formatting and Clippy", PROPERTY, SECURITY, "Review exact dependencies and unsafe compiler controls", "Admit exact portable coverage and full release evidence"]),
}
REPORT_SLICES = {"R11-S05", "R12-S01", "R12-S02", "R12-S03", "R12-S04", "R12-S05", "R13-S01", "R13-S02", "R13-S03", "R13-S04"}


class FreezeError(ValueError):
    pass


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def parse(raw):
    if not raw or len(raw) > MAX_JSON:
        raise FreezeError("JSON size outside limits")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result: raise FreezeError("duplicate JSON key")
            result[key] = value
        return result
    def constant(_): raise FreezeError("nonfinite JSON number")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def blob(commit, path):
    return git("show", commit + ":" + path)


def metadata(path):
    return path.startswith(METADATA[:2]) or path in METADATA[2:]


def source_equivalence():
    changed = git("diff", "--name-only", SOURCE, "HEAD").decode().splitlines()
    dirty = git("diff", "HEAD", "--name-only").decode().splitlines()
    extra = git("ls-files", "--others", "--exclude-standard", "--", "rust", "nsl", "tools", "compatibility").decode().splitlines()
    if any(not metadata(path) for path in changed + dirty + extra):
        raise FreezeError("source changed outside freeze metadata")
    if git("rev-parse", SOURCE + "^{tree}").decode().strip() != TREE:
        raise FreezeError("Rust source tree mismatch")
    # Existing raw-byte source/corpus guards retain their own exact inventory.
    sys.path.insert(0, str(ROOT / "rust/qualification"))
    import release_gate
    release_gate.validate_inputs()


def base_evidence():
    raw = blob(EVIDENCE_COMMIT, BASE_PATH)
    if sha(raw) != BASE_SHA or (ROOT / BASE_PATH).read_bytes() != raw:
        raise FreezeError("original bundle qualification evidence changed")
    base = parse(raw)
    if base["status"] != "PASS" or base["source_commit"] != SOURCE or base["source_tree"] != TREE or base["oracle_commit"] != ORACLE:
        raise FreezeError("original qualification identity mismatch")
    for path in original_records():
        if (ROOT / path).read_bytes() != blob(EVIDENCE_COMMIT, path):
            raise FreezeError("original bundle record bytes changed")
    return base


def original_records():
    directory = f"rust-transition/bundles/{SOURCE}/"
    paths = git("ls-tree", "-r", "--name-only", EVIDENCE_COMMIT, "--", directory).decode().splitlines()
    paths.append("rust-transition/bundles/.gitattributes")
    return {p:sha(blob(EVIDENCE_COMMIT, p)) for p in sorted(paths)}


def validate_coverage_summary(c):
    counts = c["counts"]
    if len(counts) != 4 or any(type(n) is not int or n < 0 for n in counts):
        raise FreezeError("invalid coverage counters")
    line, lines, branch, branches = counts
    if not (line <= lines and branch <= branches and lines >= 22759 and branches >= 3146
            and 100 * line >= 99 * lines and 100 * branch >= 98 * branches
            and type(c["llvm_warnings"]) is int and c["llvm_warnings"] == 0 and c["status"] == "PASS"):
        raise FreezeError("coverage release threshold failed")
    if (c["statement_percent"] != round(100*line/lines,2) or c["branch_percent"] != round(100*branch/branches,2)
            or c["producer_inputs_match"] is not True):
        raise FreezeError("coverage summary differs from qualified counters")


def validate_workflow(run, head, required, coverage=False):
    if run["head_sha"] != head or run["status"] != "completed" or run["conclusion"] != "success" or type(run["run_attempt"]) is not int or run["run_attempt"] != 1:
        raise FreezeError("CI source/attempt/conclusion mismatch")
    jobs = run["jobs"]
    if len(jobs) != (3 if coverage else 2) or len({j["id"] for j in jobs}) != len(jobs): raise FreezeError("missing/duplicate CI jobs")
    if any(j["status"] != "completed" or j["conclusion"] != "success" for j in jobs): raise FreezeError("CI job did not pass")
    if coverage and len([j for j in jobs if j["name"] == "Qualified Rust coverage (Linux)"]) != 1:
        raise FreezeError("coverage producer job missing")
    for platform in ("linux", "windows"):
        selected = [j for j in jobs if ("ubuntu" if platform == "linux" else "windows") in j["name"].lower() or (platform == "linux" and "linux" in j["name"].lower() and "coverage" not in j["name"].lower())]
        if len(selected) != 1: raise FreezeError("missing/duplicate platform gate")
        steps = {s["name"]: s for s in selected[0]["steps"]}
        if any(name not in steps or steps[name]["conclusion"] != "success" for name in required):
            raise FreezeError("required CI step missing or failed")


def validate_revalidation(record):
    if record["slice"] != "R13-S06" or record["verification_commit"] != EVIDENCE_COMMIT or record["source_commit"] != SOURCE:
        raise FreezeError("revalidation source mismatch")
    required = sorted({step for _, steps in GATES.values() for step in steps})
    validate_workflow(record["workflows"]["rust"], EVIDENCE_COMMIT, required, coverage=True)
    validate_workflow(record["workflows"]["python"], EVIDENCE_COMMIT, PYTHON_QUALITY)
    validate_workflow(record["oracle_workflow"], ORACLE, PYTHON_QUALITY)
    # The immutable authoritative workflow builds/verifies the platform-neutral
    # wheel in its Windows job; Linux runs the quality command only.
    for run in (record["workflows"]["python"], record["oracle_workflow"]):
        job = next(j for j in run["jobs"] if "windows" in j["name"].lower())
        steps = {s["name"]: s for s in job["steps"]}
        if WHEEL not in steps or steps[WHEEL]["conclusion"] != "success":
            raise FreezeError("authoritative Windows wheel gate missing or failed")
    validate_coverage_summary(record["coverage"])
    for host in ("linux", "windows"):
        release = record["release"][host]
        if release["status"] != "PASS" or release["oracle_commit"] != ORACLE or release["counts"] != record["coverage"]["counts"] or release["evidence"]["coverage"] != record["coverage"]["sha256"]:
            raise FreezeError("release evidence mismatch")
        reports = record["gate_reports"][host]
        if (len(reports) != len(REPORT_SLICES) or {r["slice"] for r in reports} != REPORT_SLICES
                or any(r["status"] != "PASS" or r["oracle_commit"] != ORACLE for r in reports)):
            raise FreezeError("missing/failed differential or security reports")
        if canonical(next(r for r in reports if r["slice"] == "R13-S04")) != canonical(release):
            raise FreezeError("release report detached from gate reports")
        selected = [j for j in record["workflows"]["rust"]["jobs"] if ("ubuntu" if host == "linux" else "windows") in j["name"].lower()]
        if record["job_logs"][host]["job_id"] != selected[0]["id"]:
            raise FreezeError("gate log detached from CI job")
    return record


def expected_lock(base, record):
    validate_revalidation(record)
    oracle_raw = blob(SOURCE, "rust-transition/baseline/python-oracle-lock.json")
    oracle = parse(oracle_raw)
    if (oracle["commit"] != ORACLE or oracle["tree"] != git("rev-parse", ORACLE + "^{tree}").decode().strip()
            or sha(oracle_raw) != base["oracle_lock_sha256"] or sha(blob(SOURCE, "rust/Cargo.lock")) != base["cargo_lock_sha256"]):
        raise FreezeError("Oracle/tree/dependency origin binding mismatch")
    corpora = {name: dict(path=f"rust/qualification/snapshots/{name}.json", sha256=sha(blob(SOURCE, f"rust/qualification/snapshots/{name}.json"))) for name in ("compiler", "runtime", "security")}
    return dict(schema_version="1.0", slice="R13-S06", status="FROZEN", freeze_date="2026-12-10",
        scope="native_semantic_parity_candidate", repository=REPOSITORY,
        rust=dict(branch="transition/nsl-rust-v0.2.1", commit=SOURCE, tree=TREE, toolchain="1.99.1", cargo_lock_sha256=base["cargo_lock_sha256"]),
        python_oracle=dict(repository=oracle["repository"], branch=oracle["branch"], commit=ORACLE, tree=oracle["tree"], lock_path="rust-transition/baseline/python-oracle-lock.json", lock_sha256=base["oracle_lock_sha256"], wheel=oracle["wheel"]),
        versions=dict(implementation="0.2.1", languages=["0.1", "0.2"], ir=["1.0", "1.1"], profiles=["NSL-0.2-STRICT"], wire=dict(execution_job="1.0", runtime_result="1.0", progress_event="1.0")),
        bundles={target:dict(value, manifest_path=f"rust-transition/bundles/{SOURCE}/{target}/runtime-manifest.json") for target,value in base["bundle_artifacts"].items()}, corpus=dict(version="1.1.0", manifest_path="compatibility/v0_2_1/manifest.json", sha256=sha(blob(SOURCE, "compatibility/v0_2_1/manifest.json")), qualified_snapshots=corpora),
        approved_difference_policy=dict(source="frozen qualified snapshots and comparison code", snapshots=corpora, additional_r13_s06_differences=[]),
        qualification=dict(original_evidence_commit=EVIDENCE_COMMIT, original_evidence_path=BASE_PATH, original_evidence_sha256=BASE_SHA,
            original_records_sha256=original_records(),
            revalidation_path="rust-transition/parity/revalidation.json", revalidation_sha256=REVALIDATION_SHA, verification_commit=EVIDENCE_COMMIT,
            runtime_inputs_identical_to_bundle_source=True, original_workflows=base["workflows"], revalidation_workflows={k:dict(id=v["id"], attempt=v["run_attempt"], head_sha=v["head_sha"])for k,v in record["workflows"].items()}),
        coverage=record["coverage"], gates={key:dict(status="PASS", requirement=label, evidence="oracle_workflow; quality Linux/Windows, wheel Windows" if key=="GATE-R01"else "revalidation.workflows.rust/linux+windows", required_steps=[*PYTHON_QUALITY,WHEEL]if key=="GATE-R01"else steps) for key,(label,steps)in GATES.items()},
        production_primary=False, platform_admission="R14_NOT_STARTED", python_retirement=False)


def verify_document(value, expected):
    if canonical(value) != canonical(expected): raise FreezeError("lock differs from frozen source/evidence contract")


def github_bytes(path):
    gh = shutil.which("gh") or str(Path.home()/".local/bin/gh")
    environment = os.environ.copy(); environment["GH_HOST"] = "github.com"
    # Raw logs/ZIPs are captured to a file and never rendered to a terminal.
    # New gh versions otherwise reject ANSI bytes even with redirected output.
    help_text = subprocess.check_output([gh, "api", "--help"])
    flags = ["--allow-escape-sequences"] if b"--allow-escape-sequences" in help_text else []
    with tempfile.TemporaryFile() as out:
        subprocess.run([gh, "api", *flags, f"repos/{REPOSITORY}/" + path], env=environment, stdout=out, check=True, timeout=120)
        if out.tell() > MAX_DOWNLOAD: raise FreezeError("GitHub response outside limits")
        out.seek(0); return out.read()


def verify_live_workflow(record):
    path = f"actions/runs/{record['id']}/attempts/{record['run_attempt']}"
    actual = parse(github_bytes(path))
    for key in ("id", "head_sha", "path", "status", "conclusion", "run_attempt"):
        if actual[key] != record[key]: raise FreezeError("live GitHub run mismatch")
    jobs = parse(github_bytes(path + "/jobs?per_page=100"))["jobs"]
    view = lambda rows: [{k:j[k]for k in ("id","name","status","conclusion","steps")}for j in sorted(rows, key=lambda value:value["id"])]
    if canonical(view(jobs)) != canonical(view(record["jobs"])): raise FreezeError("live GitHub job/step mismatch")


def reports_from_log(raw):
    reports = []
    for line in raw.decode("utf-8").splitlines():
        start = line.find("{")
        if start < 0: continue
        try: value = parse(line[start:].encode("utf-8"))
        except ValueError: continue
        if isinstance(value, dict) and "slice" in value and "status" in value: reports.append(value)
    return reports


def verify_log(raw, host, record):
    if (sha(raw) != record["job_logs"][host]["sha256"]
            or canonical(reports_from_log(raw)) != canonical(record["gate_reports"][host])):
        raise FreezeError("live gate log bytes/reports changed")


def verify_bundle_zip(raw, expected, run_host=False):
    if len(raw) > MAX_DOWNLOAD or sha(raw) != expected["artifact_zip_sha256"]: raise FreezeError("bundle ZIP identity mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if set(z.namelist()) != {"runtime-bundle.tar", "bundle-report.json"} or len(z.namelist()) != 2:
            raise FreezeError("unexpected ZIP members")
        if any(e.file_size > MAX_DOWNLOAD for e in z.infolist()): raise FreezeError("ZIP member exceeds limit")
        transport = z.read("runtime-bundle.tar")
    if sha(transport) != expected["bundle_tar_sha256"]: raise FreezeError("bundle transport identity mismatch")
    sys.path.insert(0, str(ROOT / "rust/distribution"))
    import build_bundle as bundle
    target = expected["target"]
    names = {"nsl-rs-runtime-bundle", *["nsl-rs-runtime-bundle/" + n for n in (bundle.TARGETS[target], "runtime-manifest.json", "runtime-manifest.sha256", "compatibility-manifest.json")]}
    with tempfile.TemporaryDirectory(prefix="nsl-r13-s06-bundle-") as t, tarfile.open(fileobj=io.BytesIO(transport)) as tar:
        entries = tar.getmembers()
        if len(entries) != 5 or {e.name for e in entries} != names or any(not(e.isdir()if e.name=="nsl-rs-runtime-bundle"else e.isreg()) for e in entries):
            raise FreezeError("unexpected tar members")
        tar.extractall(t, filter="data")
        directory = Path(t)/"nsl-rs-runtime-bundle"
        m = bundle.inspect(directory, expected["manifest_sha256"])
        if m["source"]["commit"] != SOURCE or m["source"]["tree"] != TREE or m["binary"]["sha256"] != expected["binary_sha256"]:
            raise FreezeError("bundle source/binary mismatch")
        if run_host:
            bundle.smoke(directory/bundle.TARGETS[target], ROOT)
    return True


def verify_coverage_zip(raw, coverage):
    if len(raw) > MAX_DOWNLOAD or sha(raw) != coverage["artifact_zip_sha256"]: raise FreezeError("coverage ZIP identity mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if z.namelist() != ["report.json"] or z.getinfo("report.json").file_size > MAX_DOWNLOAD: raise FreezeError("coverage artifact inventory mismatch")
        data = z.read("report.json")
    if sha(data) != coverage["sha256"]: raise FreezeError("coverage report digest mismatch")
    sys.path.insert(0, str(ROOT / "rust/qualification"))
    import release_gate
    counts = release_gate.validate_coverage(parse(data), release_gate.validate_inputs())
    if counts != coverage["counts"]: raise FreezeError("coverage report counters mismatch")


def verify(lock_path=LOCK_PATH, live=False, artifacts=False):
    source_equivalence()
    base = base_evidence()
    record_raw = REVALIDATION_PATH.read_bytes()
    if not REVALIDATION_SHA or sha(record_raw) != REVALIDATION_SHA: raise FreezeError("revalidation evidence not finalized or changed")
    record = validate_revalidation(parse(record_raw))
    expected = expected_lock(base, record)
    verify_document(parse(lock_path.read_bytes()), expected)
    if live:
        for run in (record["oracle_workflow"], *record["workflows"].values()): verify_live_workflow(run)
        for role in base["workflows"].values():
            original = parse(github_bytes(f"actions/runs/{role['id']}/attempts/1"))
            if original["head_sha"] != SOURCE or original["status"] != "completed" or original["conclusion"] != "success": raise FreezeError("original source CI no longer matches")
        for host, item in record["job_logs"].items():
            verify_log(github_bytes(f"actions/jobs/{item['job_id']}/logs"), host, record)
        item = parse(github_bytes(f"actions/artifacts/{record['coverage']['artifact_id']}"))
        if item["expired"] or item["workflow_run"]["head_sha"] != EVIDENCE_COMMIT or item["digest"] != "sha256:" + record["coverage"]["artifact_zip_sha256"]: raise FreezeError("live coverage artifact mismatch")
        verify_coverage_zip(github_bytes(f"actions/artifacts/{item['id']}/zip"), record["coverage"])
    if artifacts:
        for target, data in base["bundle_artifacts"].items():
            item = parse(github_bytes(f"actions/artifacts/{data['artifact_id']}"))
            if item["expired"] or item["workflow_run"]["head_sha"] != SOURCE or item["digest"] != "sha256:" + data["artifact_zip_sha256"]: raise FreezeError("live artifact identity mismatch")
            raw = github_bytes(f"actions/artifacts/{data['artifact_id']}/zip")
            verify_bundle_zip(raw, data, run_host=(target == ("x86_64-pc-windows-msvc" if os.name=="nt" else "x86_64-unknown-linux-gnu")))
    return dict(slice="R13-S06", status="PASS", candidate="FROZEN", rust_source=SOURCE, oracle=ORACLE,
                gates=16, coverage=record["coverage"], live_github=live, artifacts_verified=artifacts, production_primary=False)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live-github", action="store_true"); p.add_argument("--artifacts", action="store_true")
    args = p.parse_args()
    try: print(json.dumps(verify(live=args.live_github, artifacts=args.artifacts), sort_keys=True))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile) as error:
        print("R13-S06 parity lock rejected: " + type(error).__name__, file=sys.stderr); raise SystemExit(1)
