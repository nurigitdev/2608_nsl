#![forbid(unsafe_code)]

mod bundle;
mod comparison;
mod envelope;
mod executor;
mod write;
pub use bundle::*;
pub use comparison::*;
pub use executor::*;
pub use write::*;

use nsl_audit::{SnapshotError, SnapshotValue};
use nsl_core::{JsonLimits, ValueData, redact_text};
use std::fmt;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ReplayLimits {
    pub json: JsonLimits,
    pub max_decimal_bytes: usize,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ReplayErrorKind {
    Identity,
    CrossTenant,
    Binding,
    Snapshot,
    InvalidSnapshot,
    Invocation,
    ExtraCall,
    Unconsumed,
    Encoding,
    Runtime,
    State,
    Protection,
    Limit,
    FailedClosed,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReplayError {
    pub kind: ReplayErrorKind,
    pub path: String,
}
impl ReplayError {
    pub fn code(&self) -> Option<&'static str> {
        None
    }
}
impl fmt::Display for ReplayError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "invalid replay operation at {}: {:?}",
            self.path, self.kind
        )
    }
}
impl std::error::Error for ReplayError {}
pub type ReplayResult<T> = Result<T, ReplayError>;
fn error(kind: ReplayErrorKind, path: &str) -> ReplayError {
    ReplayError {
        kind,
        path: redact_text(path),
    }
}
impl From<SnapshotError> for ReplayError {
    fn from(e: SnapshotError) -> Self {
        error(ReplayErrorKind::Snapshot, &e.path)
    }
}
fn obj(fields: impl IntoIterator<Item = (impl Into<String>, ValueData)>) -> ValueData {
    ValueData::Object(fields.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
fn bounded(v: &SnapshotValue, limits: ReplayLimits) -> ReplayResult<()> {
    v.hash(limits.json).map(|_| ()).map_err(Into::into)
}

#[cfg(test)]
extern crate self as nsl_replay;
