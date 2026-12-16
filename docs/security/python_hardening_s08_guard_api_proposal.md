# PYH-S08 — 현재 WRITE 계약·Skill 바인딩 API 결정안

작성일: 2026-12-16. 기준 소스: `dd399a22654b42fdd1abe91b3fade17e0a4bb83e`.
상태: **A_APPROVED / IMPLEMENTATION IN PROGRESS**.
사용자가 2026-12-16에 “A: 필수 canonical view·현재 정책 경계”를 선택했다.
아래 수정 전 관측·검토 기록은 당시 입력을 보존하며 현재 구현 상태는 별도 완료 기록으로 갱신한다.
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P06 사전 검토다.
검토 근거는 [수정 전 관측 기록](python_hardening_s08_review.json)에 있다.
구현·회귀·새 품질 게이트·커버리지·CI 완료 기록이 아니다.

## 1. 구현 전 결정할 사항

[계획 D02](python_hardening_implementation_plan_v1_0.md)는 “실제 current contract/Skill을
필수로 전달”하고 공개 constructor/host 의무를 “S02·S08 구현 전”에 확정하도록 한다.
[S02 승인 범위](python_hardening_s02_api_proposal.md)는 builder/CREATED 실행만 포함하며
S08의 Guard 인자 승인을 대신하지 않는다. Rust의 과거 선택도 Python 승인을 대신하지 않는다.

현재 [WriteGuardRequest](../../nsl/validation.py)는 intent/context와 계약·실행·정책·
업무 precondition evidence를 받지만 실제 current Tool Contract는 받지 않는다.
Guard가 실제 계약의 scope와 canonical hash, context Skill의 required_tools/semantic
identity를 대조할 수 없다. [nsl.api](../../nsl/api/__init__.py)에 공개된 constructor의
필수 인자를 추가해야 하므로 호환성·호출자 이전 범위를 정한다.

## 2. 재현과 해석

원본 [생성기](../../rust/crates/nsl-write/tests/fixtures/generate_write_guard.py)를
고정 Oracle archive와 현재 Python에 각각 실행했다. models 161·decisions 70·
prewrite 26·exceptions 16, **273개 전체가 원본 TSV와 byte-identical**이다.
원본 생성기·fixture·Oracle은 수정하지 않았다.

추가로 실제 NSL 0.2 Controlled WRITE Skill을 컴파일하고 모의 READ prefix에서
준비한 context/intent를 사용했다. 같은 주체의 ALLOW 정책과 일치하는 evidence를
주었을 때 아래 네 결과가 Oracle·현재 Python에서 모두 같았다.

| 사례 | 현재 Guard 결과 | 확인한 경계 |
| --- | --- | --- |
| 정상 현재 계약·scope·principal | ALLOWED | 정상 대조군 |
| 실제 WRITE scope 없음 | ALLOWED | scope 보유를 직접 검사하지 않음 |
| UNVERIFIED principal | ALLOWED | current principal 검증 누락 |
| 승인 Skill 유지, timeout 30,000→30,001ms와 관련 계약 evidence를 일관되게 변경 | ALLOWED | 새 계약 자체의 일관성이 원래 Skill의 선언을 대체함 |

이 재현은 명시적으로 주입한 모의 의존성·Guard 컴포넌트의 경계다. 실제 운영
provider·승인 기관을 우회했다거나 운영 침해가 발생했다는 근거가 아니다.
준비 단계의 READ도 모의 executor다. Guard probe에는 WRITE provider/저장 포트를
주입하지 않아 WRITE 호출은 0회이며 실제 운영에 접속하지 않았다.

## 3. 구조·호출자 검토

`validation.py`는 기존 architecture guard에서 `tools` 의존이 금지돼 있다.
[검사](../../tests/test_architecture.py)의 규칙을 완화해 ToolContract를 직접 import하면
현재 경계를 바꾸게 된다. 현재 ToolContract는 tools에 있으며 순수 canonical 모델과
executor/registry가 같은 모듈을 공유한다.

직접 WriteGuardRequest constructor call site는 4개다.

- [Guard 단위 시험](../../tests/test_v0_2_write_guard.py)의 공통 helper.
- [Controlled Runtime 흐름](../../tests/test_v0_2_controlled_runtime.py).
- [Project 전체 흐름](../../tests/test_v0_2_project_e2e.py).
- [모의 Platform 수집 흐름](../../tools/rust_transition/platform_write_cases.py).

두 전체 흐름과 모의 Platform 수집기는 Guard보다 먼저 멱등 예약을 수행한다.
정책도 미리 계산한다. 따라서 필수 인자 추가만으로는 P06 사전 거부의
policy/reservation/store/provider 0회를 보장할 수 없으며 host 호출 순서도 이전해야 한다.
이들은 repository의 개발/검증 호출자다. 동결 Platform snapshot/admission과 설치된
외부 host를 수정하거나 외부 사용자 이전 완료로 간주하지 않는다.

## 4. 권장안 A — 필수 canonical 계약 view와 기존 context Skill

### Request와 의존성

기존 여섯 인자는 유지하고 `WriteGuardRequest`에 **keyword-only 필수
`current_contract`**를 추가한다. 생략·None은 허용하지 않으며 구형 API fallback은 없다.

`validation.py`에는 읽기 전용 `CurrentWriteContract` Protocol을 둔다. host는 실제
catalog에서 resolve한 ToolContract 객체를 전달하며, Guard는 이 객체의 순수
`to_canonical_data()` view에서 계약 hash·tool/version/capability/risk/scope를 얻는다.
정규 bytes 전체의 hash를 계산해 evidence·Skill 선언과 대조한다. 임의로 제공된
hash와 metadata의 일치만 신뢰하는 경로를 추가하지 않는다. tools 직접 import나
architecture allowlist 완화는 필요하지 않다.

Protocol은 registry의 진실성·package trust를 인증하는 증거가 아니다. 실제 현재
registry의 계약을 resolve해 전달하는 책임과 serializer의 무부작용 계약은 host에 있다.
기존 package/trust preflight도 유지한다. 새로운 네트워크·registry 조회 포트를
Guard에 추가하지 않는다.

Skill은 기존 필수 `context.skill`을 단일 기준으로 사용한다. 같은 의미의 선택적
Skill 인자나 두 번째 Skill 사본은 추가하지 않는다. host는 검증/승인된 Skill을
context에 넣어야 하며 Guard가 package admission을 대신하지 않는다. request와
context의 principal 정보가 서로 모순되면 현재 권한의 근거로 사용하지 않는다.

### 순수 admission과 현재 정책 호출

`evaluate(request, *, now)`는 유지하되 동일한 필수 current contract·principal·Skill
검증을 거친 뒤 전달받은 정책 snapshot을 검사한다. 이 entry를 legacy 우회로 두지 않는다.

기존 RuntimePolicyPort를 사용하는 **`WriteGuard.authorize(request, policy_port, *, now)`**를
추가한다. P06의 순수 admission을 통과한 뒤에만 `authorize_write`를 1회 호출하고,
request의 cached ALLOW 대신 반환된 현재 decision의 전체 바인딩·effect·TTL을 검사한다.
기존 `now`/UTC/만료 경계를 유지하고 미래/늦은 evidence를 허용하도록 변경하지 않는다.
policy port 오류는 기존 예외 경계로 안전하게 실패하며 자동 정책/WRITE 재시도는 없다.

```text
현재 principal·context/intent identity
→ 실제 current contract와 evidence의 canonical hash·metadata 일치
→ 실제 required_scope 보유·기존 risk policy
→ context Skill semantic identity와 해당 tool_ref의 정확히 한 선언 대조
→ 선언의 tool ID/version/hash/capability/risk/scope 대조
→ 현재 정책 port 1회·기존 TTL/approval/precondition 규칙
→ ALLOWED인 경우에만 예약·CREATED 준비·내구성 저장·provider
```

P06의 principal/scope/계약/Skill **사전 거부**는 policy/reservation/store/provider 0회다.
정책 포트가 DENY/만료를 반환하는 사례는 policy 조회 1회이며 이후 예약/저장/provider는
0회다. 이미 수행한 외부 호출을 나중의 Guard가 취소했다고 주장하지 않는다.
정상 host 흐름의 예약·중복 분기는 S02의 CREATED/REUSED/PENDING/CONFLICT 규칙을 유지한다.

### 오류와 보존

잘못된 principal·입력 타입은 기존 AuthorizationError/TypeError/ValueError 등 Python
경계를 재사용한다. 정책/semantic 거부는 기존 WriteGuardDecision(BLOCKED)와
WriteEligibilityError를 유지한다. scope·Skill·선언 불일치를 구분하는 reason_code는
`WRITE_SCOPE_DENIED`, `WRITE_SKILL_BINDING_MISMATCH`, `WRITE_DECLARED_CONTRACT_MISMATCH`로
명시한다. 이는 기존 decision의 detail이며 새 NSL 진단 코드/ExecutionStatus를 만들지 않는다.
동적 식별자·정책/계약 원문·credential을 공개 오류에 넣지 않는다.

정상 NSO/계약/intent/payload/WRITE evidence의 bytes·hash·NSL version·scope 정책을
보존한다. 새 계약을 사용하려면 실제 재컴파일한 Skill과 새 승인이 필요하다.
현재 계약/evidence만 맞춰 기존 승인을 유지하는 경로를 허용하지 않는다.

## 5. 대안 B — Tool Contract 모델 분리 후 concrete 타입 사용

ToolContract와 canonical semantics 모델을 독립 모듈로 옮기고 tools에서 기존 이름을
재수출한다. validation이 새 독립 모듈의 concrete 타입을 필수로 받게 한다.
기존 constructor/re-export·모든 canonical bytes·모듈 dependency를 보존하는 별도
구조 변경과 전후 회귀가 필요하다. canonical view protocol 대신 모델 계층 정리가
우선이라는 장점이 있으나 S08의 코드·회귀 범위가 넓어진다. Guard admission과
정책/예약 순서의 보안 규칙은 A와 같고 검증 없는 fallback은 두지 않는다.

권장안은 A다. 기존 모델과 architecture guard를 유지하며 필수 계약 입력·현재
정책 호출 경계를 명시할 수 있다. 사용자가 A안을 승인했으므로 이 범위의 구현·검증을 진행한다.

## 6. 결정 후 수행할 검증

- 정상 현재 계약과 실제 승인된 NSL 0.2 Skill의 ALLOWED·canonical bytes/hash 대조.
- scope 누락/회수, malformed/UNVERIFIED principal, current/declared contract의
  tool/version/hash/capability/risk/scope, semantic 불일치·누락/중복 선언의 사전 거부.
- timeout 30,000→30,001ms drift, 실제 재컴파일+새 승인 정상, 구승인 재사용 거부.
- cached ALLOW + 현재 DENY/변경·TTL -1/0/+1µs와 port 오류, P06 거부 전후 호출 횟수.
- S02의 새 예약/중복/충돌, S06/S07 승인/재개, 정상 Controlled WRITE·EMIT 회귀.
- 원본 273개와 원래 생성기를 덮어쓰지 않고 명시적 API 이전용 관측/fixture를 별도 기록.
  기존 Guard fixture는 READ-only context·가짜 semantic hash를 사용하므로 그것을
  실제 승인 WRITE Skill의 성공 증거로 사용하지 않는다. 원본 Oracle 관측은 보존하고
  새로운 host 입력과 비교 범위를 구분한다.
- 기존 traceability·품질 게이트, Python statement/branch 소수점 두 자리,
  정확한 구현 SHA의 Linux·Windows CI와 wheel 근거.

사전 검토 당시에는 생산 코드·회귀 시험·ledger를 변경하지 않았다. 현재는 승인한 A의 구현·
호출자 이전을 진행하며 원본 수집기·fixture는 보존한다. Oracle·parity lock과
R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치는 수행하지 않았다.

고정 R0-S05 수집기 `tools/rust_transition/platform_write_cases.py`는 frozen Oracle용 원본으로
보존한다. 이 파일은 S02 이전 API를 사용하는 역사적 수집기이며 현재 유지보수 host의
실행 경로로 사용하지 않는다. 실제 이전은 세 유지보수 시험 호출자와 별도 S08 host
검증/관측에서 수행하며, 구형 constructor를 새 API로 조용히 fallback하지 않는다.
