//! R10 exit gate: replayable, bounded NSP/manifest/signature fuzz targets.
//! These are synthetic inputs, not production keys or a supported package CLI.
use nsl_core::{JsonLimits, ValueData, parse_json_with_limits};
use nsl_ir::{NsoCodec, NsoLimits};
use nsl_package::*;
use sha2::{Digest, Sha256};
use std::{
    cell::Cell,
    collections::BTreeMap,
    io::{Cursor, Write},
};
use zip::{CompressionMethod, ZipWriter, write::SimpleFileOptions};

const SEEDS: [u64; 4] = [
    0x28a9_49e0_10f0_0001,
    0x28a9_49e0_10f0_0002,
    0x28a9_49e0_10f0_0003,
    0x28a9_49e0_10f0_0004,
];
const ROUNDS: usize = 512;
const MAX_BYTES: usize = 65_536;

fn limits() -> NspCodecLimits {
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: MAX_BYTES,
            max_members: 16,
            max_member_bytes: 49_152,
            max_total_uncompressed_bytes: MAX_BYTES,
        },
        manifest: JsonLimits {
            max_bytes: 49_152,
            max_depth: 32,
            max_nodes: 4096,
        },
        nso: NsoLimits {
            max_bytes: 49_152,
            max_depth: 32,
            max_nodes: 8192,
        },
    }
}
fn json(bytes: &[u8]) -> ValueData {
    parse_json_with_limits(
        bytes,
        JsonLimits {
            max_bytes: 4_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
    )
    .unwrap()
}
fn field<'a>(value: &'a ValueData, key: &str) -> &'a ValueData {
    let ValueData::Object(value) = value else {
        panic!("object")
    };
    &value[key]
}
fn text(value: &ValueData) -> &str {
    let ValueData::String(value) = value else {
        panic!("string")
    };
    value
}
fn array(value: &ValueData) -> &[ValueData] {
    let ValueData::Array(value) = value else {
        panic!("array")
    };
    value
}
fn number(value: &ValueData) -> usize {
    let ValueData::Number(value) = value else {
        panic!("number")
    };
    value.as_str().parse().unwrap()
}
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect()
}
fn rows() -> Vec<(&'static str, ValueData)> {
    include_str!("fixtures/package-oracle.tsv")
        .lines()
        .skip(1)
        .map(|line| {
            let (name, data) = line.split_once('\t').unwrap();
            (name, json(&unhex(data)))
        })
        .collect()
}
fn input(rows: &[(&str, ValueData)], name: &str) -> Vec<u8> {
    unhex(text(field(
        &rows.iter().find(|(n, _)| *n == name).unwrap().1,
        "input",
    )))
}
fn zip(members: &[(&str, &[u8])]) -> Vec<u8> {
    let mut out = ZipWriter::new(Cursor::new(Vec::new()));
    for (name, bytes) in members {
        out.start_file(
            *name,
            SimpleFileOptions::default()
                .compression_method(CompressionMethod::Stored)
                .last_modified_time(zip::DateTime::default())
                .system(zip::System::Unix)
                .unix_permissions(0o100644),
        )
        .unwrap();
        out.write_all(bytes).unwrap();
    }
    out.finish().unwrap().into_inner()
}
fn signed(rows: &[(&str, ValueData)], name: &str, signer: &Ed25519PackageSigner) -> Vec<u8> {
    let artifacts = array(field(
        &rows.iter().find(|(n, _)| *n == name).unwrap().1,
        "input",
    ))
    .iter()
    .map(|v| unhex(text(v)))
    .collect::<Vec<_>>();
    let refs = artifacts.iter().map(Vec::as_slice).collect::<Vec<_>>();
    let p = NspBuilder::build(&refs, limits()).unwrap();
    let s = NspSignatureMetadata::create(p.package_hash(), signer, limits().manifest).unwrap();
    NspBuilder::build_with_signature(&refs, Some(&s), limits())
        .unwrap()
        .data()
        .to_vec()
}
struct RecordingVerifier<'a> {
    inner: &'a Ed25519TrustStore,
    calls: Cell<usize>,
}
impl NspSignatureVerifier for RecordingVerifier<'_> {
    fn verify(&self, algorithm: &str, id: &str, message: &[u8], signature: &[u8]) -> bool {
        self.calls.set(self.calls.get() + 1);
        self.inner.verify(algorithm, id, message, signature)
    }
}

#[test]
fn security_rejections_keep_oracle_codes_and_do_not_reach_crypto() {
    let rows = rows();
    let manifest = json(include_bytes!("fixtures/security-gate-r12-s02.json"));
    let historical = json(include_bytes!("fixtures/security-gate.json"));
    for key in [
        "security_cases",
        "fuzz",
        "approved_differences",
        "original_corpora",
    ] {
        assert_eq!(field(&manifest, key), field(&historical, key));
    }
    let store = Ed25519TrustStore::new(BTreeMap::new()).unwrap();
    let spy = RecordingVerifier {
        inner: &store,
        calls: Cell::new(0),
    };
    let mut count = 0;
    for case in array(field(&manifest, "security_cases")) {
        let name = text(field(case, "name"));
        let row = &rows.iter().find(|(n, _)| *n == name).unwrap().1;
        let mut l = limits();
        let cfg = field(row, "limits");
        l.archive = NspLimits {
            max_package_bytes: number(field(cfg, "max_package_bytes")),
            max_members: number(field(cfg, "max_members")),
            max_member_bytes: number(field(cfg, "max_member_bytes")),
            max_total_uncompressed_bytes: number(field(cfg, "max_total_uncompressed_bytes")),
        };
        let bytes = unhex(text(field(row, "input")));
        let expected = text(&array(field(row, "expected"))[1]);
        assert_eq!(
            NspCodec::decode(&bytes, l).unwrap_err().code(),
            Some(expected),
            "{name}"
        );
        // Unsigned allowance preserves content-check precedence in these wire cases.
        let policy = NspVerificationPolicy::new(NspEnvironment::Development, true).unwrap();
        assert_eq!(
            NspVerifier::new(policy, l, Some(&spy))
                .verify(&bytes)
                .unwrap_err()
                .code(),
            Some(expected),
            "{name}"
        );
        assert_eq!(spy.calls.get(), 0, "invalid content reached crypto: {name}");
        count += 1;
    }
    assert!(count >= 20);
}

#[test]
fn real_signature_tamper_and_unknown_keys_fail_after_content_admission() {
    let rows = rows();
    let signer = Ed25519PackageSigner::new("security.test".into(), &[0x63; 32]).unwrap();
    let store = Ed25519TrustStore::new(BTreeMap::from([(
        signer.key_id().into(),
        signer.public_key_bytes().to_vec(),
    )]))
    .unwrap();
    let spy = RecordingVerifier {
        inner: &store,
        calls: Cell::new(0),
    };
    let verifier = NspVerifier::new(NspVerificationPolicy::production(), limits(), Some(&spy));
    let bytes = signed(&rows, "build-one", &signer);
    let p = NspCodec::decode(&bytes, limits()).unwrap();
    let manifest = p.manifest().encode(limits().manifest).unwrap();
    let signature = p.signature().unwrap();
    let original = signature.encode(limits().manifest).unwrap();
    let artifact = &p.skills()[0].artifact;
    assert!(verifier.verify(&bytes).is_ok());
    assert_eq!(spy.calls.get(), 1);
    for (field, replacement) in [
        ("signature", "A".repeat(86)),
        ("key_id", "unknown.key".into()),
    ] {
        let mut data = signature.to_data().clone();
        let ValueData::Object(ref mut values) = data else {
            unreachable!()
        };
        values.insert(field.into(), ValueData::String(replacement));
        let bad = nsl_core::canonical_json(&data).unwrap();
        let bytes = zip(&[
            ("manifest.json", &manifest),
            ("skills/0001.nso", artifact),
            ("signature.json", &bad),
        ]);
        // This is valid metadata and valid content, with a genuinely invalid or
        // untrusted signature. A permissive recording verifier cannot certify it.
        assert!(NspCodec::decode(&bytes, limits()).is_ok());
        spy.calls.set(0);
        assert_eq!(
            verifier.verify(&bytes).unwrap_err().kind,
            NspErrorKind::InvalidSignature
        );
        assert_eq!(spy.calls.get(), 1);
    }
    spy.calls.set(0);
    let bad = zip(&[
        ("manifest.json", &manifest),
        ("skills/0001.nso", b"bad artifact"),
        ("signature.json", &original),
    ]);
    assert_eq!(
        verifier.verify(&bad).unwrap_err().kind,
        NspErrorKind::ContentMismatch
    );
    assert_eq!(spy.calls.get(), 0);
    let unsigned = zip(&[("manifest.json", &manifest), ("skills/0001.nso", artifact)]);
    assert_eq!(
        verifier.verify(&unsigned).unwrap_err().kind,
        NspErrorKind::SignatureRequired
    );
    assert_eq!(spy.calls.get(), 0);
    let wrong = Ed25519PackageSigner::new("security.test".into(), &[0x64; 32]).unwrap();
    let wrong_store = Ed25519TrustStore::new(BTreeMap::from([(
        wrong.key_id().into(),
        wrong.public_key_bytes().to_vec(),
    )]))
    .unwrap();
    assert_eq!(
        NspVerifier::new(
            NspVerificationPolicy::production(),
            limits(),
            Some(&wrong_store)
        )
        .verify(&bytes)
        .unwrap_err()
        .kind,
        NspErrorKind::InvalidSignature
    );
    // Preserve the accepted Oracle local-header policy even for signed input.
    for (offset, width, value) in [(8, 2, 8u32), (6, 2, 1), (14, 4, 0), (18, 4, 0)] {
        let mut local = bytes.clone();
        local[offset..offset + width].copy_from_slice(&value.to_le_bytes()[..width]);
        assert_eq!(
            verifier.verify(&local).unwrap().package_hash(),
            p.manifest().package_hash()
        );
    }
    // Unused base64url pad bits are admitted by the Oracle. Authentication binds
    // the decoded 64 bytes, not one arbitrary textual spelling of those bits.
    let alphabet = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    for pad in 0..16 {
        let mut data = signature.to_data().clone();
        let ValueData::Object(ref mut values) = data else {
            unreachable!()
        };
        let mut encoded = text(&values["signature"]).as_bytes().to_vec();
        let last = encoded.last_mut().unwrap();
        let digit = alphabet.iter().position(|b| b == last).unwrap();
        *last = alphabet[(digit & 48) | pad];
        values.insert(
            "signature".into(),
            ValueData::String(String::from_utf8(encoded).unwrap()),
        );
        let metadata = nsl_core::canonical_json(&data).unwrap();
        let variant = zip(&[
            ("manifest.json", &manifest),
            ("skills/0001.nso", artifact),
            ("signature.json", &metadata),
        ]);
        assert_eq!(
            verifier.verify(&variant).unwrap().package_hash(),
            p.manifest().package_hash()
        );
    }
}

#[derive(Default, Debug, Eq, PartialEq)]
struct Counts {
    inputs: usize,
    decoded: usize,
    verified: usize,
    manifests: usize,
    signatures: usize,
}
struct Random(u64);
impl Random {
    fn below(&mut self, n: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 % n as u64) as usize
    }
}
fn mutate(base: &[u8], r: &mut Random, mode: usize) -> Vec<u8> {
    let mut bytes = base.to_vec();
    match mode % 6 {
        0 => {
            if !bytes.is_empty() {
                let at = r.below(bytes.len());
                bytes[at] ^= 1 << r.below(8);
            }
        }
        1 => bytes.truncate(r.below(bytes.len() + 1)),
        2 => {
            let at = r.below(bytes.len() + 1);
            bytes.splice(at..at, [0xff, 0, b'P', b'K']);
        }
        3 => {
            if !bytes.is_empty() {
                let at = r.below(bytes.len());
                let end = (at + 1 + r.below(16)).min(bytes.len());
                bytes[at..end].fill(0xff);
            }
        }
        4 => {
            bytes = (0..r.below(1025)).map(|_| r.below(256) as u8).collect();
        }
        _ => {
            bytes.extend_from_slice(b"PK\x05\x06\xff\xff\xff\xff");
        }
    }
    bytes.truncate(MAX_BYTES);
    bytes
}
fn outcome<T>(result: &Result<T, NspError>) -> String {
    match result {
        Ok(_) => "ok".into(),
        Err(e) => format!("{:?}:{}", e.kind, e.path),
    }
}
fn record(digest: &mut Sha256, bytes: &[u8]) {
    // Fixed-width length framing makes the digest independent of host pointer width.
    digest.update((bytes.len() as u64).to_le_bytes());
    digest.update(bytes);
}

/// Replayable target: archive admission, production authentication, strict
/// manifest and signature metadata, each with explicit independent budgets.
/// Every successful authentication is checked against the original known signed
/// content, not merely another call to the same verifier.
fn fuzz_one(
    bytes: &[u8],
    l: NspCodecLimits,
    store: &Ed25519TrustStore,
    allowed: &[Vec<u8>],
    counts: &mut Counts,
    digest: &mut Sha256,
) {
    assert!(bytes.len() <= MAX_BYTES);
    counts.inputs += 1;
    record(digest, bytes);
    let decoded = NspCodec::decode(bytes, l);
    assert_eq!(outcome(&decoded), outcome(&NspCodec::decode(bytes, l)));
    record(digest, outcome(&decoded).as_bytes());
    if let Ok(p) = &decoded {
        counts.decoded += 1;
        assert!(p.skills().len() < l.archive.max_members);
        assert_eq!(
            p.manifest().computed_package_hash(l.manifest).unwrap(),
            p.manifest().package_hash()
        );
        for skill in p.skills() {
            assert_eq!(
                NsoCodec::encode_with_limits(&skill.skill, l.nso).unwrap(),
                skill.artifact
            );
            assert_eq!(
                skill.manifest.artifact_sha256,
                format!("sha256:{}", hex(&Sha256::digest(&skill.artifact)))
            );
        }
        // Recontainering can grow legal noncanonical ZIP variants past the input
        // budget, so retain all JSON/NSO bounds and give the writer its fixed cap.
        let mut output_limits = l;
        output_limits.archive = limits().archive;
        let encoded = NspCodec::encode(p, output_limits).unwrap();
        assert_eq!(
            NspCodec::decode(encoded.data(), output_limits)
                .unwrap()
                .manifest(),
            p.manifest()
        );
    }
    let verified =
        NspVerifier::new(NspVerificationPolicy::production(), l, Some(store)).verify(bytes);
    assert_eq!(
        outcome(&verified),
        outcome(
            &NspVerifier::new(NspVerificationPolicy::production(), l, Some(store)).verify(bytes)
        )
    );
    record(digest, outcome(&verified).as_bytes());
    if let Ok(p) = verified {
        counts.verified += 1;
        let decoded = decoded.as_ref().unwrap();
        assert!(decoded.signature().is_some());
        assert!(
            allowed.iter().any(|known| {
                let known = NspCodec::decode(known, limits()).unwrap();
                let a = known.signature().unwrap();
                let b = decoded.signature().unwrap();
                known.manifest() == decoded.manifest()
                    && known.skills() == decoded.skills()
                    && a.algorithm() == b.algorithm()
                    && a.key_id() == b.key_id()
                    && a.signature_bytes() == b.signature_bytes()
            }),
            "authenticated content changed"
        );
        assert!(
            p.skills()
                .iter()
                .all(|s| s.package_hash() == p.package_hash())
        );
    }
    let m = NspManifest::decode(bytes, l);
    assert_eq!(m, NspManifest::decode(bytes, l));
    counts.manifests += usize::from(m.is_ok());
    record(digest, outcome(&m).as_bytes());
    let s = NspSignatureMetadata::decode(bytes, l.manifest);
    assert_eq!(s, NspSignatureMetadata::decode(bytes, l.manifest));
    counts.signatures += usize::from(s.is_ok());
    record(digest, outcome(&s).as_bytes());
}

#[test]
fn bounded_package_manifest_signature_fuzz_campaign_has_stable_outcomes_and_no_panic() {
    let rows = rows();
    let signer = Ed25519PackageSigner::new("security.test".into(), &[0x63; 32]).unwrap();
    let store = Ed25519TrustStore::new(BTreeMap::from([(
        signer.key_id().into(),
        signer.public_key_bytes().to_vec(),
    )]))
    .unwrap();
    let allowed = ["build-one", "build-ir11", "build-mixed"].map(|n| signed(&rows, n, &signer));
    let mut seeds = rows
        .iter()
        .filter(|(_, row)| text(field(row, "kind")) == "decode")
        .map(|(_, row)| unhex(text(field(row, "input"))))
        .collect::<Vec<_>>();
    seeds.extend(allowed.iter().cloned());
    let base = NspCodec::decode(&allowed[0], limits()).unwrap();
    let manifest = base.manifest().encode(limits().manifest).unwrap();
    let signature = base.signature().unwrap().encode(limits().manifest).unwrap();
    seeds.extend([manifest.clone(), signature.clone()]);
    let mut counts = Counts::default();
    let mut digest = Sha256::new();
    // Original positives/negatives, plus 0/1/MAX-1/MAX/MAX+1 raw byte boundaries.
    for bytes in &seeds {
        fuzz_one(bytes, limits(), &store, &allowed, &mut counts, &mut digest);
    }
    for n in [0, 1, MAX_BYTES - 1, MAX_BYTES, MAX_BYTES + 1] {
        let bytes = vec![b'X'; n];
        if n > MAX_BYTES {
            assert_eq!(
                NspCodec::decode(&bytes, limits()).unwrap_err().kind,
                NspErrorKind::PackageLimit
            );
        } else {
            fuzz_one(&bytes, limits(), &store, &allowed, &mut counts, &mut digest);
        }
    }
    for seed in SEEDS {
        let mut r = Random(seed);
        for round in 0..ROUNDS {
            let bytes = mutate(&seeds[r.below(seeds.len())], &mut r, round);
            let mut l = limits();
            // Rotate resource axes through 0/1/MAX-1/MAX/MAX+1 budgets.
            let n = [0, 1, 15, 16, 17][round % 5];
            match round % 8 {
                0 => l.archive.max_members = n,
                1 => {
                    l.archive.max_package_bytes =
                        [0, 1, MAX_BYTES - 1, MAX_BYTES, MAX_BYTES + 1][round % 5]
                }
                2 => l.archive.max_member_bytes = n,
                3 => l.archive.max_total_uncompressed_bytes = n,
                4 => l.manifest.max_bytes = n,
                5 => l.manifest.max_depth = n,
                6 => l.manifest.max_nodes = n,
                _ => l.nso.max_depth = n,
            }
            fuzz_one(&bytes, l, &store, &allowed, &mut counts, &mut digest);
            // Repair container CRC/size after mutating each payload, so the
            // campaign reaches JSON/NSO/signature admission beyond ZIP parsing.
            let (which, original) = match round % 3 {
                0 => ("manifest.json", manifest.as_slice()),
                1 => ("skills/0001.nso", base.skills()[0].artifact.as_slice()),
                _ => ("signature.json", signature.as_slice()),
            };
            let payload = mutate(original, &mut r, round / 3);
            let repacked = zip(&[
                (
                    "manifest.json",
                    if which == "manifest.json" {
                        &payload
                    } else {
                        &manifest
                    },
                ),
                (
                    "skills/0001.nso",
                    if which == "skills/0001.nso" {
                        &payload
                    } else {
                        &base.skills()[0].artifact
                    },
                ),
                (
                    "signature.json",
                    if which == "signature.json" {
                        &payload
                    } else {
                        &signature
                    },
                ),
            ]);
            fuzz_one(
                &repacked,
                limits(),
                &store,
                &allowed,
                &mut counts,
                &mut digest,
            );
        }
    }
    let observed = format!(
        "{}:{}:{}:{}:{}:{}",
        counts.inputs,
        counts.decoded,
        counts.verified,
        counts.manifests,
        counts.signatures,
        hex(&digest.finalize())
    );
    println!("R10-S06-FUZZ {observed}");
    assert!(
        counts.decoded > 10
            && counts.verified >= 3
            && counts.manifests > 0
            && counts.signatures > 0
    );
    let expected = json(include_bytes!("fixtures/security-gate.json"));
    assert_eq!(observed, text(field(field(&expected, "fuzz"), "outcome")));
}

#[test]
fn forged_directory_counts_and_deep_json_are_bounded_without_authentication() {
    let rows = rows();
    let base = input(&rows, "decode-base");
    let eocd = base.len() - 22;
    for n in [0u16, 1, 2, 3, u16::MAX - 1, u16::MAX] {
        let mut bytes = base.clone();
        bytes[eocd + 8..eocd + 10].copy_from_slice(&n.to_le_bytes());
        bytes[eocd + 10..eocd + 12].copy_from_slice(&n.to_le_bytes());
        let result = NspCodec::decode(&bytes, limits());
        if n == 2 {
            assert!(result.is_ok());
        } else {
            assert!(result.is_err());
        }
    }
    for n in [0, 1, 31, 32, 33, 4096] {
        let nested = format!("{}0{}", "[".repeat(n), "]".repeat(n));
        assert!(NspManifest::decode(nested.as_bytes(), limits()).is_err());
        assert!(NspSignatureMetadata::decode(nested.as_bytes(), limits().manifest).is_err());
        let bytes = zip(&[("manifest.json", nested.as_bytes())]);
        assert!(NspCodec::decode(&bytes, limits()).is_err());
    }
}

#[test]
fn r10_exit_inventory_binds_original_evidence_and_only_approved_differences() {
    let manifest = json(include_bytes!("fixtures/security-gate-r12-s02.json"));
    let historical = json(include_bytes!("fixtures/security-gate.json"));
    for key in [
        "security_cases",
        "fuzz",
        "approved_differences",
        "original_corpora",
    ] {
        assert_eq!(field(&manifest, key), field(&historical, key));
    }
    assert_eq!(text(field(&manifest, "slice")), "R12-S02");
    assert_eq!(
        text(field(&manifest, "oracle_commit")),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(
        hex(&Sha256::digest(include_bytes!(
            "fixtures/security-gate-r12-s02.json"
        ))),
        "c33e20b641663d4daa64f321fdcb7385979a1cd5f11d02ee5977cbeb1dd6a142"
    );
    let current = json(include_bytes!("fixtures/security-gate-r12-s05.json"));
    for key in [
        "security_cases",
        "fuzz",
        "approved_differences",
        "original_corpora",
    ] {
        assert_eq!(field(&current, key), field(&manifest, key));
    }
    assert_eq!(text(field(&current, "slice")), "R12-S05");
    let manifest = current;
    for (name, bytes) in [
        (
            "python-oracle-lock.json",
            include_bytes!("../../../../rust-transition/baseline/python-oracle-lock.json")
                .as_slice(),
        ),
        (
            "Cargo.lock",
            include_bytes!("../../../Cargo.lock").as_slice(),
        ),
        (
            "package_security.rs",
            include_bytes!("package_security.rs").as_slice(),
        ),
        (
            "package-oracle.tsv",
            include_bytes!("fixtures/package-oracle.tsv").as_slice(),
        ),
        (
            "ed25519-oracle.tsv",
            include_bytes!("fixtures/ed25519-oracle.tsv").as_slice(),
        ),
        (
            "trust-oracle.tsv",
            include_bytes!("../../nsl-trust/tests/fixtures/trust-oracle.tsv").as_slice(),
        ),
        (
            "preflight-oracle.tsv",
            include_bytes!("../../nsl-trust/tests/fixtures/preflight-oracle.tsv").as_slice(),
        ),
        (
            "crypto-cross-language-r12-s02.json",
            include_bytes!("fixtures/crypto-cross-language-r12-s02.json").as_slice(),
        ),
        (
            "crypto-cross-language-r12-s05.json",
            include_bytes!("fixtures/crypto-cross-language-r12-s05.json").as_slice(),
        ),
    ] {
        assert_eq!(
            text(field(field(&manifest, "files"), name)),
            hex(&Sha256::digest(bytes)),
            "{name}"
        );
    }
    let live = json(include_bytes!(
        "fixtures/crypto-cross-language-r12-s02.json"
    ));
    assert_eq!(number(field(&live, "case_count")), 145);
    assert_eq!(number(field(&live, "approved_difference_count")), 4);
    let differences = array(field(&manifest, "approved_differences"));
    assert_eq!(
        differences,
        &[
            ValueData::String("strict-weak-key".into()),
            ValueData::String("expiry-overflow".into())
        ]
    );
    let fuzz = field(&manifest, "fuzz");
    assert_eq!(number(field(fuzz, "rounds_per_seed")), ROUNDS);
    assert_eq!(number(field(fuzz, "max_input_bytes")), MAX_BYTES);
    assert_eq!(number(field(&manifest, "independent_oracle_replays")), 2);
}
