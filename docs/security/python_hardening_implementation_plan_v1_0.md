# Python NSL 개선 구현 계획 v1.0

작성일: 2026-12-14. 계획 ID: PYH-PLAN-01.
상태: **PYH-S01~S19 COMPLETE — 개발·격리 후보 검증 / 운영 보류 유지**.
S05는 승인된 PyNaCl 1.6.2·prime-order 검증과 로컬·Linux/Windows CI를 완료했다.
기준 소스: `3100ccf58ff70658e3bc08f4670af2f9895ad8ae`.

## 1. 목적과 이번 산출물

[Rust 전환 발견 사항](python_findings_from_rust_transition.md)의 P01~P16과
R01~R05를 Python 유지보수 작업으로 추적한다. 우선순위는 업무 부작용·정보
노출·권한/승인·증거 신뢰성·타입/실행 계약을 기준으로 정하며 CVSS나 운영
침해 판정은 아니다. 모의 의존성 오류와 일반 Runtime 재현을 계속 구분한다.

계획 초안은 문서 한 개로 작성했으며 실제 Slice 수행 결과는 별도 기록한다.
이 계획 문서 자체는 Python/Rust 소스·SRS/traceability·version·lock·운영 설정
변경이나 릴리스·배포 승인, R15의 추가 Slice가 아니다. 아래 상태와 연결된
Slice 근거를 통해 실제 검증·구현 범위를 구분한다.

계획의 개발 완료는 합성·격리 검증과 CI로 판단할 수 있다. 실제 운영 tenant를
개발 착수의 필수 입력으로 요구하지 않는다. 실제 배포 적용은 별도 범위다.

## 2. 고정 기준과 현재 상태

| 항목 | 보존 기준 |
| --- | --- |
| Behavioral Oracle | `28a949ec96581cbdc52c8133527b23bb5b72ee0a` |
| Oracle lock SHA-256 | `0fa65de90dd3fb1742e51754615cd14bfab371128e92338d985191648d1d37ce` |
| Rust Core / bundle source | `8352c9eefd89d28ca242198fc2d14316a342b5fd` |
| Rust parity lock SHA-256 | `0b75d92fce9abbc420eaaaf560e729fc314713708bf6d890c33a523b4fb16074` |
| P01 기존 Python 보안 패치 | `c24a97546617f37fba2a4f27276b229fe5538db0`; 현행 소스 반영, 배포 적용 여부는 별도 |
| Python 배포 버전 | 기존 승인 배포 `0.2.1` 보존; 개발·CI 후보 `0.3.0rc1` 검증 완료 |
| Rust 전환 운영 상태 | R15-S02·S03 운영 acceptance 미완료, R15-S04 NOT_READY |

P01은 [기존 패치](read_contract_metadata_patch.md)와 회귀 시험을 재사용한다.
P02~P16, R01~R05는 추가 Python 수정 미완료로 시작한다. 기존 발견 사항
문서가 기록한 과거 재현 결과를 새 패치의 검증 결과로 사용하지 않는다.

Oracle wheel·기존 Platform 승인 wheel·기존 bundle/admission·코퍼스·스냅샷은
각각 원래 식별자로 보존한다. 새 유지보수 wheel로 같은 파일을 덮어쓰거나
고정 Oracle이 수정된 것으로 표현하지 않는다.

## 3. 소스·검증 경계와 작업 방식

### 3.1 유지보수 브랜치와 frozen Rust 검증

[freeze 검사](../../rust-transition/parity/check_lock.py)의 `source_equivalence`는
Core source 이후 metadata 이외의 변경을 거부한다. 따라서 개선된 Python HEAD를
기존 Rust parity 후보와 동일한 소스라고 제출할 수 없다.

실행 구조는 다음과 같다. S01에서 별도 유지보수 branch, 원본 검증용 detached
checkout, 기존 Python workflow의 baseline 수동 CI 실행을 확인했다.

1. 별도 `codex/python-nsl-hardening` 브랜치/worktree에서 Python을 개선한다.
2. Python 품질·maintenance 차등 검증은 해당 패치 commit을 대상으로 실행한다.
3. 기존 Rust freeze 검증은 별도의 깨끗한 checkout에서 위 동결 NSL commit과
   원래 lock·원래 검증기를 사용한다. 유지보수 checkout의 변경을 숨기는 방식으로
   검증기를 실행하거나 allowlist를 넓히지 않는다.
4. native 코드·Rust dependency 변경이 없으면 과거 Rust coverage를 기존 근거로
   표시한다. Python 개선 후 Rust coverage를 새로 측정했다고 보고하지 않는다.

기존 [Python 품질 workflow](../../.github/workflows/nsl-quality.yml)는 master 대상
push/PR과 수동 실행을 지원한다. 유지보수 브랜치의 SHA에 대한 수동 실행을
사용할 수 있다. 자동 trigger나 별도 job을 추가해야 하면 PYH-S01에서 범위를
정하고 기존 Rust workflow·동결된 스냅샷을 수정하지 않는다.

### 3.2 세 구현과 관측의 구분

| 대상 | 역할과 검증 |
| --- | --- |
| 고정 Python Oracle | 원래 허용/실패·바이트·해시를 보존. 기존 관측을 새 기대값으로 재생성하지 않음 |
| 현행 Python maintenance | 문제별 새 회귀 시험·실행 순서·부작용 차단·품질 기준 검증 |
| 동결 Rust 후보 | 이미 승인된 강화 동작의 비교 근거. 새 Python 결과를 이유로 재동결하지 않음 |

각 수정은 “원래 Oracle 관측 → 현행 Python의 변경 결과 → 승인된 Rust 규칙과의
관계”를 별도 기록한다. 정상 입력의 NSO·계약·업무 해시·결과는 계속 비교한다.
변경 대상의 잘못된 입력에 대해서만 명시적인 거부/상태 차이를 허용한다.
기존 전체 코퍼스 PASS라는 표현으로 새 차이를 숨기지 않는다.

### 3.3 구조 검토와 재사용

- Runtime의 공통 값 검증은 Core/TypeRef가 소유하도록 검토한다.
  [기존 Tool 값 검사](../../nsl/tools.py)의 규칙과 복제·불일치가 생기지 않게 한다.
- 자격 증명 탐지·경로 마스킹은 [data_protection](../../nsl/data_protection.py)를
  재사용한다. 새로운 정규식 목록이나 실제 비밀값 fixture를 만들지 않는다.
- 계약·principal·승인 증거는 명시적으로 전달하고 실제 현재 catalog/Skill과
  대조한다. 플래그 하나나 호출자 생성 해시가 권한을 대신하지 않는다.
- Runtime의 업무 I/O는 기존 port를 유지한다. Core/Runtime에 SQL·HTTP·파일
  접근이나 Platform 의존성을 추가하지 않는다.
- 구조상 안전한 시험이 어려우면 해당 Slice 안에서 먼저 리팩터링하고
  동작 보존 회귀를 확인한다. 전체 Runtime 재작성은 계획 범위 밖이다.

## 4. Slice 순서와 산출물

한 번에 한 Slice만 구현·검증한다. PYH-S01이 기준·계약을 먼저 확정하고,
기본 실행 순서는 S02→S18, 마지막은 S19다. 우선순위는 계획 순서이며
현재 운영 취약점 심각도 등급을 뜻하지 않는다.

| Slice / 검증 ID | 대상 | 변경 위치·구현 범위 | 필수 완료 근거 |
| --- | --- | --- | --- |
| **PYH-S01 / TEST-PYH-01** | 기준 확정·P01 | 현재 소스/환경·원래 관측·기존 패치 반영을 기록. 아래 D01~D05와 SRS 세부 매핑, 유지보수 CI 실행 경계를 검토. 새 도구 프레임워크 대신 기존 회귀 시험·보고 형식을 재사용 | 실제 patch commit의 baseline quality, P01의 NSO 1.0/1.1 거부와 provider 0회, 정상 READ/Controlled WRITE 대조군, 고정 기준물 hash 보존 |
| **PYH-S02 / TEST-PYH-02** | P07 예약 disposition | [write_execution](../../nsl/write_execution.py), [idempotency](../../nsl/idempotency.py), Runtime 호출부. CREATED/REUSED/PENDING/CONFLICT를 명시적으로 분기; 기존 Python 호출자의 반환·오류 계약을 함께 정리 | CREATED 1회, REUSED/PENDING/CONFLICT 신규 요청 저장·provider 0회, 원래 결과 참조·pending 보존, payload 충돌 거부, 실제 mock 동시 예약 |
| **PYH-S03 / TEST-PYH-03** | P12 READ 기록 전 검증 | [replay](../../nsl/replay.py)의 recorder에 실제 catalog/ToolContractValidator 경계 연결. 응답 식별자·분류·타입·값·hash 검증 후 저장/호출 append | 잘못된 응답은 provider 1회·결과 Snapshot put 0회·호출 기록 0개. 정상 CONFIDENTIAL 결과는 기존 보호 port 사용. Input/인자 Snapshot과 구분 |
| **PYH-S04 / TEST-PYH-04** | P11 Audit·Result 정보 보호 | [audit](../../nsl/audit.py), [integration](../../nsl/integration.py)의 기록/인코딩 전 Core 검사. 정상 correlation identity는 유지하고 위반 데이터는 거부 | metadata·출력·CHECK·오류·provenance·중첩 key/value 검사. Audit 거부 시 hash/sink/counter 변경 0, Result 거부 시 공개 바이트 반환 0. 실제 비밀 대신 합성 marker |
| **PYH-S05 / TEST-PYH-05** | P10 약한 Ed25519 키 | [crypto adapter](../../nsl/adapters/ed25519.py), [NSP 검증](../../nsl/nsp_verification.py). D04의 검토된 backend/키 검증 방안을 선택한 뒤 strict 거부 적용 | 원래 weak-key 관측 거부, 정상 교차 언어 서명/검증·변경 메시지 거부, malformed/noncanonical/약한 key·R·S 경계, 기존 signed bytes 유지, dependency 영향 기록 |
| **PYH-S06 / TEST-PYH-06** | P04 승인 재시도 | [approval](../../nsl/approval.py)의 동일 요청 ID payload/intent 검사 순서를 staging/capture/save/publish 앞으로 이동 | 누락/불일치 시 context·version·map·CHECK/출력 보존, save/publish 0회. 정상 동일 재시도·미발행 checkpoint 복구 유지, 저장 후 실패의 실제 수락 여부를 추론하지 않음 |
| **PYH-S07 / TEST-PYH-07** | P05 resume | principal 검증을 claim 전에 수행. 획득 직후 execution/business/version 대조, 원래 획득 token으로 release | 잘못된 principal은 claim 0회; 다른 checkpoint는 restore/proof/consume 0회·release 시도. release 실패 시 최초 오류와 정리 실패 보존. 중복·동시 resume와 정상 재시도 |
| **PYH-S08 / TEST-PYH-08** | P06 WRITE 권한·Skill 바인딩 | [validation](../../nsl/validation.py)의 WriteGuard 및 명시적 request 모델에 현재 principal·실제 계약·admitted Skill 연결. scope/risk/version/hash/semantic identity 대조 | 거부 시 policy/reservation/storage/provider 0회. 자체 일관된 새 계약 증거만으로 기존 Skill 승인 우회 불가. 재컴파일+새 승인 정상 경로, 정책 회수/만료 |
| **PYH-S09 / TEST-PYH-09** | P02·P03 타입·산술 | 공통 재귀 값 검증을 Input/Context·FOREACH/EMIT·외부 IR 평가 경계에 적용. Int/Int DIV 결과는 Decimal. canonical 산술 규칙 보존 | 잘못된 복합 값은 본문/출력 행 추가 전 거부. 사용하지 않은 Input/Context도 검사. Bool/Int 구분·누락/추가 field·원소·중첩·Decimal finite 경계. 정상 Decimal/Money 해시·정밀도 대조 |
| **PYH-S10 / TEST-PYH-10** | P08 사후 검증 바인딩 | [verification](../../nsl/verification.py)에 원래 요청 계약 해시와 현재 계약 대조. 관측 시각은 commit 이상, 허용 오차 0µs | 계약 drift는 READ/NOT_REQUESTED 선택 전 거부. -1/0/+1µs 관측, 외부 identity 거부 우선순위. stale은 COMMITTED 유지·검증 UNKNOWN·재시도 0회 |
| **PYH-S11 / TEST-PYH-11** | P09·R01 결과·요약 | [runtime](../../nsl/runtime.py), [runtime_models](../../nsl/runtime_models.py)의 최종 상태/ValidationSummary 실패를 명시적으로 처리 | COMMITTED+VERIFIED 정상 suffix/EMIT; 검증 FAILED/UNKNOWN은 COMMITTED 증거를 유지하며 RECONCILIATION_REQUIRED. 반복 CHECK ID 요약 실패는 원래 CHECK/출력/계측 보존, 위조 성공 요약 없음 |
| **PYH-S12 / TEST-PYH-12** | P13 WRITE Replay | [write_replay](../../nsl/write_replay.py), [recorded executor](../../nsl/write_replay_execution.py). 저장 전·load·session 생성 시 요청/결과/검증 전체 identity·업무 참조 대조 | 불일치 Snapshot put 0회, 변조된 저장/로딩 결과로 session 생성 불가. COMMITTED/NOT_COMMITTED/UNKNOWN 모든 상태, NOT_REQUESTED 포함. live WRITE/예약/claim/새 증거 저장 0회 |
| **PYH-S13 / TEST-PYH-13** | P14 READ Replay | 최초 프로토콜 오류를 latch하고 후속 execute/assert_consumed/Runtime 비교 전에 전파 | 같은 generic FAILED 결과의 false match 차단. 최초 오류 이후 추가 Snapshot read/유효 소비 0회, 최초 경로 유지. 정상 업무 실패는 계속 비교 가능 |
| **PYH-S14 / TEST-PYH-14** | P15 process deadline | [process_isolation](../../nsl/process_isolation.py)의 시작·입력·수신·직접 자식 종료를 하나의 monotonic deadline으로 감시; bounded cleanup 별도 | deadline 직전/정확/직후, 결과 수신 후 종료 지연·입력/출력 막힘·crash·malformed/초과 frame. 늦은 결과 공개 0, TIMED_OUT 유지, cleanup 증거 보존, 자식 수거 확인 |
| **PYH-S15 / TEST-PYH-15** | P16 Worker/progress | [worker](../../nsl/worker.py)와 integration sink의 실행 전 Skill, terminal/반환 전 Result, 저장 전 progress identity 대조 | resolver Skill drift는 Runtime/provider 0회. Result drift는 terminal publish/반환 0회. sink 거부는 history/sequence/bytes 보존. 정상 순서·terminal 후 거부·전달 실패 유지 |
| **PYH-S16 / TEST-PYH-16** | R02·R03 Snapshot 실패 원자성 | InMemorySnapshotStore의 hash·clock awareness·expiry·복사 준비를 ID/record commit 전에 수행. 보호 adapter 영향도 함께 확인 | hash/clock/overflow 실패 후 counter와 기존 records 보존; 정상 retry ID, naive/None-offset clock 거부, TTL -1/0/+1µs. 개발 메모리 store의 근거를 운영 DB 내구성으로 확대하지 않음 |
| **PYH-S17 / TEST-PYH-17** | R04 소스 숫자 변환 오류 | [syntax](../../nsl/syntax.py)의 Lexer/Parser 숫자 변환 실패를 안전한 SourceSpan 포함 타입 오류로 정리. 기존 일반 진단 우선순위 검토 | `²s`, Unicode 숫자, 4,299/4,300/4,301자리, duration 확장값·malformed Decimal. 원문/위치 보존, 오류 code 정책은 D01에서 확정 |
| **PYH-S18 / TEST-PYH-18** | R05 trust 시각 overflow | [preflight](../../nsl/preflight.py)의 expiry 산술 오류를 명시적 안전 오류로 정리 | 최소/최대 UTC 시각과 실제 만료 산술의 경계, 미래·만료 판정 우선순위 유지. 정상 검증 결과/해시 불변 |
| **PYH-S19 / TEST-PYH-19** | 유지보수 후보 종합 검증 | 모든 완료 Slice의 새 증거·남은 정책 결정·API 변경·source/dependency/wheel 식별자를 모아 후보 보고. D05에 따라 별도 새 version/wheel 후보 준비 | 전체 Python quality·Linux/Windows CI·wheel build/install/해시 검증, 정상/변경 차등 매핑, 동결물 원래 checkout 검증. 배포/등록/자동 업데이트는 포함하지 않음 |

### 구현 순서에서 지켜야 할 선행 관계

- S02~S18은 S01의 작업·검증 계약 이후 진행한다.
- S03은 기존 ToolContractValidator를 재사용하고, S09에서 공통 타입 검증을
  정리할 때 S03의 기록 순서 회귀도 다시 포함한다.
- S07은 S06의 정상 재시도·저장/발행 경계를 보존한다. S08은 P01의 실제 계약
  권한 패치와 중복되거나 약해지는 경로를 만들지 않는다.
- S11은 S02/S08/S10의 결과·거부 계약을 연결한다. S12/S13은 그 상태와
  S03/S04의 검증된 기록만 비교하며 정상 업무 실패와 프로토콜 실패를 구분한다.
- S15는 S04의 Result 검사와 S14의 timeout/정리 결과를 보존한다.
- S19는 위 Slice의 구현/검증 상태가 모두 명시된 뒤 수행한다. 미결정 정책과
  미완료 작업은 보고서에서 남기며 전체 완료로 바꾸지 않는다.

### 특히 확인할 부작용 순서

```text
현재 신원·Skill/실제 계약·승인·증거 바인딩 검증
→ 현재 정책·precondition 확인
→ 예약 disposition 판단
→ CREATED만 WRITE_REQUESTED 내구성 증거 확인
→ provider 최대 1회
→ 실제 commit 결과·정리 관측 보존
→ 내구성 결과 증거
→ 원래 계약의 READ 검증
→ 최종 상태·허용된 suffix/EMIT
```

실패 지점마다 실제 호출 수·순서·변경 전후 상태를 검증한다. backend가 쓰기를
수락한 뒤 오류를 반환한 경우를 단순 rollback으로 간주하지 않는다. timeout은
commit 판정 근거가 아니며 자동 WRITE 재시도와 Python/Rust 중복 live WRITE는 0회다.

## 5. 구현 전에 확정할 계약 결정

아래 표는 초기 구현 전 결정 기준이다. 실제 D01/D02/D04 승인·이전은 각 완료 Slice 기록을,
D05의 0.3.0rc1 후보 선택·검증은 S19 기록을 따른다. D03의 미채택 backlog는 유지한다.
기존 Rust에 대한 승인만으로 아래 Python 변경이 자동 승인된 것으로 보지 않는다.
영향 있는 Slice에서 실제 Python API·호출자를 확인해 구체적으로 확정한다.

| 결정 | 권장 방향 | 적용 시점 |
| --- | --- | --- |
| **D01 — 오류 계약** | 기존 Python typed exception과 안전한 공개 오류 경계를 우선 재사용. 새 오류에는 안전한 경로/SourceSpan·상태 보존을 제공하되 새로운 NSL 진단 코드를 임의 발급하지 않음. Rust 타입 이름·codeless 동작을 그대로 Python public API로 복사하지 않음 | S01에서 기존 CLI/Runtime/Worker 호출자별 설계, 각 Slice 전 최종 대조 |
| **D02 — WRITE builder 반환·Guard 필수 인자** | CREATED와 REUSED/PENDING을 분리하고 실제 current contract/Skill을 필수로 전달. 기존 공개 builder 반환형/constructor 변경과 host 의무를 명시; 검증 없는 legacy fallback 금지 | S02·S08 구현 전 |
| **D03 — canonical/metadata 정책** | 기존 버그 수정과 새 입력 제한을 별도 관리. 승인 summary의 유한 float 금지, Audit의 정수 전용 확대, Checkpoint/Include/자원 한도 강화는 영향 조사 후 별도 승인 범위로 채택 | 관련 수정 전; 이번 기본 Slice에 자동 추가하지 않음 |
| **D04 — strict crypto 구현** | 검토된 backend/공개 검증 API·키 등록 정책을 평가하고 정상 서명 호환성을 입증. 자체 곡선 산술·특정 약한 키 하나만 차단하는 임시 우회는 사용하지 않음 | S05 코드 변경 전, dependency 변경이면 공급망 검토 포함 |
| **D05 — 버전·artifact 배포** | 동작이 달라진 wheel을 기존 0.2.1 승인 파일에 덮어쓰지 않음. 새 유지보수 버전 후보(예: 0.2.2)의 compatibility/release note·배포 식별자를 확정 | S01에서 방향 기록, S19의 패키징 전에 확정; registry publish·Platform 설치는 별도 요청 |

Checkpoint의 bool/float alias·자격 증명·재귀 타입 검사, JSON의 NaN/Infinity,
큰 수/깊이의 자원 한도는 별도 정책 backlog로 남긴다. P02/P05와 겹치는 공통
검증은 관련 Slice에서 다루되 외부 wire schema나 전체 default 한도를 바꾸는
확대는 D03을 거친다. 승인되지 않은 확대를 S19 완료 조건에 추가하지 않는다.

OS별 ZIP metadata·POSIX 수집기·CPython Base64 환경 차이, Rust async future
스택·LLVM 계측·glibc ABI는 이번 Python 버그 수정 목록에 합산하지 않는다.
근거는 [원래 분류](python_findings_from_rust_transition.md)를 따른다.

## 6. 테스트와 차등 검증 계약

### 6.1 공통 테스트 설계

| 축 | 필수 검증 |
| --- | --- |
| 수·크기·시간 | 적용 가능한 한도마다 0/1/MAX−1/MAX/MAX+1; TTL·commit 관측은 -1/0/+1µs. 명시된 실제 한도 사용 |
| 컬렉션/타입 | empty/single/MAX/초과, nested List/Record, missing/extra/중복 필드, Bool/Int, finite Decimal/Money, Unicode |
| 권한·증거 | 현재 principal/tenant/scope/Skill/contract·payload/intent·승인/claim/version의 각각 한 필드 변경 및 복합 불일치 |
| 실패·정리 | port 호출 전/수락 전/수락 후 오류, cancel/timeout/cleanup 오류, stale/중복·동시 호출, 저장 후 ACK 손실 |
| 보존 | 거부 전후 context·counter·version·기존 CHECK/출력·receipt·원래 business reference 비교; 새 부작용 0회 |
| 대조군 | 정상 READ/승인/WRITE·정상 재시도·검증 성공·결정적 업무 실패를 포함하여 전체 차단 구현이 통과하지 못하게 함 |

기존 [Python 시험](../../tests/)과 원래 Rust fixture를 근거로 사용한다.
pytest의 예상 거부를 실제로 검증하고 xfail/skip이나 넓은 예외 catch로 PASS를
만들지 않는다. 모의 provider·isolated process만 사용하고 실제 업무 데이터를
수집하지 않는다. 환경별로 불가능한 시험은 정확히 범위를 보고한다.

### 6.2 품질 게이트

각 구현 Slice에서는 프로젝트 가상환경으로 권위 있는 전체 회귀/coverage 명령을
한 번 실행한다. 별도 pytest coverage 실행을 겹쳐 과거 결과를 덮어쓰지 않는다.
실패 후 수정이 필요하면 변경 이유와 재실행 결과를 기록한다.

```bash
.venv/bin/python tools/run_quality.py
```

Windows:

```powershell
.\.venv\Scripts\python.exe tools\run_quality.py
```

- 회귀 실패 0, statement **99.00% 이상**, branch **98.00% 이상**.
- 소수점 두 자리로 보고하되 원래 분자/분모와 반올림 전 threshold를 보존한다.
- `test/` basetemp·coverage 출력, 기존 architecture/performance/certification,
  traceability/readiness 검증을 유지한다.
- 실패 상태에서는 commit/push하지 않는다. 불필요한 측정 제외·threshold 완화나
  기존 NSL v0.1 CONDITIONAL 항목의 근거 없는 승격은 하지 않는다.
- CI는 패치의 정확한 commit SHA에 대해 Linux/Windows job 완료를 확인한다.
  Windows의 기존 wheel build/install 검사와 실제 dependency 정보를 기록한다.
  계획 문서만 작성한 결과를 CI/패키징 검증으로 간주하지 않는다.

### 6.3 완료 시 Slice별 기록

각 Slice는 source SHA, 관련 P/R ID와 SRS ID, 실제 verification/test selector,
원래 실패 관측, 수정 후 결과, 부작용 수/순서, 정상 byte/hash 대조, 공개 API
변경과 승인 결정, Python/crypto/OS 버전, quality 수치, CI URL/job SHA를 남긴다.
아직 얻지 않은 결과를 PASS로 미리 채우지 않는다.

새 fixture는 별도 maintenance 이름/경로로 두고 실제 파일 SHA-256을 기록한다.
Oracle가 원래 허용한 결과와 개선 Python의 거부 기대값을 별도 필드로 유지한다.
고정 코퍼스·기존 원본 보고서를 재생성하여 수정 결과에 맞추지 않는다.

## 7. SRS·traceability 처리

아래는 관련 기존 요구사항의 **검토 후보**다. 문서만으로 Requirement 상태나
fingerprint를 변경하지 않는다. S01에서 원문과 정확한 테스트를 대조해 세부
매핑을 확정하고 구현된 Slice에서 maintenance 검증 근거를 추가한다.

| 개선 범위 | 기존 요구사항 검토 후보 |
| --- | --- |
| P01 권한 패치 보존 | NSL-REQ-005, NSL-READ-001, NSL-SEC-015, NSL-TOL-201, NSL-IR-205, NSL-CTX-210 |
| P04·P05 승인/재개 | NSL-APR-004~013, NSL-CTX-207~210 |
| P06·P07 WRITE/멱등성 | NSL-WRT-009/011, NSL-IDM-001~008 |
| P08·P09 검증/결과 | NSL-VFY-001~005, NSL-STS-201~205, NSL-RSL-201~203 |
| P10 신뢰 | NSL-SIG-001~006 |
| P11~P14 보호·Replay | NSL-SEC-016, NSL-RPL-001~007, NSL-RPL-201~203 |
| 타입·Worker/process·견고성 | 원래 Source/Runtime·통합 요구사항과 오류 계약을 S01에서 추가 대조 |

[v0.1 ledger](../../requirements/nsl_v0_1_traceability.json)와
[v0.2 ledger](../../requirements/nsl_v0_2_traceability.json)의 기존 구현 Slice·
SRS 원문을 보존한다. row 변경에 필요한 명시적 fingerprint 재기준 절차는
기존 검증기를 따른다. 새로운 Python 계약이 기존 SRS를 넘어가면 별도 결정을
기록하며 기존 요구사항을 조용히 재정의하지 않는다.

## 8. 중지 조건과 완료 판정

다음 상황에서는 영향 있는 구현을 멈추고 실제 증거·대안·권장안을 제시한다.

- 원래 관측이 현재 환경에서 재현되지 않거나 기록·source/환경이 서로 다름.
- 새 공개 API/오류/상태·version·dependency·한도 정책이 위 계획을 넘어감.
- 정상 입력의 NSO/업무 hash·분류·권한·Decimal 산술이 예상 밖으로 변경됨.
- 거부 이전의 provider/저장/claim/발행이 발생하거나 cleanup 실패가 은폐됨.
- 동결된 Oracle/parity lock·원본 corpus/admission을 변경해야만 진행 가능함.
- 품질 실패·설명되지 않는 플랫폼 차이·보호된 설정이나 실제 운영 권한이 필요함.

현재 계획의 완료는 S01~S19에 대한 근거와 미결정 정책의 명시, 필요한
maintenance 후보 검증을 뜻한다. frozen Rust의 새 승인, 실제 운영 노출 해결,
Platform 배포 완료, Python 운영 경로 제거를 뜻하지 않는다.

**PYH-S01은 완료**했으며 근거는
[S01 baseline·계약 기록](python_hardening_s01_baseline.md)과
[기계 판독 기록](python_hardening_s01_baseline.json)에 있다.
**PYH-S02**의 로컬·Linux/Windows CI 완료 기록은
[예약 분기·API 이전 기록](python_hardening_s02_write_preparation.md)에 있다.
S03 이후의 수행 상태는 아래 각 Slice의 완료 기록을 따른다. S04의 수정 전 관측과 사용자 승인
결정은 [보호 경계 결정안](python_hardening_s04_boundary_proposal.md)에 있다.
S02의 수정 전 재현과 승인된 공개 API 범위는
[D02 결정안](python_hardening_s02_api_proposal.md)에 있다.
S02의 D02-A 승인은 builder/CREATED 실행 경계에 한정하며 S08의 Guard 인자
변경을 미리 확정하지 않는다. **PYH-S03도 완료**했으며 로컬·Linux/Windows
CI와 Oracle 차등 근거는 [READ 기록 개선](python_hardening_s03_read_recording.md)과
[기계 판독 기록](python_hardening_s03_verification.json)에 있다.
**PYH-S04도 완료**했으며 로컬·Linux/Windows CI와 Oracle 차등 근거는
[Audit·Result 보호 기록](python_hardening_s04_audit_result_protection.md)과
[기계 판독 기록](python_hardening_s04_verification.json)에 있다.
PYH-S05의 D04-A는 사용자 승인 후 구현했다. 수정 전 재현·선택한 의존성·정책은
[strict Ed25519 결정안](python_hardening_s05_strict_ed25519_proposal.md)에 있다.
**PYH-S05도 완료**했으며 근거는 [strict Ed25519 기록](python_hardening_s05_strict_ed25519.md)과
[기계 판독 기록](python_hardening_s05_verification.json)에 있다.
**PYH-S06도 완료**했으며 로컬·Linux/Windows CI, 원본 81개 보존과 8개 명시적 차이의
근거는 [승인 재시도 기록](python_hardening_s06_approval_retry.md)과
[기계 판독 기록](python_hardening_s06_verification.json)에 있다.
**PYH-S07도 완료**했으며 로컬·Linux/Windows CI, 원본 120개 보존과 10개 명시적 차이의
근거는 [resume 경계 기록](python_hardening_s07_resume_boundary.md)과
[기계 판독 기록](python_hardening_s07_verification.json)에 있다.
**PYH-S08도 D02 A안으로 완료**했다. 승인 당시 API·host 이전안과 관측은
[Guard API 결정안](python_hardening_s08_guard_api_proposal.md)과
[수정 전 검토](python_hardening_s08_review.json)로 보존한다.
로컬·Linux/Windows CI, 비교 범위·명시적 차이, 정상 record hash 보존과 host 순서의 근거는
[WRITE Guard 기록](python_hardening_s08_write_guard.md)과
[기계 판독 기록](python_hardening_s08_verification.json)에 있다.
**PYH-S09도 완료**했다. P02·P03의 공통 값 검사와 Decimal 결과 선언,
원본 1,363개 대조와 명시적 거부 차이, 5,646개 회귀 시험·Linux/Windows CI의 근거는
[타입 경계 기록](python_hardening_s09_value_types.md)과
[기계 판독 기록](python_hardening_s09_verification.json)에 있다.
**PYH-S10도 승인된 A안으로 완료**했다. 원래 요청·계약·전체 식별자·관측 시각 바인딩과
원본 289개 중 284개 byte 일치·5개 명시적 차이, 6,002개 회귀·Linux/Windows CI의 근거는
[사후 검증 기록](python_hardening_s10_post_write_verification.md)과
[기계 판독 기록](python_hardening_s10_verification.json)에 있다.
[API 결정안](python_hardening_s10_api_proposal.md)과
[수정 전 검토](python_hardening_s10_review.json)는 승인 전 기록으로 보존한다.
**PYH-S11도 승인된 A안으로 완료**했다. COMMITTED의 검증 실패는 RECONCILIATION_REQUIRED로
표시하고 요약 실패는 원본 증거를 보존한 기존 실패 Result로 반환한다. 원본 263개 중
257개 byte 일치·6개 명시적 차이, 6,061개 회귀·Linux/Windows CI의 근거는
[종료 처리 기록](python_hardening_s11_finalization.md)과
[기계 판독 기록](python_hardening_s11_verification.json)에 있다.
[오류 결정안](python_hardening_s11_error_proposal.md)과
[수정 전 검토](python_hardening_s11_review.json)는 승인 전 기록으로 보존한다.
**PYH-S12도 완료**했다. WRITE Replay의 전체 식별자·업무 참조를 저장 전·로딩·
세션 생성 시 검증한다. 원본 111개 중 102개 byte 일치·9개 저장 전 거부,
6,320개 회귀·Linux/Windows CI의 근거는
[WRITE Replay 기록](python_hardening_s12_write_replay.md)과
[기계 판독 기록](python_hardening_s12_verification.json)에 있다.
**PYH-S13도 완료**했다. READ Replay 최초 프로토콜 오류를 보존하고 후속 실행·완료·
비교 보고서 생성을 차단한다. 원본 통합 49개 중 21개 byte 일치·28개 오류 전파,
4개 false match 차단과 READ 215개 대조, 6,448개 회귀·Linux/Windows CI의 근거는
[READ Replay 기록](python_hardening_s13_read_replay.md)과
[기계 판독 기록](python_hardening_s13_verification.json)에 있다.
**PYH-S14도 승인된 A안으로 완료**했다. 전체 process deadline과 별도 정리 예산·증거·
미완료 자원 소유권을 구현했다. Windows의 pending 수신 문제를 공개 poll 기반으로
보강했으며 원본 process 56개 byte 일치·지연 종료 결과 공개 차단,
6,583개 회귀·Linux/Windows CI의 근거는
[process 기록](python_hardening_s14_process_deadline.md)과
[기계 판독 기록](python_hardening_s14_verification.json)에 있다.
**PYH-S15도 승인된 A안으로 완료**했다. 기존 Python coded 오류·Skill 거부 FAILED
이벤트를 유지하면서 실행 전 Skill, terminal 전 Result, 저장 전 progress identity를
검증한다. 원본 69개 중 53개 byte 일치·16개 명시적 차이와 6,736개 회귀·
Linux/Windows CI의 근거는 [Worker 기록](python_hardening_s15_worker_bindings.md)과
[기계 판독 기록](python_hardening_s15_verification.json)에 있다.
**PYH-S16도 완료**했다. Snapshot 준비/commit 분리와 실제 offset clock 검증을
메모리 저장소·보호 adapter에 적용했다. 원본 156개 중 147개 byte 일치·9개 명시적 차이,
local 상태 실패 원자성과 외부 seal 효과의 구분, 7,119개 회귀·Linux/Windows CI 근거는
[Snapshot 기록](python_hardening_s16_snapshot_atomicity.md)과
[기계 판독 기록](python_hardening_s16_verification.json)에 있다.
**PYH-S17도 사용자 승인 A안으로 완료**했다. 숫자 변환 CompileError 하위 타입에 원래
SourceSpan을 보존하고 Lexer/Parser phase code·CLI 검증 오류를 연결했다. 원본 180개 중
154개 byte 일치·26개 승인된 오류 매핑 변경, malformed Decimal trap on/off 거부,
7,554개 회귀·Linux/Windows CI의 근거는 [숫자 변환 기록](python_hardening_s17_numeric_conversion.md)과
[기계 판독 기록](python_hardening_s17_verification.json)에 있다.
[오류 계약 결정안](python_hardening_s17_error_proposal.md)·[수정 전 검토](python_hardening_s17_review.json)는
원래 관측으로 보존한다.
**PYH-S18도 완료**했다. 기존 TrustPreflightError로 expiry 산술 overflow를 안전하게 거부한다.
미래·기존 identity/binding·만료 우선순위와 정상 결과/해시는 유지한다. 원본 83개 중
82개 byte 일치·1개 명시적 오류 매핑 변경, UTC 최소/최대·실제 만료 경계,
7,800개 회귀·Linux/Windows CI의 근거는 [trust 시각 기록](python_hardening_s18_trust_expiry.md)과
[기계 판독 기록](python_hardening_s18_verification.json)에 있다.
**PYH-S19도 완료**했다. 사용자 승인 D05의 배포 후보 0.3.0rc1로 source-bound wheel·SHA-256과
별도 개발/CI venv 설치를 검증했다. S01~S18 보고서 18개·source hash 1,170개·검증 입력 417개의
이력을 보존하고 새 후보 7,823개 회귀·Python coverage·Linux/Windows CI를 완료했다.
[후보 종합 검증](python_hardening_s19_candidate.md)·[기계 판독 기록](python_hardening_s19_verification.json)과
[호환성·이전 기록](python_hardening_s19_compatibility_notes.md)을 따른다.
[버전 결정안](python_hardening_s19_release_proposal.md)·[선행 점검](python_hardening_s19_prerequisite_review.json)은
이전 관측으로 보존한다. 이 완료는 개발·격리 후보 검증이며 stable release/publish·Platform
설치/admission·R15 운영 acceptance 완료가 아니다. Oracle·parity lock·운영 보류는 유지한다.
