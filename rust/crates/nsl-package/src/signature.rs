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
    pub fn create(package_hash: &str, signer: &dyn NspSigner, l: JsonLimits) -> Result<Self> {
        let algorithm = signer.algorithm();
        let key_id = signer.key_id();
        let message = signature_message(package_hash, algorithm, key_id, l)?;
        let signature = signer.sign(&message).map_err(|_| {
            error(
                NspErrorKind::InvalidSignatureMetadata,
                "$.signature",
                "NSP signer failed",
            )
        })?;
        let data = object([
            ("format", text("NSP-SIGNATURE")),
            ("schema_version", text("1.0")),
            ("algorithm", text(algorithm)),
            ("key_id", text(key_id)),
            ("package_sha256", text(package_hash)),
            ("signature", text(encode_signature(&signature))),
        ]);
        Self::decode(&encode(&data, l)?, l)
    }
    pub fn algorithm(&self) -> &str {
        self.field("algorithm")
    }
    pub fn key_id(&self) -> &str {
        self.field("key_id")
    }
    /// Decode the original envelope without normalizing its accepted bytes.
    /// Like Python b64decode, unused trailing pad bits are ignored.
    pub fn signature_bytes(&self) -> [u8; 64] {
        let mut result = [0; 64];
        let mut accumulator = 0u32;
        let mut bits = 0;
        let mut position = 0;
        for b in self.field("signature").bytes() {
            let digit = ALPHABET
                .iter()
                .position(|&c| c == b)
                .expect("admitted alphabet");
            accumulator = (accumulator << 6) | digit as u32;
            bits += 6;
            if bits >= 8 {
                bits -= 8;
                result[position] = (accumulator >> bits) as u8;
                position += 1;
            }
        }
        result
    }
    pub fn verify(&self, verifier: &dyn NspSignatureVerifier, l: JsonLimits) -> Result<bool> {
        let message = signature_message(self.package_hash(), self.algorithm(), self.key_id(), l)?;
        Ok(verifier.verify(
            self.algorithm(),
            self.key_id(),
            &message,
            &self.signature_bytes(),
        ))
    }
    fn field(&self, key: &str) -> &str {
        let ValueData::Object(o) = &self.data else {
            unreachable!("admitted object")
        };
        let ValueData::String(s) = &o[key] else {
            unreachable!("admitted string")
        };
        s
    }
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

/// The original NSP-SIGNATURE-V1 domain plus canonical protected fields.
/// JSON limits cover the JSON portion; the fixed 17-byte domain is additional.
pub fn signature_message(
    package_hash: &str,
    algorithm: &str,
    key_id: &str,
    l: JsonLimits,
) -> Result<Vec<u8>> {
    let k = NspErrorKind::InvalidSignatureMetadata;
    if package_hash.len() != 71
        || !package_hash.starts_with("sha256:")
        || !package_hash[7..]
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    {
        return Err(error(
            k,
            "$.package_sha256",
            "expected lowercase sha256 digest",
        ));
    }
    if algorithm != NSP_SIGNATURE_ALGORITHM {
        return Err(error(k, "$.algorithm", "expected Ed25519"));
    }
    if key_id.is_empty()
        || key_id.len() > 128
        || !key_id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._:/-".contains(&b))
    {
        return Err(error(k, "$.key_id", "invalid key identifier"));
    }
    let data = object([
        ("algorithm", text(algorithm)),
        ("key_id", text(key_id)),
        ("package_sha256", text(package_hash)),
    ]);
    let mut message = b"NSP-SIGNATURE-V1\0".to_vec();
    message.extend_from_slice(&encode(&data, l)?);
    Ok(message)
}
const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
fn encode_signature(signature: &[u8; 64]) -> String {
    let mut result = String::with_capacity(86);
    let mut accumulator = 0u32;
    let mut bits = 0;
    for b in signature {
        accumulator = (accumulator << 8) | u32::from(*b);
        bits += 8;
        while bits >= 6 {
            bits -= 6;
            result.push(ALPHABET[((accumulator >> bits) & 63) as usize] as char);
        }
    }
    result.push(ALPHABET[((accumulator << 4) & 63) as usize] as char);
    result
}
