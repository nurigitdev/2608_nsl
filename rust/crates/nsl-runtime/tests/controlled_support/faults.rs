use super::*;
impl Ports {
    pub(super) async fn fault(
        &self,
        c: &ValueData,
        r: &WriteCallRequest,
        cancellation: WriteCancellationSignal,
    ) -> Result<WriteExecutionOutcome, WriteProviderError> {
        self.event("provider");
        {
            let mut s = self.state.lock().unwrap();
            s.writes += 1;
            if g::yes(c, "mutate") {
                s.mutations += 1;
                s.events.push("possible-mutation".into());
            }
        }
        if get(c, "trigger") != "direct" {
            cancellation.cancelled().await;
            self.event("cancel-received");
            self.event("cleanup-started");
            let ValueData::Number(turns) = field(c, "cleanup_turns") else {
                panic!()
            };
            for _ in 0..turns.as_str().parse::<usize>().unwrap() {
                tokio::task::yield_now().await;
            }
            self.state.lock().unwrap().cleanups += 1;
            self.event("cleanup-completed");
        }
        let failure = |reason: &str, message: &str| WriteFailureSpec {
            identity: WriteOutcomeIdentity::from_request(r),
            reason_code: reason.into(),
            message: message.into(),
            provider_transaction_id: None,
            evidence_refs: vec![],
        };
        match get(c, "mode") {
            "committed" => Ok(WriteExecutionOutcome::Committed(
                i::result(field(&self.b, "committed")).unwrap(),
            )),
            "not-committed" => Ok(WriteExecutionOutcome::NotCommitted(
                WriteNotCommitted::new(failure(
                    "BUSINESS_REJECTED",
                    "provider confirmed no mutation",
                ))
                .unwrap(),
            )),
            "unknown-report" => Ok(WriteExecutionOutcome::Unknown(
                WriteCommitUnknown::new(failure(
                    "PROVIDER_STATUS_UNKNOWN",
                    "provider cannot determine mutation",
                ))
                .unwrap(),
            )),
            "timeout-error" => Err(WriteProviderError::Timeout),
            "connection-error" => Err(WriteProviderError::ConnectionLost),
            "cancelled-error" | "propagate" => Err(WriteProviderError::Cancelled),
            "exception-error" | "cleanup-error" => Err(WriteProviderError::Exception),
            "malformed" => Err(WriteProviderError::MalformedAcknowledgement),
            mode => panic!("unknown synthetic fault mode {mode}"),
        }
    }
}
