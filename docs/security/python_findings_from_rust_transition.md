# Rust 전환 과정에서 확인한 Python NSL 문제와 검증 강화 목록

작성일: 2026-12-14. 검토 기준: NSL `3100ccf58ff70658e3bc08f4670af2f9895ad8ae`.
고정 Oracle: `28a949ec96581cbdc52c8133527b23bb5b72ee0a`.
Rust Core: `8352c9eefd89d28ca242198fc2d14316a342b5fd`.

이 문서는 전환 중 보존된 재현 관측·차등 fixture·보안 검토와 현재 Python
소스 이력을 정리한다. 아래 16개 문제군은 독립적인 취약점 16건이나 실제
운영 침해 16건을 뜻하지 않는다. 같은 원인의 여러 검증 경계를 묶었으며,
일반 Runtime 경로의 재현과 모의 의존성/하위 컴포넌트의 재현을 구분한다.
Python 언어 자체의 결함으로 일반화하지 않는다.

## 1. 초기 Python 조사와 후속 수정 상태

이 절의 소스 비교는 위 초기 기준 commit 3100ccf에 대한 조사 기록이다.
후속 유지보수 브랜치에서는 [PYH-S02](python_hardening_s02_write_preparation.md)가
P07의 예약 분기·실행 경계를 수정하고 로컬·Linux/Windows CI를 완료했다.
P12는 [PYH-S03](python_hardening_s03_read_recording.md)에서 기록 전 실제 계약
검증을 구현하고 로컬·Linux/Windows CI를 완료했다.
P11은 [PYH-S04](python_hardening_s04_audit_result_protection.md)에서 Audit metadata와
공통 Result 직렬화 검사를 구현하고 로컬·Linux/Windows CI를 완료했다.
P10은 [PYH-S05](python_hardening_s05_strict_ed25519.md)에서 승인된 native point·서명
검증을 구현하고 로컬·Linux/Windows CI를 완료했다.
P04는 [PYH-S06](python_hardening_s06_approval_retry.md)에서 같은 요청 ID의 payload/intent
누락·불일치를 상태 변경·capture·save·publish 전에 거부하도록 수정하고
로컬·Linux/Windows CI를 완료했다. 정상 재시도·부분 수락 후 복구는 보존한다.
P05는 [PYH-S07](python_hardening_s07_resume_boundary.md)에서 claim 전 현재 principal과
claim 직후 execution/business/version 검증을 구현하고 로컬·Linux/Windows CI를
완료했다. 불일치 claim은 원래 key로 release하며 최초 오류와 정리 오류를 보존한다.
P06은 [PYH-S08](python_hardening_s08_write_guard.md)에서 승인된 필수 current-contract
canonical view와 현재 principal·scope·Skill 선언 대조, 정책 조회 전 admission을
구현하고 로컬·Linux/Windows CI를 완료했다. 정상 record hash와 S02 예약 분기를 보존한다.
P02·P03은 [PYH-S09](python_hardening_s09_value_types.md)에서 Input/Context·표현식·
FOREACH/EMIT의 공통 재귀 값 검사와 Int/Int DIV의 Decimal 결과 선언 검증을 구현하고
로컬·Linux/Windows CI를 완료했다. 정상 관측과 강화된 음성 사례의 차이를 분리했다.
P08은 [PYH-S10](python_hardening_s10_post_write_verification.md)에서 필수 원래 WRITE
요청의 계약 hash·전체 결과 식별자·execution ID 대조와 0µs 시각 경계를 구현하고
로컬·Linux/Windows CI를 완료했다. COMMITTED·정상 canonical/hash·journal을 유지한다.
P09·R01은 [PYH-S11](python_hardening_s11_finalization.md)에서 COMMITTED의 검증 실패를
RECONCILIATION_REQUIRED로 표시하고 요약 실패의 원래 CHECK·출력·계측을 보존하는
기존 실패 Result 반환을 구현했다. 로컬·Linux/Windows CI를 완료했으며 unavailable
validation의 생략과 정상 bytes/hash 보존을 따로 기록했다.
P13은 [PYH-S12](python_hardening_s12_write_replay.md)에서 WRITE Replay의 request/commit/
verification 전체 식별자·업무 참조를 저장 전·로딩·세션 생성 시 검증하도록 수정하고
로컬·Linux/Windows CI를 완료했다. 원래 9개 허용/저장 사례는 snapshot put 0회로 거부하며
기존 정상·거부 102개와 live WRITE 0회를 보존했다.
P14는 [PYH-S13](python_hardening_s13_read_replay.md)에서 READ Replay 최초 프로토콜
오류를 보존하고 후속 실행·소비 완료·비교 보고서 생성을 차단하도록 수정했다.
로컬·Linux/Windows CI를 완료했으며 원본 4개 false match는 오류로 전파한다.
정상 업무 실패 비교와 live WRITE 0회, 원본 코퍼스·Oracle·parity lock을 유지했다.
P15는 [PYH-S14](python_hardening_s14_process_deadline.md)에서 승인된 A안의 전체 process
deadline·별도 정리 예산·증거·미완료 소유권을 구현하고 로컬·Linux/Windows CI를 완료했다.
원본 process 56개는 bytes를 유지하고, 1,500ms 제한 뒤 지연 종료의 늦은 payload는
TIMED_OUT으로 차단한다. Windows의 pending 수신은 공개 poll 기반으로 보강했다.
자동 실행/WRITE 재시도·timeout에 의한 commit 추론 없이 Oracle·parity lock·운영 보류를 유지한다.
P16은 [PYH-S15](python_hardening_s15_worker_bindings.md)에서 승인된 A안의 기존 Python
coded 오류·이벤트 계약을 유지하며 실행 전 Skill·terminal 전 Result·저장 전 progress
identity를 검증하도록 수정하고 로컬·Linux/Windows CI를 완료했다. 원본 69개 중
53개 byte 일치·16개 명시적 차이를 기록했고 provider/Runtime 재시도·live WRITE 0회와
Oracle·parity lock·운영 보류를 유지했다.
R02·R03은 [PYH-S16](python_hardening_s16_snapshot_atomicity.md)에서 Snapshot 준비 후
local ID/record commit과 실제 offset clock 검증을 구현하고 로컬·Linux/Windows CI를
완료했다. 원본 156개 중 147개 byte 일치·9개 명시적 차이와 보호 port 실패를 검증했다.
이 local 상태 보장을 외부 seal rollback이나 운영 DB 내구성으로 확대하지 않는다.
Oracle·parity lock·운영 보류를 유지했다.
R04는 [PYH-S17](python_hardening_s17_numeric_conversion.md)에서 사용자 승인 A안의
숫자 변환 CompileError 하위 타입·전체 SourceSpan·Lexer/Parser phase code를 구현하고
로컬·Linux/Windows CI를 완료했다. 원본 180개 중 154개 byte 일치·26개 명시적 오류
매핑 차이와 trap off의 malformed Decimal 거부를 기록했다. 정상 수치·한도·원래 진단
우선순위와 Oracle·parity lock·운영 보류를 유지했다.
R05는 [PYH-S18](python_hardening_s18_trust_expiry.md)에서 기존 TrustPreflightError로
expiry 산술 overflow를 안전하게 거부하고 로컬·Linux/Windows CI를 완료했다.
원본 83개 중 82개 byte 일치·1개 명시적 오류 매핑 차이를 기록했다. 미래·identity/binding
우선순위와 half-open 만료·정상 결과/해시·Oracle·parity lock·운영 보류를 유지했다.
위 개선은 [PYH-S19](python_hardening_s19_candidate.md)에서 배포 후보 0.3.0rc1로
종합 검증했다. 18개 과거 완료 보고서와 별도로 7,823개 회귀·Linux/Windows CI·후보 wheel
SHA-256·격리 venv 설치를 확인했다. 공개 API 이전과 미채택 정책 backlog·운영 보류를
명시하며, 이 후보 검증을 기존 Oracle 수정이나 실제 운영 배포 완료로 표현하지 않는다.
초기 조사에서 미패치로 분류한 원본 관측과 후속 수정 상태를 구분한다.

- Oracle 이후 초기 기준 `3100ccf`까지의 `nsl/` 소스 변경은 `nsl/runtime.py` 한 파일이다.
  `git diff 28a949e 3100ccf -- nsl`은 READ 계약 권한 바인딩의 33줄 추가·3줄 삭제다.
- 해당 보안 패치는 `c24a97546617f37fba2a4f27276b229fe5538db0`이며
  [패치 설명](read_contract_metadata_patch.md)과
  [Python 회귀 시험](../../tests/test_read_contract_security.py)에 남아 있다.
- 따라서 **초기 기준 소스에서는 P01만 수정**된 상태였다. P07의 후속 S02,
  P12의 후속 S03, P11의 후속 S04, P10의 후속 S05, P04의 후속 S06, P05의 후속 S07,
  P06의 후속 S08, P02·P03의 후속 S09, P08의 후속 S10, P09·R01의 후속 S11,
  P13의 후속 S12, P14의 후속 S13, P15의 후속 S14, P16의 후속 S15,
  R02·R03의 후속 S16, R04의 후속 S17, R05의 후속 S18 수정은
  위 완료 기록을 따르며, 그 외 원본 관측을 바꾸는 추가 Python
  수정 완료는 주장하지 않는다. Rust에서 거부한다고
  Python까지 수정된 것으로 판정하지 않는다.
- 이 판단은 저장소 소스 기준이다. 설치된 wheel·의존성 버전·실제 배포 환경의
  노출 여부는 별도 확인 대상이다. 이 문서에서 운영 접속이나 재현 실행은 하지 않았다.

아래의 “재현”은 기존 고정 관측을 가리킨다. 새로 발견한 공격이나 이번에
다시 실행한 결과가 아니다. 정확한 관측 수·해시·검증 ID는 링크된 원본을 따른다.

## 2. 우선 관리할 16개 문제군

| ID / 발견 Slice | Python에서 확인한 동작 | 영향과 Rust 처리 | 재현 범위·원본 근거 |
| --- | --- | --- | --- |
| **P01 — 계약 권한 바인딩 누락** / R6-S04 | 실제 WRITE 계약의 올바른 해시를 유지하면서 IR의 capability를 READ, scope를 약한 READ 권한으로 바꾸면 승인 없이 WRITE mock을 1회 호출하고 COMPLETED | 해시 검증과 권한 검증 사이의 불일치. Rust와 패치된 Python은 실제 계약의 capability/scope를 대조하고 실제 scope로 권한 검사; 불일치는 provider 호출 전 거부 | IR 1.0/1.1의 일반 NSO→Runtime 경로, 외부 업무 변경 없는 mock. [기록](../../rust/crates/nsl-runtime/README.md), [재현기](../../rust/crates/nsl-runtime/tests/fixtures/probe_python_read_metadata.py), [Python 수정](read_contract_metadata_patch.md) |
| **P02 — 복합 값의 재귀 타입 검증 누락** / R6-S06·S07 | List/Record의 실제 형태·원소·필드를 검사하지 않아 `List<Int>`에 문자열 `ab`를 넣으면 두 번 순회하거나, 잘못된 원소·필드·스칼라를 출력으로 허용. 사용하지 않은 Input/Context도 검증 공백 | 선언과 실제 값이 달라 본문 실행·출력이 가능. Rust는 Input/Context와 FOREACH/EMIT를 재귀 검증하고 본문/행 추가 전에 거부 | 두 IR의 일반 Runtime 경로와 별도 경계 관측. [기록](../../rust/crates/nsl-runtime/README.md), [재현기](../../rust/crates/nsl-runtime/tests/fixtures/probe_python_collection_types.py), [시험](../../rust/crates/nsl-runtime/tests/statement_boundaries.rs) |
| **P03 — 외부 IR의 Int 나눗셈 결과 선언 미검증** / R6-S03 | Int 피연산자의 `1 / 2`를 Int 등 비-Decimal 결과로 선언한 외부 IR을 스키마가 허용하고 평가기가 Python float `0.5`로 반환 | NSL의 Decimal 수치 계약과 불일치. Rust는 node_id와 EXPRESSION_TYPE_MISMATCH로 거부 | 외부 Binary IR 및 NSO 1.0/1.1 경계. 정상 compiler가 항상 이 IR을 만든다는 주장은 아님. [기록](../../rust/crates/nsl-runtime/README.md), [24개 관측](../../rust/crates/nsl-runtime/tests/fixtures/expression-division-exceptions.tsv) |
| **P04 — 같은 승인 요청 ID 재시도의 바인딩·상태 변경 순서** / R7-S03 | payload/intent가 바뀐 재시도가 checkpoint v2를 먼저 저장한 뒤 publisher 충돌로 실패. 누락된 바인딩은 복구해서 재발행 | 거부 전 상태·버전 변경 및 승인 증거의 모호성. Rust는 동일 ID의 payload/intent 누락·불일치를 모든 변경·저장·발행 전에 거부 | Suspension coordinator와 멱등 mock publisher. [기록](../../rust/crates/nsl-runtime/README.md), [원본 관측](../../rust/crates/nsl-runtime/tests/fixtures/suspensions-exceptions.tsv) |
| **P05 — resume의 현재 principal·claim 버전 검사 공백** / R7-S04 | 저장/현재 principal이 같으면 UNVERIFIED·잘못된 actor type도 consume까지 진행. 잘못된 claim adapter가 다른 버전의 checkpoint를 반환해도 복원·consume | 신원·재개 대상의 검증 경계 약화. Rust는 claim 전 principal 검증, 획득 직후 identity/버전 대조; 불일치 claim은 release 시도 | 주입된 claim/verifier 경계. execution/business 불일치는 원래 Python도 거부했으며 신규 공백과 구분. [기록](../../rust/crates/nsl-runtime/README.md), [관측](../../rust/crates/nsl-runtime/tests/fixtures/resumes-exceptions.tsv) |
| **P06 — WriteGuard의 현재 권한·승인된 Skill/계약 결합 부족** / R8-S03·S05 | 하위 Guard가 현재 principal/WRITE scope 없이도 일치하는 ALLOW 증거를 허용. 이미 승인된 Skill과 다른 현재 계약으로 증거를 모두 맞추면 timeout 30,000→30,001ms 변경도 허용 | 증거의 내부 일관성과 실제 현재 권한·승인 대상 사이에 공백. Rust는 현재 principal/scope/계약과 admitted Skill 선언까지 결합 검증 | 컴포넌트 및 실제 Oracle prefix/intent+mock 호출. 상위 host 권한 검사를 모두 우회했다는 의미는 아님. [Guard 기록](../../rust/crates/nsl-write/README.md), [Skill 결합 재현](../../rust/crates/nsl-integration/README.md) |
| **P07 — 하위 WRITE 경로가 예약 disposition을 무시** / R8-S04·R9-S06 | builder가 CONFLICT·REUSED와 기존 업무 결과 참조를 무시. 전체 차등 관측에서도 REUSED/PENDING이 provider로 진입 | 중복 업무 호출 가능 경계. Rust는 CREATED만 새 요청으로 전달, CONFLICT 거부, REUSED/PENDING은 새 증거 저장·provider 호출 0회 | 정상 상위 IdempotencyCoordinator는 충돌을 이미 거부. 하위 경계와 중복 응답 경로의 결함으로 한정. [예약 기록](../../rust/crates/nsl-write/README.md), [전체 흐름 관측](../../rust/crates/nsl-runtime/README.md) |
| **P08 — WRITE 후 검증의 원래 계약·관측 시각 결합 부족** / R9-S04 | 커밋 후 계약 변경으로 검증을 생략하거나 READ method를 바꿀 수 있음. 커밋 1µs 전의 일치 관측도 VERIFIED 허용 | 다른 조건·오래된 관측으로 업무 검증 성공 판정 가능. Rust는 원래 계약 해시를 READ 전에 확인, pre-commit 관측은 COMMITTED를 유지하며 UNKNOWN 처리 | PostWriteVerifier 컴포넌트 관측. 허용 오차 0µs는 승인된 native 계약. [기록](../../rust/crates/nsl-write/README.md), [시험](../../rust/crates/nsl-write/tests/post_write_verification.rs) |
| **P09 — 검증 FAILED/UNKNOWN을 최종 COMPLETED로 표시** / R9-S05·S06 | 실제 COMMITTED지만 검증 FAILED/UNKNOWN일 때 출력 없이 COMPLETED 반환 | 성공 상태가 후속 확인 필요성을 가림. Rust는 commit 사실·검증 이유를 보존하며 RECONCILIATION_REQUIRED; 자동 WRITE 재시도 0회 | 전체 Controlled WRITE Runtime 차등 관측 4개. [상태 규칙·원본 결과](../../rust/crates/nsl-runtime/README.md), [전체 게이트](../../rust/crates/nsl-runtime/tests/controlled_write_gate.rs) |
| **P10 — 신뢰된 약한 Ed25519 키의 서명 허용** / R10-S02 | identity public key가 trusted registry에 등록돼 있으면 R=identity/S=0 서명이 변경된 메시지에도 검증 성공 | 약한 신뢰 키 설정을 허용하는 경우 서명 무결성 상실. Rust의 strict verification은 거부 | 고정 Oracle/cryptography 환경의 3개 관측. 정상 생성된 trusted key를 우회하는 일반 공격으로 확대하지 않음. [보안 검토](../../rust/crates/nsl-package/ED25519_SECURITY_REVIEW.md), [관측](../../rust/crates/nsl-package/tests/fixtures/ed25519-oracle.tsv) |
| **P11 — Audit 메타데이터·최종 Result의 자격 증명 검사 누락** / R11-S01·R12-S01 | Audit의 execution/event/skill/version/hash/runtime 메타데이터, Result의 식별자·오류·CHECK·출력·provenance에 자격 증명 형태의 문자열이 그대로 기록/인코딩될 수 있음 | 비밀값의 로그·wire 유출 경계. Rust는 기존 Core 탐지 규칙으로 sink/상태 변경 및 바이트 반환 전에 거부 | Audit 6개, Result 21개 승인 차이 관측; Result에는 NSL 두 버전의 실제 mock READ→EMIT 포함. 실제 비밀 사용 없음. [Audit](../../rust/crates/nsl-audit/README.md), [Result wire](../../rust/crates/nsl-integration/WIRE.md) |
| **P12 — READ 응답을 계약 검증 전에 Snapshot/호출로 기록** / R11-S03 | recorder가 응답을 먼저 저장. CONFIDENTIAL 계약에 PUBLIC 응답이 오면 Runtime은 거부해도 plaintext 결과 Snapshot이 남음 | 최종 실행 거부 이전의 저장·분류 누출. Rust는 실제 계약으로 식별자·분류·타입·값·해시를 검증 후 기록 | 합성 Runtime 재현 및 8개 원본 차이. 잘못된 응답의 결과 put·호출 기록 0회; Input/인자 Snapshot은 별도 경계. [기록](../../rust/crates/nsl-replay/README.md) |
| **P13 — WRITE Replay의 전체 증거 결합 부족** / R11-S04 | 다른 invocation/tool/business reference의 검증 결과를 VERIFIED로 재생. 잘못된 요청·결과 일부는 나중에 세션이 거부하기 전 저장 | 외부 업무 증거가 섞인 재생·잘못된 성공 판정 및 불필요 저장. Rust는 저장 전·로딩·세션 생성 시 전체 identity/업무 참조 대조 | 기록된 증거의 9개 관측, live WRITE 0회. [결합 정책](../../rust/crates/nsl-replay/WRITE_REPLAY.md) |
| **P14 — READ Replay의 프로토콜 오류가 허위 일치로 사라짐** / R11-S05 | extra-call 오류가 있어도 cursor 소진만으로 완료 통과. 원실행과 재생이 같은 generic FAILED 결과가 되면 matches=true | 손상되거나 불완전한 재생을 호환성 성공으로 오판. Rust는 최초 프로토콜 오류를 보존하고 후속 실행·완료·비교 보고를 차단 | 두 NSL 버전의 4개 false-match 관측과 정상 실패 대조군. [게이트 기록](../../rust/crates/nsl-replay/R11_GATE.md), [시험](../../rust/crates/nsl-replay/tests/failure_state.rs) |
| **P15 — process timeout이 전체 생명주기를 제한하지 않음** / R12-S03 | poll만 제한하고 recv_bytes/join에 남은 deadline 미적용. 1,500ms 제한에서 약 3,222ms 뒤 COMPLETED 재현 | 응답 후 자식 종료 지연 등으로 제한 초과 실행/대기 가능. Rust는 입력·출력·자식 종료에 하나의 deadline 적용, 초과 결과 공개 차단 | 고정 Oracle 독립 archive 2회, 종료 지연 synthetic thread. cleanup 별도 보존, commit 추론/재시도 없음. [기록](../../rust/crates/nsl-integration/PROCESS.md), [시험](../../rust/crates/nsl-cli/tests/process_deadline.rs) |
| **P16 — Worker·Result·progress identity 연결 검증 부족** / R12-S04 | resolver의 semantic hash만 대조해 다른 Skill ID/버전을 실행할 수 있음. Result identity 대조와 sink의 동일 execution 내 Skill identity 고정도 부족 | 요청과 다른 작업의 실행·결과·진행 기록 혼합 가능 경계. Rust는 실행 전 Skill, terminal/반환 전 Result, 저장 전 progress의 identity 대조 | 잘못된/custom resolver와 모의 Runtime/sink 관측. 내장 exact resolver의 정상 조회 우회를 주장하지 않음. [기록](../../rust/crates/nsl-cli/WORKER.md), [시험](../../rust/crates/nsl-cli/tests/worker_boundaries.rs) |

초기 조사 이후 P07은 위 S02 근거로 수정 완료했다. P01/P07 외의 항목은
Python 수정 완료로 판정하지 않는다. 특히
P05/P06/P16은 주입 의존성이 잘못된 데이터를 반환하는 상황의 방어 경계다.
업무 환경에서의 공격 가능성·도달 가능성·영향도는 각각의 신뢰 모델로 평가해야 한다.

## 3. 별도 관리할 오류 처리·견고성 관측

| ID / Slice | 관측과 처리 | 판단·근거 |
| --- | --- | --- |
| R01 / R6-S07 | NSL 0.2 반복 CHECK ID가 ValidationSummary 생성 실패를 일으킴. Rust는 기존 CHECK/출력/계측을 보존한 타입 종료 오류로 반환 | 요약 실패의 명시적 처리 부족. 중복을 임의 제거하거나 성공 요약을 만들지 않음. [기록](../../rust/crates/nsl-runtime/README.md), [Python 요약 코드](../../nsl/runtime.py) |
| R02 / R11-S02 | Snapshot put의 hash/clock/expiry 준비 실패 전에 ID를 소비해 재시도에 공백 발생. Rust는 준비 후 counter/record를 함께 반영 | 개발 메모리 저장소의 실패 원자성 개선. 이 사실만으로 중복 업무 WRITE나 저장 손상을 주장하지 않음. [기록](../../rust/crates/nsl-audit/SNAPSHOT_CONTRACT.md) |
| R03 / R11-S02 | `utcoffset()=None`인 잘못된 tzinfo clock을 허용. Rust는 실제 offset을 요구 | 시간 증거의 입력 검증 강화. 정상 UTC/고정 offset 동작은 유지. [기록](../../rust/crates/nsl-audit/SNAPSHOT_CONTRACT.md) |
| R04 / R4-S02·S03 | `²s`, 4,301자리 정수/duration 등의 변환 실패가 Python ValueError 등으로 중단. Rust는 SourceSpan을 보존한 진단 코드 없는 타입 오류 | 실패 자체는 Oracle과 일치하며 숫자를 허용해야 한다는 뜻이 아님. 오류 계약 개선이며 보안 침해 증거는 아님. [기록](../../rust/crates/nsl-source/README.md) |
| R05 / R10-S05 | 최대 UTC 시각에서 trust expiry 산술이 OverflowError로 종료. Rust는 안전한 경로의 ExpiryOverflow로 명시 | 극단 시각의 예외 처리 경계. 정상 만료 규칙 변경 없음. [기록](../../rust/crates/nsl-trust/PREFLIGHT_SECURITY_REVIEW.md) |

## 4. 결함 개수에 그대로 합산하지 않을 승인된 강화·정책

| 항목 | 구분과 근거 |
| --- | --- |
| 승인 summary 정수 전용 | Python이 허용한 유한 float를 Rust는 문자열로 명시하도록 요구. 전환의 Float 금지·정확한 wire 계약에 따른 정책 결정이며 `0.5` 표시 자체를 취약점으로 세지 않음. [R7-S01](../../rust/crates/nsl-runtime/README.md) |
| Audit 수치 제한 | Python Audit가 NaN/Infinity 등 비표준 JSON 숫자도 허용하는 점은 canonical 상호운용성 검토 대상. Rust의 유한 소수·지수 표기까지 전부 정수 전용으로 좁힌 부분은 승인 정책이며 각 값마다 별도 결함으로 세지 않음. [R11-S01](../../rust/crates/nsl-audit/README.md) |
| Checkpoint 엄격 복원 | bool/float 버전 alias, 비정상 복합 값·자격 증명·깊이·CHECK/provenance 형태를 엄격 검사하고 clock/context 생성 전 거부. malformed state의 방어 강화로 관리하며 P02/P05와 중복 집계하지 않음. [R7-S02](../../rust/crates/nsl-runtime/README.md), [codec 계약](../../rust/crates/nsl-runtime/CHECKPOINT.md) |
| 자원 한도·Include identity | 호출자 NSO/Parser 한도, 상대 POSIX 경로·SourceId/내용 충돌, WriteIntent snapshot metadata 예산의 명시화. 새 Rust 경계 계약과 native 최악 사례를 포함하므로 개별 Python 결함으로 자동 판정하지 않음. [Include](../../rust/crates/nsl-compiler/README.md), [WRITE metadata](../../rust/crates/nsl-write/README.md) |
| 기존 모델의 호환 정책 | IdempotencyKey의 접두사/길이만 검사하는 규칙과 PayloadHash의 엄격한 16진수 검사 차이는 보존한 계약. Decimal 유효숫자 28자리·ROUND_HALF_EVEN 고정도 전환 결정이며 이 목록의 신규 결함으로 세지 않음. [Core](../../rust/crates/nsl-core/README.md) |

## 5. Python Runtime 결함 목록에서 제외할 환경·Rust 작업

- CPython 3.12 patch 버전에 따른 과잉 Base64 padding 관측 차이:
  [환경 기록](../../rust/crates/nsl-runtime/checkpoint-base64-environments.json).
  원래 Oracle CI 환경의 거부와 추가 환경의 허용을 구분한다.
- Windows 파일 구분자와 합성 ZIP creator OS 기본값에 따른 fixture 바이트 차이:
  [수집 규칙](../../rust/crates/nsl-runtime/FULL_CORPUS.md).
- CRLF checkout의 RustSec advisory envelope/고정 파일 해시 차이, Linux bundle의
  glibc ABI 호환성은 공급망·빌드·보존 계약 문제다. Python 업무 의미론 결함으로
  합산하지 않는다. [배포 근거](../../rust/distribution/README.md).
- async future 스택 크기와 깊은 metadata clone의 native stack overflow,
  LLVM profile 집계 경고는 Rust 구현·측정 과정에서 확인한 문제다.
  [Runtime](../../rust/crates/nsl-runtime/README.md),
  [metadata](../../rust/crates/nsl-write/README.md),
  [측정 계약](../../rust/qualification/COVERAGE_CONTRACT.md).

## 6. 후속 조치 권고

다음은 Python 유지보수 요청이 생길 때의 우선 검토안이다. 이 문서로 새 보안
패치·SRS 변경·운영 적용을 시작하거나 취약점 등급/CVSS를 확정하지 않는다.

1. P01 수정이 필요한 배포본에 포함됐는지 정확한 wheel/source identity로 확인.
2. P07 중복 호출, P12 기록 전 검증, P11 출력/Audit 자격 증명 검사를 우선 검토.
3. P04~P06 승인·현재 권한 바인딩과 P08~P09 검증/종료 상태를 함께 검토.
4. P10은 trusted key 등록 정책·실제 crypto backend 조건까지 포함하여 검토.
5. P02/P03 타입 계약, P13/P14 Replay 신뢰성, P15/P16 실행 경계와
   R01~R05의 오류 계약을 각각 독립적인 회귀 시험과 함께 다룸.

어떤 Python 패치도 Oracle `28a949e`의 관측을 덮어쓰지 않는다. 현행 Python
maintenance 수정, 고정 Oracle, 승인된 Rust 차이를 별도 식별자로 유지한다.
이번에는 새 코드·test·coverage·원격 CI 실행이나 배포 변경을 하지 않았다.

R15-S02·S03 운영 acceptance 미완료, R15-S04 NOT_READY, Oracle·parity lock
동결 및 운영 접속·보호된 설정 참조 해석·설정 변경 금지도 유지한다.
