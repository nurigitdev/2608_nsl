"""PYH-S05: native Ed25519 qualification and explicit Oracle differences."""
from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import distribution, version
import json
from pathlib import Path
import subprocess
import sys

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import nacl
import nacl._sodium as native_module
from nacl.bindings import crypto_core_ed25519_is_valid_point
from nacl.bindings import crypto_core as core_binding
from nacl.exceptions import UnavailableError
from nacl.signing import VerifyKey

import nsl.adapters.ed25519 as adapter
import nsl.nsp_verification as package_module
from nsl.adapters.ed25519 import Ed25519PackageSigner, Ed25519TrustStore
from nsl.compiler import NslCompiler
from nsl.nsp import NspBuilder
from nsl.nsp_signatures import (
    NspSignatureMetadata, decode_signature_metadata, encode_signature_metadata,
    signature_message,
)
from nsl.nsp_verification import (
    NspVerificationCode, NspVerificationError, NspVerificationPolicy, NspVerifier,
)
from nsl.security import RuntimeEnvironment
from nsl.tools import ToolContractCatalog
from tools.wheel_release import WheelReleaseError, inspect_wheel
from tests.test_wheel_release import _wheel


ROOT = Path(__file__).resolve().parents[1]
IDENTITY = bytes([1]) + bytes(31)
KEY_ID = "publisher.production-1"
SEED = bytes(range(1, 33))  # Synthetic deterministic test material only.
ROWS = []
for line in (ROOT / "rust/crates/nsl-package/tests/fixtures/ed25519-oracle.tsv").read_text().splitlines()[1:]:
    name, encoded = line.split("\t")
    ROWS.append((name, json.loads(bytes.fromhex(encoded))))
POLICY_PATH = ROOT / "tests/fixtures/python_hardening_s05_ed25519.json"
POLICY = json.loads(POLICY_PATH.read_text())
PACKAGES = json.loads((ROOT / "tests/fixtures/python_hardening_s05_packages.json").read_text())["cases"]
MANIFEST = ROOT / "docs/security/python_hardening_s05_dependency_review.json"


def observe(row):
    data, kind = row["input"], row["kind"]
    if kind == "sign":
        signer = Ed25519PackageSigner(data["key_id"], bytes.fromhex(data["seed"]))
        return dict(public_key=signer.public_key_bytes.hex(),
                    signature=signer.sign(bytes.fromhex(data["message"])).hex(),
                    algorithm=signer.algorithm, key_id=signer.key_id)
    if kind == "signer_new":
        return bool(Ed25519PackageSigner(data["key_id"], bytes.fromhex(data["seed"])))
    if kind == "trust_new":
        return bool(Ed25519TrustStore({k: bytes.fromhex(v) for k, v in data.items()}))
    if kind == "message":
        return signature_message(data["hash"], data["algorithm"], data["key_id"]).hex()
    if kind == "metadata":
        result = NspSignatureMetadata.create(data["hash"], Ed25519PackageSigner(data["key_id"], bytes.fromhex(data["seed"])))
    elif kind == "metadata_decode":
        result = decode_signature_metadata(bytes.fromhex(data))
    else:
        return Ed25519TrustStore({k: bytes.fromhex(v) for k, v in data["keys"].items()}).verify(
            algorithm=data["algorithm"], key_id=data["key_id"],
            message=bytes.fromhex(data["message"]), signature=bytes.fromhex(data["signature"]),
        )
    return dict(bytes=encode_signature_metadata(result).hex(), signature=result.signature_bytes().hex())


@pytest.mark.parametrize(("name", "row"), ROWS, ids=[name for name, _ in ROWS])
def test_pyh_05_all_125_original_observations_keep_normal_bytes_and_reject_only_named_weak_cases(name, row):
    try:
        actual = ["ok", observe(row)]
    except Exception as error:
        actual = ["error", type(error).__name__]
    if row["approved_difference"] is None:
        assert actual == row["oracle"]
    else:
        assert row["approved_difference"] == "strict-weak-key"
        assert name in {f"approved-weak-identity-{i}" for i in range(3)}
        assert row["oracle"] == ["ok", True] and actual == ["ok", False]
        assert set(row["input"]["keys"].values()) == {IDENTITY.hex()}
        assert row["input"]["signature"] == (IDENTITY + bytes(32)).hex()


def valid_case():
    signer = Ed25519PackageSigner(KEY_ID, SEED)
    message = signature_message("sha256:" + "0" * 64, "Ed25519", KEY_ID)
    return signer.public_key_bytes, message, signer.sign(message)


def verify(public_key, message, signature):
    return Ed25519TrustStore({KEY_ID: public_key}).verify(
        algorithm="Ed25519", key_id=KEY_ID, message=message, signature=signature,
    )


@pytest.mark.parametrize("bit", range(512))
def test_pyh_05_all_single_bit_signature_mutations_fail_without_retry(bit):
    public_key, message, signature = valid_case()
    changed = bytearray(signature)
    changed[bit // 8] ^= 1 << (bit % 8)
    assert not verify(public_key, message, bytes(changed))


BAD_POINTS = [
    IDENTITY, bytes(32), bytes.fromhex("ec" + "ff" * 30 + "7f"),
    bytes.fromhex("ed" + "ff" * 30 + "7f"),
    bytes.fromhex("ee" + "ff" * 30 + "7f"), bytes([255]) * 32,
    bytes.fromhex("01" + "00" * 30 + "80"),
    bytes.fromhex(POLICY["mixed_order_point_hex"]),
]


@pytest.mark.parametrize("point", BAD_POINTS, ids=lambda p: p.hex()[:4] + p.hex()[-4:])
@pytest.mark.parametrize("role", ["A", "R"])
def test_pyh_05_bad_points_are_rejected_natively_before_signature_verification(point, role, monkeypatch):
    assert not crypto_core_ed25519_is_valid_point(point)
    public_key, message, signature = valid_case()
    store = Ed25519TrustStore({KEY_ID: point if role == "A" else public_key})
    calls = []
    real = store._keys[KEY_ID]
    class Spy:
        def __bytes__(self): return bytes(real)
        def verify(self, *args): calls.append(args)
    store._keys[KEY_ID] = Spy()
    assert not store.verify(algorithm="Ed25519", key_id=KEY_ID, message=message,
                            signature=point + signature[32:] if role == "R" else signature)
    assert calls == []


ORDER = 2**252 + 27742317777372353535851937790883648493


@pytest.mark.parametrize("s", [0, ORDER - 1, ORDER, ORDER + 1, 2**256 - 1])
def test_pyh_05_scalar_boundaries_use_native_signature_validation(s):
    public_key, message, signature = valid_case()
    assert crypto_core_ed25519_is_valid_point(signature[:32])
    assert not verify(public_key, message, signature[:32] + s.to_bytes(32, "little"))


def test_pyh_05_approved_mixed_order_policy_is_stronger_than_raw_backend_verification():
    row = POLICY["mixed_order_signature"]
    public_key, message, signature = (bytes.fromhex(row[k]) for k in
                                     ["public_key_hex", "message_hex", "signature_hex"])
    # These are valid signature equations for an admitted mixed-order key.
    # The approved point policy must still refuse to issue verification success.
    Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
    assert VerifyKey(public_key).verify(message, signature) == message
    assert not crypto_core_ed25519_is_valid_point(public_key)
    assert not verify(public_key, message, signature)


@pytest.mark.parametrize("stage", ["A", "R", "signature"])
def test_pyh_05_native_failures_are_safe_false_without_legacy_fallback(stage, monkeypatch):
    public_key, message, signature = valid_case()
    store = Ed25519TrustStore({KEY_ID: public_key})
    calls = []
    def point(p):
        calls.append("point")
        if stage == "A" or (stage == "R" and len(calls) == 2):
            raise RuntimeError("SYNTHETIC_BACKEND_DETAIL")
        return True
    real = store._keys[KEY_ID]
    class Broken:
        def __bytes__(self): return bytes(real)
        def verify(self, *args):
            calls.append("signature")
            raise RuntimeError("SYNTHETIC_BACKEND_DETAIL")
    store._keys[KEY_ID] = Broken()
    monkeypatch.setattr(adapter, "crypto_core_ed25519_is_valid_point", point)
    assert store.verify(algorithm="Ed25519", key_id=KEY_ID, message=message, signature=signature) is False
    assert calls == {"A": ["point"], "R": ["point", "point"], "signature": ["point", "point", "signature"]}[stage]


def test_pyh_05_minimal_backend_cannot_silently_enable_permissive_verification(monkeypatch):
    public_key, message, signature = valid_case()
    monkeypatch.setattr(core_binding, "has_crypto_core_ed25519", False)
    assert not verify(public_key, message, signature)


@pytest.mark.parametrize("value", [None, False, "message", b"wrong"])
def test_pyh_05_invalid_native_return_cannot_become_verification_success(value):
    public_key, message, signature = valid_case()
    store = Ed25519TrustStore({KEY_ID: public_key})
    real = store._keys[KEY_ID]
    class Broken:
        def __bytes__(self): return bytes(real)
        def verify(self, *args): return value
    store._keys[KEY_ID] = Broken()
    assert store.verify(algorithm="Ed25519", key_id=KEY_ID, message=message, signature=signature) is False


@pytest.mark.parametrize("exception", [ValueError, UnavailableError, RuntimeError])
def test_pyh_05_key_backend_errors_never_expose_backend_details(exception, monkeypatch):
    def broken(_): raise exception("SYNTHETIC_BACKEND_DETAIL")
    monkeypatch.setattr(adapter, "VerifyKey", broken)
    with pytest.raises(ValueError) as error:
        Ed25519TrustStore({KEY_ID: bytes(32)})
    assert str(error.value) == "invalid Ed25519 public key"
    assert error.value.__suppress_context__ and error.value.__cause__ is None


def test_pyh_05_missing_mandatory_backend_cannot_load_a_legacy_fallback():
    script = "import sys;sys.path.insert(0,sys.argv[1]);sys.modules['nacl.bindings']=None\ntry:\n import nsl.adapters.ed25519\nexcept ImportError:\n print('MANDATORY_BACKEND_UNAVAILABLE')\nelse:\n raise AssertionError('backend fallback loaded')"
    result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(ROOT)], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "MANDATORY_BACKEND_UNAVAILABLE" and result.stderr == ""


@pytest.mark.parametrize("kind", ["algorithm", "unknown-key", "message", "signature", "length"])
def test_pyh_05_invalid_call_boundaries_do_not_reach_native_backend(kind, monkeypatch):
    public_key, message, signature = valid_case()
    request = dict(algorithm="Ed25519", key_id=KEY_ID, message=message, signature=signature)
    request.update({"algorithm": {"algorithm": "RSA"}, "unknown-key": {"key_id": "unknown"},
                    "message": {"message": "text"}, "signature": {"signature": bytearray(signature)},
                    "length": {"signature": signature + b"x"}}[kind])
    monkeypatch.setattr(adapter, "crypto_core_ed25519_is_valid_point", lambda _: pytest.fail("native call before boundary validation"))
    assert not Ed25519TrustStore({KEY_ID: public_key}).verify(**request)


def test_pyh_05_registry_copies_raw_mapping_and_aliases_do_not_change_signed_identity():
    public_key, message, signature = valid_case()
    keys = {KEY_ID: public_key, "alias": public_key}
    store = Ed25519TrustStore(keys)
    keys.clear()
    assert store.verify(algorithm="Ed25519", key_id=KEY_ID, message=message, signature=signature)
    changed = signature_message("sha256:" + "0" * 64, "Ed25519", "alias")
    assert not store.verify(algorithm="Ed25519", key_id="alias", message=changed, signature=signature)


@pytest.mark.parametrize("row", PACKAGES, ids=lambda row: row["language"])
def test_pyh_05_normal_ir10_ir11_packages_match_oracle_bytes_and_issue_bound_trust(row):
    nso = NslCompiler(ToolContractCatalog(())).compile(row["source"]).nso_bytes
    assert nso.hex() == row["nso_hex"]
    signer = Ed25519PackageSigner("publisher.pyh05", SEED)
    package = NspBuilder().build((nso,), signer=signer)
    assert package.data.hex() == row["signed_package_hex"]
    verified = NspVerifier(policy=NspVerificationPolicy(RuntimeEnvironment.PRODUCTION),
        signature_verifier=Ed25519TrustStore({signer.key_id: signer.public_key_bytes})).verify(package.data)
    assert verified.package_hash == row["oracle_signed_package_hash"]
    artifacts = verified.trusted_artifacts(publisher_id="publisher-a", trust_policy_id="policy-a", verified_at=datetime(2026, 1, 1, tzinfo=UTC))
    assert len(artifacts) == 1 and artifacts[0].trust.package_hash == package.package_hash


@pytest.mark.parametrize("row", PACKAGES, ids=lambda row: row["language"])
def test_pyh_05_weak_package_is_rejected_before_verified_package_or_trust_issuance(row, monkeypatch):
    assert row["oracle_accepts_weak"]
    monkeypatch.setattr(package_module, "VerifiedNspPackage", lambda **_: pytest.fail("verified package must not be issued"))
    verifier = NspVerifier(policy=NspVerificationPolicy(RuntimeEnvironment.PRODUCTION),
        signature_verifier=Ed25519TrustStore({"publisher.pyh05": IDENTITY}))
    with pytest.raises(NspVerificationError) as error:
        verifier.verify(bytes.fromhex(row["weak_package_hex"]))
    assert error.value.code is NspVerificationCode.INVALID_SIGNATURE


@pytest.mark.parametrize("requirement", [None, "PyNaCl==1.6.1", "PyNaCl>=1.6.2", "PyNaCl==1.6.3"])
def test_pyh_05_release_metadata_requires_exact_new_backend(requirement, tmp_path):
    with pytest.raises(WheelReleaseError, match="dependency set"):
        inspect_wheel(_wheel(tmp_path, pynacl_dependency=requirement))


def test_pyh_05_loaded_backend_payload_matches_an_approved_wheel_and_native_regressions(tmp_path):
    review = json.loads(MANIFEST.read_text())
    assert review["status"] == "APPROVED_INPUTS"
    assert version("PyNaCl") == "1.6.2" and version("cryptography") == "46.0.7"
    dist = distribution("PyNaCl")
    assert Path(nacl.__file__).resolve() == Path(dist.locate_file("nacl/__init__.py")).resolve()
    matches = []
    for artifact in review["artifacts"]:
        if all(Path(dist.locate_file(p)).is_file() and sha256(Path(dist.locate_file(p)).read_bytes()).hexdigest() == h
               for p, h in artifact["payload_files_sha256"].items()):
            matches.append(artifact)
    assert len(matches) == 1, "loaded backend differs from approved official wheel payloads"
    chosen = matches[0]
    native = [p for p in chosen["payload_files_sha256"] if p.endswith((".so", ".pyd", ".dll"))]
    assert native and Path(native_module.__file__).resolve() in {Path(dist.locate_file(p)).resolve() for p in native}
    assert core_binding.has_crypto_core_ed25519
    assert crypto_core_ed25519_is_valid_point(bytes.fromhex(POLICY["base_point_hex"]))
    assert not crypto_core_ed25519_is_valid_point(IDENTITY)
    assert not crypto_core_ed25519_is_valid_point(bytes.fromhex(POLICY["mixed_order_point_hex"]))
    report = {
        "schema_version": "1.0", "slice": "PYH-S05", "status": "PASS",
        "producer": "tests/test_python_hardening_s05.py::test_pyh_05_loaded_backend_payload_matches_an_approved_wheel_and_native_regressions",
        "review_manifest_sha256": sha256(MANIFEST.read_bytes()).hexdigest(),
        "policy_fixture_sha256": sha256(POLICY_PATH.read_bytes()).hexdigest(),
        "platform": sys.platform, "python": sys.version.split()[0],
        "versions": {p: version(p) for p in ["PyNaCl", "cryptography", "cffi", "pycparser"]},
        "wheel": chosen["filename"], "wheel_sha256": chosen["sha256"],
        "all_approved_payload_files_equal": True,
        "native_files_sha256": {p: chosen["payload_files_sha256"][p] for p in native},
        "native_capability_available": True, "normal_point_accepted": True,
        "identity_rejected": True, "mixed_order_cve_regression_rejected": True,
    }
    (ROOT / "test/crypto_backend_qualification.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
