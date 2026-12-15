# PYH-S05 — native strict Ed25519 검증

작성일: 2026-12-15. 검증 ID: TEST-PYH-05.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `2a1f4260453509d316b0bc5d2d6b9c2695f4048e`.
검증된 구현: `4ad1a151a22bed4d4826366050331dab52388319`.
최종 근거: [기계 판독 검증 기록](python_hardening_s05_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P10만 수행한다.
PYH-S06 이후·새 NSL version·운영 접속/설치·기존 admission 교체는 포함하지 않는다.

## 1. 승인과 소유권

사용자는 [D04-A 결정안](python_hardening_s05_strict_ed25519_proposal.md)의
`PyNaCl==1.6.2` 추가·public key A/signature R의 prime-order 검증을 선택했다.
이는 Rust의 과거 승인을 Python 승인으로 대신한 것이 아니다.

[Ed25519 adapter](../../nsl/adapters/ed25519.py)만 native 검증을 소유한다.
Core/IR/Runtime과 공개 signer/verifier port에 PyNaCl 타입은 추가하지 않는다.
signer는 기존 cryptography 46.0.7을 유지하고 canonical signed bytes·seed/public
key/signature 형식·NSP-SIGNATURE-V1 domain·metadata Base64 처리는 변경하지 않았다.

registry constructor는 기존 nonempty key ID·32 raw bytes admission을 유지한다.
curve point 검증은 매 verify에서 수행한다. 약한 key가 map에 존재한다는 사실은
서명 검증 성공이나 package/publisher trust evidence가 아니다.

## 2. 검증·오류 계약

```text
algorithm·known key·bytes 입력·64-byte signature 경계
→ native A: canonical·curve·non-small-order·prime subgroup
→ native R: 같은 point 조건
→ VerifyKey.verify(message, signature)
→ 반환된 bytes가 원래 message와 같은지 확인
→ True
```

curve/scalar 연산이나 약한 키 blacklist를 NSL wrapper에서 구현하지 않는다.
native 서명 검증이 canonical S와 signature equation을 검사한다. prehash·key
변환·느슨한 verifier·자동 재시도는 추가하지 않았다.

검증 거부·native 기능 누락·backend 예외·예상 밖 반환은 False다. backend가
미설치되면 모듈 import가 실패하며 legacy 경로로 우회하지 않는다. key constructor의
backend 오류는 기존 ValueError의 고정 메시지로 정리한다. 실제 key/message/backend
원문을 공개 오류에 넣지 않는다.

[NspVerifier](../../nsl/nsp_verification.py)의 기존 False/예외→NSP_INVALID_SIGNATURE
매핑을 그대로 사용한다. 이 거부는 VerifiedNspPackage 반환·그 package의 trusted
artifact/evidence 발급 전에 발생한다. caller가 제공하는 다른 verifier port를
새로 구현하거나 기존 trust port/Runtime 권한 경계를 변경하지 않았다.

## 3. 고정 Oracle과 명시적 차이

원본 [생성기](../../rust/crates/nsl-package/tests/fixtures/generate_ed25519.py)를
고정 Oracle의 독립 archive와 수정 전 Python에서 각각 실행했다. 125개 전체
출력은 원본과 같았다. 원본 SHA-256은
`bc9f0a51a5d395d342e08704a2d6bee86b8caab6e5dc001ba3633af8d90699ba`다.

- 수정 후 **122개 원래 관측은 동일**하다. 정상 public key/signature bytes,
  signature message·metadata·16개 unused pad-bit 관측, 원래 입력 거부를 포함한다.
- 원래 이름이 고정된 **strict-weak-key 3개**만 True→False다. identity key에 대해
  빈 메시지·NSP 메시지·변경한 메시지를 거부하며 원본 fixture를 덮어쓰지 않는다.
- 추가한 [mixed-order fixture](../../tests/fixtures/python_hardening_s05_ed25519.json)는
  Oracle/OpenSSL과 point 사전 검사 없는 PyNaCl에서 서명 equation 검증에 성공한다.
  승인한 A의 prime-order 조건은 이 signature를 False로 거부한다. 이미 verifier가
  거부한 잘못된 signature만으로 subgroup 검사를 시험한 것이 아니다.
- [NSL 0.1/0.2 package 대조군](../../tests/fixtures/python_hardening_s05_packages.json)은
  독립 Oracle archive에서 생성했다. IR 1.0/1.1의 NSO·정상 signed package bytes와
  package hash는 같고, 원래 허용한 weak-key signed package는 두 버전 모두
  NSP_INVALID_SIGNATURE로 거부한다.

prime-order 정책을 동결 Dalek verify_strict와 모든 입력에서 같다고 주장하지
않는다. 정상 서명의 byte 보존은 원본 Oracle와, 원래 Rust cross-language gate가
묶은 동일한 bytes를 유지하는 근거다. 새 Rust native interop 실행이나 Rust
crypto 전체 재인증을 수행한 것으로 표현하지 않는다.

## 4. 공급망·플랫폼·패키징

[승인 입력 manifest](python_hardening_s05_dependency_review.json)는 PyNaCl 1.6.2의
공식 Linux x86_64 wheel 3개·Windows x86_64 wheel 1개의 전체 payload hash와
artifact SHA-256, sdist·검토한 native source hash를 고정한다. 이 manifest는
qualification 입력이며 실행 결과는 별도 보고서다.

공개 native API는 `nacl.bindings`/`nacl.signing`만 adapter에서 사용한다.
architecture allowlist는 이 두 import를 해당 파일에만 허용하며, Core/Runtime이나
다른 NSL 모듈에 nacl import를 전역 허용하지 않는다. cryptography range와 개발
pin은 그대로이며 PyNaCl만 새 필수 runtime/development dependency다.

로컬은 PyPI SHA-256을 확인한 manylinux_2_26/2_28 cp38-abi3 wheel을 설치했다.
전체 wheel payload와 실제 import한 package/native 파일을 비교하고 정상 point
허용·identity 거부·CVE-2025-69277 mixed-order 회귀 거부를 실제 native API로
확인했다. 버전 문자열 1.0.20만으로 패치 여부를 추정하지 않는다.

로컬 실제 NSL wheel도 별도 출력 경로에서 build/inspection하고 새 임시 target에
설치했다. isolated import가 해당 target의 NSL임을 확인한 뒤 정상 서명과 약한 키
거부 smoke를 통과했다. native 의존성은 위 qualification된 가상환경을 사용한다.
Platform 가상환경·보호된 설정·기존 승인 wheel은 변경하지 않았다.

wheel gate는 기존 cryptography 범위와 정확한 PyNaCl==1.6.2를 모두 요구한다.
누락·이전/다음 버전·느슨한 PyNaCl 범위를 거부한다. NSL wheel 자체는 기존처럼
pure Python이며 새 native backend는 선언된 dependency로 설치된다. NSL version은
0.2.1을 유지하며 이 wheel은 qualification 산출물이다. 유지보수 release version과
배포는 PYH-S19/별도 요청에 남긴다.

PyNaCl 1.6.2의 PyPI/OSV 조회는 advisory를 반환하지 않았다. 이는 해당 조회 결과와
upstream patch/source 검토이며 제3자 C 구현의 독립 audit·무취약 판정이 아니다.
기존 cffi/pycparser를 로컬에서 업그레이드하지 않았다. 실제 dependency version·
각 OS의 native binary/payload 근거는 실행 보고서에서 구분한다.

## 5. 시험·traceability·로컬 품질

[S05 회귀](../../tests/test_python_hardening_s05.py) **686개**를 추가했다.
원본 125개 관측, signature 단일 bit 변조 512개, 약한/비정규/noncurve/mixed-order
A/R, scalar S 경계, registry copy/alias·입력 경계, native 예외·기능/패키지 누락·
이상 반환, 실제 signed/forged NSP와 trust 발급 경계, wheel 의존성과 설치 backend
payload qualification을 포함한다. 값 검증은 공개 native API를 사용하며 production
코드에 곡선 산술을 추가하지 않는다.

NSL-SEC-011과 NSL-SIG-002/003/006에 TEST-PYH-05와 실제 selector를 연결했다.
기존 status·구현 Slice·SRS fingerprint와 v0.1 CONDITIONAL을 보존했다.

권위 있는 명령을 한 번 실행했다.

```bash
COVERAGE_FILE="$PWD/test/.coverage" .venv/bin/python tools/run_quality.py
```

**3,989 passed**, statement **99.29%** (11,054/11,133), branch **98.13%**
(3,664/3,734). architecture·performance·traceability/readiness·v0.1/v0.2 certification
gate도 통과했다. 로컬 native qualification과 pip check도 통과했다.

## 6. Linux·Windows CI와 아티팩트

[CI run 49538583008](https://github.com/nurigitdev/2608_nsl/actions/runs/49538583008)의
head는 위 구현 commit과 같다. 두 host의 품질 게이트·native qualification,
Windows NSL wheel build/inspection이 모두 성공했다. 각 환경에서
**3,989 passed / 0 failed**다.

| 환경 | CPython | Statement | Branch |
| --- | --- | --- | --- |
| 로컬 Linux | 3.12.3 | 99.29% | 98.13% |
| Linux CI | 3.12.16 | 99.28% | 98.10% |
| Windows CI | 3.12.10 | 99.30% | 98.15% |

실제 검증된 PyNaCl wheel은 로컬 glibc 2.31에서 manylinux_2_26/2_28,
Linux CI에서 manylinux_2_34, Windows에서 win_amd64다. 각각 승인된 전체 payload와
실제 import한 native 파일이 일치한다. 로컬·Linux·Windows 모두 PyNaCl 1.6.2,
cryptography 46.0.7, cffi 2.1.1, pycparser 3.12다.

정상 point 허용·identity 거부·mixed-order CVE 회귀를 각 host의 실제 native API로
확인했다. 두 CI job 로그의 qualification과 Windows artifact의 보고서는 일치한다.
manifest/policy fixture producer hash도 두 host에서 해당 Git blob과 같다.

- 검증 artifact ID: `16879586239`.
- 원본 다운로드 ZIP SHA-256:
  `b1cc1efcfcb31f2cadaa8b2ba8fda2de38bd5b985feb9d6c67e63aaba25a0676`.
  advertised digest와 같고 별도 추출 파일도 ZIP 내부 바이트와 일치한다.
- CI NSL wheel SHA-256:
  `27542a1af0e5a59fa1fa7b8bad6825de874f13cc810b47ef9bb9f7546d1f8b0f`.
- 로컬 NSL wheel SHA-256:
  `45d6f07131665568ad87ff39c1540af01af00c842615f1889e8d8608fcafb0c7`.

NSL wheel의 65개 파일을 해당 commit의 Git blob 또는 기존 Windows LF→CRLF
checkout projection과 대조했다. raw Git bytes 동일성이나 로컬/Windows wheel
동일성을 주장하지 않는다. artifact를 변경하거나 EOL 설정을 바꾸지 않았다.
기존 cryptography 범위와 정확한 PyNaCl 요구사항이 wheel metadata에도 포함된다.

원본 로그·관측·artifact·설치/로컬 smoke 근거는 `reports/pyh-s05/`에 보존하고,
그 SHA-256과 정확한 source/test/manifest·job/step은 위 기계 판독 기록에 연결했다.
CI NSL wheel의 Platform 설치·기존 승인 artifact 교체·새 유지보수 release는 없다.

## 7. 보존과 다음 범위

원본 3100ccf의 깨끗한 checkout에서 기존 parity freeze 검사는 PASS, 16개 gate
동결 근거를 확인했다. 이번 Python coverage를 새 Rust coverage로 표현하지 않는다.

Oracle 28a949e·Core 8352c9e·parity lock·원본 corpus/snapshot·기존 admission을
유지한다. R15-S02·S03 운영 acceptance 미완료, R15-S04 NOT_READY와 운영 접속·
보호된 설정 참조 해석·설정 변경 금지도 유지한다. PYH-S06 이후는 미착수다.
