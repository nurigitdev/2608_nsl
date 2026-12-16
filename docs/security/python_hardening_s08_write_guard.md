# PYH-S08 — 현재 WRITE 계약·Skill·권한 바인딩

작성일: 2026-12-16. 검증 ID: TEST-PYH-08.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `dd399a22654b42fdd1abe91b3fade17e0a4bb83e`.
검증된 구현: `beefd4cc6ec66f870b1b1187c981b0bc4894a203`.
최종 근거: [기계 판독 검증 기록](python_hardening_s08_verification.json).
사용자가 [D02 A안](python_hardening_s08_guard_api_proposal.md)의 필수 canonical view·현재 정책
경계를 승인했다. [수정 전 검토](python_hardening_s08_review.json)는 당시 기록으로 보존한다.
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P06만 수행한다.
PYH-S09 이후·유지보수 버전 배포·Platform 설치·운영 접속은 포함하지 않는다.

## 1. 구조·공개 API 변경

[validation](../../nsl/validation.py)의 WriteGuard는 contract evidence만 받아 실제 계약이나
승인 Skill과 독립된 evidence 묶음을 ALLOWED로 판정할 수 있었다. validation → tools
의존은 [기존 architecture guard](../../tests/test_architecture.py)가 금지한다.
새 읽기 전용 CurrentWriteContract Protocol과 필수 keyword-only
`WriteGuardRequest.current_contract`로 실제 host-resolved ToolContract의
`to_canonical_data()`를 받는다. tools import·allowlist 완화·새 backend는 없다.
[nsl.api](../../nsl/api/__init__.py)에서 Protocol도 공개한다.

기존 여섯 positional 인자와 evaluate의 signature는 유지한다. current_contract를
생략하거나 None/잘못된 view를 제공하면 TypeError이며 검증 없는 legacy fallback은 없다.
이는 공개 constructor의 의도한 호환성 변경이다. NSL version은 0.2.1로 보존하며
release/install 판단은 S19·별도 배포 요청에 남긴다. 새 wheel을 기존 Platform
admission으로 설치하지 않는다.

Skill은 기존 필수 context.skill 하나에서 얻는다. host는 admission된 Skill과 실제
현재 registry의 계약을 전달해야 한다. Protocol 자체는 registry/package의 진실성을
인증하지 않는다. 기존 trusted wrapper의 artifact/profile/Skill 검증도 유지한다.
새 네트워크·registry lookup을 Runtime에 추가하지 않는다.

## 2. Guard 검증과 오류

```text
현재 verified principal·request/context 일치
→ tenant/business intent binding
→ current 계약 canonical bytes 전체의 SHA-256·evidence·metadata
→ 실제 required_scope 보유·기존 risk acceptance
→ context Skill semantic hash 재계산·intent semantic identity
→ 해당 tool_ref의 정확히 한 선언과 tool/version/hash/capability/risk/scope 일치
→ 기존 정책·precondition·승인/validation/멱등/내구성 axes
```

직접 전달한 contract_hash property를 신뢰하지 않고 canonical view 전체에서 hash를
계산한다. 잘못된 view·encoding·credential 원문은 안전한 고정 경로의 기존
WriteEligibilityError로 거부하며 원인은 예외 체인으로 보존한다. 잘못된 입력 타입·
principal에는 기존 TypeError/ValueError/AuthorizationError를 재사용한다.

기존 WriteGuardDecision(BLOCKED)에 WRITE_SCOPE_DENIED,
WRITE_SKILL_BINDING_MISMATCH, WRITE_DECLARED_CONTRACT_MISMATCH detail을 추가했다.
새 NSL 진단 코드·ExecutionStatus·wire 필드는 없다. 기존 contract/tenant/business/
risk/TTL 거부도 유지한다. 실제 식별자·계약/정책 원문·credential을 메시지에 넣지 않는다.

## 3. 현재 정책과 host 순서

새 `WriteGuard.authorize(request, policy_port, *, now)`는 동일 admission 후 기존
RuntimePolicyPort.authorize_write를 1회 호출한다. cached ALLOW는 사용하지 않는다.
반환값 타입·요청 당시 전체 binding·현재 context와의 binding·effect/TTL을 검사한다.
port가 동기 호출 중 scope/Skill/principal을 바꾸는 경우도 검증한다. 변경된 principal과
반환 decision을 함께 맞춰 원래 정책 요청을 바꾸는 것도 허용하지 않는다.

기존 evaluate는 host-issued snapshot 평가에 남기며 같은 필수 admission을 적용한다.
now/UTC/만료 규칙과 scope 정책을 확대하지 않는다. 현재보다 나중에 평가된 evidence를
허용하거나 만료 grace period를 도입하지 않았다. 정책 port 오류에는 안전한 기존
WriteEligibilityError와 cause를 사용하며 자동 재시도는 없다.

유지보수 [Controlled Runtime](../../tests/test_v0_2_controlled_runtime.py)과
[Project 전체 실행](../../tests/test_v0_2_project_e2e.py)은 다음 순서로 이전했다.

```text
Guard admission → 현재 정책 → ALLOWED → 예약 → CREATED 준비
→ WRITE_REQUESTED 내구성 저장 → provider → 기존 commit/verification/EMIT
```

P06 사전 거부는 policy/reservation/store/provider 각각 0회다. 현재 정책의 DENY/만료는
정책 조회 1회, 이후 예약/저장/provider 0회다. 정상 CREATED는 각 경계를 1회 수행한다.
REUSED/PENDING/CONFLICT는 S02 분기를 보존해 새 저장/provider 0회다. 실제 승인 claim,
checkpoint·WRITE commit 상태와 S06/S07 경계는 수정하지 않았다.

원래 `tools/rust_transition/platform_write_cases.py`는 frozen R0-S05 수집기로 보존한다.
이 파일의 S02 이전 호출을 maintenance fallback으로 실행하지 않는다. 실제 이전은
세 유지보수 시험 call site와 [S08 host 검증](../../tests/test_python_hardening_s08.py)의
별도 경로에서 수행한다. 원본 collector/fixture를 유지보수 API로 덮어쓰지 않았다.

## 4. Oracle과 비교 범위

수정 전 Oracle archive·유지보수 parent의 273개 관측은 원본과 동일하다.
원본 models 161·prewrite 26개는 수정 후에도 직접 모델/결과를 대조한다.
원본 decisions 70개는 READ-only shell과 가짜 semantic hash를 사용하므로, 실제
컴파일된 WRITE Skill과 일치하는 intent/policy/precondition hash를 제공하는 명시적
maintenance bridge로 기존 decision axes를 대조한다. 의도한 mismatch는 유지하며
원본 관측 bytes나 새로운 host 입력의 hash가 동일하다고 주장하지 않는다.
원본 generator의 구형 constructor를 조용히 패치하거나 자동 fallback하지 않는다.

실제 Oracle `write-gate.nso`·base contract/intent로는 정상 NSO/계약 bytes·payload/intent
hash와 WRITE_REQUESTED 레코드 hash를 그대로 확인한다. 정상 레코드 hash는
`sha256:0d8081b4c4a9cab59f3c08b24bd402516b36fce027fdb8fa0d17c97d6d4b982d`다.
정상 host는 정책/예약/저장/provider 각 1회다.

실제 Skill의 scope 누락·UNVERIFIED·timeout 30,000→30,001ms drift 관측은 Oracle의
ALLOWED와 달리 정책 조회 전에 거부한다. 새 계약의 evidence까지 모두 일치시켜도
이전 Skill 선언의 hash가 달라 거부한다. 실제 재컴파일+새 승인은 정상 허용하고
재컴파일 후 옛 승인 재사용은 기존 approval 검증으로 거부한다. 새 컴파일 NSO bytes와
intent hash도 원래 Oracle의 recompiled-approved 대조군과 비교한다.

이는 컴포넌트/모의 host 검증이며 실제 운영 침해·운영 exactly-once 또는 배포 완료의
근거가 아니다. Oracle·원본 corpus·생성기·fixture는 수정하지 않는다.

## 5. 시험·품질·traceability

[S08 시험](../../tests/test_python_hardening_s08.py)은 원본 model/prewrite·명시적 decision
bridge, canonical 오류·위조 metadata/hash·Scope/Skill/declared binding,
current policy·TTL ±1µs·호출 중 권한 변경, 실제 host 순서·S02 분기·재컴파일/승인을
검사한다. 정상 record hash와 실패 시 context version·CHECK·출력·멱등 map 보존도 확인한다.

첫 권위 있는 품질 실행은 테스트 import 경로 오류로 collection 중단(exit 2)됐다.
두 번째는 Guard까지 도달하기 전에 거부되는 잘못된 capability fixture 1개로 실패했다
(4,697 passed / 1 failed). 생성 가능한 READ 계약으로 fixture를 수정하고, 정책 port의
principal/decision 동시 변경에도 원래 요청 binding을 보존하는 검사를 보강해 세 번째 실행으로 재검증했다.
이전 실패는 보고서에 보존하고 통과 결과로 집계하지 않는다.

NSL-SEC-014/015, NSL-TOL-207, NSL-WRT-005/009/011에 TEST-PYH-08과 실제 selector를
추가했다. 기존 status·구현 Slice·SRS fingerprint는 유지한다.

세 번째 권위 있는 실행은 **4,699 passed / 0 failed**로 통과했다. 신규 S08 테스트는
**342개**다. Python statement **99.30%** (11,141/11,220), branch **98.15%**
(3,710/3,780)이며 architecture·performance·traceability/readiness·v0.1/v0.2
certification도 통과했다. v0.1 CONDITIONAL과 v0.2 CERTIFIED를 유지한다.
정확한 구현 SHA를 검증한
[CI run 49734502113](https://github.com/nurigitdev/2608_nsl/actions/runs/49734502113)의
attempt 1에서 두 job이 성공했다. 두 host 모두 **4,699 passed / 0 failed**다.

| 환경 | CPython | Statement | Branch |
| --- | --- | --- | --- |
| 로컬 Linux | 3.12.3 | 99.30% | 98.15% |
| Linux CI | 3.12.16 | 99.29% | 98.12% |
| Windows CI | 3.12.10 | 99.30% | 98.17% |

Windows wheel build/inspection과 유지된 S05 native backend qualification도 성공했다.
아티팩트 `16970410102`의 다운로드 ZIP SHA-256은
`7c1209323584d5560b4f080f6a1b1af2e41c1690e2b068dfaf4425d0666aeafd`이며 advertised digest와 같다.
별도 추출 파일은 ZIP 내부 원본 바이트와 모두 일치한다.

CI wheel SHA-256은
`a32eeb35675f921015d41e51df289542eef71d5ab670b5d7eaf301f55ac52efa`다.
65개 NSL 파일을 정확한 Git blob 또는 정확한 LF→CRLF Windows checkout 바이트와
대조했다. 원시 wheel 바이트를 변경하지 않았고 Git blob과의 raw identity를 일괄
주장하지 않는다. 두 runtime 의존성 선언·CI workflow·개발 의존성·NSL version은
기존과 같다. 이 wheel은 CI qualification 산출물이며 유지보수 릴리스/Platform 설치가 아니다.
품질 설정·임계치·제외 정책은 바꾸지 않았다. 새 Protocol 선언에는 기존 자동 제외 규칙을 사용한다.

## 6. 고정 기준과 운영 보류

clean `3100ccf` 분리 checkout의 parity 검사 **16개 gate PASS**를 확인했다.
`live_github=false`, `artifacts_verified=false`인 frozen 입력 보존 검사다. 새 Rust native
interop/커버리지·운영 acceptance를 대신하지 않는다. Oracle·parity lock·기존 Platform
artifact/admission을 보존한다.
R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치는 수행하지 않는다.

다음 Slice는 PYH-S09이며 이번에는 착수하지 않았다.
