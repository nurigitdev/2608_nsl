#![forbid(unsafe_code)]
mod data;
mod event;
mod input;
mod recorder;
mod snapshot;
mod snapshot_time;
pub use data::{nsl_value_hash, value_hash};
pub use event::{AuditCorrelation, AuditEvent, AuditEventFields, AuditPrincipal};
pub use input::{AuditInput, redact_data};
use nsl_core::{DataClassification, Integer, JsonLimits, ValueData};
pub use recorder::{
    AuditPolicy, AuditRecorder, AuditSink, AuditSinkError, AuditSnapshotEvidence, InMemoryAuditSink,
};
pub use snapshot::{
    DevelopmentInMemorySnapshotStore, SnapshotError, SnapshotErrorKind, SnapshotOperation,
    SnapshotPrincipal, SnapshotRef, SnapshotResult, SnapshotStore, SnapshotValue,
};
pub use snapshot_time::{SnapshotClock, SnapshotTime};
use std::fmt;

pub const AUDIT_SCHEMA_VERSION: &str = "1.1";
/// Wire identity of the frozen Oracle, independent of the Cargo package version.
pub const RUNTIME_VERSION: &str = "0.1.0";

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum AuditErrorKind {
    Schema,
    Retention,
    Sequence,
    HashMismatch,
    Credential,
    IntegerRequired,
    Bytes,
    Depth,
    Nodes,
    Sink,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AuditError {
    pub kind: AuditErrorKind,
    pub path: String,
}
impl AuditError {
    pub fn code(&self) -> Option<&'static str> {
        None
    }
}
impl fmt::Display for AuditError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "invalid audit evidence at {}: {:?}",
            self.path, self.kind
        )
    }
}
impl std::error::Error for AuditError {}
pub type Result<T> = std::result::Result<T, AuditError>;
