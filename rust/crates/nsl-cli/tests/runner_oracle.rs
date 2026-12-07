mod support;
use nsl_cli::*;
use nsl_core::*;
use std::{
    io::Cursor,
    io::Write,
    process::{Command, Stdio},
};
use support::*;
#[test]
fn verified_host_and_single_job_result_bytes_match_frozen_runtime_both_languages() {
    let mut count = 0;
    for row in rows() {
        let profile = canonical_json(at(&row, "profile")).unwrap();
        let host = DevelopmentMockHost::from_profile(&profile, &Assets::from_row(&row)).unwrap();
        let job = unhex(text(at(&row, "job_hex")));
        let mut out = vec![];
        let outcome = serve_one(&mut Cursor::new(job), &mut out, &host);
        if *at(&row, "rust_error") != ValueData::Null {
            assert_eq!(
                format!("{:?}", outcome.unwrap_err().0),
                text(at(&row, "rust_error"))
            );
            if text(at(&row, "mode")) == "invalid-input" {
                assert_eq!(text(at(&row, "approved_difference")), "R6-S07-ADMISSION");
            }
            assert!(out.is_empty());
            assert_eq!(host.mock_call_count().as_str(), "0");
            count += 1;
            continue;
        }
        outcome.unwrap_or_else(|e| panic!("{}: {e:?}", text(at(&row, "name"))));
        assert_eq!(
            out,
            unhex(text(at(&row, "expected_result_hex"))),
            "{}",
            text(at(&row, "name"))
        );
        assert_eq!(
            host.mock_call_count().as_str().parse::<usize>().unwrap(),
            num(at(&row, "mock_calls"))
        );
        assert_eq!(num(at(&row, "live_write_calls")), 0);
        count += 1;
    }
    assert_eq!(count, 31);
}
#[test]
fn executable_publishes_only_one_canonical_result_and_safe_stderr() {
    let row = base();
    let dir = Directory::new();
    let profile = dir.seed(&row);
    let mut child = Command::new(env!("CARGO_BIN_EXE_nsl-rs-runner"))
        .arg("--host-profile")
        .arg(&profile)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(&unhex(text(at(&row, "job_hex"))))
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    assert!(out.stderr.is_empty());
    assert_eq!(out.stdout, unhex(text(at(&row, "expected_result_hex"))));
    for args in [
        vec![],
        vec!["--help"],
        vec!["--host-profile", "Bearer SYNTHETIC_TEST_ONLY"],
        vec!["--host-profile", "missing-profile.json"],
    ] {
        let out = Command::new(env!("CARGO_BIN_EXE_nsl-rs-runner"))
            .args(args)
            .env("RUST_BACKTRACE", "full")
            .output()
            .unwrap();
        assert!(!out.status.success());
        assert!(out.stdout.is_empty());
        let err = String::from_utf8(out.stderr).unwrap();
        assert!(err.starts_with("nsl-rs-runner: "));
        assert!(!err.contains("SYNTHETIC_TEST_ONLY"));
        assert!(!err.contains("missing-profile"));
        assert!(!err.contains("backtrace"));
    }
}
