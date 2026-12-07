#![allow(dead_code)]
use nsl_cli::*;
use nsl_core::*;
use std::{
    collections::BTreeMap,
    fs,
    path::PathBuf,
    sync::atomic::{AtomicUsize, Ordering},
};
pub fn json(b: &[u8]) -> ValueData {
    parse_json_with_limits(b, runner_limits().json).unwrap()
}
pub fn at<'a>(v: &'a ValueData, k: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else {
        panic!("object")
    };
    &o[k]
}
pub fn text(v: &ValueData) -> &str {
    let ValueData::String(s) = v else {
        panic!("text")
    };
    s
}
pub fn unhex(s: &str) -> Vec<u8> {
    s.as_bytes()
        .chunks(2)
        .map(|b| u8::from_str_radix(std::str::from_utf8(b).unwrap(), 16).unwrap())
        .collect()
}
pub fn num(v: &ValueData) -> usize {
    let ValueData::Number(n) = v else {
        panic!("number")
    };
    n.as_str().parse().unwrap()
}
pub fn rows() -> Vec<ValueData> {
    include_str!("../fixtures/runner-oracle.jsonl")
        .lines()
        .map(|s| json(s.as_bytes()))
        .collect()
}
pub fn base() -> ValueData {
    rows().into_iter().next().unwrap()
}
pub fn object<const N: usize>(pairs: [(&str, ValueData); N]) -> ValueData {
    ValueData::Object(pairs.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
pub fn mutate(v: &ValueData, k: &str, value: ValueData) -> ValueData {
    let ValueData::Object(mut o) = v.clone() else {
        panic!("object")
    };
    o.insert(k.into(), value);
    ValueData::Object(o)
}
#[derive(Clone)]
pub struct Assets(pub BTreeMap<String, Vec<u8>>);
impl Assets {
    pub fn from_row(row: &ValueData) -> Self {
        let ValueData::Object(o) = at(row, "assets_hex") else {
            panic!("assets")
        };
        Self(o.iter().map(|(k, v)| (k.clone(), unhex(text(v)))).collect())
    }
    pub fn get_json(&self, k: &str) -> ValueData {
        json(&self.0[k])
    }
    pub fn put_json(&mut self, k: &str, v: &ValueData) {
        self.0.insert(k.into(), canonical_json(v).unwrap());
    }
}
impl AssetSource for Assets {
    fn read(&self, path: &str, max: usize) -> Result<Vec<u8>, RunnerError> {
        let v = self
            .0
            .get(path)
            .ok_or(RunnerError(RunnerErrorKind::Configuration))?;
        if v.len() > max {
            return Err(RunnerError(RunnerErrorKind::Configuration));
        }
        Ok(v.clone())
    }
}
static NEXT: AtomicUsize = AtomicUsize::new(0);
pub struct Directory(pub PathBuf);
impl Directory {
    pub fn new() -> Self {
        let p = std::env::temp_dir().join(format!(
            "nsl-r12-s02-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::SeqCst)
        ));
        fs::create_dir(&p).unwrap();
        Self(p)
    }
    pub fn seed(&self, row: &ValueData) -> PathBuf {
        let assets = Assets::from_row(row);
        for (k, v) in assets.0 {
            fs::write(self.0.join(k), v).unwrap();
        }
        let p = self.0.join("host.json");
        fs::write(&p, canonical_json(at(row, "profile")).unwrap()).unwrap();
        p
    }
}
impl Drop for Directory {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}
