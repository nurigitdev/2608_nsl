"""R10-S03 live cross-language gate. Uses an independent frozen git archive.

Python 3.12 with the Oracle's cryptography/cffi/pycparser versions is required.
Only synthetic test seeds and in-memory package data are used. No pytest call.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_STORED

ROOT = Path(__file__).resolve().parents[2]
PIN = "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
FIXTURES = ROOT / "rust/crates/nsl-package/tests/fixtures"
HISTORICAL = FIXTURES / "crypto-cross-language.json"
GOLDEN = FIXTURES / "crypto-cross-language-r12-s02.json"
CURRENT = FIXTURES / "crypto-cross-language-r12-s05.json"
APPROVED = frozenset({"approved-weak-key/raw-0", "approved-weak-key/raw-1",
                      "approved-weak-key/raw-2", "approved-weak-key/package-ir11"})
INPUTS = (
    "rust-transition/baseline/python-oracle-lock.json", "rust/Cargo.lock",
    "rust/tools/check_crypto.py", "rust/crates/nsl-package/examples/crypto_interop.rs",
    "rust/crates/nsl-package/tests/fixtures/package-oracle.tsv",
    "rust/crates/nsl-package/tests/fixtures/ed25519-oracle.tsv",
    "rust/crates/nsl-package/tests/fixtures/ed25519-manifest.json",
)


class GateFailure(Exception):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def compare(name, direction, expected, actual):
    difference = name in APPROVED
    if difference:
        raw = expected is True and actual is False
        package = (isinstance(expected, dict) and expected.get("ok") is True
                   and actual == {"ok": False, "code": "NSP_INVALID_SIGNATURE"})
        if not (raw or package):
            raise GateFailure(f"approved weak-key rejection changed: {name}")
    elif expected != actual or type(expected) is not type(actual):
        raise GateFailure(f"cross-language mismatch: {name}")
    return dict(name=name, direction=direction,
                expected_sha256=digest(canonical(expected)), actual_sha256=digest(canonical(actual)),
                approved_difference="strict-weak-key" if difference else None)


def inventory():
    return {name: digest((ROOT / name).read_bytes()) for name in INPUTS}


def export_oracle(repository, destination):
    lock = json.loads((ROOT / INPUTS[0]).read_text(encoding="utf-8"))
    if lock["commit"] != PIN:
        raise GateFailure("Oracle lock commit changed")
    tree = subprocess.check_output(["git", "-C", str(repository), "rev-parse", PIN + "^{tree}"], text=True).strip()
    if tree != lock["tree"]:
        raise GateFailure("Oracle tree differs from lock")
    data = subprocess.check_output(["git", "-C", str(repository), "archive", PIN])
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(destination, filter="data")


def native_binary():
    subprocess.run(["cargo", "build", "--locked", "-p", "nsl-package", "--example", "crypto_interop"],
                   cwd=ROOT / "rust", check=True)
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--no-deps", "--format-version", "1"], cwd=ROOT / "rust"))
    suffix = ".exe" if os.name == "nt" else ""
    return Path(metadata["target_directory"]) / "debug/examples" / ("crypto_interop" + suffix)


def native(binary, requests):
    result = subprocess.run([str(binary)], input=canonical(requests), capture_output=True, check=True)
    output = json.loads(result.stdout)
    if not isinstance(output, list) or len(output) != len(requests):
        raise GateFailure("native response count/type mismatch")
    return output


def fixture_rows(name):
    return {line.split("\t", 1)[0]: json.loads(bytes.fromhex(line.split("\t", 1)[1]))
            for line in (FIXTURES / name).read_text(encoding="utf-8").splitlines() if not line.startswith("#")}


def repack(data, transform, drop=None, artifact_tamper=False):
    output = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as source, ZipFile(output, "w", compression=ZIP_STORED) as target:
        for member in source.infolist():
            if member.filename == drop:
                continue
            content = source.read(member)
            if member.filename == "signature.json":
                content = canonical(transform(json.loads(content)))
            if artifact_tamper and member.filename.endswith(".nso"):
                content = content[:-1] + bytes([content[-1] ^ 1])
            info = ZipInfo(member.filename, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            target.writestr(info, content)
    return output.getvalue()


def live_gate(oracle_root, binary):
    # This process has imported no NSL module before inserting the fresh archive.
    sys.path.insert(0, str(oracle_root))
    import cryptography
    import nsl
    from importlib.metadata import version
    from nsl.adapters.ed25519 import Ed25519PackageSigner, Ed25519TrustStore
    from nsl.nsp import NspBuilder
    from nsl.nsp_signatures import signature_message, encode_signature_metadata
    from nsl.nsp_verification import NspVerifier, NspVerificationPolicy, NspVerificationError
    from nsl.security import RuntimeEnvironment

    if sys.version_info[:2] != (3, 12) or not Path(nsl.__file__).resolve().is_relative_to(oracle_root):
        raise GateFailure("requires Python 3.12 and independently exported Oracle modules")
    lock = json.loads((ROOT / INPUTS[0]).read_text(encoding="utf-8"))
    for name in ("cryptography", "cffi", "pycparser"):
        if version(name) != lock["dependency_identity"]["installed_on_both_ci_jobs"][name]:
            raise GateFailure(f"Oracle crypto dependency differs: {name}")

    policy = NspVerificationPolicy(RuntimeEnvironment.PRODUCTION)
    records = []
    def raw_verify(request):
        return Ed25519TrustStore({k: bytes.fromhex(v) for k,v in request["keys"].items()}).verify(
            algorithm=request["algorithm"], key_id=request["key_id"],
            message=bytes.fromhex(request["message"]), signature=bytes.fromhex(request["signature"]))

    def inspect(request):
        try:
            package = NspVerifier(policy=policy, signature_verifier=Ed25519TrustStore(
                {k:bytes.fromhex(v) for k,v in request["keys"].items()})).verify(bytes.fromhex(request["wire"]))
            return dict(ok=True, manifest=package.manifest.to_data(),
                        metadata=encode_signature_metadata(package.signature).hex(),
                        artifacts=[s.artifact.hex() for s in package.skills])
        except NspVerificationError as error:
            return dict(ok=False, code=str(error.code))

    def verify_pair(name, request, expected_acceptance=False):
        expected = raw_verify(request) if request["op"] == "verify" else inspect(request)
        accepted = expected if isinstance(expected, bool) else expected["ok"]
        if accepted is not expected_acceptance:
            raise GateFailure(f"unexpected Oracle acceptance: {name}")
        actual = native(binary, [request])[0]
        records.append(compare(name, "bidirectional-negative" if not expected_acceptance else "python-to-rust", expected, actual))

    original = fixture_rows("ed25519-oracle.tsv")
    sign_rows = [(name, row) for name,row in original.items() if row["kind"] == "sign"]
    requests = [dict(op="sign", **row["input"]) for _,row in sign_rows]
    signed = native(binary, requests)
    for (name,row), result in zip(sign_rows, signed, strict=True):
        data = row["input"]
        signer = Ed25519PackageSigner(data["key_id"], bytes.fromhex(data["seed"]))
        expected = dict(public_key=signer.public_key_bytes.hex(), signature=signer.sign(bytes.fromhex(data["message"])).hex())
        if expected != {k:row["oracle"][1][k] for k in expected}:
            raise GateFailure(f"R10-S02 original bytes changed: {name}")
        records.append(compare(name + "/bytes", "byte-equality", expected, result))
        request = dict(op="verify", keys={data["key_id"]:result["public_key"]}, algorithm="Ed25519",
                       key_id=data["key_id"], message=data["message"], signature=result["signature"])
        records.append(compare(name + "/rust-to-python", "rust-to-python", True, raw_verify(request)))
        request["signature"] = expected["signature"]
        verify_pair(name + "/python-to-rust", request, True)

    package_rows = fixture_rows("package-oracle.tsv")
    selections = {"ir10": package_rows["build-one"]["input"],
                  "ir11": package_rows["build-ir11"]["input"], "mixed": package_rows["build-mixed"]["input"]}
    packages = []
    for index, (key_id,seed) in enumerate([("publisher.production-1", bytes(range(1,33))),
                                        ("x"*128, bytes(32)), ("safe._:/-", bytes([255])*32)]):
        for label, artifacts in selections.items():
            packages.append((f"package-{label}-key{index}", dict(op="build", key_id=key_id, seed=seed.hex(), artifacts=artifacts)))
    outputs = native(binary, [request for _,request in packages])
    for (name,request), result in zip(packages, outputs, strict=True):
        signer = Ed25519PackageSigner(request["key_id"], bytes.fromhex(request["seed"]))
        package = NspBuilder().build([bytes.fromhex(s) for s in request["artifacts"]], signer=signer)
        expected = dict(wire=package.data.hex(), manifest=package.manifest.to_data(),
                        metadata=encode_signature_metadata(package.signature).hex(),
                        message=signature_message(package.package_hash, signer.algorithm, signer.key_id).hex(),
                        public_key=signer.public_key_bytes.hex(), signature=package.signature.signature_bytes().hex())
        records.append(compare(name + "/bytes", "byte-equality", expected, result))
        keys = {signer.key_id:signer.public_key_bytes.hex()}
        py_result = inspect(dict(wire=result["wire"], keys=keys))
        if py_result.get("ok") is not True:
            raise GateFailure(f"Rust package rejected by Oracle: {name}")
        records.append(compare(name + "/rust-to-python", "rust-to-python",
                               inspect(dict(wire=expected["wire"], keys=keys)), py_result))
        verify_pair(name + "/python-to-rust", dict(op="inspect", wire=expected["wire"], keys=keys), True)

    # Negatives start with bytes actually returned by the Rust signer/builder.
    base = outputs[0]
    key_id = packages[0][1]["key_id"]
    keys = {key_id:base["public_key"]}
    raw = dict(op="verify", algorithm="Ed25519", key_id=key_id, keys=keys,
               message=base["message"], signature=base["signature"])
    wrong = Ed25519PackageSigner(key_id, bytes(32)).public_key_bytes.hex()
    for name, changes in [("wrong-key", dict(keys={key_id:wrong})), ("unknown-key", dict(keys={})),
                          ("wrong-algorithm", dict(algorithm="RSA")),
                          ("message-tamper", dict(message=(bytes.fromhex(raw["message"])+b"changed").hex()))]:
        verify_pair("raw-"+name, raw | changes)
    for size in (0,1,63,65):
        verify_pair(f"raw-length-{size}", raw | dict(signature=(b"x"*size).hex()))
    for position in (0,31,32,63):
        sig=bytearray.fromhex(base["signature"]);sig[position]^=1
        verify_pair(f"raw-signature-bit-{position}", raw | dict(signature=sig.hex()))

    wire = bytes.fromhex(base["wire"])
    request = dict(op="inspect", wire=base["wire"], keys=keys)
    for name, changes in [("wrong-key", dict(keys={key_id:wrong})), ("unknown-key", dict(keys={}))]:
        verify_pair("package-"+name, request | changes)
    def modified(name, transform, **options):
        verify_pair("package-"+name, request | dict(wire=repack(wire, transform, **options).hex()))
    modified("tampered-signature", lambda m: m | dict(signature=("A" if m["signature"][0]!="A" else "B")+m["signature"][1:]))
    for size in (0,1,63,65):
        modified(f"signature-length-{size}", lambda m,size=size: m | dict(signature=base64.urlsafe_b64encode(b"x"*size).decode().rstrip("=")))
    modified("wrong-algorithm", lambda m: m | dict(algorithm="RSA"))
    modified("hash-substitution", lambda m: m | dict(package_sha256="sha256:"+"f"*64))
    modified("missing-signature", lambda m:m, drop="signature.json")
    modified("artifact-tamper", lambda m:m, artifact_tamper=True)
    alias = repack(wire, lambda m: m | dict(key_id="alias"))
    verify_pair("package-key-id-substitution", request | dict(wire=alias.hex(), keys={"alias":base["public_key"]}))

    for index in range(3):
        row = original[f"approved-weak-identity-{index}"]
        request = dict(op="verify", **row["input"])
        verify_pair(f"approved-weak-key/raw-{index}", request, True)
    identity = bytes([1])+bytes(31)
    forged = repack(bytes.fromhex(outputs[1]["wire"]), lambda m: m | dict(
        signature=base64.urlsafe_b64encode(identity+bytes(32)).decode().rstrip("=")))
    verify_pair("approved-weak-key/package-ir11", dict(op="inspect", wire=forged.hex(), keys={key_id:identity.hex()}), True)

    if {row["name"] for row in records if row["approved_difference"]} != APPROVED:
        raise GateFailure("approved difference inventory changed")
    return dict(slice="R10-S03", oracle_commit=PIN, cryptography=cryptography.__version__,
                inputs=inventory(), case_count=len(records), approved_difference_count=len(APPROVED),
                directions={direction:sum(row["direction"]==direction for row in records)
                            for direction in sorted({row["direction"] for row in records})}, cases=records)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle-repository", type=Path, default=ROOT)
    parser.add_argument("--write-report", type=Path)
    parser.add_argument("--output", type=Path)
    args=parser.parse_args()
    binary=native_binary()
    with tempfile.TemporaryDirectory(prefix="nsl-r10-s03-oracle-") as directory:
        oracle=Path(directory).resolve()
        export_oracle(args.oracle_repository.resolve(), oracle)
        report=live_gate(oracle, binary)
    # Preserve the frozen observations; a new report binds the runner's reviewed
    # workspace-edge lock without overwriting historical Oracle/security files.
    if report["cases"] != json.loads(HISTORICAL.read_bytes())["cases"]:
        raise GateFailure("historical cross-language case outcomes changed")
    if digest(GOLDEN.read_bytes()) != "f5bfa337b8f785fb8e3ff07e0330d17de5993fbe22b48bc7ab70f08152472ca7":
        raise GateFailure("R12-S02 evidence changed")
    if report["cases"] != json.loads(GOLDEN.read_bytes())["cases"]:
        raise GateFailure("R12-S02 outcomes changed")
    encoded=json.dumps(report, indent=2, ensure_ascii=False).encode("utf-8")+b"\n"
    if args.write_report:
        args.write_report.write_bytes(encoded)
    elif encoded != CURRENT.read_bytes():
        raise GateFailure("live cross-language report differs from the pinned golden evidence")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(encoded)
    print(json.dumps(dict(status="PASS", oracle=PIN, case_count=report["case_count"],
                          directions=report["directions"], approved_differences=report["approved_difference_count"],
                          report_sha256=digest(encoded)), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (GateFailure, subprocess.CalledProcessError, OSError, ValueError) as error:
        print("R10-S03 crypto gate failed: "+str(error), file=sys.stderr)
        raise SystemExit(1)
