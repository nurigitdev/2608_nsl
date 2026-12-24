# PYH-S19 — Python 0.3.0rc1 유지보수 후보 종합 검증

작성일: 2026-12-24. 검증 ID: TEST-PYH-19.
상태: **COMPLETE — 개발·격리 후보 및 Linux/Windows CI 검증 완료**.
기준 parent: `f1dde142d8752f7ac46269b83cf1387620523fdb`.
검증된 후보 source: `bb2900fac9e1088395f0106f075609b0928e8efc`.
최종 근거: [기계 판독 검증 기록](python_hardening_s19_verification.json).
사용자는 [D05 결정안](python_hardening_s19_release_proposal.md)의 배포 후보 0.3.0rc1을
승인했다. [선행 점검](python_hardening_s19_prerequisite_review.json)은 버전 선택 전 기록으로
보존하며, 실제 후보의 새 검증 결과와 구분한다.

## 1. 완료 범위와 호환성

S01~S18의 18개 완료 보고서·1,170개 NSL source hash·417개 검증 입력 hash를 각각의
qualified Git blob과 대조했다. 각 source/CI head·과거 Linux/Windows 결과·artifact metadata
연결도 일치했다. 이 검토를 과거 CI 재실행이나 모든 과거 artifact 재다운로드로 표현하지 않는다.

[호환성·호출자 이전 기록](python_hardening_s19_compatibility_notes.md)에 P01~P16·R01~R05와
각 완료 Slice를 연결했다. S02 준비 반환/실행 handoff, S03 catalog, S08 current_contract,
S10 original_request, S14 cleanup 소유권, S17 숫자 오류 등 외부 호출자의 이전을 명시한다.
기존 caller를 무변경 교체할 수 있는 버전이라고 설명하지 않는다.

0.3.0rc1은 Python distribution 후보 번호다. NSL source language 0.1/0.2·IR 1.0/1.1과
정상 NSO·계약·업무 hash를 새 배포 번호로 바꾸지 않는다. `nsl/_version.py`만 NSL package
소스에서 변경하며 기존 Core/Runtime/Compiler/adapter의 구현은 S18과 같다.

## 2. 후보 wheel과 설치 검증

기존 wheel_release.py의 build/inspect/checksum을 재사용한다. 후보 wheel과 .sha256은
`dist/python-hardening/0.3.0rc1/<qualified source SHA>/`에 생성한다. 기존 승인 wheel·Oracle
wheel·원본 corpus/CI artifact·bundle/admission은 덮어쓰지 않는다.

새 개발/CI 도구 verify_candidate_install.py는 candidate source SHA/NSL payload와 quality의
backend evidence를 먼저 대조한다. 품질 환경의 cryptography 46.0.7·PyNaCl 1.6.2 및 실제
cffi/pycparser 버전을 그대로 사용하며 의존성 업그레이드를 수행하지 않는다. PyNaCl은 S05의
승인된 wheel URL/digest를 사용한다. 다른 runtime wheel도 모든 비-metadata payload를
품질 환경의 설치 파일과 대조하고 다운로드 wheel SHA-256을 기록한다.

이미 존재하는 작업 디렉터리·증거 파일은 삭제/덮어쓰지 않는다. 별도 새 venv에 system site
packages 없이 설치하며, 설치 단계는 --no-index/--no-deps와 검증된 wheelhouse만 사용한다.
repo source 밖의 cwd와 -I로 nsl/nsl.api를 import하고 실제 경로가 해당 venv 안인지 확인한다.
metadata/root/API version·entry point·pip check·설치 payload와 wheel bytes 일치도 검사한다.
실패한 child 명령은 FAIL로 끝나며 이전 PASS 증거를 새 성공으로 보고하지 않는다.

Linux와 Windows의 기존 Python workflow에서 이 build/검사/설치 스모크를 모두 실행한다.
기존 NSL v0.2 품질 이름·99%/98% 기준과 승인 dependency/native qualification은 유지한다.
OS별 raw checkout line endings를 별도 대조하며 wheel bytes가 OS 간 항상 같다고 가정하지 않는다.

## 3. 결정·backlog와 보존

D01은 각 Slice에서 승인/기록한 Python 오류 매핑을 유지한다. D02의 새 준비·현재 계약·원래
요청 전달과 legacy fallback 금지, D04의 승인 native 검증을 유지한다. D05는 이번 rc1
개발·CI 후보에 한정하며 stable release·registry publish·Platform 설치/admission을 승인하지 않는다.

D03의 승인 summary float 금지·Audit 정수 전용 확대·Checkpoint/JSON/전역 한도 정책 등
별도 backlog는 이번 완료 조건에 추가하지 않는다. 동결 Rust와 모든 입력에서 동일하다고
주장하지 않고 Slice별 정상 일치/명시적 차이와 Python 공개 계약을 보존한다.

S19의 SRS 연결은 기존 NSL-TST-013/016/018/019/020·NSL-REL-001에 종합 검증 근거를
추가하는 것이다. 요구사항 원문/fingerprint·기존 상태·원래 Slice 배정은 바꾸지 않는다.
v0.1의 기존 2 PARTIAL·1 PLANNED와 CONDITIONAL도 유지한다.

Oracle 28a949e·parity lock·Cargo.lock은 보존한다. frozen 검증은 별도 원래 checkout에서
원래 verifier로 수행하며 maintenance 소스를 frozen과 동일하게 제출하지 않는다.
native/Rust 소스·dependency를 바꾸거나 새 Rust coverage를 측정하지 않는다.

R15-S02 INCOMPLETE·R15-S03 OPERATING_ACCEPTANCE_DEFERRED·R15-S04 NOT_READY를 유지한다.
운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치/admission 갱신·배포 tag·GitHub
Release·registry publish는 수행하지 않았다. 후보의 개발·격리 검증 완료와 운영 acceptance를 구분한다.

로컬 CPython 3.12.3의 첫 권위 있는 전체 quality에서 7,823개 테스트가 모두 통과했다.
Statement 11,658/11,737 = 99.33%, branch 3,892/3,962 = 98.23%다.
기존 threshold·분모·제외 정책을 유지한다. 별도 원래 checkout의 frozen verifier도
16개 PASS이며 이는 local frozen 자료 검증이다.

## 4. 최종 품질·wheel·설치 결과

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/51561715441)의 두 job도 같은 source SHA에서 success다.
세 환경 모두 7,823개 회귀가 통과했고 새 packaging 경계 시험은 23개다. Architecture
CERTIFIED·performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존 CONDITIONAL이다.

| 환경 | Python statement | Python branch | wheel 설치 |
| --- | ---: | ---: | --- |
| 로컬 CPython 3.12.3 | 99.33% | 98.23% | PASS |
| Linux CPython 3.12.16 | 99.32% | 98.21% | PASS |
| Windows CPython 3.12.10 | 99.34% | 98.26% | PASS |

로컬 후보 wheel:
`dist/python-hardening/0.3.0rc1/bb2900fac9e1088395f0106f075609b0928e8efc/nex_skill_language-0.3.0rc1-py3-none-any.whl`.

| 산출 환경 | SHA-256 |
| --- | --- |
| 로컬 | `f8af5ee8cab7ae4809a754875336d7f5ae98ccec5ecde6485e55807732b31be4` |
| Linux CI | `c8782e849239871c9d21888ca872926011347e2003abad7aaf30cf7b9a238201` |
| Windows CI | `7b826baeb0823dec945a93e771a67c31ab9534495ddbdb70cc785554afb08d72` |

로컬/Linux/Windows 각각의 설치는 별도 새 venv와 offline wheelhouse에서 수행했다.
실제 nsl/nsl.api import 경로·metadata/API version·entry point·pip check와 모든 비-metadata
runtime payload를 대조했다. repo checkout이나 system site packages를 설치 대신 사용하지 않았다.
두 CI artifact ZIP의 advertised digest·실제 다운로드 digest·전체 해제 파일도 일치한다.

로컬과 Linux CI의 wheel은 모든 추출 내용이 동일하고, 68개 항목의 ZIP external_attr
권한 metadata가 다르다. Windows의 65개 NSL 파일과 METADATA는 정확한 LF→CRLF
projection이며 RECORD는 그 raw 파일에 대해 검증했다. ZIP creator OS/권한도 다르다.
원본 wheel을 재작성하지 않고 환경별 정확한 SHA를 기록하며 하나의 cross-host binary
digest나 byte reproducibility를 주장하지 않는다.

이 후보는 배포 version·공개 Python 호출자 이전·승인된 강화 거부를 포함한다. 안정판
release/publish, 운영 노출 해결, Platform 교체나 Rust 운영 전환 완료를 뜻하지 않는다.
