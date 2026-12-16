# PYH-S10 — 원래 WRITE 요청을 받는 사후 검증 API 결정안

작성일: 2026-12-17. 검증 ID: TEST-PYH-10.
상태: **API_DECISION_REQUIRED — 검토·수정 전 관측만 수행**.
검토 기준: `c3f34290653f44eec2ce24ebca19ff4425e38be3`.
근거: [수정 전 검토 기록](python_hardening_s10_review.json).
[계획](python_hardening_implementation_plan_v1_0.md)의 P08만 대상으로 한다.
생산 코드·기존 테스트·Oracle·동결 parity lock을 수정하지 않았다.

## 1. 구현 전에 결정할 사항

현재 `PostWriteVerifier.verify(result, contract, context, port)`에는 원래 요청이 없다.
`WriteResultEnvelope`/`WriteOutcomeIdentity`에는 원래 `contract_hash`가 없고,
context의 idempotency state에도 key/payload만 있다. 현재 계약의 hash를 그 계약에서
다시 얻어 비교하는 것으로는 원래 계약과의 일치를 증명할 수 없다.

따라서 계획의 “원래 요청 계약 해시와 현재 계약 대조”를 수행하려면 공개 API에
원래 요청 또는 원래 내구성 레코드를 필수로 전달해야 한다. 새 wire field를 결과에
추가하거나 context journal의 임의 object를 암묵적으로 검색하는 방식을 피한다.
공개 필수 인자와 host 의무를 바꾸는 결정이므로 사용자의 중요 결정 시 중지 요청에
따라 생산 코드 변경 전에 멈췄다.

## 2. 수정 전 재현

고정 Oracle archive에서 원래 생성기를 실행해 models 229·hashes 27·normal 28·
exceptions 5, 총 289개 관측의 파일 bytes·SHA-256이 원본 TSV와 같음을 확인했다.
현재 Python의 models 229·hashes 27개도 원본과 같다. normal/exception의 원래
coordinator 호출은 S02 이전 API이므로 현재 Python에 자동 fallback하지 않았다.
그 대신 현재 API에서도 직접 실행할 수 있는 verifier 컴포넌트 probe 10개를
Oracle·현재 Python에 각각 실행해 같은 결과를 확인했다.

| 모의 사례 | 수정 전 결과 | READ |
| --- | --- | ---: |
| 현재 계약에서 verification 제거 | NOT_REQUESTED | 0 |
| 현재 계약의 READ tool을 다른 tool로 변경 | VERIFIED | 1 |
| 현재 계약의 timeout 1ms 변경 | VERIFIED | 1 |
| commit -1µs, matched=True | VERIFIED | 1 |
| commit -1µs, matched=False | FAILED | 1 |
| commit 0µs/+1µs | matched에 따라 VERIFIED/FAILED | 각 1 |
| request hash 불일치와 commit -1µs 동시 발생 | UNKNOWN / VERIFICATION_BINDING_MISMATCH | 1 |

모두 명시적 모의 READ 응답이며 WRITE provider는 주입하지 않았다. WRITE 0회,
journal 불변이다. 실제 운영 침해·실제 업무 검증 성공의 근거로 사용하지 않는다.
원본 생성기·fixture·Oracle 관측은 그대로 보존한다.

## 3. 권장안 A — 원래 WriteCallRequest 필수 전달

```python
async def verify(
    self,
    result: WriteResultEnvelope,
    contract: ToolContract,
    context: ExecutionContext,
    port: PostWriteVerificationPort | None,
    *,
    original_request: WriteCallRequest,
) -> VerificationResult:
    ...
```

기존 네 positional 인자를 유지하고 keyword-only 필수 인자 하나를 추가한다.
생략·None·타입 불일치는 TypeError이며 검증 없는 구형 API fallback은 없다.
host는 실행에 사용한 CREATED 준비의 `prepared.request`를 보존해 전달한다.
현재 계약으로 원래 요청이나 hash를 사후 재구성해서는 안 된다.

실행 전 입력 타입을 검사한 뒤 원래 요청의 전체 WriteOutcomeIdentity를 결과와
대조하고, 요청 execution ID를 context와 대조한다. 현재 canonical WRITE 계약의
SHA-256을 `original_request.contract_hash`와 비교한다. 이 검증은 READ 호출뿐 아니라
NOT_REQUESTED 선택보다 먼저 한다. 기존 tenant/business/idempotency 검증도 유지한다.
불일치는 안전한 고정 필드 경로를 담은 기존 VerificationError로 거부하고 실제
식별자·계약·credential 원문을 메시지에 넣지 않는다. 새 NSL 진단 코드는 만들지 않는다.

원래 요청은 이미 존재하는 불변 typed model이며 payload hash도 constructor에서
검사한다. verifier는 host가 전달한 객체가 진짜 원래 요청인지 독립적으로 인증하는
저장소가 아니다. package admission·현재 권한·정책·예약·receipt 검증의 기존 책임을
대신하지 않는다. 새 storage/provider 포트나 자동 WRITE 재시도를 추가하지 않는다.

### 관측 시각과 오류 우선순위

READ 응답의 request hash/business reference 불일치를 먼저 처리한다. binding이
정상이면서 `observation.observed_at < result.committed_at`이면 허용 오차 0µs로
UNKNOWN / VERIFICATION_OBSERVATION_STALE을 반환한다. matched=True/False에 동일하게
적용하고, 기존 UNKNOWN 정규화처럼 evidence_ref·observed_at은 None으로 반환한다.
원래 committed 결과·journal과 COMMITTED 상태는 유지한다. 이는 새 NSL 진단 코드가
아닌 verification reason 문자열이다. commit 0µs/+1µs는 기존 VERIFIED/FAILED다.
기존 timeout·dependency·malformed·취소 규칙과 정상 request canonical bytes/hash를
보존한다. 관측 최대 나이·미래 시각 상한 등의 별도 정책은 추가하지 않는다.

## 4. 호출자 이전 범위

현재 verify 호출은 7곳, 유지보수 파일 3개와 원본 collector 1개에 있다.

- `tests/test_v0_2_post_write_verification.py`: helper와 직접 호출 4곳에 원래 요청을
  명시하고, mismatch/NOT_REQUESTED/타입 오류의 기존 시험을 유지한다.
- `tests/test_v0_2_controlled_runtime.py`, `tests/test_v0_2_project_e2e.py`: 실제 모의
  CREATED 실행에 사용한 원래 요청을 그대로 전달한다. WRITE 실행·저장 순서는 유지한다.
- `tools/rust_transition/platform_write_cases.py`: 동결 수집기로 보존하며 덮어쓰지 않는다.
  원래 Oracle에서만 원래 API를 실행한다.

원래 `generate_verification.py`와 TSV도 보존한다. S10의 새 시험은 별도의 명시적
maintenance 호출 경계에서 원래 요청을 전달하고, 원래 관측과의 정상 결과·의도한
차이를 구분한다. 원래 generator를 조용히 패치하지 않는다. 기존 Platform snapshot/
admission이나 설치된 외부 host의 이전 완료를 주장하지 않는다.

## 5. 대안 B와 다음 검증

대안 B는 원래 `WriteAttemptRecord`를 필수 인자로 받아 해당 contract hash·전체
identity·execution ID를 대조하는 것이다. 인수에 payload 인자를 포함하지 않는
장점이 있지만 host가 정확한 원래 레코드를 로딩·검증해 전달하는 별도 계약이 필요하다.
현재 host가 이미 원래 WriteCallRequest를 갖고 있어 A가 더 작은 변경이다.
hash 문자열만 받는 안이나 선택적 인자 fallback은 권장하지 않는다.

선택 후 해당 한 안만 구현한다. 원래 요청의 식별자·계약 drift·NOT_REQUESTED 우회·
0µs 경계·binding 오류 우선순위·COMMITTED/journal 불변·재시도 0회를 검증한다.
프로젝트 `.venv`의 단일 전체 품질 명령, Python statement/branch 각각 소수점 두 자리,
정확한 구현 SHA의 Linux/Windows CI·wheel 증거를 확인한 뒤 완료로 판정한다.
현재 생산 코드를 수정하지 않아 새 전체 품질 게이트·커버리지·CI는 실행하지 않았다.
S10은 미완료이며 다음 Slice에 착수하지 않았다.

Oracle·parity lock과 R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·
R15-S04 NOT_READY를 유지한다. 운영 접속·보호된 설정 참조 해석·설정 변경·Platform
설치는 수행하지 않았다.
