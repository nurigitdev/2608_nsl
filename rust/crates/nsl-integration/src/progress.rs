use crate::wire::*;
use nsl_core::*;
pub const NEX_PROGRESS_EVENT_FORMAT: &str = "NEX-NSL-EXECUTION-PROGRESS";
pub const NEX_PROGRESS_EVENT_SCHEMA_VERSION: &str = "1.0";
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ProgressState {
    Started,
    SkillResolved,
    Running,
    Completed,
    Failed,
}
impl ProgressState {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Started => "STARTED",
            Self::SkillResolved => "SKILL_RESOLVED",
            Self::Running => "RUNNING",
            Self::Completed => "COMPLETED",
            Self::Failed => "FAILED",
        }
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ProgressEventSpec {
    pub execution_id: String,
    pub sequence: Integer,
    pub state: ProgressState,
    pub skill_id: String,
    pub skill_version: String,
    pub runtime_status: Option<String>,
    pub error_code: Option<String>,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ProgressEvent {
    spec: ProgressEventSpec,
    frame: Frame,
}
impl ProgressEvent {
    pub fn new(s: ProgressEventSpec, l: IntegrationLimits) -> Result<Self> {
        for (p, v) in [
            ("$.execution_id", &s.execution_id),
            ("$.skill_id", &s.skill_id),
            ("$.skill_version", &s.skill_version),
        ] {
            identifier(v, p)?;
        }
        if !s
            .sequence
            .as_str()
            .parse::<usize>()
            .is_ok_and(|n| (1..=1_000_000).contains(&n))
        {
            return Err(err(IntegrationErrorKind::Value, "$.sequence"));
        }
        for (p, v) in [
            ("$.runtime_status", s.runtime_status.as_ref()),
            ("$.error_code", s.error_code.as_ref()),
        ] {
            if let Some(v) = v {
                identifier(v, p)?;
            }
        }
        if s.runtime_status.is_some()
            && !matches!(s.state, ProgressState::Completed | ProgressState::Failed)
        {
            return Err(err(IntegrationErrorKind::Value, "$.runtime_status"));
        }
        if s.error_code.is_some() && s.state != ProgressState::Failed {
            return Err(err(IntegrationErrorKind::Value, "$.error_code"));
        }
        let frame = Frame::new(
            obj([
                ("format", text(NEX_PROGRESS_EVENT_FORMAT)),
                ("schema_version", text(NEX_PROGRESS_EVENT_SCHEMA_VERSION)),
                ("execution_id", text(&s.execution_id)),
                ("sequence", ValueData::Number(s.sequence.clone())),
                ("state", text(s.state.as_str())),
                ("skill_id", text(&s.skill_id)),
                ("skill_version", text(&s.skill_version)),
                ("runtime_status", opt(s.runtime_status.as_deref())),
                ("error_code", opt(s.error_code.as_deref())),
            ]),
            l,
        )?;
        Ok(Self { spec: s, frame })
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
                "sequence",
                "state",
                "skill_id",
                "skill_version",
                "runtime_status",
                "error_code",
            ],
        )?;
        expect(&o["format"], NEX_PROGRESS_EVENT_FORMAT, "$.format")?;
        expect(
            &o["schema_version"],
            NEX_PROGRESS_EVENT_SCHEMA_VERSION,
            "$.schema_version",
        )?;
        let sequence = match &o["sequence"] {
            ValueData::Number(n) => n.clone(),
            _ => return Err(err(IntegrationErrorKind::Value, "$.sequence")),
        };
        let state = match string(&o["state"], "$.state")? {
            "STARTED" => ProgressState::Started,
            "SKILL_RESOLVED" => ProgressState::SkillResolved,
            "RUNNING" => ProgressState::Running,
            "COMPLETED" => ProgressState::Completed,
            "FAILED" => ProgressState::Failed,
            _ => return Err(err(IntegrationErrorKind::Value, "$.state")),
        };
        let optional = |k| {
            if o[k] == ValueData::Null {
                Ok(None)
            } else {
                Ok(Some(string(&o[k], &key_path("$", k))?.into()))
            }
        };
        Self::new(
            ProgressEventSpec {
                execution_id: string(&o["execution_id"], "$.execution_id")?.into(),
                sequence,
                state,
                skill_id: string(&o["skill_id"], "$.skill_id")?.into(),
                skill_version: string(&o["skill_version"], "$.skill_version")?.into(),
                runtime_status: optional("runtime_status")?,
                error_code: optional("error_code")?,
            },
            l,
        )
    }
    pub fn from_bytes(bytes: &[u8], l: IntegrationLimits) -> Result<Self> {
        let value = parse(bytes, l)?;
        let event = Self::from_data(&value, l)?;
        event.frame.canonical(bytes)?;
        Ok(event)
    }
    pub fn spec(&self) -> &ProgressEventSpec {
        &self.spec
    }
    pub fn to_data(&self) -> ValueData {
        self.frame.data()
    }
    pub fn to_bytes(&self) -> Vec<u8> {
        self.frame.bytes()
    }
}
