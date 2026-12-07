//! One owned, cooperative process session. The host adapter owns OS handles;
//! it must retain them when an exchange future is dropped, and never block poll
//! or Drop. This layer does not spawn a provider, retry a Job or infer commit.
use nsl_integration::{IsolatedProcessResult, IsolationLimits};
use std::{
    future::{Future, poll_fn},
    pin::Pin,
    task::Poll,
    time::Duration,
};

pub type ProcessFuture<'a, T> = Pin<Box<dyn Future<Output = T> + Send + 'a>>;
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ProcessPortError {
    Start,
    Transport,
}
/// Internal isolation frame plus confirmed direct-child exit. Both output EOF
/// and exit must be observed before this is returned. Read at most MAX+1 bytes
/// of payload plus the frame tag; drain/discard stderr with a bounded buffer.
pub struct ProcessObservation {
    pub frame: Option<Vec<u8>>,
    pub exit_code: Option<i32>,
}
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub struct CleanupProgress {
    pub child_started: bool,
    pub termination_failed: bool,
    pub reap_failed: bool,
    pub reaped: bool,
    pub exit_code: Option<i32>,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ProcessCleanup {
    pub timed_out: bool,
    pub progress: CleanupProgress,
}
impl ProcessCleanup {
    pub fn is_complete(self) -> bool {
        !self.timed_out
            && !self.progress.termination_failed
            && !self.progress.reap_failed
            && (!self.progress.child_started || self.progress.reaped)
    }
}
/// A fresh single-Job session. Exchange covers spawn, bounded input delivery,
/// bounded output collection and direct-child exit. Cancellation-safe dropping
/// of exchange must leave cleanup ownership in self. No unbounded join is allowed.
pub trait IsolatedProcessPort: Send {
    fn exchange<'a>(
        &'a mut self,
        payload: &'a [u8],
        limits: IsolationLimits,
    ) -> ProcessFuture<'a, Result<ProcessObservation, ProcessPortError>>;
    fn cleanup(&mut self) -> ProcessFuture<'_, ()>;
    /// Sticky partial cleanup errors must survive timeout of cleanup itself.
    fn cleanup_progress(&self) -> CleanupProgress;
}
/// Monotonic host time, injectable for exact deadline boundaries without sleeps.
pub trait ProcessClock: Sync {
    fn now(&self) -> Duration;
    fn wait_until(&self, deadline: Duration) -> ProcessFuture<'_, ()>;
}
pub struct TokioProcessClock {
    origin: tokio::time::Instant,
}
impl Default for TokioProcessClock {
    fn default() -> Self {
        Self {
            origin: tokio::time::Instant::now(),
        }
    }
}
impl ProcessClock for TokioProcessClock {
    fn now(&self) -> Duration {
        tokio::time::Instant::now().duration_since(self.origin)
    }
    fn wait_until(&self, deadline: Duration) -> ProcessFuture<'_, ()> {
        Box::pin(tokio::time::sleep_until(self.origin + deadline))
    }
}
async fn before_deadline<T>(
    mut future: ProcessFuture<'_, T>,
    clock: &dyn ProcessClock,
    deadline: Duration,
) -> Option<T> {
    let mut timer = clock.wait_until(deadline);
    poll_fn(|cx| {
        if clock.now() >= deadline {
            return Poll::Ready(None);
        }
        if let Poll::Ready(result) = future.as_mut().poll(cx) {
            // Cooperative work may cross the deadline during this poll.
            return Poll::Ready((clock.now() < deadline).then_some(result));
        }
        if timer.as_mut().poll(cx).is_ready() {
            Poll::Ready(None)
        } else {
            Poll::Pending
        }
    })
    .await
}
/// The process owner is returned even after cleanup failure/timeout, so a host
/// can supervise remaining resources. It is never discarded as successful cleanup.
pub struct SupervisedProcess<P> {
    pub result: IsolatedProcessResult,
    pub cleanup: ProcessCleanup,
    pub process: P,
}
pub async fn supervise_process<P: IsolatedProcessPort>(
    mut process: P,
    payload: &[u8],
    limits: IsolationLimits,
    clock: &dyn ProcessClock,
) -> SupervisedProcess<P> {
    if payload.len() > limits.max_payload_bytes() {
        return SupervisedProcess {
            result: IsolatedProcessResult::payload_too_large(),
            cleanup: ProcessCleanup {
                timed_out: false,
                progress: process.cleanup_progress(),
            },
            process,
        };
    }
    let deadline = clock
        .now()
        .saturating_add(Duration::from_millis(u64::from(limits.timeout_ms())));
    let result = match before_deadline(process.exchange(payload, limits), clock, deadline).await {
        None => IsolatedProcessResult::timed_out(),
        Some(Err(ProcessPortError::Start)) => IsolatedProcessResult::start_failed(),
        Some(Err(ProcessPortError::Transport)) => IsolatedProcessResult::transport_failed(),
        Some(Ok(o)) if o.exit_code.is_some() => {
            IsolatedProcessResult::from_frame(o.frame.as_deref(), o.exit_code, limits)
        }
        Some(Ok(_)) => IsolatedProcessResult::invalid_protocol(),
    };
    // Cleanup has its own explicit budget; it cannot replace the primary result.
    let cleanup_deadline = clock.now().saturating_add(Duration::from_millis(u64::from(
        limits.cleanup_timeout_ms(),
    )));
    let timed_out = before_deadline(process.cleanup(), clock, cleanup_deadline)
        .await
        .is_none();
    let cleanup = ProcessCleanup {
        timed_out,
        progress: process.cleanup_progress(),
    };
    SupervisedProcess {
        result,
        cleanup,
        process,
    }
}
