# PYH-S14 — 전체 process deadline과 정리 소유권

작성일: 2026-12-18. 검증 ID: TEST-PYH-14.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `3a72d21ac9575e38f68a63f90a55299756a67991`.
검증된 최종 구현: `169c605e27abe4bd934536a6e2ab59968a3acb99`.
최종 근거: [기계 판독 검증 기록](python_hardening_s14_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P15만 수행한다.
PYH-S15 이후·운영 전환·Platform 설치는 포함하지 않는다.

## 1. 승인과 구조 검토

[결정안 A](python_hardening_s14_process_api_proposal.md)는 2026-12-18 사용자 답변으로
승인됐다. 원래 [수정 전 관측·검토](python_hardening_s14_review.json)는 당시의
AWAITING_API_DECISION 상태와 해시를 그대로 보존한다. Rust의 과거 승인을 Python의
승인으로 대신하지 않는다. 기존 코드의 소유권·호출자·mutable state·시험 seam을 검토했다.
별도의 동작 보존 refactor가 아니라 전체 deadline 버그 수정의 일부로 감독 상태를 분리했다.

`process_isolation.py`가 spawn·opaque bytes·프레임·직접 자식 수거를 소유한다.
CLI 어댑터만 이 경계를 사용하며 Runtime 커널·Worker·Core에 process/thread 의존을
추가하지 않는다. 새 외부 의존성·버전·NSL 진단 코드는 없다. threading import는
이 감독 모듈에만 architecture allowlist로 허용한다.

## 2. 실행 deadline과 결과

입력 타입·기존 8 MiB 한도를 먼저 검증한다. 이어 monotonic deadline을 한 번 만들고
context/pipe 준비·spawn의 입력 직렬화와 전달·완전한 frame 수신·직접 자식 종료 확인까지
같은 예산으로 감시한다. 모니터가 Ready를 받은 뒤에도 now < deadline을 다시 검사한다.
정확히 deadline인 경계와 늦은 projection은 TIMED_OUT이며 늦은 payload를 공개하지 않는다.
frame을 먼저 받았어도 자식 종료가 늦으면 COMPLETED가 될 수 없다.

막힐 수 있는 start와 부분 프레임 read는 daemon exchange thread가 소유한다.
수신 준비는 공개 Connection.poll()로 짧게 기다리며 취소를 확인한다. 아직 데이터가 없는
Windows 파이프에서 무기한 recv_bytes를 먼저 시작하지 않는다. 자식 종료와 마지막 frame이
경쟁하면 종료 확인 후 한 번 더 readiness를 확인해 남은 frame을 읽는다. 실행 대기는
남은 deadline만 기다린다. child entry도 target 진입 전에 deadline을 확인한다. 지연된
시작이 뒤늦게 끝나도 만료 후 target을 의도적으로 실행하지 않는다. 신뢰된 Python callable을
기존 multiprocessing spawn으로 호출하는 경계이며, untrusted Python 실행 sandbox는 아니다.

기존 네 positional 결과 필드·COMPLETED/TARGET_ERROR/CRASHED/TIMED_OUT/PROTOCOL_ERROR와
ISOLATED_RUNTIME_* code를 유지한다. input/config의 TypeError/ValueError, 제한 안에서
관측한 시작 실패의 ProcessIsolationError도 유지한다. CLI의 시작 실패는 기존처럼
CLI_INTERNAL_ERROR / exit 70이며 안전한 cleanup 증거만 추가한다. 새 오류로 바꾸지 않는다.
정상 CLI Result JSON과 정상 isolation status/exit_code projection은 같다.

## 3. 별도 cleanup 예산과 미완료 자원

ProcessIsolatedRuntime와 run_isolated_cli에 선택적 keyword-only
`cleanup_timeout_ms=5_000`을 추가했다. 1~2,147,483,647ms의 정수만 허용한다.
실행 예산과 별도이므로 전체 호출 관측에는 실행 시간 뒤 정리 시간이 더해질 수 있다.
이미 제한 안에 종료를 확인한 실행의 결과는 별도 cleanup 실패와 구분한다.

ProcessCleanup은 startup 완료·child 시작·terminate/kill 시도·확인된 reap·자원 해제·
cleanup timeout·raw exit code·고정 오류 종류를 담는 immutable 관측이다. backend 문구나
payload는 넣지 않는다. 오류와 timeout 관측은 후속 정리가 성공해도 지우지 않는다.
`is_complete`는 모든 자원이 해제되고 timeout/오류가 없을 때만 True다.

IsolatedProcessResult의 선택적 keyword-only cleanup/cleanup_handle은 원래 네 필드와
분리된다. 보조 metadata는 기존 네 필드 equality를 바꾸지 않으며 dataclass 전체 투영에는
추가된다. 미완료 자원이 있으면 opaque ProcessCleanupHandle이 필수다. handle repr에는
대상·입력·OS 상세를 노출하지 않고 deepcopy도 같은 소유권을 유지한다.
`handle.finish(timeout_ms=...)`는 정리만 이어가며 Runtime/target/provider를 호출하지 않는다.

동기 process lock은 종료 확인과 terminate/kill/reap 사이의 경쟁을 막는다. 보조 cleanup
thread의 host 호출이 막혀도 호출자는 별도 예산만 기다린다. 미완료 startup/read/child를
해제했다고 표시하지 않는다. pending_process_cleanups()는 미완료 handle의 명시적 host
목록이며 폐기된 반환 wrapper 뒤에도 자원 소유권을 보존한다. 해제된 항목은 조회/finish 때
제거한다. 이는 마지막 결과를 전역에 덮어쓰는 방식이 아니며 여러 미완료 세션을 보존한다.

CLI Python 반환/예외도 cleanup과 handle을 보존한다. 명령행 오류 JSON과 비정상 cleanup의
isolation metadata에는 안전한 관측만 실어 handle을 직렬화하지 않는다. 프로세스가 계속
실행되는 host는 pending handle을 조회해 정리를 이어가야 한다. OS가 막힌 작업을 선점해
중단했다거나 프로세스 트리 전체를 sandbox/reap한다고 주장하지 않는다. CLI 인터프리터의
OS 종료까지 별도 강제 보장하는 범위도 아니다.

정리 상태가 원래 TIMED_OUT을 COMPLETED/CRASHED로 덮지 않는다. timeout/kill/exit code를
업무 commit 판정으로 사용하지 않는다. 실행·WRITE 자동 재시도는 0회다.

## 4. Oracle와 경계 대조

Oracle 28a949e의 독립 archive 두 개에서 원래 generator를 실행했다. 프레임 40개·spawn
6개·설정 10개의 총 56개 관측이 원본 bytes·SHA-256과 같고 수정 전후 Python도 같다.
원래 frame classifier의 순서와 생성기·코퍼스·manifest·probe는 수정하지 않는다.

원래 지연 종료 관측은 1,500ms 제한에 Oracle 두 번에서 3,218.73/3,217.96ms,
수정 전 Python에서 3,164.57ms 뒤 COMPLETED를 반환했다. 수정 후에는 같은 원래 probe에서
1,503.63ms 뒤 TIMED_OUT / payload 없음으로 반환했다. 이 초과분은 별도 자식 정리까지
포함한 실측이며 deadline 자체를 늘린 값이 아니다. 원래 허용 관측은 보존한다.

별도 maintenance probe는 정상·지연 종료의 전체 cleanup 관측과 확인된 수거를 기록한다.
결정적 시험은 start/input/output/exit/projection의 직전·정확·직후, 누적 시간과 늦은 Ready,
실제 0/1/8 MiB−1/8 MiB 전송, 부분 수신·시작/setup 지연·종료 지연, crash·malformed·초과
frame, terminate/kill/reap/close/thread 오류, 미완료 소유권·명시적 정리 연속 실행을 확인한다.
이 합성 포트·loopback 자식 시험을 운영 provider·OS sandbox 보안 실증으로 사용하지 않는다.

## 5. 품질·운영 보류

첫 전체 실행은 6,572 passed / 1 failed였다. 기존 CLI 모의 응답 1개에 새 선택적 cleanup
필드를 추가하고 경계 시험 2개를 보강해 두 번째 실행에서 6,575 passed를 확인했다.
최종 검토에서 시작 실패의 CLI 매핑을 넓힌 부분을 기존 ProcessIsolationError /
CLI_INTERNAL_ERROR로 되돌렸다. 세 번째 전체 실행도 6,575 passed / 실패 0건이며
Python statement 99.30%·branch 98.19%다. Linux/Windows CI는 같은 구현 SHA로 검증한다.
첫 구현 e2c1f00의 Linux CI는 통과했지만 Windows의 50ms timeout 시험은 자식 수거 뒤
수신 작업이 끝나지 않아 5초 정리 예산을 소진했다(6,574 passed / 1 failed). TIMED_OUT과
미완료 handle은 보존됐고 해제 완료를 허위로 보고하지 않았다. 이 실패는 보존한다.

새 OS 전용 취소 API나 예산 확대 없이 공개 poll 기반의 readiness/취소 경계와 종료 직후
마지막 frame 처리 경계를 보강했다. 기존 실제 수거 assertion은 유지하며 새 시험 5개를
추가했다. 네 번째 전체 실행은 6,580개 통과였다. 수신 직후 취소 등 추가 경계 후 다섯 번째 실행은
6,582 passed / 1 failed였다. 모의 kill 오류 시험이 20ms 부분 관측에 이미 오류가 있다고
가정한 것이 원인이었다. 실제 해당 단계에 도달한 뒤 명시적 정리 연속 실행의 관측에서
오류 보존을 확인하도록 고쳤으며 생산 예산이나 실제 자식 수거 조건은 완화하지 않았다.
여섯 번째 전체 실행은 6,583 passed / 실패 0건, statement 99.30%·branch 98.17%다.
같은 수정 SHA의 Linux/Windows CI도 모두 통과했다.
측정 범위·분모 제외·99% statement·98% branch 기준은 유지한다.


| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 6,583 | 99.30% | 98.17% |
| Linux CPython 3.12.16 | 6,583 | 99.30% | 98.17% |
| Windows CPython 3.12.10 | 6,583 | 99.31% | 98.22% |

[최종 Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/50269684427)의 두 job 모두 success다.
최종 source는 첫 실패 CI의 e2c1f00과 구분한다. 두 CI의 SHA·실패·수정 이유·원본 로그
hash를 함께 보존하고 실패 수치를 성공으로 덮지 않는다. architecture CERTIFIED·
performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존 2 PARTIAL·1 PLANNED를 남긴
CONDITIONAL이다. S05 native crypto qualification도 각 환경의 승인 wheel·native 파일 hash와
일치했다.

Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`cd4a135260ffe79537947481d9a2bf80ebe80c0e74e110861037d46792cc94d0`.
artifact ZIP의 advertised digest와 실제 다운로드 SHA-256, 해제한 파일 전체를 대조했다.
wheel의 65개 NSL 파일도 구현 Git blob 또는 정확한 LF→CRLF checkout projection으로
대조했다. 원시 bytes 전체가 Git과 같다는 주장은 하지 않는다. 이 wheel은 CI 검증용이며
유지보수 release·Platform 설치·기존 admission 갱신은 하지 않는다.

고정 verifier 3100ccf58ff70658e3bc08f4670af2f9895ad8ae의 별도 checkout에서 16개
frozen 게이트 PASS를 확인했다. local frozen 자료 검증이며 원래 release artifact나
live GitHub를 다시 검증했다는 뜻은 아니다. 새 Rust coverage는 수집하지 않는다.

Oracle·parity lock·Cargo.lock·동결 Rust Core와 운영 보류 파일을 보존한다.
R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY다.
실제 운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 갱신은 없다.
PYH-S15는 미착수다.
