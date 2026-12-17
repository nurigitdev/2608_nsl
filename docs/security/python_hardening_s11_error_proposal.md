# PYH-S11 — 최종 상태와 ValidationSummary 실패의 공개 오류 계약

작성일: 2026-12-17. 검증 ID: TEST-PYH-11.
상태: **ERROR_CONTRACT_DECISION_REQUIRED — 수정 전 검토만 수행**.
검토 기준: `6e5f412a1466ee4fe009e9a1f9a1170b23f904d6`.
근거: [수정 전 검토 기록](python_hardening_s11_review.json).
[계획](python_hardening_implementation_plan_v1_0.md)의 P09·R01만 대상으로 한다.
생산 코드·기존 테스트·Oracle·parity lock은 수정하지 않았다.

## 1. 계획대로 적용할 P09 상태 규칙

| 실제 commit | 검증 | 최종 상태 | suffix/EMIT |
| --- | --- | --- | --- |
| COMMITTED | VERIFIED | COMPLETED | 실행 |
| COMMITTED | 원래 계약의 NOT_REQUESTED | COMPLETED | 실행 |
| COMMITTED | FAILED 또는 UNKNOWN | RECONCILIATION_REQUIRED | 생략 |
| NOT_COMMITTED | 없음 | FAILED | 생략 |
| UNKNOWN_COMMIT_STATE | 없음 | RECONCILIATION_REQUIRED | 생략 |

이 상태표는 계획에 이미 포함돼 있어 다시 선택할 사항이 아니다. COMMITTED 사실과
provider/business 식별자·검증 reason/evidence는 유지하고, 업무 WRITE를 취소했다고
판단하거나 자동 재시도하지 않는다. P09 자체의 runtime error는 기존처럼 None이다.
completeness는 기존 규칙을 적용하므로 CHECK가 있는 비-COMPLETED 결과는 PARTIAL이다.
S10의 원래 계약 바인딩을 통과한 NOT_REQUESTED와 모의로 주입한 검증 결과를 구분한다.

## 2. 구현 전에 확정할 R01 오류 경계

NSL 0.2에서 같은 CHECK가 FOREACH의 두 번째 iteration에 실행되면 원래 CHECK ID가
반복된다. `ValidationSummary.from_checks`는 중복 ID를 ValueError로 거부한다.
현재 `_result`가 이 오류를 전파하면 일반 예외 처리기가 NSL-E8002 오류 결과를
만들려고 `_result`를 다시 호출하고, 같은 요약 생성이 다시 실패한다.

그 결과 public execute는 ExecutionResult 대신 ValueError로 끝난다. CHECK·출력·
자원 계측은 내부 context/sink에 이미 있지만 예외에 명시적 증거가 없다. 마지막
실패는 원래 업무 상태와 최종 결과를 가린다. ID 중복 제거·임의 suffix 부여·ALL_PASS나
NO_CHECK 요약 생성은 해결책으로 사용하지 않는다.

계획 D01은 기존 Python 오류 경계를 우선하도록 정했지만, 이 경우 실패 Result를
반환할지 새 타입 종료 예외로 원본 증거를 전달할지는 확정하지 않았다. 이는 CLI·
Worker·호출자가 관측하는 반환/오류 계약이 달라지는 결정이다. 사용자 요청에 따라
생산 코드 변경 전에 멈췄다. Rust의 codeless 예외 API를 그대로 복제하지 않는다.

## 3. 수정 전 재현

고정 Oracle archive에서 원래 summary 생성기로 12개 관측을 재생성했다. 원본
`runtime-summary-oracle.tsv`와 bytes·SHA-256이 같고 현재 Python도 같은 파일을 낸다.

- NSL 0.1 ordinary의 반복 0/1/2/3회는 기존처럼 성공하고 validation summary가 없다.
- NSL 0.2 ordinary와 prefix의 0/1회는 정상이다.
- NSL 0.2 ordinary/prefix의 2/3회, 네 사례는 같은 ValueError다.

별도 읽기 전용 trace로 확인한 네 실패는 `_result`에 COMPLETED → FAILED 순서로
두 번 들어간다. 두 번째에도 원래 2개/3개의 CHECK·출력·계측을 보유하지만 최종 결과는
반환되지 않는다. 원래 provider 요청 1회와 measurement 1개는 이미 발생했다.
Oracle·현재 Python의 이 12개 trace 관측도 동일하다. trace는 생산 코드를 패치하지 않는다.

고정 Oracle의 전체 Controlled WRITE 5개 관측도 원본 파일과 동일하게 재생성했다.
원래 generator는 S02/S08/S10 이전 API이므로 현재 코드에 fallback하지 않았다.
대신 기존 completion 컴포넌트 helper로 여섯 입력 상태를 Oracle·현재 Python에 대조했다.
두 코드 모두 FAILED/UNKNOWN 검증을 현재 COMPLETED·출력 0개로 반환한다.
이 컴포넌트 probe는 이미 만들어진 모의 commit을 전달하며 WRITE provider를 주입하지
않는다. NOT_REQUESTED 직접 입력도 컴포넌트 형태 관측일 뿐 원래 계약 admission의
증거는 아니다. 실제 운영 실행·침해나 운영 exactly-once 보장으로 해석하지 않는다.

## 4. 권장안 A — 기존 실패 Result와 원본 증거 보존

새 public exception/model/진단 코드 없이 기존 ExecutionResult·RuntimeErrorInfo를 쓴다.
ValidationSummary 생성의 TypeError/ValueError만 명시적으로 처리하고 다음과 같이 반환한다.

| 요약 실패 시점 | 반환 계약 |
| --- | --- |
| ordinary 또는 pre-WRITE의 정상 종료 시도 | FAILED + 기존 NSL-E8001/RUNTIME 오류 |
| 이미 다른 오류 결과를 만들던 중 | 원래 실패 status/error/detail을 보존 |
| 이미 COMMITTED인 Controlled WRITE의 최종 정리 | RECONCILIATION_REQUIRED + COMMITTED·승인·검증 증거 보존 |

원래 CHECK ID·모든 CHECK/출력·resource counters·측정 sink 기록을 보존한다. 성공 시도로부터
전환한 오류 메시지는 안전한 고정 문자열만 사용한다. CHECK ID나 값은 메시지에 넣지 않는다.
이미 있던 업무/권한/tool/resource 오류를 요약 오류로 덮어쓰지 않는다.

`validation=None`은 현재 선택적 필드의 규칙대로 wire에서 생략한다. 이는 요약 계산이
불가능했다는 뜻이며 ALL_PASS·NO_CHECK를 뜻하지 않는다. NSL 0.2 실패 Result에서도
validation이 없을 수 있다는 의미를 문서화한다. 새 UNAVAILABLE enum이나 wire 필드는 없다.
정상 NSL 0.1/0.2의 요약·bytes·hash는 유지한다.

요약 실패를 다시 일반 unexpected 오류 처리기로 보내지 않고 요약 재시도를 막는다.
실패 정리 뒤 EXECUTION_COMPLETED를 발행하지 않으며 기존 EXECUTION_FAILED 경계를 사용한다.
이미 발생한 실패 이벤트·원래 오류를 중복 생성하지 않는다. Worker·CLI는 기존 실패 Result
처리 경계를 사용하고 새 예외 증거를 자동 직렬화하지 않는다. 새 WRITE·READ·claim·예약·
Checkpoint 저장이나 자동 실행 재시도를 추가하지 않는다.

## 5. 대안 B — 타입 종료 예외와 별도 증거

RuntimeContractError의 새 하위 예외에 원래 CHECK·출력·resource counters·현재 node·
시도한 상태·원래 오류, Controlled 경로의 commit/verification 증거를 별도로 제공한다.
이 경우 정상 Result를 반환하지 않는다. str/repr와 기본 CLI/Worker 공개 오류에는
증거 payload를 넣지 않고 trusted caller만 명시적으로 접근하게 한다.

원래 ValueError 대신 새 public 타입 예외를 처리해야 하므로 호출자 이전과 공개 오류
매핑 시험이 더 필요하다. Rust에서 택한 방식과 유사하지만 Python에서 새 예외 이름·
증거 API를 별도 정의해야 한다. A는 기존 public Result 모델과 실패 처리 경계를
재사용하므로 더 작은 변경이며 D01의 우선 방향에도 맞는다.

## 6. 선택 후 수행할 검증과 보류 상태

선택한 한 안으로 S11만 구현한다. 원래 0/1/2/3 반복, NSL 0.1/0.2 ordinary/prefix,
요약 실패 시 원래 오류·CHECK/출력/계측, COMMITTED·검증 FAILED/UNKNOWN, S10 stale,
정상 VERIFIED/NOT_REQUESTED suffix, 실행 재시도 0회와 공개 오류 안전성을 확인한다.
이후 `.venv`의 전체 품질 게이트와 Python statement/branch 소수점 두 자리,
정확한 구현 SHA의 Linux/Windows CI를 확인한다.

현재는 생산 변경이 없어 새 품질 게이트·커버리지·CI·commit/push는 수행하지 않았다.
S11은 미완료이고 S12는 착수하지 않았다. Oracle `28a949e`·parity lock과
R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치는 수행하지 않았다.
