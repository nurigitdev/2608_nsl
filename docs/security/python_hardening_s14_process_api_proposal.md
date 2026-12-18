# PYH-S14 — 전체 process deadline·정리 계약 결정안

작성일: 2026-12-18. 상태: **APPROVED_A — 2026-12-18 사용자 승인**.
아래 재현·중지 설명과 “현재”는 승인 전 검토 시점을 뜻한다.
승인 후 구현·검증은 [S14 완료 기록](python_hardening_s14_process_deadline.md)을 따른다.
현재 소스: `3a72d21ac9575e38f68a63f90a55299756a67991`.
[수정 전 관측·해시](python_hardening_s14_review.json).

## 1. 재현과 중지 이유

원래 Oracle `28a949e`를 독립 archive 두 개로 내보내 원래 process 생성기를 실행했다.
56개 원본 관측(프레임 40·실제 spawn 6·설정 10)의 파일 bytes·SHA-256이 두 archive와
현재 Python 모두에서 원본과 같다. 원본 생성기·코퍼스·manifest를 수정하지 않았다.

현재 Python에서도 1,500ms 제한에 대해 결과를 보낸 뒤 non-daemon thread가 종료를
지연하는 합성 자식이 **3,164.57ms 뒤 COMPLETED**를 반환했다. 독립 Oracle 두 개는
각각 3,218.73ms와 3,217.96ms였다. 정상 대조군은 모두 제한 안에 완료했다.
이 측정은 local Linux·CPython 3.12.3의 합성 실행이며 Windows나 운영 실증이 아니다.

`process_isolation.py`는 poll에만 timeout을 주고, start/입력 직렬화·전달, recv_bytes,
join에는 남은 시간을 적용하지 않는다. CPython 3.12 spawn의 로컬 소스에서도 Linux의
pipe write와 Windows의 reduction.dump가 동기 start 경로에 있음을 확인했다.
부분 프레임 수신과 startup이 막히면 poll/join 인자만 고쳐서는 전체 lifecycle을 제한할
수 없다. Runtime 커널 밖의 감독 경계에서 진행 중인 작업·자식 소유권을 유지해야 한다.

현재 IsolatedProcessResult의 네 필드는 정리 실패·시간 초과·미수거 자식을 나타낼 수 없다.
ProcessIsolationError와 CLIIsolationError에도 해당 증거나 소유권 계약이 없다.
정리 예산과 반환/CLI 오류 경계를 정하는 것은 새로운 Python 공개 계약이다.

[개선 계획 §5](python_hardening_implementation_plan_v1_0.md)의 지침:

> 문서에 권장 방향을 제시하되 아직 Python 공개 API 변경을 확정하지 않는다.

같은 절은 기존 Rust 승인만으로 Python 변경을 자동 승인하지 않도록 정한다.
D01과 사용자의 “중요한 결정사항이면 중지” 조건에 따라 생산 코드 변경 전에 멈췄다.

## 2. 권장안 A — 별도 정리 예산·증거·명시적 소유권

1. 시작 직전의 monotonic 시각부터 입력 전달·완전한 프레임 수신·직접 자식 종료 확인까지
   하나의 execution deadline으로 감시한다. 정확히 deadline에 도달한 결과도 초과로 본다.
   늦은 payload는 공개하지 않고 기존 TIMED_OUT / ISOLATED_RUNTIME_TIMEOUT을 유지한다.
2. ProcessIsolatedRuntime에 선택적 keyword-only `cleanup_timeout_ms=5_000`을 추가한다.
   유효 범위는 1~2,147,483,647ms다. 실행 예산과 별도이며 기존 호출은 기본값을 쓴다.
   강제 종료·필요시 kill·reap·endpoint 정리의 실패가 이 예산을 무한히 늘리지 않게 한다.
3. IsolatedProcessResult의 기존 네 positional 필드를 유지한다. 선택적 keyword-only
   cleanup 관측과 미완료 시 opaque cleanup handle을 추가한다. 관측에는 startup 완료,
   자식 시작·종료 시도·수거 여부·raw exit code·정리 timeout·안전한 오류 종류를 보존한다.
   이 추가 metadata는 Python 반환 모델의 변경이며 dataclass 전체 투영에도 영향을 준다.
   기존 status/code/payload의 네 필드 투영과 정상 Job/Result JSON wire는 유지한다.
4. 제한 안에 정리를 끝내지 못하면 남은 startup/read/child를 해제했다고 표시하지 않는다.
   호출자에게 남은 handle의 소유권을 명시적으로 보존하고, 자원 정리를 이어가는 경로만
   제공한다. 막힌 Python 작업을 강제로 중단했다고 주장하지 않는다. 늦게 끝난 startup은
   target 진입 전에 deadline/취소를 검사해 만료 뒤 target을 의도적으로 시작하지 않는다.
5. CLI 어댑터도 cleanup 증거·handle을 조용히 잃지 않도록 연결한다. 기존 CLI status/code와
   정상 Result JSON은 유지한다. input/config의 기존 TypeError/ValueError와 제한 전 start
   실패의 ProcessIsolationError를 우선 재사용하고 새 NSL 진단 코드를 만들지 않는다.
6. cleanup 결과가 execution timeout을 COMPLETED/CRASHED로 덮지 않는다. 이미 제한 안에
   종료가 확인된 실행의 결과도 별도 cleanup 오류와 구분한다. execution/WRITE 자동 재시도와
   timeout·종료 코드에 의한 commit 추론은 0회다. 프로세스 트리 전체 sandbox는 범위 밖이다.

이 안은 원래 Oracle의 전체 lifecycle 허용 관측과 차이가 생긴다. Oracle·기존 Rust
parity lock을 바꾸지 않고 새 Python maintenance 관측으로 기록한다. 새 의존성이나 운영
포트를 추가하는 안이 아니며 감독 구현·표준 라이브러리 import는 구조 검토 후 해당 모듈에만
허용한다. 검증으로 입증하지 못하는 OS 선점·강제 수거를 보장한다고 표현하지 않는다.

## 3. 대안 B와 승인 후 검증

공개 결과를 네 필드 그대로 유지하려면 별도 상세 관측 API/host 경계를 설계하고, 기존
execute와 CLI가 정리 증거를 버리지 않도록 이전 규칙을 추가해야 한다. 단순히 마지막
정리 결과를 전역 변수에 저장하거나 무제한 join을 남기는 방식은 채택하지 않는다.
A안이 현재 호출 구조에 더 직접적이며 이 안을 권장한다.

확정 후에는 start/input/partial output/child exit 각각 deadline 직전·정확·직후,
누적 시간, 늦은 Ready, 성공 후 종료 지연, crash·malformed·oversize frame,
terminate/kill/reap/close 오류·정리 timeout·미수거 소유권을 검증한다. 실제 spawned 자식의
수거와 late target 진입 차단을 확인하고 정상 56개 원본 관측을 별도 대조한다.

전체 `.venv/bin/python tools/run_quality.py`, 기존 99% statement·98% branch 기준,
같은 구현 SHA의 Linux/Windows CI와 wheel 검증을 완료한 뒤 S14를 완료 판정한다.
현재는 생산 코드를 변경하지 않았고 S14 품질 게이트·커버리지·CI를 실행하지 않았다.
이전 S13 수치를 이번 검증 결과로 사용하지 않는다.

Oracle lock·parity lock·Cargo.lock과 운영 보류 파일의 hash를 확인했다.
R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 변경은 하지 않았다.
PYH-S15는 미착수다.
