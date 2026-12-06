use crate::{structured::*, wire::*};
use nsl_core::*;
use nsl_runtime::*;
use std::collections::{BTreeMap, BTreeSet};
pub const NEX_SKILL_EXECUTION_JOB_FORMAT: &str = "NEX-NSL-SKILL-EXECUTION-JOB";
pub const NEX_SKILL_EXECUTION_JOB_SCHEMA_VERSION: &str = "1.0";
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum InputSource {
    User,
    Context,
    Default,
}
impl InputSource {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::User => "USER",
            Self::Context => "CONTEXT",
            Self::Default => "DEFAULT",
        }
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct InputProvenance(BTreeMap<String, InputSource>);
impl InputProvenance {
    pub fn new(sources: BTreeMap<String, InputSource>) -> Result<Self> {
        for k in sources.keys() {
            let p = key_path("$.input_provenance", k);
            if k.is_empty() {
                return Err(err(IntegrationErrorKind::Provenance, &p));
            }
            credential_key(k, false, &p)?;
        }
        Ok(Self(sources))
    }
    pub fn from_data(v: &ValueData) -> Result<Self> {
        let mut sources = BTreeMap::new();
        for (k, v) in object(v, "$.input_provenance")? {
            let p = key_path("$.input_provenance", k);
            let s = match string(v, &p)? {
                "USER" => InputSource::User,
                "CONTEXT" => InputSource::Context,
                "DEFAULT" => InputSource::Default,
                _ => return Err(err(IntegrationErrorKind::Provenance, &p)),
            };
            sources.insert(k.clone(), s);
        }
        Self::new(sources)
    }
    pub fn sources(&self) -> &BTreeMap<String, InputSource> {
        &self.0
    }
    pub fn validate_inputs(&self, inputs: &StructuredInputs) -> Result<()> {
        if self.0.keys().ne(inputs.values().keys()) {
            return Err(err(IntegrationErrorKind::Provenance, "$.input_provenance"));
        }
        Ok(())
    }
    pub fn to_data(&self) -> ValueData {
        ValueData::Object(
            self.0
                .iter()
                .map(|(k, s)| (k.clone(), text(s.as_str())))
                .collect(),
        )
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct VerifiedPrincipalContext(ExecutionPrincipal);
fn principal_data(p: &ExecutionPrincipal) -> ValueData {
    obj([
        ("tenant_id", text(&p.tenant_id)),
        ("subject_id", text(&p.subject_id)),
        ("actor_type", text(&p.actor_type)),
        (
            "roles",
            ValueData::Array(p.roles.iter().map(|s| text(s)).collect()),
        ),
        (
            "scopes",
            ValueData::Array(p.scopes.iter().map(|s| text(s)).collect()),
        ),
        ("auth_context_ref", text(&p.auth_context_ref)),
        ("verification", text(p.verification.as_str())),
        ("on_behalf_of", opt(p.on_behalf_of.as_deref())),
    ])
}
fn string_set(v: &ValueData, p: &str) -> Result<BTreeSet<String>> {
    let ValueData::Array(a) = v else {
        return Err(err(IntegrationErrorKind::Schema, p));
    };
    let mut set = BTreeSet::new();
    for (i, v) in a.iter().enumerate() {
        let s = required(v, &format!("{p}[{i}]"))?;
        if !set.insert(s.to_owned()) {
            return Err(err(IntegrationErrorKind::Schema, p));
        }
    }
    Ok(set)
}
impl VerifiedPrincipalContext {
    pub fn new(principal: ExecutionPrincipal) -> Result<Self> {
        let data = principal_data(&principal);
        credentials(&data, "$.principal")?;
        principal
            .validate(true)
            .map_err(|_| err(IntegrationErrorKind::Identity, "$.principal"))?;
        Ok(Self(principal))
    }
    pub fn from_data(v: &ValueData) -> Result<Self> {
        let o = exact(
            v,
            "$.principal",
            &[
                "tenant_id",
                "subject_id",
                "actor_type",
                "roles",
                "scopes",
                "auth_context_ref",
                "verification",
                "on_behalf_of",
            ],
        )?;
        let verification = match string(&o["verification"], "$.principal.verification")? {
            "VERIFIED" => PrincipalVerification::Verified,
            "UNVERIFIED" => PrincipalVerification::Unverified,
            _ => {
                return Err(err(
                    IntegrationErrorKind::Identity,
                    "$.principal.verification",
                ));
            }
        };
        Self::new(ExecutionPrincipal {
            tenant_id: required(&o["tenant_id"], "$.principal.tenant_id")?.into(),
            subject_id: required(&o["subject_id"], "$.principal.subject_id")?.into(),
            actor_type: required(&o["actor_type"], "$.principal.actor_type")?.into(),
            roles: string_set(&o["roles"], "$.principal.roles")?,
            scopes: string_set(&o["scopes"], "$.principal.scopes")?,
            auth_context_ref: required(&o["auth_context_ref"], "$.principal.auth_context_ref")?
                .into(),
            verification,
            on_behalf_of: if o["on_behalf_of"] == ValueData::Null {
                None
            } else {
                Some(required(&o["on_behalf_of"], "$.principal.on_behalf_of")?.into())
            },
        })
    }
    pub fn principal(&self) -> &ExecutionPrincipal {
        &self.0
    }
    pub fn to_data(&self) -> ValueData {
        principal_data(&self.0)
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ExplicitDataHandlingPolicy(DataHandlingPolicy);
impl ExplicitDataHandlingPolicy {
    pub fn new(policy: DataHandlingPolicy) -> Self {
        Self(policy)
    }
    pub fn from_data(v: &ValueData) -> Result<Self> {
        let o = exact(
            v,
            "$.data_policy",
            &[
                "max_trace_classification",
                "snapshot_retention_days",
                "audit_retention_days",
            ],
        )?;
        let class = string(
            &o["max_trace_classification"],
            "$.data_policy.max_trace_classification",
        )?
        .parse()
        .map_err(|_| {
            err(
                IntegrationErrorKind::Policy,
                "$.data_policy.max_trace_classification",
            )
        })?;
        let n = |k| match &o[k] {
            ValueData::Number(n) => Ok(n.clone()),
            _ => Err(err(
                IntegrationErrorKind::Policy,
                &key_path("$.data_policy", k),
            )),
        };
        Ok(Self(
            DataHandlingPolicy::new(
                class,
                n("snapshot_retention_days")?,
                n("audit_retention_days")?,
            )
            .map_err(|_| err(IntegrationErrorKind::Policy, "$.data_policy"))?,
        ))
    }
    pub fn policy(&self) -> &DataHandlingPolicy {
        &self.0
    }
    pub fn to_data(&self) -> ValueData {
        obj([
            (
                "max_trace_classification",
                text(self.0.max_trace_classification().as_str()),
            ),
            (
                "snapshot_retention_days",
                ValueData::Number(self.0.snapshot_retention_days().clone()),
            ),
            (
                "audit_retention_days",
                ValueData::Number(self.0.audit_retention_days().clone()),
            ),
        ])
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct SkillExecutionJobSpec {
    pub execution_id: String,
    pub skill_id: String,
    pub skill_version: String,
    pub expected_semantic_hash: String,
    pub inputs: StructuredInputs,
    pub input_provenance: InputProvenance,
    pub runtime_context: StructuredRuntimeContext,
    pub principal: VerifiedPrincipalContext,
    pub data_policy: ExplicitDataHandlingPolicy,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct SkillExecutionJob {
    spec: SkillExecutionJobSpec,
    frame: Frame,
}
impl SkillExecutionJob {
    pub fn new(spec: SkillExecutionJobSpec, l: IntegrationLimits) -> Result<Self> {
        for (p, s) in [
            ("$.execution_id", &spec.execution_id),
            ("$.skill_id", &spec.skill_id),
            ("$.skill_version", &spec.skill_version),
        ] {
            identifier(s, p)?;
        }
        let h = &spec.expected_semantic_hash;
        if h.len() != 71
            || !h.starts_with("sha256:")
            || !h[7..]
                .bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        {
            return Err(err(
                IntegrationErrorKind::Identity,
                "$.expected_semantic_hash",
            ));
        }
        spec.input_provenance.validate_inputs(&spec.inputs)?;
        let data = obj([
            ("format", text(NEX_SKILL_EXECUTION_JOB_FORMAT)),
            (
                "schema_version",
                text(NEX_SKILL_EXECUTION_JOB_SCHEMA_VERSION),
            ),
            ("execution_id", text(&spec.execution_id)),
            ("skill_id", text(&spec.skill_id)),
            ("skill_version", text(&spec.skill_version)),
            ("expected_semantic_hash", text(h)),
            ("inputs", spec.inputs.to_data()),
            ("input_provenance", spec.input_provenance.to_data()),
            ("runtime_context", spec.runtime_context.to_data()),
            ("principal", spec.principal.to_data()),
            ("data_policy", spec.data_policy.to_data()),
        ]);
        let frame = Frame::new(data, l)?;
        Ok(Self { spec, frame })
    }
    pub fn from_data(v: &ValueData, l: IntegrationLimits) -> Result<Self> {
        bounded(v, l, "$")?;
        let o = exact(
            v,
            "$",
            &[
                "format",
                "schema_version",
                "execution_id",
                "skill_id",
                "skill_version",
                "expected_semantic_hash",
                "inputs",
                "input_provenance",
                "runtime_context",
                "principal",
                "data_policy",
            ],
        )?;
        expect(&o["format"], NEX_SKILL_EXECUTION_JOB_FORMAT, "$.format")?;
        expect(
            &o["schema_version"],
            NEX_SKILL_EXECUTION_JOB_SCHEMA_VERSION,
            "$.schema_version",
        )?;
        Self::new(
            SkillExecutionJobSpec {
                execution_id: string(&o["execution_id"], "$.execution_id")?.into(),
                skill_id: string(&o["skill_id"], "$.skill_id")?.into(),
                skill_version: string(&o["skill_version"], "$.skill_version")?.into(),
                expected_semantic_hash: string(
                    &o["expected_semantic_hash"],
                    "$.expected_semantic_hash",
                )?
                .into(),
                inputs: StructuredInputs::from_data(&o["inputs"], l)?,
                input_provenance: InputProvenance::from_data(&o["input_provenance"])?,
                runtime_context: StructuredRuntimeContext::from_data(&o["runtime_context"], l)?,
                principal: VerifiedPrincipalContext::from_data(&o["principal"])?,
                data_policy: ExplicitDataHandlingPolicy::from_data(&o["data_policy"])?,
            },
            l,
        )
    }
    pub fn from_bytes(bytes: &[u8], l: IntegrationLimits) -> Result<Self> {
        let v = parse(bytes, l)?;
        let job = Self::from_data(&v, l)?;
        job.frame.canonical(bytes)?;
        Ok(job)
    }
    pub fn spec(&self) -> &SkillExecutionJobSpec {
        &self.spec
    }
    pub fn to_data(&self) -> ValueData {
        self.frame.data()
    }
    pub fn to_bytes(&self) -> Vec<u8> {
        self.frame.bytes()
    }
    pub fn to_runtime_request(&self) -> Result<ExecutionRequest> {
        ExecutionRequest::new(
            self.spec.execution_id.clone(),
            self.spec.inputs.to_runtime(),
            self.spec.runtime_context.to_runtime(),
            ExecutionSecurityContext {
                principal: self.spec.principal.principal().clone(),
                data_policy: self.spec.data_policy.policy().clone(),
            },
            None,
        )
        .map_err(|_| err(IntegrationErrorKind::Identity, "$.execution_id"))
    }
}
