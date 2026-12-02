//! R10-S03 test driver only; not a package trust API or production CLI.
use nsl_core::{JsonLimits, ValueData, canonical_json, parse_json_with_limits};
use nsl_ir::NsoLimits;
use nsl_package::*;
use std::{
    collections::BTreeMap,
    io::{self, Read, Write},
};

fn limits() -> JsonLimits {
    JsonLimits {
        max_bytes: 16_000_000,
        max_depth: 32,
        max_nodes: 100_000,
    }
}
fn package_limits() -> NspCodecLimits {
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: 4_000_000,
            max_members: 1024,
            max_member_bytes: 2_000_000,
            max_total_uncompressed_bytes: 4_000_000,
        },
        manifest: limits(),
        nso: NsoLimits {
            max_bytes: 4_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
    }
}
fn at<'a>(value: &'a ValueData, key: &str) -> Result<&'a ValueData, String> {
    let ValueData::Object(o) = value else {
        return Err("expected object".into());
    };
    o.get(key).ok_or_else(|| "missing field".into())
}
fn text(value: &ValueData) -> Result<&str, String> {
    let ValueData::String(s) = value else {
        return Err("expected string".into());
    };
    Ok(s)
}
fn array(value: &ValueData) -> Result<&[ValueData], String> {
    let ValueData::Array(a) = value else {
        return Err("expected array".into());
    };
    Ok(a)
}
fn t(value: impl Into<String>) -> ValueData {
    ValueData::String(value.into())
}
fn object<const N: usize>(pairs: [(&str, ValueData); N]) -> ValueData {
    ValueData::Object(pairs.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
fn unhex(value: &ValueData) -> Result<Vec<u8>, String> {
    let s = text(value)?;
    if !s.len().is_multiple_of(2) || !s.is_ascii() {
        return Err("invalid hex".into());
    }
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).map_err(|_| "invalid hex".into()))
        .collect()
}
fn store(value: &ValueData) -> Result<Ed25519TrustStore, String> {
    let ValueData::Object(o) = value else {
        return Err("expected key map".into());
    };
    let keys = o
        .iter()
        .map(|(k, v)| Ok((k.clone(), unhex(v)?)))
        .collect::<Result<BTreeMap<_, _>, String>>()?;
    Ed25519TrustStore::new(keys).map_err(|e| e.to_string())
}
fn failed(code: &str) -> ValueData {
    object([("ok", ValueData::Bool(false)), ("code", t(code))])
}
fn execute(request: &ValueData) -> Result<ValueData, String> {
    match text(at(request, "op")?)? {
        "sign" | "build" => {
            let signer = Ed25519PackageSigner::new(
                text(at(request, "key_id")?)?.into(),
                &unhex(at(request, "seed")?)?,
            )
            .map_err(|e| e.to_string())?;
            if text(at(request, "op")?)? == "sign" {
                let sig = signer
                    .sign(&unhex(at(request, "message")?)?)
                    .map_err(|e| e.to_string())?;
                return Ok(object([
                    ("public_key", t(hex(&signer.public_key_bytes()))),
                    ("signature", t(hex(&sig))),
                ]));
            }
            let artifacts = array(at(request, "artifacts")?)?
                .iter()
                .map(unhex)
                .collect::<Result<Vec<_>, _>>()?;
            let refs = artifacts.iter().map(Vec::as_slice).collect::<Vec<_>>();
            let unsigned = NspBuilder::build(&refs, package_limits()).map_err(|e| e.to_string())?;
            let metadata = NspSignatureMetadata::create(unsigned.package_hash(), &signer, limits())
                .map_err(|e| e.to_string())?;
            let signed = NspBuilder::build_with_signature(&refs, Some(&metadata), package_limits())
                .map_err(|e| e.to_string())?;
            Ok(object([
                ("wire", t(hex(signed.data()))),
                ("manifest", signed.manifest().to_data()),
                (
                    "metadata",
                    t(hex(&metadata
                        .encode(limits())
                        .map_err(|e| e.to_string())?)),
                ),
                (
                    "message",
                    t(hex(&signature_message(
                        signed.package_hash(),
                        signer.algorithm(),
                        signer.key_id(),
                        limits(),
                    )
                    .map_err(|e| e.to_string())?)),
                ),
                ("public_key", t(hex(&signer.public_key_bytes()))),
                ("signature", t(hex(&metadata.signature_bytes()))),
            ]))
        }
        "verify" => Ok(ValueData::Bool(store(at(request, "keys")?)?.verify(
            text(at(request, "algorithm")?)?,
            text(at(request, "key_id")?)?,
            &unhex(at(request, "message")?)?,
            &unhex(at(request, "signature")?)?,
        ))),
        "inspect" => {
            let bytes = unhex(at(request, "wire")?)?;
            let decoded = match NspCodec::decode(&bytes, package_limits()) {
                Ok(p) => p,
                Err(e) => return Ok(failed(e.code().unwrap_or("TYPED_ERROR"))),
            };
            let Some(metadata) = decoded.signature() else {
                return Ok(failed("NSP_SIGNATURE_REQUIRED"));
            };
            if !metadata
                .verify(&store(at(request, "keys")?)?, limits())
                .map_err(|e| e.to_string())?
            {
                return Ok(failed("NSP_INVALID_SIGNATURE"));
            }
            Ok(object([
                ("ok", ValueData::Bool(true)),
                ("manifest", decoded.manifest().to_data()),
                (
                    "metadata",
                    t(hex(&metadata
                        .encode(limits())
                        .map_err(|e| e.to_string())?)),
                ),
                (
                    "artifacts",
                    ValueData::Array(
                        decoded
                            .skills()
                            .iter()
                            .map(|s| t(hex(&s.artifact)))
                            .collect(),
                    ),
                ),
            ]))
        }
        _ => Err("unknown test operation".into()),
    }
}
fn run() -> Result<(), String> {
    let mut input = Vec::new();
    io::stdin()
        .take(limits().max_bytes as u64 + 1)
        .read_to_end(&mut input)
        .map_err(|e| e.to_string())?;
    let requests = parse_json_with_limits(&input, limits()).map_err(|e| e.to_string())?;
    let output = array(&requests)?
        .iter()
        .map(execute)
        .collect::<Result<Vec<_>, _>>()?;
    let bytes = canonical_json(&ValueData::Array(output)).map_err(|e| e.to_string())?;
    io::stdout().write_all(&bytes).map_err(|e| e.to_string())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("crypto test driver failed: {e}");
        std::process::exit(1);
    }
}
