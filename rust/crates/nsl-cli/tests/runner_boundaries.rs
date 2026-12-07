mod support;
#[path = "../../nsl-integration/tests/wire_support/mod.rs"]
mod wire;
use nsl_cli::*;
use nsl_core::*;
use nsl_integration::{MAX_INTEGRATION_DOCUMENT_BYTES, SkillExecutionJob};
use nsl_runtime::*;
use std::{
    fs,
    io::{self, Cursor, Read, Write},
    sync::atomic::{AtomicUsize, Ordering},
};
use support::*;
struct Target {
    result: ExecutionResult,
    calls: AtomicUsize,
    fail: bool,
}
impl Target {
    fn new() -> Self {
        Self {
            result: wire::base_result(),
            calls: AtomicUsize::new(0),
            fail: false,
        }
    }
}
impl JobHost for Target {
    fn execute(&self, _: &SkillExecutionJob) -> Result<ExecutionResult, RunnerError> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        if self.fail {
            Err(RunnerError(RunnerErrorKind::Runtime))
        } else {
            Ok(self.result.clone())
        }
    }
}
fn job() -> Vec<u8> {
    canonical_json(&wire::base_job()).unwrap()
}
#[test]
fn input_is_single_canonical_job_and_bounded_to_one_over_ceiling() {
    let good = job();
    let target = Target::new();
    for input in [
        vec![],
        b"[]".to_vec(),
        b"\xff".to_vec(),
        [good.as_slice(), b"\n"].concat(),
        [good.as_slice(), good.as_slice()].concat(),
        b"{\"format\":1,\"format\":2}".to_vec(),
        vec![b' '; MAX_INTEGRATION_DOCUMENT_BYTES + 1],
    ] {
        let mut out = vec![];
        assert!(serve_one(&mut Cursor::new(input), &mut out, &target).is_err());
        assert!(out.is_empty());
    }
    assert_eq!(target.calls.load(Ordering::SeqCst), 0);
    struct Endless(usize);
    impl Read for Endless {
        fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
            b.fill(b' ');
            self.0 += b.len();
            Ok(b.len())
        }
    }
    let mut r = Endless(0);
    let mut out = vec![];
    assert_eq!(
        serve_one(&mut r, &mut out, &target).unwrap_err().0,
        RunnerErrorKind::Input
    );
    assert_eq!(r.0, MAX_INTEGRATION_DOCUMENT_BYTES + 1);
    assert!(out.is_empty());
    // Reuse the frozen 8 MiB job recipes: an injected target ignores unused values.
    for size in [
        MAX_INTEGRATION_DOCUMENT_BYTES - 1,
        MAX_INTEGRATION_DOCUMENT_BYTES,
        MAX_INTEGRATION_DOCUMENT_BYTES + 1,
    ] {
        let recipe_row = wire::rows()
            .into_iter()
            .find(|r| {
                wire::get(r, "kind") == "job" && wire::get(r, "name") == format!("document-{size}")
            })
            .unwrap();
        let bytes = canonical_json(&wire::recipe(wire::at(&recipe_row, "recipe"))).unwrap();
        assert_eq!(bytes.len(), size);
        let mut out = vec![];
        let got = serve_one(&mut Cursor::new(bytes), &mut out, &target);
        if size <= MAX_INTEGRATION_DOCUMENT_BYTES {
            got.unwrap();
            assert!(!out.is_empty());
        } else {
            assert_eq!(got.unwrap_err().0, RunnerErrorKind::Input);
            assert!(out.is_empty());
        }
    }
    assert_eq!(target.calls.load(Ordering::SeqCst), 2);
}
#[test]
fn result_is_bound_to_job_and_rejected_credentials_never_publish_payload() {
    for field in ["execution", "skill", "version", "hash"] {
        let mut target = Target::new();
        match field {
            "execution" => target.result.execution_id = "other".into(),
            "skill" => target.result.skill_id = "OTHER".into(),
            "version" => target.result.skill_version = "2.0.0".into(),
            _ => target.result.semantic_hash = format!("sha256:{}", "2".repeat(64)),
        };
        let mut out = vec![];
        assert_eq!(
            serve_one(&mut Cursor::new(job()), &mut out, &target)
                .unwrap_err()
                .0,
            RunnerErrorKind::Identity
        );
        assert!(out.is_empty());
        assert_eq!(target.calls.load(Ordering::SeqCst), 1);
    }
    let mut target = Target::new();
    target.result.error = Some(RuntimeErrorInfo {
        code: "NSL-E8002".into(),
        category: "RUNTIME".into(),
        message: "Bearer SYNTHETIC_TEST_ONLY".into(),
        node_id: None,
        detail_code: None,
    });
    let mut out = vec![];
    let e = serve_one(&mut Cursor::new(job()), &mut out, &target).unwrap_err();
    assert_eq!(e.0, RunnerErrorKind::Result);
    assert!(out.is_empty());
    assert!(!format!("{e:?} {e}").contains("SYNTHETIC"));
    target.fail = true;
    assert_eq!(
        serve_one(&mut Cursor::new(job()), &mut out, &target)
            .unwrap_err()
            .0,
        RunnerErrorKind::Runtime
    );
    assert!(out.is_empty());
}
#[test]
fn output_eight_mib_boundaries_are_checked_before_the_first_write() {
    for size in [
        MAX_INTEGRATION_DOCUMENT_BYTES - 1,
        MAX_INTEGRATION_DOCUMENT_BYTES,
        MAX_INTEGRATION_DOCUMENT_BYTES + 1,
    ] {
        let mut target = Target::new();
        let ty = TypeRef::new(TypeKind::Primitive("String".into())).unwrap();
        let field = |s: String| {
            ValueEnvelope::complete(Value::String(s), ty.clone(), DataClassification::Internal)
        };
        let mut fields = (0..7)
            .map(|i| (format!("v{i}"), field("x".repeat(1_048_576))))
            .collect::<Vec<_>>();
        fields.push(("tail".into(), field(String::new())));
        target.result.outputs = vec![EmitRecord::new(fields.clone()).unwrap()];
        let base = canonical_json(&object([
            ("format", "NEX-NSL-RUNTIME-RESULT".into()),
            ("schema_version", "1.0".into()),
            (
                "runtime_result",
                target
                    .result
                    .to_data(MAX_INTEGRATION_DOCUMENT_BYTES)
                    .unwrap(),
            ),
        ]))
        .unwrap()
        .len();
        fields[7].1 = field("x".repeat(size - base));
        target.result.outputs = vec![EmitRecord::new(fields).unwrap()];
        let mut out = vec![];
        let got = serve_one(&mut Cursor::new(job()), &mut out, &target);
        if size <= MAX_INTEGRATION_DOCUMENT_BYTES {
            got.unwrap();
            assert_eq!(out.len(), size);
            assert!(parse_json_with_limits(&out, runner_limits().json).is_ok());
        } else {
            assert_eq!(got.unwrap_err().0, RunnerErrorKind::Result);
            assert!(out.is_empty());
        }
        assert_eq!(target.calls.load(Ordering::SeqCst), 1);
    }
}
#[test]
fn read_write_and_flush_errors_are_safe_and_no_retry_occurs() {
    struct BrokenRead;
    impl Read for BrokenRead {
        fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
            Err(io::Error::other("Bearer SYNTHETIC_TEST_ONLY"))
        }
    }
    struct BrokenWrite;
    impl Write for BrokenWrite {
        fn write(&mut self, _: &[u8]) -> io::Result<usize> {
            Err(io::Error::other("Bearer SYNTHETIC_TEST_ONLY"))
        }
        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }
    struct BrokenFlush(Vec<u8>);
    impl Write for BrokenFlush {
        fn write(&mut self, b: &[u8]) -> io::Result<usize> {
            self.0.extend_from_slice(b);
            Ok(b.len())
        }
        fn flush(&mut self) -> io::Result<()> {
            Err(io::Error::other("Bearer SYNTHETIC_TEST_ONLY"))
        }
    }
    let target = Target::new();
    let mut out = vec![];
    let e = serve_one(&mut BrokenRead, &mut out, &target).unwrap_err();
    assert_eq!(e.0, RunnerErrorKind::Input);
    assert!(out.is_empty());
    assert_eq!(target.calls.load(Ordering::SeqCst), 0);
    for e in [
        serve_one(&mut Cursor::new(job()), &mut BrokenWrite, &target).unwrap_err(),
        serve_one(&mut Cursor::new(job()), &mut BrokenFlush(vec![]), &target).unwrap_err(),
    ] {
        assert_eq!(e.0, RunnerErrorKind::Output);
        assert!(!e.to_string().contains("SYNTHETIC"));
    }
    assert_eq!(target.calls.load(Ordering::SeqCst), 2);
}
fn rejects(profile: &ValueData, assets: &Assets) {
    assert!(DevelopmentMockHost::from_profile(&canonical_json(profile).unwrap(), assets).is_err());
}
#[test]
fn profile_schema_mode_paths_count_and_credential_boundaries_fail_closed() {
    let row = base();
    let assets = Assets::from_row(&row);
    let p = at(&row, "profile");
    for value in [
        ValueData::Null,
        ValueData::Array(vec![]),
        mutate(p, "format", "OTHER".into()),
        mutate(p, "schema_version", "2.0".into()),
        mutate(p, "mode", "PRODUCTION".into()),
        mutate(p, "principal", object([])),
        mutate(p, "packages", ValueData::Array(vec![])),
        mutate(
            p,
            "packages",
            ValueData::Array(vec!["skill.nsp".into(); 33]),
        ),
        mutate(p, "packages", ValueData::Array(vec!["skill.nsp".into(); 2])),
        mutate(
            p,
            "packages",
            ValueData::Array(vec![ValueData::Number(1.into())]),
        ),
        mutate(p, "tool_contracts", "Bearer SYNTHETIC_TEST_ONLY".into()),
    ] {
        rejects(&value, &assets);
    }
    for path in [
        "",
        "/absolute",
        "../escape",
        "a/../escape",
        "a/./b",
        "a//b",
        "C:/drive",
        "a\\b",
        "https://endpoint",
        "a\0b",
    ] {
        rejects(&mutate(p, "tool_contracts", path.into()), &assets);
    }
    assert!(DevelopmentMockHost::from_profile(&vec![b' '; 1_048_577], &assets).is_err());
    assert!(DevelopmentMockHost::from_profile(b"{", &assets).is_err());
    let mut duplicate = assets.clone();
    duplicate
        .0
        .insert("copy.nsp".into(), duplicate.0["skill.nsp"].clone());
    rejects(
        &mutate(
            p,
            "packages",
            ValueData::Array(vec!["skill.nsp".into(), "copy.nsp".into()]),
        ),
        &duplicate,
    );
    let mut missing = assets.clone();
    missing.0.remove("trust.json");
    rejects(p, &missing);
}
#[test]
fn trust_signature_and_package_failures_never_admit_a_host() {
    let normal = base();
    let p = at(&normal, "profile");
    let a = Assets::from_row(&normal);
    for key in [
        "format",
        "schema_version",
        "environment",
        "allow_unsigned_development",
    ] {
        let mut m = a.clone();
        let v = m.get_json("trust.json");
        m.put_json(
            "trust.json",
            &mutate(
                &v,
                key,
                if key == "allow_unsigned_development" {
                    ValueData::Bool(false)
                } else {
                    "OTHER".into()
                },
            ),
        );
        rejects(p, &m);
    }
    let signed = rows()
        .into_iter()
        .find(|r| text(at(r, "name")).contains("-True-"))
        .unwrap();
    let a = Assets::from_row(&signed);
    for key in ["key_id", "public_key_hex"] {
        let mut m = a.clone();
        let v = m.get_json("trust.json");
        let k = &wire::arr(at(&v, "verification_keys"))[0];
        let bad = mutate(
            k,
            key,
            if key == "key_id" {
                "unknown".into()
            } else {
                "00".repeat(32).as_str().into()
            },
        );
        m.put_json(
            "trust.json",
            &mutate(&v, "verification_keys", ValueData::Array(vec![bad])),
        );
        rejects(at(&signed, "profile"), &m);
    }
    for bytes in [vec![], b"not a zip".to_vec(), vec![0; 8_388_609]] {
        let mut m = a.clone();
        m.0.insert("skill.nsp".into(), bytes);
        rejects(at(&signed, "profile"), &m);
    }
    let mut m = a.clone();
    let v = m.get_json("trust.json");
    let k = wire::arr(at(&v, "verification_keys"))[0].clone();
    m.put_json(
        "trust.json",
        &mutate(
            &v,
            "verification_keys",
            ValueData::Array(vec![k.clone(), k]),
        ),
    );
    rejects(at(&signed, "profile"), &m);
}
#[test]
fn contracts_and_mock_fixtures_have_strict_keys_types_and_cumulative_budgets() {
    let row = rows()
        .into_iter()
        .find(|r| text(at(r, "name")).starts_with("0.1-1-normal"))
        .unwrap();
    let a = Assets::from_row(&row);
    let p = at(&row, "profile");
    for (key, value) in [
        ("capability", "WRITE".into()),
        ("version", "bad".into()),
        ("timeout_ms", ValueData::Bool(true)),
        ("output_classification", "SECRET".into()),
        ("empty_is_valid", ValueData::Number(1.into())),
        ("output", object([])),
    ] {
        let mut m = a.clone();
        let v = m.get_json("contracts.json");
        let c = wire::arr(at(&v, "tools"))[0].clone();
        m.put_json(
            "contracts.json",
            &object([("tools", ValueData::Array(vec![mutate(&c, key, value)]))]),
        );
        rejects(p, &m);
    }
    for mode in [
        "duplicate-tool",
        "duplicate-case",
        "empty-case",
        "bad-completeness",
        "unknown-version",
        "bad-value",
        "expanded-budget",
    ] {
        let mut m = a.clone();
        let v = m.get_json("fixtures.json");
        let t = wire::arr(at(&v, "tools"))[0].clone();
        let c = wire::arr(at(&t, "cases"))[0].clone();
        let t = match mode {
            "duplicate-tool" => t.clone(),
            "unknown-version" => mutate(&t, "version", "2.0.0".into()),
            _ => mutate(
                &t,
                "cases",
                ValueData::Array(match mode {
                    "duplicate-case" => vec![c.clone(), c.clone()],
                    "empty-case" => vec![],
                    "bad-completeness" => vec![mutate(&c, "completeness", "OTHER".into())],
                    "bad-value" => vec![mutate(
                        &c,
                        "result",
                        object([("$type", "Unknown".into()), ("value", "x".into())]),
                    )],
                    _ => vec![
                        mutate(
                            &c,
                            "result",
                            object([("$type", "Decimal".into()), ("value", "1e5000000".into())]),
                        ),
                        mutate(
                            &mutate(
                                &c,
                                "arguments",
                                object([("x", ValueData::Number(2.into()))]),
                            ),
                            "result",
                            object([("$type", "Decimal".into()), ("value", "1e5000000".into())]),
                        ),
                    ],
                }),
            ),
        };
        let tools = if mode == "duplicate-tool" {
            vec![t.clone(), t]
        } else {
            vec![t]
        };
        m.put_json(
            "fixtures.json",
            &mutate(&v, "tools", ValueData::Array(tools)),
        );
        rejects(p, &m);
    }
    let mut m = a.clone();
    let v = m.get_json("fixtures.json");
    m.put_json(
        "fixtures.json",
        &mutate(&v, "password", "SYNTHETIC_TEST_ONLY".into()),
    );
    rejects(p, &m);
}
#[test]
fn resolution_and_semantic_binding_fail_before_any_mock_call() {
    let row = base();
    let host = DevelopmentMockHost::from_profile(
        &canonical_json(at(&row, "profile")).unwrap(),
        &Assets::from_row(&row),
    )
    .unwrap();
    let j = json(&unhex(text(at(&row, "job_hex"))));
    for (key, val, kind) in [
        (
            "skill_id",
            "UNKNOWN".to_owned(),
            RunnerErrorKind::Resolution,
        ),
        (
            "skill_version",
            "9.0.0".to_owned(),
            RunnerErrorKind::Resolution,
        ),
        (
            "expected_semantic_hash",
            format!("sha256:{}", "2".repeat(64)),
            RunnerErrorKind::Identity,
        ),
    ] {
        let job =
            SkillExecutionJob::from_data(&mutate(&j, key, val.as_str().into()), runner_limits())
                .unwrap();
        assert_eq!(host.execute(&job).unwrap_err().0, kind);
    }
    assert_eq!(host.mock_call_count().as_str(), "0");
}
#[test]
fn filesystem_profile_requires_contained_regular_nonsymlink_assets() {
    let row = base();
    let dir = Directory::new();
    let p = dir.seed(&row);
    load_host_profile(&p).unwrap();
    fs::write(&p, vec![b' '; 1_048_577]).unwrap();
    assert!(load_host_profile(&p).is_err());
    let other = Directory::new();
    let outside = other.0.join("contracts.json");
    fs::write(&outside, b"{}").unwrap();
    for path in [
        "../outside.json",
        "/absolute.json",
        "missing.json",
        "subdir",
    ] {
        if path == "subdir" {
            fs::create_dir(dir.0.join(path)).unwrap();
        }
        fs::write(
            &p,
            canonical_json(&mutate(at(&row, "profile"), "tool_contracts", path.into())).unwrap(),
        )
        .unwrap();
        assert!(load_host_profile(&p).is_err());
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::symlink;
        symlink(&outside, dir.0.join("link.json")).unwrap();
        fs::write(
            &p,
            canonical_json(&mutate(
                at(&row, "profile"),
                "tool_contracts",
                "link.json".into(),
            ))
            .unwrap(),
        )
        .unwrap();
        assert!(load_host_profile(&p).is_err());
        let alias = dir.0.join("profile-link.json");
        symlink(&p, &alias).unwrap();
        assert!(load_host_profile(&alias).is_err());
    }
}

#[test]
fn malformed_collections_missing_fields_and_untrusted_asset_sizes_are_rejected() {
    let row = rows()
        .into_iter()
        .find(|r| text(at(r, "name")).starts_with("0.1-1-normal"))
        .unwrap();
    let p = at(&row, "profile");
    let a = Assets::from_row(&row);
    rejects(&mutate(p, "packages", ValueData::Bool(true)), &a);
    rejects(
        &mutate(p, "tool_contracts", "x".repeat(1025).as_str().into()),
        &a,
    );
    let ValueData::Object(mut missing) = p.clone() else {
        panic!()
    };
    missing.remove("trust");
    rejects(&ValueData::Object(missing), &a);
    struct Oversize;
    impl AssetSource for Oversize {
        fn read(&self, _: &str, max: usize) -> Result<Vec<u8>, RunnerError> {
            Ok(vec![b' '; max + 1])
        }
    }
    assert!(DevelopmentMockHost::from_profile(&canonical_json(p).unwrap(), &Oversize).is_err());
    for invalid in ["x".repeat(64), "0".repeat(63)] {
        let mut m = a.clone();
        let trust = m.get_json("trust.json");
        m.put_json(
            "trust.json",
            &mutate(
                &trust,
                "verification_keys",
                ValueData::Array(vec![object([
                    ("key_id", "test".into()),
                    ("public_key_hex", invalid.as_str().into()),
                ])]),
            ),
        );
        rejects(p, &m);
    }
    let original = a.get_json("contracts.json");
    let contract = wire::arr(at(&original, "tools"))[0].clone();
    for (key, value) in [
        (
            "inputs",
            ValueData::Array(vec![object([("name", "x".into()), ("type", object([]))])]),
        ),
        (
            "timeout_ms",
            ValueData::Number("999999999999999999999999".parse().unwrap()),
        ),
        ("risk", ValueData::Bool(true)),
    ] {
        let mut m = a.clone();
        m.put_json(
            "contracts.json",
            &mutate(
                &original,
                "tools",
                ValueData::Array(vec![mutate(&contract, key, value)]),
            ),
        );
        rejects(p, &m);
    }
    let mut m = a.clone();
    m.put_json(
        "contracts.json",
        &mutate(
            &original,
            "tools",
            ValueData::Array(vec![contract.clone(), contract.clone()]),
        ),
    );
    rejects(p, &m);
    let ValueData::Object(mut defaults) = contract else {
        panic!()
    };
    for k in ["timeout_ms", "risk", "empty_is_valid"] {
        defaults.remove(k);
    }
    m.put_json(
        "contracts.json",
        &object([("tools", ValueData::Array(vec![ValueData::Object(defaults)]))]),
    );
    DevelopmentMockHost::from_profile(&canonical_json(p).unwrap(), &m).unwrap();
}
