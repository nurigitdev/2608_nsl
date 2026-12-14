# PYH-S02 — 예약 분기와 CREATED 전용 WRITE 실행

작성일: 2026-12-14. 검증 ID: TEST-PYH-02.
상태: **COMPLETE** — 로컬·Linux/Windows CI 및 원격 artifact 확인.
기준 parent: `962684d7a3f62e4d0f2f8e747cc290ac7c3e0c78`.
[D02 A안](python_hardening_s02_api_proposal.md)을 사용자가 승인한 범위만 구현한다.
PYH-S03 이후, 새 version·dependency·운영 배포는 포함하지 않는다.

## 1. 문제와 변경

기존 builder는 예약의 disposition과 기존 업무 결과 참조를 버리고 bare
WriteCallRequest를 반환했다. coordinator가 이를 실행하면 REUSED/PENDING/
CONFLICT도 신규 WRITE_REQUESTED와 provider 호출로 이어졌다.

[write_execution](../../nsl/write_execution.py)에 명시적 준비 결과를 추가했다.

| 입력 예약 | WriteCallPreparation.kind | 실행 가능한 prepared | 신규 저장/provider |
| --- | --- | --- | --- |
| CREATED | CREATED | PreparedWriteCall | 기존 검증·receipt 확인 후 각 최대 1회 |
| REUSED + 결과 참조 | REUSED | 없음 | 0 / 0 |
| REUSED + 참조 없음 | PENDING | 없음 | 0 / 0 |
| CONFLICT | 기존 IdempotencyConflictError | 없음 | 0 / 0 |

PENDING은 준비 결과의 구분이다. IdempotencyDisposition·ExecutionStatus·NSO/
Job/Result 스키마에 값을 추가하지 않았다. 기존 결과 참조를 조회하거나 새
COMMITTED/VERIFIED로 판정하지 않는다.

context·Tool·예약 evidence·precondition 검증과 기존 request의 식별자/credential/
인자 freeze 검증을 먼저 수행한다. 비신규 분기를 이용해 외부 업무 참조나
잘못된 metadata를 반환하는 경로를 허용하지 않는다. CONFLICT detail은 기존
IDEMPOTENCY_CONFLICT를 사용하며 새 NSL 오류 코드를 발급하지 않았다.

## 2. 공개 API 이전

[nsl.api](../../nsl/api/__init__.py)에 다음 세 타입을 공개한다.

- `WriteCallPreparation`: `kind`, 원래 `reservation`, 선택적 `prepared`.
- `WritePreparationKind`: CREATED / REUSED / PENDING.
- `PreparedWriteCall`: builder의 CREATED 분기에서만 얻는 실행 handoff.

`WriteCallRequestBuilder.build()`는 이제 WriteCallPreparation을 반환한다.
네 실행 경계의 입력 keyword도 `request=`에서 `prepared=`로 바뀐다.

```python
preparation = builder.build(...)
if preparation.kind is WritePreparationKind.CREATED:
    outcome = await coordinator.execute(
        prepared=preparation.require_created(),
        decision=decision,
        context=context,
        requested_at=now,
    )
# REUSED: reservation.business_result_ref를 기존 권한/업무 경계로 전달
# PENDING: 명시적 미완료로 처리하고 신규 WRITE를 실행하지 않음
```

대상은 WriteExecutionCoordinator, TrustedWriteExecutionCoordinator,
CommitAwareWriteExecutor, TrustedCommitAwareWriteExecutor다. bare request,
전체 preparation, REUSED/PENDING, None을 실행 입력으로 받는 fallback은 없다.
잘못된 입력은 기존 Python TypeError 경계에서 거부하며 commit 정규화나 새
outcome 저장까지 들어가지 않는다.

원래 WriteCallRequest는 immutable 업무·hash·Audit/Replay 모델로 유지한다.
정상 CREATED의 `prepared.request`가 기존 provider port로 전달되며
provider 원래 반환값과 commit/uncertainty 처리 의미는 유지한다.

이 변경은 Python 공개 API의 의도적인 호환성 변경이다. 기존 호출자는 준비
결과를 분기해야 한다. version은 아직 0.2.1이며 S19의 별도 유지보수 릴리스
결정 전까지 기존 Platform wheel/admission을 새 파일로 교체하지 않는다.

## 3. 한 실행 준비의 소비와 실패

PreparedWriteCall은 readonly request와 객체별 소비 상태를 가진다. Guard/
context/requested_at 검증 후, 첫 durable 요청 저장 직전에 소비한다.
다른 작업의 거부와 정상 교정은 이 순서를 유지한다.

- 같은 객체의 반복/동시 실행은 이미 소비된 준비 오류로 끝나며 새 저장·호출 0회.
- shallow/deep copy는 동일한 준비 객체를 공유한다. pickle로 실행 준비를
  복제하지 못한다. 직접 public constructor 사용도 거부한다.
- 저장 실패·receipt 불확실성·provider ACK 손실 뒤에도 소비 상태를 유지한다.
  같은 준비를 재실행하지 않으며 자동 WRITE 재시도는 0회다.
- 올바른 다음 시도는 신뢰된 예약 port의 현재 결과를 사용한다. REUSED/PENDING이면
  새 provider 호출을 하지 않는다. 저장 수락 여부를 rollback으로 추정하지 않는다.

객체별 `threading.Lock`은 소비 flag 변경에만 쓰며 lock 안에서 await/I/O/
thread 생성은 없다. 설치된 CPython의 `_thread.allocate_lock` 연결을 확인했다.
[아키텍처 import 검토](../../tests/test_architecture.py)는 write_execution.py의
threading만 명시적으로 허용한다. 전역 허용 목록·의존성·forbidden edge는 유지한다.

이것은 프로세스 내 사용 오류를 막는 handoff다. Python reflection 방어,
host 인증, DB durable atomicity나 전역 exactly-once 보장이 아니다. 과거
CREATED 증거로 준비를 다시 만드는 host 오용은 fresh reservation을 대신할 수 없다.
외부 reserve의 실제 원자성·보존기간·접근 권한은 기존 port 책임으로 남는다.

## 4. Oracle·바이트·해시 검증

수정 전 두 소스의 5개 관측이 원래 fixture와 동일함을 재확인했다. 수정 후에는
새 준비 API로 같은 사례를 관측하고 기존 결과와 별도 비교했다.

| 원래 사례 | Oracle 저장/provider | 개선 Python 저장/provider | 변경 의미 |
| --- | --- | --- | --- |
| CREATED, 참조 없음/있음 | 각각 1 / 1 | 각각 1 / 1 | 요청 canonical bytes 동일 |
| CONFLICT | 1 / 1 | 0 / 0 | 기존 충돌 예외 |
| REUSED, 참조 없음 | 1 / 1 | 0 / 0 | PENDING 보존 |
| REUSED, 결과 참조 | 1 / 1 | 0 / 0 | 원래 참조 보존 |

두 CREATED 요청의 canonical SHA-256은
`6ff5c4517a7a55a8bf5f9bd76b653b2ab711fb18263062d1775ce1dbcf808e9d`,
WRITE_REQUESTED record hash는
`sha256:fecbcbccd1c037af1eeeeea86badc8a69261c92140b06b73415e506a7f43eb6a`로
기존 관측에서 계산한 값과 같다. payload·intent·Tool Contract/NSO 코덱은 변경하지 않았다.

[원래 fixture](../../rust/crates/nsl-write/tests/fixtures/write-requested-dispositions-oracle.tsv)의
SHA-256 `e7ae9696baf3a6dd9225da641137bb36ca070a57720f915c84eca6b721e3030a`와
원본 생성기/기대값은 보존한다. 새 결과는 별도 maintenance 관측이다.
코퍼스를 거부 기대값으로 덮어쓰거나 동결 Rust 소스를 재채택하지 않는다.

## 5. 시험·요구사항과 로컬 품질

[새 경계 시험](../../tests/test_python_hardening_s02.py) 67개가 다음을 검증한다.

- 5개 예약 의미, 기존 CREATED 바이트/record hash, 세 비신규 분기의 신규 I/O 0회.
- 외부 tenant/business/node/tool/계약/payload와 기존 metadata 거부 우선순위.
- 4개 live 실행 경계의 bare/REUSED/PENDING/None 거부와 새 outcome 기록 0개.
- 준비의 불변성·copy/pickle·동일 객체 동시 사용 0/1/2/8/32개.
- 실제 IdempotencyCoordinator와 합성 atomic port의 0/1/7/8/9/32개 동시 예약,
  같은/다른 payload, 신규 provider 최대 1회와 충돌의 기존 상태 보존.
- 저장 수락 전/후 오류, provider ACK 손실, 명시적 Pending과 재호출 차단.

기존 WRITE·신뢰·Voucher/Project E2E의 공개 호출자를 이전했다. provider/
receipt/commit/verification/EMIT와 기록 Replay의 기존 성공/실패 대조군을 유지한다.
원래 “같은 bare request를 두 번 실행” 시험은 동일 준비 재실행 거부 시험으로
바꿨다. 재시도 시도 자체를 정상적인 두 번째 WRITE로 인정하지 않는다.

[v0.2 ledger](../../requirements/nsl_v0_2_traceability.json)의 NSL-IDM-005/006/008,
NSL-WRT-001/008에 TEST-PYH-02와 실제 시험 selector를 추가했다. 기존 구현
Slice·상태·SRS fingerprint는 보존했고 v0.1 CONDITIONAL도 유지했다.

권위 있는 로컬 명령은 `COVERAGE_FILE="$PWD/test/.coverage" .venv/bin/python tools/run_quality.py`다.

| 실행 | 결과 |
| --- | --- |
| quality-1 | 새 시험 import 경로 오류로 collection 중단. 불완전 coverage는 미채택 |
| quality-2 | 2,455 passed / 3 failed: scoped Lock import 검토와 Project E2E API 이전 누락. 수정 후 재실행 |
| quality-3 | **2,458 passed**, statement **99.29%** (11,005/11,084), branch **98.11%** (3,642/3,712) |

첫 성공 결과를 얻은 뒤 source/test를 더 변경하지 않는다. architecture,
performance, traceability/readiness, v0.1/v0.2 certification gate도 통과했다.
Windows/Linux CI는 이 구현을 commit한 정확한 SHA에서 별도로 확인한다.

## 6. 원격 CI·artifact 근거

구현 commit `544156b5733ef354b9cc9ca902422de0bfbd77a6`에 대해
[CI 49221002139](https://github.com/nurigitdev/2608_nsl/actions/runs/49221002139)
attempt 1의 두 job이 모두 성공했다. 각 환경에서 2,458개 시험이 통과했다.

| 환경 | statement | branch |
| --- | --- | --- |
| 로컬 Python 3.12.3 / Linux | 99.29% | 98.11% |
| CI Python 3.12.16 / Linux | 99.28% | 98.09% |
| CI Python 3.12.10 / Windows | 99.30% | 98.14% |

Windows wheel build/install도 성공했다. artifact 16720019084의 다운로드 ZIP
SHA-256은 advertised digest와 일치한다:
`de69850de32f430d883267e6af35a2b160a5a2e4d40d703728d49942f522f9d2`.

CI 검증 wheel SHA-256:
`ce96347396591c5c6577c77e9c94ca4835a7d5893bdaeaea0638c7201c77242e`.
이것은 기존 workflow가 만든 0.2.1 qualification artifact이며 새 유지보수
릴리스나 기존 Platform admission을 대체하지 않는다. 설치·외부 배포는 없다.

Windows wheel의 Python 소스 65개는 CRLF이며 Git blob의 LF 바이트와 직접
동일하지 않다. 각 파일은 원래 Git blob의 Windows CRLF 표현과 정확히 일치한다.
S01 wheel의 대조 파일에도 같은 차이가 있다. 실제 wheel/file SHA-256과 이
대응 관계를 구분해 기록했으며 artifact 정규화나 checkout 설정 변경은 없다.

[기계 판독 근거](python_hardening_s02_verification.json)에 구현 source와
검증 입력, 유지한 Oracle 관측/새 결과, 세 로컬 시도, 원격 job/step·로그·
artifact inventory의 해시를 기록했다. 후속 완료 근거 commit은 문서/JSON만
변경하며 구현·test·ledger를 재변경하지 않는다.

원본 `3100ccf`의 별도 깨끗한 checkout에서 기존 Rust parity freeze 검사는
PASS다. 이는 원래 동결 근거의 보존 확인이며 새 native coverage나 live GitHub
artifact 재검증은 아니다.

## 7. 보존·남은 범위

Oracle 28a949e·Core 8352c9e·parity lock·원본 코퍼스/스냅샷·dependency·version을
유지한다. 새 API의 Platform 적용/설치·운영 전환·기존 증거 변경은 하지 않는다.
R15-S02·S03 운영 acceptance 미완료, R15-S04 NOT_READY를 유지한다.
다음 Slice는 PYH-S03이며 이번에는 진행하지 않는다.
