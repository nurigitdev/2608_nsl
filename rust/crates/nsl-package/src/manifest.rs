use super::*;
use nsl_core::{Integer, JsonDecodeError, ValueData, canonical_json, parse_json_with_limits};
use std::collections::BTreeSet;
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct NspSkillManifest {
    pub path: String,
    pub skill_id: String,
    pub skill_version: String,
    pub semantic_sha256: String,
    pub artifact_sha256: String,
    pub size_bytes: Integer,
}
impl NspSkillManifest {
    pub fn to_data(&self) -> ValueData {
        object([
            ("path", text(&self.path)),
            ("skill_id", text(&self.skill_id)),
            ("skill_version", text(&self.skill_version)),
            ("semantic_sha256", text(&self.semantic_sha256)),
            ("artifact_sha256", text(&self.artifact_sha256)),
            ("size_bytes", ValueData::Number(self.size_bytes.clone())),
        ])
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct NspManifest {
    skills: Vec<NspSkillManifest>,
    package_sha256: String,
}
impl NspManifest {
    pub fn create(skills: Vec<NspSkillManifest>, l: JsonLimits) -> Result<Self> {
        let mut s = Self {
            skills,
            package_sha256: String::new(),
        };
        s.package_sha256 = s.computed_package_hash(l)?;
        Ok(s)
    }
    pub fn skills(&self) -> &[NspSkillManifest] {
        &self.skills
    }
    pub fn package_hash(&self) -> &str {
        &self.package_sha256
    }
    fn preflight(&self, l: JsonLimits) -> Result<()> {
        let mut raw = 0usize;
        for s in &self.skills {
            for value in [
                &s.path,
                &s.skill_id,
                &s.skill_version,
                &s.semantic_sha256,
                &s.artifact_sha256,
            ] {
                raw = raw
                    .checked_add(value.len())
                    .filter(|&n| n <= l.max_bytes)
                    .ok_or_else(|| {
                        error(
                            NspErrorKind::JsonLimit(JsonLimit::Bytes),
                            "$.manifest",
                            "manifest text exceeds budget",
                        )
                    })?;
            }
        }
        if self.skills.len() > l.max_nodes || l.max_bytes == 0 {
            return Err(error(
                NspErrorKind::JsonLimit(if l.max_bytes == 0 {
                    JsonLimit::Bytes
                } else {
                    JsonLimit::Nodes
                }),
                "$.manifest",
                "manifest exceeds budget",
            ));
        }
        Ok(())
    }
    pub fn content_data(&self) -> ValueData {
        object([
            ("format", text("NSP")),
            ("schema_version", text("1.0")),
            (
                "skills",
                ValueData::Array(self.skills.iter().map(NspSkillManifest::to_data).collect()),
            ),
        ])
    }
    pub fn to_data(&self) -> ValueData {
        let ValueData::Object(mut o) = self.content_data() else {
            unreachable!()
        };
        o.insert("package_sha256".into(), text(&self.package_sha256));
        ValueData::Object(o)
    }
    pub fn computed_package_hash(&self, l: JsonLimits) -> Result<String> {
        self.preflight(l)?;
        let bytes = encode(&self.content_data(), l)?;
        let mut h = Sha256::new();
        h.update(b"NSP-CONTENT-V1\0");
        h.update(bytes);
        Ok(nsl_core::PayloadHash::from_digest(h.finalize().into()).to_string())
    }
    pub fn encode(&self, l: JsonLimits) -> Result<Vec<u8>> {
        self.preflight(l)?;
        encode(&self.to_data(), l)
    }
    pub fn decode(bytes: &[u8], l: NspCodecLimits) -> Result<Self> {
        l.archive.validate()?;
        let k = NspErrorKind::InvalidManifest;
        let v = parse(bytes, l.manifest, k)?;
        let o = fields(
            &v,
            &["format", "schema_version", "skills", "package_sha256"],
            "$",
            k,
        )?;
        if string(&o["format"], "$.format", k)? != "NSP"
            || string(&o["schema_version"], "$.schema_version", k)? != "1.0"
        {
            return Err(error(k, "$", "unsupported NSP manifest format/version"));
        }
        let ValueData::Array(values) = &o["skills"] else {
            return Err(error(k, "$.skills", "expected skills array"));
        };
        if values.is_empty() {
            return Err(error(k, "$.skills", "skills must not be empty"));
        }
        if values.len() >= l.archive.max_members {
            return Err(limit("$.skills"));
        }
        let mut skills = Vec::new();
        let mut ids = BTreeSet::new();
        for (i, v) in values.iter().enumerate() {
            let p = format!("$.skills[{i}]");
            let o = fields(
                v,
                &[
                    "path",
                    "skill_id",
                    "skill_version",
                    "semantic_sha256",
                    "artifact_sha256",
                    "size_bytes",
                ],
                &p,
                k,
            )?;
            let path = string(&o["path"], &format!("{p}.path"), k)?;
            archive::path(path)?;
            if path != format!("skills/{:04}.nso", i + 1) {
                return Err(error(k, &p, "expected canonical numbered Skill path"));
            }
            let ValueData::Number(n) = &o["size_bytes"] else {
                return Err(error(k, &p, "expected integer size"));
            };
            if n.as_str().starts_with('-') || n.as_str() == "0" {
                return Err(error(k, &p, "size must be positive"));
            }
            let entry = NspSkillManifest {
                path: path.into(),
                skill_id: string(&o["skill_id"], &p, k)?.into(),
                skill_version: string(&o["skill_version"], &p, k)?.into(),
                semantic_sha256: hash(&o["semantic_sha256"], &p, k)?.into(),
                artifact_sha256: hash(&o["artifact_sha256"], &p, k)?.into(),
                size_bytes: n.clone(),
            };
            if !ids.insert((entry.skill_id.clone(), entry.skill_version.clone())) {
                return Err(error(k, "$.skills", "duplicate Skill ID/Version"));
            }
            skills.push(entry);
        }
        let result = Self {
            skills,
            package_sha256: hash(&o["package_sha256"], "$.package_sha256", k)?.into(),
        };
        if result.package_sha256 != result.computed_package_hash(l.manifest)? {
            return Err(content("$.package_sha256"));
        }
        if encode(&v, l.manifest)? != bytes {
            return Err(error(k, "$", "manifest must use canonical JSON"));
        }
        Ok(result)
    }
}
pub(super) fn text(s: impl Into<String>) -> ValueData {
    ValueData::String(s.into())
}
pub(super) fn object(xs: impl IntoIterator<Item = (&'static str, ValueData)>) -> ValueData {
    ValueData::Object(xs.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
pub(super) fn fields<'a>(
    v: &'a ValueData,
    expected: &[&str],
    path: &str,
    k: NspErrorKind,
) -> Result<&'a BTreeMap<String, ValueData>> {
    let ValueData::Object(o) = v else {
        return Err(error(k, path, "expected object"));
    };
    if o.len() != expected.len() || expected.iter().any(|k| !o.contains_key(*k)) {
        return Err(error(k, path, "unexpected or missing fields"));
    }
    Ok(o)
}
pub(super) fn string<'a>(v: &'a ValueData, p: &str, k: NspErrorKind) -> Result<&'a str> {
    match v {
        ValueData::String(s) if !s.is_empty() => Ok(s),
        _ => Err(error(k, p, "expected nonempty string")),
    }
}
pub(super) fn hash<'a>(v: &'a ValueData, p: &str, k: NspErrorKind) -> Result<&'a str> {
    let s = string(v, p, k)?;
    if s.len() != 71
        || !s.starts_with("sha256:")
        || !s.as_bytes()[7..]
            .iter()
            .all(|c| c.is_ascii_digit() || matches!(c, b'a'..=b'f'))
    {
        return Err(error(k, p, "expected lowercase SHA-256"));
    }
    Ok(s)
}
pub(super) fn parse(bytes: &[u8], l: JsonLimits, k: NspErrorKind) -> Result<ValueData> {
    parse_json_with_limits(bytes, l).map_err(|e| match e {
        JsonDecodeError::Limit(t) => error(
            NspErrorKind::JsonLimit(t),
            "$",
            "JSON exceeds caller budget",
        ),
        _ => error(k, "$", "invalid strict JSON"),
    })
}
pub(super) fn encode(v: &ValueData, l: JsonLimits) -> Result<Vec<u8>> {
    let bytes = canonical_json(v).map_err(|_| {
        error(
            NspErrorKind::InvalidManifest,
            "$",
            "integer encoding exceeds Oracle bound",
        )
    })?;
    parse(&bytes, l, NspErrorKind::InvalidManifest)?;
    Ok(bytes)
}
