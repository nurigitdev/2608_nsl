# PYH-S06 — 승인 재시도 바인딩의 선행 검증

작성일: 2026-12-16. 검증 ID: TEST-PYH-06.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `d87f46b9000b7acd8adb95c6efa52492eaee61c9`.
검증된 구현: `e77bd4d13584757274355586d0ac35a98f01030d`.
최종 근거: [기계 판독 검증 기록](python_hardening_s06_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P04만 수행한다.
PYH-S07 이후·새 버전 배포·Platform 설치·운영 접속은 포함하지 않는다.

## 1. 구조 검토와 구현 범위

[ApprovalSuspensionCoordinator](../../nsl/approval.py)가 요청/실행 identity와 v0.2
PreWriteEvidence를 검사하고, mutable ExecutionContext에 대기 상태를 반영한 뒤
CheckpointCoordinator.capture → CheckpointPort.save → ApprovalPort.publish를 호출한다.
CheckpointCoordinator는 capture 성공 시 버전을 증가시키며 외부 저장 수락 여부를
알 수 없다. 호출자가 주입한 checkpoint/publisher가 저장과 멱등 발행을 소유한다.
Core/Runtime에 파일·네트워크 접근이나 새 backend를 추가할 필요가 없다.

기존 `_stage_suspend`는 다른 요청 ID만 거부하고, 같은 ID의 payload/intent map을
덮어썼다. 이제 읽기 전용 `_validate_retry`가 두 map을 검사하고 통과한 뒤에만
기존 staging을 수행한다. 이 분리는 결함 수정의 일부이며 독립적인 구조 개편이나
공개 API 변경을 추가하지 않는다. 생성자·suspend 인자·반환형·wire schema는 그대로다.

## 2. 검증·오류·부분 실패 계약

```text
입력 port 타입 → 요청/실행 identity → 기존 v0.2 validation/eligibility
→ write node의 기존 요청 ID 대조
→ 같은 ID이면 payload와 write-intent binding 모두 원래 값과 일치
→ context staging → capture → save → publish → published=true
```

기존 binding ValueError 계약을 재사용한다. 새 진단 코드나 Rust 예외 이름을
Python 공개 API로 옮기지 않는다. 재시도 binding 누락/불일치는 고정 필드 경로
`$.checkpoint.payload_hashes_by_write_node` 또는
`$.checkpoint.write_intent_hashes_by_write_node`를 담은 ValueError다.
동적 node ID·요청/저장 값·고객 원문은 메시지에 넣지 않는다. 기존 identity,
PreWriteEvidence와 다른 요청 ID의 거부 순서를 보존한다. CLI는 기존
ValueError → CLI_VALIDATION_ERROR 경계를 사용한다.

이 검사는 write node에 이미 같은 요청 ID가 기록된 재시도에 적용된다.
처음 요청의 staging과 기존 node별 저장 구조를 바꾸지 않는다. 승인·WRITE
전체 정책이나 다른 node 간 ID의 전역 유일성을 이 Slice에서 새로 정의하지 않는다.

선행 거부 시 context 전체 직렬화 상태·버전·binding map·map 객체 identity·CHECK·
출력과 capture/save/publish 횟수가 보존된다. payload 검사 후 intent 검사도
완료하기 전에는 상태를 변경하지 않는다. 동일한 재시도는 기존처럼 새 checkpoint
버전으로 저장 후 같은 요청 ID로 발행한다. publisher가 멱등 발행을 보장한다.

capture/save/publish 이후의 오류에는 rollback을 적용하지 않았다. 저장/발행 전후
오류를 주입해 staged binding·증가한 버전을 보존하는지 검사한다. 실제 저장/발행이
수락된 뒤 ACK만 유실될 수 있으므로 오류를 미수락/미저장 증거로 해석하지 않는다.
자동 재시도는 추가하지 않았으며 호출자의 명시적 동일 재시도와 저장된 미발행
checkpoint의 restore → 재발행 경로를 유지한다. provider나 WRITE 실행 포트를
새로 연결하지 않는다.

## 3. 고정 Oracle 관측

원본 [생성기](../../rust/crates/nsl-runtime/tests/fixtures/generate_suspensions.py)를
독립 Oracle `28a949e` archive와 수정 전 Python에 각각 실행했다.
두 출력은 원래 기본 fixture 81개와 예외 fixture 8개 전체에 대해 byte-identical이다.
원본 생성기·fixture는 수정하지 않았다.

수정 후 기본 81개는 모두 같은 bytes다. NSL 0.1/0.2·IR 1.0/1.1의 정상 Result,
checkpoint/state·해시·동일 재시도·입력/검증 거부·save/publish 장애를 포함한다.
기본 TSV SHA-256은 `797df6995a7a5667bc389c63d8d915beab057579cc546e02d57fec55cb53cc90`다.

8개 명시적 차이는 두 버전 각각 changed-payload/changed-intent/missing-payload/
missing-intent다. 원래 Python은 두 번째 checkpoint v2 저장과 두 번째 발행까지
수행했다. 변경된 값은 뒤늦은 publisher 충돌로 실패했고 누락된 map은 덮어쓰고
재발행했다. 유지보수 구현은 두 번째 시도를 ValueError로 거부하며 v1·원래
저장/발행·호출자가 이미 누락시킨 상태를 보존한다. 이를 frozen Oracle의 수정이나
완전 동작 동일성으로 표현하지 않는다.

원본 예외 TSV SHA-256은
`1ca9d6ddbc8dc6fc1580eb52ce3d1016f682120db61404b5bd35683a2be6cf82`이며,
별도 수정 후 관측은
`32a13bb163ca3866e662767fefef970ee497f352de81c6233feae3630fb3bd7d`다.

## 4. 회귀·traceability

[S06 테스트](../../tests/test_python_hardening_s06.py)는 146개다. 두 IR 버전에서
published false/true, 기존 버전 1/2/10^40, 두 map의 누락/None/빈 문자열/다른 값/
합성 credential 값을 검사한다. 채워진 원본 checkpoint를 복원하여 Input·Context·
다중 frame·CHECK·출력·자원·다른 node binding·쓰기/멱등 기록의 보존을 확인한다.
원래 정상 재시도의 Result/checkpoint/state bytes도 직접 대조한다.

save-before/save-after/publish-before/publish-after의 수락 여부를 테스트 port로
구분하고, 실패 직후 잘못된 재시도는 추가 effect 0회인지, 동일 재시도는 정상인지
검사한다. 저장된 미발행 checkpoint의 프로세스 간 복구를 restore 경계로 검사하며,
실제 운영 저장/재시작 보장을 주장하지 않는다. 기존 validation/tenant 거부 우선순위도
보존한다.

NSL-APR-003/005/006, NSL-WRT-006/010, NSL-CTX-209에 TEST-PYH-06과 실제 selector를
추가했다. 기존 status·구현 Slice·SRS fingerprint는 유지한다. PYH-S07의 principal,
claim 직후 identity/version 검사는 변경하지 않았다.

## 5. 품질·CI·기준 보존

권위 있는 `.venv/bin/python tools/run_quality.py`를 한 번 실행해 **4,135 passed / 0 failed**를
확인했다. statement **99.29%** (11,062/11,141), branch **98.13%** (3,670/3,740)다.
architecture·performance·traceability/readiness·v0.1/v0.2 certification을 통과했다.
v0.1 CONDITIONAL과 v0.2 CERTIFIED를 유지한다. 정확한 코드 SHA를 검증한
[CI run 49681177543](https://github.com/nurigitdev/2608_nsl/actions/runs/49681177543)의
attempt 1에서 두 job이 성공했다. 각 host에서도 **4,135 passed / 0 failed**다.

| 환경 | CPython | Statement | Branch |
| --- | --- | --- | --- |
| 로컬 Linux | 3.12.3 | 99.29% | 98.13% |
| Linux CI | 3.12.16 | 99.28% | 98.10% |
| Windows CI | 3.12.10 | 99.30% | 98.16% |

Windows wheel build/inspection과 유지된 S05 native backend qualification도 성공했다.
아티팩트 `16946143719`의 다운로드 ZIP SHA-256은
`61e247ad7777c0006f02f2498cd3b728806481ab72b4162ffcf0c4f37f53c046`이며 advertised digest와 같다.
별도 추출 파일은 ZIP 내부의 원본 바이트와 모두 일치한다.

CI wheel SHA-256은
`3a598706ca46f58c09810548a8eab0b738893e31b6112695629e576d517cef7b`다.
wheel의 65개 NSL 파일을 정확한 Git blob 또는 정확한 LF→CRLF Windows checkout
바이트와 대조했다. 원시 wheel 바이트를 변경하지 않았으며 Git blob과의 raw
identity를 일괄 주장하지 않는다. 두 runtime 의존성 선언은 기존과 같다.
이 wheel은 CI qualification 산출물이며 유지보수 버전 릴리스나 Platform 설치가 아니다.
CI workflow·개발 의존성·NSL version도 이번 Slice에서 변경하지 않았다.

Oracle lock과 parity lock은 원본 hash를 유지한다. parity 검사는 maintenance HEAD가
아닌 `3100ccf`의 분리된 clean checkout에서 **16개 gate PASS**를 확인했다.
`live_github=false`, `artifacts_verified=false`인 동결 입력 보존 검사다.
새 native interop·Rust 커버리지 수집·운영 acceptance를 대신하지 않는다.

R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY와
Oracle·Rust parity lock·기존 corpus/Platform admission을 유지한다. 운영 접속,
보호된 설정 참조 해석, 설정 변경, Platform 가상환경 설치는 수행하지 않는다.

다음 Slice는 PYH-S07이며 이번에는 착수하지 않았다.
