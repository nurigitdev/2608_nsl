"""PYH-S18: trust expiry overflow fails closed without changing time policy."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

import pytest

from nsl.core import PreWriteEligibility
from nsl.ir import NsoCodec
from nsl.preflight import (
    MAX_TRUST_AGE_SECONDS, RuntimePreflightValidator, TrustPreflightError,
    TrustPreflightStatus,
)
from nsl.security import RuntimeEnvironment
from nsl.trust import TrustStatus, VerifiedSkillArtifact
from nsl.validation import WriteGuardDecision
from nsl.write_execution import TrustedWriteExecutionCoordinator, WriteExecutionCoordinator
import nsl.preflight as preflight
from tests import test_v0_2_production_write_trust as helpers

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-trust/tests/fixtures'
ROWS = [(name, json.loads(bytes.fromhex(encoded))) for name, encoded in
        (line.split('\t') for line in (FIXTURES/'preflight-oracle.tsv').read_text(encoding='utf-8').splitlines()[1:])]
output = StringIO()
with patch.object(sys, 'argv', [str(FIXTURES/'generate_preflight.py'), str(ROOT)]), patch.object(sys, 'path', list(sys.path)), redirect_stdout(output), redirect_stderr(StringIO()):
    runpy.run_path(str(FIXTURES/'generate_preflight.py'))
CURRENT = output.getvalue().encode().splitlines()
ORIGINAL = (FIXTURES/'preflight-oracle.tsv').read_bytes().splitlines()
MINIMUM = datetime.min.replace(tzinfo=UTC)
MAXIMUM = datetime.max.replace(tzinfo=UTC)
AGES = [1, 2, 59, 60, MAX_TRUST_AGE_SECONDS-1, MAX_TRUST_AGE_SECONDS]
SKILLS = {'write': helpers._write_skill(), 'read': helpers._read_skill()}
BASE_TRUST = helpers._artifact().trust
OVERFLOW_REASON = 'TRUST_EVIDENCE_EXPIRY_OVERFLOW'
OVERFLOW_MESSAGE = 'trust evidence expiry is outside the supported UTC range at $.trust.verified_at'


def artifact_at(at, kind='write'):
    skill = SKILLS[kind]
    return VerifiedSkillArtifact(skill, 'sha256:' + sha256(NsoCodec.encode(skill)).hexdigest(), replace(BASE_TRUST, verified_at=at))


def validate(artifact, age, now):
    return RuntimePreflightValidator().validate(artifact, helpers._profile(artifact, max_trust_age_seconds=age), now=now)


@pytest.mark.parametrize('index', range(83))
def test_fixed_preflight_oracle_preserves_82_cases_and_one_explicit_overflow_mapping(index):
    name, old = ROWS[index]
    actual_name, encoded = CURRENT[index+1].decode().split('\t')
    assert len(CURRENT) == 84 and actual_name == name
    if old['approved_difference'] is None:
        assert CURRENT[index+1] == ORIGINAL[index+1]
        return
    current = json.loads(bytes.fromhex(encoded))
    assert name == 'approved-expiry-overflow' and old['approved_difference'] == 'expiry-overflow'
    assert old['expected'] == ['error', 'validate', 'OverflowError']
    assert current['expected'] == ['blocked', OVERFLOW_REASON, OVERFLOW_MESSAGE]
    # The unchanged generator marks only a raw OverflowError as an approved difference.
    assert current['approved_difference'] is None
    assert {k:v for k,v in old.items() if k not in ['expected','approved_difference']} == {k:v for k,v in current.items() if k not in ['expected','approved_difference']}


@pytest.mark.parametrize('age', AGES)
@pytest.mark.parametrize('kind', ['write', 'read'])
@pytest.mark.parametrize('offset', [-1, 0, 1])
def test_verified_at_boundary_around_last_representable_expiry(age, kind, offset):
    at = MAXIMUM - timedelta(seconds=age) + timedelta(microseconds=offset)
    artifact = artifact_at(at, kind)
    before = (repr(artifact), NsoCodec.encode(artifact.skill))
    if offset == 1:
        with pytest.raises(TrustPreflightError) as caught:
            validate(artifact, age, at)
        assert caught.value.reason_code == OVERFLOW_REASON
        assert str(caught.value) == OVERFLOW_MESSAGE
        assert isinstance(caught.value.__cause__, OverflowError)
    else:
        evidence = validate(artifact, age, at)
        assert evidence.status is TrustPreflightStatus.VERIFIED and evidence.checked_at == at
    assert before == (repr(artifact), NsoCodec.encode(artifact.skill))


@pytest.mark.parametrize('age', AGES)
@pytest.mark.parametrize('kind', ['write', 'read'])
@pytest.mark.parametrize('at', [MINIMUM, datetime(2026, 12, 24, tzinfo=UTC)])
@pytest.mark.parametrize('offset', [-1, 0, 1])
def test_minimum_and_normal_utc_half_open_expiry_minus_exact_plus_microsecond(age, kind, at, offset):
    artifact = artifact_at(at, kind)
    now = at + timedelta(seconds=age, microseconds=offset)
    if offset == -1:
        evidence = validate(artifact, age, now)
        assert evidence.status is TrustPreflightStatus.VERIFIED
        assert evidence.checked_at == now and evidence.artifact_hash == artifact.artifact_hash
    else:
        with pytest.raises(TrustPreflightError) as caught:
            validate(artifact, age, now)
        assert caught.value.reason_code == 'TRUST_EVIDENCE_STALE'
        assert caught.value.__cause__ is None


@pytest.mark.parametrize('age', AGES)
@pytest.mark.parametrize('offset', [-1, 0])
def test_last_representable_expiry_retains_existing_fresh_and_stale_decisions(age, offset):
    artifact = artifact_at(MAXIMUM - timedelta(seconds=age))
    now = MAXIMUM + timedelta(microseconds=offset)
    if offset == -1:
        assert validate(artifact, age, now).status is TrustPreflightStatus.VERIFIED
    else:
        with pytest.raises(TrustPreflightError) as caught:
            validate(artifact, age, now)
        assert caught.value.reason_code == 'TRUST_EVIDENCE_STALE'


@pytest.mark.parametrize('age', AGES)
@pytest.mark.parametrize('kind', ['write', 'read'])
def test_maximum_verified_at_overflow_and_future_evidence_keep_distinct_priority(age, kind):
    artifact = artifact_at(MAXIMUM, kind)
    with pytest.raises(TrustPreflightError) as caught:
        validate(artifact, age, MAXIMUM - timedelta(microseconds=1))
    assert caught.value.reason_code == 'TRUST_EVIDENCE_FROM_FUTURE'
    with pytest.raises(TrustPreflightError) as caught:
        validate(artifact, age, MAXIMUM)
    assert caught.value.reason_code == OVERFLOW_REASON


@pytest.mark.parametrize('at', [MINIMUM+timedelta(microseconds=1), MAXIMUM])
def test_future_check_precedes_expiry_arithmetic_at_both_utc_extremes(at):
    artifact = artifact_at(at)
    with patch.object(preflight, 'timedelta', side_effect=AssertionError('future check must run first')):
        with pytest.raises(TrustPreflightError) as caught:
            validate(artifact, 1, at-timedelta(microseconds=1))
    assert caught.value.reason_code == 'TRUST_EVIDENCE_FROM_FUTURE'


@pytest.mark.parametrize('field,value,reason', [
    ('expected_package_id','other','PACKAGE_BINDING_MISMATCH'),
    ('expected_artifact_hash','sha256:'+'e'*64,'ARTIFACT_BINDING_MISMATCH'),
    ('expected_semantic_hash','sha256:'+'e'*64,'SEMANTIC_BINDING_MISMATCH'),
    ('trust_policy_id','other','TRUST_POLICY_MISMATCH'),
    ('trusted_publisher_ids',frozenset({'other'}),'PUBLISHER_NOT_TRUSTED'),
    ('trusted_signing_key_ids',frozenset({'other'}),'SIGNING_KEY_NOT_TRUSTED'),
])
def test_identity_and_policy_rejection_precede_overflow(field, value, reason):
    artifact = artifact_at(MAXIMUM)
    profile = helpers._profile(artifact, max_trust_age_seconds=1, **{field:value})
    with patch.object(preflight, 'timedelta', side_effect=AssertionError('binding check must run first')):
        with pytest.raises(TrustPreflightError) as caught:
            RuntimePreflightValidator().validate(artifact, profile, now=MAXIMUM)
    assert caught.value.reason_code == reason


@pytest.mark.parametrize('status', [TrustStatus.REVOKED, TrustStatus.UNVERIFIED])
def test_unverified_status_precedes_overflow(status):
    artifact = artifact_at(MAXIMUM)
    artifact = replace(artifact, trust=replace(artifact.trust, trust_status=status))
    with pytest.raises(TrustPreflightError) as caught:
        validate(artifact, 1, MAXIMUM)
    assert caught.value.reason_code == 'TRUST_NOT_VERIFIED'


@pytest.mark.parametrize('kind', ['write', 'read'])
def test_unbounded_development_signed_evidence_does_not_compute_expiry(kind):
    artifact = artifact_at(MAXIMUM, kind)
    profile = replace(helpers._profile(artifact), environment=RuntimeEnvironment.DEVELOPMENT, max_trust_age_seconds=None)
    with patch.object(preflight, 'timedelta', side_effect=AssertionError('unbounded profile must not compute expiry')):
        evidence = RuntimePreflightValidator().validate(artifact, profile, now=MAXIMUM)
    assert evidence.status is TrustPreflightStatus.VERIFIED


@pytest.mark.parametrize('kind', ['write', 'read'])
@pytest.mark.parametrize('environment', [RuntimeEnvironment.PRODUCTION, RuntimeEnvironment.DEVELOPMENT])
def test_unsigned_extreme_times_keep_original_read_and_write_policy(kind, environment):
    signed = artifact_at(MAXIMUM, kind)
    artifact = replace(signed, trust=None)
    profile = replace(helpers._profile(signed), environment=environment, allow_unsigned_development=environment is RuntimeEnvironment.DEVELOPMENT)
    with patch.object(preflight, 'timedelta', side_effect=AssertionError('no trust means no expiry calculation')):
        if kind == 'write' and environment is RuntimeEnvironment.PRODUCTION:
            with pytest.raises(TrustPreflightError) as caught:
                RuntimePreflightValidator().validate(artifact, profile, now=MAXIMUM)
            assert caught.value.reason_code == 'TRUST_EVIDENCE_MISSING'
        else:
            assert RuntimePreflightValidator().validate(artifact, profile, now=MAXIMUM).status is TrustPreflightStatus.NOT_REQUIRED


@pytest.mark.parametrize('age', [-1, 0, MAX_TRUST_AGE_SECONDS+1, True])
def test_profile_age_restrictions_are_not_changed_by_overflow_handling(age):
    with pytest.raises(ValueError, match='max_trust_age_seconds must be between'):
        helpers._profile(artifact_at(MAXIMUM), max_trust_age_seconds=age)


@pytest.mark.parametrize('now', [None, MINIMUM.replace(tzinfo=None), MAXIMUM.replace(tzinfo=None), datetime(2026,1,1,tzinfo=timezone(timedelta(hours=9)))])
def test_existing_clock_type_and_utc_validation_precede_expiry(now):
    artifact = artifact_at(MAXIMUM)
    with patch.object(preflight, 'timedelta', side_effect=AssertionError('UTC clock check must run first')):
        with pytest.raises(TypeError if now is None else ValueError):
            validate(artifact, 1, now)


@pytest.mark.parametrize('failure', [RuntimeError, MemoryError, TypeError])
def test_unrelated_expiry_dependencies_are_not_reclassified(failure):
    original = failure('synthetic dependency failure')
    with patch.object(preflight, 'timedelta', side_effect=original):
        with pytest.raises(failure) as caught:
            validate(artifact_at(MAXIMUM), 1, MAXIMUM)
    assert caught.value is original


def test_overflow_public_message_is_safe_and_preserves_internal_cause_separately():
    original = OverflowError('api_key=synthetic-pyh18-only')
    with patch.object(preflight, 'timedelta', side_effect=original):
        with pytest.raises(TrustPreflightError) as caught:
            validate(artifact_at(MAXIMUM), 1, MAXIMUM)
    error = caught.value
    assert error.__cause__ is original and error.reason_code == OVERFLOW_REASON
    assert str(error) == OVERFLOW_MESSAGE
    assert 'synthetic-pyh18-only' not in str(error) + repr(error)


@pytest.mark.parametrize('age', [1, MAX_TRUST_AGE_SECONDS])
def test_trusted_write_overflow_rejects_before_durable_request_and_provider(age):
    artifact = artifact_at(MAXIMUM)
    context = helpers._context(artifact.skill)
    prepared = helpers._prepared(context)  # Already-created reservation, before the tested boundary.
    before = (repr(context.checkpoint), repr(context.frames), repr(context.check_frames), list(context.checks), list(context.outputs), context.usage())
    events = []
    trusted = TrustedWriteExecutionCoordinator(WriteExecutionCoordinator(helpers._WritePort(events), helpers._EvidencePort(events)))
    with pytest.raises(TrustPreflightError) as caught:
        asyncio.run(trusted.execute(artifact=artifact, profile=helpers._profile(artifact,max_trust_age_seconds=age), trust_checked_at=MAXIMUM, prepared=prepared, decision=WriteGuardDecision(PreWriteEligibility.ALLOWED), context=context, requested_at=helpers.NOW))
    assert caught.value.reason_code == OVERFLOW_REASON
    assert events == [] and context.checkpoint.write_request_durable is False
    assert before == (repr(context.checkpoint), repr(context.frames), repr(context.check_frames), list(context.checks), list(context.outputs), context.usage())


def test_trusted_write_accepts_valid_maximum_expiry_without_blanket_denial():
    artifact = artifact_at(MAXIMUM-timedelta(seconds=1))
    result, events, context = helpers._execute(artifact, helpers._profile(artifact,max_trust_age_seconds=1), now=MAXIMUM-timedelta(microseconds=1))
    assert result == 'invoke-0056' and events == ['WRITE_REQUESTED','PROVIDER_WRITE']
    assert context.checkpoint.write_request_durable is True

