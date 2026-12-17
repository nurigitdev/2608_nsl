# PYH-S13 — READ Replay 최초 프로토콜 오류 보존

작성일: 2026-12-17. 검증 ID: TEST-PYH-13.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `52e7b6b1d93ad96d553d9c6658b003ac248ed187`.
검증된 구현: `25ab146721e98efdb6bb1b0ceb2730fa2a61b38e`.
최종 근거: [기계 판독 검증 기록](python_hardening_s13_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P14만 수행한다.
PYH-S14 이후·운영 전환·Platform 설치는 포함하지 않는다.

## 1. 구조와 프로토콜 경계

`replay.py`가 READ 호출 순서·Snapshot 결과·완료 판정과 Runtime 비교를 소유한다.
기존 구현은 슬롯을 검증 전에 소비하고, Runtime이 오류를 일반 FAILED 결과로
보호한 뒤에는 인덱스 소진만 확인했다. 원실행과 재생의 일반 실패가 같아지는
4개 사례가 잘못 `matches=true`로 판정됐다.

기존 예약 순서와 시도 횟수를 유지하면서 첫 프로토콜 오류를 세션에 보존한다.
추가/불일치 호출, Snapshot 조회 실패, 잘못된 응답 구조·식별자·값·hash 및 현재
READ 계약 불일치를 검사한다. `ToolContractValidator`·Core 값 검사를 재사용하고
새 스키마·NSL 진단 코드·외부 의존성·공개 오류 클래스는 추가하지 않는다.

오류는 기존 RuntimeError에 `$.calls[0].arguments`,
`$.calls[0].snapshot.reference.snapshot_id`, `$.calls[0].result.result_hash` 같은
고정 경로를 담는다. 실제 인자·도구 식별자·backend 오류 문구를 넣지 않으며 Python의
`raise ... from None`으로 backend 예외 연결의 공개 표시를 억제한다. 기존 mismatch/extra
메시지와 malformed Snapshot의 TypeError는 이 세션 프로토콜 오류 계약으로 통합된다.
공개 메시지는 안전하지만 보호된 Python traceback·예외 context 자체를 삭제하지는 않는다.

Runtime facade는 실제 RuntimeEngine.tool_catalog를 전달한다. standalone 생성자는 기존
두 positional 인자를 유지하고 keyword-only `catalog=None`을 추가한다. catalog가 있으면
실제 READ 계약·요청 hash/인자·결과 타입/분류/값까지 검사한다. catalog가 없는 기존
trusted custom Runtime/standalone 경계도 응답 구조·식별자·재귀 값·hash를 검사하지만
실제 등록 계약의 권위를 인증하지는 않는다. 호출·결과 wire와 bundle/hash material은 같다.
기존 invocation ID·Snapshot ID 재바인딩도 유지한다.

## 2. 실패 후 실행·완료·비교 차단

최초 오류 이후 execute와 assert_consumed는 같은 예외 객체·경로를 반환한다.
후속 시도 횟수는 증가하지만 인덱스와 Snapshot 조회 횟수는 증가하지 않는다.
일찍 호출한 assert_consumed의 단순 미소비 오류는 latch하지 않아 정상 소비를 이어갈 수 있다.
Runtime이 최초 오류를 삼키고 Result를 반환하거나 다른 일반 예외를 던져도 facade가
최초 오류를 먼저 전파해 ReplayExecution/ReplayReport를 만들지 않는다. 프로토콜 오류가
없는 별도 Runtime 예외·취소는 기존대로 전파하며 미소비 오류로 바꾸지 않는다.

동기 Lock은 시도 횟수·예약·최초 오류·완료 상태 전이만 보호한다. Snapshot/host 콜백
동안 잡지 않는다. 재진입·동시 실행에서 이미 진행 중인 조회가 나중에 성공해도 먼저
발생한 오류를 지우거나 결과를 반환하지 못한다. thread 생성·background 작업·I/O는
생산 코드에 추가하지 않는다. architecture allowlist도 replay.py의 threading만 허용한다.
독립적인 리팩터링이나 Runtime→Replay 역방향 의존은 없다.

## 3. 고정 Oracle 대조

Oracle `28a949ec96581cbdc52c8133527b23bb5b72ee0a`의 별도 archive에서 원래 생성기를
그대로 실행했다. 기존 READ 215개·통합 49개 JSONL 전체 bytes와 SHA-256이 원본과 같다.
현재 수정 전 Python의 통합 49개도 원본과 같다. 원본 생성기·코퍼스·manifest를 보존한다.

현재 Python의 별도 유지보수 수집기는 원래 입력과 계산을 재사용한다. S03의 필수
recording catalog를 명시하고, 통합 생성기의 관측용 subclass가 새 선택적 replay catalog
인자를 전달하도록 한다. READ 생성기에서는 S03 자체 시험으로 검증하는 기록 176개를
중복 수집하지 않고 나머지 39개를 수집한다. 원본 소스를 덮어쓰지 않는다.

| 원본 집합 | 수정 후 검증 |
| --- | --- |
| 통합 49개 | 정상/업무 실패/유효한 의미 차이/WRITE 21개는 전체 행 byte 동일 |
| 통합 거부 28개 | 프로토콜/완료 오류를 전파하며 보고서 없음. 4개 false match 포함 |
| READ 기록 176개 | S03 기존 시험: 정상 168개 byte/hash 일치, 잘못된 응답 8개 기록 전 거부 |
| READ 나머지 39개 | 정상 replay·pipeline·비교 30개 동일, 실패 replay 9개는 소비 완료 거부 |

통합 28개 중 미소비 2개는 기존에도 거부했으며 안전한 경로가 추가된다. 결과 검증
5종×2 NSL 버전은 executor에서 먼저 거부하므로 legacy replay 결과·Audit 스트림과
달라지는 점도 명시한다. 원실행·bundle·요청·NSO·provider 호출·입력은 보존한다.
새 실패 provider 기록 형식이나 실패를 정상 재생으로 만드는 복구를 추가하지 않는다.
정상 CHECK 업무 실패는 계속 일치하며 유효한 결과 변경은 matches=false로 보고한다.
WRITE Replay 7개 전체 행이 원본과 같고 live WRITE·자동 WRITE 재시도는 0회다.

추가 경계: 0/1/2/63/64/65개 호출(새 64개 한도를 도입하지 않음), 미소비 후 정상 소비,
첫 오류 객체·경로 유지, 누락/권한/backend Snapshot 실패, 현재 계약과 응답 변조,
Snapshot 콜백 재진입·동시 완료, 오류를 삼키거나 덮는 custom Runtime, 별도 취소를 검증한다.

## 4. 품질·동결·운영 보류

첫 전체 실행은 6,447 passed / 1 failed였다. 기존 ports 시험의 세 legacy 오류 기대값을
이번 프로토콜 오류 경계로 갱신하고 새 시험의 regex 경고도 수정해 전체 게이트를 다시 실행했다.
두 번째 전체 실행은 6,448 passed / 0 failed, Python statement 99.29%·branch 98.19%다.
architecture CERTIFIED·performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존 2 PARTIAL·
1 PLANNED를 남긴 CONDITIONAL이다. 분모·제외·99%/98% 기준을 유지한다.
Linux/Windows CI도 같은 구현 SHA에서 통과했다.


| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 6,448 | 99.29% | 98.19% |
| Linux CPython 3.12.16 | 6,448 | 99.28% | 98.16% |
| Windows CPython 3.12.10 | 6,448 | 99.30% | 98.22% |

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/50038263294)의 두 job 모두 success다.
각 환경의 S05 native crypto qualification도 승인 wheel·native 파일 hash와 일치했다.
Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`f048081338065eb3e908141c6a4b9b27694a8f6e871001d524617990a0eb0095`.
artifact ZIP의 advertised digest와 다운로드 SHA-256이 같고 해제한 파일 전체도
원본 ZIP과 대조했다. wheel의 65개 NSL 파일을 구현 Git blob 또는 정확한 LF→CRLF
checkout projection으로 확인했다. 원시 bytes가 전부 Git과 같다는 주장은 하지 않는다.
이 wheel은 CI 검증용이며 Platform 설치·기존 admission 갱신은 하지 않는다.

고정 parity verifier `3100ccf58ff70658e3bc08f4670af2f9895ad8ae`의 별도 checkout에서
16개 게이트 PASS를 확인했다. 이 검사는 local frozen 자료 기준이며 live GitHub·원본
release artifact 재다운로드 검증은 아니다. 새 Rust 커버리지를 수집하지 않는다.

Oracle lock·Rust parity lock·Cargo.lock·동결 Rust 소스와 운영 보류 결정을 보존한다.
R15-S02는 INCOMPLETE, R15-S03은 OPERATING_ACCEPTANCE_DEFERRED,
R15-S04는 NOT_READY다. 실제 운영 접속·보호된 참조 해석·설정 변경·Platform 설치·
admission 갱신은 하지 않는다. PYH-S14는 미착수다.
