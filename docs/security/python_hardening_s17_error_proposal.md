# PYH-S17 — 소스 숫자 변환의 Python 오류 계약 결정안

작성일: 2026-12-23. 검증 ID: TEST-PYH-17.
상태: **APPROVED_A — 2026-12-24 사용자 승인**.
아래 중지·제안 설명은 승인 전 검토 시점이다. 승인 후 구현은
[숫자 변환 개선 기록](python_hardening_s17_numeric_conversion.md)을 따른다.
기준 source: `702f3521971e71327e909f51f8f43e40bc03778c`.
근거: [수정 전 관측·해시](python_hardening_s17_review.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 R04만 검토한다.
생산 코드·기존 테스트·SRS·traceability 상태는 변경하지 않았다.

## 1. 구조와 수정 전 관측

`syntax.Lexer`는 SourceFile을 받아 토큰·원문·SourceSpan을 만든다. 일반 진단은
`scan()`의 LexResult에 모으고 `tokenize()`는 첫 진단을 CompileError로 반환한다.
duration의 `int()` 변환은 토큰을 만들기 전에 실행되므로 ValueError는 이 경계를
우회한다. 이전에 일반 진단이 있어도 변환 오류가 발생하면 scan 전체가 중단된다.

`syntax.Parser`는 전달받은 토큰·SourceFile과 instance index를 소유한다. 변환 위치는
정수/Decimal literal, limits, foreach max다. 올바른 토큰 종류를 확인한 뒤 수행하는
`int()`와 `Decimal()`이 원래 ValueError/decimal.InvalidOperation을 전파한다.
기존 CompileError에는 start line/column이 있지만 전체 SourceSpan 필드는 없다.
Compiler와 Include 조합은 Lexer/Parser를 그대로 호출하며 이 오류를 변환하지 않는다.
새 I/O·외부 dependency나 동작 보존 refactor가 필요한 구조는 아니다.

고정 Oracle `28a949e`를 독립 archive 두 개로 추출하고 원래 생성기를 그대로 실행했다.
Lexer 58개·Parser 122개 관측은 두 Oracle·현재 Python 모두 원본 TSV와 바이트·SHA-256이
같다. 원본 생성기·코퍼스는 변경하지 않았다. 별도 합성 probe 56개도 세 환경에서 같다.
probe의 AST 필드 접근 오타는 조사 스크립트에서 수정했으며 생산 코드 오류로 세지 않는다.

| 입력·상황 | 현재 관측 |
| --- | --- |
| `²s`, `@ ②ms` | Lexer ValueError, SourceSpan·code 없음. 앞의 일반 진단보다 변환 중단이 우선 |
| integer/duration 4,299·4,300자리 | 변환 성공. 현 CPython 정수 변환 설정은 4,300 |
| integer/duration 4,301자리, 4,301개 leading zero | 변환 ValueError, SourceSpan·code 없음 |
| 4,300자리 minutes | duration 변환 성공, 정확한 milliseconds는 4,305자리 |
| `²`, 잘못된 limits/foreach 정수 | Parser ValueError, SourceSpan·code 없음 |
| `1.²` | 기본 Decimal context에서 InvalidOperation, SourceSpan·code 없음 |
| Decimal InvalidOperation trap을 끈 `1.²` | Parser가 NaN AstLiteral을 반환. 이는 합성 context 관측이며 정상 기본 context와 구분 |
| Arabic decimal digit, 긴 유효 Decimal | 기존 입력 표기와 정확한 값으로 성공 |
| 잘못된 header 또는 변환 이전의 잘못된 문법 | 원래 header/parser CompileError가 먼저 발생 |

CLI `parse`에서 잘못된 정수·duration은 exit 4 / CLI_VALIDATION_ERROR지만, 같은 소스
입력 오류인 Decimal 변환 실패는 exit 70 / CLI_INTERNAL_ERROR다. 일반 ValueError의
원문 메시지를 그대로 쓰는 경로도 있어 숫자 spelling·CPython 내부 변환 메시지를
새 공개 오류 메시지로 재사용하면 안 된다. 모든 관측은 합성 입력이며 운영 접속은 없다.

## 2. 구현 전에 필요한 D01 결정

[계획 §5/D01](python_hardening_implementation_plan_v1_0.md)은 다음을 명시한다.

> 문서에 권장 방향을 제시하되 아직 Python 공개 API 변경을 확정하지 않는다.

[S01 오류 기준](python_hardening_s01_baseline.md)도 S17의 구체적인 오류 경계를
후속 결정으로 남겼다. Python SRS NSL-ERR-001은 고유 Error Code를 요구한다.
현재 코드에는 숫자 값 변환 실패에 맞는 진단 코드가 없다. 기존
LEX_UNEXPECTED_CHARACTER / PAR_EXPECTED_TOKEN_KIND를 과도하게 재사용하면
유효한 token kind의 값 변환 실패를 다른 문법 오류로 분류하게 된다.

따라서 Rust의 codeless NumericError/DurationError를 Python 공개 API로 자동 복사하거나,
새 NSL code를 임의로 추가하지 않는다. 새 타입·code 및 CLI exit/code가 달라질 범위를
확정해야 하므로 생산 변경 전에 멈췄다. 아래 코드는 **제안**이며 아직 등록하지 않았다.

## 3. 권장안 A — CompileError 하위 숫자 변환 오류와 명시적 phase code

`NumericConversionError(CompileError)`에 원래 `SourceSpan`과 literal 종류
INTEGER/DECIMAL/DURATION을 보존한다. 기존 `diagnostic`·`location`·`public_message`·
snippet·logical_path와 CompileError/ValueError catch를 재사용한다.

| 발생 위치 | 제안하는 DiagnosticCode | 제안하는 code |
| --- | --- | --- |
| Lexer duration 변환 | LEX_INVALID_NUMERIC_LITERAL | NSL-E1010 |
| Parser literal·limits·foreach 변환 | PAR_INVALID_NUMERIC_LITERAL | NSL-E1112 |

두 값은 현재 등록된 enum과 중복되지 않는다. 기존 code의 값·의미는 바꾸지 않는다.
이 두 code를 Python 유지보수 계약으로 명시적으로 승인한 뒤 추가한다.
NSL-ERR-001의 coded compiler 오류 원칙을 유지하고 별도 SRS 예외를 만들지 않는 안이다.

span은 Lexer의 전체 duration 원문(단위 포함), Parser의 원래 숫자 token 범위를 가리킨다.
SourceId·문자 offset·line/column·원문 token spelling을 변경하지 않는다.
메시지는 고정된 안전한 설명을 사용하고, snippet·logical_path는 기존 redaction을 쓴다.
원래 변환 예외는 내부 cause로 분리하며 공개 메시지에 붙이지 않는다.
기존 오류·정상 Diagnostic/AST 직렬화에 SourceSpan 필드를 일괄 추가하지 않는다.

Lexer 변환 오류는 scan의 recovery 진단으로 바꾸지 않고 즉시 타입 오류로 전파한다.
즉, `@ ②ms`도 숫자 변환 중단이 우선한다. 정상 recovery 진단 순서, header 우선순위,
Parser에서 변환 전에 발생하는 문법 오류 우선순위는 유지한다.

잘못된 Decimal은 trap 설정과 관계없이 같은 Parser 숫자 변환 오류로 거부한다.
`1.²`를 NaN AstLiteral로 허용하는 합성 관측의 변경도 명시한다. 전역 Decimal context나
정밀도·반올림·정상 Decimal 값·scale을 바꾸지 않는다. 새 자릿수·source size·nesting cap,
ASCII 숫자 전용 정책, CPython 전역 정수 변환 설정 변경을 추가하지 않는다.
4,300자리 duration에서 확장된 milliseconds도 기존처럼 정확히 보존한다.

CLI는 기존 CompileError 처리를 사용해 exit 4와 위 phase code를 반환한다.
정수/duration의 CLI_VALIDATION_ERROR는 새 phase code로 바뀌고, Decimal의
CLI_INTERNAL_ERROR / exit 70도 source validation code / exit 4로 바뀐다.
Compiler·Include의 Python 호출자는 기존 CompileError로 catch할 수 있으며
숫자 오류만 새 subtype으로 구분할 수도 있다. 이전 Decimal InvalidOperation을
직접 catch하던 호출자는 새 타입을 처리해야 한다는 이전 사항을 남긴다.

## 4. 대안 B — codeless ValueError 하위 타입과 기존 CLI wrapper

숫자 변환 전용 ValueError 하위 타입에 span·phase·literal 종류를 제공하고,
CLI는 기존 CLI_VALIDATION_ERROR / exit 4를 사용한다. 새 NSL code는 추가하지 않는다.
그러나 CompileError catch만 사용하는 호출자가 받지 못하며, Python Source 오류의
coded 원칙에 대한 예외와 Decimal CLI 분류 변경을 별도 승인해야 한다.
Rust와 유사하다는 이유만으로 B를 채택하지 않으며, Python SRS와 기존 compiler catch를
함께 보존하는 A를 권장한다.

## 5. 결정 후 검증과 현재 상태

한 안이 확정되면 S17만 구현한다. 0/1/4,299/4,300/4,301자리, leading zero·여러 Unicode
decimal/비decimal digit, duration 단위·확장값, malformed Decimal·trap on/off,
명시적 Root/Include 모드, SourceSpan과 안전한 공개 오류·원래 우선순위를 검증한다.
원본 180개는 보존하고 정상 token/AST/byte/hash와 변경된 오류 행을 별도로 기록한다.
관련 NSL-SRC-004·NSL-LEX-003/009·NSL-PAR-001·NSL-ERR-001/002/004의 근거를 추가한다.

그 뒤 `.venv/bin/python tools/run_quality.py`로 전체 품질·Python statement/branch를
측정하고 실제 구현 SHA의 Linux/Windows CI와 기존 wheel 검증을 완료한다.
현재는 D01 결정 전이므로 새 품질·커버리지·CI·commit/push를 수행하지 않았다.
S16 결과를 S17의 검증 결과로 사용하지 않는다. S17은 미완료이며 S18은 미착수다.

Oracle·parity lock·Cargo.lock과 운영 보류 자료의 hash는 S16 기준과 같다.
R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 갱신은 없다.
