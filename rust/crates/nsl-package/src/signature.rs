use super::manifest::*;
use super::*;
use nsl_core::ValueData;
/// Canonical wire metadata only. It never asserts that Ed25519 verification ran.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct NspSignatureMetadata {
    data: ValueData,
    package_hash: String,
}
impl NspSignatureMetadata {
    pub fn package_hash(&self) -> &str {
        &self.package_hash
    }
    pub fn to_data(&self) -> &ValueData {
        &self.data
    }
    pub fn encode(&self, l: JsonLimits) -> Result<Vec<u8>> {
        encode(&self.data, l)
    }
    pub fn decode(bytes: &[u8], l: JsonLimits) -> Result<Self> {
        let k = NspErrorKind::InvalidSignatureMetadata;
        let v = parse(bytes, l, k)?;
        let o = fields(
            &v,
            &[
                "format",
                "schema_version",
                "algorithm",
                "key_id",
                "package_sha256",
                "signature",
            ],
            "$",
            k,
        )?;
        for (key, expected) in [
            ("format", "NSP-SIGNATURE"),
            ("schema_version", "1.0"),
            ("algorithm", "Ed25519"),
        ] {
            if string(&o[key], "$", k)? != expected {
                return Err(error(k, "$", "unsupported signature metadata"));
            }
        }
        let key = string(&o["key_id"], "$.key_id", k)?;
        if key.len() > 128
            || !key
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._:/-".contains(&b))
        {
            return Err(error(k, "$.key_id", "invalid key identifier"));
        }
        let sig = string(&o["signature"], "$.signature", k)?;
        if sig.len() != 86
            || !sig
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_".contains(&b))
        {
            return Err(error(
                k,
                "$.signature",
                "expected 64-byte base64url signature",
            ));
        }
        let package_hash = hash(&o["package_sha256"], "$.package_sha256", k)?.into();
        if encode(&v, l)? != bytes {
            return Err(error(k, "$", "signature metadata must use canonical JSON"));
        }
        Ok(Self {
            data: v,
            package_hash,
        })
    }
}
