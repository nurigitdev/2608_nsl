use super::*;
use nsl_core::CommitState;
use nsl_runtime::{ApprovalEvidence, ExecutionPrincipal};
use nsl_write::{VerificationResult, WriteAttemptRecord, WriteCallRequest, WriteOutcomeRecord};
use std::collections::BTreeSet;

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct RecordedWriteExchange {
    request: WriteAttemptRecord,
    outcome: WriteOutcomeRecord,
}
impl RecordedWriteExchange {
    pub fn new(request: WriteAttemptRecord, outcome: WriteOutcomeRecord) -> ReplayResult<Self> {
        request_outcome(&request, &outcome)?;
        Ok(Self { request, outcome })
    }
    pub fn request(&self) -> &WriteAttemptRecord {
        &self.request
    }
    pub fn outcome(&self) -> &WriteOutcomeRecord {
        &self.outcome
    }
    pub fn matches(&self, request: &WriteCallRequest) -> bool {
        WriteAttemptRecord::from_request(request, self.request.metadata().requested_at)
            == self.request
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ReplayWriteSource {
    Recorded,
    Mock,
}
impl ReplayWriteSource {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Recorded => "RECORDED",
            Self::Mock => "MOCK",
        }
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReplayWriteDecision {
    outcome: WriteOutcomeRecord,
    source: ReplayWriteSource,
}
impl ReplayWriteDecision {
    pub fn outcome(&self) -> &WriteOutcomeRecord {
        &self.outcome
    }
    pub fn source(&self) -> ReplayWriteSource {
        self.source
    }
    pub fn automatic_retry_allowed(&self) -> bool {
        false
    }
    pub fn side_effect_performed(&self) -> bool {
        false
    }
    pub fn reconciliation_required(&self) -> bool {
        self.outcome.metadata().commit_state == CommitState::UnknownCommitState
    }
}
struct StrictWriteReplay {
    exchanges: Vec<RecordedWriteExchange>,
    index: usize,
    failed: bool,
    source: ReplayWriteSource,
}
impl StrictWriteReplay {
    fn new(exchanges: Vec<RecordedWriteExchange>, source: ReplayWriteSource) -> ReplayResult<Self> {
        if exchanges.len() > MAX_REPLAY_WRITE_CALLS {
            return Err(error(ReplayErrorKind::Limit, "$.exchanges"));
        }
        let mut identities = BTreeSet::new();
        for exchange in &exchanges {
            let r = exchange.request.metadata();
            if !identities.insert((
                &r.execution_id,
                &r.business_operation_id,
                &r.invocation_id,
                &r.node_id,
            )) {
                return Err(error(ReplayErrorKind::Identity, "$.exchanges.identity"));
            }
        }
        Ok(Self {
            exchanges,
            index: 0,
            failed: false,
            source,
        })
    }
    async fn execute(&mut self, request: &WriteCallRequest) -> ReplayResult<ReplayWriteDecision> {
        if self.failed {
            return Err(error(ReplayErrorKind::FailedClosed, "$.exchanges"));
        }
        let Some(expected) = self.exchanges.get(self.index) else {
            self.failed = true;
            return Err(error(ReplayErrorKind::ExtraCall, "$.exchanges"));
        };
        if !expected.matches(request) {
            self.failed = true;
            return Err(error(ReplayErrorKind::Invocation, "$.exchanges"));
        }
        self.index += 1;
        Ok(ReplayWriteDecision {
            outcome: expected.outcome.clone(),
            source: self.source,
        })
    }
    fn assert_consumed(&self) -> ReplayResult<()> {
        if self.failed {
            return Err(error(ReplayErrorKind::FailedClosed, "$.exchanges"));
        }
        if self.index != self.exchanges.len() {
            return Err(error(ReplayErrorKind::Unconsumed, "$.exchanges"));
        }
        Ok(())
    }
}
/// Explicit test double, with no live WRITE delegate.
pub struct MockWriteExecutor(StrictWriteReplay);
impl MockWriteExecutor {
    pub fn new(exchanges: Vec<RecordedWriteExchange>) -> ReplayResult<Self> {
        Ok(Self(StrictWriteReplay::new(
            exchanges,
            ReplayWriteSource::Mock,
        )?))
    }
    pub async fn execute(
        &mut self,
        request: &WriteCallRequest,
    ) -> ReplayResult<ReplayWriteDecision> {
        self.0.execute(request).await
    }
    pub fn call_count(&self) -> usize {
        self.0.index
    }
    pub fn assert_consumed(&self) -> ReplayResult<()> {
        self.0.assert_consumed()
    }
}
pub struct RecordedWriteReplayExecutor(StrictWriteReplay);
impl RecordedWriteReplayExecutor {
    pub fn new(evidence: &RehydratedWriteReplayEvidence) -> ReplayResult<Self> {
        let s = evidence.metadata();
        let exchanges = match (&s.write_request, &s.commit_outcome) {
            (Some(r), Some(o)) => vec![RecordedWriteExchange::new(r.clone(), o.clone())?],
            (None, None) => vec![],
            _ => return Err(error(ReplayErrorKind::Binding, "$.exchange")),
        };
        Ok(Self(StrictWriteReplay::new(
            exchanges,
            ReplayWriteSource::Recorded,
        )?))
    }
    pub async fn execute(
        &mut self,
        request: &WriteCallRequest,
    ) -> ReplayResult<ReplayWriteDecision> {
        self.0.execute(request).await
    }
    pub fn call_count(&self) -> usize {
        self.0.index
    }
    pub fn assert_consumed(&self) -> ReplayResult<()> {
        self.0.assert_consumed()
    }
}
/// Immutable recorded controls; no current-approval authority or live verifier.
pub struct ReplayControlEvidenceProvider {
    approval: ApprovalEvidence,
    verification: Option<VerificationResult>,
}
impl ReplayControlEvidenceProvider {
    pub fn new(e: &RehydratedWriteReplayEvidence) -> Self {
        Self {
            approval: e.metadata().approval.clone(),
            verification: e.metadata().verification_outcome.clone(),
        }
    }
    pub fn approval(&self) -> &ApprovalEvidence {
        &self.approval
    }
    pub fn verification(&self) -> Option<&VerificationResult> {
        self.verification.as_ref()
    }
}
/// Recorded-only session. It cannot be used as a live WriteExecutionPort.
/// ```compile_fail
/// fn live(s: &nsl_replay::ReplayWriteSession) {
///     let _: &dyn nsl_write::WriteExecutionPort = s;
/// }
/// ```
pub struct ReplayWriteSession {
    controls: ReplayControlEvidenceProvider,
    writes: RecordedWriteReplayExecutor,
}
impl ReplayWriteSession {
    pub fn new(spec: &WriteReplayEvidenceSpec, limits: ReplayLimits) -> ReplayResult<Self> {
        let evidence = RehydratedWriteReplayEvidence::new(spec, limits)?;
        Ok(Self {
            controls: ReplayControlEvidenceProvider::new(&evidence),
            writes: RecordedWriteReplayExecutor::new(&evidence)?,
        })
    }
    pub fn open(
        bundle: &ProtectedWriteReplayBundle,
        loader: &WriteReplayEvidenceLoader<'_>,
        principal: &ExecutionPrincipal,
        limits: ReplayLimits,
    ) -> ReplayResult<Self> {
        let evidence = loader.load(bundle, principal)?;
        Self::new(evidence.metadata(), limits)
    }
    pub fn approval(&self) -> &ApprovalEvidence {
        self.controls.approval()
    }
    pub fn verification(&self) -> Option<&VerificationResult> {
        self.controls.verification()
    }
    pub async fn execute_write(
        &mut self,
        request: &WriteCallRequest,
    ) -> ReplayResult<ReplayWriteDecision> {
        self.writes.execute(request).await
    }
    pub fn write_call_count(&self) -> usize {
        self.writes.call_count()
    }
    pub fn assert_complete(&self) -> ReplayResult<()> {
        self.writes.assert_consumed()
    }
}
