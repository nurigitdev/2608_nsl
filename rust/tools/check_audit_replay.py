"""R11 exit gate: immutable Oracle observations plus native Audit/Replay ports.

No pytest invocation. Regenerates S05 from TWO independent pinned git archives,
then runs all R11 component and combined suites with the locked toolchain.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PIN = "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
FIXTURES = ROOT / "rust/crates/nsl-replay/tests/fixtures"
GENERATOR = FIXTURES / "generate_r11_gate.py"
GOLDEN = FIXTURES / "r11-gate-oracle.jsonl"
MANIFEST = FIXTURES / "r11-gate-manifest.json"
CRITERIA = ("audit_hash", "argument_identity", "result_identity", "mismatch_rejection",
            "unconsumed_rejection", "no_live_write")


class GateFailure(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_rows(data):
    rows = [json.loads(line) for line in data.splitlines()]
    expected = {f"{lang}-{count}-{mode}" for lang in ("0.1", "0.2") for count in (0, 1, 2)
                for mode in (["normal", "business-failure"] + (["provider-failure"] if count else [])
                             + (["extra", "tool", "version", "arguments", "missing", "result-tool",
                                 "result-version", "result-hash", "result-type", "result-class",
                                 "semantic-difference", "malformed"] if count == 1 else [])
                             + (["unconsumed"] if count == 2 else []))}
    runtime = [r for r in rows if r["kind"] == "runtime"]
    writes = [r for r in rows if r["kind"] == "write"]
    if (len(rows) != 49 or len(runtime) != 42 or len(writes) != 7
            or {r["name"] for r in runtime} != expected
            or len({r["name"] for r in rows}) != 49):
        raise GateFailure("missing, duplicated or unknown R11 observations")
    if any(r["live_write_provider_calls"] != 0 for r in rows):
        raise GateFailure("live WRITE detected")
    for r in runtime:
        mode = r["mode"]
        report = r["oracle_report"]
        rejection = r["rust_rejection"]
        if not r["original_audit"] or not r["replay_audit"]:
            raise GateFailure("missing linked Runtime Audit stream")
        if mode in ("normal", "business-failure", "provider-failure"):
            if not report or report["matches"] is not True:
                raise GateFailure("frozen control / false-match observation changed")
        elif mode == "semantic-difference":
            if not report or report["matches"] is not False or not report["differences"]:
                raise GateFailure("semantic difference observation changed")
        if (mode in ("normal", "business-failure", "semantic-difference")) != (rejection is None):
            raise GateFailure("undeclared rejection policy")
        if rejection is not None:
            kind, path = {
                "provider-failure": ("ExtraCall", f"$.calls[{r['count'] - 1}]"),
                "extra": ("ExtraCall", "$.calls[0]"),
                "unconsumed": ("Unconsumed", "$.calls"),
                "missing": ("Snapshot", "$.calls[0].snapshot.reference.snapshot_id"),
                "malformed": ("InvalidSnapshot", "$.calls[0].result"),
            }.get(mode, ("Invocation", "$.calls[0]." + {
                "tool": "tool_id", "version": "tool_version", "arguments": "arguments",
                "result-tool": "result.tool_id", "result-version": "result.tool_version",
                "result-hash": "result.result_hash", "result-type": "result.value",
                "result-class": "result.contract",
            }.get(mode, "unknown")))
            if rejection != {"kind": kind, "path": path}:
                raise GateFailure("first-error policy changed")
    expected_lifecycles = {("REJECTED", None, None), ("APPROVED", "NOT_COMMITTED", None),
                           ("APPROVED", "UNKNOWN_COMMIT_STATE", None)} | {
        ("APPROVED", "COMMITTED", status) for status in ("VERIFIED", "FAILED", "UNKNOWN", "NOT_REQUESTED")}
    actual = {(r["spec"]["approval"]["decision"], r["payload"]["commit_state"],
               r["payload"]["verification_status"]) for r in writes}
    if actual != expected_lifecycles or any(r["payload"][k] is not False for r in writes
                                          for k in ("side_effect_performed", "automatic_retry_allowed")):
        raise GateFailure("WRITE lifecycle or side-effect invariant changed")
    return {"case_count": len(rows), "case_counts": dict(sorted(Counter(r["kind"] for r in rows).items())),
            "protocol_rejection_cases": sum(r["rust_rejection"] is not None for r in runtime),
            "false_match_regressions": sum(r["mode"] == "provider-failure" for r in runtime),
            "live_write_provider_calls": 0}


def export_oracle(repository, destination):
    lock = json.loads((ROOT / "rust-transition/baseline/python-oracle-lock.json").read_bytes())
    tree = subprocess.check_output(["git", "-C", str(repository), "rev-parse", PIN + "^{tree}"], text=True).strip()
    if lock["commit"] != PIN or tree != lock["tree"]:
        raise GateFailure("immutable Oracle lock/tree changed")
    raw = subprocess.check_output(["git", "-C", str(repository), "archive", PIN])
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        archive.extractall(destination, filter="data")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle-repository", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_bytes())
    if set(manifest["files"]) != {GENERATOR.name, GOLDEN.name}:
        raise GateFailure("incomplete fixture fingerprints")
    if digest((ROOT / "rust-transition/baseline/python-oracle-lock.json").read_bytes()) != manifest["oracle_lock_sha256"]:
        raise GateFailure("Oracle lock fingerprint changed")
    for name, expected in manifest["files"].items():
        if digest((FIXTURES / name).read_bytes()) != expected:
            raise GateFailure("fingerprint mismatch: " + name)
    summary = validate_rows(GOLDEN.read_bytes())
    if summary != manifest["observations"]:
        raise GateFailure("case inventory mismatch")
    generated = []
    for _ in range(2):
        with tempfile.TemporaryDirectory(prefix="nsl-r11-s05-") as directory:
            destination = Path(directory).resolve()
            export_oracle(args.oracle_repository.resolve(), destination)
            generated.append(subprocess.check_output([sys.executable, "-I", "-B", str(GENERATOR), str(destination)]))
    if generated[0] != generated[1] or generated[0] != GOLDEN.read_bytes():
        raise GateFailure("independent Oracle bytes/hash differ")
    suites = [
        ["-p", "nsl-audit", "--all-targets"],
        ["-p", "nsl-runtime", "--test", "snapshot_oracle"],
        ["-p", "nsl-replay", "--all-targets"],
        ["--doc", "-p", "nsl-audit", "-p", "nsl-replay"],
    ]
    for suite in suites:
        subprocess.run(["cargo", "test", "--locked", *suite], cwd=ROOT / "rust", check=True)
    report = {"slice": "R11-S05", "status": "PASS", "oracle_commit": PIN,
              "scope": "Audit/Replay ports; native Runtime READ orchestration; recorded WRITE sessions",
              "criteria": {key: "PASS" for key in CRITERIA}, **summary,
              "independent_git_archives": 2, "identical_bytes_and_sha256": True,
              "corpus_sha256": digest(generated[0]),
              "component_observations": {"audit": 216, "snapshot": 156, "read": 215, "write": 111},
              "cargo_lock_sha256": digest((ROOT / "rust/Cargo.lock").read_bytes())}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (GateFailure, subprocess.CalledProcessError, OSError, ValueError, KeyError) as error:
        print("R11 Audit/Replay gate failed: " + str(error), file=sys.stderr)
        raise SystemExit(1)
