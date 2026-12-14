# PYH-S03 — 실제 READ 계약 검증 후 Snapshot·호출 기록

작성일: 2026-12-15. 검증 ID: TEST-PYH-03.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `8721f5e88a20cd8ff42561f3649631490f4ec538`.
검증된 구현: `3fa71f1776a5f8bd538c5041a7daeb2154e78f6d`.
최종 근거: [기계 판독 검증 기록](python_hardening_s03_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P12만 개선한다.
PYH-S04 이후·새 version/dependency·운영 접속/배포는 포함하지 않는다.

## 1. 문제와 구현 경계

기존 RecordingToolExecutor는 provider가 반환한 분류를 그대로 사용해 결과를
저장하고 호출을 append했다. 바깥 Runtime이 실제 계약 불일치를 거부해도 이미
저장된 결과가 남았다. CONFIDENTIAL 계약에 PUBLIC 응답을 주면 개발 store에는
잘못된 PUBLIC 분류의 결과가 남을 수 있었다.

[recorder](../../nsl/replay.py)에 실제 ToolRegistry를 명시적으로 주입하고
기존 ToolContractValidator를 재사용했다. shared validator·Core 타입 정책과
SnapshotStore port/구현은 변경하지 않았다.

```text
ToolCallRequest 구조 확인
→ catalog.resolve로 실제 계약 획득
→ 실제 tool ID/version·READ capability·contract hash·인자 검증
→ 호출 인자 hash 캡처
→ delegate await 1회
→ 응답 구조·invocation/tool/version·metadata 검증
→ 실제 계약의 output type/classification·재귀 값·result hash 검증
→ Snapshot put
→ RecordedToolCall append
→ 기존 snapshot_ref를 붙여 반환
```

계약은 호출 시작 시 resolve한 immutable ToolContract를 사용한다. await 중
registry가 다른 계약을 반환하도록 바뀌어도 이미 호출한 요청의 계약으로 응답을
검증하며, 다음 호출은 새 hash 바인딩을 검증한다. 인자 hash는 delegate가
인자를 변경하기 전에 캡처한다. 권한 부여는 기존 Runtime/host 책임으로 유지한다.

## 2. 의존성 주입과 호출자 이전

```python
recording = RecordingToolExecutor(
    delegate,
    snapshots,
    policy,
    catalog=catalog,
)
```

`catalog`는 필수 keyword다. delegate/result의 자기 선언 metadata에서 계약을
추정하거나 catalog 누락을 허용하는 fallback은 없다. 원래 ToolRegistry의
`resolve` 경계를 사용하므로 registry/canonical contract 자체의 새 구현은 없다.

CLI 일반 실행·Controlled prefix/resume·vertical slice와 기존 시험의 13개
호출자를 명시적 catalog로 이전했다. `nsl.replay.RecordingToolExecutor`를 직접
구성하는 외부 호출자도 이 keyword를 전달해야 한다. NSO·Job·Result wire schema,
provider port의 execute signature·정상 응답의 Snapshot/hash 형식은 유지한다.

actual contract 미등록/버전 불일치는 기존 registry 예외를 사용한다. 잘못된
capability/계약 응답은 TOOL_CONTRACT_MISMATCH로, 잘못된 provider 응답은 기존
ToolContractValidator의 ToolExecutionError code로 거부한다. 새 NSL 진단
코드를 발급하거나 Python의 공개 coded 오류 경계를 codeless로 바꾸지 않았다.

## 3. 거부 순서와 저장 보장

| 경우 | provider | 결과 Snapshot put | 새 호출 기록 |
| --- | --- | --- | --- |
| 알 수 없는/잘못된 버전·non-READ/외부 계약·잘못된 hash/인자 | 0회 | 0회 | 0개 |
| 응답 identity·metadata·분류·타입·값·hash 불일치 | 1회 | 0회 | 0개 |
| delegate 예외/취소 | 1회 | 0회 | 0개 |
| 정상 응답 | 1회 | 1회 | put 성공 후 1개 |
| put이 오류를 반환 | 1회 | adapter의 실제 수락 여부에 따름 | 0개 |

잘못된 결과의 검증은 측정 wrapper/Runtime으로 기존 ToolExecutionError를
전파한다. invalid 응답을 정상 결과로 기록한 뒤 나중에 거부하지 않는다.
Runtime이 따로 기록하는 Input/Context/인자 Snapshot은 이 결과-put 0회와 구분한다.

저장소가 데이터를 수락한 후 오류를 던지면 이미 저장된 값이 남을 수 있다.
이번 수정은 외부 adapter의 원자성·내구성·실제 암호화를 새로 보장하지 않는다.
정상 CONFIDENTIAL/RESTRICTED 결과는 기존 ProtectedSnapshotStore port를 사용한
별도 시험으로 확인했으며, 합성 Vault를 실제 암호화 검증으로 확대하지 않는다.
업무/저장 재시도·live WRITE·새 background task는 추가하지 않았다.

## 4. 고정 Oracle과 차등 근거

기존 [R11-S03 생성기](../../rust/crates/nsl-replay/tests/fixtures/generate_replay.py)를
변경 없이 고정 Oracle archive와 수정 전 Python에서 각각 실행했다. 두 출력은
원래 215개 [코퍼스](../../rust/crates/nsl-replay/tests/fixtures/replay-oracle.jsonl)와
바이트 단위로 일치했다.

- 전체 원본 SHA-256:
  `8a846420f08ba3b7520e2c82e320dedb4206ac2a141def54dc82863ec70eafe5`.
- 정상 기록 168개에 대한 수정 후 전체 record/call/reference/result projection은
  원래 projection과 바이트·hash가 같다. projection SHA-256:
  `dba9fd3340875cc42abee2b737658d13e9a4b86fbfe85b96e5436bebe1fac6ed`.
- invocation/tool/version/classification/type/value/hash/snapshot metadata의
  원래 잘못된 응답 8개는 원본에서 모두 기록됐지만, 개선 Python은 각각
  provider 1회 후 결과 put/호출 기록/counter 변경 0회로 거부했다.

원래 fixture·생성기·Rust 비교기·parity lock은 덮어쓰지 않는다. 수정 후 기록과
거부 결과는 `reports/pyh-s03/postchange-records.jsonl`,
`postchange-rejections.json`에 별도로 수집했다.
READ Replay의 최초 오류/미소비 판정 변경은 PYH-S13에 남긴다.

## 5. 시험·traceability·로컬 품질

[새 시험](../../tests/test_python_hardening_s03.py) 210개를 추가했다.

- 모든 정상 값·분류·completeness 조합 168개와 원본 바이트/해시 비교.
- 원래 불일치 8개, 잘못된 envelope/metadata·재귀 List/Record 값 거부.
- unknown/version/hash/인자/non-READ/잘못된 registry 응답은 provider 이전 거부.
- delegate 예외·취소와 put의 수락 전/후 실패에서 호출 기록·재시도 방지.
- 정상 protected 결과와 기록 Replay, live provider 추가 호출 0회.
- await 중 계약 변경과 delegate 인자 변경에도 원래 계약·argument hash 보존.
- NSL 0.1/0.2에서 실제 compiler→NSO decode→Runtime의 분류 downgrade 거부,
  결과 Snapshot·호출 기록 0개, 원래 tool-call 계측 1회 보존.

[v0.1 ledger](../../requirements/nsl_v0_1_traceability.json)의 NSL-READ-004/007/008,
NSL-AUD-007/008/012/013, NSL-SEC-018에 TEST-PYH-03과 실제 selector를 추가했다.
기존 구현 Slice·status·SRS fingerprint·v0.1 CONDITIONAL을 보존했다.

권위 있는 명령은 이번 Slice에서 한 번 실행했다.

```bash
COVERAGE_FILE="$PWD/test/.coverage" .venv/bin/python tools/run_quality.py
```

**2,668 passed**, statement **99.29%** (11,019/11,098),
branch **98.12%** (3,648/3,718). architecture·performance·traceability/readiness·
v0.1/v0.2 certification gate도 통과했다. source/test 변경 후 추가 품질 실행이
필요한 미해결 실패는 없다.

원본 3100ccf의 별도 깨끗한 checkout에서 기존 Rust parity freeze 검사도 PASS다.
이는 동결 근거의 보존 확인이며 새 native coverage 수집·원격 artifact 재검증은 아니다.

## 6. Linux·Windows CI와 아티팩트

[CI run 49417303813](https://github.com/nurigitdev/2608_nsl/actions/runs/49417303813)의
head는 위 구현 commit과 같다. 두 host의 권위 있는 품질 명령과 Windows wheel
build/검증이 모두 성공했다. 각 환경에서 **2,668 passed / 0 failed**다.

| 환경 | CPython | Statement | Branch |
| --- | --- | --- | --- |
| 로컬 Linux | 3.12.3 | 99.29% | 98.12% |
| Linux CI | 3.12.16 | 99.28% | 98.09% |
| Windows CI | 3.12.10 | 99.30% | 98.14% |

- 검증 artifact ID: `16820332338`.
- 다운로드한 원본 ZIP SHA-256:
  `2fadc3f4c5b0a91fc6b28835ce952c2305bde9b7b33c4ef8a89b40764aaf8cb8`.
  GitHub의 advertised digest와 같고, 압축 내부 파일은 별도 다운로드한 파일과
  바이트 단위로 일치한다.
- CI wheel `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
  `8431a9391478a822202c1ab2e323c10b6bb65f393e09972d7ed2825553258eaa`.
  wheel의 65개 `nsl` 파일은 해당 commit의 Git blob 또는 기존 Windows
  LF→CRLF checkout projection과 대조했다. 원본 artifact/wheel은 변경하지
  않았으며 Git blob과의 raw byte 동일성을 주장하지 않는다. 이 checkout 표현은
  S01·S02에도 존재했고, 이번에 EOL 설정을 바꾸지 않았다.

원본 로그·artifact·로컬 보고서는 `reports/pyh-s03/`에 보존하고, 그 SHA-256과
job/step 결과·소스/시험/검증 입력 hash는 위 기계 판독 기록에 연결했다.
CI wheel은 이 Slice의 검증 산출물이며 새 release·Platform 설치·기존 admission
교체를 뜻하지 않는다. Rust coverage를 새로 측정한 결과로 사용하지 않는다.

## 7. 보존과 다음 범위

Oracle 28a949e·Core 8352c9e·parity lock·원본 코퍼스/스냅샷·dependency·version을
유지한다. Runtime의 공통 타입 정책·수치 제한·READ Replay completion 상태는
이번 Slice에서 확대하지 않았다.

R15-S02·S03 운영 acceptance 미완료, R15-S04 NOT_READY와 운영 접속·보호된
설정 참조 해석·설정 변경 금지를 유지한다. 다음은 PYH-S04이며 아직 착수하지 않았다.
