# PYH-S05 — strict Ed25519 backend·검증 정책 결정안

작성일: 2026-12-15. 검증 ID: TEST-PYH-05.
상태: **APPROVED_DECISION — 사용자 D04-A 선택**.
기준 parent: `2a1f4260453509d316b0bc5d2d6b9c2695f4048e`.
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 P10과 D04만 검토한다.
사용자는 PyNaCl 추가와 prime-order 검증 적용을 명시적으로 선택했다.
아래는 승인 전 검토 기록이며, 구현·플랫폼 검증 결과는
[완료 기록](python_hardening_s05_strict_ed25519.md)에서 구분한다.
기계 판독 근거는 [S05 검토 기록](python_hardening_s05_review.json)에 있다.

## 1. 소유권과 수정 전 관측

[Ed25519 adapter](../../nsl/adapters/ed25519.py)가 signer와 raw-key registry를
소유한다. Core/Runtime에 crypto backend 타입은 노출되지 않는다. 현재 constructor는
nonempty key ID·32 raw bytes를 받고, verify는 알려진 algorithm/key·bytes/64-byte
signature를 확인한 뒤 cryptography의 Ed25519PublicKey.verify를 호출한다.

[NspVerifier](../../nsl/nsp_verification.py)는 verifier의 성공이 정확히 True인지
확인하고 false/예외를 기존 NSP_INVALID_SIGNATURE로 거부한다. 성공 전에는
VerifiedNspPackage를 반환하지 않는다. registry 구성 자체는 package/publisher
trust evidence가 아니다.

현재 CPython 3.12.3·cryptography 46.0.7·OpenSSL 3.5.6에서 원본 재현을 확인했다.
고정 Oracle의 독립 git archive와 현재 Python에서 기존 생성기를 각각 실행했으며
**125개 전체 출력이 원본 fixture와 바이트 단위로 일치**했다.

- 원본: [ed25519-oracle.tsv](../../rust/crates/nsl-package/tests/fixtures/ed25519-oracle.tsv).
- SHA-256: `bc9f0a51a5d395d342e08704a2d6bee86b8caab6e5dc001ba3633af8d90699ba`.
- identity public key·R=identity/S=0 signature가 빈 메시지, NSP 서명 메시지,
  변경한 메시지에서 모두 True다. 원본의 3개 strict-weak-key 관측을 덮어쓰지 않았다.
- 이는 약한 키가 trusted registry에 설정된 경우의 문제다. 정상 생성된 trusted
  key를 우회하거나 실제 운영 침해를 재현한 것으로 확대하지 않는다.

## 2. 기존 backend만 유지하는 방안의 한계

[cryptography 46.0.7 공개 API](https://cryptography.io/en/46.0.7/hazmat/primitives/asymmetric/ed25519/)에는
`verify(signature, data)`와 raw-key 생성 API가 있고 strict 선택 인자나 일반적인
point/subgroup 검증 API는 없다. adapter의 32-byte admission과 signature 길이
확인만으로 원래 weak-key 관측을 거부할 수 없었다.

특정 identity 키의 blacklist, 일부 encoding의 수동 목록, 자체 Edwards 곡선
산술 또는 cryptography/OpenSSL private binding 사용은 채택하지 않는다.
cryptography 업그레이드만으로 이 요구가 해결됐다고 가정하지도 않는다.

## 3. 권장안 A — PyNaCl 1.6.2의 공개 native API 사용

**사용자가 선택한 A안이다.** 새 필수 runtime dependency
`PyNaCl==1.6.2`를 추가하고 기존 cryptography signer/서명 바이트는 유지한다.

검증 경로는 다음과 같이 구성한다.

1. 기존 algorithm·key ID·입력 bytes/길이 거부 계약을 유지한다.
2. PyNaCl의 공개 `crypto_core_ed25519_is_valid_point`로 public key A와 signature의
   R을 각각 검사한다. canonical curve point·작은 차수가 아님·prime-order subgroup
   조건을 모두 요구한다. NSL wrapper에서 곡선 산술은 구현하지 않는다.
3. 공개 `VerifyKey.verify(message, signature)`로 완전한 Ed25519 검증을 한다.
   scalar S canonical 검증도 backend가 수행한다. prehash/context/key 변환은 없다.
4. 검증 실패는 기존 False, NSP 경계에서는 NSP_INVALID_SIGNATURE를 유지한다.
   필수 backend/API가 없으면 안전하게 실패하고 기존 permissive 검증으로
   fallback하지 않는다. key/message/backend 원문은 공개 오류에 넣지 않는다.

API 근거는 [PyNaCl point binding](https://github.com/pyca/pynacl/blob/1.6.2/src/nacl/bindings/crypto_core.py),
[VerifyKey 구현](https://github.com/pyca/pynacl/blob/1.6.2/src/nacl/signing.py),
[libsodium point 검증 계약](https://doc.libsodium.org/advanced/point-arithmetic)이다.

### registry와 동결 Rust의 구분

constructor의 raw 32-byte admission은 Oracle/Rust처럼 보존하고 실제 point
유효성은 매 verify에서 요구하는 안을 권장한다. 약한 key가 map에 존재해도
서명 검증 성공·Verified package 생성으로 이어지지 않는다. 실제 운영 key
registry를 조회·수정하지 않는다.

prime-order subgroup 검사는 별도 정책 결정이다. 동결 Rust의
[verify_strict source](https://docs.rs/ed25519-dalek/3.0.0/src/ed25519_dalek/verifying.rs.html)는
small-order 검사와 signature equation을 사용한다. 이를 새로운 libsodium point
조건과 모든 입력에서 동일하다고 가정하지 않는다. mixed-order·noncanonical
사례를 추가 maintenance 관측으로 기록하고, A안 선택은 이 추가 거부 정책을
함께 채택하는 것으로 명시한다. 정상 생성 키/서명·기존 signed bytes는 계속
대조하고 예상 밖 정상 차이가 나면 멈춘다. Oracle·parity lock은 재동결하지 않는다.

### 의존성과 공급망의 현재 확인 범위

[PyPI 1.6.2 release](https://pypi.org/project/PyNaCl/1.6.2/) metadata와 공식 artifact를
내려받아 advertised SHA-256을 확인했다. 설치하거나 실행하지는 않았다.

| 후보 | 공식 파일 SHA-256 |
| --- | --- |
| Linux cp38-abi3 / manylinux_2_26·2_28 x86_64 | `8a66d6fb6ae7661c58995f9c6435bda2b1e68b54b598a6a10247bfcdadac996c` |
| Windows cp38-abi3 / win_amd64 | `62985f233210dee6548c223301b6c25440852e13d59a8b81490203c3227c5ba0` |
| sdist | `018494d6d696ae03c7e656e5e74cdfd8ea1326962cc401bcf018f1ed8436811c` |

metadata는 Python >=3.8·CPython 3.9+에서 cffi>=2.0.0·Apache-2.0을 선언한다.
현재 cffi 2.1.1은 선언 범위를 충족한다. ABI/tag상 Python 3.12·glibc 2.31
환경의 검토 후보가 있지만 실제 동작은 아직 검증하지 않았다. 다른 Linux wheel
변형의 digest도 동반 기록에 남겼다. Windows wheel의 실행 검증은 아직 없다.

[공식 changelog](https://pynacl.readthedocs.io/en/latest/changelog/)는 1.6.2가
libsodium 1.0.20-stable의 2025-12-31 build로 CVE-2025-69277을 수정했다고 기록한다.
다운로드한 sdist에서도 subgroup 검사 구현을 확인했다. 버전 문자열 1.0.20만으로
패치 여부를 판단하지 않으며, 채택 후 실제 사용하는 wheel의 native 동작을
해당 회귀 입력으로 검증해야 한다. 시스템 libsodium·미검토 source build는 검증된
binary와 같은 근거로 취급하지 않는다.

PyPI/PyNaCl 1.6.2에 대한 OSV 조회는 advisory를 반환하지 않았다. 이는 해당
package/version의 조회 결과이며 native libsodium 전체 audit·모든 의존성의
무취약 판정이 아니다. 정확한 query/response·source/artifact hash는
`reports/pyh-s05/`에 보존했다. backend 설치와 전체 공급망·실행 검증은 미완료다.

## 4. 대안 B — 동결 Dalek strict 동작의 별도 Python binding 설계

Rust strict와 같은 허용 집합을 우선하려면 동결 verifier를 호출하는 별도 native
binding·Python wheel 경계를 설계할 수 있다. 자체 곡선 산술은 피할 수 있지만
새 binding/build dependency·Linux ABI·Windows 배포 경계가 필요하며 현재 NSL
wheel에 이미 포함돼 있지 않다. 이 대안도 추가 설계/승인이 필요하고, 기존 Rust
bundle/parity lock의 단순 교체로 처리할 수 없다.

## 5. 중지 근거와 승인 후 검증

[계획서 D04](python_hardening_implementation_plan_v1_0.md#5-구현-전에-확정할-계약-결정)는
“S05 코드 변경 전, dependency 변경이면 공급망 검토 포함”으로 backend와 키
검증 방안을 확정하도록 한다. §8은 새 dependency·정책 변경을 중지 조건으로
정한다. 권장안 A는 **새 필수 의존성과 추가 subgroup 거부 정책**을 도입하므로
승인 전에는 생산 소스·dependency·SRS/traceability를 수정하지 않고 선택을 확인했다.

선택 후 PYH-S05만 이어서 아래를 수행한다.

- 후보 설치·정확한 dependency/wheel/native 근거와 adapter 한정 architecture 검토.
- 원본 125개 관측·정상 cross-language bytes, 약한 A/R·malformed/noncanonical
  encoding·S 경계·변경 메시지·512개 signature bit mutation과 backend 장애 시험.
- 실제 NSP 검증 실패와 Verified package/artifact·trust evidence 발급 차단,
  기존 정상 서명 package·WRITE trust 대조군, 기존 오류 code 유지.
- NSL-SEC-011·NSL-SIG-002/003/006 traceability와 권위 있는 전체 Python 품질 게이트,
  statement/branch coverage 각각 소수점 두 자리, 정확한 구현 SHA의 Linux/Windows CI.
- 새 maintenance version/Platform 설치는 S19/별도 요청에 남기고 기존 version의
  qualification wheel을 승인 artifact 교체로 사용하지 않음.

승인 전에는 S05 품질 게이트·새 coverage·CI를 실행하지 않았다. 이후 결과는
위 완료 기록을 따르며 S04 수치를 S05 측정으로 재사용하지 않는다.
Oracle 28a949e·parity lock·Rust Core 8352c9e와
R15-S02·S03 운영 acceptance 미완료, R15-S04 NOT_READY를 보존한다. 운영 접속·
보호된 설정 참조 해석·설정 변경은 없으며 PYH-S06 이후도 미착수다.
