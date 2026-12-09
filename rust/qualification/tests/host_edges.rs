use nsl_cli::{bridge_smoke::ControlledMockHost, *};
use nsl_core::*;
use std::{
    collections::BTreeMap,
    path::{Path, PathBuf},
    sync::atomic::{AtomicUsize, Ordering},
};

const FIXTURE: &str = "../crates/nsl-cli/tests/fixtures/bridge";
struct Directory(PathBuf);
impl Directory {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let p = std::env::temp_dir().join(format!(
            "nsl-r13-s04-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::SeqCst)
        ));
        std::fs::create_dir(&p).unwrap();
        Self(p)
    }
}
impl Drop for Directory {
    fn drop(&mut self) {
        std::fs::remove_dir_all(&self.0).unwrap();
    }
}
struct Assets(BTreeMap<String, Vec<u8>>);
impl AssetSource for Assets {
    fn read(&self, path: &str, _: usize) -> Result<Vec<u8>, RunnerError> {
        self.0
            .get(path)
            .cloned()
            .ok_or(RunnerError(RunnerErrorKind::Configuration))
    }
}
fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join(FIXTURE)
}
fn assets() -> Assets {
    Assets(
        ["skill.nsp", "trust.json", "controlled.json"]
            .into_iter()
            .map(|p| (p.into(), std::fs::read(root().join(p)).unwrap()))
            .collect(),
    )
}
fn profile() -> Vec<u8> {
    std::fs::read(root().join("host.json")).unwrap()
}
fn json(bytes: &[u8]) -> ValueData {
    parse_json_with_limits(bytes, runner_limits().json).unwrap()
}
fn object(v: &mut ValueData) -> &mut BTreeMap<String, ValueData> {
    let ValueData::Object(v) = v else {
        panic!("object")
    };
    v
}

#[test]
fn controlled_profile_file_loader_uses_native_flow_once_and_rejects_unsafe_files() {
    let dir = Directory::new();
    for p in ["host.json", "skill.nsp", "trust.json", "controlled.json"] {
        std::fs::copy(root().join(p), dir.0.join(p)).unwrap();
    }
    let host = load_runner_host_profile(&dir.0.join("host.json")).unwrap();
    let mut result = vec![];
    serve_one(
        &mut std::fs::read(root().join("job.json")).unwrap().as_slice(),
        &mut result,
        host.as_ref(),
    )
    .unwrap();
    assert!(!result.is_empty());
    assert!(load_runner_host_profile(&dir.0).is_err());
    let huge = dir.0.join("huge.json");
    std::fs::write(&huge, vec![b' '; 1_048_577]).unwrap();
    assert!(load_runner_host_profile(&huge).is_err());
    let credential = dir.0.join("password=synthetic-only.json");
    std::fs::write(&credential, profile()).unwrap();
    assert!(load_runner_host_profile(&credential).is_err());
    #[cfg(unix)]
    {
        std::fs::rename(dir.0.join("skill.nsp"), dir.0.join("real.nsp")).unwrap();
        std::os::unix::fs::symlink("real.nsp", dir.0.join("skill.nsp")).unwrap();
        assert!(load_runner_host_profile(&dir.0.join("host.json")).is_err());
        std::os::unix::fs::symlink("host.json", dir.0.join("link.json")).unwrap();
        assert!(load_runner_host_profile(&dir.0.join("link.json")).is_err());
    }
}

#[test]
fn malformed_controlled_trust_is_rejected_before_native_write_admission() {
    for field in ["allow_unsigned_development", "verification_keys"] {
        for bad in [
            ValueData::Null,
            ValueData::Bool(true),
            ValueData::Array(vec![]),
            ValueData::from("bad"),
        ] {
            let mut source = assets();
            let mut trust = json(&source.0["trust.json"]);
            object(&mut trust).insert(field.into(), bad);
            source
                .0
                .insert("trust.json".into(), canonical_json(&trust).unwrap());
            assert!(ControlledMockHost::from_profile(&profile(), &source).is_err());
        }
    }
    let host = ControlledMockHost::from_profile(&profile(), &assets()).unwrap();
    assert_eq!(host.observation().writes, 0);
    let mut output = vec![];
    serve_one(
        &mut std::fs::read(root().join("job.json")).unwrap().as_slice(),
        &mut output,
        &host,
    )
    .unwrap();
    assert_eq!(host.observation().writes, 1);
}
