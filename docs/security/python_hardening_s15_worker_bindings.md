# PYH-S15 — Worker·Result·progress identity 바인딩

작성일: 2026-12-20. 검증 ID: TEST-PYH-15.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `b40ce69842b269455458c9dd27bfe96079105ff4`.
검증된 구현: `003cc52367ee04a2e01259eca85a4de43fd40b6a`.
최종 근거: [기계 판독 검증 기록](python_hardening_s15_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P16만 수행한다.
PYH-S16 이후·운영 전환·Platform 설치는 포함하지 않는다.

## 1. 승인과 구조

[오류·이벤트 결정안 A](python_hardening_s15_worker_error_proposal.md)는 2026-12-20 사용자
답변으로 승인됐다. [수정 전 검토](python_hardening_s15_review.json)의 당시
AWAITING_ERROR_CONTRACT_DECISION 상태와 입력 해시는 보존한다.

worker.py가 resolver·Runtime·progress·반환을 합성한다. integration.py는 기존
Job/Result/Event 1.0 모델과 개발 메모리 progress sink를 소유한다. Source 구조·mutable
state·기존 caller/catch·검증 seam을 검토했으며 별도 동작 보존 refactor 없이 두 소유 경계에
검사를 추가했다. Worker의 SkillObject 직접 type check는 기존 IR 방향의 하위 의존이며
Runtime→integration 같은 역방향 의존은 없다. 새 외부 의존성·공개 예외 클래스·Worker/NSL
code·필수 인자·architecture allowlist 변경은 없다.

## 2. 승인된 Python 오류·progress 계약

| 검증 | 거부 경계 | 공개 결과 |
| --- | --- | --- |
| resolved Skill ID·버전·semantic hash | SKILL_RESOLVED/RUNNING·Runtime·provider 전 | 기존 WorkerBoundaryError / SEMANTIC_IDENTITY_MISMATCH. STARTED → FAILED(seq 2) 유지 |
| malformed resolved wrapper/Skill 타입 | 같은 실행 전 경계 | 기존 SKILL_RESOLUTION_FAILED와 STARTED → FAILED; 고정 $.resolved 경로 |
| Result execution ID·Skill ID·버전·hash | terminal progress·반환 전 | 기존 WorkerBoundaryError / SEMANTIC_IDENTITY_MISMATCH. 앞의 progress 3개만 유지 |
| malformed Result·기존 wire 검사 실패 | terminal progress·반환 전 | 기존 IntegrationContractError와 고정 $.result 경로 |
| 같은 execution의 progress Skill ID·버전 변경 | append/tail 갱신 전 | 기존 IntegrationContractError와 $.progress.skill_id/skill_version 경로 |

identity의 검사 순서는 Skill ID→version→hash, Result execution ID→Skill ID→version→hash다.
메시지에는 실제 식별자·credential·backend 문구 대신 고정 필드 경로만 담는다.
Result의 기존 RuntimeResultEnvelope.to_bytes 검사를 앞당겨 공통 Result 자격 증명 검사와
기존 8 MiB wire 한도를 terminal 전에도 적용한다. Runtime.execute 자체의 기존 종료·예외
분류는 변경하지 않는다. pure Result admission의 상세 예외는 안전한 IntegrationContractError로
보호하며, 새로운 글로벌 depth/node/숫자 정책은 추가하지 않는다.

기존 semantic hash mismatch 2개는 coded 오류와 FAILED 이벤트까지 원본 관측과 같다.
Rust의 codeless 타입 오류·STARTED만 남기는 prefix를 Python에 자동 복사하지 않는다.
정상 Job/Result/Event 1.0 bytes·Runtime status/업무 실패 매핑·정상 순서도 보존한다.

## 3. progress 저장과 실패

기존 terminal 뒤 거부와 sequence 검사를 먼저 수행하고 identity를 대조한 후에만 events와
_tails를 변경한다. 잘못된 이벤트로 원래 history·tail·sequence·accepted serialized bytes가
달라지지 않는다. 정상 identity의 같은 sequence는 거부 뒤에도 이어서 발행할 수 있다.
서로 다른 execution은 독립적이며, generic sink의 기존 상태 전이 FSM 부재도 유지한다.
현재 Python sink에는 별도 byte counter가 없으므로 이를 새로 도입했다고 주장하지 않는다.

Worker의 progress 전달 오류는 기존 generic 메시지와 PROGRESS_DELIVERY_FAILED를 유지한다.
Sink의 기존 IntegrationContractError는 Python cause로 보존하고 새 codeless 전파를 만들지
않는다. 발행 1~3단계 실패는 Runtime 전, 4단계 실패는 Runtime 뒤일 수 있다. 이미 수행한
Runtime·READ·Audit를 rollback했다고 표현하지 않는다. 유지된 sink에서 같은 Job을 다시
시작하면 sequence 거부가 Runtime 재실행을 막는 사례도 검증했다. Null sink에는 저장·중복
방지 주장을 추가하지 않는다. 자동 발행·Runtime·WRITE 재시도는 0회이며 전달 실패로
WRITE 미커밋을 추론하지 않는다.

새 tenant context, execution_id stream key 변경, event/stream/byte capacity, thread-safety
계약이나 서명·운영 보존 정책을 추가하지 않는다. 이 개발 sink와 모의 검증을 운영 DB
내구성·tenant 인증·실제 WRITE acceptance로 확대하지 않는다.

## 4. Oracle와 관측 차이

Oracle 28a949ec96581cbdc52c8133527b23bb5b72ee0a의 독립 archive 두 개에서 원래 생성기와
identity probe를 그대로 실행했다. Worker 58개·sink 11개, 총 69개의 JSONL bytes·SHA-256이
두 번 모두 원본과 같다. 생성기·코퍼스·manifest·probe는 수정하지 않는다.

수정 전 현재 Python은 67개가 원본과 같고, S04의 secret-result 2개만 이미 바이트 반환을
거부했다. 하지만 이때도 COMPLETED progress는 먼저 발행됐다. 원래 faulty resolver의
잘못된 ID/버전 4개는 READ 1회 후 COMPLETED, sink identity 변경 2개는 저장됐고,
잘못된 Result identity 8개도 반환됐다. 내장 exact resolver가 정상 조회를 우회했다고
주장하는 관측이 아니라 주입 의존성 출력의 바인딩 결함이다.

수정 후에도 같은 원래 생성기를 source/expectation 수정 없이 실행한다.

| 관측 | 수정 후 |
| --- | --- |
| 53개 기존 대조군 | 전체 행 bytes 동일. hash mismatch 2개·정상/업무 실패·권한 거부·전달 실패·기존 sink 순서 거부 포함 |
| 잘못된 Skill 선택 4개 | coded identity 거부와 progress 2개. Runtime·provider 0회 |
| 잘못된 Result identity 8개 | coded 거부, progress 앞의 3개만 보존. 이미 수행한 Runtime 1회·mock READ 1회 유지 |
| secret-result 2개 | 기존 IntegrationContractError 거부를 terminal 전으로 이동. terminal·반환 0회 |
| sink identity 변경 2개 | 두 번째 이벤트 거부, 첫 이벤트·tail·bytes 보존 |

16개 의도적 차이는 원본 관측 옆에 기록한다. Job·NSP package bytes와 원래 정적 Rust 차이
metadata도 유지한다. 원래 Rust의 추가 2개 input admission 차이나 추가 sink 한도까지
Python에 이식하지 않는다. live WRITE는 모든 원래 생성기 사례에서 0회다.

추가 시험은 각 필드 단독/복합 오류, 전체 Runtime status, malformed/custom resolver·
Runtime, safe 경로, Result credentials와 8 MiB−1/정확/초과, sink identity 변경 후 정상
continuation·별도 execution·terminal/sequence 우선순위와 0/1/999,999/1,000,000/1,000,001,
발행 실패 1~4단계와 재실행 차단을 포함한다. 큰 sequence는 전체 백만 이벤트를 만들지 않고
개발 sink의 유지된 tail을 모의해 검사한다.

## 5. 품질·동결·운영 보류

권위 있는 전체 `.venv/bin/python tools/run_quality.py`가 첫 실행에 통과했다.
6,736개 테스트 / 실패 0, statement 99.30%·branch 98.18%다. Worker와 integration 모듈은
statement/branch 모두 100%다. 기존 측정 범위·분모 제외·99%/98% 기준은 유지한다.
Linux/Windows CI와 Windows wheel도 같은 구현 SHA에서 검증을 통과했다.


| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 6,736 | 99.30% | 98.18% |
| Linux CPython 3.12.16 | 6,736 | 99.30% | 98.18% |
| Windows CPython 3.12.10 | 6,736 | 99.32% | 98.23% |

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/50577060122)의 두 job 모두 success다.
architecture CERTIFIED·performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존
2 PARTIAL·1 PLANNED를 남긴 CONDITIONAL이다. S05 native crypto qualification도
각 환경의 승인 wheel·native 파일 hash와 일치했다.

Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`ea2584b097404fdcb41ee806d75de15dbfbe7b3582dc102b35a3c291e2826dfa`.
artifact ZIP의 advertised digest와 다운로드 SHA-256, 해제한 파일 전체를 대조했다.
wheel의 65개 NSL 파일도 구현 Git blob 또는 정확한 LF→CRLF checkout projection으로
대조했다. 원시 bytes 전체가 Git과 같다는 주장은 하지 않는다. 이 wheel은 CI 검증용이며
유지보수 release·Platform 설치·기존 admission 갱신은 하지 않는다.

고정 verifier 3100ccf58ff70658e3bc08f4670af2f9895ad8ae의 별도 checkout에서
16개 frozen 게이트 PASS를 확인했다. local frozen 자료 검증이며 원래 release artifact나
live GitHub를 다시 검증했다는 뜻은 아니다. 새 Rust coverage를 수집하지 않는다.

Oracle·parity lock·Cargo.lock·동결 Rust Core와 운영 보류 파일을 보존한다.
R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY다.
실제 운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 갱신은 없다.
PYH-S16은 미착수다.
