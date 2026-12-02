use nsl_core::*;
use nsl_ir::NsoLimits;
use nsl_package::*;
fn json(bytes: &[u8]) -> ValueData {
    parse_json_with_limits(
        bytes,
        JsonLimits {
            max_bytes: 20_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
    )
    .unwrap()
}
fn at<'a>(v: &'a ValueData, k: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else { panic!() };
    &o[k]
}
fn text(v: &ValueData) -> &str {
    let ValueData::String(s) = v else { panic!() };
    s
}
fn array(v: &ValueData) -> &[ValueData] {
    let ValueData::Array(a) = v else { panic!() };
    a
}
fn number(v: &ValueData) -> usize {
    let ValueData::Number(n) = v else { panic!() };
    n.as_str().parse().unwrap()
}
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|v| format!("{v:02x}")).collect()
}
fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect()
}
fn txt(s: impl Into<String>) -> ValueData {
    ValueData::String(s.into())
}
fn arr(xs: impl IntoIterator<Item = ValueData>) -> ValueData {
    ValueData::Array(xs.into_iter().collect())
}
fn limits(v: &ValueData) -> NspCodecLimits {
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: number(at(v, "max_package_bytes")),
            max_members: number(at(v, "max_members")),
            max_member_bytes: number(at(v, "max_member_bytes")),
            max_total_uncompressed_bytes: number(at(v, "max_total_uncompressed_bytes")),
        },
        manifest: JsonLimits {
            max_bytes: 4_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
        nso: NsoLimits {
            max_bytes: 4_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
    }
}
fn project_error(e: NspError) -> ValueData {
    let code = e.code().unwrap_or_else(|| match e.kind {
        NspErrorKind::Build => "NspBuildError",
        NspErrorKind::Configuration => "ValueError",
        _ => panic!("unexpected error {e:?}"),
    });
    arr([txt("error"), txt(code)])
}
#[test]
fn canonical_builder_package_hash_content_and_archive_validation_match_frozen_oracle() {
    let mut count = 0;
    for line in include_str!("fixtures/package-oracle.tsv").lines().skip(1) {
        let (name, wire) = line.split_once('\t').unwrap();
        let d = json(&unhex(wire));
        let l = limits(at(&d, "limits"));
        let observed = if text(at(&d, "kind")) == "build" {
            let inputs = array(at(&d, "input"))
                .iter()
                .map(|s| unhex(text(s)))
                .collect::<Vec<_>>();
            let refs = inputs.iter().map(Vec::as_slice).collect::<Vec<_>>();
            match NspBuilder::build(&refs, l) {
                Ok(p) => {
                    assert_eq!(p.artifact_count(), refs.len());
                    assert_eq!(
                        p.package_hash(),
                        p.manifest().computed_package_hash(l.manifest).unwrap()
                    );
                    assert!(p.signature().is_none());
                    let decoded = NspCodec::decode(p.data(), l).unwrap();
                    assert_eq!(decoded.manifest(), p.manifest());
                    arr([txt("ok"), txt(hex(p.data())), p.manifest().to_data()])
                }
                Err(e) => project_error(e),
            }
        } else {
            match NspCodec::decode(&unhex(text(at(&d, "input"))), l) {
                Ok(p) => arr([
                    txt("ok"),
                    p.manifest().to_data(),
                    p.signature()
                        .map_or(ValueData::Null, |s| s.to_data().clone()),
                    arr(p.skills().iter().map(|s| txt(hex(&s.artifact)))),
                ]),
                Err(e) => project_error(e),
            }
        };
        assert_eq!(observed, *at(&d, "expected"), "{name}");
        count += 1;
    }
    assert!(count >= 140);
    println!("R10-S01: {count} frozen NSP build/decode cases passed");
}
fn baseline() -> (ValueData, NspCodecLimits, Vec<u8>) {
    let line = include_str!("fixtures/package-oracle.tsv")
        .lines()
        .find(|s| s.starts_with("decode-base\t"))
        .unwrap();
    let d = json(&unhex(line.split_once('\t').unwrap().1));
    let l = limits(at(&d, "limits"));
    let data = unhex(text(at(&d, "input")));
    (d, l, data)
}
fn dimensions(v: &ValueData) -> (usize, usize) {
    let mut stack = vec![(v, 0usize)];
    let mut nodes = 0;
    let mut depth = 0;
    while let Some((v, d)) = stack.pop() {
        nodes += 1;
        depth = depth.max(d);
        match v {
            ValueData::Array(a) => stack.extend(a.iter().map(|v| (v, d + 1))),
            ValueData::Object(o) => stack.extend(o.values().map(|v| (v, d + 1))),
            _ => {}
        }
    }
    (nodes, depth)
}
#[test]
fn explicit_json_and_nso_budgets_have_inclusive_boundaries_and_typed_failures() {
    let (d, l, data) = baseline();
    let manifest = at(&d, "expected");
    let manifest = &array(manifest)[1];
    let mbytes = canonical_json(manifest).unwrap();
    let (nodes, depth) = dimensions(manifest);
    for (axis, n) in [(0, mbytes.len()), (1, nodes), (2, depth)] {
        for b in [0, 1, n - 1, n, n + 1] {
            let mut limits = l;
            match axis {
                0 => limits.manifest.max_bytes = b,
                1 => limits.manifest.max_nodes = b,
                _ => limits.manifest.max_depth = b,
            };
            let result = NspCodec::decode(&data, limits);
            if b >= n {
                assert!(result.is_ok());
            } else {
                let e = result.unwrap_err();
                assert!(matches!(e.kind, NspErrorKind::JsonLimit(_)));
                assert!(e.code().is_none());
                assert!(std::error::Error::source(&e).is_none());
            }
        }
    }
    let p = NspCodec::decode(&data, l).unwrap();
    let artifact = &p.skills()[0].artifact;
    let nso = json(artifact);
    let (nodes, depth) = dimensions(&nso);
    for (axis, n) in [(0, artifact.len()), (1, nodes), (2, depth)] {
        for b in [0, 1, n - 1, n, n + 1] {
            let mut limits = l;
            match axis {
                0 => limits.nso.max_bytes = b,
                1 => limits.nso.max_nodes = b,
                _ => limits.nso.max_depth = b,
            };
            let result = NspCodec::decode(&data, limits);
            if b >= n {
                assert!(result.is_ok(), "{axis} {b}");
            } else {
                assert_eq!(result.unwrap_err().kind, NspErrorKind::NsoLimit);
            }
        }
    }
}
#[test]
fn builder_enforces_archive_and_output_budgets_and_rejects_duplicate_identity() {
    let (_, l, data) = baseline();
    let p = NspCodec::decode(&data, l).unwrap();
    let nso = &p.skills()[0].artifact;
    let m = p.manifest().encode(l.manifest).unwrap();
    for (axis, n) in [
        (0, data.len()),
        (1, 2),
        (2, nso.len().max(m.len())),
        (3, nso.len() + m.len()),
    ] {
        for b in [1, n - 1, n, n + 1] {
            let mut x = l;
            match axis {
                0 => x.archive.max_package_bytes = b,
                1 => x.archive.max_members = b,
                2 => x.archive.max_member_bytes = b,
                _ => x.archive.max_total_uncompressed_bytes = b,
            };
            let result = NspBuilder::build(&[nso], x);
            if b >= n {
                assert_eq!(result.unwrap().data(), data);
            } else {
                assert_eq!(result.unwrap_err().kind, NspErrorKind::PackageLimit);
            }
        }
    }
    let mut x = l;
    x.manifest.max_bytes = 0;
    assert!(matches!(
        NspBuilder::build(&[nso], x).unwrap_err().kind,
        NspErrorKind::JsonLimit(_)
    ));
    x = l;
    x.nso.max_bytes = 0;
    assert_eq!(
        NspBuilder::build(&[nso], x).unwrap_err().kind,
        NspErrorKind::NsoLimit
    );
    assert_eq!(
        NspBuilder::build(&[nso, nso], l).unwrap_err().kind,
        NspErrorKind::Build
    );
    for b in [0, 1, 64] {
        let mut x = l;
        x.archive.max_member_bytes = b;
        let e = NspBuilder::build(&[nso], x).unwrap_err();
        assert!(matches!(
            e.kind,
            NspErrorKind::Configuration | NspErrorKind::PackageLimit
        ));
        assert!(!format!("{e:?} {e}").contains("FINANCE.PROJECT_BUDGET_CHECK"));
    }
}
#[test]
fn existing_signature_metadata_can_be_carried_without_minting_trust() {
    let line = include_str!("fixtures/package-oracle.tsv")
        .lines()
        .find(|s| s.starts_with("decode-signed\t"))
        .unwrap();
    let d = json(&unhex(line.split_once('\t').unwrap().1));
    let l = limits(at(&d, "limits"));
    let data = unhex(text(at(&d, "input")));
    let decoded = NspCodec::decode(&data, l).unwrap();
    let signature = decoded.signature().unwrap();
    let raw = signature.encode(l.manifest).unwrap();
    assert_eq!(signature.package_hash(), decoded.manifest().package_hash());
    let built =
        NspBuilder::build_with_signature(&[&decoded.skills()[0].artifact], Some(signature), l)
            .unwrap();
    assert_eq!(built.data(), data);
    assert_eq!(built.signature(), Some(signature));
    let mut different = signature.to_data().clone();
    let ValueData::Object(o) = &mut different else {
        panic!()
    };
    o.insert(
        "package_sha256".into(),
        txt(format!("sha256:{}", "f".repeat(64))),
    );
    let other =
        NspSignatureMetadata::decode(&canonical_json(&different).unwrap(), l.manifest).unwrap();
    assert_eq!(
        NspBuilder::build_with_signature(&[&decoded.skills()[0].artifact], Some(&other), l)
            .unwrap_err()
            .kind,
        NspErrorKind::ContentMismatch
    );
    for n in [0, 1, raw.len() - 1] {
        let mut j = l.manifest;
        j.max_bytes = n;
        assert!(matches!(
            signature.encode(j).unwrap_err().kind,
            NspErrorKind::JsonLimit(_)
        ));
    }
    for bad in [b"[]".as_slice(), b"{", b"{}", b"{\"extra\":1}"] {
        assert_eq!(
            NspSignatureMetadata::decode(bad, l.manifest)
                .unwrap_err()
                .kind,
            NspErrorKind::InvalidSignatureMetadata
        );
    }
    let mut noncanonical = raw;
    noncanonical.push(b' ');
    assert_eq!(
        NspSignatureMetadata::decode(&noncanonical, l.manifest)
            .unwrap_err()
            .kind,
        NspErrorKind::InvalidSignatureMetadata
    );
}
#[test]
fn manifest_value_creation_remains_distinct_from_wire_admission() {
    let (_, l, data) = baseline();
    let p = NspCodec::decode(&data, l).unwrap();
    let cloned = NspManifest::create(p.manifest().skills().to_vec(), l.manifest).unwrap();
    assert_eq!(&cloned, p.manifest());
    let empty = NspManifest::create(vec![], l.manifest).unwrap();
    assert_eq!(
        NspManifest::decode(&empty.encode(l.manifest).unwrap(), l)
            .unwrap_err()
            .kind,
        NspErrorKind::InvalidManifest
    );
    let mut entries = p.manifest().skills().to_vec();
    entries[0].skill_id = "\u{0}가😀".into();
    let recreated = NspManifest::create(entries, l.manifest).unwrap();
    assert_eq!(
        NspManifest::decode(&recreated.encode(l.manifest).unwrap(), l).unwrap(),
        recreated
    );
    for axis in 0..3 {
        let mut j = l.manifest;
        match axis {
            0 => j.max_bytes = 0,
            1 => j.max_nodes = 0,
            _ => j.max_depth = 0,
        };
        assert!(matches!(
            cloned.encode(j).unwrap_err().kind,
            NspErrorKind::JsonLimit(_)
        ));
    }
}
#[test]
fn bounded_archive_mutation_campaign_never_panics_or_extracts() {
    let (_, mut l, base) = baseline();
    l.archive.max_package_bytes = base.len() + 256;
    let mut seed = 0x72a949eu64;
    for i in 0..512 {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        let mut bytes = base.clone();
        let at = (seed as usize) % bytes.len();
        bytes[at] ^= 1 << ((seed >> 32) % 8);
        if i % 3 == 0 {
            bytes.truncate(at);
        }
        let result = std::panic::catch_unwind(|| NspCodec::decode(&bytes, l));
        assert!(result.is_ok(), "mutation {i}");
    }
}
#[test]
fn manifest_model_limits_cover_empty_and_oversized_integer_metadata() {
    let (_, l, data) = baseline();
    let p = NspCodec::decode(&data, l).unwrap();
    let mut j = l.manifest;
    j.max_bytes = 0;
    assert!(matches!(
        NspManifest::create(vec![], j).unwrap_err().kind,
        NspErrorKind::JsonLimit(_)
    ));
    let mut entries = p.manifest().skills().to_vec();
    entries[0].size_bytes = "9".repeat(4301).parse().unwrap();
    assert!(NspManifest::create(entries, l.manifest).is_err());
    let row = include_str!("fixtures/package-oracle.tsv")
        .lines()
        .find(|s| s.starts_with("build-two\t"))
        .unwrap();
    let d = json(&unhex(row.split_once('\t').unwrap().1));
    let artifacts = array(at(&d, "input"))
        .iter()
        .map(|s| unhex(text(s)))
        .collect::<Vec<_>>();
    let refs = artifacts.iter().map(Vec::as_slice).collect::<Vec<_>>();
    let mut l = l;
    l.archive.max_total_uncompressed_bytes = artifacts.iter().map(Vec::len).sum::<usize>() - 1;
    assert_eq!(
        NspBuilder::build(&refs, l).unwrap_err().kind,
        NspErrorKind::PackageLimit
    );
}
#[test]
fn package_encoder_preserves_admitted_content_and_reapplies_all_output_budgets() {
    let (_, l, data) = baseline();
    let decoded = NspCodec::decode(&data, l).unwrap();
    assert_eq!(NspCodec::encode(&decoded, l).unwrap().data(), data);
    for axis in 0..6 {
        let mut x = l;
        match axis {
            0 => x.archive.max_members = 1,
            1 => x.archive.max_member_bytes = 1,
            2 => x.archive.max_package_bytes = 1,
            3 => x.manifest.max_bytes = 0,
            4 => x.nso.max_bytes = 1,
            _ => x.archive.max_members = 0,
        };
        let e = NspCodec::encode(&decoded, x).unwrap_err();
        assert!(matches!(
            e.kind,
            NspErrorKind::Configuration
                | NspErrorKind::PackageLimit
                | NspErrorKind::JsonLimit(_)
                | NspErrorKind::NsoLimit
        ));
    }
    let row = include_str!("fixtures/package-oracle.tsv")
        .lines()
        .find(|s| s.starts_with("decode-signed\t"))
        .unwrap();
    let d = json(&unhex(row.split_once('\t').unwrap().1));
    let data = unhex(text(at(&d, "input")));
    let decoded = NspCodec::decode(&data, l).unwrap();
    let encoded = NspCodec::encode(&decoded, l).unwrap();
    assert_eq!(encoded.data(), data);
    assert_eq!(encoded.signature(), decoded.signature());
}
#[test]
fn manifest_growth_is_bounded_before_archive_allocation() {
    let row = include_str!("fixtures/package-oracle.tsv")
        .lines()
        .find(|s| s.starts_with("build-small-batch\t"))
        .unwrap();
    let d = json(&unhex(row.split_once('\t').unwrap().1));
    let bytes = array(at(&d, "input"))
        .iter()
        .map(|s| unhex(text(s)))
        .collect::<Vec<_>>();
    let refs = bytes.iter().map(Vec::as_slice).collect::<Vec<_>>();
    let mut l = limits(at(&d, "limits"));
    l.archive.max_member_bytes = bytes.iter().map(Vec::len).max().unwrap();
    assert_eq!(
        NspBuilder::build(&refs, l).unwrap_err().kind,
        NspErrorKind::PackageLimit
    );
}
#[test]
fn inventory_pins_original_bytes_generator_and_oracle_lock() {
    use sha2::{Digest, Sha256};
    let m = json(include_bytes!("fixtures/package-manifest.json"));
    assert_eq!(
        text(at(&m, "oracle_commit")),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(number(at(&m, "cases")), 160);
    assert_eq!(number(at(&m, "independent_archive_generations")), 2);
    assert_eq!(at(&m, "identical_bytes_and_sha256"), &ValueData::Bool(true));
    assert_eq!(
        text(at(&m, "oracle_lock_sha256")),
        hex(&Sha256::digest(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        )))
    );
    for (name, bytes) in [
        (
            "package-oracle.tsv",
            include_bytes!("fixtures/package-oracle.tsv").as_slice(),
        ),
        (
            "generate_package.py",
            include_bytes!("fixtures/generate_package.py").as_slice(),
        ),
    ] {
        assert_eq!(text(at(at(&m, "files"), name)), hex(&Sha256::digest(bytes)));
    }
}
#[test]
fn dependency_review_is_bound_to_lockfile_and_disabled_zip_features() {
    let d = json(include_bytes!("../dependency-review.json"));
    assert_eq!(
        text(at(&d, "cargo_lock_sha256")),
        text(at(
            &json(include_bytes!("../ed25519-dependency-review.json")),
            "previous_cargo_lock_sha256"
        ))
    );
    let packages = array(at(&d, "new_packages"));
    assert_eq!(packages.len(), 29);
    assert_eq!(number(at(&d, "external_package_count")), 46);
    assert_eq!(array(at(&d, "advisory_results")).len(), 29);
    let zip = packages
        .iter()
        .find(|p| text(at(p, "name")) == "zip")
        .unwrap();
    assert_eq!(text(at(zip, "version")), "9.9.0");
    assert!(array(at(zip, "features")).is_empty());
}
