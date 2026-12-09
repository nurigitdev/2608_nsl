use super::*;

#[test]
fn default_read_host_refuses_write_and_invalid_internal_skill_before_tools() {
    for (bytes, invalid_optional, expected) in [
        (
            include_bytes!("../../../../../compatibility/v0_2_1/nso/ir-1-1-canonical/expected.nso")
                .as_slice(),
            false,
            RunnerErrorKind::Unavailable,
        ),
        (
            include_bytes!("../../../../../compatibility/v0_2_1/nso/ir-1-0-canonical/expected.nso")
                .as_slice(),
            true,
            RunnerErrorKind::Runtime,
        ),
    ] {
        let mut skill = nsl_ir::NsoCodec::decode(bytes, package_limits().nso).unwrap();
        if invalid_optional {
            skill.outputs[0].type_info =
                nsl_core::TypeRef::new(nsl_core::TypeKind::Optional(Box::new(
                    nsl_core::TypeRef::new(nsl_core::TypeKind::Primitive("Int".into())).unwrap(),
                )))
                .unwrap();
        }
        let mut spec = SkillExecutionJob::from_bytes(
            include_bytes!("../fixtures/bridge/job.json"),
            runner_limits(),
        )
        .unwrap()
        .spec()
        .clone();
        spec.skill_id = skill.skill_id.clone();
        spec.skill_version = skill.skill_version.clone();
        spec.expected_semantic_hash = skill.semantic_hash.to_string();
        let job = SkillExecutionJob::new(spec, runner_limits()).unwrap();
        let catalog = ToolContractCatalog::new([]).unwrap();
        let host = DevelopmentMockHost {
            skills: BTreeMap::from([(
                (skill.skill_id.clone(), skill.skill_version.clone()),
                Arc::new(skill),
            )]),
            tools: MockToolExecutor::new(catalog.clone(), Default::default(), 100_000),
            catalog,
        };
        assert_eq!(host.execute(&job).unwrap_err(), RunnerError(expected));
        assert_eq!(host.mock_call_count(), 0.into());
    }
}
