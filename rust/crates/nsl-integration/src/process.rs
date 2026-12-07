//! Transport-independent isolation classification. Payloads are opaque trusted
//! target bytes, not a replacement for the Job/Result wire codec.
use crate::MAX_INTEGRATION_DOCUMENT_BYTES;
use std::fmt;

pub const MAX_ISOLATED_TIMEOUT_MS: u32 = 2_147_483_647;
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum IsolatedProcessStatus {
    Completed,
    TargetError,
    Crashed,
    TimedOut,
    ProtocolError,
}
impl IsolatedProcessStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Completed => "COMPLETED",
            Self::TargetError => "TARGET_ERROR",
            Self::Crashed => "CRASHED",
            Self::TimedOut => "TIMED_OUT",
            Self::ProtocolError => "PROTOCOL_ERROR",
        }
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ProcessFailure {
    Target,
    Crash,
    Timeout,
    Protocol,
    PayloadTooLarge,
    Start,
    Transport,
}
impl ProcessFailure {
    pub fn code(self) -> &'static str {
        match self {
            Self::Target => "ISOLATED_RUNTIME_TARGET_ERROR",
            Self::Crash => "ISOLATED_RUNTIME_CRASH",
            Self::Timeout => "ISOLATED_RUNTIME_TIMEOUT",
            Self::Protocol => "ISOLATED_RUNTIME_PROTOCOL_ERROR",
            Self::PayloadTooLarge => "ISOLATED_RUNTIME_PAYLOAD_TOO_LARGE",
            Self::Start => "ISOLATED_RUNTIME_START_ERROR",
            Self::Transport => "ISOLATED_RUNTIME_TRANSPORT_ERROR",
        }
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct IsolationLimits {
    timeout_ms: u32,
    cleanup_timeout_ms: u32,
    max_payload_bytes: usize,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum IsolationConfigurationError {
    Timeout,
    CleanupTimeout,
    PayloadLimit,
}
impl fmt::Display for IsolationConfigurationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "invalid process isolation configuration: {self:?}")
    }
}
impl std::error::Error for IsolationConfigurationError {}
impl IsolationLimits {
    pub fn new(
        timeout_ms: u32,
        cleanup_timeout_ms: u32,
        max_payload_bytes: usize,
    ) -> Result<Self, IsolationConfigurationError> {
        if timeout_ms == 0 || timeout_ms > MAX_ISOLATED_TIMEOUT_MS {
            return Err(IsolationConfigurationError::Timeout);
        }
        if cleanup_timeout_ms == 0 || cleanup_timeout_ms > MAX_ISOLATED_TIMEOUT_MS {
            return Err(IsolationConfigurationError::CleanupTimeout);
        }
        if max_payload_bytes == 0 || max_payload_bytes > MAX_INTEGRATION_DOCUMENT_BYTES {
            return Err(IsolationConfigurationError::PayloadLimit);
        }
        Ok(Self {
            timeout_ms,
            cleanup_timeout_ms,
            max_payload_bytes,
        })
    }
    pub fn timeout_ms(self) -> u32 {
        self.timeout_ms
    }
    pub fn cleanup_timeout_ms(self) -> u32 {
        self.cleanup_timeout_ms
    }
    pub fn max_payload_bytes(self) -> usize {
        self.max_payload_bytes
    }
}
/// Private invariant: every failure has no payload. Debug never prints target
/// bytes, stderr, input, OS messages or credentials.
/// ```compile_fail
/// fn forge(r: &mut nsl_integration::IsolatedProcessResult) { r.payload = Some(vec![]); }
/// ```
#[derive(Clone, Eq, PartialEq)]
pub struct IsolatedProcessResult {
    status: IsolatedProcessStatus,
    payload: Option<Vec<u8>>,
    exit_code: Option<i32>,
    failure: Option<ProcessFailure>,
}
impl fmt::Debug for IsolatedProcessResult {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("IsolatedProcessResult")
            .field("status", &self.status)
            .field("payload_bytes", &self.payload.as_ref().map(Vec::len))
            .field("exit_code", &self.exit_code)
            .field("failure", &self.failure)
            .finish()
    }
}
impl IsolatedProcessResult {
    pub fn status(&self) -> IsolatedProcessStatus {
        self.status
    }
    pub fn payload(&self) -> Option<&[u8]> {
        self.payload.as_deref()
    }
    pub fn exit_code(&self) -> Option<i32> {
        self.exit_code
    }
    pub fn failure(&self) -> Option<ProcessFailure> {
        self.failure
    }
    pub fn error_code(&self) -> Option<&'static str> {
        self.failure.map(ProcessFailure::code)
    }
    fn failed(failure: ProcessFailure, exit_code: Option<i32>) -> Self {
        let status = match failure {
            ProcessFailure::Target => IsolatedProcessStatus::TargetError,
            ProcessFailure::Crash => IsolatedProcessStatus::Crashed,
            ProcessFailure::Timeout => IsolatedProcessStatus::TimedOut,
            _ => IsolatedProcessStatus::ProtocolError,
        };
        Self {
            status,
            payload: None,
            exit_code,
            failure: Some(failure),
        }
    }
    pub fn timed_out() -> Self {
        Self::failed(ProcessFailure::Timeout, None)
    }
    pub fn payload_too_large() -> Self {
        Self::failed(ProcessFailure::PayloadTooLarge, None)
    }
    pub fn start_failed() -> Self {
        Self::failed(ProcessFailure::Start, None)
    }
    pub fn transport_failed() -> Self {
        Self::failed(ProcessFailure::Transport, None)
    }
    pub fn invalid_protocol() -> Self {
        Self::failed(ProcessFailure::Protocol, None)
    }
    /// Oracle frame tags are internal adapter frames, never nsl-rs-runner stdout.
    /// A nonzero child exit wins over any frame, as in the frozen Oracle.
    pub fn from_frame(
        frame: Option<&[u8]>,
        exit_code: Option<i32>,
        limits: IsolationLimits,
    ) -> Self {
        if exit_code.is_some_and(|c| c != 0) {
            return Self::failed(ProcessFailure::Crash, exit_code);
        }
        let Some(frame) = frame else {
            return Self::failed(ProcessFailure::Protocol, exit_code);
        };
        if frame.len() > limits.max_payload_bytes.saturating_add(1) {
            return Self::failed(ProcessFailure::PayloadTooLarge, exit_code);
        }
        if let Some(payload) = frame.strip_prefix(&[0]) {
            return Self {
                status: IsolatedProcessStatus::Completed,
                payload: Some(payload.to_vec()),
                exit_code: Some(0),
                failure: None,
            };
        }
        if frame == [1] {
            Self::failed(ProcessFailure::Target, Some(0))
        } else {
            Self::failed(ProcessFailure::Protocol, exit_code)
        }
    }
}
