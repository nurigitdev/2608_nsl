# PYH-S04 — Audit metadata와 공개 Result 보호

작성일: 2026-12-15. 검증 ID: TEST-PYH-04.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `6250db5449a60ad9bdfe03087c4bbe4e5a16b420`.
검증된 구현: `70b3e5455f07c928c2ad7f979c57f2ce337fe4dc`.
최종 근거: [기계 판독 검증 기록](python_hardening_s04_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P11만 수행한다.
PYH-S05 이후·version/dependency·운영 접속/배포는 포함하지 않는다.

## 1. 승인된 경계와 구현

사용자는 [결정안](python_hardening_s04_boundary_proposal.md)의 두 권장안을
명시적으로 선택했다. Rust의 과거 승인을 Python 승인으로 대신하지 않았다.

### Audit

[audit](../../nsl/audit.py)의 metadata 검사에서 기존 redact_text 규칙을
재사용한다. execution/event/skill/version/semantic hash/runtime·principal
projection·previous/event hash·Snapshot reference/hash를 hash·sink·sequence
변경 전에 검사한다. 정상 correlation identity를 새 이름으로 마스킹하지 않는다.

AuditEvent.create/verify/to_data/from_data와 recorder의 emit 경계에 검사를
연결했다. recorder의 공개 mutable metadata가 생성 후 변경돼도 emit에서 다시
검사한다. high-classification payload의 value_hash도 이 검사 이후에 계산한다.

`token=[REDACTED]` 같은 기존의 완전한 마스킹 projection은 보존한다. Core의
redaction은 `]` 주변에서 멱등이 아니므로, 입력에 없는 stand-in을 선택해 동결
Rust Audit과 같은 정확한 projection 비교를 한다. stand-in과 같은 원문을
credential 값으로 넣어도 통과하지 못한다. 부분 mask·원문이 붙은 mask·redaction이
표현을 바꾸는 비정규 인용형 `password="[REDACTED]"`는 거부한다.
새 탐지 정규식이나 전역 Core 예외는 추가하지 않는다.

payload·principal의 기존 redaction, classification에 따른 metadata 선택,
중복 key 마스킹의 마지막 값 선택, hash material과 숫자 정책은 유지한다.
AuditEvent는 기존처럼 encoded payload의 hash 모델이다. 원시 payload 보호는
AuditRecorder가 소유하며, 직접 만든 event의 payload를 새로 마스킹하는 API로
확대하지 않았다. 메모리 sink는 운영 내구성/권한 경계가 아니다.

### Result

[공통 codec](../../nsl/result_codec.py)에서 출력 field name/value 쌍과 전체
serialized Result를 기존 ensure_no_credential_material로 검사한다. output 이름은
wire에서 `{name, value}`의 값이므로, 이름·값의 실제 연관도 따로 검사한다.
Core의 credential key에 대한 null/빈 문자열 예외는 유지한다.

ExecutionResult.to_data/to_json/semantic_view, CLI 일반 실행·resume·시나리오의
공통 직렬화 경계를 포함한다. 식별자·CHECK·오류·provenance·중첩 key/value·
타입 metadata·1.1 extension을 검사하고 거부된 dict/JSON을 반환하지 않는다.

[integration](../../nsl/integration.py)은 공통 거부를 기존
IntegrationContractError로 감싸고 envelope 전체도 바이트 인코딩 전에 검사한다.
같은 Result의 내부 mutable 값이 나중에 바뀌어도 매번 재검사한다. 새로운 JSON
schema·typed value 규칙·숫자/깊이 한도는 추가하지 않았고 8 MiB 출력 한도도 유지한다.

### Replay 증거 준비

[create_replay_bundle](../../nsl/replay.py)은 검증된 semantic Result projection을
Input/Context Snapshot staging 전에 준비한다. 새 Result 거부가 staging 뒤에
발생해 불필요한 Snapshot을 남기지 않도록 순서를 연결했다. 정상 Snapshot ID·
저장 순서·바이트/hash는 유지한다. Replay 최초 오류 latch 등 PYH-S13 동작은
추가하지 않았다.

## 2. 오류와 실행 상태

| 경계 | 기존 타입/공개 매핑 재사용 | 거부 보장 |
| --- | --- | --- |
| Audit metadata | CredentialMaterialError(ValueError) | hash·sink·sequence/previous hash 변경 0회 |
| 공통 Result | CredentialMaterialError(ValueError) | dict/JSON/semantic projection 반환 없음 |
| integration Result | IntegrationContractError(ValueError) | 공개 bytes 반환 없음 |
| CLI | ValueError → CLI_VALIDATION_ERROR | stdout Result·Result/Audit 출력 파일 없음 |
| Replay bundle 준비 | 공통 CredentialMaterialError | Snapshot staging·bundle 반환 0회 |

오류는 입력 원문을 담지 않는 안전한 필드 경로만 제공한다. 새 NSL 진단 code나
새 Worker/Runtime 상태는 추가하지 않는다. 실제 실행의 상태·COMMITTED/검증
증거는 직렬화 실패로 수정하지 않으며, 자동 READ/WRITE 재시도도 추가하지 않는다.

Audit 전용 mask 보존은 Result 규칙을 완화하지 않는다. Result에서
`token=[REDACTED]` 같은 문자열은 기존 Core 규칙대로 거부될 수 있다. 기존
tool-failure 시험의 Runtime redaction·code/detail 보존 검증을 유지하면서,
이 경우 공개 직렬화는 안전한 component 오류로 끝나도록 기대값을 갱신했다.
원래 안전하게 직렬화되는 authorization 실패 대조군은 계속 통과한다.

sink가 event를 수락한 뒤 오류를 반환하면 이미 저장됐을 수 있다. 그 경우
recorder state를 진행하거나 자동 재시도하지 않지만 외부 저장소 rollback을
주장하지 않는다. Tool 응답 자체의 별도 credential admission 정책이나 Snapshot
포트의 전면 재설계는 이번 Result 공개 검증으로 확대하지 않는다.

## 3. Oracle 관측과 명시적 변경

기존 생성기를 고정 Oracle의 독립 archive와 수정 전 Python에서 각각 실행했다.
Audit 216개·wire 368개 전체 출력은 원본 fixture와 바이트 단위로 일치했다.

- Audit 원본 SHA-256:
  `4fbea180093ed41b48588b56fc0b8de8ea55676cafa17d5a365bb8bab94ce068`.
- wire 원본 SHA-256:
  `9041a5faab4261a995b463491325a1fd6a6c509786286117e548b9dede20e49c`.
- 수정 후 Audit 210개는 원래 관측/정상 바이트·hash를 유지하고 metadata 6개는
  거부한다. Audit 15개 number-policy 차이는 채택하지 않아 원래 Python 관측을
  유지한다. 이를 Rust의 정수 전용 metadata 규칙까지 적용한 것으로 표현하지 않는다.
- 수정 후 Result 51개 중 정상 30개는 원본 바이트·hash를 유지하고 credential
  사례 21개는 거부한다. 전체 wire의 나머지 317개를 새 Result 차등 관측으로
  합산하지 않는다.
- NSL 0.1/0.2의 실제 Oracle NSO→Runtime→READ→EMIT도 각각 대조했다. 합성
  credential 응답은 실행 COMPLETED·provider/tool-call 1회를 유지하지만 공개
  Result는 거부한다. 정상 대조군은 원래 Result bytes/hash가 같다. live WRITE는 없다.

원본 생성기·fixture·Rust 비교기·Oracle/parity lock은 변경하지 않는다.
새 관측은 `reports/pyh-s04/postchange-audit.json`, `postchange-results.json`,
`postchange-runtime.json`으로 별도 보존한다.

## 4. 시험·SRS·로컬 품질

[경계 시험](../../tests/test_python_hardening_s04.py) **635개**를 추가했다.
216개 Audit 관측, 51개 Result의 여섯 공개 projection, 원문/완전·부분/비정규
mask, mutable metadata/결과, Snapshot reference, 직접 event 모델, sink 수락 전/후
실패, 전체 envelope, 8 MiB−1/정확/초과, Result extension·타입, 두 NSL Runtime,
Replay staging과 CLI 거부/정상 대조군을 포함한다.

[v0.1 ledger](../../requirements/nsl_v0_1_traceability.json)의 NSL-SEC-016/021,
NSL-AUD-012/013, NSL-TST-019에 TEST-PYH-04와 실제 selector를 연결했다.
기존 status·구현 Slice·SRS fingerprint·v0.1 CONDITIONAL은 보존했다.

권위 있는 명령은 `.venv/bin/python tools/run_quality.py`이며 COVERAGE_FILE은
저장소 `test/.coverage`로 지정한다. 첫 실행은 시험 수정 위치 두 건과 비정규
인용 mask 기대값 한 건 때문에 3 failed/3,300 passed였다. 시험을 바로잡은 두 번째
실행은 3,303 passed다. 이후 ledger의 JSON 값은 그대로 두고 기존 inline 형식으로
복원해 diff를 다섯 row로 제한했으며, 세 번째 최종 입력 실행도 **3,303 passed**다.

로컬 측정은 statement **99.29%** (11,048/11,127), branch **98.12%**
(3,660/3,730)다. architecture·performance·traceability/readiness·v0.1/v0.2
certification을 통과했다. 승인한 로컬 실행은 세 번째이며 raw 로그 3개는 모두
보존한다. source/test 변경에 따른 미해결 실패는 없다.

## 5. Linux·Windows CI와 아티팩트

[CI run 49528833963](https://github.com/nurigitdev/2608_nsl/actions/runs/49528833963)의
head는 위 구현 commit과 같다. 두 host의 품질 게이트와 Windows wheel
build/install 검증이 모두 성공했다. 각 환경에서 **3,303 passed / 0 failed**다.

| 환경 | CPython | Statement | Branch |
| --- | --- | --- | --- |
| 로컬 Linux | 3.12.3 | 99.29% | 98.12% |
| Linux CI | 3.12.16 | 99.28% | 98.10% |
| Windows CI | 3.12.10 | 99.30% | 98.15% |

- 검증 artifact ID: `16872387683`.
- 원본 다운로드 ZIP SHA-256:
  `1144857fb661a3e332aed32378cde9ee9b097c75ca1f2f57dab2ca3637854c2c`.
  GitHub advertised digest와 같고 별도 추출 파일도 ZIP 내부 바이트와 일치한다.
- CI wheel `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
  `ef363fcf3487b832474e85a50cbcde59772669e95657a04f8f2fc2ca1f6bd69d`.
  65개 nsl 파일을 해당 commit의 Git blob 또는 기존 Windows LF→CRLF checkout
  projection과 대조했다. 원본 artifact는 변경하지 않았으며 Git blob과의 raw
  byte 동일성을 주장하지 않는다. 기존 S01~S03과 같은 빌드 표현이다.

`reports/pyh-s04/`의 원본 로그·관측·artifact와 로컬 보고서 SHA-256, 정확한
job/step 결과와 소스·시험·검증 입력은 위 기계 판독 기록에 연결했다.
CI wheel은 qualification 산출물이며 새 maintenance release·Platform 설치·
기존 admission 교체를 뜻하지 않는다.

## 6. 보존과 다음 범위

원본 3100ccf의 깨끗한 checkout에서 기존 parity lock 검사는 PASS이며 16개 gate
동결 근거를 확인했다. 새 native 실행/coverage 수집이나 원격 Rust artifact
재검증을 수행한 것으로 표현하지 않는다. 이번 coverage는 Python 측정이다.

Oracle 28a949e·Core 8352c9e·parity lock·원본 corpus/snapshot·기존 admission과
version 0.2.1·dependency를 보존한다. R15-S02·S03 운영 acceptance 미완료와
R15-S04 NOT_READY, 운영 접속·보호된 설정 참조 해석·설정 변경 금지를 유지한다.
PYH-S05 이후는 미착수다.
