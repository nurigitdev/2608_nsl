//! In-memory synthetic durability/proof/provider ports, never live business I/O.
use super::*;
use std::sync::Mutex;
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct SmokeObservation {
    pub events: Vec<&'static str>,
    pub writes: usize,
    pub requested: usize,
    pub outcomes: usize,
}
#[derive(Default)]
struct State {
    observation: SmokeObservation,
    checkpoint: Option<ExecutionCheckpoint>,
    claimed: bool,
    consumed: bool,
}
pub(super) struct Ports {
    b: ValueData,
    state: Mutex<State>,
}
impl Ports {
    pub fn new(b: ValueData) -> Self {
        Self {
            b,
            state: Mutex::new(State::default()),
        }
    }
    pub fn observation(&self) -> SmokeObservation {
        self.state
            .lock()
            .expect("private smoke state")
            .observation
            .clone()
    }
    fn event(&self, e: &'static str) {
        self.state
            .lock()
            .expect("private smoke state")
            .observation
            .events
            .push(e);
    }
}
impl CheckpointPort for Ports {
    fn save<'a>(&'a self, c: &'a ExecutionCheckpoint) -> SuspensionPortFuture<'a> {
        Box::pin(async move {
            self.event("save");
            self.state.lock().expect("state").checkpoint = Some(c.clone());
            Ok(())
        })
    }
}
impl ApprovalPort for Ports {
    fn publish<'a>(&'a self, _: &'a ApprovalRequest) -> SuspensionPortFuture<'a> {
        Box::pin(async move {
            self.event("publish");
            Ok(())
        })
    }
}
impl ResumeCheckpointPort for Ports {
    fn claim<'a>(
        &'a self,
        _: &'a str,
        _: &'a Integer,
        _: &'a str,
    ) -> ResumeClaimFuture<'a, ExecutionCheckpoint> {
        Box::pin(async move {
            self.event("claim");
            let mut s = self.state.lock().expect("state");
            if s.consumed {
                return Err(ResumeClaimError::Consumed);
            }
            if s.claimed {
                return Err(ResumeClaimError::Live);
            }
            s.claimed = true;
            Ok(s.checkpoint.clone().expect("saved before claim"))
        })
    }
    fn release<'a>(&'a self, _: &'a str, _: &'a Integer, _: &'a str) -> ResumeClaimFuture<'a, ()> {
        Box::pin(async move {
            self.event("release");
            self.state.lock().expect("state").claimed = false;
            Ok(())
        })
    }
    fn consume<'a>(&'a self, _: &'a str, _: &'a Integer, _: &'a str) -> ResumeClaimFuture<'a, ()> {
        Box::pin(async move {
            self.event("consume");
            self.state.lock().expect("state").consumed = true;
            Ok(())
        })
    }
}
impl ApprovalEvidenceVerifier for Ports {
    fn verify(&self, e: &ApprovalEvidence) -> std::result::Result<bool, ApprovalVerifierError> {
        self.event("verify");
        Ok(e == &data::evidence(data::field(&self.b, "proof")))
    }
}
impl RuntimePolicyPort for Ports {
    fn authorize_write(
        &self,
        _: &WritePolicyRequest,
    ) -> std::result::Result<PolicyDecision, RuntimePolicyError> {
        self.event("policy");
        Ok(data::policy(data::field(&self.b, "policy")).expect("embedded policy"))
    }
}
impl IdempotencyEvidencePort for Ports {
    fn reserve<'a>(&'a self, r: &'a IdempotencyEvidenceRecord) -> IdempotencyEvidenceFuture<'a> {
        Box::pin(async move {
            self.event("reserve");
            Ok(
                IdempotencyReservation::new(IdempotencyDisposition::Created, r.clone(), None)
                    .expect("new reservation"),
            )
        })
    }
}
impl WriteEvidencePort for Ports {
    fn record_requested<'a>(&'a self, r: &'a WriteAttemptRecord) -> WriteEvidenceFuture<'a> {
        Box::pin(async move {
            self.event("requested");
            self.state.lock().expect("state").observation.requested += 1;
            Ok(WriteRequestedReceipt::new(WriteRequestedReceiptSpec {
                record_hash: r.record_hash().to_string(),
                durable_ref: "write-requested:0063".into(),
                persisted_at: r.metadata().requested_at,
                durable: true,
            })
            .expect("native record receipt"))
        })
    }
}
impl WriteExecutionPort for Ports {
    fn execute<'a>(
        &'a self,
        r: &'a WriteCallRequest,
        _: WriteCancellationSignal,
    ) -> WriteExecutionFuture<'a> {
        Box::pin(async move {
            self.event("provider");
            let mut s = self.state.lock().expect("state");
            s.observation.writes += 1;
            let result =
                data::result(data::field(&self.b, "committed")).expect("embedded provider result");
            if s.observation.requested != 1
                || s.observation.writes != 1
                || result.metadata().identity != WriteOutcomeIdentity::from_request(r)
            {
                return Err(WriteProviderError::Timeout);
            }
            Ok(WriteExecutionOutcome::Committed(result))
        })
    }
}
impl WriteOutcomeEvidencePort for Ports {
    fn record_outcome<'a>(&'a self, r: &'a WriteOutcomeRecord) -> WriteOutcomeEvidenceFuture<'a> {
        Box::pin(async move {
            self.event("outcome");
            self.state.lock().expect("state").observation.outcomes += 1;
            Ok(WriteOutcomeReceipt::new(WriteOutcomeReceiptSpec {
                record_hash: r.record_hash().to_string(),
                durable_ref: "write-outcome:0063".into(),
                persisted_at: r.metadata().recorded_at,
            })
            .expect("native outcome receipt"))
        })
    }
}
impl PostWriteVerificationPort for Ports {
    fn read<'a>(&'a self, r: &'a VerificationRequest) -> VerificationFuture<'a> {
        Box::pin(async move {
            self.event("verification");
            Ok(VerificationObservation::new(VerificationObservationSpec {
                request_hash: r.request_hash().expect("native verification").to_string(),
                business_reference: r.metadata().business_reference.clone(),
                matched: true,
                evidence_ref: "verification:0063".into(),
                observed_at: data::instant(&self.b, "observed_at"),
                reason_code: None,
            })
            .expect("bound observation"))
        })
    }
}

#[cfg(test)]
#[path = "../../tests/internal/private_smoke_ports.rs"]
mod r13_s04_tests;
