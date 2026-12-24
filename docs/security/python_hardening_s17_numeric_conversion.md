# PYH-S17 — SourceSpan을 보존하는 숫자 변환 오류

작성일: 2026-12-24. 검증 ID: TEST-PYH-17.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `702f3521971e71327e909f51f8f43e40bc03778c`.
검증된 구현: `85ca628b0d533da3fd79bc9d2c9c84441fe18c0c`.
최종 근거: [기계 판독 검증 기록](python_hardening_s17_verification.json).
[계획](python_hardening_implementation_plan_v1_0.md)의 R04만 수행한다.
공개 오류 계약은 [A안](python_hardening_s17_error_proposal.md)을 사용자가 승인했다.
수정 전 [관측·해시](python_hardening_s17_review.json)는 원래 상태로 보존한다.

## 1. 구현과 호출자 이전

`nsl.syntax.NumericConversionError`를 CompileError의 하위 타입으로 추가하고
`nsl.NumericConversionError`로도 공개한다. `.span`은 원래 SourceSpan이고,
`.literal_kind`는 기존 TokenKind.INTEGER/DECIMAL/DURATION이다. 기존 CompileError의
diagnostic·location·public_message·snippet·logical_path를 그대로 사용한다.
일반 Diagnostic/AST wire에 span 필드를 일괄 추가하지 않는다.

| 위치 | DiagnosticCode | code / phase |
| --- | --- | --- |
| Lexer duration int 변환 | LEX_INVALID_NUMERIC_LITERAL | NSL-E1010 / LEXER |
| Parser 정수·Decimal·limits·foreach 변환 | PAR_INVALID_NUMERIC_LITERAL | NSL-E1112 / PARSER |

두 code는 사용자 승인 뒤 추가했다. 기존 code·phase의 의미와 정상 입력값은 유지한다.
Lexer는 단위까지 포함하는 전체 duration 원문 범위를 기록하고 Parser는 원래 숫자
token.span을 전달한다. SourceId·문자 offset·line/column과 원문 spelling은 보존한다.
Parser에 SourceFile을 생략해도 token의 전체 span과 location을 제공한다. 원문 행을
구할 수 없으면 snippet을 만들어내지 않는다.

변환 실패에만 고정된 안전한 메시지를 사용한다. 원래 ValueError/InvalidOperation은
내부 cause로 분리하고 snippet·logical_path는 기존 Diagnostic redaction을 거친다.
메시지에 CPython 내부 설명이나 raw 변환 예외를 붙이지 않는다. 예상 밖 dependency
오류·MemoryError·TypeError 등을 숫자 입력 오류로 뭉뚱그리지 않는다.

CLI의 기존 CompileError catch를 그대로 사용하므로 숫자 오류는 exit 4와 위 phase code로
반환한다. 기존 정수/duration CLI_VALIDATION_ERROR와 Decimal CLI_INTERNAL_ERROR/70이
바뀐다는 유지보수 호환성 차이를 명시한다. 기존 CompileError/ValueError catch는 새
타입도 처리한다. Decimal InvalidOperation만 catch하던 호출자는 새 타입을 처리해야 한다.

## 2. 유지하는 숫자·우선순위 계약

현재 CPython의 정수 변환 한도 4,300을 바꾸지 않는다. Unicode decimal digit을
ASCII 전용으로 좁히거나 새 숫자/source/depth 한도를 추가하지 않는다. 일반 정수·
Decimal token의 원문은 Lexer에서 그대로 보존한다. 4,300자리 minutes를 milliseconds로
확장해 4,305자리가 되어도 정확한 int를 유지하며 문자열 왕복 변환을 하지 않는다.
정상 Decimal의 scale·정밀도·반올림과 전역 Decimal context도 바꾸지 않는다.

malformed Decimal은 InvalidOperation trap on/off 모두 같은 타입 오류로 거부한다.
trap off에서 NaN을 반환하던 원래 합성 관측은 승인된 거부 차이다. 실제 변환 뒤
비유한 결과도 검사해 malformed source가 NaN AstLiteral로 진행하지 않게 한다.
이는 approval/Audit 등의 별도 float·정수 전용 정책 변경이 아니다.

Lexer duration 오류는 scan의 recovery 목록에 넣지 않고 즉시 중단한다. `@ ②ms`는
앞의 일반 진단보다 숫자 중단이 우선하는 원래 순서를 유지한다. header 검증은 여전히
본문 Lexer보다 먼저이며, Parser의 앞선 문법/token-kind/중복 필드 검사도 우선한다.
Compiler·Include 조합은 원래 경계에서 새 타입을 그대로 전달한다.

## 3. 원래 Oracle와 maintenance 차이

원래 Lexer 58개·Parser 122개를 두 독립 Oracle archive와 수정 전 Python에서 재현했고
원본 TSV bytes·SHA-256과 일치했다. 원본 생성기·코퍼스·Rust 스냅샷은 수정하지 않는다.
같은 생성기를 수정 후 Python에 적용해 154개 byte 일치와 26개 오류 매핑 변경을 확인했다.

| 원래 코퍼스 | 전체 | byte 일치 | 승인된 오류 매핑 변경 |
| --- | ---: | ---: | ---: |
| Lexer | 58 | 46 | 12 |
| Parser | 122 | 108 | 14 |

원본 생성기는 CompileError를 먼저 catch한다. 따라서 수정 후 duration 오류의 출력 행
이름이 `root_error`이더라도 실제 phase는 LEXER이며, scan을 root mode로 바꾼 것이 아니다.
Parser의 원래 numeric 행은 새로운 diagnostic 행으로 바뀐다. 별도 경계 테스트에서
전체 SourceSpan·내부 cause·원래 우선순위를 대조한다. 기존 numeric 행을 덮어쓰지 않는다.

추가로 NSL 0.1·0.2의 정상 예제 컴파일은 두 Oracle·현재 Python의 NSO 전체 bytes,
semantic hash·source bundle hash가 같다. 이 정상 대조군은 합성·격리 실행이며
실제 운영 provider를 호출하지 않는다.

## 4. 검증 범위와 보존 대상

새 시험은 기존 180개 차등 사례와 0/1/4,299/4,300/4,301자리, Unicode·leading zero,
duration 단위와 확장값, expression/limits/foreach/Include 숫자 오류, trap on/off,
SourceFile 없음·source 행 누락, snippet/path redaction, 원래 진단 우선순위,
CLI 반환 코드·stdout 0과 Compiler/Include 전파·dependency 실패를 다룬다.

관련 요구사항 NSL-SRC-004·NSL-LEX-003/009·NSL-PAR-001·NSL-ERR-001/002/004에
TEST-PYH-17과 새 테스트 근거만 추가했다. 원래 SRS fingerprint·구현 상태·target_slice와
v0.2 ledger·readiness를 보존한다. 기존 v0.1 미완료 항목을 승격하지 않는다.

Oracle 28a949e·parity lock·Cargo.lock·고정 Rust 소스와 기존 artifact/admission을 유지한다.
동결 Rust 검증은 별도의 원래 checkout에서 원래 검증기를 사용한다. Python maintenance
HEAD를 frozen Rust 후보와 동일한 소스라고 제출하거나 Rust coverage를 새로 측정하지 않는다.

R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 갱신은 없다.
PYH-S18은 착수하지 않았다.

로컬 CPython 3.12.3의 전체 품질 게이트 첫 실행에서 7,554개 테스트가 모두 통과했다.
새 테스트는 435개다. Statement 11,653 / 11,732 = 99.33%, branch 3,890 / 3,960 = 98.23%다.
99%/98% 기준과 coverage 제외·분모 정책은 변경하지 않았다. Architecture CERTIFIED·
performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존 2 PARTIAL·1 PLANNED를 남긴 CONDITIONAL이다.
고정 verifier 3100ccf의 별도 checkout에서 frozen 게이트 16개 PASS를 확인했다. 이 검증은
local frozen 자료에 한정하며 live GitHub/원래 artifact 재다운로드 검증은 아니다.
[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/51487144188)의 두 job도
같은 구현 SHA에서 success다. 각 환경에서 7,554개 테스트가 모두 통과했다.

| 환경 | Python statement | Python branch |
| --- | ---: | ---: |
| 로컬 CPython 3.12.3 | 99.33% | 98.23% |
| Linux CPython 3.12.16 | 99.32% | 98.21% |
| Windows CPython 3.12.10 | 99.34% | 98.26% |

새 NumericConversionError·오류 생성 helper·Parser 숫자 변환 helper의 계측 statement와
branch는 로컬에서 모두 실행됐다. 기존 세부 미실행 분기를 제외하거나 전체 측정 범위를
줄이지 않았다. S05 native backend qualification도 세 환경에서 승인된 digest와 일치했다.

Windows CI wheel `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`f951fdb4967b2cff8c57e87d4e350007ce8853d363032a7e6fc2133fdd6b3ebf`.
CI artifact ZIP의 advertised digest와 실제 다운로드 digest·해제 파일 전체를 대조했다.
wheel의 65개 NSL 파일도 구현 Git blob 또는 정확한 LF→CRLF checkout projection으로
확인했다. Windows wheel raw bytes 전부가 Git blob과 같다고 표현하지 않는다.
이 wheel은 CI 검증용이며 새 유지보수 release·Platform 설치·admission 갱신은 아니다.
