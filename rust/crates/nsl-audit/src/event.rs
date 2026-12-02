use crate::{data::*, *};

#[derive(Clone, Eq, PartialEq)]
pub struct AuditPrincipal {
    pub tenant_id: Option<String>,
    pub subject_id: Option<String>,
    pub auth_context_ref: Option<String>,
}
#[derive(Clone, Eq, PartialEq)]
pub struct AuditCorrelation {
    pub execution_id: String,
    pub skill_id: String,
    pub skill_version: String,
    pub semantic_hash: String,
    pub runtime_version: String,
    pub principal: AuditPrincipal,
}
impl Default for AuditCorrelation {
    fn default() -> Self {
        Self {
            execution_id: "unscoped".into(),
            skill_id: "unknown".into(),
            skill_version: "unknown".into(),
            semantic_hash: "unknown".into(),
            runtime_version: RUNTIME_VERSION.into(),
            principal: AuditPrincipal {
                tenant_id: None,
                subject_id: None,
                auth_context_ref: None,
            },
        }
    }
}
impl AuditCorrelation {
    pub(crate) fn validate(&self) -> Result<()> {
        for (key, value) in [
            ("execution_id", &self.execution_id),
            ("skill_id", &self.skill_id),
            ("skill_version", &self.skill_version),
            ("semantic_hash", &self.semantic_hash),
            ("runtime_version", &self.runtime_version),
        ] {
            check_metadata(value, &format!("$.{key}"))?;
        }
        for (key, value) in [
            ("tenant_id", &self.principal.tenant_id),
            ("subject_id", &self.principal.subject_id),
            ("auth_context_ref", &self.principal.auth_context_ref),
        ] {
            if let Some(value) = value {
                check_metadata(value, &format!("$.{key}"))?;
            }
        }
        Ok(())
    }
}
/// Encoded value model, as in Oracle create(). Use AuditRecorder for raw payload
/// protection. These correlation fields carry identity, never authorization.
#[derive(Clone, Eq, PartialEq)]
pub struct AuditEventFields {
    pub correlation: AuditCorrelation,
    pub sequence: Integer,
    pub event_type: String,
    pub retention_days: Integer,
    pub classification: DataClassification,
    pub payload: ValueData,
    pub previous_event_hash: Option<String>,
}
/// Immutable hash evidence; decoding verifies independently of a recorder.
/// ```compile_fail
/// fn alter(event: &mut nsl_audit::AuditEvent) { event.event_hash = String::new(); }
/// ```
#[derive(Clone, Eq, PartialEq)]
pub struct AuditEvent {
    fields: AuditEventFields,
    event_hash: String,
}
impl fmt::Debug for AuditEvent {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("AuditEvent")
            .field("sequence", &self.fields.sequence)
            .field("event_hash", &self.event_hash)
            .finish_non_exhaustive()
    }
}
impl AuditEventFields {
    fn hash_data(&self) -> ValueData {
        let c = &self.correlation;
        object([
            ("schema_version", AUDIT_SCHEMA_VERSION.into()),
            ("execution_id", c.execution_id.as_str().into()),
            ("sequence", ValueData::Number(self.sequence.clone())),
            ("event_type", self.event_type.as_str().into()),
            ("skill_id", c.skill_id.as_str().into()),
            ("skill_version", c.skill_version.as_str().into()),
            ("semantic_hash", c.semantic_hash.as_str().into()),
            ("runtime_version", c.runtime_version.as_str().into()),
            ("tenant_id", optional(&c.principal.tenant_id)),
            ("subject_id", optional(&c.principal.subject_id)),
            ("auth_context_ref", optional(&c.principal.auth_context_ref)),
            (
                "retention_days",
                ValueData::Number(self.retention_days.clone()),
            ),
            ("classification", self.classification.as_str().into()),
            ("payload", self.payload.clone()),
            ("previous_event_hash", optional(&self.previous_event_hash)),
        ])
    }
    fn validate(&self) -> Result<()> {
        self.correlation.validate()?;
        check_metadata(&self.event_type, "$.event_type")?;
        if let Some(h) = &self.previous_event_hash {
            check_metadata(h, "$.previous_event_hash")?;
        }
        if !positive(&self.retention_days) {
            return Err(error(AuditErrorKind::Retention, "$.retention_days"));
        }
        Ok(())
    }
}
impl AuditEvent {
    pub fn create(fields: AuditEventFields, limits: JsonLimits) -> Result<Self> {
        fields.validate()?;
        // Bound the payload before cloning it into the canonical event object.
        if !matches!(fields.payload, ValueData::Object(_)) {
            return Err(error(AuditErrorKind::Schema, "$.payload"));
        }
        checked_json(&fields.payload, limits)?;
        let event_hash = value_hash(&fields.hash_data(), limits)?;
        let event = Self { fields, event_hash };
        checked_json(&event.to_data(), limits)?;
        Ok(event)
    }
    pub fn fields(&self) -> &AuditEventFields {
        &self.fields
    }
    pub fn event_hash(&self) -> &str {
        &self.event_hash
    }
    pub fn hash_material(&self, limits: JsonLimits) -> Result<Vec<u8>> {
        checked_json(&self.fields.hash_data(), limits)
    }
    pub fn to_data(&self) -> ValueData {
        let ValueData::Object(mut o) = self.fields.hash_data() else {
            unreachable!()
        };
        o.insert("event_hash".into(), self.event_hash.as_str().into());
        ValueData::Object(o)
    }
    pub fn encode(&self, limits: JsonLimits) -> Result<Vec<u8>> {
        checked_json(&self.to_data(), limits)
    }
    pub fn verify(&self, limits: JsonLimits) -> Result<()> {
        self.fields.validate()?;
        if self.event_hash != value_hash(&self.fields.hash_data(), limits)? {
            return Err(error(AuditErrorKind::HashMismatch, "$.event_hash"));
        }
        Ok(())
    }
    pub fn decode(bytes: &[u8], limits: JsonLimits) -> Result<Self> {
        use nsl_core::{JsonDecodeError as J, JsonLimit as L, parse_json_with_limits};
        let data = parse_json_with_limits(bytes, limits).map_err(|e| match e {
            J::Limit(k) => error(
                match k {
                    L::Bytes => AuditErrorKind::Bytes,
                    L::Depth => AuditErrorKind::Depth,
                    L::Nodes => AuditErrorKind::Nodes,
                },
                "$",
            ),
            J::Json { path, reason, .. } => error(
                if reason == "JSON number tokens must be integers"
                    || reason == "integer token exceeds 4300 digits"
                {
                    AuditErrorKind::IntegerRequired
                } else {
                    AuditErrorKind::Schema
                },
                &path,
            ),
        })?;
        Self::from_data(&data, limits)
    }
    pub fn from_data(data: &ValueData, limits: JsonLimits) -> Result<Self> {
        checked_json(data, limits)?;
        let ValueData::Object(o) = data else {
            return Err(error(AuditErrorKind::Schema, "$"));
        };
        let expected = [
            "schema_version",
            "execution_id",
            "sequence",
            "event_type",
            "skill_id",
            "skill_version",
            "semantic_hash",
            "runtime_version",
            "tenant_id",
            "subject_id",
            "auth_context_ref",
            "retention_days",
            "classification",
            "payload",
            "previous_event_hash",
            "event_hash",
        ];
        if o.len() != expected.len() || expected.iter().any(|k| !o.contains_key(*k)) {
            return Err(error(AuditErrorKind::Schema, "$"));
        }
        let string = |key: &str| -> Result<String> {
            match &o[key] {
                ValueData::String(s) if !s.is_empty() => Ok(s.clone()),
                _ => Err(error(AuditErrorKind::Schema, &format!("$.{key}"))),
            }
        };
        if string("schema_version")? != AUDIT_SCHEMA_VERSION {
            return Err(error(AuditErrorKind::Schema, "$.schema_version"));
        }
        let optional = |key: &str| -> Result<Option<String>> {
            if matches!(o[key], ValueData::Null) {
                Ok(None)
            } else {
                string(key).map(Some)
            }
        };
        let ValueData::Number(sequence) = &o["sequence"] else {
            return Err(error(AuditErrorKind::Sequence, "$.sequence"));
        };
        if !positive(sequence) {
            return Err(error(AuditErrorKind::Sequence, "$.sequence"));
        }
        let ValueData::Number(retention) = &o["retention_days"] else {
            return Err(error(AuditErrorKind::Retention, "$.retention_days"));
        };
        let classification = string("classification")?
            .parse()
            .map_err(|_| error(AuditErrorKind::Schema, "$.classification"))?;
        if !matches!(o["payload"], ValueData::Object(_)) {
            return Err(error(AuditErrorKind::Schema, "$.payload"));
        }
        let hash = string("event_hash")?;
        check_metadata(&hash, "$.event_hash")?;
        let event = Self::create(
            AuditEventFields {
                correlation: AuditCorrelation {
                    execution_id: string("execution_id")?,
                    skill_id: string("skill_id")?,
                    skill_version: string("skill_version")?,
                    semantic_hash: string("semantic_hash")?,
                    runtime_version: string("runtime_version")?,
                    principal: AuditPrincipal {
                        tenant_id: optional("tenant_id")?,
                        subject_id: optional("subject_id")?,
                        auth_context_ref: optional("auth_context_ref")?,
                    },
                },
                sequence: sequence.clone(),
                event_type: string("event_type")?,
                retention_days: retention.clone(),
                classification,
                payload: o["payload"].clone(),
                previous_event_hash: optional("previous_event_hash")?,
            },
            limits,
        )?;
        if hash != event.event_hash {
            return Err(error(AuditErrorKind::HashMismatch, "$.event_hash"));
        }
        Ok(event)
    }
}

#[cfg(test)]
#[path = "../tests/internal/event.rs"]
mod internal;
