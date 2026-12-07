use nsl_core::JsonLimits;
use nsl_integration::{
    IntegrationLimits, MAX_INTEGRATION_DOCUMENT_BYTES, RuntimeResultEnvelope, SkillExecutionJob,
};
use nsl_runtime::ExecutionResult;
use std::{
    fmt,
    io::{Read, Write},
};
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum RunnerErrorKind {
    Usage,
    Configuration,
    Input,
    Job,
    Resolution,
    Identity,
    Unavailable,
    Runtime,
    Result,
    Output,
    Internal,
}
/// No untrusted value, filesystem path, OS/backend message or source chain.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct RunnerError(pub RunnerErrorKind);
impl fmt::Display for RunnerError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "nsl-rs-runner: {:?}", self.0)
    }
}
impl std::error::Error for RunnerError {}
pub(crate) type Result<T> = std::result::Result<T, RunnerError>;
pub fn runner_limits() -> IntegrationLimits {
    IntegrationLimits {
        json: JsonLimits {
            max_bytes: MAX_INTEGRATION_DOCUMENT_BYTES,
            max_depth: 128,
            max_nodes: 100_000,
        },
        max_decimal_bytes: MAX_INTEGRATION_DOCUMENT_BYTES,
    }
}
/// The host accepts already validated wire data. No provider is selected by Job.
pub trait JobHost {
    fn execute(&self, job: &SkillExecutionJob) -> Result<ExecutionResult>;
}
pub(crate) fn bounded_read(r: &mut dyn Read, max: usize, kind: RunnerErrorKind) -> Result<Vec<u8>> {
    let mut data = Vec::new();
    r.take((max as u64) + 1)
        .read_to_end(&mut data)
        .map_err(|_| RunnerError(kind))?;
    if data.len() > max {
        return Err(RunnerError(kind));
    }
    Ok(data)
}
/// Read once through EOF, execute once, validate completely, then publish once.
/// Validation/target failure writes zero output. An OS write failure can leave a
/// partial, already screened document; the future caller classifies that frame.
pub fn serve_one(r: &mut dyn Read, w: &mut dyn Write, host: &dyn JobHost) -> Result<()> {
    let bytes = bounded_read(r, MAX_INTEGRATION_DOCUMENT_BYTES, RunnerErrorKind::Input)?;
    let job = SkillExecutionJob::from_bytes(&bytes, runner_limits())
        .map_err(|_| RunnerError(RunnerErrorKind::Job))?;
    let result = host.execute(&job)?;
    let s = job.spec();
    if result.execution_id != s.execution_id
        || result.skill_id != s.skill_id
        || result.skill_version != s.skill_version
        || result.semantic_hash != s.expected_semantic_hash
    {
        return Err(RunnerError(RunnerErrorKind::Identity));
    }
    let bytes = RuntimeResultEnvelope::new(&result, runner_limits())
        .map_err(|_| RunnerError(RunnerErrorKind::Result))?
        .to_bytes();
    w.write_all(&bytes)
        .and_then(|()| w.flush())
        .map_err(|_| RunnerError(RunnerErrorKind::Output))
}
