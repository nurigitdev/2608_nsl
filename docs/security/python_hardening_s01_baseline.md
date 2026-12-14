# PYH-S01 — Python 유지보수 기준과 검증 계약

작성일: 2026-12-14. 검증 ID: TEST-PYH-01.
상태: **COMPLETE** — 로컬 baseline·P01 재현·계약 검토·Linux/Windows CI 확인.
[계획](python_hardening_implementation_plan_v1_0.md)의 첫 Slice만 수행한다.
후속 Python 동작·공개 API·version·dependency는 이번 Slice에서 변경하지 않는다.

## 1. 소스·환경과 보존 경계

| 대상 | 확인 결과 |
| --- | --- |
| 유지보수 branch | `codex/python-nsl-hardening` |
| 이번 baseline 코드 commit | `3100ccf58ff70658e3bc08f4670af2f9895ad8ae` |
| P01 반영 패치 | `c24a97546617f37fba2a4f27276b229fe5538db0`; runtime.py는 이 패치 이후와 동일 |
| 현행 Python 소스 vs Oracle | nsl/runtime.py만 33줄 추가·3줄 삭제; P01 권한 바인딩 패치 |
| 로컬 실행 환경 | CPython 3.12.3, cryptography 46.0.7, pytest 8.3.5, pytest-cov 6.0.0 |
| 고정 Oracle | `28a949ec96581cbdc52c8133527b23bb5b72ee0a` |
| Oracle lock SHA-256 | `0fa65de90dd3fb1742e51754615cd14bfab371128e92338d985191648d1d37ce` |
| Rust source | `8352c9eefd89d28ca242198fc2d14316a342b5fd` |
| Rust parity lock SHA-256 | `0b75d92fce9abbc420eaaaf560e729fc314713708bf6d890c33a523b4fb16074` |

정확한 파일·환경·검증 자료 해시와 SRS 원문/위치는
[동반 기록](python_hardening_s01_baseline.json)에 저장한다. 기록의 source commit은
테스트한 Python 코드 기준이다. 뒤에 추가하는 문서/근거 commit을 새 코드 검증
commit으로 표현하지 않는다.

원래 transition branch·Core·Oracle·wheel·코퍼스·스냅샷은 보존한다. 별도의
깨끗한 detached checkout에서 원래 commit의 freeze 검사를 실행했다.
로컬 freeze 검사는 PASS, 16개 gate의 동결 근거를 확인했으며 live GitHub
artifact 재다운로드·새 native 실행/coverage 수집은 포함하지 않았다.

## 2. P01의 새 관측과 정상 대조군

기존 [mock-only probe](../../rust/crates/nsl-runtime/tests/fixtures/probe_python_read_metadata.py)를
변경 없이 재사용했다. 고정 Oracle의 `git archive`와 현행 소스를 별도
Python process로 호출한다. 두 실행 모두 실제 NSO 스키마/해시 admission을
통과한 뒤 일반 Runtime 경로를 사용한다. 실제 업무 provider는 구성하지 않는다.

| 소스 | IR | NSO admission | 상태 | mock provider / tool-call 수 |
| --- | --- | --- | --- | --- |
| 고정 Oracle | 1.0 | 성공 | COMPLETED | 1 / 1 |
| 고정 Oracle | 1.1 | 성공 | COMPLETED | 1 / 1 |
| 현재 Python | 1.0 | 성공 | FAILED | 0 / 0 |
| 현재 Python | 1.1 | 성공 | FAILED | 0 / 0 |

principal에는 실제 WRITE scope가 없고 승인도 0개다. 실제 WRITE 계약 hash는
일치하며 IR은 READ/약한 scope를 선언한다. 현행 거부는 기존 P01 패치의
RuntimeContractError 공개 경계를 유지한다. 원래 Oracle 관측은 덮어쓰지 않는다.
이번 관측은 위 로컬 CPython 환경의 P01 확인이며 모든 과거 Oracle 환경을
재검증한 것으로 확대하지 않는다.

전체 품질 게이트에는 다음 기존 대조군이 포함된다.

- [권한 회귀](../../tests/test_read_contract_security.py):
  metadata 불일치, 직접 READ, nested argument, 실제 scope 허용/거부,
  registry 변경 재검증, Controlled prefix에서 WRITE dispatch 거부.
- [READ 업무 검증](../../tests/test_v0_2_voucher_validation.py):
  정상 결정적 조회·CHECK와 권한/불완전 자료/교차 tenant 거부.
- [Controlled Runtime](../../tests/test_v0_2_controlled_runtime.py):
  정상 승인 WRITE의 COMMITTED+VERIFIED·EMIT·Replay와 미확인 결과의 출력 차단.
- [WRITE 실행](../../tests/test_v0_2_write_execution.py):
  WRITE_REQUESTED 저장 후 단일 mock 호출·receipt·commit/unknown·자동 재시도 금지.

새 failing test를 skip/xfail로 추가하지 않았고 기존 58개 P01 회귀 시험을
그대로 포함했다. 후속 발견 사항은 아직 수정·완료된 것으로 취급하지 않는다.

## 3. Python 오류 계약의 기준

Python SRS `NSL-ERR-001`은 “모든 Error는 고유 Error Code”를 요구한다.
Rust의 codeless 타입 오류 승인만으로 Python의 공개 오류 계약을 바꿀 수 없다.
이번 Slice는 기존 계약을 관찰·보존하며 새 예외·code를 도입하지 않는다.

| 경계 | 현재 계약 | 후속 개선 원칙 |
| --- | --- | --- |
| Runtime 사전 검증/직접 validate | RuntimeContractError, AuthorizationError 등 Python 예외 | 기존 호출자의 catch와 반환 계약을 보존; 필요 확장은 해당 Slice에서 구체적으로 결정 |
| Runtime 결과 projection | RuntimeContractError/MoneyError → NSL-E8001; 예상 밖 오류 → generic NSL-E8002 | raw 원인·입력·credential 노출 금지. 기존 code/category와 안전한 node/path 근거를 분리 |
| 표현식 평가 | ExpressionEvaluationError는 RuntimeContractError 하위, node_id/detail_code 유지 | 타입 불일치의 detail은 공개 진단 코드의 임의 신설과 구분 |
| Tool·권한·자원 | 기존 ToolExecutionError, AUTHORIZATION_DENIED, RESOURCE_LIMIT_EXCEEDED | provider/계측 전 거부 순서와 기존 분류를 유지 |
| Worker | WorkerBoundaryError는 WorkerBoundaryCode를 가짐 | Rust의 codeless Worker 실패로 자동 변경하지 않음 |
| Result wire·checkpoint·WRITE·검증 | IntegrationContractError, CheckpointError, WriteExecutionError, VerificationError 등 | component 예외와 CLI/Worker/Runtime 공개 매핑을 함께 검토; 새로운 공개 매핑은 별도 결정 |
| process isolation | IsolatedProcessResult의 ISOLATED_RUNTIME_* error_code | timeout/cleanup과 commit 상태는 별도로 보존 |
| CLI | validate의 AuthorizationError/RuntimeContractError를 기존 CLI 경계로 변환 | 디버그가 아닌 사용자 출력에 raw traceback을 추가하지 않음 |

[runtime](../../nsl/runtime.py), [diagnostics](../../nsl/diagnostics.py),
[공개 API](../../nsl/api/__init__.py), [CLI](../../nsl/cli.py),
[Worker](../../nsl/worker.py)의 실제 선언·catch를 대조했다. 예외가 존재한다는
사실만으로 모든 미래 경로에 이미 적절한 공개 매핑이 있다고 판정하지 않는다.
R04/요약 실패 등에 새로운 codeless 공개 API가 필요하면 먼저 SRS/호환성
결정을 제시하며 조용히 구현하지 않는다.

## 4. D01~D05 검토 결과

| 결정 | S01 결과 | 다음 확정 지점 |
| --- | --- | --- |
| D01 오류 | 기존 Python coded public 경계 보존; 새 예외/매핑 미도입 | S02 이후 API 변경과 S11/S17 오류 경계의 구체 설계 |
| D02 builder/Guard | 반환 분기·필수 current contract/Skill 필요성 확인. 기존 public constructor/호출자가 있어 변경 영향 검토 필요 | **S02 구현 전** CREATED/REUSED/PENDING 반환·오류 계약, S08 전 Guard 인자 |
| D03 정책 확대 | 유한 float 금지·정수 전용 metadata·전체 한도 확대는 미채택 | 실제 관련 Slice에서 별도 영향·승인 결정 |
| D04 crypto | cryptography 46.0.7 baseline 보존. 새 backend나 자체 곡선 산술 미도입 | S05 전 strict 검증·키 등록·dependency 방안 |
| D05 release | version 0.2.1·기존 wheel/Platform admission 유지. 새 wheel 미생성 | S19 전 별도 유지보수 버전·배포 식별자 |

이 표는 후속 결정의 검토/보류 기록이며 해당 API 변경의 사전 승인 문서가 아니다.

## 5. 상세 SRS·회귀 표면 매핑

동반 JSON에 아래 ID의 원문·priority·파일/행과 기존 회귀 파일을 기록했다.
이는 후속 Slice의 변경 영향 매핑이며 현재 요구사항 상태를 수정하지 않는다.
기존 요구사항보다 좁거나 추가된 원자성/시간/완전한 identity 검증은 별도
maintenance 검증 계약으로 식별한다.

| Slice | 핵심 SRS 연계 |
| --- | --- |
| S01 | NSL-REQ-005, NSL-READ-001, NSL-SEC-015, NSL-TOL-201, NSL-IR-205, NSL-CTX-210 |
| S02 | NSL-IDM-005/006/008, NSL-WRT-001/008 |
| S03 | NSL-READ-004/007/008, NSL-AUD-007/008/012/013, NSL-SEC-018 |
| S04 | NSL-SEC-016/021, NSL-AUD-012/013, NSL-TST-019 |
| S05 | NSL-SEC-011, NSL-SIG-002/003/006 |
| S06 | NSL-APR-003/005/006, NSL-WRT-006/010, NSL-CTX-209 |
| S07 | NSL-SEC-012, NSL-APR-009/010/011/012/013, NSL-CTX-207/209 |
| S08 | NSL-SEC-014/015, NSL-TOL-207, NSL-WRT-005/009/011 |
| S09 | NSL-TYP-006/008/009, NSL-EMT-001/002, NSL-RT-010 |
| S10 | NSL-VFY-002/003/005, NSL-TOL-206/207 |
| S11 | NSL-VFY-003/004/005, NSL-RSL-201/202, NSL-REL-003/005 |
| S12 | NSL-RPL-201/202/203, NSL-SEC-018/019/022 |
| S13 | NSL-RPL-001/003/004/005/006, NSL-REL-003 |
| S14 | NSL-LIM-005, NSL-REL-002/003, NSL-AE-004 |
| S15 | NSL-AE-001/005/006/009, NSL-ERR-004 |
| S16 | NSL-SEC-019/020, NSL-RPL-003, NSL-AUD-007 |
| S17 | NSL-SRC-004, NSL-LEX-003/009, NSL-PAR-001, NSL-ERR-001/002/004 |
| S18 | NSL-SIG-001/005, NSL-ERR-004 |
| S19 | NSL-TST-013/016/018/019/020, NSL-REL-001 |

S14의 연결만으로 기존 NSL-AE-004 PARTIAL을 완료로 바꾸지 않는다. S01에서는
requirements ledger·SRS 원문/fingerprint·기존 Slice 배정·상태를 변경하지 않았다.
v0.1의 기존 PARTIAL 2개·PLANNED 1개와 CONDITIONAL을 보존한다.

## 6. 새 로컬 품질 결과와 CI 범위

권위 있는 명령을 이번 Slice에서 한 번 실행했다.

```bash
COVERAGE_FILE="$PWD/test/.coverage" .venv/bin/python tools/run_quality.py
```

- **2,391 passed**, 회귀 실패 0.
- statement **99.28%** (10,937/11,016), branch **98.11%** (3,634/3,704).
- architecture·performance·traceability/readiness·v0.1/v0.2 certification 통과.
- v0.1 certification은 기존 CONDITIONAL, v0.2는 CERTIFIED.
- native source 변경·새 Rust coverage 수집은 없으며 고정 기준의 99.00%/98.03%와
  이번 Python 측정값을 구분한다.

기존 workflow의 수동 실행을 사용하여 이번 baseline 코드 SHA를 직접 검증한다.
이 기능이 연결 도구에 없어 인증된 `gh`로 실행했다. 새 CI workflow나
trigger 변경은 없다. CI는 Python 3.12/Linux·Windows 품질과 Windows wheel
build/install을 포함한다. 새 version의 maintenance wheel 릴리스는 아니다.

[CI 실행 49190686321](https://github.com/nurigitdev/2608_nsl/actions/runs/49190686321)의
head SHA는 위 baseline 코드 commit과 같으며 attempt 1의 두 job 모두 성공했다.

| 환경 | 회귀 | statement | branch |
| --- | --- | --- | --- |
| 로컬 CPython 3.12.3 / Linux | 2,391 passed | 99.28% | 98.11% |
| CI CPython 3.12.16 / Linux | 2,391 passed | 99.27% | 98.08% |
| CI CPython 3.12.10 / Windows | 2,391 passed | 99.29% | 98.14% |

환경별 실제 측정값을 각각 보존하며 모든 환경에서 같은 99%/98% 기준을
통과했다. Windows wheel build/install step도 성공했다. artifact 16708112947의
다운로드 ZIP SHA-256은 GitHub의 advertised digest와 대조했다.

- ZIP SHA-256: `99fdeb02d20df0879aa2a69ec3d1b37a7262fa1799e307b3261381c5c05256e8`.
- baseline CI wheel SHA-256: `4bcf1e2042effd4d00054e5b5bdb6bb09f40908be8a6c9a6c293470b3b4760cd`.

이번 wheel은 기존 workflow가 baseline 검증을 위해 만든 0.2.1 파일이며 새
maintenance 릴리스·Platform admission이 아니다. 원래 승인 wheel을 대체하거나
같은 version 문자열만으로 동등하게 취급하지 않는다. 원격 job/step·로그 hash·
artifact inventory는 동반 JSON에 기록했으며 Platform 설치/외부 배포는 없다.

## 7. 완료 범위와 다음 단계

S01은 소스 기준·P01 재현/정상 대조군·기존 오류 계약·SRS 영향·로컬/CI 검증
기준을 확정하는 Slice다. D02~D05의 새 API/crypto/version 결정과 P02~P16
구현은 포함하지 않는다. 다음은 **PYH-S02 하나**이며 builder 반환·호출자
변경의 구체안을 확인한 뒤 구현한다.

R15-S02·S03 운영 acceptance는 미완료, R15-S04는 NOT_READY다. 운영 접속·
보호된 설정 참조 해석·설정 변경, 자동 WRITE 재시도·중복 live WRITE는 수행하지 않았다.
