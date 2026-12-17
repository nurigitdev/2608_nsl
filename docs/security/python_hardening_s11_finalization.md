# PYH-S11 — Controlled WRITE 종료 상태와 요약 실패의 증거 보존

작성일: 2026-12-17. 검증 ID: TEST-PYH-11.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `6e5f412a1466ee4fe009e9a1f9a1170b23f904d6`.
검증된 구현: `57312c7dd2d7e357c71907b42eabc659226b21d3`.
최종 근거: [기계 판독 검증 기록](python_hardening_s11_verification.json).
사용자가 [오류 결정안 A](python_hardening_s11_error_proposal.md)의 기존 실패 Result
반환을 승인했다. [수정 전 검토](python_hardening_s11_review.json)와 결정안은 승인 전
기록으로 보존한다. [계획](python_hardening_implementation_plan_v1_0.md)의 P09·R01만
수행하며 PYH-S12는 시작하지 않는다.

## 1. 구조 검토와 변경 경계

RuntimeEngine._result가 엄격한 ValidationSummary를 만들다가 실패하면 일반 unexpected
처리기가 다시 _failed → _result를 호출해 같은 ValueError를 발생시켰다. 결과는 반환되지
않았고 원래 CHECK·출력·계측은 내부 context에만 남았다. complete_controlled_execution은
검증 FAILED/UNKNOWN의 suffix를 생략하면서 최종 상태에는 원래 commit의 COMPLETED를 썼다.

Runtime의 결과 조립 경계에서 두 문제를 수정했다. runtime_models의 기존 Result·오류·
ValidationSummary 모델과 constructor는 유지한다. Core·compiler·S10 verifier·S02 준비
API·S08 정책/예약 순서와 의존성 방향을 유지하며 새 public exception/model은 없다.
기존 오류 Audit를 이미 조립된 Result에서 발행하는 helper를 두어 실패 결과를 다시
만들지 않는다. 이는 재시도·중복 Audit를 막는 수정에 필요한 이동이며 독립 리팩터링이 아니다.

## 2. Controlled WRITE 상태

| 실제 commit | 검증 | 최종 상태 | suffix/EMIT |
| --- | --- | --- | --- |
| COMMITTED | VERIFIED | COMPLETED | 실행 |
| COMMITTED | 원래 계약의 NOT_REQUESTED | COMPLETED | 실행 |
| COMMITTED | FAILED 또는 UNKNOWN | RECONCILIATION_REQUIRED | 생략 |
| NOT_COMMITTED | 없음 | FAILED | 생략 |
| UNKNOWN_COMMIT_STATE | 없음 | RECONCILIATION_REQUIRED | 생략 |

P09 자체의 Runtime error는 None이다. COMMITTED 사실, provider/business 식별자,
검증 status/reason/evidence와 승인 증거는 유지한다. completeness는 기존 context
규칙을 적용하므로 CHECK/출력이 있는 비-COMPLETED 결과는 PARTIAL이다.
검증 실패로 업무 rollback을 추론하거나 WRITE를 다시 호출하지 않는다.
NOT_REQUESTED의 원래 계약 admission은 S10이 수행하며, completion 컴포넌트의 모의
입력만으로 실제 계약이 검증됐다고 판정하지 않는다.

## 3. 요약 실패와 공개 Result

NSL 0.2/IR 1.1의 ValidationSummary 생성에서 TypeError/ValueError만 명시적으로 처리한다.
중복 CHECK ID·기존 상태·값을 수정하지 않고 원래 모든 CHECK/출력·resource counters를
보존한다. measurement sink에 도달한 기록도 유지한다.

- 정상 ordinary/pre-WRITE 종료 시도는 FAILED와 기존 NSL-E8001/RUNTIME 오류로 반환한다.
- 이미 실패 결과를 만들던 경우 원래 status/error/detail을 그대로 보존한다.
- 이미 COMMITTED인 Controlled WRITE의 최종 요약 실패는 RECONCILIATION_REQUIRED로
  반환하고 COMMITTED·approval·verification 증거와 실제 출력까지 유지한다.

새 요약 오류에는 안전한 고정 메시지 `Runtime validation summary could not be constructed.`와
기존 detail 필드의 `VALIDATION_SUMMARY_UNAVAILABLE`을 사용한다. 이는 새 NSL 진단 코드나
새 enum이 아니다. CHECK ID·값·ValueError 원문을 메시지에 넣지 않는다. 원래 오류가
존재하면 이 detail로 덮어쓰지 않는다.

Python Result의 validation은 None이다. 해당 detail을 가진 새 실패의 wire에서는
validation 필드를 생략하고 semantic view도 이를 따른다. 다른 1.1 선택 필드의 기존
null 표현은 유지한다. 다른 extension도 없는 ordinary 실패는 기존 그룹 인코딩 규칙에
따라 Result schema 1.0이며, write/approval 등이 있는 실패는 1.1이다. NSL 언어 버전과
Result schema 버전을 혼동하지 않는다. 정상 결과의 기존 bytes·hash는 유지한다.
계산 불가능한 요약을 ALL_PASS·NO_CHECK로 채우거나 CHECK ID를 deduplicate하지 않는다.

요약 생성은 한 번만 시도한다. 새 실패 뒤 EXECUTION_COMPLETED를 발행하지 않으며
EXECUTION_FAILED를 한 번 발행한다. 기존 업무/권한/tool/resource 오류를 만드는 경우에도
원래 오류 이벤트를 중복 발행하지 않는다. 실제 Worker 시험은 원래 두 CHECK/출력과
READ 1회를 보존한 FAILED Result와 FAILED terminal progress를 확인한다. measurement
sink 보존은 원래 요약 관측의 별도 대조로 확인한다.
새 WRITE·READ·claim·예약·Checkpoint 저장 또는 자동 재시도는 추가하지 않는다.

## 4. 고정 Oracle 대조와 차이

Oracle `28a949ec96581cbdc52c8133527b23bb5b72ee0a`에서 원래 생성기로 ordinary/pre-WRITE
246개·반복 요약 12개·전체 Controlled WRITE 5개를 대조한다. 원본 생성기·TSV·manifest·
코퍼스는 보존한다. 수정 전 요약 12개 및 별도 trace 12개와 terminal 컴포넌트 6개는
현재 Python과 Oracle의 관측이 같았다.

| 관측군 | 전체 | 수정 후 원본 일치 | 명시적 차이 |
| --- | ---: | ---: | --- |
| ordinary/pre-WRITE 전체 | 246 | 246 | 없음, 전체 파일 bytes·SHA-256 동일 |
| 0/1/2/3회 반복 요약 | 12 | 8 | NSL 0.2 ordinary/prefix의 2/3회, 네 ValueError를 증거 보존 FAILED Result로 반환 |
| 전체 Controlled WRITE | 5 | 3 | 검증 FAILED/UNKNOWN 두 경우의 status·completeness만 변경 |

총 263개 중 257개 관측은 원본 bytes와 같고 여섯 차이를 따로 기록한다. 네 요약 실패의
authority·READ 요청·계측·clock 관측은 원본과 같고 원래 2/3개의 CHECK·출력을 유지한다.
두 WRITE 종료 차이도 요청/결과 내구성 레코드·검증 evidence·호출 수·journal을 유지한다.

전체 WRITE 시험은 별도 명시적 maintenance host를 쓴다. S08의 실제 현재 계약·정책
검증 후 예약하고 S02의 CREATED 준비로 실행하며 S10에 그 원래 요청을 전달한다.
원래 generator를 monkeypatch하거나 legacy API fallback을 추가하지 않는다.
각 전체 시나리오의 초기 모의 WRITE는 1회이고 자동 재시도는 0회다. 실제 운영 승인,
provider·내구성 저장소나 배포 검증 완료를 뜻하지 않는다.

추가 경계는 원래 오류/status/detail 보존, 엄격한 summary constructor 거부,
COMMITTED/NOT_COMMITTED/UNKNOWN_COMMIT_STATE에서의 요약 실패, S10 stale reason 보존,
새 unavailable detail과 기존 null wire의 구분, 실제 Worker의 실패 전달을 포함한다.

## 5. 품질과 CI

첫 전체 실행은 6,054 passed / 6 failed였다. 네 건은 새 시험의 envelope 계층 참조 오류,
두 건은 기존 Project 시험의 이전 COMPLETED 기대값이었다. 시험을 수정하고 실제 Worker
경계를 추가했다. 두 번째는 6,060 passed / 1 failed였다. Worker fixture가 선언된 보조
READ 계약을 빠뜨려 preflight에서 거부된 원인을 확인하고 해당 fixture 계약을 등록했다.
세 번째·네 번째 실행도 6,060 passed / 1 failed였다. 원본 TSV가 NSO 외에 별도 열로
실행 한도를 적용하는데 Worker fixture가 원래 NSO의 더 작은 한도를 쓴 것이 원인이었다.
고정 시계를 명시하고 원래 실행 한도를 적용해 기록된 semantic hash와 일치하는지
확인했다. 생산 규칙·한도는 완화하지 않았다. 실패 실행과 coverage도 근거에 남긴다.

다섯 번째 전체 실행은 6,061 passed / 0 failed이며 새 시험은 59개다.
로컬 statement 99.30%·branch 98.21%다. 같은 구현 SHA의 Linux/Windows CI와
Windows wheel 검증도 통과했다.
기준 99%/98%·분모·제외 정책·CI workflow·crypto dependency·NSL 버전 0.2.1은 유지한다.
기존 v0.1 CONDITIONAL을 임의 완료로 바꾸지 않는다. 새 유지보수 버전 후보는 S19에 남긴다.

| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 6,061 | 99.30% | 98.21% |
| Linux CPython 3.12.16 | 6,061 | 99.29% | 98.19% |
| Windows CPython 3.12.10 | 6,061 | 99.31% | 98.24% |

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/49977730646)의 두 job 모두 success다.
architecture CERTIFIED·performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존
2 PARTIAL·1 PLANNED를 남긴 CONDITIONAL이다. S05 native crypto qualification도
각 환경의 승인 wheel·native 파일 hash와 일치했다.

Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`4f3569cc62b057baa5f2d100e89245d712c8c0201dc8d9f2af5cb809f7bc7d56`.
artifact ZIP의 advertised digest와 실제 다운로드 SHA-256이 같고 해제한 파일 전체도
원본 ZIP과 대조했다. wheel의 65개 NSL 파일을 구현 Git blob 또는 정확한 LF→CRLF
checkout projection으로 검증했다. 원시 bytes가 전부 Git과 같다는 주장은 하지 않는다.
이 wheel은 CI 검증용이며 Platform에 설치하거나 기존 admission을 갱신하지 않는다.

## 6. 동결과 운영 보류

별도 clean `3100ccf58ff70658e3bc08f4670af2f9895ad8ae` checkout에서 lock의 16개 게이트가
PASS임을 확인했다. 로컬 lock 검사이며 실시간 GitHub·과거 artifact 재검증이나 새 Rust
coverage 측정은 아니다. Oracle lock·Rust parity lock·Cargo.lock·원본 snapshot/admission은 유지한다.

R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치는 수행하지 않는다.
