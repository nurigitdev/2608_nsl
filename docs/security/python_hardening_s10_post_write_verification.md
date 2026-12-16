# PYH-S10 — 원래 WRITE 계약·식별자와 사후 관측 시각 바인딩

작성일: 2026-12-17. 검증 ID: TEST-PYH-10.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `c3f34290653f44eec2ce24ebca19ff4425e38be3`.
검증된 구현: `ade5eb4ee5f98f91a5b575b5a89921c61c9de90a`.
최종 근거: [기계 판독 검증 기록](python_hardening_s10_verification.json).
사용자가 [API 결정안 A](python_hardening_s10_api_proposal.md)의 필수
`original_request: WriteCallRequest`를 승인했다.
[수정 전 검토](python_hardening_s10_review.json)와 결정안은 승인 전 기록으로 보존한다.
[계획](python_hardening_implementation_plan_v1_0.md)의 P08만 수행하며 S11은 시작하지 않는다.

## 1. 구조와 공개 API

기존 verifier는 결과·현재 계약·context만 받아 원래 계약 hash를 알 수 없었다.
WriteResultEnvelope/WriteOutcomeIdentity와 context idempotency state에는 원래 hash가 없다.
현재 계약 자체에서 계산한 hash를 비교 기준으로 쓰거나 journal의 임의 object를
검색하지 않고, 기존 원래 WriteCallRequest를 필수로 전달받는다.

```python
await PostWriteVerifier().verify(
    result, current_contract, context, read_port,
    original_request=prepared.request,
)
```

기존 네 positional 인자를 유지하고 keyword-only 필수 인자 하나를 추가했다.
생략·None·잘못된 타입은 TypeError다. 검증 없는 구형 API fallback은 없다.
이는 승인된 공개 API 호환성 변경이다. host는 실행에 사용한 요청을 보존해야 하며
현재 계약/결과로 원래 요청을 사후 재구성해서는 안 된다.

verification의 기존 tools/write_execution 의존 방향 안에서 구현했다. 새로운 model·
receipt·storage port·registry 조회·가변 상태는 없으며 architecture allowlist도 유지한다.
검증된 원래 요청의 출처·내구성 증명은 trusted host의 기존 책임이다. 단순히 같은
내용의 객체를 전달했다고 실제 실행·예약·receipt가 인증되는 것은 아니다.

## 2. 순수 사전 검증과 관측 판정

```text
입력 모델 타입 → 원래 요청의 전체 결과 식별자 → request/context execution ID
→ canonical WRITE 계약·tool ID → 원래 요청 contract hash
→ 기존 tenant/business/idempotency binding
→ NOT_REQUESTED 또는 READ 1회
→ 응답 request hash/business reference → 관측 시각 → 기존 matched 판정
```

원래 요청에서 WriteOutcomeIdentity를 만들고 tenant·business operation·invocation·
node·tool·idempotency key·payload hash·approval request·write-intent hash 전체를
결과와 대조한다. 현재 ToolContract 전체 canonical bytes의 SHA-256이 원래 요청의
contract_hash와 같아야 한다. 검증 설정 제거·READ tool 변경·timeout/version/scope/
출력 분류/operation/참조 schema/hint 변경도 READ와 NOT_REQUESTED 선택 전에 거부한다.

불일치는 기존 VerificationError에 안전한 고정 경로 `original_request.identity`,
`original_request.execution_id`, `original_request.contract_hash`를 담는다. 값·실제
식별자·계약 원문은 출력하지 않는다. 기존 type/canonical contract/context/idempotency
오류도 유지한다. 새 NSL 진단 코드나 오류 class는 없다.

정상 binding의 관측이 commit보다 이르면 허용 오차 **0µs**로 COMMITTED를 유지하며
UNKNOWN / VERIFICATION_OBSERVATION_STALE을 반환한다. matched=True/False에 모두 적용한다.
기존 UNKNOWN 정규화처럼 evidence_ref/observed_at은 None이다. 원래 결과와 journal은
바꾸지 않는다. binding 불일치가 stale보다 먼저 VERIFICATION_BINDING_MISMATCH가 된다.
commit 0µs/+1µs는 기존 VERIFIED/FAILED다. datetime min/max도 감산 없이 비교한다.
관측 최대 나이·미래 시각 상한을 추가하지 않는다.

기존 timeout·dependency·malformed·취소 전파를 유지한다. verifier는 READ port만 받고
WRITE·예약·claim·저장 포트가 없으며 자동 WRITE 재시도는 0회다. 전체 모의 host 시험은
검증 이전 초기 WRITE만 1회 수행하고 verifier가 이를 반복하지 않는지 확인한다.

## 3. host 이전과 원본 보존

유지보수 직접 호출 6곳을 이전했다. Controlled Runtime과 Project 전체 실행은 CREATED
준비에서 보존한 실제 `call_request`를 전달한다. 단위 시험의 원래 요청도 정상
constructor로 생성하며 payload hash가 실제 arguments와 일치한다. 이에 따라 단위
helper의 과거 임의 payload hash를 실제 값에서 계산하도록 바꿨다. 원본 fixture의
과거 identity/hash 관측은 별도 고정 입력으로 그대로 시험한다.

원본 Platform collector와 `generate_verification.py`·네 TSV는 보존한다. 현재 API에
맞추려고 원본 수집기를 패치하거나 legacy fallback을 추가하지 않았다. 새 시험은
명시적 maintenance bridge에서 S02의 public CREATED 준비·실행 경계를 사용하고
실행에 쓰인 원래 요청을 verifier에 전달한다. 기존 Platform snapshot/admission과
설치된 외부 host의 이전·배포 완료는 주장하지 않는다.

## 4. 고정 Oracle 대조

Oracle `28a949ec96581cbdc52c8133527b23bb5b72ee0a`의 archive에서 원래 생성기로 289개
관측을 재생성해 원본과 bytes·SHA-256 일치를 확인했다. 수정 전 Python에서도
models/hash 256개와 별도 컴포넌트 probe 10개가 Oracle과 같았다.

| 관측군 | 전체 | 수정 후 원본 일치 | 대조 방법·명시적 차이 |
| --- | ---: | ---: | --- |
| 모델 | 229 | 229 | 원래 고정 입력으로 실제 모델 constructor·오류 전체 대조 |
| request canonical/hash | 27 | 27 | 원래 식별자/입력으로 canonical bytes·SHA-256 대조 |
| 정상 host | 28 | 28 | 원래 config와 요청/결과/summary/READ/journal 전체를 maintenance bridge로 대조 |
| 원래 예외 | 5 | 0 | 계약 변경 3개는 READ 0회 거부, pre-commit 관측 2개는 COMMITTED/UNKNOWN |

모델·hash 관측은 원래 입력을 직접 읽으며 변경된 단위 helper를 원래 생성기에
주입하지 않는다. 원래 TSV 284개의 재인코딩/관측 파일 bytes·hash가 그대로다.
다섯 예외의 원래 계약·현재 계약·커밋 결과·context를 그대로 유지하고 거부 결과만
명시적으로 바꾼다. 정상 hash를 새로운 거부 결과에도 동일하다고 주장하지 않는다.

추가 경계는 전체 결과 식별자 9개, request/context execution ID, 필수 인자와 타입,
검증 제거/redirect/schema/hint/계약 drift, -1/0/+1µs×matched×응답 binding,
datetime min/max와 COMMITTED·journal 불변을 포함한다.

## 5. 품질·CI 기록

첫 전체 품질 실행은 6,000 passed / 2 failed였다. Project 성공 fixture가 전날 Voucher
fixture의 NOW를 공유해 stale 관측으로 거부됐다. 생산 규칙을 완화하지 않고 모의
READ port에 observed_at을 명시하도록 하고 Project의 실제 모의 commit 이후 시각을
전달했다. 원래 stale 음성 사례와 오류 우선순위 시험은 유지했다. 실패 실행도 보존한다.

두 번째 전체 실행은 6,002 passed / 0 failed다. 새 경계 시험 356개를 추가했다.
로컬 statement 99.30%·branch 98.21%다. 같은 구현 SHA의 Linux/Windows CI와
Windows wheel 검증도 통과했다.
커버리지 기준 99%/98%·분모·제외 정책·CI workflow·dependency·버전 0.2.1을 유지한다.
새 유지보수 버전 후보와 release 판단은 S19에 남긴다. CI wheel은 Platform에 설치하지 않는다.

| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 6,002 | 99.30% | 98.21% |
| Linux CPython 3.12.16 | 6,002 | 99.29% | 98.18% |
| Windows CPython 3.12.10 | 6,002 | 99.31% | 98.23% |

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/49927386798)의 두 job 모두 success다.
architecture CERTIFIED·performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존
2 PARTIAL·1 PLANNED를 남긴 CONDITIONAL이다. S05 native crypto qualification도
각 환경의 승인 wheel·native 파일 hash와 일치했다.

Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`74993608d5c989a91263ffec84419857d65ee313fdbadf119e64719f2e4e5e22`.
artifact ZIP의 advertised digest와 다운로드 SHA-256이 같고 해제 파일 전체도 원본
ZIP과 대조했다. wheel의 65개 NSL 파일을 구현 Git blob 또는 정확한 LF→CRLF
checkout projection으로 확인했다. 원시 bytes가 전부 Git과 같다는 주장은 하지 않는다.

## 6. 동결·운영 보류

별도 clean `3100ccf58ff70658e3bc08f4670af2f9895ad8ae` checkout에서 고정 lock의 16개
게이트가 PASS임을 확인했다. 이는 로컬 lock 검사이며 실시간 GitHub·과거 artifact
재검증이나 새 Rust coverage 측정은 아니다. Oracle lock·Rust parity lock·Cargo.lock·
원본 snapshot/admission을 유지한다.

R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치는 수행하지 않는다.
