mod support;
mod write_support;
use nsl_audit::*;
use nsl_core::*;
use nsl_replay::*;
use nsl_runtime::*;
use nsl_write::*;
use std::sync::atomic::Ordering;
use support::*;
use write_support as w;
fn baseline() -> WriteReplayEvidenceSpec {
    w::spec(at(&w::seed(), "spec"))
}
fn reference() -> SnapshotRef {
    SnapshotRef {
        snapshot_id: "opaque".into(),
        tenant_id: "tenant-a".into(),
        classification: DataClassification::Confidential,
        value_hash: format!("sha256:{}", "1".repeat(64)),
        expires_at: None,
    }
}
#[test]
fn identity_hash_key_retention_and_protection_boundaries_are_typed_and_safe() {
    let valid = baseline().identity.metadata().clone();
    for field in [
        "tenant",
        "execution",
        "business",
        "node",
        "approval",
        "semantic",
        "payload",
        "intent",
        "key",
        "key-length",
        "credential",
    ] {
        let mut s = valid.clone();
        match field {
            "tenant" => s.tenant_id = "\u{1c}".into(),
            "execution" => s.execution_id.clear(),
            "business" => s.business_operation_id = " ".into(),
            "node" => s.node_id = "\u{a0}".into(),
            "approval" => s.approval_request_id.clear(),
            "semantic" => s.skill_semantic_hash = format!("sha256:{}", "A".repeat(64)),
            "payload" => s.payload_hash = "sha256:bad".into(),
            "intent" => s.write_intent_hash = format!("sha256:{}", "g".repeat(64)),
            "key" => s.idempotency_key = Some("wrong".into()),
            "key-length" => s.idempotency_key = Some(format!("idem:sha256:{}", "1".repeat(63))),
            "credential" => s.tenant_id = "Authorization: Bearer synthetic-private-token".into(),
            _ => unreachable!(),
        }
        let error = WriteReplayIdentity::new(s).unwrap_err();
        assert_eq!(error.kind, ReplayErrorKind::Identity);
        assert_eq!(error.code(), None);
        assert!(std::error::Error::source(&error).is_none());
        assert!(!error.to_string().contains("synthetic-private-token"));
    }
    let mut s = valid;
    s.idempotency_key = Some(format!("idem:sha256:{}", "Z".repeat(64)));
    assert!(WriteReplayIdentity::new(s).is_ok());
    let store = w::TestProtectedStore::new(0);
    for days in [-1, 0] {
        assert!(
            WriteReplayEvidenceComposer::new(
                &store,
                days.into(),
                DataClassification::Confidential,
                limits()
            )
            .is_err()
        );
    }
    for class in [DataClassification::Public, DataClassification::Internal] {
        assert_eq!(
            WriteReplayEvidenceComposer::new(&store, 1.into(), class, limits())
                .err()
                .unwrap()
                .kind,
            ReplayErrorKind::Protection
        );
    }
    assert_eq!(store.puts(), 0);
    assert!(!format!("{:?}", baseline()).contains("DRAFT-0060"));
    assert!(
        !format!("{:?}", WriteReplayValue::Approval(baseline().approval)).contains("manager-0060")
    );
}
#[test]
fn record_and_bundle_counts_hashes_sequence_identity_and_limits_are_immutable() {
    let s = baseline();
    let i = s.identity;
    let r = reference();
    for sequence in [(-1).into(), 0.into()] {
        assert!(
            WriteReplaySnapshotRecord::create(
                sequence,
                WriteReplayEvidenceKind::Approval,
                i.clone(),
                r.clone(),
                limits()
            )
            .is_err()
        );
    }
    let record = WriteReplaySnapshotRecord::create(
        1.into(),
        WriteReplayEvidenceKind::Approval,
        i.clone(),
        r.clone(),
        limits(),
    )
    .unwrap();
    assert_eq!(record.sequence(), &1.into());
    assert_eq!(record.identity(), &i);
    assert_eq!(
        WriteReplaySnapshotRecord::from_parts(
            1.into(),
            record.kind(),
            i.clone(),
            r.clone(),
            record.record_hash(),
            limits()
        )
        .unwrap(),
        record
    );
    assert!(
        WriteReplaySnapshotRecord::from_parts(
            1.into(),
            record.kind(),
            i.clone(),
            r.clone(),
            "sha256:bad",
            limits()
        )
        .is_err()
    );
    for key in ["tenant", "classification", "hash"] {
        let mut r = r.clone();
        match key {
            "tenant" => r.tenant_id = "other".into(),
            "classification" => r.classification = DataClassification::Internal,
            "hash" => r.value_hash = "SHA256:bad".into(),
            _ => unreachable!(),
        };
        assert!(
            WriteReplaySnapshotRecord::create(1.into(), record.kind(), i.clone(), r, limits())
                .is_err()
        );
    }
    let bundle =
        ProtectedWriteReplayBundle::create(i.clone(), vec![record.clone()], limits()).unwrap();
    assert_eq!(bundle.source_identity(), &i);
    assert_eq!(bundle.records().len(), 1);
    assert_eq!(
        ProtectedWriteReplayBundle::from_parts(
            WRITE_REPLAY_SCHEMA_VERSION,
            i.clone(),
            vec![record.clone()],
            bundle.manifest_hash(),
            limits()
        )
        .unwrap(),
        bundle
    );
    for (version, hash) in [("2.0", bundle.manifest_hash()), ("1.0", "wrong")] {
        assert!(
            ProtectedWriteReplayBundle::from_parts(
                version,
                i.clone(),
                vec![record.clone()],
                hash,
                limits()
            )
            .is_err()
        );
    }
    assert!(ProtectedWriteReplayBundle::create(i.clone(), vec![], limits()).is_err());
    assert!(
        ProtectedWriteReplayBundle::create(i.clone(), vec![record.clone(); 5], limits()).is_err()
    );
    let gap =
        WriteReplaySnapshotRecord::create(2.into(), record.kind(), i.clone(), r.clone(), limits())
            .unwrap();
    assert!(ProtectedWriteReplayBundle::create(i.clone(), vec![gap.clone()], limits()).is_err());
    assert!(
        ProtectedWriteReplayBundle::create(i.clone(), vec![record.clone(), gap], limits()).is_err()
    );
    let mut other = i.metadata().clone();
    other.execution_id = "other".into();
    let other = WriteReplayIdentity::new(other).unwrap();
    assert!(ProtectedWriteReplayBundle::create(other, vec![record.clone()], limits()).is_err());
    let mut data = bundle.to_data();
    if let ValueData::Object(o) = &mut data {
        o.insert("manifest_hash".into(), txt("modified"));
    }
    assert_ne!(data, bundle.to_data());
    let size = canonical_json(&record.to_data()).unwrap().len();
    for max in [0, 1, size - 1] {
        let l = ReplayLimits {
            json: JsonLimits {
                max_bytes: max,
                ..limits().json
            },
            ..limits()
        };
        assert!(ProtectedWriteReplayBundle::create(i.clone(), vec![record.clone()], l).is_err());
    }
    for l in [
        JsonLimits {
            max_bytes: 0,
            ..limits().json
        },
        JsonLimits {
            max_nodes: 1,
            ..limits().json
        },
        JsonLimits {
            max_depth: 0,
            ..limits().json
        },
    ] {
        assert!(
            WriteReplaySnapshotRecord::create(
                1.into(),
                record.kind(),
                i.clone(),
                r.clone(),
                ReplayLimits {
                    json: l,
                    ..limits()
                }
            )
            .is_err()
        );
    }
}
#[test]
fn every_verification_status_rejects_identity_or_reference_mismatch_before_save_and_session() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap();
    let row = w::seed();
    let request = w::call(at(&row, "call_request"));
    let live = w::LiveTripwire::default();
    for status in VerificationStatus::ALL {
        let mut spec = baseline();
        let mut v = spec
            .verification_outcome
            .as_ref()
            .unwrap()
            .metadata()
            .clone();
        v.status = *status;
        match status {
            VerificationStatus::NotRequested => {
                v.verification_tool_id = None;
                v.reason_code = None;
                v.evidence_ref = None;
                v.observed_at = None;
            }
            VerificationStatus::Verified => {}
            _ => v.reason_code = Some("SYNTHETIC_REASON".into()),
        }
        spec.verification_outcome = Some(VerificationResult::new(v.clone()).unwrap());
        let mut ready = ReplayWriteSession::new(&spec, limits()).unwrap();
        let d = rt.block_on(ready.execute_write(&request)).unwrap();
        assert_eq!(d.outcome().metadata().commit_state, CommitState::Committed);
        assert!(!d.side_effect_performed());
        assert!(!d.automatic_retry_allowed());
        assert!(!d.reconciliation_required());
        assert_eq!(ready.verification().unwrap().metadata().status, *status);
        ready.assert_complete().unwrap();
        for field in ["invocation_id", "tool_id", "business_reference"] {
            let mut bad = spec.clone();
            let mut bad_v = v.clone();
            let path = if field == "business_reference" {
                bad_v.business_reference = "DRAFT-OTHER".into();
                "$.verification_outcome.business_reference".to_string()
            } else {
                let mut i = bad_v.identity.metadata().clone();
                if field == "invocation_id" {
                    i.invocation_id = "other".into();
                } else {
                    i.tool_id = "OTHER.TOOL".into();
                }
                bad_v.identity = WriteOutcomeIdentity::new(i).unwrap();
                format!("$.verification_outcome.identity.{field}")
            };
            bad.verification_outcome = Some(VerificationResult::new(bad_v).unwrap());
            let store = w::TestProtectedStore::new(0);
            let composer = WriteReplayEvidenceComposer::new(
                &store,
                30.into(),
                DataClassification::Confidential,
                limits(),
            )
            .unwrap();
            assert_eq!(composer.compose(&bad).unwrap_err().path, path);
            assert_eq!(store.puts(), 0);
            assert!(ReplayWriteSession::new(&bad, limits()).is_err());
            let bundle = w::raw_bundle(&store, &bad);
            assert_eq!(
                WriteReplayEvidenceLoader::new(&store, limits())
                    .load(&bundle, &principal())
                    .unwrap_err()
                    .path,
                path
            );
        }
    }
    assert_eq!(live.0.load(Ordering::SeqCst), 0);
}
#[test]
fn current_principal_scope_tenant_integrity_and_dependency_failures_cannot_open_a_session() {
    let spec = baseline();
    let store = w::TestProtectedStore::new(0);
    let composer = WriteReplayEvidenceComposer::new(
        &store,
        30.into(),
        DataClassification::Confidential,
        limits(),
    )
    .unwrap();
    let bundle = composer.compose(&spec).unwrap();
    let loader = WriteReplayEvidenceLoader::new(&store, limits());
    for mutation in ["tenant", "scope", "unverified", "subject", "credential"] {
        let mut p = principal();
        match mutation {
            "tenant" => p.tenant_id = "other".into(),
            "scope" => {
                p.scopes.remove("nsl:replay:read");
            }
            "unverified" => p.verification = PrincipalVerification::Unverified,
            "subject" => p.subject_id.clear(),
            "credential" => {
                p.auth_context_ref = "Authorization: Bearer synthetic-private-token".into()
            }
            _ => unreachable!(),
        };
        assert!(ReplayWriteSession::open(&bundle, &loader, &p, limits()).is_err());
    }
    assert_eq!(store.gets(), 0);
    let first = bundle.records()[0].snapshot_ref();
    store.replace_value(
        &first.snapshot_id,
        WriteReplayValue::WriteRequest(spec.write_request.clone().unwrap()),
    );
    assert_eq!(
        loader.load(&bundle, &principal()).unwrap_err().path,
        "$.snapshot.kind"
    );
    let mut altered = spec.approval.metadata().clone();
    altered.approver_id = "other".into();
    store.replace_value(
        &first.snapshot_id,
        WriteReplayValue::Approval(ApprovalEvidence::new(altered).unwrap()),
    );
    assert_eq!(
        loader.load(&bundle, &principal()).unwrap_err().path,
        "$.snapshot.value_hash"
    );
    store.remove(&first.snapshot_id);
    assert_eq!(
        loader.load(&bundle, &principal()).unwrap_err().kind,
        ReplayErrorKind::Snapshot
    );
    for fail in 0..4 {
        let mut store = w::TestProtectedStore::new(0);
        store.fail_put = Some(fail);
        let composer = WriteReplayEvidenceComposer::new(
            &store,
            30.into(),
            DataClassification::Confidential,
            limits(),
        )
        .unwrap();
        assert!(composer.compose(&spec).is_err());
        assert_eq!(store.count(), fail);
        assert_eq!(store.puts(), fail + 1);
    }
    let mut store = w::TestProtectedStore::new(0);
    store.corrupt_ref = true;
    let composer = WriteReplayEvidenceComposer::new(
        &store,
        30.into(),
        DataClassification::Confidential,
        limits(),
    )
    .unwrap();
    assert_eq!(
        composer.compose(&spec).unwrap_err().path,
        "$.snapshot_ref.value_hash"
    );
    let mut store = w::TestProtectedStore::new(0);
    store.expired = true;
    let bundle = WriteReplayEvidenceComposer::new(
        &store,
        30.into(),
        DataClassification::Confidential,
        limits(),
    )
    .unwrap()
    .compose(&spec)
    .unwrap();
    assert!(
        ReplayWriteSession::open(
            &bundle,
            &WriteReplayEvidenceLoader::new(&store, limits()),
            &principal(),
            limits()
        )
        .is_err()
    );
}
#[test]
fn budget_failures_precede_saving_and_historical_approval_remains_observational() {
    let mut spec = baseline();
    let store = w::TestProtectedStore::new(0);
    for json in [
        JsonLimits {
            max_bytes: 0,
            ..limits().json
        },
        JsonLimits {
            max_depth: 0,
            ..limits().json
        },
        JsonLimits {
            max_nodes: 1,
            ..limits().json
        },
    ] {
        let l = ReplayLimits { json, ..limits() };
        assert!(
            WriteReplayEvidenceComposer::new(
                &store,
                30.into(),
                DataClassification::Confidential,
                l
            )
            .unwrap()
            .compose(&spec)
            .is_err()
        );
        assert!(RehydratedWriteReplayEvidence::new(&spec, l).is_err());
        assert_eq!(store.puts(), 0);
    }
    let mut a = spec.approval.metadata().clone();
    a.expires_at = Some("2026-10-20T09:00:00.000001+00:00".parse().unwrap());
    spec.approval = ApprovalEvidence::new(a).unwrap();
    // Retained historical evidence is not a new WRITE permission or resume proof.
    let bundle = WriteReplayEvidenceComposer::new(
        &store,
        30.into(),
        DataClassification::Restricted,
        limits(),
    )
    .unwrap()
    .compose(&spec)
    .unwrap();
    let e = WriteReplayEvidenceLoader::new(&store, limits())
        .load(&bundle, &principal())
        .unwrap();
    let controls = ReplayControlEvidenceProvider::new(&e);
    assert_eq!(controls.approval(), &spec.approval);
    assert_eq!(controls.verification(), spec.verification_outcome.as_ref());
    let mut rejected = spec.clone();
    let mut a = rejected.approval.metadata().clone();
    a.decision = ApprovalDecision::Rejected;
    rejected.approval = ApprovalEvidence::new(a).unwrap();
    rejected.write_request = None;
    rejected.commit_outcome = None;
    rejected.verification_outcome = None;
    let e = RehydratedWriteReplayEvidence::new(&rejected, limits()).unwrap();
    let controls = ReplayControlEvidenceProvider::new(&e);
    assert!(controls.verification().is_none());
    let mut exec = RecordedWriteReplayExecutor::new(&e).unwrap();
    assert_eq!(exec.call_count(), 0);
    exec.assert_consumed().unwrap();
    let row = w::seed();
    let request = w::call(at(&row, "call_request"));
    let rt = tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap();
    assert_eq!(
        rt.block_on(exec.execute(&request)).unwrap_err().kind,
        ReplayErrorKind::ExtraCall
    );
    assert_eq!(exec.call_count(), 0);
    assert_eq!(
        exec.assert_consumed().unwrap_err().kind,
        ReplayErrorKind::FailedClosed
    );
}

#[test]
fn rejected_partial_graphs_never_store_and_exchanges_bind_full_record_metadata() {
    let original = baseline();
    let store = w::TestProtectedStore::new(0);
    for target in ["commit", "verification"] {
        let mut bad = original.clone();
        let mut approval = bad.approval.metadata().clone();
        approval.decision = ApprovalDecision::Rejected;
        bad.approval = ApprovalEvidence::new(approval).unwrap();
        bad.write_request = None;
        if target == "commit" {
            bad.verification_outcome = None;
        } else {
            bad.commit_outcome = None;
        }
        let composer = WriteReplayEvidenceComposer::new(
            &store,
            30.into(),
            DataClassification::Confidential,
            limits(),
        )
        .unwrap();
        assert_eq!(
            composer.compose(&bad).unwrap_err().path,
            "$.approval.decision"
        );
        assert_eq!(store.puts(), 0);
    }
    let row = w::seed();
    let request = w::call(at(&row, "call_request"));
    let record = original.write_request.as_ref().unwrap();
    let outcome = original.commit_outcome.as_ref().unwrap();
    let exchange = RecordedWriteExchange::new(record.clone(), outcome.clone()).unwrap();
    assert_eq!(exchange.request(), record);
    assert_eq!(exchange.outcome(), outcome);
    assert!(exchange.matches(&request));
    let mut meta = request.metadata().clone();
    meta.contract_hash = format!("sha256:{}", "8".repeat(64));
    assert!(!exchange.matches(&WriteCallRequest::new(&meta, w::limits_write()).unwrap()));
    let mut meta = request.metadata().clone();
    let mut pre = meta.business_preconditions.metadata().clone();
    pre.evidence_id = "other-precondition".into();
    meta.business_preconditions = BusinessPreconditionEvidence::new(pre).unwrap();
    assert!(!exchange.matches(&WriteCallRequest::new(&meta, w::limits_write()).unwrap()));
}
