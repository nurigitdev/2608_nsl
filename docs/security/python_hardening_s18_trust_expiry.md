# PYH-S18 — Trust expiry 산술 overflow의 안전한 거부

작성일: 2026-12-24. 검증 ID: TEST-PYH-18.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `40e1947d7cf833a2e38738ff8e9b74a2f6f1927b`.
검증된 구현: `25dc16c678f9cd1dbbd78f96925e58bf4dd39e81`.
최종 근거: [기계 판독 검증 기록](python_hardening_s18_verification.json).
[계획](python_hardening_implementation_plan_v1_0.md)의 R05만 수행한다.
[구조·수정 전 관측](python_hardening_s18_review.json)은 별도로 보존한다.

## 1. 구조와 오류 경계

RuntimePreflightValidator는 가변 저장 상태가 없는 검증기다. 기존 frozen
ExecutionTrustProfile·PackageTrustEvidence·VerifiedSkillArtifact를 검증하며,
max_trust_age_seconds가 있으면 verified_at에 그 초를 더한 뒤 stale을 판정한다.
이 덧셈은 최대 UTC 시각에서 reason_code 없는 OverflowError로 중단될 수 있었다.

기존 TrustPreflightError(reason_code, message)를 그대로 재사용해 이 OverflowError만
`TRUST_EVIDENCE_EXPIRY_OVERFLOW` 사유로 거부한다. 공개 메시지는 고정된 안전한 문자열
`trust evidence expiry is outside the supported UTC range at $.trust.verified_at`이다.
원래 OverflowError는 내부 cause로 분리하며 실제 시각·업무 식별자·내부 예외 메시지를
공개 메시지에 붙이지 않는다. 다른 dependency 예외를 포괄적으로 재분류하지 않는다.

이는 D01의 기존 Python typed/safe 경계 재사용에 해당하는 S18 구현 선택이다.
reason_code는 기존 문자열 필드이며 새로운 NSL DiagnosticCode·예외 클래스·필수 인자·
wire 필드나 전역 한도를 추가하지 않는다. 기존 component 오류의 constructor와 catch를
유지한다. Compiler/CLI의 신규 공개 매핑이 필요했던 S17 결정을 자동 확장하지 않는다.

TrustedWriteExecutionCoordinator는 원래처럼 이 component 오류를 delegate 실행 전에
전파한다. CLI의 generic RuntimeError 처리나 Runtime의 기존 unexpected-error 경계를
별도로 수정하지 않으며, CLI가 새 reason_code를 직접 공개한다고 주장하지 않는다.
동결 Rust의 codeless ExpiryOverflow·Oracle의 원래 OverflowError는 각각 보존한다.

## 2. 유지하는 순서와 시간 정책

검증 순서는 기존과 같다. canonical artifact → trust 상태 → package identity/binding →
artifact/semantic binding → policy/publisher/key → 미래 verified_at → expiry 산술 → stale이다.
미래 증거·기존 바인딩 위반은 overflow보다 우선한다. `now`의 datetime/aware UTC 검증도
원래 진입 위치에서 수행한다. trust가 없는 READ/허용된 개발 WRITE나 age=None인 개발
signed profile에 새 expiry 계산을 추가하지 않는다. signed READ는 기존처럼 trust를 검사한다.

기존 age 1..31,536,000초, 최소·최대 UTC 범위와 half-open 유효 구간을 유지한다.
마지막 표현 가능한 만료 시각에서 -1µs는 유효하고 정확한 경계는 stale이다.
표현 범위를 넘은 만료를 최대 시각으로 잘라내거나, 나이 차이 계산으로 바꿔 허용하지 않는다.
floating-point time·timezone 자동 정규화·새 default/보존기간 정책도 없다.

## 3. 원래 Oracle와 maintenance 차이

원래 Preflight 83개 관측을 두 독립 Oracle archive와 수정 전 maintenance에서 원본
생성기로 재현했다. bytes·SHA-256은 모두 원본 TSV와 같으며 preflight.py 자체도 Oracle와
같았다. 원본 생성기·코퍼스·manifest·Rust 소스는 수정하지 않는다.

수정 후에도 82개는 byte 일치한다. `approved-expiry-overflow` 한 사례만 원래
`[error, validate, OverflowError]`에서 기존 component의 blocked/reason/message로 바뀐다.
이 사례의 Skill/NSO·hash·profile·입력 시각은 동일하다. 정상 결과·오류 우선순위·half-open
만료·READ/WRITE 정책을 포함한 나머지 82개를 유지한다.

원래 생성기는 raw OverflowError일 때만 approved_difference=expiry-overflow를 붙이므로,
maintenance 출력의 그 필드는 null이다. 원본의 차이 표식을 삭제하거나 기대값을 덮어쓴
것이 아니다. 원본 행의 표식으로 이 단일 maintenance 차이를 식별해 검증한다.

83개 코퍼스는 고정 합성 키로 실제 NSP build/verify를 수행한 자료다. 추가 경계 테스트의
직접 구성한 evidence·모의 port와 구분하며, 어떤 자료도 실제 운영 서명/승인의 근거로
확대하지 않는다. 이번 Slice는 암호 알고리즘·키 admission·서명 바이트를 변경하지 않는다.

## 4. 경계·부작용 검증과 보존 범위

age 1/2/59/60/MAX-1/MAX, 각 age에서 마지막으로 표현 가능한 verified_at의
-1/0/+1µs, 최소·일반 UTC 시각에서 실제 expiry -1/0/+1µs, 마지막 expiry의 -1/정확,
최대 verified_at의 미래/overflow 우선순위를 검사한다. signed READ/WRITE·age=None·
unsigned policy·잘못된 age와 now, 기존 trust 상태·binding 우선순위도 대조한다.
실패 전후 원래 artifact/NSO·checkpoint·frame·CHECK·출력·자원 계측을 보존한다.

이미 준비된 CREATED 예약을 받는 기존 TrustedWriteExecutionCoordinator 경계에서
overflow 시 delegate의 WRITE_REQUESTED 저장·provider 호출 0회를 검사한다.
검증 전에 전달한 준비 결과의 예약이 이미 존재한다는 사실을 감추지 않으며, 이 시험을
예약 생성 이전 전체 Platform 실행 순서의 근거로 쓰지 않는다. 마지막 정상 만료 직전에는
저장→모의 provider 각 1회인 대조군을 포함해 일괄 거부 구현이 통과하지 않게 한다.
자동 WRITE 재시도나 commit 판정·기존 증거 변경을 추가하지 않는다.

관련 NSL-SIG-001/005·NSL-ERR-004에는 TEST-PYH-18과 테스트 근거만 추가했다.
원래 SRS fingerprint·구현 상태·target_slice와 기존 품질/coverage 기준을 유지한다.
동결 Rust 검증은 원래 checkout·원래 verifier에서 수행하며 maintenance HEAD를
원래 frozen 소스와 동일하다고 제출하지 않는다. 새 Rust coverage 수집은 없다.

Oracle 28a949e·parity lock·Cargo.lock·원래 corpus/artifact/admission과 운영 보류를 유지한다.
R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 갱신은 없다.
PYH-S19는 미착수다.

로컬 CPython 3.12.3의 전체 품질 게이트 첫 실행에서 7,800개 테스트가 모두 통과했다.
새 테스트는 246개다. Statement 11,658 / 11,737 = 99.33%, branch 3,892 / 3,962 = 98.23%다.
기존 99%/98% 기준과 측정 분모·제외 정책은 변경하지 않았다. Architecture CERTIFIED·
performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존 2 PARTIAL·1 PLANNED의 CONDITIONAL이다.
별도 원래 checkout의 frozen verifier도 16개 게이트 PASS다. 이는 local frozen 자료 검증이며
live GitHub/원래 release artifact 재다운로드나 새 Rust coverage 측정은 아니다.
[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/51505508049)의 두 job도 같은 구현 SHA에서 success다.
각 환경에서 7,800개 테스트가 모두 통과했다.

| 환경 | Python statement | Python branch |
| --- | ---: | ---: |
| 로컬 CPython 3.12.3 | 99.33% | 98.23% |
| Linux CPython 3.12.16 | 99.32% | 98.21% |
| Windows CPython 3.12.10 | 99.34% | 98.26% |

Windows CI wheel `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`18b2d1d9ff9037b60e2f4e153eb383b7699710c9593fe0b6498a73fbb4d54c0e`.
CI artifact ZIP의 advertised digest와 실제 다운로드 digest·해제 파일 전체를 대조했다.
wheel의 65개 NSL 파일도 구현 Git blob 또는 정확한 LF→CRLF checkout projection으로
확인했다. Windows wheel raw bytes 전체가 Git blob과 같다는 주장은 하지 않는다.
S05 native backend qualification도 각 환경의 승인된 digest와 일치했다.
이 wheel은 CI 검증용이며 새 유지보수 release·Platform 설치·admission 갱신은 아니다.
