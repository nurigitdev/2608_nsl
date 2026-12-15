# PYH-S04 — Audit·Result 보호 경계 결정안

작성일: 2026-12-15. 검증 ID: TEST-PYH-04.
상태: **APPROVED_DECISIONS — 두 권장안 사용자 승인**.
기준 parent: `6250db5449a60ad9bdfe03087c4bbe4e5a16b420`.
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P11만 검토했다.
사용자는 공통 Result 직렬화 검사와 Audit 완전 마스킹 보존·원문 거부를 모두
선택했다. 이 문서는 결정과 수정 전 관측의 기록이며, 구현/검증 결과는
[완료 기록](python_hardening_s04_audit_result_protection.md)에서 구분한다.

## 1. 수정 전 구조 검토와 재현

- [AuditRecorder](../../nsl/audit.py)는 payload와 principal projection을 기존
  규칙으로 마스킹하지만 execution/event/skill/version/hash/runtime metadata는
  그대로 hash·sink에 전달한다. sequence와 previous hash는 sink 성공 후 변경한다.
- [RuntimeResultEnvelope](../../nsl/integration.py)는 ExecutionResult를 wire로
  감싸고 8 MiB를 검사하지만 자격 증명 검사는 없다.
- [공통 Result codec](../../nsl/result_codec.py)은 ExecutionResult.to_data/to_json과
  semantic view의 공통 소유자다. [CLI](../../nsl/cli.py)의 일반 실행·resume·
  시나리오 결과는 integration envelope를 통하지 않고 이 codec을 사용한다.
  envelope만 수정하면 공개 결과의 다른 직렬화 경로가 남는다.
- [Core 보호 규칙](../../nsl/data_protection.py)은 자격 증명 key·문자열을 재귀
  검사한다. 하지만 이미 마스킹한 `token=[REDACTED]`에도
  CredentialMaterialError가 발생한다. redact_text를 다시 적용하면
  `token=[REDACTED]]`가 된다. 마스킹은 멱등 함수가 아니다.
- 출력 field는 wire에서 `{name, value}` 배열로 표현된다. 따라서 wire 전체
  검사와 별도로 실제 출력 이름·값 쌍을 Core 규칙으로 검사해야 `api_key` 같은
  field name도 잡을 수 있다. Core의 null/빈 문자열 예외는 보존해야 한다.

모든 재현은 `SYNTHETIC_TEST_ONLY` marker와 로컬 코드만 사용했다. 실제 비밀·
업무 provider·운영 설정은 사용하지 않았다.

| 현재 표면 | 합성 Bearer 출력 수락 | 공개 데이터에 marker 포함 |
| --- | --- | --- |
| ExecutionResult.to_data | 예 | 예 |
| ExecutionResult.to_json | 예 | 예 |
| RuntimeResultEnvelope.to_bytes | 예 | 예 |

raw probe는 `reports/pyh-s04/boundary-probe.json`에 별도로 저장했다.

## 2. 원본 Oracle 대조

고정 Oracle `28a949ec96581cbdc52c8133527b23bb5b72ee0a`의 독립 git archive와
현재 소스를 기존 생성기로 각각 관측했다. 생성기·원본 fixture는 수정하지 않았다.

| 원본 | 관측 수 | Oracle·현재·원본 파일 비교 | SHA-256 |
| --- | --- | --- | --- |
| audit-oracle.tsv | 216 | 전체 바이트 일치 | `4fbea180093ed41b48588b56fc0b8de8ea55676cafa17d5a365bb8bab94ce068` |
| wire-oracle.jsonl | 368 | 전체 바이트 일치 | `9041a5faab4261a995b463491325a1fd6a6c509786286117e548b9dede20e49c` |

새 raw 관측은 `reports/pyh-s04/oracle-*`, `prechange-*`,
`baseline-comparison.json`에 보존했다. 이는 수정 전 관측이며 개선 후 PASS가 아니다.
Audit의 15개 number-policy 차이는 S04에서 채택하지 않는다.

## 3. 결정 A — 공개 Result 직렬화의 공통 검사

**승인된 안:** integration envelope와 함께 공통 result_codec 경계에서 검사한다.

1. 실제 출력 field name/value 쌍과 최종 serialized Result 전체를 기존 Core
   규칙으로 검사한다. identity·CHECK·오류·provenance·중첩 key/value·1.1 extension을
   포함하며, 거부된 데이터는 dict/JSON/bytes로 반환하지 않는다.
2. `ExecutionResult`의 실행 상태·COMMITTED/검증 증거를 수정하거나 실행을
   재시도하지 않는다. serializer의 실패를 commit 실패로 해석하지 않는다.
3. 공통 codec은 기존 CredentialMaterialError(ValueError)를 재사용한다.
   integration은 기존 IntegrationContractError로 경계를 유지하고,
   CLI는 기존 ValueError→CLI_VALIDATION_ERROR 처리를 따른다.
   새 NSL 진단 코드를 만들지 않는다. 오류는 안전한 경로만 담는다.
4. 정상 결과의 schema·canonical bytes·hash·수치 정책은 유지한다.
   semantic view를 사용하는 Replay/evidence 호출도 영향 시험에 포함한다.

대안은 integration envelope에만 검사하는 것이다. 이 경우 CLI·직접 Result
직렬화가 보호 대상에서 빠지므로 P11 전체 완료로 표현할 수 없다.

계획 표의 S04 변경 위치는 audit/integration이다. 공통 codec까지 검사하는
권장안은 공개 Result API와 CLI의 실패 경계에도 영향을 주므로 D01 확인이 필요하다.

## 4. 결정 B — Audit의 기존 완전 마스킹 projection 보존

**승인된 안:** Audit metadata에 한해 완전한 `[REDACTED]` projection을 보존하면서
마스킹되지 않은 metadata를 hash·sink·state 변경 전에 거부한다.

- identity를 새 문자열로 마스킹하여 바꾸지 않는다. 기존 payload/principal
  redaction, key 충돌 순서, protected Snapshot projection과 hash 형식을 유지한다.
- 기존 redact_text/Core key 규칙을 재사용하고 새 탐지 정규식을 만들지 않는다.
  Audit metadata 검사는 완전한 mask와 부분 mask/뒤에 붙인 원문을 구분한다.
  동결 Rust Audit의 완전 mask 비교 규칙을 근거로 삼고 전역 Core의 기존
  credential 탐지 계약은 변경하지 않는다.
- AuditEvent의 직접 생성·검증과 recorder의 mutable metadata·Snapshot reference
  경계를 함께 검토한다. 거부 시 hash 계산·sink append·sequence/previous hash
  변경 0회를 검증한다. sink가 수락 후 실패한 경우의 내구성은 새로 추론하지 않는다.
- 숫자/float·NaN/Infinity·한도·외부 wire 정책은 확대하지 않는다.

대안은 마스킹된 projection도 동일하게 거부하는 것이다. 이 경우 기존의 안전한
principal/Audit 표현도 실패할 수 있으므로 정상 동작 변경을 별도로 기록해야 한다.

## 5. 중지 근거와 재개 후 검증

[계획서 §5](python_hardening_implementation_plan_v1_0.md#5-구현-전에-확정할-계약-결정)는
“영향 있는 Slice에서 실제 Python API·호출자를 확인해 구체적으로 확정한다”고
정한다. D01은 공개 오류 경계, D03은 credential/metadata 정책의 확대를 다룬다.
§8의 “새 공개 API/오류/상태·version·dependency·한도 정책이 위 계획을 넘어감”
중지 조건에 따라 생산 소스 변경 전에 두 결정을 확인한다.

사용자 승인 후 위 결정에 맞는 경계 시험, 원본 정상 바이트/hash 대조, SRS
NSL-SEC-016/021·NSL-AUD-012/013·NSL-TST-019 traceability 근거, 권위 있는
품질 게이트와 소수점 두 자리 Python coverage, 정확한 구현 commit의
Linux/Windows CI·wheel 검증을 수행한다. 승인 시점에는 완료 근거가 없었으며
후속 결과는 위 완료 기록을 따른다.

Oracle·parity lock·Rust source·기존 admission·version/dependency는 보존한다.
R15-S02·S03 운영 acceptance 미완료, R15-S04 NOT_READY와 운영 접속·보호된
설정 참조 해석·설정 변경 금지를 유지한다. PYH-S05 이후는 미착수다.
