# PYH-S12 — WRITE Replay 전체 식별자·업무 참조 결합

작성일: 2026-12-17. 검증 ID: TEST-PYH-12.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `dabdb474c3bc71cef89f779e2614bc90b684953b`.
검증된 구현: `7c301345709b85be969284628b6e732162896cca`.
최종 근거: [기계 판독 검증 기록](python_hardening_s12_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P13만 수행한다.
PYH-S13 이후·배포·Platform 설치·운영 접속은 포함하지 않는다.

## 1. 구조와 검증 경계

write_replay는 bundle/source identity와 각 snapshot을 소유하고 write_replay_execution은
기록된 호출·결과를 소비한다. 기존 composer/loader는 공통 source 필드만 확인했고
request/commit/verification 사이의 invocation·tool·business reference가 빠져 있었다.
세션은 임의로 전달된 materialized evidence의 검증 결과를 먼저 노출할 수 있었다.

기존 lifecycle 검증에 순수 관계 검증을 추가하고 저장 전·로딩 후·ready factory에서
재사용한다. 기존 의존 방향 안에서 구현하며 새 package·port·외부 조회·public 필수
인자·진단 코드는 없다. 기존 보호 Snapshot Store·요청/결과 모델·hash 규칙을 사용한다.
현재 principal 검사도 기존 nsl:replay:read·verified·tenant 규칙을 재사용한다.

## 2. 결합 규칙과 부작용 순서

```text
source identity ↔ approval/request/common outcome identity
→ requested-record SHA-256 ↔ original request
→ request ↔ commit의 전체 9개 식별자
→ COMMITTED의 verification ↔ commit 전체 식별자·업무 참조
→ 유효한 lifecycle만 snapshot put/seal
```

request/commit 사이의 tenant·business operation·invocation·node·tool·idempotency key·
payload hash·approval request·write-intent hash 전체를 대조한다. requested-record hash는
execution·contract hash·precondition evidence·requested_at도 묶는다. COMMITTED에서는
verification의 같은 9개 식별자와 business_reference를 commit과 대조한다. commit의
reference가 None이어도 거부한다. VERIFIED/FAILED/UNKNOWN/NOT_REQUESTED 모두 동일하다.
NOT_COMMITTED/UNKNOWN_COMMIT_STATE에는 verification을 허용하지 않으며 REJECTED approval은
단일 approval record만 허용한다. 승인된 WRITE에는 request/outcome/idempotency가 필수다.

불일치는 snapshot put·seal·ID 소비 전에 거부한다. 신규 결합 오류에는 기존
WriteReplayError와 `$.commit_outcome.identity.invocation_id`,
`$.verification_outcome.business_reference` 같은 고정 필드 경로를 쓴다. 실제 값·업무
참조를 메시지에 넣지 않는다. 기존 오류 우선순위·타입 오류도 유지하며 session 계층은
기존 ReplaySideEffectError로 전달한다. backend 오류를 일반 binding 오류로 덮지 않는다.

## 3. 로딩과 세션 재검증

Loader는 보호 store의 현재 principal·scope·tenant·TTL·독립 무결성 검사를 거친 뒤 모든
lifecycle 관계를 다시 검증한다. snapshot별 hash와 manifest를 올바르게 다시 만든
서로 다른 증거도 관계가 어긋나면 세션에 도달하지 못한다.

RehydratedWriteReplayEvidence의 기존 네 positional 값은 유지한다. Loader가 원래
bundle source identity를 private keyword-only `_source_identity`에 보존한다. 이 내부
앵커는 repr/equality에 포함하지 않으며 dataclass replace 시 보존돼, approval semantic
hash만 바뀐 증거도 ready factory에서 거부한다. Materialized evidence의 내부 metadata이며
기존 snapshot/record/manifest wire나 그 hash material에 추가하지 않는다.

ReplayWriteSession·ReplayControlEvidenceProvider·RecordedWriteReplayExecutor가 증거를
노출하거나 소비하기 전에 순수 검증을 수행한다. open()은 원래 bundle 앵커와 loader가
반환한 앵커/실제 값을 대조하고 현재 access를 loader 호출 전후에 확인한다. 반환 타입·
교차 tenant·scope 회수와 다른 bundle의 self-consistent 값도 거부한다.

기존 네 값으로 직접 만든 unanchored evidence도 모든 레코드 간 관계를 검사한다.
이 직접 생성 경로는 trusted in-memory/test 경계이며 원래 bundle 접근 권한·출처의
인증을 대신하지 않는다. 원래 bundle을 검증하는 공개 진입점은 open(bundle, loader,
principal)이다. 새 Live provider 인자/필드나 default delegate는 없다.

Replay의 WRITE 호출은 기록된 exchange만 소비한다. Live WRITE·재예약·승인 claim·새
증거 저장·자동 WRITE 재시도는 0회다. 로딩 후 검증에 실패해도 기존 저장 레코드를
변경하지 않는다. 시험의 과거 증거 fixture 생성과 Replay 중 새 쓰기를 구분한다.

## 4. 고정 Oracle 대조

고정 Oracle `28a949ec96581cbdc52c8133527b23bb5b72ee0a`와 수정 전 Python에서 원래
생성기를 실행해 111개 JSONL 관측 전체의 bytes·SHA-256이 원본과 같음을 확인했다.
원래 생성기·코퍼스·manifest는 보존한다. 수정 후에도 같은 생성기를 그대로 실행한다.

| 원래 분류 | 전체 | 수정 후 대조 |
| --- | ---: | --- |
| lifecycle | 56 | 각 행 bytes 동일: REJECTED, 3 commit 상태, 4 verification 상태, 보호 분류·보존기간·µs |
| 기존 binding-reject | 36 | 각 행 bytes 동일 |
| strict executor | 10 | 각 행 bytes 동일: 0/1/63/64/65, 중복·순서·미소비·실패 후 재시도 |
| 원래 approved-binding | 9 | 동일 입력을 저장 전 거부, snapshot put·seal·live WRITE 0회 |

9개 차이는 request invocation/tool 2개, commit invocation/tool 2개, verification
invocation/tool/reference 3개, 다른/없는 commit reference 2개다. 원본의 허용·저장 관측은
덮어쓰지 않는다. 현재 생성기는 실제 acceptance에서 kind를 계산하므로 이 9개는
binding-reject로 분류된다. 입력·name·정적 거부 경로는 그대로이며 분류 라벨과 expected
관측의 변경을 따로 기록한다. 나머지 102개는 원래 JSONL 행 bytes와 같다.

추가 경계는 commit 9개 필드×3 상태, verification 9개 필드×4 상태, 모든 검증 상태의
업무 참조, request hash의 추가 metadata, 유효한 hash를 가진 변조된 저장 내용,
3개 ready factory의 변조 거부, dataclass replace의 source 앵커, loader 반환값 교체·
잘못된 타입·콜백 중 scope 회수를 포함한다. 기존 보호·무결성·미소비 호출 검증도 유지한다.
합성 Vault는 실제 운영 암호화·DB 내구성·운영 권한 검증의 근거로 사용하지 않는다.

## 5. 품질·CI

첫 전체 실행은 6,311 passed / 9 failed였다. 새 비교기가 거부 후 생성기의 동적 kind
라벨까지 원래 approved-binding과 같아야 한다고 판정한 시험 오류였다. 입력/정적
metadata와 새 거부 경로·저장 0회를 대조하도록 수정했고 생산 코드는 완화하지 않았다.
두 번째 전체 실행은 6,320 passed / 0 failed이며 새 경계 시험은 259개다.
로컬 Python statement 99.28%·branch 98.18%다. 같은 구현 SHA의 Linux/Windows CI와
Windows wheel 검증도 통과했다. 기준 99%/98%·분모·제외 정책·CI workflow·crypto
의존성·NSL 버전 0.2.1은 유지한다. 새 유지보수 버전 후보는 S19에 남긴다.

| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 6,320 | 99.28% | 98.18% |
| Linux CPython 3.12.16 | 6,320 | 99.28% | 98.15% |
| Windows CPython 3.12.10 | 6,320 | 99.29% | 98.20% |

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/49983799721)의 두 job 모두 success다.
architecture CERTIFIED·performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존
2 PARTIAL·1 PLANNED를 남긴 CONDITIONAL이다. S05 native crypto qualification도
각 환경의 승인 wheel·native 파일 hash와 일치했다.

Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`8a77be8065d879ca918968f37ea816a908591fc8d04e70316a1a33a9ea911228`.
artifact ZIP의 advertised digest와 실제 다운로드 SHA-256이 같고 해제한 파일 전체도
원본 ZIP과 대조했다. wheel의 65개 NSL 파일을 구현 Git blob 또는 정확한 LF→CRLF
checkout projection으로 확인했다. 원시 bytes가 전부 Git과 같다는 주장은 하지 않는다.
이 wheel은 CI 검증용이며 Platform 설치나 기존 admission 갱신은 하지 않는다.

## 6. 동결·운영 보류

별도 clean `3100ccf58ff70658e3bc08f4670af2f9895ad8ae` checkout에서 lock의 16개 게이트가
PASS임을 확인했다. 로컬 lock 검사이며 실시간 GitHub·과거 artifact 재검증이나 새 Rust
coverage 측정은 아니다. Oracle lock·Rust parity lock·Cargo.lock·snapshot/admission은 유지한다.

R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치는 수행하지 않는다.
