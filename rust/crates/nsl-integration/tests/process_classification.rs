use nsl_integration::*;

#[test]
fn frame_classification_and_failure_invariants_cover_each_boundary() {
    let l = IsolationLimits::new(100, 20, 3).unwrap();
    for (frame, expected) in [
        (&b"\0"[..], Some(&b""[..])),
        (&b"\0ab"[..], Some(&b"ab"[..])),
        (&b"\0abc"[..], Some(&b"abc"[..])),
        (&b"\0abcd"[..], None),
    ] {
        let r = IsolatedProcessResult::from_frame(Some(frame), Some(0), l);
        assert_eq!(r.payload(), expected);
        if expected.is_none() {
            assert_eq!(r.failure(), Some(ProcessFailure::PayloadTooLarge));
        }
    }
    for code in [None, Some(0), Some(-9), Some(23)] {
        for frame in [
            None,
            Some(&b""[..]),
            Some(&b"\x01"[..]),
            Some(&b"\x02"[..]),
            Some(&b"\0payload"[..]),
        ] {
            let r = IsolatedProcessResult::from_frame(frame, code, l);
            if code.is_some_and(|c| c != 0) {
                assert_eq!(r.status(), IsolatedProcessStatus::Crashed);
                assert_eq!(r.exit_code(), code);
            }
            assert!(r.payload().is_none());
            assert!(r.error_code().unwrap().starts_with("ISOLATED_RUNTIME_"));
        }
    }
    let r = IsolatedProcessResult::from_frame(
        Some(b"\0Bearer SYNTHETIC_TEST_ONLY"),
        Some(0),
        IsolationLimits::new(1, 1, 100).unwrap(),
    );
    assert!(!format!("{r:?}").contains("SYNTHETIC"));
    for e in [
        IsolatedProcessResult::timed_out(),
        IsolatedProcessResult::start_failed(),
        IsolatedProcessResult::transport_failed(),
        IsolatedProcessResult::payload_too_large(),
        IsolatedProcessResult::invalid_protocol(),
    ] {
        assert!(e.payload().is_none());
        assert!(e.error_code().is_some());
    }
}
#[test]
fn explicit_limits_reject_zero_and_one_over_maximum() {
    for n in [
        0,
        1,
        MAX_ISOLATED_TIMEOUT_MS - 1,
        MAX_ISOLATED_TIMEOUT_MS,
        MAX_ISOLATED_TIMEOUT_MS + 1,
    ] {
        let ok = n > 0 && n <= MAX_ISOLATED_TIMEOUT_MS;
        assert_eq!(IsolationLimits::new(n, 1, 1).is_ok(), ok);
        assert_eq!(IsolationLimits::new(1, n, 1).is_ok(), ok);
    }
    for n in [
        0,
        1,
        MAX_INTEGRATION_DOCUMENT_BYTES - 1,
        MAX_INTEGRATION_DOCUMENT_BYTES,
        MAX_INTEGRATION_DOCUMENT_BYTES + 1,
    ] {
        assert_eq!(
            IsolationLimits::new(1, 1, n).is_ok(),
            n > 0 && n <= MAX_INTEGRATION_DOCUMENT_BYTES
        );
    }
    let l = IsolationLimits::new(7, 9, 11).unwrap();
    assert_eq!(
        (
            l.timeout_ms(),
            l.cleanup_timeout_ms(),
            l.max_payload_bytes()
        ),
        (7, 9, 11)
    );
    let e = IsolationLimits::new(0, 1, 1).unwrap_err();
    assert!(e.to_string().contains("Timeout"));
}

#[test]
fn public_payload_ceiling_is_inclusive_and_detached() {
    let max = MAX_INTEGRATION_DOCUMENT_BYTES;
    let l = IsolationLimits::new(1, 1, max).unwrap();
    for size in [max - 1, max, max + 1] {
        let mut frame = vec![b'x'; size + 1];
        frame[0] = 0;
        let r = IsolatedProcessResult::from_frame(Some(&frame), Some(0), l);
        if size <= max {
            assert_eq!(r.payload().unwrap().len(), size);
            frame[1] = b'y';
            assert_eq!(r.payload().unwrap()[0], b'x');
        } else {
            assert_eq!(r.error_code(), Some("ISOLATED_RUNTIME_PAYLOAD_TOO_LARGE"));
            assert!(r.payload().is_none());
        }
    }
}
