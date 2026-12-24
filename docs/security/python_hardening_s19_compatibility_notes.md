# PYH-S19 — 유지보수 후보 호환성·호출자 이전 기록

작성일: 2026-12-24. 검증 ID: TEST-PYH-19.
상태: **CANDIDATE_QUALIFIED — 0.3.0rc1 개발·격리·CI 검증 완료**.
검토 기준 source: `f1dde142d8752f7ac46269b83cf1387620523fdb`.
검증된 후보 source: `bb2900fac9e1088395f0106f075609b0928e8efc`.
최종 결과: [후보 종합 검증](python_hardening_s19_candidate.md).
[D05 결정안](python_hardening_s19_release_proposal.md)과
[선행 근거 점검](python_hardening_s19_prerequisite_review.json)을 함께 따른다.
이 문서는 release/publish·Platform admission·운영 전환 승인이 아니다.

## 1. 버전과 호환성의 범위

기존 승인 배포는 0.2.1이며 새 개발·CI 후보의 배포 버전은 0.3.0rc1로 승인됐다.
후보에서 NSL source 0.1/0.2, IR 1.0/1.1, 기존 Job/Result의 정상 wire schema를
새 배포 버전 숫자로 바꾸지 않는다. Oracle 28a949e와 동결 Rust 후보도 유지한다.

공개 Python constructor·필수 keyword·builder 반환형 변경이 있다. 기존 host 호출자는
아래 이전 사항을 반영해야 하며, 정상 NSO/업무 hash가 같다는 사실만으로 Python API까지
변경 없이 교체할 수 있다고 판정하지 않는다. 원본 collector는 고정 Oracle의 API로
보존하고 maintenance host/시험의 명시적 이전과 구분한다.

## 2. 완료된 개선과 호출자 영향

아래 표는 S01~S18의 개선·호출자 이전 목록이다. S19 후보의 새 quality/설치/CI 결과는
위 종합 검증 기록을 따른다. 과거 Slice 근거와 새 후보 검증을 구분한다.

| Slice / 발견 ID | 유지보수 동작 | 주요 호출자 영향 |
| --- | --- | --- |
| S01 / P01 | 실제 READ 계약 capability/scope와 권한 검사 보존 | 기존 P01 패치·거부 순서를 유지 |
| S02 / P07 | CREATED만 신규 WRITE 준비·실행, 재사용·대기·충돌 분기 | build()의 WriteCallPreparation 반환을 분기하고 실행기에 prepared= 전달 |
| S03 / P12 | 실제 READ 계약으로 응답 검증 후 결과 Snapshot·호출 append | RecordingToolExecutor에 필수 catalog= 전달 |
| S04 / P11 | Audit/Result 전체의 기록·직렬화 전 credential 검사 | 기존 보호 오류 처리, 원문 거부·완전 마스킹 metadata 보존 |
| S05 / P10 | 승인된 native backend로 strict 서명 검증 | 필수 PyNaCl 1.6.2 추가, 정상 signer bytes 보존, 원래 허용한 일부 서명 입력 거부 |
| S06 / P04 | 동일 승인 요청 재시도의 payload/intent 검사 선행 | 기존 요청 ID 재시도에 원래 바인딩 유지 |
| S07 / P05 | claim 전 principal과 claim 직후 checkpoint identity/version 검사 | 최초 오류와 획득 token release/정리 실패 처리 보존 |
| S08 / P06 | 실제 현재 계약·Skill·scope·현재 정책 바인딩 | WriteGuardRequest의 필수 current_contract=, 현재 정책 경계 authorize와 승인된 host 순서 |
| S09 / P02·P03 | Input/Context·FOREACH/EMIT 재귀 타입 검사, Int DIV의 Decimal 결과 | 잘못된 값을 실행 전 거부, 외부 IR의 잘못된 결과 타입 선언 거부 |
| S10 / P08 | 원래 WRITE 요청·계약·전체 식별자와 검증 시각 연결 | PostWriteVerifier.verify에 필수 original_request= 전달 |
| S11 / P09·R01 | commit·verification·요약 실패의 종료 상태 보존 | COMMITTED 증거 유지·RECONCILIATION_REQUIRED와 요약 불가 validation 생략 처리 |
| S12 / P13 | WRITE Replay 저장·load·session 전체 identity/business binding | 거부 시 저장 없음, 검증된 증거만 사용 |
| S13 / P14 | READ Replay 최초 프로토콜 오류 보존 | 후속 실행/소비 완료 판정 중단, generic FAILED의 false match 차단 |
| S14 / P15 | 전체 process deadline·별도 cleanup 예산·미완료 소유권 | cleanup/cleanup_handle과 pending handle 정리, 늦은 결과 미공개 |
| S15 / P16 | Worker Skill/Result·progress identity 선행 검증 | 기존 Python coded 오류·순서 유지, terminal/저장 전 거부 처리 |
| S16 / R02·R03 | Snapshot put 준비 후 local commit, 실제 offset clock 검증 | 실패 시 local ID/record 보존, 외부 seal 효과와 구분 |
| S17 / R04 | 숫자 변환 CompileError 하위 타입·SourceSpan·phase code | NumericConversionError와 NSL-E1010/E1112, Decimal CLI validation exit 4 처리 |
| S18 / R05 | trust expiry overflow의 안전한 component 오류 | TrustPreflightError / TRUST_EVIDENCE_EXPIRY_OVERFLOW 처리 |

## 3. 필수 이전과 보존되는 책임

WRITE builder의 반환값을 bare request로 실행하지 않는다. CREATED는
preparation.require_created()로 handoff하고, REUSED/PENDING은 신규 provider 호출 없이
기존 참조/미완료 의미를 유지한다. 같은 준비의 재실행·복제 fallback도 허용하지 않는다.
prepared.request는 Audit/Replay·검증용 원래 immutable 요청으로 보존한다.

READ recorder의 catalog와 WRITE Guard의 current_contract는 실제 host registry에서
해결한 계약이어야 한다. 새 Protocol을 구현했다는 사실 자체가 registry/Skill/package
admission을 인증하지 않는다. 검증된 Skill·현재 principal·policy·예약·receipt와 외부
저장소의 실제 원자성/내구성은 기존 trusted host/port 책임이다.

사후 검증에 전달할 original_request를 결과에서 추정하거나 새 객체로 임의 재구성하지
않는다. 실행에 사용한 요청을 보존한다. 이미 COMMITTED인 사실은 검증 FAILED/UNKNOWN,
요약 오류나 process timeout으로 취소·미커밋으로 다시 분류하지 않는다.

process 결과의 원래 네 positional 필드는 유지하지만 cleanup 정보와 미완료 handle의
소유권을 함께 처리해야 한다. 장시간 실행하는 host는 pending handle을 보존해 정리를
이어간다. Runtime/WRITE를 다시 실행하는 복구 경로로 사용하지 않는다.

새 숫자 변환 오류는 CompileError/ValueError catch로 처리할 수 있다. 이전에 Decimal
InvalidOperation만 catch한 호출자는 새 타입을 처리해야 한다. 새로운 code·reason과
요약 불가 validation 생략·RECONCILIATION_REQUIRED를 성공으로 오인하지 않는다.

## 4. 의존성·정상 바이트와 명시적 차이

runtime dependency는 승인된 cryptography>=46.0.7,<47.0.0와 PyNaCl==1.6.2다.
quality 환경의 cryptography 46.0.7·native artifact qualification을 유지한다.
PyNaCl prime-order 검증을 동결 Rust strict와 모든 입력에서 같다고 주장하지 않는다.
S05가 이미 기록한 강화 차이는 새로운 버전 선택으로 지우지 않는다.

정상 입력의 token·AST·NSO·Tool Contract·payload/write-intent·증거 hash와 정상 signer
바이트에 대한 Slice별 대조를 재사용한다. 기존 API가 달라 원본 생성기를 maintenance에서
직접 실행할 수 없는 경우는 명시적 bridge/관측으로 구분한다. 기존 corpus를 새 거부
기대값으로 덮어쓰거나 단일 “Oracle 전체 동일”로 요약하지 않는다.

## 5. 이번 후보에 추가하지 않는 정책과 운영 상태

D03의 승인 summary 유한 float 금지, Audit 정수 전용 확대, Checkpoint의 bool/float alias·
credential·재귀 타입 확대, JSON NaN/Infinity·전체 source/Include/depth/node 자원 정책은
기존 별도 backlog다. 이 미채택 범위를 후보 완료를 위해 조용히 구현하지 않는다.
기존 v0.1의 PARTIAL 2·PLANNED 1과 CONDITIONAL도 승격하지 않는다.

프로세스 내 준비 소비·개발 Snapshot 상태·모의 atomic port를 운영 DB exactly-once,
외부 보호 서비스 rollback·실제 암호화 또는 운영 acceptance 근거로 확대하지 않는다.
실제 배포·운영 노출 해결 여부는 별도 검증 대상이다.

R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY를 유지한다.
기존 승인 wheel/bundle/admission·Oracle·parity lock과 보호된 설정은 그대로 보존한다.
