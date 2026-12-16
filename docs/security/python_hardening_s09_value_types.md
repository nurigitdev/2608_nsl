# PYH-S09 — 재귀 값 검증과 외부 IR 정수 나눗셈

작성일: 2026-12-16. 검증 ID: TEST-PYH-09.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `800b45b5f3e9b560a778d674910ea20399a165c8`.
검증된 구현: `8b0bdf620e90d2265d8728470e84f88d35e929f8`.
최종 근거: [기계 판독 검증 기록](python_hardening_s09_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P02·P03만 수행한다.
PYH-S10 이후·배포·Platform 설치·운영 접속은 포함하지 않는다.

## 1. 수정 전 구조와 구현 경계

Runtime의 `_validate_runtime_type`은 List/Record를 재귀 검사하지 않았고, Tools에는
별도 재귀 predicate가 있었다. 표현식의 envelope metadata만 맞으면 실제 값이 다른
경우에도 반환할 수 있었다. 외부 IR의 Int/Int DIV를 Int 등으로 선언하면 Python
float를 반환할 수 있었다. 정상 compiler의 정적 검사가 이런 IR을 생성한다는
주장은 아니다.

Core가 TypeRef·Money·값 규칙을 소유하므로 공통 `value_conforms_to_type`을 Core에
두고 Tools가 같은 이름으로 재노출한다. Runtime과 Tools가 Core만 참조하며
순환 import·허용 목록 확대·새 의존성은 없다. 함수 signature와 기존 caller는
유지한다. 이번 이동은 두 경계의 같은 검증 규칙 적용에 필요한 변경이며 독립
리팩터링이 아니다.

## 2. 공통 값 검사

- Bool과 Int/Year를 구분한다. Int/Year는 기존 Tools처럼 정확히 `int`만 허용하므로
  Runtime이 이전에 수락한 host int subclass·IntEnum도 거부한다.
- Date는 정확히 date, DateTime/String/domain은 기존 Tools의 isinstance 규칙을
  유지한다. enum은 등록된 문자열만 허용한다.
- Decimal과 Money.amount는 유한한 Decimal이어야 한다. Decimal subclass가
  `is_finite`를 재정의해도 기본 Decimal 검사로 확인한다. Money 통화도 대조한다.
- List 원소와 Record 필드를 모두 검사한다. Record의 누락·추가 field 및 중복된
  schema field는 거부한다. 비등록 primitive/kind·잘못된 list item type도 거부한다.
- 재귀 호출 대신 iterator stack을 사용한다. 같은 값/type 쌍의 활성 경로 순환은
  거부하고, 비순환 공유 객체는 허용한다. 새로운 전역 깊이 한도는 추가하지 않는다.

Core 검사 자체는 순수 predicate다. 직렬화·Snapshot·자격 증명·전역 숫자/깊이 정책을
대체하지 않으며 임의 host Mapping의 직렬화 지원도 확장하지 않는다. 기존 Money
constructor와 정상 Decimal/Money canonical encoding은 변경하지 않는다.

## 3. 실행 순서와 오류

```text
preflight → 선언된 Input/Context의 전체 값 검사 → Input/Context Snapshot
→ EXECUTION_STARTED → 본문 → 표현식 값 검사 → FOREACH/EMIT 경계
```

사용하지 않는 선언도 검사한다. 잘못된 Input/Context는 Snapshot put·본문 실행·
provider 호출 전에 기존 RuntimeContractError로 거부한다. 최상위 미선언 request
필드의 기존 분류 정책은 유지하며, closed Record의 추가 field와 혼동하지 않는다.

List의 기존 root collection 크기 한도는 원소 검사 전에 적용한다. 경계 시험은
0/1/MAX-1/MAX/MAX+1을 포함한다. 중첩 collection에 임의의 새 크기 제한을 도입하거나
기존 deadline·계측·부분 데이터 처리 규칙을 변경하지 않는다.

표현식은 기존 metadata·completeness·deadline·collection 검사 후 실제 값을 검사한다.
잘못된 값은 해당 표현식 node_id와 EXPRESSION_TYPE_MISMATCH를 담은 기존
ExpressionEvaluationError다. FOREACH는 List metadata와 재귀 값을 본문 전에 다시
확인하고, EMIT는 기존 schema/type 검사로 출력 행 추가 전에 거부한다.

Int/Int DIV의 결과 선언은 Decimal만 허용한다. 피연산자 평가 뒤 산술 전에 검사하며,
잘못된 선언은 divide node_id의 EXPRESSION_TYPE_MISMATCH다. 분모가 0이어도 잘못된
결과 선언을 먼저 거부한다. 정상 Decimal 선언의 0 나눗셈은 기존 평가 오류를 유지한다.
Python decimal context를 전역 변경하지 않는다. Oracle 기본 28자리·ROUND_HALF_EVEN
context에서 1/1·1/2·1/3·1/-1의 값과 canonical encoding을 대조한다.

새 NSL 진단 코드·오류 class·wire 필드는 없다. Runtime의 기존 NSL-E8001 projection을
유지하며 Rust의 진단 코드 없는 오류 API를 Python에 복제하지 않는다. 잘못된 중간
값은 CHECK/EMIT/field lookup 등 후속 오류보다 먼저 거부하므로 오류 위치·메시지·
detail의 의도한 차이가 있다. 정상 바이트 보존과 잘못된 입력의 거부 강화를 구분한다.

Tools/READ recording도 공통 predicate를 사용하므로 nonfinite 응답은 기존
OUTPUT_CONTRACT_VIOLATION으로 Snapshot·호출 기록 전에 거부한다. 이 경우 이미
응답한 READ provider 호출은 1회이고 새 기록은 0개다. 새 WRITE 호출은 없다.

## 4. 고정 Oracle 대조

Oracle `28a949ec96581cbdc52c8133527b23bb5b72ee0a`와 수정 전 parent를 원본 생성기로
각각 실행했다. 기존 fixture 1,363개 관측의 파일 bytes·SHA-256이 모두 일치했다.
별도 collection probe 12개도 source 경로 metadata만 제외하면 관측 내용이 동일했다.
원본 생성기·fixture·Oracle·코퍼스는 덮어쓰지 않는다.

| 관측군 | 전체 | 수정 후 원본 일치 | 명시적 차이 |
| --- | ---: | ---: | --- |
| 표현식 | 719 | 603 | 116개 불일치 값의 최초 source 표현식에서 타입 거부 |
| 외부 IR 나눗셈 | 24 | 0 | 24개 잘못된 결과 선언을 divide에서 타입 거부 |
| statement | 306 | 303 | 3개 잘못된 scalar의 EMIT 오류가 source-ref 오류로 앞당겨짐 |
| statement type 예외 | 68 | 0 | 68개 본문/행 추가 전 타입 거부, frame/depth 복원 |
| 전체 Runtime | 246 | 246 | 없음, 전체 TSV bytes·hash 동일 |

위 1,363개 중 일부는 의도적으로 잘못된 envelope/IR을 주입한 음성 사례다. 정상
프로그램의 호환성이 603/719라는 의미가 아니다. 12개 collection probe도 모두 실행
전 거부한다. 원본 68개 type 예외의 거부는 루프·tool·emit 0회이며 기존 scope frame을
복원한다. 세 scalar priority 차이는 다른 관측 필드를 그대로 유지한다.

추가 시험은 IR 1.0/1.1 NSO encode/decode를 거친 잘못된 값, 사용하지 않는 Input/
Context, 누락·추가 field, Bool/Int, 잘못된 currency, NaN/sNaN/±Infinity, 순환/DAG,
0~1,001단계 predicate 중첩, collection 한도, FOREACH/EMIT의 독립 검사, 기존
Money 통화 불일치 오류와 유한한 정상 산술을 포함한다. 깊은 predicate 시험은
다른 codec/sanitizer도 같은 깊이를 지원한다는 보장이 아니다.

## 5. 검증 기록

첫 전체 품질 실행은 5,641 passed / 5 failed였다. 네 실패는 기존 테스트가 이전의
늦은 CHECK/EMIT 오류 또는 unchecked Record 수락을 기대한 데 따른 것이었다.
나머지는 새 관측 비교기가 정상 scalar-type 행까지 오류로 분류한 시험 오류였다.
생산 규칙을 완화하지 않고 기대값·분류기를 고쳐 두 번째 전체 게이트를 통과했다.
개별 pytest를 별도로 실행하지 않는다. 실패 실행도 최종 검증 기록에 남긴다.

두 번째 실행은 5,646 passed / 0 failed이며 추가 시험은 947개다. 로컬 statement는
99.30%, branch는 98.20%다. 같은 구현 SHA로 Linux/Windows CI와 Windows wheel
검증도 통과했다. 커버리지 기준 99%/98%, 분모·제외 정책·CI workflow·crypto 의존성은 유지한다.

| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 5,646 | 99.30% | 98.20% |
| Linux CPython 3.12.16 | 5,646 | 99.29% | 98.18% |
| Windows CPython 3.12.10 | 5,646 | 99.31% | 98.23% |

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/49752241924)는 두 job 모두 success다.
architecture CERTIFIED·performance PASSED·v0.2 CERTIFIED이며 v0.1은
기존 2 PARTIAL·1 PLANNED를 남긴 CONDITIONAL이다. v0.1 범위를 임의 완료로 바꾸지 않는다.
S05 native crypto qualification은 로컬과 두 CI에서 각 환경의 승인 wheel·native 파일
hash와 일치함을 확인했다.

Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`aca3b752b68e3887830c729266a92f396bdf67df611f36d727f7c80a15831844`.
CI artifact ZIP의 advertised digest와 실제 다운로드 digest가 같고, 해제한 파일 전체도
원본 ZIP과 대조했다. wheel의 65개 NSL 파일을 구현 Git blob 또는 정확한 LF→CRLF
checkout projection으로 검증했다. 원시 bytes가 모두 Git과 같다는 주장은 하지 않는다.
의존성 2개·버전 0.2.1을 유지하며 이 wheel은 CI 검증용이고 Platform에 설치하지 않는다.

## 6. 보존 범위

동결 verifier `3100ccf58ff70658e3bc08f4670af2f9895ad8ae`의 별도 clean checkout에서
parity lock의 16개 게이트가 PASS임을 확인했다. 이는 로컬 lock 검증이며 실시간 GitHub·기존
Rust 아티팩트를 다시 검증했다는 주장은 아니다. 새 Rust coverage 측정은 없다.

Oracle lock·Rust parity lock·Cargo.lock·원본 snapshot과 Platform admission은 유지한다.
R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치는 수행하지 않는다.
