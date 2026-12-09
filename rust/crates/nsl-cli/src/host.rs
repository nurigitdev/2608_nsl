use crate::{config::*, protocol::*};
use nsl_contract::ToolContractCatalog;
use nsl_core::ValueData;
use nsl_integration::{MAX_INTEGRATION_DOCUMENT_BYTES, SkillExecutionJob};
use nsl_ir::{NsoLimits, SkillObject};
use nsl_package::*;
use nsl_runtime::*;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};
pub const MAX_PROFILE_BYTES: usize = 1_048_576;
pub const MAX_PACKAGES: usize = 32;
pub trait AssetSource {
    fn read(&self, relative_path: &str, max_bytes: usize) -> Result<Vec<u8>>;
}
/// Immutable verified package registry plus deterministic READ-only ports.
/// No live WRITE/provider handle or permission flag can be injected by a Job.
pub struct DevelopmentMockHost {
    skills: BTreeMap<(String, String), Arc<SkillObject>>,
    catalog: ToolContractCatalog,
    tools: MockToolExecutor,
}
pub(crate) fn logical_path(p: &str) -> Result<()> {
    if p.is_empty()
        || p.len() > 1024
        || p.contains(['\\', ':'])
        || p.starts_with('/')
        || p.split('/').any(|c| c.is_empty() || c == "." || c == "..")
        || p.chars().any(char::is_control)
    {
        return Err(bad());
    }
    Ok(())
}
pub(crate) fn asset(source: &dyn AssetSource, v: &ValueData) -> Result<Vec<u8>> {
    let p = string(v)?;
    logical_path(p)?;
    let bytes = source.read(p, MAX_INTEGRATION_DOCUMENT_BYTES)?;
    if bytes.len() > MAX_INTEGRATION_DOCUMENT_BYTES {
        return Err(bad());
    }
    Ok(bytes)
}
pub(crate) fn package_limits() -> NspCodecLimits {
    let l = runner_limits();
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: MAX_INTEGRATION_DOCUMENT_BYTES,
            max_members: 128,
            max_member_bytes: MAX_INTEGRATION_DOCUMENT_BYTES,
            max_total_uncompressed_bytes: MAX_INTEGRATION_DOCUMENT_BYTES,
        },
        manifest: l.json,
        nso: NsoLimits {
            max_bytes: l.json.max_bytes,
            max_depth: l.json.max_depth,
            max_nodes: l.json.max_nodes,
        },
    }
}
impl DevelopmentMockHost {
    pub fn from_profile(bytes: &[u8], source: &dyn AssetSource) -> Result<Self> {
        let data = json(bytes, MAX_PROFILE_BYTES)?;
        let o = exact(
            &data,
            &[
                "format",
                "schema_version",
                "mode",
                "packages",
                "tool_contracts",
                "mock_fixture",
                "trust",
            ],
            &[],
        )?;
        tag(&data, "NEX-NSL-RUNNER-HOST")?;
        if string(&o["mode"])? != "DEVELOPMENT_MOCK" {
            return Err(bad());
        }
        let packages = array(&o["packages"])?;
        if packages.is_empty() || packages.len() > MAX_PACKAGES {
            return Err(bad());
        }
        let trust_data = json(&asset(source, &o["trust"])?, MAX_INTEGRATION_DOCUMENT_BYTES)?;
        let (allow, keys) = trust(&trust_data)?;
        let catalog = catalog(&json(
            &asset(source, &o["tool_contracts"])?,
            MAX_INTEGRATION_DOCUMENT_BYTES,
        )?)?;
        let handlers = fixtures(
            &json(
                &asset(source, &o["mock_fixture"])?,
                MAX_INTEGRATION_DOCUMENT_BYTES,
            )?,
            &catalog,
        )?;
        let mut seen = BTreeSet::new();
        let mut skills = BTreeMap::new();
        for path in packages {
            let name = string(path)?;
            if !seen.insert(name.to_owned()) {
                return Err(bad());
            }
            let raw = asset(source, path)?;
            let policy = NspVerificationPolicy::new(NspEnvironment::Development, allow)
                .map_err(|_| bad())?;
            let package = NspVerifier::new(policy, package_limits(), Some(&keys))
                .verify(&raw)
                .map_err(|_| bad())?;
            for member in package.skills() {
                let skill = member.skill();
                if skills
                    .insert(
                        (skill.skill_id.clone(), skill.skill_version.clone()),
                        Arc::new(skill.clone()),
                    )
                    .is_some()
                {
                    return Err(bad());
                }
            }
        }
        let tools =
            MockToolExecutor::new(catalog.clone(), handlers, runner_limits().max_decimal_bytes);
        Ok(Self {
            skills,
            catalog,
            tools,
        })
    }
    pub fn mock_call_count(&self) -> nsl_core::Integer {
        self.tools.call_count()
    }
}
impl JobHost for DevelopmentMockHost {
    fn execute(&self, job: &SkillExecutionJob) -> Result<ExecutionResult> {
        let spec = job.spec();
        let skill = self
            .skills
            .get(&(spec.skill_id.clone(), spec.skill_version.clone()))
            .ok_or(RunnerError(RunnerErrorKind::Resolution))?;
        if skill.semantic_hash.as_str() != spec.expected_semantic_hash {
            return Err(RunnerError(RunnerErrorKind::Identity));
        }
        // The wire deliberately supplies no business-operation identity, approval or
        // durable WRITE services. Never fabricate these from execution_id or config.
        if nsl_trust::contains_write(skill) {
            return Err(RunnerError(RunnerErrorKind::Unavailable));
        }
        let request = job
            .to_runtime_request()
            .map_err(|_| RunnerError(RunnerErrorKind::Job))?;
        let auth = StaticReadAuthorizer::default();
        let measurements = InMemoryToolMeasurementSink::default();
        let l = runner_limits();
        let options = RuntimeOptions {
            nso_limits: NsoLimits {
                max_bytes: l.json.max_bytes,
                max_depth: l.json.max_depth,
                max_nodes: l.json.max_nodes,
            },
            max_decimal_bytes: l.max_decimal_bytes,
            environment: RuntimeEnvironment::Development,
        };
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_time()
            .build()
            .map_err(|_| RunnerError(RunnerErrorKind::Runtime))?;
        runtime
            .block_on(
                RuntimeEngine::new(&self.catalog, &self.tools, &auth, &measurements, options)
                    .execute(skill.clone(), request),
            )
            .map_err(|_| RunnerError(RunnerErrorKind::Runtime))
    }
}

#[cfg(test)]
#[path = "../tests/internal/private_default_host.rs"]
mod r13_s04_tests;
