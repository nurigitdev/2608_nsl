# PYH-S19 — 유지보수 후보 버전·wheel 결정안

작성일: 2026-12-24. 검증 ID: TEST-PYH-19.
상태: **APPROVED_0.3.0rc1 — 2026-12-24 사용자 승인**.
아래 중지·제안 설명은 승인 전 검토 시점이며 실제 수행 결과는 후보 종합 기록을 따른다.
검토 source: `f1dde142d8752f7ac46269b83cf1387620523fdb`.
[선행 근거 점검](python_hardening_s19_prerequisite_review.json)과
[호환성·호출자 이전 초안](python_hardening_s19_compatibility_notes.md)을 따른다.
version·생산 코드·CI·기존 테스트·SRS/traceability는 아직 변경하지 않았다.

## 1. 이미 확인한 S19 선행 조건

S01~S18의 완료 보고서 18개를 각 검증된 commit과 대조했다. 기록된 NSL 소스 hash
1,170개와 검증 입력 hash 417개가 해당 Git blob과 모두 일치한다. 각 보고서의 CI head는
검증된 source SHA와 같고 기록된 Linux/Windows 결과·coverage 기준도 통과 상태다.
source commit의 이력 연결·artifact metadata digest의 일관성도 확인했다.

현재 65개 NSL 파일은 S18의 검증된 소스와 같다. Oracle lock·parity lock·Cargo.lock과
운영 보류 자료의 hash도 S18 기록과 일치한다. 이 점검은 기록과 local Git의 대조다.
18개 과거 CI를 새로 실행하거나 artifact를 전부 다시 내려받았다는 뜻은 아니다.
새 후보 버전의 quality/CI·wheel build/install 결과로 과거 기록을 대신하지 않는다.

## 2. D05에서 멈춘 이유

[계획 §5/D05](python_hardening_implementation_plan_v1_0.md)는 다음을 정한다.

> 새 유지보수 버전 후보(예: 0.2.2)의 compatibility/release note·배포 식별자를 확정

적용 시점은 “S19의 패키징 전에 확정”이며, 현재 0.2.1 승인 wheel을 덮어쓰지 않도록
정한다. S01도 새 version·배포 식별자를 후속 결정으로 남겼다. 기존 Slice 수행 승인이
아직 선택하지 않은 배포 버전을 자동 확정하지 않으므로 이 지점에서 멈췄다.

현재 `_version.py`는 0.2.1이며 pyproject는 이를 단일 버전 소스로 사용한다.
S02/03/08/10은 반환형·필수 keyword 등 공개 Python API 이전을 요구하고, S14/17은
결과/오류 처리도 바뀐다. 이 후보를 이전 API와 무변경 호환인 패치라고 설명할 수 없다.

## 3. 권장안 A — 배포 후보 0.3.0rc1

Python 배포 버전만 **0.3.0rc1**로 선택한다. 공개 Python API 이전이 있는 새 후보임을
버전과 위 호환성 문서에 함께 표시하는 방향을 권장한다. 이 번호는 NSL source language
0.3이나 새 IR을 뜻하지 않는다. NSL 0.1/0.2·IR 1.0/1.1·동결 Oracle/Rust는 유지한다.

예상 wheel 이름은 `nex_skill_language-0.3.0rc1-py3-none-any.whl`이다.
실제 파일 SHA-256과 qualified source SHA·dependency/native 검증 식별자는 build 이후
별도 manifest에 기록한다. 아직 파일이나 예상 digest를 생성·확정하지 않았다.
rc1은 이번 개발/CI 검증 후보의 식별자이며 stable release·registry publish 승인이 아니다.

## 4. 대안 B — 유지보수 계열 후보 0.2.2rc1

배포 버전을 **0.2.2rc1**로 선택할 수 있다. 계획서의 0.2.2 예시는 확정값이 아니지만
0.2 계열 maintenance 번호를 유지하려는 선택에 해당한다. 예상 wheel 이름은
`nex_skill_language-0.2.2rc1-py3-none-any.whl`이다.
이 선택에서도 공개 Python API 이전·거부 동작 차이는 동일하게 명시해야 한다.
버전 번호 선택이 기존 host 호출의 호환성을 되돌리거나 legacy fallback을 허용하지 않는다.

## 5. 두 안에 공통인 wheel·검증 계약

후보는 전용 경로 `dist/python-hardening/<선택 버전>/<qualified source SHA>/`에 만들고
`.sha256` 및 source/dependency/검증 식별자와 함께 기록한다. 기존 승인 wheel·Oracle wheel·
원본 CI artifact·bundle/admission은 덮어쓰거나 같은 version만으로 동등하게 취급하지 않는다.
일반 build 도구의 --output-dir을 재사용할 수 있으며 새 패키징 프레임워크는 필요하지 않다.

현재 workflow는 Windows에서 wheel build/inspect를 하고 Linux에서는 quality를 실행한다.
`wheel_release.py` 자체는 후보를 새 venv에 설치하는 스모크를 수행하지 않는다.
따라서 S19의 build/install 완료를 기존 step 이름만으로 판정하지 않는다. 선택 후에는
개발/CI 전용 환경에서 두 OS의 build·검사·별도 venv 설치 스모크를 수행하고, 실제 설치
위치·metadata version·nsl/nsl.api version·entry point와 native dependency 근거를 확인한다.
repo checkout을 import해서 설치 시험이 우회되지 않도록 source 경로 밖에서 확인한다.

변경할 위치는 단일 `_version.py`, version을 고정한 packaging 시험, candidate 출력·upload
경로와 설치 스모크를 연결하는 기존 Python workflow, README·후보 문서/manifest다.
기존 NSL v0.2 workflow 이름은 지원 언어/품질 경계를 나타내므로 배포 버전과 혼동하지 않는다.
현재 workflow의 고정 0.2.1 wheel 경로를 후보 버전과 함께 대조하고, runtime dependency
cryptography>=46.0.7,<47.0.0·PyNaCl==1.6.2 및 승인된 native 검증은 유지한다.
README의 설치 예제·PyNaCl 요구사항도 후보 문서와 일치시킨다.

이후 프로젝트 `.venv`의 권위 있는 전체 quality 한 번과 Python statement/branch를
확인하고, 정확한 candidate source SHA의 Linux/Windows CI·wheel SHA-256·설치 결과를
기록한다. 정상/변경 차등 매핑·D01~D04의 완료/미채택 정책·SRS 연결을 모아 후보 보고서를
작성한다. native/Rust 변경 없이 동결 Rust 검증은 원래 별도 checkout에서 수행한다.

## 6. 현재 상태와 보류 범위

현재는 D05 결정 전이다. 새 version·wheel·source/test/CI 변경, 새 quality/coverage/CI,
commit/push를 수행하지 않았다. S19는 미완료다. 과거 S18의 7,800개 통과나 coverage를
S19 후보의 새 검증 결과로 사용하지 않는다.

두 안 모두 운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 갱신,
registry publish·GitHub Release·배포 tag 생성은 포함하지 않는다.
R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY를 유지한다.
