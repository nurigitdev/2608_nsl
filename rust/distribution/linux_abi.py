"""Pinned Ubuntu 20.04 GNU build and independent glibc 2.31 admission smoke."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

DIRECTORY = Path(__file__).resolve().parent
POLICY = DIRECTORY / "linux-build-environment.json"
TARGET = "x86_64-unknown-linux-gnu"
MINIMUM = "2.31"
SHARED_LIBRARIES = {"libgcc_s.so.1", "libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "librt.so.1", "ld-linux-x86-64.so.2"}


class AbiError(ValueError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def image_chain(image, index_raw, manifest_raw):
    index_digest = image["reference"].split("@")[1]
    if "sha256:" + digest(index_raw) != index_digest:
        raise AbiError("OCI index digest mismatch")
    index = json.loads(index_raw)
    selected = [d for d in index["manifests"] if d.get("platform") == dict(architecture="amd64", os="linux")]
    if len(selected) != 1 or selected[0]["digest"] != "sha256:" + digest(manifest_raw):
        raise AbiError("OCI amd64 manifest digest mismatch")
    if json.loads(manifest_raw)["config"]["digest"] != image["image_id"]:
        raise AbiError("OCI configuration digest mismatch")
    return selected[0]["digest"]


def chain_from_files(image, prefix):
    return image_chain(image, (DIRECTORY / f"images/{prefix}-index.oci").read_bytes(),
                       (DIRECTORY / f"images/{prefix}-manifest.oci").read_bytes())


def validate_image(actual, image, manifest_digest):
    # Classic Docker exposes the config ID; containerd may expose the pinned
    # index/platform descriptor instead. All are verified nodes of one OCI DAG.
    approved = {image["image_id"], image["reference"].split("@")[1], manifest_digest}
    if actual["Id"] not in approved or actual["Architecture"] != "amd64" or actual["Os"] != "linux":
        raise AbiError("Linux image content identity mismatch")


def policy():
    p = json.loads(POLICY.read_bytes())
    if p["schema_version"] != "1.0" or p["target_triple"] != TARGET or p["minimum_glibc"] != MINIMUM:
        raise AbiError("Linux ABI policy changed")
    for image in (p["build_image"], p["smoke_image"]):
        if (image["glibc"] != MINIMUM or image["architecture"] != "amd64"
                or not re.fullmatch(r"docker.io/library/[a-z-]+@sha256:[a-f0-9]{64}", image["reference"])
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", image["image_id"])):
            raise AbiError("unpinned Linux image")
    if digest((DIRECTORY / "linux-build-packages.tsv").read_bytes()) != p["build_image"]["packages_sha256"]:
        raise AbiError("Linux build inventory changed")
    chain_from_files(p["build_image"], "build")
    chain_from_files(p["smoke_image"], "smoke")
    return p


def run(args, **kwargs):
    return subprocess.check_output([str(a) for a in args], timeout=kwargs.pop("timeout", 120), **kwargs)


def container(image, mounts=(), interactive=False):
    args = ["docker", "run", "--rm", "--platform", "linux/amd64", "--network", "none", "--read-only",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user", f"{os.getuid()}:{os.getgid()}",
            "--tmpfs", "/tmp:rw,nosuid,size=256m"]
    if interactive:
        args.append("-i")
    for source, destination, writable in mounts:
        if "," in str(source):
            raise AbiError("unsupported Docker mount path")
        args += ["--mount", f"type=bind,src={source},dst={destination}" + ("" if writable else ",readonly")]
    return args + [image]


def prepare():
    p = policy()
    for key in ("build_image", "smoke_image"):
        image = p[key]
        subprocess.run(["docker", "pull", "--platform", "linux/amd64", image["reference"]], check=True, timeout=300)
        actual = json.loads(run(["docker", "image", "inspect", image["reference"]]))[0]
        manifest = chain_from_files(image, "build" if key == "build_image" else "smoke")
        validate_image(actual, image, manifest)
        print(json.dumps(dict(phase="verified-oci-identity", image=key, docker_id=actual["Id"],
                              index=image["reference"].split("@")[1], manifest=manifest, config=image["image_id"])), flush=True)
        if run(container(image["reference"]) + ["getconf", "GNU_LIBC_VERSION"]).decode().strip() != "glibc " + MINIMUM:
            raise AbiError("Linux image libc mismatch")
    build = p["build_image"]["reference"]
    packages = run(container(build) + ["dpkg-query", "-W", "-f=${binary:Package}\t${Version}\n"])
    packages = b"\n".join(sorted(packages.splitlines())) + b"\n"
    if digest(packages) != p["build_image"]["packages_sha256"]:
        raise AbiError("Linux image packages mismatch")
    if run(container(build) + ["gcc", "-dumpfullversion"]).decode().strip() != p["build_image"]["gcc"]:
        raise AbiError("Linux compiler mismatch")
    if run(container(build) + ["ld", "--version"]).decode().splitlines()[0] != p["build_image"]["linker"]:
        raise AbiError("Linux linker mismatch")
    return dict(kind="pinned-oci", os="Ubuntu 20.04.6 LTS", policy_sha256=digest(POLICY.read_bytes()),
                build_image=p["build_image"], smoke_image=p["smoke_image"])


def compile_runner(environment, source, build, cargo_home, sysroot, epoch):
    build.mkdir()
    private_cargo = build.parent / "container-cargo"
    private_cargo.mkdir()
    # Cargo receives a private copy of only the registry cache, not credentials,
    # user configuration or host executables. Dependency resolution stays offline.
    shutil.copytree(cargo_home / "registry", private_cargo / "registry")
    mounts = ((source, "/nsl-source", False), (sysroot, "/nsl-rust", False),
              (build, "/nsl-build", True), (private_cargo, "/nsl-cargo", True))
    args = container(environment["build_image"]["reference"], mounts)
    image = args.pop()
    for name, value in dict(PATH="/nsl-rust/bin:/usr/bin:/bin", HOME="/tmp", RUSTC="/nsl-rust/bin/rustc",
            CARGO_HOME="/nsl-cargo", CARGO_TARGET_DIR="/nsl-build", CARGO_INCREMENTAL="0", SOURCE_DATE_EPOCH=str(epoch),
            CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="/usr/bin/gcc",
            CARGO_ENCODED_RUSTFLAGS="--remap-path-prefix=/nsl-source=/nsl-source\x1f--remap-path-prefix=/nsl-cargo=/nsl-cargo").items():
        args += ["--env", name + "=" + value]
    args += ["--workdir", "/nsl-source/rust", image, "/nsl-rust/bin/cargo", "build", "--locked", "--offline",
             "--release", "--no-default-features", "--target", TARGET, "--manifest-path", "/nsl-source/rust/Cargo.toml",
             "-p", "nsl-cli", "--bin", "nsl-rs-runner"]
    subprocess.run(args, check=True, timeout=900)


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", value):
        raise AbiError("unsupported glibc symbol version")
    values = tuple(map(int, value.split(".")))
    return values + (0,) * (3 - len(values))


def symbols(text):
    names = set(re.findall(r"Name:\s+(GLIBC_[^\s]+)", text))
    if not names:
        raise AbiError("missing glibc symbol requirements")
    values = sorted((name.removeprefix("GLIBC_") for name in names), key=version)
    if any(version(value) > version(MINIMUM) for value in values):
        raise AbiError("binary exceeds glibc 2.31 baseline")
    return values


def analyze(environment, binary):
    prefix = container(environment["build_image"]["reference"], ((binary, "/nsl-runner", False),))
    required = symbols(run(prefix + ["readelf", "--version-info", "--wide", "/nsl-runner"]).decode())
    dynamic = run(prefix + ["readelf", "--dynamic", "--wide", "/nsl-runner"]).decode()
    needed = sorted(set(re.findall(r"\(NEEDED\).*\[([^\]]+)\]", dynamic)))
    if not needed or not set(needed) <= SHARED_LIBRARIES:
        raise AbiError("unsupported baseline shared library")
    program = run(prefix + ["readelf", "--program-headers", "--wide", "/nsl-runner"]).decode()
    interpreter = re.findall(r"Requesting program interpreter:\s*([^\]]+)\]", program)
    if interpreter != ["/lib64/ld-linux-x86-64.so.2"]:
        raise AbiError("unsupported GNU program interpreter")
    return dict(os="linux", libc="glibc", minimum_supported=MINIMUM, maximum_required=required[-1],
                symbol_versions=required, needed=needed, interpreter=interpreter[0])


def smoke(environment, binary, source):
    example = source / "rust/crates/nsl-cli/examples/runner"
    args = container(environment["smoke_image"]["reference"],
        ((binary, "/nsl-runner", False), (example, "/nsl-example", False)), interactive=True)
    result = subprocess.run(args + ["/nsl-runner", "--host-profile", "/nsl-example/host.json"],
        input=(example / "job.json").read_bytes(), capture_output=True, timeout=30)
    if result.returncode or result.stderr or result.stdout != (example / "result.json").read_bytes():
        raise AbiError("Ubuntu 20.04 minimum ABI execution failed")
    return dict(status="PASS", image=environment["smoke_image"]["reference"], glibc=MINIMUM,
                exact_result_bytes=True, live_write_provider_calls=0)


def validate_claims(abi, environment):
    p = policy()
    if (environment.get("kind") != "pinned-oci" or environment.get("policy_sha256") != digest(POLICY.read_bytes())
            or environment.get("build_image") != p["build_image"] or environment.get("smoke_image") != p["smoke_image"]):
        raise AbiError("unapproved Linux build environment")
    if (abi.get("os") != "linux" or abi.get("libc") != "glibc" or abi.get("minimum_supported") != MINIMUM
            or not isinstance(abi.get("symbol_versions"), list) or not abi["symbol_versions"]):
        raise AbiError("Linux ABI identity mismatch")
    observed = symbols("\n".join("Name: GLIBC_" + value for value in abi["symbol_versions"]))
    if observed != abi["symbol_versions"] or abi.get("maximum_required") != observed[-1]:
        raise AbiError("Linux ABI summary mismatch")
    if (abi.get("interpreter") != "/lib64/ld-linux-x86-64.so.2" or not isinstance(abi.get("needed"), list)
            or not abi["needed"] or sorted(set(abi["needed"])) != abi["needed"] or not set(abi["needed"]) <= SHARED_LIBRARIES):
        raise AbiError("Linux loader identity mismatch")
