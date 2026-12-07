#[path = "wire_support/mod.rs"]
mod support;
use nsl_core::*;
use nsl_integration::*;
use support::*;
#[test]
fn original_frame_status_codes_payload_and_exit_metadata_match_frozen_oracle() {
    let mut count = 0;
    for line in include_str!("fixtures/process/oracle.jsonl").lines() {
        let row = json(line.as_bytes());
        match get(&row, "kind").as_str() {
            "frame" => {
                let frame = opt(&row, "frame_hex").map(|s| hex(&s));
                let code = if *at(&row, "exit_code") == ValueData::Null {
                    None
                } else {
                    Some(num(at(&row, "exit_code")).as_str().parse().unwrap())
                };
                let l =
                    IsolationLimits::new(100, 20, usize_n(at(&row, "max_payload_bytes"))).unwrap();
                let result = IsolatedProcessResult::from_frame(frame.as_deref(), code, l);
                let e = at(&row, "expected");
                assert_eq!(result.status().as_str(), get(e, "status"));
                assert_eq!(
                    result.payload(),
                    opt(e, "payload_hex").as_deref().map(hex).as_deref()
                );
                let expected_code = if *at(e, "exit_code") == ValueData::Null {
                    None
                } else {
                    Some(num(at(e, "exit_code")).as_str().parse().unwrap())
                };
                assert_eq!(result.exit_code(), expected_code);
                assert_eq!(result.error_code(), opt(e, "error_code").as_deref());
            }
            "config" => {
                let value = usize_n(at(&row, "value"));
                let result = if get(&row, "field") == "timeout_ms" {
                    IsolationLimits::new(value.try_into().unwrap(), 1, 1)
                } else {
                    IsolationLimits::new(1, 1, value)
                };
                assert_eq!(result.is_ok(), yes(at(&row, "expected_ok")));
            }
            "spawn" => {
                let e = at(&row, "expected");
                let result = match get(&row, "name").as_str() {
                    "spawn-completed" => IsolatedProcessResult::from_frame(
                        Some(b"\0abc"),
                        Some(0),
                        IsolationLimits::new(1, 1, 3).unwrap(),
                    ),
                    "spawn-target" => IsolatedProcessResult::from_frame(
                        Some(b"\x01"),
                        Some(0),
                        IsolationLimits::new(1, 1, 3).unwrap(),
                    ),
                    "spawn-crashed" => IsolatedProcessResult::from_frame(
                        None,
                        Some(23),
                        IsolationLimits::new(1, 1, 3).unwrap(),
                    ),
                    "spawn-timeout" => IsolatedProcessResult::timed_out(),
                    _ => IsolatedProcessResult::from_frame(
                        Some(b"\x02"),
                        Some(0),
                        IsolationLimits::new(1, 1, 3).unwrap(),
                    ),
                };
                assert_eq!(result.status().as_str(), get(e, "status"));
                assert_eq!(result.error_code(), opt(e, "error_code").as_deref());
                assert_eq!(
                    result.payload(),
                    opt(e, "payload_hex").as_deref().map(hex).as_deref()
                );
            }
            _ => panic!("unexpected case"),
        }
        count += 1;
    }
    assert_eq!(count, 56);
}
#[test]
fn process_inventory_preserves_original_timeout_finding_and_lock() {
    use sha2::{Digest, Sha256};
    let m = json(include_bytes!("fixtures/process/manifest.json"));
    for (name, bytes) in [
        (
            "oracle.jsonl",
            include_bytes!("fixtures/process/oracle.jsonl").as_slice(),
        ),
        (
            "generate_process.py",
            include_bytes!("fixtures/process/generate_process.py").as_slice(),
        ),
        (
            "probe_deadline.py",
            include_bytes!("fixtures/process/probe_deadline.py").as_slice(),
        ),
        (
            "deadline-observation-1.json",
            include_bytes!("fixtures/process/deadline-observation-1.json").as_slice(),
        ),
        (
            "deadline-observation-2.json",
            include_bytes!("fixtures/process/deadline-observation-2.json").as_slice(),
        ),
        (
            "python-oracle-lock.json",
            include_bytes!("../../../../rust-transition/baseline/python-oracle-lock.json")
                .as_slice(),
        ),
    ] {
        let h = Sha256::digest(bytes)
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect::<String>();
        assert_eq!(get(at(&m, "files"), name), h);
    }
    assert_eq!(
        get(&m, "oracle_commit"),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
}

#[test]
fn runtime_failure_result_is_a_completed_transport_without_retry_or_reclassification() {
    let mut native = base_result();
    native.status = ExecutionStatus::Failed;
    let bytes = RuntimeResultEnvelope::new(&native, limits())
        .unwrap()
        .to_bytes();
    let frame = [&b"\0"[..], bytes.as_slice()].concat();
    let observed = IsolatedProcessResult::from_frame(
        Some(&frame),
        Some(0),
        IsolationLimits::new(1, 1, MAX_INTEGRATION_DOCUMENT_BYTES).unwrap(),
    );
    assert_eq!(observed.status(), IsolatedProcessStatus::Completed);
    assert_eq!(observed.payload(), Some(bytes.as_slice()));
    assert_eq!(observed.error_code(), None);
}
