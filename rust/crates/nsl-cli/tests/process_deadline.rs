use nsl_cli::*;
use nsl_integration::*;
use std::{
    future::{Future, poll_fn},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, Ordering},
    },
    task::Poll,
    time::Duration,
};

#[derive(Default)]
struct Clock {
    now: Mutex<Duration>,
    fire: AtomicBool,
}
impl Clock {
    fn advance(&self, ms: u64) {
        *self.now.lock().unwrap() += Duration::from_millis(ms);
    }
}
impl ProcessClock for Clock {
    fn now(&self) -> Duration {
        *self.now.lock().unwrap()
    }
    fn wait_until(&self, at: Duration) -> ProcessFuture<'_, ()> {
        Box::pin(poll_fn(move |_| {
            if self.fire.swap(false, Ordering::SeqCst) {
                *self.now.lock().unwrap() = at;
                Poll::Ready(())
            } else {
                Poll::Pending
            }
        }))
    }
}
struct Port {
    clock: Arc<Clock>,
    phases: Vec<u64>,
    cleanup_ms: u64,
    hang: bool,
    cleanup_hang: bool,
    immediate: bool,
    error: Option<ProcessPortError>,
    frame: Option<Vec<u8>>,
    exit: Option<i32>,
    calls: usize,
    cleanups: usize,
    events: Vec<&'static str>,
    progress: CleanupProgress,
}
impl Port {
    fn new(clock: Arc<Clock>) -> Self {
        Self {
            clock,
            phases: vec![1, 1, 1],
            cleanup_ms: 1,
            hang: false,
            cleanup_hang: false,
            immediate: false,
            error: None,
            frame: Some(b"\0done".to_vec()),
            exit: Some(0),
            calls: 0,
            cleanups: 0,
            events: vec![],
            progress: CleanupProgress::default(),
        }
    }
}
impl IsolatedProcessPort for Port {
    fn exchange<'a>(
        &'a mut self,
        _: &'a [u8],
        _: IsolationLimits,
    ) -> ProcessFuture<'a, Result<ProcessObservation, ProcessPortError>> {
        self.calls += 1;
        self.progress.child_started = true;
        let mut phase = 0;
        Box::pin(poll_fn(move |cx| {
            if let Some(ms) = self.phases.get(phase) {
                self.clock.advance(*ms);
                self.events.push(["input", "output", "exit"][phase]);
                phase += 1;
                if !self.immediate {
                    cx.waker().wake_by_ref();
                    return Poll::Pending;
                }
            }
            if phase < self.phases.len() {
                cx.waker().wake_by_ref();
                return Poll::Pending;
            }
            if self.hang {
                self.clock.fire.store(true, Ordering::SeqCst);
                return Poll::Pending;
            }
            if let Some(e) = self.error {
                return Poll::Ready(Err(e));
            }
            self.progress.reaped = self.exit.is_some();
            self.progress.exit_code = self.exit;
            Poll::Ready(Ok(ProcessObservation {
                frame: self.frame.clone(),
                exit_code: self.exit,
            }))
        }))
    }
    fn cleanup(&mut self) -> ProcessFuture<'_, ()> {
        self.cleanups += 1;
        self.events.push("cleanup");
        Box::pin(poll_fn(move |_| {
            self.clock.advance(self.cleanup_ms);
            if self.cleanup_hang {
                self.clock.fire.store(true, Ordering::SeqCst);
                return Poll::Pending;
            }
            if !self.progress.reap_failed && !self.progress.reaped {
                self.progress.reaped = true;
                self.progress.exit_code = Some(-15);
            }
            Poll::Ready(())
        }))
    }
    fn cleanup_progress(&self) -> CleanupProgress {
        self.progress
    }
}
fn run<F: Future>(f: F) -> F::Output {
    tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap()
        .block_on(f)
}
fn limits() -> IsolationLimits {
    IsolationLimits::new(10, 5, 100).unwrap()
}

#[test]
fn one_deadline_covers_input_output_and_exit_at_exact_boundaries() {
    for phase in 0..3 {
        for total in [9, 10, 11] {
            let c = Arc::new(Clock::default());
            let mut p = Port::new(c.clone());
            p.phases = vec![0, 0, 0];
            p.phases[phase] = total;
            let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
            if total < 10 {
                assert_eq!(out.result.payload(), Some(&b"done"[..]));
            } else {
                assert_eq!(out.result.status(), IsolatedProcessStatus::TimedOut);
                assert!(out.result.payload().is_none());
            }
            assert_eq!(out.process.calls, 1);
            assert_eq!(out.process.cleanups, 1);
            assert!(out.cleanup.is_complete());
        }
    }
    let c = Arc::new(Clock::default());
    let mut p = Port::new(c.clone());
    p.phases = vec![3, 3, 4];
    let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
    assert_eq!(out.result.error_code(), Some("ISOLATED_RUNTIME_TIMEOUT"));
    assert_eq!(out.process.events, ["input", "output", "exit", "cleanup"]);
}
#[test]
fn ready_after_budget_and_pending_timer_both_discard_received_payload() {
    for hang in [false, true] {
        let c = Arc::new(Clock::default());
        let mut p = Port::new(c.clone());
        p.immediate = true;
        p.phases = vec![10];
        p.hang = hang;
        let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
        assert_eq!(out.result.status(), IsolatedProcessStatus::TimedOut);
        assert!(out.result.payload().is_none());
    }
    let c = Arc::new(Clock::default());
    let mut p = Port::new(c.clone());
    p.hang = true;
    let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
    assert_eq!(out.result.status(), IsolatedProcessStatus::TimedOut);
    assert_eq!(out.process.calls, 1);
}
#[test]
fn cleanup_failure_and_partial_progress_do_not_replace_primary_failure() {
    assert!(
        !ProcessCleanup {
            timed_out: false,
            progress: CleanupProgress {
                child_started: true,
                ..CleanupProgress::default()
            }
        }
        .is_complete()
    );
    for (termination_failed, reap_failed) in
        [(false, false), (true, false), (false, true), (true, true)]
    {
        for cleanup_hang in [false, true] {
            let c = Arc::new(Clock::default());
            let mut p = Port::new(c.clone());
            p.hang = true;
            p.cleanup_hang = cleanup_hang;
            p.progress.termination_failed = termination_failed;
            p.progress.reap_failed = reap_failed;
            let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
            assert_eq!(out.result.error_code(), Some("ISOLATED_RUNTIME_TIMEOUT"));
            assert!(out.result.payload().is_none());
            assert_eq!(out.cleanup.progress.termination_failed, termination_failed);
            assert_eq!(out.cleanup.progress.reap_failed, reap_failed);
            assert_eq!(out.cleanup.timed_out, cleanup_hang);
            assert_eq!(out.result.exit_code(), None);
            assert_eq!(
                out.cleanup.progress.exit_code,
                if !reap_failed && !cleanup_hang {
                    Some(-15)
                } else {
                    None
                }
            );
            assert_eq!(
                out.cleanup.is_complete(),
                !cleanup_hang && !termination_failed && !reap_failed
            );
        }
    }
    for ms in [4, 5, 6] {
        let c = Arc::new(Clock::default());
        let mut p = Port::new(c.clone());
        p.cleanup_ms = ms;
        let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
        assert_eq!(out.cleanup.timed_out, ms >= 5);
        assert_eq!(out.result.payload(), Some(&b"done"[..]));
    }
}
#[test]
fn errors_unknown_exit_and_oversize_never_expose_payload_or_retry() {
    for e in [ProcessPortError::Start, ProcessPortError::Transport] {
        let c = Arc::new(Clock::default());
        let mut p = Port::new(c.clone());
        p.error = Some(e);
        let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
        assert_eq!(
            out.result.failure(),
            Some(if e == ProcessPortError::Start {
                ProcessFailure::Start
            } else {
                ProcessFailure::Transport
            })
        );
        assert!(out.result.payload().is_none());
        assert_eq!(out.process.calls, 1);
        assert_eq!(out.process.cleanups, 1);
    }
    for (frame, exit, failure) in [
        (None, Some(0), ProcessFailure::Protocol),
        (Some(b"\0done".to_vec()), None, ProcessFailure::Protocol),
        (Some(b"\0done".to_vec()), Some(7), ProcessFailure::Crash),
        (Some(vec![0; 102]), Some(0), ProcessFailure::PayloadTooLarge),
        (Some(vec![1]), Some(0), ProcessFailure::Target),
    ] {
        let c = Arc::new(Clock::default());
        let mut p = Port::new(c.clone());
        p.frame = frame;
        p.exit = exit;
        let out = run(supervise_process(p, b"job", limits(), c.as_ref()));
        assert_eq!(out.result.failure(), Some(failure));
        assert!(out.result.payload().is_none());
    }
    for size in [0, 1, 99, 100, 101] {
        let c = Arc::new(Clock::default());
        let p = Port::new(c.clone());
        let out = run(supervise_process(
            p,
            &vec![b'x'; size],
            limits(),
            c.as_ref(),
        ));
        assert_eq!(out.process.calls, usize::from(size <= 100));
        assert_eq!(out.process.cleanups, usize::from(size <= 100));
        assert_eq!(
            out.result.failure(),
            if size <= 100 {
                None
            } else {
                Some(ProcessFailure::PayloadTooLarge)
            }
        );
    }
}
#[test]
fn native_monotonic_clock_drives_timeout_without_a_process_retry() {
    struct PendingPort;
    impl IsolatedProcessPort for PendingPort {
        fn exchange<'a>(
            &'a mut self,
            _: &'a [u8],
            _: IsolationLimits,
        ) -> ProcessFuture<'a, Result<ProcessObservation, ProcessPortError>> {
            Box::pin(std::future::pending())
        }
        fn cleanup(&mut self) -> ProcessFuture<'_, ()> {
            Box::pin(async {})
        }
        fn cleanup_progress(&self) -> CleanupProgress {
            CleanupProgress::default()
        }
    }
    let out = run(async {
        let clock = TokioProcessClock::default();
        supervise_process(
            PendingPort,
            b"job",
            IsolationLimits::new(2, 10, 10).unwrap(),
            &clock,
        )
        .await
    });
    assert_eq!(out.result.status(), IsolatedProcessStatus::TimedOut);
    assert!(out.cleanup.is_complete());
}
