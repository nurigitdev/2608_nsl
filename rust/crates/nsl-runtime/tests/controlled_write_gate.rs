mod controlled_support;
#[path = "../../nsl-write/tests/guard_support/mod.rs"]
mod guard_support;
#[path = "../../nsl-write/tests/invocation_support/mod.rs"]
mod invocation_support;
#[path = "../../nsl-write/tests/support/mod.rs"]
mod support;
mod trust_support;
use controlled_support as h;
use nsl_core::*;
use nsl_runtime::*;
use support::*;
fn number(n: usize) -> ValueData {
    ValueData::Number(n.to_string().parse().unwrap())
}
fn observation(e: &ControlledExecution<h::Clock>, p: &h::Ports) -> ValueData {
    let s = p.state.lock().unwrap();
    let start = s.events.iter().position(|s| s == "policy").unwrap();
    object([
        (
            "result",
            e.result()
                .map_or(ValueData::Null, |r| r.to_data(100_000).unwrap()),
        ),
        (
            "semantic",
            e.result()
                .map_or(ValueData::Null, |r| r.semantic_view(100_000).unwrap()),
        ),
        (
            "events",
            ValueData::Array(s.events[start..].iter().map(txt).collect()),
        ),
        ("writes", number(s.writes)),
        ("mutations", number(s.mutations)),
        ("cleanups", number(s.cleanups)),
        ("verification", number(s.verification)),
        ("requested", ValueData::Array(s.requested.clone())),
        ("outcomes", ValueData::Array(s.outcomes.clone())),
        (
            "journal",
            ValueData::Array(e.context().writes.entries.clone()),
        ),
        (
            "requested_hashes",
            ValueData::Array(
                e.persisted()
                    .map(|p| txt(p.invocation().requested_record().record_hash().to_string()))
                    .into_iter()
                    .collect(),
            ),
        ),
        (
            "outcome_hashes",
            ValueData::Array(
                e.persisted()
                    .map(|p| txt(p.entry().record().record_hash().to_string()))
                    .into_iter()
                    .collect(),
            ),
        ),
        (
            "automatic_retry_allowed",
            ValueData::Bool(e.automatic_retry_allowed()),
        ),
    ])
}
#[test]
fn r9_exit_compares_full_execution_faults_and_explicit_approved_differences() {
    h::flow::runtime().block_on(certify());
}
async fn certify() {
    tokio::time::pause();
    let mut count = 0;
    let mut differences = 0;
    let mut unknown = 0;
    let mut required = std::collections::BTreeSet::new();
    for line in include_str!("fixtures/controlled-write-gate-oracle.tsv")
        .lines()
        .skip(1)
    {
        let (name, bytes) = line.split_once('\t').unwrap();
        let oracle = parse(&decode(bytes));
        let config = field(&oracle, "config");
        let (execution, ports) = h::flow::run_fault("gate", Some(config)).await;
        let observed = observation(&execution, &ports);
        let disposition = get(config, "disposition");
        if disposition == "conflict" {
            assert_eq!(get(&oracle, "phase"), "idempotency");
            assert_eq!(get(&oracle, "error_type"), "IdempotencyConflictError");
        } else {
            assert_eq!(get(&oracle, "phase"), "result");
            assert_eq!(field(&oracle, "error_type"), &ValueData::Null);
            assert_eq!(field(&oracle, "error_code"), &ValueData::Null);
        }

        if matches!(disposition, "reused" | "pending") {
            required.insert("duplicate");
            assert_eq!(field(&oracle, "writes"), &number(1));
            assert_eq!(field(&observed, "writes"), &number(0));
            assert!(execution.result().is_none());
            let Some(ControlledExecutionError::ExistingReservation(r)) = execution.failure() else {
                panic!("{name}")
            };
            assert_eq!(
                r.business_result_ref(),
                if disposition == "reused" {
                    Some("result:original")
                } else {
                    None
                }
            );
            for k in [
                "requested",
                "outcomes",
                "journal",
                "requested_hashes",
                "outcome_hashes",
            ] {
                assert_eq!(field(&observed, k), &ValueData::Array(vec![]));
            }
            for k in ["mutations", "cleanups", "verification"] {
                assert_eq!(field(&observed, k), &number(0));
            }
            assert_eq!(
                field(&observed, "events"),
                &ValueData::Array(["policy", "reserve"].into_iter().map(txt).collect())
            );
            differences += 1;
        } else {
            if disposition == "conflict" {
                required.insert("conflict");
                assert!(
                    matches!(execution.failure(),Some(ControlledExecutionError::Idempotency(e)) if e.detail_code()==Some("IDEMPOTENCY_CONFLICT"))
                );
                assert_eq!(get(&oracle, "error_code"), "IDEMPOTENCY_CONFLICT");
            } else {
                assert!(
                    execution.failure().is_none(),
                    "{name}: {:?}",
                    execution.failure()
                );
            }
            let is_terminal_difference =
                matches!(get(config, "verification"), "failed" | "unknown");
            for key in [
                "result",
                "semantic",
                "events",
                "writes",
                "mutations",
                "cleanups",
                "verification",
                "requested",
                "outcomes",
                "journal",
                "requested_hashes",
                "outcome_hashes",
                "automatic_retry_allowed",
            ] {
                let mut expected = field(&oracle, key).clone();
                if is_terminal_difference && matches!(key, "result" | "semantic") {
                    let ValueData::Object(v) = &mut expected else {
                        panic!()
                    };
                    assert_eq!(get(field(&oracle, key), "status"), "COMPLETED");
                    v.insert("status".into(), txt("RECONCILIATION_REQUIRED"));
                    v.insert("completeness".into(), txt("PARTIAL"));
                }
                assert_eq!(field(&observed, key), &expected, "{name}: {key}");
            }
            if is_terminal_difference {
                differences += 1;
            }
        }
        assert!(!execution.automatic_retry_allowed());
        assert!(ports.state.lock().unwrap().writes <= 1);
        if let Some(p) = execution.persisted() {
            let commit = p.invocation().outcome().commit_state();
            match commit {
                CommitState::Committed => {
                    required.insert("committed");
                }
                CommitState::NotCommitted => {
                    required.insert("not-committed");
                }
                CommitState::UnknownCommitState => {
                    required.insert("unknown-commit");
                    unknown += 1;
                    assert_eq!(
                        execution.result().unwrap().status,
                        ExecutionStatus::ReconciliationRequired
                    );
                    assert!(execution.context().outputs.is_empty());
                }
            }
            if commit != CommitState::Committed {
                assert!(execution.verification().is_none());
            }
        }
        if let Some(v) = execution.verification() {
            required.insert(match v.metadata().status {
                VerificationStatus::Verified => "verification-verified",
                VerificationStatus::Failed => "verification-failed",
                VerificationStatus::Unknown => "verification-unknown",
                other => panic!("unexpected gate verification {other:?}"),
            });
        }
        count += 1;
    }
    assert_eq!(count, 83);
    assert_eq!(differences, 6);
    assert_eq!(unknown, 48);
    assert_eq!(
        required,
        std::collections::BTreeSet::from([
            "committed",
            "not-committed",
            "unknown-commit",
            "duplicate",
            "conflict",
            "verification-verified",
            "verification-failed",
            "verification-unknown"
        ])
    );
    println!(
        "R9-GATE PASS: {count} scenarios, 77 exact / {differences} approved exceptions; {unknown} UNKNOWN_COMMIT_STATE cases, zero automatic WRITE retries"
    );
}

#[test]
fn r9_inventory_binds_original_observations_pin_comparison_axes_and_prior_gates() {
    use sha2::{Digest, Sha256};
    let manifest = parse(include_bytes!(
        "fixtures/controlled-write-gate-manifest.json"
    ));
    assert_eq!(get(&manifest, "gate_id"), "R9-GATE");
    assert_eq!(
        get(&manifest, "oracle_commit"),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(
        get(&manifest, "oracle_lock_sha256"),
        hex(&Sha256::digest(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        )))
    );
    let files: [(&str, &[u8]); 17] = [
        (
            "rust/crates/nsl-write/tests/fixtures/write-invocation-models-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/write-invocation-models-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/write-invocation-invocation-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/write-invocation-invocation-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/write-faults-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/write-faults-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/write-outcomes-models-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/write-outcomes-models-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/write-outcomes-records-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/write-outcomes-records-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/write-outcomes-persistence-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/write-outcomes-persistence-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/verification-models-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/verification-models-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/verification-hashes-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/verification-hashes-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/verification-normal-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/verification-normal-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-write/tests/fixtures/verification-exceptions-oracle.tsv",
            include_bytes!("../../nsl-write/tests/fixtures/verification-exceptions-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-runtime/tests/fixtures/controlled-runtime-base.json",
            include_bytes!("fixtures/controlled-runtime-base.json"),
        ),
        (
            "rust/crates/nsl-runtime/tests/fixtures/controlled-runtime-oracle.tsv",
            include_bytes!("fixtures/controlled-runtime-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-runtime/tests/fixtures/controlled-runtime-manifest.json",
            include_bytes!("fixtures/controlled-runtime-manifest.json"),
        ),
        (
            "rust/crates/nsl-runtime/tests/fixtures/approval-gate-manifest.json",
            include_bytes!("fixtures/approval-gate-manifest.json"),
        ),
        (
            "rust/crates/nsl-runtime/tests/fixtures/controlled-write-gate-oracle.tsv",
            include_bytes!("fixtures/controlled-write-gate-oracle.tsv"),
        ),
        (
            "rust/crates/nsl-runtime/tests/fixtures/generate_controlled_write_gate.py",
            include_bytes!("fixtures/generate_controlled_write_gate.py"),
        ),
        (
            "rust/crates/nsl-integration/tests/fixtures/write-gate-manifest.json",
            include_bytes!("../../nsl-integration/tests/fixtures/write-gate-manifest.json"),
        ),
    ];
    assert_eq!(arr(field(&manifest, "fixtures")).len(), files.len());
    for ((path, bytes), entry) in files.into_iter().zip(arr(field(&manifest, "fixtures"))) {
        assert_eq!(get(entry, "path"), path);
        assert_eq!(get(entry, "sha256"), hex(&Sha256::digest(bytes)), "{path}");
        if path.ends_with(".tsv") {
            let lines = std::str::from_utf8(bytes)
                .unwrap()
                .lines()
                .collect::<Vec<_>>();
            assert_eq!(field(entry, "rows"), &number(lines.len() - 1));
            if !path.ends_with("controlled-runtime-oracle.tsv") {
                assert_eq!(
                    lines[0],
                    "# Python Oracle 28a949ec96581cbdc52c8133527b23bb5b72ee0a"
                );
            }
        }
    }
    for (key, expected) in [
        (
            "approved_difference_ids",
            vec![
                "R8-S01-SNAPSHOT-METADATA",
                "R8-S03-CURRENT-PRINCIPAL-SCOPE",
                "R8-S04-RESERVATION-DISPOSITION",
                "R8-S05-DECLARED-CONTRACT-BINDING",
                "R9-S04-ORIGINAL-CONTRACT",
                "R9-S04-OBSERVATION-FRESHNESS",
                "R9-S05-VERIFICATION-TERMINAL-STATUS",
            ],
        ),
        (
            "comparisons",
            vec![
                "result",
                "semantic",
                "events",
                "writes",
                "mutations",
                "cleanups",
                "verification",
                "requested",
                "outcomes",
                "journal",
                "requested_hashes",
                "outcome_hashes",
                "automatic_retry_allowed",
            ],
        ),
        (
            "required_cases",
            vec![
                "committed",
                "not-committed",
                "unknown-commit",
                "duplicate",
                "conflict",
                "verification-verified",
                "verification-failed",
                "verification-unknown",
            ],
        ),
    ] {
        assert_eq!(
            field(&manifest, key),
            &ValueData::Array(expected.into_iter().map(txt).collect())
        );
    }
    assert_eq!(field(&manifest, "cases"), &number(83));
    assert_eq!(field(&manifest, "exact_scenarios"), &number(77));
    assert_eq!(field(&manifest, "approved_exception_scenarios"), &number(6));
    assert_eq!(
        field(&manifest, "independent_archive_generations"),
        &number(2)
    );
    assert_eq!(
        field(&manifest, "identical_bytes_and_sha256"),
        &ValueData::Bool(true)
    );
}
