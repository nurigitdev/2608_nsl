use nsl_core::ExecutionStatus;
use nsl_integration::*;
use nsl_ir::SkillObject;
use nsl_package::VerifiedNspPackage;
use nsl_runtime::{ExecutionResult, RuntimeEngine, RuntimeTerminalError};
use std::{collections::BTreeMap, fmt, future::Future, pin::Pin, sync::Arc};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum WorkerBoundaryCode {
    InvalidDependency,
    InvalidJob,
    SkillResolutionFailed,
    SemanticIdentityMismatch,
    ProgressDeliveryFailed,
}
impl WorkerBoundaryCode {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::InvalidDependency => "INVALID_WORKER_DEPENDENCY",
            Self::InvalidJob => "INVALID_WORKER_JOB",
            Self::SkillResolutionFailed => "SKILL_RESOLUTION_FAILED",
            Self::SemanticIdentityMismatch => "SEMANTIC_IDENTITY_MISMATCH",
            Self::ProgressDeliveryFailed => "PROGRESS_DELIVERY_FAILED",
        }
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum WorkerEvidencePolicy {
    Optional,
    SnapshotRequired,
}
pub enum WorkerError {
    Boundary(WorkerBoundaryCode),
    Type(WorkerTypeError),
    Runtime(Box<RuntimeTerminalError>),
}
/// Only static paths can be constructed; never contains rejected data or a
/// backend chain. Identity/Wire errors have no diagnostic code.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct WorkerTypeError {
    path: &'static str,
}
impl WorkerError {
    fn typed(path: &'static str) -> Self {
        Self::Type(WorkerTypeError { path })
    }
    pub fn code(&self) -> Option<&'static str> {
        if let Self::Boundary(c) = self {
            Some(c.as_str())
        } else {
            None
        }
    }
    pub fn path(&self) -> &'static str {
        match self {
            Self::Type(e) => e.path,
            Self::Boundary(_) => "$.worker",
            Self::Runtime(_) => "$.runtime",
        }
    }
}
impl fmt::Debug for WorkerError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("WorkerError")
            .field("code", &self.code())
            .field("path", &self.path())
            .finish()
    }
}
impl fmt::Display for WorkerError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "worker rejected at {}", self.path())
    }
}
impl std::error::Error for WorkerError {}
pub type WorkerResult<T> = Result<T, WorkerError>;
#[derive(Clone)]
/// Immutable membership admitted by a verified NSP, not caller-created fields.
/// ```compile_fail
/// fn forge(s: &mut nsl_cli::ResolvedSkill) { s.package_hash = "other".into(); }
/// ```
pub struct ResolvedSkill {
    skill: Arc<SkillObject>,
    package_hash: String,
    signer_key_id: Option<String>,
}
impl ResolvedSkill {
    pub fn skill(&self) -> &SkillObject {
        &self.skill
    }
    pub fn package_hash(&self) -> &str {
        &self.package_hash
    }
    pub fn signer_key_id(&self) -> Option<&str> {
        self.signer_key_id.as_deref()
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum SkillResolutionError {
    InvalidSelector,
    UnknownSkill,
    DuplicateIdentity,
}
pub trait SkillResolver: Send + Sync {
    fn resolve(
        &self,
        skill_id: &str,
        skill_version: &str,
    ) -> Result<ResolvedSkill, SkillResolutionError>;
}
pub struct VerifiedPackageSkillResolver {
    skills: BTreeMap<(String, String), ResolvedSkill>,
}
impl VerifiedPackageSkillResolver {
    pub fn new(packages: &[VerifiedNspPackage]) -> Result<Self, SkillResolutionError> {
        let mut skills = BTreeMap::new();
        for p in packages {
            for member in p.skills() {
                let s = member.skill();
                if skills
                    .insert(
                        (s.skill_id.clone(), s.skill_version.clone()),
                        ResolvedSkill {
                            skill: Arc::new(s.clone()),
                            package_hash: p.package_hash().into(),
                            signer_key_id: p.signature().map(|s| s.key_id().into()),
                        },
                    )
                    .is_some()
                {
                    return Err(SkillResolutionError::DuplicateIdentity);
                }
            }
        }
        Ok(Self { skills })
    }
}
impl SkillResolver for VerifiedPackageSkillResolver {
    fn resolve(&self, id: &str, version: &str) -> Result<ResolvedSkill, SkillResolutionError> {
        // Reuse exactly the existing selector/credential rules.
        ProgressContext::new(
            "resolver".into(),
            "selector".into(),
            id.into(),
            version.into(),
        )
        .map_err(|_| SkillResolutionError::InvalidSelector)?;
        self.skills
            .get(&(id.into(), version.into()))
            .cloned()
            .ok_or(SkillResolutionError::UnknownSkill)
    }
}
pub type WorkerRuntimeFuture<'a> =
    Pin<Box<dyn Future<Output = WorkerResult<ExecutionResult>> + Send + 'a>>;
/// Host composition owns tool, audit and snapshot ports. Snapshot capability is
/// a trusted host configuration declaration, not proof of retained evidence.
pub trait WorkerRuntimePort: Send + Sync {
    fn snapshot_configured(&self) -> bool {
        false
    }
    fn execute<'a>(
        &'a self,
        skill: &'a ResolvedSkill,
        job: &'a SkillExecutionJob,
    ) -> WorkerRuntimeFuture<'a>;
}
/// Native engine adapter with its existing injected tools/authorization/limits.
/// It does not claim snapshot certification or fabricate WRITE services.
impl WorkerRuntimePort for RuntimeEngine<'_> {
    fn execute<'a>(
        &'a self,
        skill: &'a ResolvedSkill,
        job: &'a SkillExecutionJob,
    ) -> WorkerRuntimeFuture<'a> {
        Box::pin(async move {
            let request = job
                .to_runtime_request()
                .map_err(|_| WorkerError::Boundary(WorkerBoundaryCode::InvalidJob))?;
            RuntimeEngine::execute(self, skill.skill.clone(), request)
                .await
                .map_err(|e| WorkerError::Runtime(Box::new(e)))
        })
    }
}
pub struct SkillExecutionWorker<'a> {
    runtime: &'a dyn WorkerRuntimePort,
    resolver: &'a dyn SkillResolver,
    progress: &'a dyn ProgressSink,
    limits: IntegrationLimits,
}
impl<'a> SkillExecutionWorker<'a> {
    pub fn new(
        runtime: &'a dyn WorkerRuntimePort,
        resolver: &'a dyn SkillResolver,
        progress: &'a dyn ProgressSink,
        evidence: WorkerEvidencePolicy,
        limits: IntegrationLimits,
    ) -> WorkerResult<Self> {
        if evidence == WorkerEvidencePolicy::SnapshotRequired && !runtime.snapshot_configured() {
            return Err(WorkerError::Boundary(WorkerBoundaryCode::InvalidDependency));
        }
        Ok(Self {
            runtime,
            resolver,
            progress,
            limits,
        })
    }
    async fn publish(
        &self,
        job: &SkillExecutionJob,
        seq: i64,
        state: ProgressState,
        status: Option<String>,
        code: Option<String>,
    ) -> WorkerResult<()> {
        let s = job.spec();
        let e = ProgressEvent::new(
            ProgressEventSpec {
                execution_id: s.execution_id.clone(),
                sequence: seq.into(),
                state,
                skill_id: s.skill_id.clone(),
                skill_version: s.skill_version.clone(),
                runtime_status: status,
                error_code: code,
            },
            self.limits,
        )
        .map_err(|_| WorkerError::typed("$.progress"))?;
        self.progress
            .publish(&ProgressContext::from_job(job), &e)
            .await
            .map_err(|e| {
                if e.is_identity() {
                    WorkerError::typed(e.path())
                } else {
                    WorkerError::Boundary(WorkerBoundaryCode::ProgressDeliveryFailed)
                }
            })
    }
    /// ```compile_fail
    /// async fn raw(w: &nsl_cli::SkillExecutionWorker<'_>) { w.execute(&vec![]).await; }
    /// ```
    pub async fn execute(&self, job: &SkillExecutionJob) -> WorkerResult<RuntimeResultEnvelope> {
        self.publish(job, 1, ProgressState::Started, None, None)
            .await?;
        let resolved = match self
            .resolver
            .resolve(&job.spec().skill_id, &job.spec().skill_version)
        {
            Ok(s) => s,
            Err(_) => {
                self.publish(
                    job,
                    2,
                    ProgressState::Failed,
                    None,
                    Some(WorkerBoundaryCode::SkillResolutionFailed.as_str().into()),
                )
                .await?;
                return Err(WorkerError::Boundary(
                    WorkerBoundaryCode::SkillResolutionFailed,
                ));
            }
        };
        let s = resolved.skill();
        let j = job.spec();
        for (bad, path) in [
            (s.skill_id != j.skill_id, "$.resolved.skill_id"),
            (
                s.skill_version != j.skill_version,
                "$.resolved.skill_version",
            ),
            (
                s.semantic_hash.as_str() != j.expected_semantic_hash,
                "$.resolved.semantic_hash",
            ),
        ] {
            if bad {
                return Err(WorkerError::typed(path));
            }
        }
        self.publish(job, 2, ProgressState::SkillResolved, None, None)
            .await?;
        self.publish(job, 3, ProgressState::Running, None, None)
            .await?;
        let result = self.runtime.execute(&resolved, job).await?;
        for (bad, path) in [
            (
                result.execution_id != j.execution_id,
                "$.result.execution_id",
            ),
            (result.skill_id != j.skill_id, "$.result.skill_id"),
            (
                result.skill_version != j.skill_version,
                "$.result.skill_version",
            ),
            (
                result.semantic_hash != j.expected_semantic_hash,
                "$.result.semantic_hash",
            ),
        ] {
            if bad {
                return Err(WorkerError::typed(path));
            }
        }
        // Full credential/limit admission BEFORE a success or failure terminal.
        let envelope = RuntimeResultEnvelope::new(&result, self.limits)
            .map_err(|_| WorkerError::typed("$.result"))?;
        let completed = result.status == ExecutionStatus::Completed;
        self.publish(
            job,
            4,
            if completed {
                ProgressState::Completed
            } else {
                ProgressState::Failed
            },
            Some(result.status.as_str().into()),
            if completed {
                None
            } else {
                Some(
                    result
                        .error
                        .as_ref()
                        .map_or("RUNTIME_FAILED", |e| e.code.as_str())
                        .into(),
                )
            },
        )
        .await?;
        Ok(envelope)
    }
}
