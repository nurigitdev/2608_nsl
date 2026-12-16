# PYH-S07 — Resume principal·claim 바인딩 검증

작성일: 2026-12-16. 검증 ID: TEST-PYH-07.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `97d685e419b1e46adfd03e7e7c7cf6e0a5a489f3`.
검증된 구현: `e978b0302c80c24525dc9606197f3e5799712559`.
최종 근거: [기계 판독 검증 기록](python_hardening_s07_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P05만 수행한다.
PYH-S08 이후·새 버전 배포·Platform 설치·운영 접속은 포함하지 않는다.

## 1. 구조 검토와 변경 범위

[ApprovalResumeCoordinator](../../nsl/approval.py)는 token/request와 입력 port를
검사한 뒤 ResumeCheckpointPort.claim → CheckpointCoordinator.restore → 승인 proof와
현재 payload/intent 검증 → release/consume를 소유한다. 원자적인 claim 획득·최신
버전·동시 소유·중복 consume 거부는 주입된 저장 adapter의 책임이다. Runtime이
파일·DB·네트워크를 직접 다루지 않는다.

기존 restore는 execution/business와 Skill/runtime binding을 검사하지만 token 버전은
알지 못한다. 현재 principal의 구조·검증 상태를 claim 전에 검사하는 경계도 없었다.
이번 변경은 coordinator에 선행 검사만 추가하며 기존 security/checkpoint 검증을
재사용한다. 별도 refactor, 공개 생성자/인자/반환형/port 변경은 없다.
PYH-S06의 승인 재시도 staging/capture/save/publish 경계는 수정하지 않았다.

## 2. 실행·오류·정리 계약

```text
기존 입력 계약·token/request identity
→ 현재 principal.validate(require_verified=True)
→ 원래 token execution/version/claim ID로 claim
→ 반환 객체·execution/business/version을 token과 즉시 대조
→ 기존 restore·승인 integrity/binding/TTL·현재 payload/intent 대조
→ 기존 release/consume 분기
```

principal에는 기존 ExecutionPrincipal.validate를 사용한다. 잘못된 구조·UNVERIFIED·
credential material은 기존 AuthorizationError이며 claim·restore·proof·clock 호출은
0회다. principal 타입이 잘못되면 기존 ExecutionSecurityContext의 TypeError로
거부한다. token/request identity와 입력 계약 오류의 기존 우선순위를 유지한다.
resume API에는 development 환경 우회나 새 권한 scope 정책을 추가하지 않는다.

claim 반환 객체가 ExecutionCheckpoint가 아니거나 execution/business/version이
일치하지 않으면 기존 CheckpointError를 사용한다. 버전은 기존 모델처럼 bool/float
alias를 허용하지 않는다. 메시지는 `$.checkpoint` 또는 `$.execution_id`,
`$.business_operation_id`, `$.checkpoint_version`과 고정 설명만 담는다.
실제 반환 식별자·payload·principal 원문을 삽입하지 않는다. execution/business
오류의 기존 Python 타입·필드 경로도 유지한다. 새로운 NSL 진단 코드는 없다.

불일치 시 restore·proof·두 clock·consume는 0회이며, **반환된 checkpoint의 identity가
아닌 원래 획득에 사용한 token execution/version/claim ID로 release**한다.
정상 승인, REJECTED·만료의 consume, 잘못된 proof·payload/intent의 release 분기는
기존과 같다. claim 소비가 WRITE 실행 허가 전체를 뜻하지는 않는다.

검증/restore 예외 뒤 release가 실패하면 최초 예외 객체·타입·메시지를 그대로
다시 던지고 정리 예외를 Python의 명시적 `__cause__` 체인에 남긴다. 원래는
release 예외가 최상위 오류를 덮었다. 새 wrapper/ExceptionGroup·결과 필드·오류 코드를
추가하지 않는다. 직접 component 호출자는 예외 체인으로 정리 실패를 관측할 수 있다.
CheckpointError/AuthorizationError는 기존 RuntimeError 계열이고 CLI resume의
기존 CLIExecutionError 변환을 유지한다. 최초 오류가 OSError이면 기존 CLI I/O 오류
변환을 따른다. cleanup 오류로 최초 오류의 분류를 교체하지 않는다. 공개 응답에 raw traceback/정리 원문을
새로 추가하지 않는다.

release 호출이 실패한 사실만으로 해제를 성공으로 판정하거나 다시 시도하지 않는다.
테스트 port가 수락 전 실패하면 LIVE, 수락 후 ACK 유실이면 AVAILABLE인 상태를
보존한다. claim 자체가 반환 전에 실패하거나 consume가 실패한 경우도 기존 계약을
유지하며, 오류만으로 미수락을 추론해 release·consume·WRITE를 자동 재시도하지 않는다.
이번 Slice는 async cancellation/timeout의 새 정책이나 실제 운영 저장 보장을 정의하지 않는다.

## 3. 원본 Oracle과 명시적 차이

원본 [생성기](../../rust/crates/nsl-runtime/tests/fixtures/generate_resumes.py)를
독립 Oracle `28a949e` archive와 수정 전 Python에서 실행했다. 기본 관측 124개와
예외 관측 6개 모두 원본 TSV와 byte-identical이다. 원본 생성기·fixture는 보존했다.

- 원본 기본 TSV SHA-256:
  `f23008543293a31c0b4c3f4961bfd02781c3a9556209970ce71a62f057f031b9`.
- 원본 예외 TSV SHA-256:
  `4fa1ee2a5d589aa2c66f2e55f6c84152ed8acc6c387ff38528174b745f45e5ea`.

수정 후 기본 124개 중 **120개는 전체 bytes가 동일**하다. NSL 0.1/0.2·IR 1.0/1.1의
정상 복원 상태·checkpoint/해시·증거/TTL·잘못된 바인딩·중복/재시도·claim/consume
장애를 포함한다. 4개 `error-release-before/after`는 store 상태·호출 순서/횟수를
보존하면서 최상위 RuntimeError(cleanup) 대신 최초 OSError(verifier)를 반환한다.
정리 오류는 예외 체인에 보존하며 wire에 새 필드를 추가하지 않는다.

예외 6개는 두 버전 각각 principal-unverified/principal-actor/returned-version이다.
기존 Python의 consume 성공을 선행 거부로 바꿨다. 잘못된 principal은 claim 0회,
반환 버전 불일치는 claim/release만 수행하고 restore/proof/clock/consume 0회다.
execution/business 불일치는 원래도 거부됐으며 새로운 허용 공백으로 집계하지 않는다.

별도 수정 후 기본/예외 TSV의 SHA-256은 각각
`253f7584ed289b906e8ffaa0d86a2dbadd22163aad3318f840cca50accc46bf1`,
`c879ee53c5d1e721e488b401b974beda81e8220a5bd9e20f235224bfd6f8b4d0`다.
이 유지보수 차이를 frozen Oracle 수정이나 완전 동작 동일성으로 표현하지 않는다.

## 4. 회귀·traceability

[S07 테스트](../../tests/test_python_hardening_s07.py)는 **222개**다. 원본 130개를 각각 재구성해
결과/상태 bytes·store 상태·호출 순서/횟수를 대조한다. 추가 경계는 malformed/
UNVERIFIED/credential principal·wrong type, 세 identity field와 release 전후 장애,
버전 None/bool/float/음수/0/2/10^40, 잘못된 반환 객체, restore/verifier/clock의
최초 오류와 cleanup cause, 유효 SERVICE principal과 token 우선순위를 포함한다.

실제로 yield하는 atomic 모의 claim을 이용해 두 coroutine의 동시 resume에서
restore/proof/clock/consume가 각 1회인지와 완료 후 duplicate 거부를 검증한다.
실제 provider 또는 operating persistence 포트는 주입하지 않는다.

NSL-SEC-012, NSL-APR-009/010/011/012/013, NSL-CTX-207/209에 TEST-PYH-07과 실제
selector를 연결한다. 기존 status·구현 Slice·SRS fingerprint와 v0.1 CONDITIONAL은
유지한다. PYH-S08의 현재 WRITE 권한·Skill/계약 바인딩은 변경하지 않았다.

## 5. 품질·CI·기준 보존

권위 있는 `.venv/bin/python tools/run_quality.py`를 한 번 실행해 **4,357 passed / 0 failed**를
확인했다. statement **99.29%** (11,074/11,153), branch **98.13%** (3,676/3,746)다.
architecture·performance·traceability/readiness·v0.1/v0.2 certification을 통과했다.
v0.1 CONDITIONAL과 v0.2 CERTIFIED를 유지한다. 정확한 코드 SHA를 검증한
[CI run 49688560058](https://github.com/nurigitdev/2608_nsl/actions/runs/49688560058)의
attempt 1에서 두 job이 성공했다. 각 host에서도 **4,357 passed / 0 failed**다.

| 환경 | CPython | Statement | Branch |
| --- | --- | --- | --- |
| 로컬 Linux | 3.12.3 | 99.29% | 98.13% |
| Linux CI | 3.12.16 | 99.28% | 98.10% |
| Windows CI | 3.12.10 | 99.30% | 98.16% |

Windows wheel build/inspection과 유지된 S05 native backend qualification도 성공했다.
아티팩트 `16949786334`의 다운로드 ZIP SHA-256은
`9d3bd007e52e70fec59305c397d3461e66517cc2b8c680e1f909fe1fd514c448`이며 advertised digest와 같다.
별도 추출 파일은 ZIP 내부 원본 바이트와 모두 일치한다.

CI wheel SHA-256은
`0c17eb0a7b32c7ed332168cfbebf010ff27a0c127809b7743cf089326c32b12e`다.
65개 NSL 파일을 정확한 Git blob 또는 정확한 LF→CRLF Windows checkout 바이트와
대조했다. 원시 wheel 바이트를 변경하지 않았으며 Git blob과의 raw identity를 일괄
주장하지 않는다. 두 runtime 의존성 선언은 기존과 같다. 이 wheel은 CI qualification
산출물이며 유지보수 버전 릴리스나 Platform 설치가 아니다. CI workflow·개발 의존성·
NSL version은 이번 Slice에서 변경하지 않았다.

Oracle lock·parity lock은 보존한다. parity 검사는 `3100ccf`의 clean 분리 checkout에서
수행해 **16개 gate PASS**를 확인했다. `live_github=false`,
`artifacts_verified=false`인 frozen 입력 보존 검사다. 새 native interop·Rust 커버리지 수집·운영
acceptance를 대신하지 않는다.

R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 가상환경 설치는 수행하지 않는다.

다음 Slice는 PYH-S08이며 이번에는 착수하지 않았다.
