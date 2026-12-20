# PYH-S15 — Worker 바인딩 거부의 Python 오류·progress 계약 결정안

작성일: 2026-12-20. 상태: **APPROVED_A — 2026-12-20 사용자 승인**.
아래 “현재”·중지 설명은 승인 전 검토 시점이다.
승인 후 구현·검증은 [S15 기록](python_hardening_s15_worker_bindings.md)을 따른다.
기준 source: `b40ce69842b269455458c9dd27bfe96079105ff4`.
[수정 전 관측·해시](python_hardening_s15_review.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P16만 검토한다.

## 1. 확인한 기존 동작

원래 Oracle 28a949e를 독립 archive 두 개로 내보내 원래 Worker 생성기를 실행했다.
총 69개(Worker 58·sink 11)의 bytes·SHA-256이 두 번 모두 원본과 같다. 원래 identity
probe도 두 Oracle와 현재 Python에서 원본 bytes와 같다. 생성기·코퍼스·manifest는 보존한다.

현재 Python에서 faulty resolver는 실제 검증된 ACTUAL/1.0.0 Skill을 반환하면서 Job은
WANTED/1.0.0 또는 ACTUAL/9.0.0을 선택해도 mock READ 1회와 COMPLETED를 만든다.
NSL 0.1·0.2의 총 4건이다. 내장 exact resolver의 정상 조회 우회를 주장하지 않는다.
같은 execution의 progress Skill ID/버전 변경도 2건 모두 저장된다.

전체 현재 관측 69개 중 67개는 원본과 같다. 2개 secret-result는 기존 S04가 바이트 반환을
IntegrationContractError로 거부하지만 Worker가 그 전에 COMPLETED progress를 발행한다.
잘못된 execution/Skill ID·버전·hash Result를 반환하는 8개 사례도 현재 통과한다.
이 새 검증을 Runtime 전·종료 progress 전·sink 저장 전으로 옮겨야 한다.

Worker는 WorkerBoundaryError와 WorkerBoundaryCode를 공개한다. 기존 semantic hash
불일치는 STARTED → FAILED(seq 2, SEMANTIC_IDENTITY_MISMATCH)를 발행한 뒤 같은 code로
오류를 반환한다. Rust의 codeless 타입 거부와 STARTED만 남기는 방식은 Python과 다르다.

[계획서 §5/D01](python_hardening_implementation_plan_v1_0.md)의 원칙:

> 문서에 권장 방향을 제시하되 아직 Python 공개 API 변경을 확정하지 않는다.

같은 절은 기존 Rust 승인을 Python 변경의 자동 승인으로 보지 않는다.
[S01 오류 검토](python_hardening_s01_baseline.md)도 Worker의 기존 coded 계약을 우선
보존하고 새로운 공개 매핑은 별도 결정하도록 정한다. 새 바인딩 거부의 code와 progress
prefix를 실제 Python API에 맞춰 확정해야 하므로 생산 코드 변경 전에 멈췄다.

## 2. 권장안 A — 기존 Python 오류·이벤트 계약 재사용

| 경계 | 제안하는 공개 오류 | 이벤트·부작용 |
| --- | --- | --- |
| resolved Skill ID·버전·semantic hash 불일치 | 기존 WorkerBoundaryError / SEMANTIC_IDENTITY_MISMATCH; 안전한 $.resolved.* 경로 | 기존 hash mismatch처럼 STARTED → FAILED(seq 2). SKILL_RESOLVED/RUNNING·Runtime·provider 0회 |
| Result execution ID·Skill ID·버전·hash 불일치 | 같은 WorkerBoundaryError / SEMANTIC_IDENTITY_MISMATCH; 안전한 $.result.* 경로 | STARTED/SKILL_RESOLVED/RUNNING만 보존. terminal 발행·Result 반환 0회 |
| Result 타입·자격 증명·기존 wire 검증 실패 | 기존 IntegrationContractError; 안전한 $.result 경로 | 기존 RuntimeResultEnvelope 검사를 terminal 전으로 이동. terminal 발행·반환 0회 |
| 같은 execution의 progress Skill ID·버전 변경 | 기존 IntegrationContractError; 고정 $.progress.skill_id/skill_version 경로 | 기존 terminal·sequence 검사 우선순위를 보존하고 append/tail 갱신 전에 거부 |
| progress 전달 실패 | 기존 WorkerBoundaryError / PROGRESS_DELIVERY_FAILED | 기존 generic Worker 메시지·Python cause 경계 유지. 새 codeless 전파나 자동 재발행 없음 |

실제 ID·인자·backend 메시지·credential을 새 오류 메시지에 넣지 않는다. 새로운 NSL 진단
코드·WorkerBoundaryCode·공개 예외 클래스·필수 인자는 추가하지 않는다. 정상 Job/Result/
Progress 1.0 bytes와 기존 순서·결정적 업무 실패·원래 Runtime status 매핑을 보존한다.

Result는 같은 Runtime이 이미 실행된 뒤의 응답이다. 불일치로 반환을 거부하더라도 Runtime
호출을 되돌렸다고 표현하지 않으며, progress 실패를 WRITE 미커밋의 근거로 사용하지 않는다.
자동 Runtime/WRITE 재시도는 0회다. resolver 자체의 기존 unknown Skill 분류도 유지한다.

S15에서는 Python sink의 execution_id stream key를 바꾸지 않는다. tenant context 필수화,
새 event/stream/byte capacity, 별도 상태 전이 FSM·서명 정책·전역 depth/node 한도를 추가하지
않는다. 현재 Python sink에는 별도 byte counter가 없으므로 거부 전후 events·tail·sequence와
기존 이벤트를 직렬화한 bytes의 동일성을 검증한다. Native의 추가 resource 계약을 자동
이식하지 않는다. 별도 동작 보존 refactor나 Runtime→integration 역방향 의존도 필요하지 않다.

A안에서 기존 hash mismatch 2건은 원래 Python coded 오류·FAILED 이벤트를 유지한다.
Rust의 해당 2개 codeless/prefix 차이까지 Python에 복사하지 않는다. 다른 바인딩 거부와
S04 검증 시점 변경은 원래 관측 옆에 별도 유지보수 차이로 기록한다.

## 3. 대안 B와 확정 후 검증

대안 B는 Skill/Result identity 전용 Worker code 또는 codeless 오류와 새 progress prefix를
설계하는 것이다. 기존 catch·code·진행 기록이 달라져 더 큰 공개 계약 변경이 필요하다.
현재 Python의 호환성을 보존하는 A안을 권장한다.

확정 후에는 각 identity 필드의 단독/복합 변경, malformed/custom resolver·Runtime,
Result wire 거부, 동일 execution의 교차 Skill·정상 다른 execution, terminal 뒤 거부,
sequence 0/1/999,999/1,000,000/1,000,001과 전달 실패 1~4단계를 검증한다.
거부 시 accepted history·tail·serialized bytes, 정상 continuation과 provider 호출 수를 확인한다.

이후 프로젝트 전체 `.venv/bin/python tools/run_quality.py`, statement 99%·branch 98%
기준, 같은 구현 SHA의 Linux/Windows CI와 wheel을 확인한다. 현재는 생산 코드·traceability
상태를 바꾸지 않았으며 S15 품질·커버리지·CI는 실행하지 않았다. S14 수치를 S15의 새
검증 결과로 사용하지 않는다. 이 검토 문서도 아직 commit/push하지 않았다.

Oracle·parity lock·Cargo.lock·운영 보류 파일의 hash를 확인했다. R15-S02 INCOMPLETE,
R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY를 유지한다. 운영 접속·보호된
설정 참조 해석·설정 변경·Platform 설치·admission 갱신은 없다. PYH-S16은 미착수다.
