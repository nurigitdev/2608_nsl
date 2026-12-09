"""R13-S05: build and inspect an immutable, default-feature Rust runner bundle."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import linux_abi

ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "https://github.com/nurigitdev/2608_nsl"
ORACLE = "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
TOOLCHAIN = "1.99.1"
TARGETS = {"x86_64-unknown-linux-gnu": "nsl-rs-runner",
           "x86_64-pc-windows-msvc": "nsl-rs-runner.exe"}
RUNTIME = dict(implementation_version="0.2.1", language_versions=["0.1", "0.2"],
               ir_versions=["1.0", "1.1"], profiles=["NSL-0.2-STRICT"],
               wire_versions=dict(execution_job="1.0", runtime_result="1.0", progress_event="1.0"),
               host_profiles=["DEVELOPMENT_MOCK"], live_write_provider=False)
MAX_BINARY = 128 * 1024 * 1024
MAX_MANIFEST = 1024 * 1024


class BundleError(ValueError):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise BundleError("duplicate manifest key")
        result[key] = value
    return result


def parse(data):
    if not data or len(data) > MAX_MANIFEST:
        raise BundleError("manifest size outside limits")
    def invalid_constant(_):
        raise BundleError("nonfinite manifest number")
    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid_constant)


def command(args, **kwargs):
    return subprocess.check_output([str(a) for a in args], **kwargs)


def git(repository, *args):
    return command(["git", "-C", repository, *args])


def source_identity(repository, commit):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise BundleError("explicit full source commit required")
    actual = git(repository, "rev-parse", commit + "^{commit}").decode().strip()
    tree = git(repository, "rev-parse", commit + "^{tree}").decode().strip()
    if actual != commit:
        raise BundleError("source commit mismatch")
    return dict(repository=REPOSITORY, commit=commit, tree=tree)


def payload(binary, corpus, source, compiler, cargo, lock, oracle_lock, epoch, full_corpora, abi, build_environment):
    target = compiler["host"]
    if target not in TARGETS or compiler.get("release") != TOOLCHAIN:
        raise BundleError("unsupported compiler or native target")
    if not 0 < len(binary) <= MAX_BINARY:
        raise BundleError("binary size outside limits")
    c = parse(corpus)
    if c["oracle_commit"] != ORACLE or c["corpus_version"] != "1.1.0" or c["schema_version"] != "1.0":
        raise BundleError("compatibility identity changed")
    manifest = dict(format="NEX-NSL-RUST-RUNTIME-BUNDLE", schema_version="1.0", source=source,
        rust_toolchain=dict(channel=TOOLCHAIN, rustc=compiler, cargo=cargo), target_triple=target,
        cargo_lock_sha256=sha(lock), binary=dict(filename=TARGETS[target], sha256=sha(binary), size_bytes=len(binary)),
        runtime=RUNTIME, platform_abi=abi, build_environment=build_environment,
        build=dict(profile="release", default_features=False, features=[], locked=True,
            offline=True, source_date_epoch=epoch, source="git archive", incremental=False,
            path_remapping=["<source>=/nsl-source", "<cargo-home>=/nsl-cargo"],
            builder_sha256=sha(Path(__file__).read_bytes()),
            support_sha256={p.relative_to(linux_abi.DIRECTORY).as_posix(): sha(p.read_bytes()) for p in
                (Path(linux_abi.__file__), linux_abi.POLICY, linux_abi.DIRECTORY / "linux-build-packages.tsv", *sorted((linux_abi.DIRECTORY / "images").glob("*.oci")))}),
        compatibility=dict(filename="compatibility-manifest.json", corpus_version=c["corpus_version"],
            sha256=sha(corpus), oracle_commit=ORACLE, oracle_lock_sha256=sha(oracle_lock), full_corpus_manifests=full_corpora))
    raw = canonical(manifest)
    return {TARGETS[target]: binary, "compatibility-manifest.json": corpus,
            "runtime-manifest.json": raw,
            "runtime-manifest.sha256": (sha(raw) + "  runtime-manifest.json\n").encode("ascii")}


def read_regular(path, maximum):
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise BundleError("bundle member must be a regular file")
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    if not data or len(data) > maximum:
        raise BundleError("bundle member size outside limits")
    return data


def inspect(bundle, expected_manifest_sha256):
    if not re.fullmatch(r"[a-f0-9]{64}", expected_manifest_sha256):
        raise BundleError("trusted manifest SHA-256 required")
    if bundle.is_symlink() or bundle.is_junction() or not bundle.is_dir():
        raise BundleError("bundle directory required")
    raw = read_regular(bundle / "runtime-manifest.json", MAX_MANIFEST)
    if sha(raw) != expected_manifest_sha256:
        raise BundleError("trusted runtime manifest digest mismatch")
    m = parse(raw)
    target = m["target_triple"]
    if target not in TARGETS or m["format"] != "NEX-NSL-RUST-RUNTIME-BUNDLE" or m["schema_version"] != "1.0":
        raise BundleError("unsupported bundle identity")
    required = {TARGETS[target], "runtime-manifest.json", "runtime-manifest.sha256", "compatibility-manifest.json"}
    if {p.name for p in bundle.iterdir()} != required:
        raise BundleError("missing or extra bundle members")
    if m["runtime"] != RUNTIME or m["runtime"]["live_write_provider"] is not False or m["source"]["repository"] != REPOSITORY:
        raise BundleError("runtime identity changed")
    if any(not re.fullmatch(r"[a-f0-9]{40}", m["source"][k]) for k in ("commit", "tree")):
        raise BundleError("source identity invalid")
    if m["rust_toolchain"]["channel"] != TOOLCHAIN or m["rust_toolchain"]["rustc"]["release"] != TOOLCHAIN or m["rust_toolchain"]["rustc"]["host"] != target:
        raise BundleError("toolchain identity changed")
    if (m["build"]["profile"] != "release" or m["build"]["features"] != [] or m["build"]["default_features"] is not False
            or m["build"]["locked"] is not True or m["build"]["offline"] is not True or m["build"]["incremental"] is not False
            or m["build"]["source"] != "git archive" or type(m["build"]["source_date_epoch"]) is not int):
        raise BundleError("non-default release profile")
    if target == linux_abi.TARGET:
        linux_abi.validate_claims(m["platform_abi"], m["build_environment"])
    elif m["platform_abi"] != dict(os="windows", environment="msvc") or m["build_environment"].get("kind") != "native" or m["build_environment"].get("os") != "Windows":
        raise BundleError("Windows build environment identity mismatch")
    expected_checksum = (sha(raw) + "  runtime-manifest.json\n").encode("ascii")
    if read_regular(bundle / "runtime-manifest.sha256", 256) != expected_checksum:
        raise BundleError("manifest checksum mismatch")
    binary = read_regular(bundle / TARGETS[target], MAX_BINARY)
    if type(m["binary"]["size_bytes"]) is not int or m["binary"] != dict(filename=TARGETS[target], sha256=sha(binary), size_bytes=len(binary)):
        raise BundleError("binary digest/identity mismatch")
    corpus = read_regular(bundle / "compatibility-manifest.json", MAX_MANIFEST)
    c = parse(corpus)
    if (m["compatibility"]["filename"] != "compatibility-manifest.json" or m["compatibility"]["sha256"] != sha(corpus)
            or m["compatibility"]["corpus_version"] != c["corpus_version"] or c["corpus_version"] != "1.1.0"
            or m["compatibility"]["oracle_commit"] != ORACLE or c["oracle_commit"] != ORACLE):
        raise BundleError("compatibility digest/identity mismatch")
    return m


def publish(destination, members):
    # mkdir is the reservation: an existing entry is never overwritten, even if
    # its bytes match. Only this invocation's newly created directory is cleaned.
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.mkdir()
    try:
        for name, data in members.items():
            if name not in {"nsl-rs-runner", "nsl-rs-runner.exe", "runtime-manifest.json", "runtime-manifest.sha256", "compatibility-manifest.json"}:
                raise BundleError("unexpected output member")
            (destination / name).write_bytes(data)
        binary = destination / parse(members["runtime-manifest.json"])["binary"]["filename"]
        binary.chmod(0o755)
        inspect(destination, sha(members["runtime-manifest.json"]))
    except BaseException:
        shutil.rmtree(destination)
        raise


def smoke(binary, source):
    example = source / "rust/crates/nsl-cli/examples/runner"
    run = subprocess.run([str(binary), "--host-profile", str(example / "host.json")],
        input=(example / "job.json").read_bytes(), capture_output=True, timeout=30)
    if run.returncode or run.stderr or run.stdout != (example / "result.json").read_bytes():
        raise BundleError("release runner READ smoke mismatch")
    return dict(status="PASS", exact_result_bytes=True, live_write_provider_calls=0)


def archive_bundle(bundle, destination, manifest_sha256, epoch):
    if destination.resolve().is_relative_to(bundle.resolve()):
        raise BundleError("transport must be outside bundle")
    m = inspect(bundle, manifest_sha256)
    # An inner tar preserves Linux executable mode through Actions' outer ZIP.
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as stream, tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        directory = tarfile.TarInfo("nsl-rs-runtime-bundle")
        directory.type = tarfile.DIRTYPE; directory.mode = 0o755; directory.mtime = epoch
        tar.addfile(directory)
        for path in sorted(bundle.iterdir()):
            data = read_regular(path, MAX_BINARY if path.name == m["binary"]["filename"] else MAX_MANIFEST)
            entry = tarfile.TarInfo("nsl-rs-runtime-bundle/" + path.name)
            entry.mode = 0o755 if path.name == m["binary"]["filename"] else 0o644
            entry.mtime = epoch; entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return sha(destination.read_bytes())


def build(repository, commit, target, destination, archive):
    if destination.exists() or destination.is_symlink() or archive.exists() or archive.is_symlink():
        raise BundleError("immutable destination already exists")
    identity = source_identity(repository, commit)
    remote = git(repository, "remote", "get-url", "origin").decode().strip()
    if remote.removesuffix(".git").rstrip("/") != REPOSITORY and remote != "git@github.com:nurigitdev/2608_nsl.git":
        raise BundleError("repository identity changed")
    compiler_text = command(["rustc", "+" + TOOLCHAIN, "-vV"]).decode().strip()
    compiler = dict(line.split(": ", 1) for line in compiler_text.splitlines()[1:])
    if target not in TARGETS or compiler.get("host") != target or compiler.get("release") != TOOLCHAIN:
        raise BundleError("only supported native pinned-toolchain builds are admitted")
    cargo = command(["cargo", "+" + TOOLCHAIN, "--version"]).decode().strip()
    build_environment = (linux_abi.prepare() if target == linux_abi.TARGET else
        dict(kind="native", os=platform.system(), release=platform.release(), version=platform.version()))
    epoch = int(git(repository, "show", "-s", "--format=%ct", commit).decode().strip())
    with tempfile.TemporaryDirectory(prefix="nsl-r13-s05-source-") as temporary:
        source = Path(temporary) / "source"
        source.mkdir()
        source_archive = git(repository, "archive", "--format=tar", commit)
        with tarfile.open(fileobj=io.BytesIO(source_archive)) as tar:
            tar.extractall(source, filter="data")
        config = tomllib.loads((source / "rust/rust-toolchain.toml").read_text())
        workspace = tomllib.loads((source / "rust/Cargo.toml").read_text())["workspace"]["package"]
        lock = (source / "rust-transition/baseline/python-oracle-lock.json").read_bytes()
        if config["toolchain"]["channel"] != TOOLCHAIN or workspace != dict(version="0.2.1", edition="2024", **{"rust-version": TOOLCHAIN}, publish=False) or parse(lock)["commit"] != ORACLE:
            raise BundleError("frozen source versions changed")
        # Reuse the complete existing corpus validator, including semantic NSO
        # checks; no second corpus schema or hash policy is introduced here.
        check = "import sys;sys.path.insert(0,sys.argv[1]);from tools.rust_transition.verify_compatibility_corpus import verify;print(verify(__import__('pathlib').Path(sys.argv[1])/'compatibility/v0_2_1'))"
        subprocess.run([sys.executable, "-I", "-B", "-c", check, str(source)], check=True)
        environment = os.environ.copy()
        for key in ("RUSTFLAGS", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
            environment.pop(key, None)
        cargo_home = Path(environment.get("CARGO_HOME", Path.home() / ".cargo")).resolve()
        environment.update(CARGO_TARGET_DIR=str(Path(temporary) / "build"), CARGO_INCREMENTAL="0", SOURCE_DATE_EPOCH=str(epoch),
            CARGO_ENCODED_RUSTFLAGS=f"--remap-path-prefix={source}=/nsl-source\x1f--remap-path-prefix={cargo_home}=/nsl-cargo")
        args = ["cargo", "+" + TOOLCHAIN, "build", "--locked", "--offline", "--release", "--no-default-features",
                "--target", target, "--manifest-path", str(source / "rust/Cargo.toml"), "-p", "nsl-cli", "--bin", "nsl-rs-runner"]
        if target == linux_abi.TARGET:
            sysroot = Path(command(["rustc", "+" + TOOLCHAIN, "--print", "sysroot"]).decode().strip())
            linux_abi.compile_runner(build_environment, source, Path(environment["CARGO_TARGET_DIR"]), cargo_home, sysroot, epoch)
        else:
            subprocess.run(args, cwd=source / "rust", env=environment, check=True, timeout=900)
        binary = Path(environment["CARGO_TARGET_DIR"]) / target / "release" / TARGETS[target]
        result = smoke(binary, source)
        if target == linux_abi.TARGET:
            abi = linux_abi.analyze(build_environment, binary)
            minimum_smoke = linux_abi.smoke(build_environment, binary, source)
        else:
            abi = dict(os="windows", environment="msvc")
            minimum_smoke = None
        full = {name: sha((source / ("rust/qualification/snapshots/" + name + ".json")).read_bytes()) for name in ("compiler", "runtime", "security")}
        members = payload(read_regular(binary, MAX_BINARY), (source / "compatibility/v0_2_1/manifest.json").read_bytes(),
            identity, compiler, cargo, (source / "rust/Cargo.lock").read_bytes(), lock, epoch, full, abi, build_environment)
        publish(destination, members)
        # Verify and execute the actual copied artifact as well as its producer.
        result = smoke(destination / TARGETS[target], source)
        transport_sha = archive_bundle(destination, archive, sha(members["runtime-manifest.json"]), epoch)
        extracted = Path(temporary) / "transport"
        with tarfile.open(archive) as tar:
            tar.extractall(extracted, filter="data")
        inspect(extracted / "nsl-rs-runtime-bundle", sha(members["runtime-manifest.json"]))
        smoke(extracted / "nsl-rs-runtime-bundle" / TARGETS[target], source)
        if target == linux_abi.TARGET:
            minimum_smoke = linux_abi.smoke(build_environment, extracted / "nsl-rs-runtime-bundle" / TARGETS[target], source)
    return dict(slice="R13-S05", status="PASS", source=identity, target_triple=target,
        manifest_sha256=sha(members["runtime-manifest.json"]), binary_sha256=sha(members[TARGETS[target]]),
        compatibility_sha256=sha(members["compatibility-manifest.json"]), smoke=result,
        bundle_tar_sha256=transport_sha, bundle_members=sorted(members), minimum_abi_smoke=minimum_smoke, parity_frozen=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    b = subs.add_parser("build")
    b.add_argument("--repository", type=Path, default=ROOT)
    b.add_argument("--commit", required=True)
    b.add_argument("--target", choices=sorted(TARGETS), required=True)
    b.add_argument("--output", type=Path, required=True)
    b.add_argument("--archive", type=Path, required=True)
    b.add_argument("--report", type=Path, required=True)
    v = subs.add_parser("verify")
    v.add_argument("--bundle", type=Path, required=True)
    v.add_argument("--expected-manifest-sha256", required=True)
    args = parser.parse_args()
    if args.action == "build":
        # Keep the final component intact so resolve() cannot hide a symlink.
        output, archive, report_path = (p.absolute() for p in (args.output, args.archive, args.report))
        if report_path.resolve().is_relative_to(output.resolve()) or archive.resolve().is_relative_to(output.resolve()) or report_path.resolve() == archive.resolve():
            raise BundleError("report and transport must be distinct and outside bundle")
        if args.report.exists() or args.report.is_symlink():
            raise BundleError("immutable report already exists")
        report = build(args.repository.resolve(), args.commit, args.target, output, archive)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(report, indent=2) + "\n")
    else:
        m = inspect(args.bundle, args.expected_manifest_sha256)
        report = dict(status="PASS", source=m["source"], binary=m["binary"])
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (BundleError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, tarfile.TarError):
        # Release tooling also avoids echoing fixture, endpoint or local paths.
        print("R13-S05 bundle validation/build failed", file=sys.stderr)
        raise SystemExit(1)
