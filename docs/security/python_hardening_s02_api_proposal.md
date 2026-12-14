# PYH-S02 — 예약 분기와 공개 WRITE API 결정안

작성일: 2026-12-14. 기준 소스: `962684d7a3f62e4d0f2f8e747cc290ac7c3e0c78`.
상태: **A_APPROVED / PYH-S02 COMPLETE**.
2026-12-14 사용자가 “A: 명시적 준비 결과·CREATED 전용 실행”을 선택했다.
아래는 승인된 API 범위와 수정 전 재현 기록이며 운영 배포 승인이 아니다.

## 1. 구현 전에 확인이 필요한 이유

[개선 계획](python_hardening_implementation_plan_v1_0.md)의 D02와
[S01의 검토 결과](python_hardening_s01_baseline.md)는 S02 구현 전에 builder
반환·실행 호출자 계약을 확정하도록 한다. 현재 아래 두 정보가 실행 경계에서
분리되어 있다.

- [WriteCallRequestBuilder.build](../../nsl/write_execution.py)는
  `reservation`을 받지만 상태와 기존 결과 참조를 버리고 항상
  `WriteCallRequest`를 반환한다.
- `WriteExecutionCoordinator.execute`는 bare request와 ALLOWED decision만
  받아 durable 저장 후 provider를 호출한다. request에는 예약 상태가 없으므로
  CREATED인지 검증할 수 없다. 직접 생성된 request도 같은 경로를 사용한다.

builder만 수정하고 bare request를 그대로 허용하면 하위 실행 경계의 우회가
남는다. 반대로 REUSED/PENDING을 일반 provider 결과로 전달하면 기존
CommitAware executor가 malformed acknowledgement로 보아 UNKNOWN 처리할 수 있다.
따라서 중복 결과 분기는 provider invocation 및 commit 정규화 전에 끝나야 한다.

이 타입들은 [nsl.api](../../nsl/api/__init__.py)에 공개되어 있고 WRITE/신뢰/
Controlled Runtime 시험이 직접 사용한다. Platform의 정적 public-API facade도
이름을 노출한다. 내부 함수 한 곳의 수정으로 취급할 수 없다. 외부 사용자가
없거나 새 wheel을 기존 Platform admission으로 설치할 수 있다고 가정하지 않는다.

## 2. 이번에 재확인한 현재 동작

기존 [원본 생성기](../../rust/crates/nsl-write/tests/fixtures/generate_write_requested.py)의
`dispositions` 모드를 변경 없이 실행했다. 고정 Oracle archive와 현재 Python을
별도 process로 관측했으며 실제 업무 provider 없이 합성 포트만 사용했다.

| 예약 | 기존 업무 결과 참조 | Oracle 저장/provider | 현재 Python 저장/provider |
| --- | --- | --- | --- |
| CREATED | 없음 | 1 / 1 | 1 / 1 |
| CREATED | 있음 | 1 / 1 | 1 / 1 |
| CONFLICT | 없음 | 1 / 1 | 1 / 1 |
| REUSED | 없음 | 1 / 1 | 1 / 1 |
| REUSED | 있음 | 1 / 1 | 1 / 1 |

각 저장은 신규 WRITE_REQUESTED이며 상위 IdempotencyCoordinator를 우회한
하위 컴포넌트 재현이다. 정상 상위 coordinator는 CONFLICT를 이미 거부한다.
위 표를 실제 운영 중복 변경이나 모든 경로의 권한 우회로 확대하지 않는다.

두 출력은 모두
[고정 fixture](../../rust/crates/nsl-write/tests/fixtures/write-requested-dispositions-oracle.tsv)와
바이트 단위로 일치한다. SHA-256:
`e7ae9696baf3a6dd9225da641137bb36ca070a57720f915c84eca6b721e3030a`.
로컬 관측은 `reports/pyh-s02/prechange-observations.json`과 두 TSV에 남겼다.
이 결과는 수정 전 재현이며 새 회귀/coverage/CI 통과 결과가 아니다.

## 3. 권장안 A — 명시적 준비 결과와 CREATED 전용 실행 경계

### 제안하는 반환·입력 계약

`build()`의 반환을 아래 의미의 `WriteCallPreparation`으로 바꾼다.
이름과 구분은 Python 타입이며 NSO/Job/Result wire schema에 필드를 추가하지 않는다.

| 예약 | 준비 결과 | 후속 처리 |
| --- | --- | --- |
| CREATED | `Created(PreparedWriteCall)` | 기존 Guard·context 검증과 내구성 요청 저장 후 provider 최대 1회 |
| REUSED + business_result_ref 있음 | `Reused(IdempotencyReservation)` | 기존 bound 참조를 반환; 신규 요청/결과 증거 저장·provider 0회 |
| REUSED + business_result_ref 없음 | `Pending(IdempotencyReservation)` | 명시적 미완료를 반환; 신규 저장·provider 0회 |
| CONFLICT | 기존 `IdempotencyConflictError` | IDEMPOTENCY_CONFLICT detail 유지, 저장·provider 0회 |

PENDING은 새로운 IdempotencyDisposition/ExecutionStatus 값이 아니다.
REUSED이며 아직 업무 결과 참조가 없는 상태의 준비 결과다.

`WriteExecutionCoordinator`, trusted wrapper와 두 CommitAware executor는
CREATED 준비에서 얻은 `PreparedWriteCall`만 실행 입력으로 받도록 바꾼다.
bare `WriteCallRequest`를 받아 우회하는 legacy fallback은 두지 않는다.
실제 provider port와 Audit/Replay hash 모델에는 원래 request를 전달하므로
정상 payload·intent·요청 레코드의 canonical bytes/hash는 유지한다.

권한·context·계약·예약 evidence·precondition·auxiliary metadata의 기존 검증은
분기 전에 수행해 다른 업무의 결과 참조를 반환하지 못하게 한다.
CREATED 준비만 invocation/commit executor로 넘기고 REUSED/PENDING은 호출자가
명시적으로 처리한다. 정상 CREATED의 provider/commit 반환 의미는 보존한다.

### 호출자 이전의 형태

```text
기존: build(...) -> request -> execute(request=...)

변경: build(...) -> preparation
      Created -> execute(prepared=...)
      Reused  -> 원래 bound business_result_ref 반환
      Pending -> 기존 예약의 미완료 상태 반환
      Conflict -> 기존 충돌 예외
```

Python의 접근 제한만으로 인증·선형 타입·영구 중복 방지를 보장한다고 주장하지
않는다. 준비 객체의 반복/동시 실행도 회귀 대상으로 두며 자동 재호출을 만들지
않는다. 실제 fresh reservation과 cross-worker 원자성·내구성은 주입된 신뢰 port의
계약이다. 과거 CREATED 증거를 새 예약처럼 재사용하는 host 동작은 허용하지 않는다.

기존 결과 참조는 새 COMMITTED/VERIFIED 판정이 아니다. 참조 반환만으로 결과를
조회하거나 공개하지 않으며 실제 조회에는 기존 현재 principal/tenant/데이터
권한을 적용한다. Pending을 UNKNOWN_COMMIT_STATE로 임의 변환하지 않는다.

### 영향과 보존

- builder와 실행 API의 인자/반환을 사용하는 Python 호출자·회귀 fixture를
  함께 이전해야 한다. 공개 API의 호환성 변경을 release note에 명시한다.
- 신뢰 wrapper는 기존 artifact/profile 검증을 보존한다. REUSED/PENDING에서
  새 trust 증거·정책·claim·WRITE를 발급하지 않는다.
- NSO/Tool Contract/WRITE 요청·결과 record의 canonical 포맷은 바꾸지 않는다.
- 새 유지보수 version/wheel은 S19의 별도 결정이며 이번 API 승인만으로
  배포·Platform 설치·운영 설정 변경을 하지 않는다.

## 4. 대안 B — builder 반환형 유지, 실행기에 예약 필수 전달

`build() -> WriteCallRequest`를 CREATED에 한해 유지한다. CONFLICT는 충돌
예외, REUSED/PENDING은 안전한 상태 예외로 중단하며 호출자가 원래 예약에서
참조/미완료를 분기한다. 실행기에는 현재 `reservation` 인자를 필수로 추가하고
CREATED 및 request 전체 바인딩을 재검증한다. 예약 생략 fallback은 허용하지 않는다.

이 안은 정상 CREATED builder 반환형을 보존하지만 실행 API와 모든 wrapper의
호출은 여전히 바뀐다. REUSED/PENDING의 일반 분기가 준비 결과 타입보다 분산되며,
예외와 정상 중복 응답의 처리 책임을 명확히 문서화해야 한다.

**권장안은 A**다. 잘못된 신규 요청을 실행 가능한 입력으로 만들지 않고,
동결된 Rust의 [예약 분기 경계](../../rust/crates/nsl-write/README.md)와 비교하기 쉽다.
사용자가 A안을 승인했으므로 해당 공개 API 범위의 구현을 진행한다.

## 5. 결정 후 검증할 범위

- 위 다섯 예약 관측과 정상 CREATED hash를 보존하고 신규 차이를 별도 기록.
- REUSED/PENDING/CONFLICT에서 신규 요청·결과 저장·provider 각각 0회.
- tenant/business/node/tool/계약/key/payload/승인·intent/metadata 불일치 거부.
- 실제 mock 동시 예약 0/1/다수, 같은/다른 payload, 반복 실행과 ACK 손실,
  저장 수락 전/후 오류를 구분. 메모리 mock을 운영 exactly-once 증거로 사용하지 않음.
- 명시적 CREATED/REUSED 분기와 정상 승인 WRITE·commit/verification/EMIT 회귀.
- 원래 Oracle·parity lock 보존, 권위 있는 Python 품질 게이트와 Linux/Windows CI.

A안의 구현·검증 결과는 [S02 완료 기록](python_hardening_s02_write_preparation.md)에 있다. 위 표는 수정 전
Oracle/현행 관측이며 새 기대값으로 덮어쓰지 않는다. S03 이후에는 착수하지
않으며 운영 보류와 운영 접속·보호된 설정 참조 해석·설정 변경 금지를 유지한다.
