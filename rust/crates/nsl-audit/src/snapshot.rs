use crate::{
    data::{increment, positive},
    *,
};
use nsl_core::{MAX_JSON_INTEGER_DIGITS, Value, redact_text};
use std::{
    collections::BTreeMap,
    sync::{Arc, Mutex},
};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum SnapshotErrorKind {
    Tenant,
    Retention,
    Clock,
    ExpiryOverflow,
    Principal,
    Scope,
    NotFound,
    Expired,
    CrossTenant,
    Reference,
    Integrity,
    Hash,
    State,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct SnapshotError {
    pub kind: SnapshotErrorKind,
    pub path: String,
}
impl SnapshotError {
    pub fn new(kind: SnapshotErrorKind, path: &str) -> Self {
        Self {
            kind,
            path: redact_text(path),
        }
    }
    pub fn code(&self) -> Option<&'static str> {
        None
    }
}
impl fmt::Display for SnapshotError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "invalid snapshot operation at {}: {:?}",
            self.path, self.kind
        )
    }
}
impl std::error::Error for SnapshotError {}
pub type SnapshotResult<T> = std::result::Result<T, SnapshotError>;

/// Inert, replaceable reference metadata, never an authorization capability.
#[derive(Clone, Eq, PartialEq)]
pub struct SnapshotRef {
    pub snapshot_id: String,
    pub tenant_id: String,
    pub classification: DataClassification,
    pub value_hash: String,
    pub expires_at: Option<String>,
}
impl fmt::Debug for SnapshotRef {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("SnapshotRef { .. }")
    }
}
impl SnapshotRef {
    pub fn to_data(&self) -> ValueData {
        data::object([
            ("snapshot_id", self.snapshot_id.as_str().into()),
            ("tenant_id", self.tenant_id.as_str().into()),
            ("classification", self.classification.as_str().into()),
            ("value_hash", self.value_hash.as_str().into()),
            ("expires_at", data::optional(&self.expires_at)),
        ])
    }
    pub fn audit_evidence(&self) -> AuditSnapshotEvidence {
        AuditSnapshotEvidence {
            snapshot_id: self.snapshot_id.clone(),
            value_hash: self.value_hash.clone(),
            classification: self.classification,
        }
    }
}
/// Encoded host models and typed NSL values are distinct: a root Money's Oracle
/// hash uses dataclass preprocessing, unlike an already encoded Money tag.
#[derive(Clone, Eq, PartialEq)]
pub enum SnapshotValue {
    Encoded(ValueData),
    Nsl(Value),
}
impl fmt::Debug for SnapshotValue {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("SnapshotValue { .. }")
    }
}
impl SnapshotValue {
    pub fn hash(&self, limits: JsonLimits) -> SnapshotResult<String> {
        match self {
            Self::Encoded(v) => value_hash(v, limits),
            Self::Nsl(v) => nsl_value_hash(v, limits),
        }
        .map_err(|e| {
            SnapshotError::new(
                SnapshotErrorKind::Hash,
                &format!("$.value{}", e.path.trim_start_matches('$')),
            )
        })
    }
    pub fn to_data(&self, limits: JsonLimits) -> SnapshotResult<ValueData> {
        self.hash(limits)?;
        Ok(match self {
            Self::Encoded(v) => v.clone(),
            Self::Nsl(v) => v
                .to_data(limits.max_bytes)
                .expect("validated bounded NSL value"),
        })
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum SnapshotOperation {
    Read,
    Delete,
}
impl SnapshotOperation {
    pub fn required_scope(self) -> &'static str {
        match self {
            Self::Read => "nsl:replay:read",
            Self::Delete => "nsl:snapshot:delete",
        }
    }
}
/// Trusted host security seam, not NSL input. Implementations must validate the
/// complete current principal with require_verified=true and the exact operation
/// scope, then return its actual tenant. Runtime implements it on its existing
/// ExecutionPrincipal so Audit never depends on Runtime or copies its rules.
pub trait SnapshotPrincipal: Send + Sync {
    fn authorize_snapshot(&self, operation: SnapshotOperation) -> SnapshotResult<&str>;
}
pub trait SnapshotStore: Send + Sync {
    fn put(
        &self,
        tenant_id: &str,
        value: &SnapshotValue,
        classification: DataClassification,
        retention_days: &Integer,
        hash_material: Option<&SnapshotValue>,
    ) -> SnapshotResult<SnapshotRef>;
    fn get(
        &self,
        reference: &SnapshotRef,
        principal: &dyn SnapshotPrincipal,
    ) -> SnapshotResult<SnapshotValue>;
    fn delete(
        &self,
        reference: &SnapshotRef,
        principal: &dyn SnapshotPrincipal,
    ) -> SnapshotResult<()>;
    fn purge_expired(&self) -> SnapshotResult<usize>;
}
struct StoredSnapshot {
    tenant_id: String,
    classification: DataClassification,
    value: SnapshotValue,
    reference_hash: String,
    integrity_hash: String,
    _retention_days: Integer,
    expires_at: SnapshotTime,
}
struct MemoryState {
    counter: Integer,
    items: BTreeMap<String, StoredSnapshot>,
}
/// DEVELOPMENT ONLY: plaintext memory, no encryption, durability, secure erasure
/// or production authorization to use it as a protected snapshot adapter.
/// ```compile_fail
/// fn inspect(store: &nsl_audit::DevelopmentInMemorySnapshotStore) { let _ = &store.state; }
/// ```
pub struct DevelopmentInMemorySnapshotStore {
    clock: Arc<dyn SnapshotClock>,
    limits: JsonLimits,
    state: Mutex<MemoryState>,
}
impl DevelopmentInMemorySnapshotStore {
    pub fn new(clock: Arc<dyn SnapshotClock>, limits: JsonLimits) -> Self {
        Self {
            clock,
            limits,
            state: Mutex::new(MemoryState {
                counter: 0.into(),
                items: BTreeMap::new(),
            }),
        }
    }
    fn state(&self) -> SnapshotResult<std::sync::MutexGuard<'_, MemoryState>> {
        self.state
            .lock()
            .map_err(|_| SnapshotError::new(SnapshotErrorKind::State, "$.store"))
    }
    fn tenant<'a>(
        &self,
        principal: &'a dyn SnapshotPrincipal,
        op: SnapshotOperation,
    ) -> SnapshotResult<&'a str> {
        let tenant = principal.authorize_snapshot(op)?;
        if blank(tenant) {
            return Err(SnapshotError::new(
                SnapshotErrorKind::Principal,
                "$.principal.tenant_id",
            ));
        }
        Ok(tenant)
    }
    fn validate_reference(
        reference: &SnapshotRef,
        item: &StoredSnapshot,
        tenant: &str,
    ) -> SnapshotResult<()> {
        if reference.tenant_id != tenant || item.tenant_id != tenant {
            return Err(SnapshotError::new(
                SnapshotErrorKind::CrossTenant,
                "$.reference.tenant_id",
            ));
        }
        if reference.classification != item.classification
            || reference.value_hash != item.reference_hash
            || reference.expires_at.as_deref() != Some(item.expires_at.to_string().as_str())
        {
            return Err(SnapshotError::new(
                SnapshotErrorKind::Reference,
                "$.reference",
            ));
        }
        Ok(())
    }
}
impl SnapshotStore for DevelopmentInMemorySnapshotStore {
    fn put(
        &self,
        tenant_id: &str,
        value: &SnapshotValue,
        classification: DataClassification,
        retention_days: &Integer,
        hash_material: Option<&SnapshotValue>,
    ) -> SnapshotResult<SnapshotRef> {
        if blank(tenant_id) {
            return Err(SnapshotError::new(SnapshotErrorKind::Tenant, "$.tenant_id"));
        }
        if !positive(retention_days) {
            return Err(SnapshotError::new(
                SnapshotErrorKind::Retention,
                "$.retention_days",
            ));
        }
        // Approved difference: all fallible preparation precedes ID allocation.
        // Python's optional hash_material uses None as the fallback sentinel.
        let material = hash_material
            .filter(|v| {
                !matches!(
                    v,
                    SnapshotValue::Encoded(ValueData::Null) | SnapshotValue::Nsl(Value::Null)
                )
            })
            .unwrap_or(value);
        let reference_hash = material.hash(self.limits)?;
        let now = self.clock.now()?;
        let expires_at = self.clock.expires_at(&now, retention_days)?;
        let integrity_hash = value.hash(self.limits)?;
        let value = value.clone();
        let stored = StoredSnapshot {
            tenant_id: tenant_id.into(),
            classification,
            value,
            reference_hash: reference_hash.clone(),
            integrity_hash,
            _retention_days: retention_days.clone(),
            expires_at: expires_at.clone(),
        };
        let mut state = self.state()?;
        let counter = increment(&state.counter);
        if counter.as_str().len() > MAX_JSON_INTEGER_DIGITS {
            return Err(SnapshotError::new(SnapshotErrorKind::State, "$.counter"));
        }
        let snapshot_id = format!("snapshot-{:0>6}", counter.as_str());
        let reference = SnapshotRef {
            snapshot_id: snapshot_id.clone(),
            tenant_id: tenant_id.into(),
            classification,
            value_hash: reference_hash,
            expires_at: Some(expires_at.to_string()),
        };
        state.items.insert(snapshot_id, stored);
        state.counter = counter;
        Ok(reference)
    }
    fn get(
        &self,
        reference: &SnapshotRef,
        principal: &dyn SnapshotPrincipal,
    ) -> SnapshotResult<SnapshotValue> {
        let tenant = self.tenant(principal, SnapshotOperation::Read)?;
        let state = self.state()?;
        let item = state.items.get(&reference.snapshot_id).ok_or_else(|| {
            SnapshotError::new(SnapshotErrorKind::NotFound, "$.reference.snapshot_id")
        })?;
        Self::validate_reference(reference, item, tenant)?;
        let expires = item.expires_at.clone();
        drop(state);
        let now = self.clock.now()?;
        let mut state = self.state()?;
        if now.absolute_microseconds() >= expires.absolute_microseconds() {
            state.items.remove(&reference.snapshot_id);
            return Err(SnapshotError::new(
                SnapshotErrorKind::Expired,
                "$.reference.snapshot_id",
            ));
        }
        let item = state.items.get(&reference.snapshot_id).ok_or_else(|| {
            SnapshotError::new(SnapshotErrorKind::NotFound, "$.reference.snapshot_id")
        })?;
        let value = item.value.clone();
        let integrity = &item.integrity_hash;
        if value.hash(self.limits)? != *integrity {
            return Err(SnapshotError::new(SnapshotErrorKind::Integrity, "$.value"));
        }
        Ok(value)
    }
    fn delete(
        &self,
        reference: &SnapshotRef,
        principal: &dyn SnapshotPrincipal,
    ) -> SnapshotResult<()> {
        let tenant = self.tenant(principal, SnapshotOperation::Delete)?;
        let mut state = self.state()?;
        let item = state.items.get(&reference.snapshot_id).ok_or_else(|| {
            SnapshotError::new(SnapshotErrorKind::NotFound, "$.reference.snapshot_id")
        })?;
        Self::validate_reference(reference, item, tenant)?;
        state.items.remove(&reference.snapshot_id);
        Ok(())
    }
    fn purge_expired(&self) -> SnapshotResult<usize> {
        let now = self.clock.now()?.absolute_microseconds();
        let mut state = self.state()?;
        let before = state.items.len();
        state
            .items
            .retain(|_, item| now < item.expires_at.absolute_microseconds());
        Ok(before - state.items.len())
    }
}
fn blank(s: &str) -> bool {
    s.chars()
        .all(|c| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c))
}

#[cfg(test)]
#[path = "../tests/internal/snapshot.rs"]
mod internal;

#[cfg(test)]
#[path = "../tests/internal/private_snapshot_race.rs"]
mod r13_s04_tests;
