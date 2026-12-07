use crate::{ProgressEvent, ProgressState, SkillExecutionJob, wire::*};
use nsl_core::ValueData;
use std::{collections::BTreeMap, fmt, future::Future, pin::Pin, sync::Mutex};

#[cfg(test)]
#[path = "../tests/internal/progress_sink.rs"]
mod internal;

/// Host-only routing context; never added to ProgressEvent wire schema 1.0.
#[derive(Clone)]
pub struct ProgressContext {
    tenant_id: String,
    execution_id: String,
    skill_id: String,
    skill_version: String,
}
impl ProgressContext {
    pub fn from_job(job: &SkillExecutionJob) -> Self {
        let s = job.spec();
        Self {
            tenant_id: s.principal.principal().tenant_id.clone(),
            execution_id: s.execution_id.clone(),
            skill_id: s.skill_id.clone(),
            skill_version: s.skill_version.clone(),
        }
    }
    pub fn new(
        tenant_id: String,
        execution_id: String,
        skill_id: String,
        skill_version: String,
    ) -> Result<Self> {
        if tenant_id.len() > crate::MAX_INTEGRATION_DOCUMENT_BYTES {
            return Err(err(IntegrationErrorKind::Bytes, "$.tenant_id"));
        }
        required(&ValueData::String(tenant_id.clone()), "$.tenant_id")?;
        credentials(&ValueData::String(tenant_id.clone()), "$.tenant_id")?;
        for (path, s) in [
            ("$.execution_id", &execution_id),
            ("$.skill_id", &skill_id),
            ("$.skill_version", &skill_version),
        ] {
            identifier(s, path)?;
        }
        Ok(Self {
            tenant_id,
            execution_id,
            skill_id,
            skill_version,
        })
    }
    pub fn tenant_id(&self) -> &str {
        &self.tenant_id
    }
    pub fn validate(&self, e: &ProgressEvent) -> std::result::Result<(), ProgressSinkError> {
        let s = e.spec();
        for (different, error) in [
            (
                s.execution_id != self.execution_id,
                ProgressSinkError::ExecutionIdentity,
            ),
            (
                s.skill_id != self.skill_id,
                ProgressSinkError::SkillIdentity,
            ),
            (
                s.skill_version != self.skill_version,
                ProgressSinkError::VersionIdentity,
            ),
        ] {
            if different {
                return Err(error);
            }
        }
        Ok(())
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ProgressSinkError {
    ExecutionIdentity,
    SkillIdentity,
    VersionIdentity,
    Sequence,
    Terminal,
    Capacity,
    Unavailable,
}
impl ProgressSinkError {
    pub fn is_identity(self) -> bool {
        matches!(
            self,
            Self::ExecutionIdentity | Self::SkillIdentity | Self::VersionIdentity
        )
    }
    pub fn path(self) -> &'static str {
        match self {
            Self::ExecutionIdentity => "$.progress.execution_id",
            Self::SkillIdentity => "$.progress.skill_id",
            Self::VersionIdentity => "$.progress.skill_version",
            Self::Sequence => "$.progress.sequence",
            Self::Terminal => "$.progress.state",
            Self::Capacity => "$.progress.capacity",
            Self::Unavailable => "$.progress_sink",
        }
    }
    pub fn code(self) -> Option<&'static str> {
        None
    }
}
impl fmt::Display for ProgressSinkError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "progress rejected at {}", self.path())
    }
}
impl std::error::Error for ProgressSinkError {}
pub type ProgressFuture<'a> =
    Pin<Box<dyn Future<Output = std::result::Result<(), ProgressSinkError>> + Send + 'a>>;
pub trait ProgressSink: Send + Sync {
    fn publish<'a>(
        &'a self,
        context: &'a ProgressContext,
        event: &'a ProgressEvent,
    ) -> ProgressFuture<'a>;
}
#[derive(Default)]
pub struct NullProgressSink;
impl ProgressSink for NullProgressSink {
    fn publish<'a>(&'a self, c: &'a ProgressContext, e: &'a ProgressEvent) -> ProgressFuture<'a> {
        Box::pin(async move { c.validate(e) })
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct ProgressSinkLimits {
    pub max_events: usize,
    pub max_streams: usize,
    pub max_bytes: usize,
}
struct Stored {
    tenant: String,
    event: ProgressEvent,
}
#[derive(Default)]
struct State {
    events: Vec<Stored>,
    tails: BTreeMap<(String, String), usize>,
    bytes: usize,
}
/// Bounded development storage, partitioned by explicit host tenant scope.
/// Identity, sequence, terminal and capacity checks commit atomically.
pub struct InMemoryProgressSink {
    limits: ProgressSinkLimits,
    state: Mutex<State>,
}
impl InMemoryProgressSink {
    pub fn new(limits: ProgressSinkLimits) -> Self {
        Self {
            limits,
            state: Mutex::new(State::default()),
        }
    }
    pub fn events(
        &self,
        tenant: &str,
    ) -> std::result::Result<Vec<ProgressEvent>, ProgressSinkError> {
        Ok(self
            .state
            .lock()
            .map_err(|_| ProgressSinkError::Unavailable)?
            .events
            .iter()
            .filter(|r| r.tenant == tenant)
            .map(|r| r.event.clone())
            .collect())
    }
    pub fn retained_bytes(&self) -> std::result::Result<usize, ProgressSinkError> {
        Ok(self
            .state
            .lock()
            .map_err(|_| ProgressSinkError::Unavailable)?
            .bytes)
    }
}
impl ProgressSink for InMemoryProgressSink {
    fn publish<'a>(&'a self, c: &'a ProgressContext, e: &'a ProgressEvent) -> ProgressFuture<'a> {
        Box::pin(async move {
            c.validate(e)?;
            let s = e.spec();
            let key = (c.tenant_id.clone(), s.execution_id.clone());
            let mut state = self
                .state
                .lock()
                .map_err(|_| ProgressSinkError::Unavailable)?;
            let previous = state.tails.get(&key).map(|i| &state.events[*i].event);
            if let Some(p) = previous {
                let p = p.spec();
                if s.skill_id != p.skill_id {
                    return Err(ProgressSinkError::SkillIdentity);
                }
                if s.skill_version != p.skill_version {
                    return Err(ProgressSinkError::VersionIdentity);
                }
                if matches!(p.state, ProgressState::Completed | ProgressState::Failed) {
                    return Err(ProgressSinkError::Terminal);
                }
                if s.sequence.as_str().parse::<usize>().ok()
                    != p.sequence
                        .as_str()
                        .parse::<usize>()
                        .ok()
                        .and_then(|n| n.checked_add(1))
                {
                    return Err(ProgressSinkError::Sequence);
                }
            } else if s.sequence.as_str() != "1" {
                return Err(ProgressSinkError::Sequence);
            }
            let bytes = e.to_bytes().len().saturating_add(c.tenant_id.len());
            if state.events.len() >= self.limits.max_events
                || (previous.is_none() && state.tails.len() >= self.limits.max_streams)
                || bytes > self.limits.max_bytes.saturating_sub(state.bytes)
            {
                return Err(ProgressSinkError::Capacity);
            }
            let index = state.events.len();
            state.events.push(Stored {
                tenant: c.tenant_id.clone(),
                event: e.clone(),
            });
            state.tails.insert(key, index);
            state.bytes += bytes;
            Ok(())
        })
    }
}
