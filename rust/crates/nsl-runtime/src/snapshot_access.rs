//! Bridge the current principal to the audit-owned store without a reverse edge.
use crate::ExecutionPrincipal;
use nsl_audit::{
    SnapshotError, SnapshotErrorKind, SnapshotOperation, SnapshotPrincipal, SnapshotResult,
};
impl SnapshotPrincipal for ExecutionPrincipal {
    fn authorize_snapshot(&self, operation: SnapshotOperation) -> SnapshotResult<&str> {
        self.validate(true)
            .map_err(|_| SnapshotError::new(SnapshotErrorKind::Principal, "$.principal"))?;
        if !self.scopes.contains(operation.required_scope()) {
            return Err(SnapshotError::new(
                SnapshotErrorKind::Scope,
                "$.principal.scopes",
            ));
        }
        Ok(&self.tenant_id)
    }
}
