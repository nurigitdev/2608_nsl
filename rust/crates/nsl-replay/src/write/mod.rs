mod evidence;
mod model;
mod session;
use crate::*;
pub use evidence::*;
pub use model::*;
use nsl_core::{
    DataClassification, Integer, PayloadHash, canonical_json, ensure_no_credential_material,
};
pub use session::*;
use sha2::{Digest, Sha256};

pub const WRITE_REPLAY_SCHEMA_VERSION: &str = "1.0";
pub const MAX_WRITE_REPLAY_RECORDS: usize = 4;
pub const MAX_REPLAY_WRITE_CALLS: usize = 64;
fn required(s: &str, path: &str) -> ReplayResult<()> {
    if s.chars()
        .all(|c| c.is_whitespace() || matches!(c, '\u{1c}'..='\u{1f}'))
    {
        return Err(error(ReplayErrorKind::Identity, path));
    }
    ensure_no_credential_material(&s.into()).map_err(|_| error(ReplayErrorKind::Identity, path))
}
fn hash_text(s: &str, path: &str) -> ReplayResult<()> {
    required(s, path)?;
    s.parse::<PayloadHash>()
        .map(|_| ())
        .map_err(|_| error(ReplayErrorKind::Identity, path))
}
fn protected(class: DataClassification) -> bool {
    matches!(
        class,
        DataClassification::Confidential | DataClassification::Restricted
    )
}
fn positive(n: &Integer) -> bool {
    n.as_str() != "0" && !n.as_str().starts_with('-')
}
fn digest(prefix: &[u8], data: &ValueData, limits: ReplayLimits) -> ReplayResult<String> {
    nsl_audit::value_hash(data, limits.json)
        .map_err(|_| error(ReplayErrorKind::Encoding, "$.hash_material"))?;
    let mut hash = Sha256::new();
    hash.update(prefix);
    hash.update(
        canonical_json(data).map_err(|_| error(ReplayErrorKind::Encoding, "$.hash_material"))?,
    );
    Ok(PayloadHash::from_digest(hash.finalize().into()).to_string())
}
fn binding(equal: bool, path: &str) -> ReplayResult<()> {
    if equal {
        Ok(())
    } else {
        Err(error(ReplayErrorKind::Binding, path))
    }
}
