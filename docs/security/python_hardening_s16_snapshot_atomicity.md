# PYH-S16 — Snapshot 저장 실패 원자성과 aware clock

작성일: 2026-12-21. 검증 ID: TEST-PYH-16.
상태: **COMPLETE — 로컬·Linux/Windows CI 검증 완료**.
기준 parent: `63c4aad6e377c0f7d00295bd7cea4360939c4663`.
검증된 구현: `463ef1d51af163d78212f79f1d9166f5943b5d9b`.
최종 근거: [기계 판독 검증 기록](python_hardening_s16_verification.json).
[개선 계획](python_hardening_implementation_plan_v1_0.md)의 R02·R03만 수행한다.
PYH-S17 이후·운영 전환·Platform 설치는 포함하지 않는다.

## 1. 구조 검토와 구현 범위

Audit의 InMemorySnapshotStore는 개발용 plaintext 값을, ProtectedSnapshotStore는 기존
보호 port를 통해 고분류 값을 보관한다. 두 저장소 모두 준비가 실패하기 전에 counter를
증가시켰다. ref expiry ISO 변환이 레코드 삽입 뒤 실패하는 경로도 있었다. _now는 tzinfo
존재만 확인해 실제 utcoffset()이 None인 malformed timezone을 허용했다.

두 저장소의 소유권·mutable state·clock/hash/copy/protection seam과 caller를 검토했다.
독립적인 동작 보존 refactor 없이 준비/commit 순서를 고친다. 기존 SnapshotStore port,
SnapshotRef의 다섯 필드, ID 접두사·6자리 최소 폭, 정상 bytes/hash, principal·scope·tenant·
ref metadata·독립 integrity 검증과 get/delete/purge 순서를 유지한다. 새 공개 예외·NSL code·
필수 인자·기본 보존기간·상한은 추가하지 않는다. 기존 ValueError/OverflowError와
SnapshotProtectionError, host callback 예외를 재사용하므로 별도 D01 오류 매핑 변경은 없다.

## 2. 준비 후 local commit

InMemorySnapshotStore는 reference hash·현재 clock 검증·expiry 산술·ISO text·detached copy·
integrity hash와 저장 레코드를 먼저 준비한다. protected adapter도 reference/integrity hash,
clock·expiry·ISO text를 먼저 계산하고 plaintext copy 또는 기존 seal port/반환 blob 검증과
레코드 준비를 끝낸다. 고분류 값에 새 Python deepcopy 요건을 추가하지 않는다. 복사는 기존
보호 port의 계약이며 hashable하지만 deepcopy 불가인 값도 해당 port가 지원하면 계속 저장된다.

```text
validate args → hash/clock/expiry/text/copy 또는 seal/record 준비
→ local commit lock → 다음 ID·SnapshotRef 준비 → record 삽입 → counter 갱신
```

clock·hash·copy·seal 같은 공급된 callback은 commit lock 밖에서 실행한다. ref 생성이나
기본 dict 삽입이 실패해도 counter를 먼저 소비하지 않는다. 정상 재시도는 다음 미소비 ID를
받고 기존 레코드는 그대로다. Lock은 이 두 저장소의 ID/record commit만 직렬화하며 다른
Audit 동작이나 모든 read/delete/purge의 thread-safety를 새로 보장하지 않는다. 두 모듈의
threading import만 architecture allowlist에 추가하고 생산 background thread는 만들지 않는다.

병렬 준비에 서로 다른 ID가 부여되는 것과 999999→1000000 이후 폭 증가, reentrant clock이
내부 put을 수행해도 deadlock 없이 두 ID가 순서대로 commit되는 것을 검증한다. 완료 순서를
업무 순서로 해석하지 않는다. Python counter에 새 정수 폭 제한은 도입하지 않는다.

## 3. clock·TTL과 기존 보안 경계

_now는 datetime·tzinfo·실제 utcoffset() 모두를 확인한다. naive·None-offset clock은 기존
"snapshot clock must return a timezone-aware datetime" ValueError로 거부한다. 잘못된 clock이
put/get/purge에서 반환되면 저장소의 기존 local state를 변경하지 않는다. offset callback 자체의
오류도 기존 Python 예외로 전파하며 code나 codeless 타입을 새로 만들지 않는다.

UTC·고정 offset·초/분수초 offset과 원래 ISO 표기를 유지한다. UTC로 정규화하거나 별도
named-zone/DST·숫자·전역 한도를 추가하지 않는다. 기존 Python calendar day 산술을 사용하고
civil/retention overflow는 기존 OverflowError다. 1µs 전 read는 성공하며 정확한 만료 시각과
1µs 뒤는 삭제 후 Expired, 다음 접근은 NotFound다. purge는 due record만 제거한다.

get/delete는 현재 verified principal·정확한 scope·두 tenant·참조 metadata를 먼저 검증한다.
권한 없는 요청은 clock에 도달하지 않고, authorized delete는 기존처럼 clock을 읽지 않는다.
동일 시각이라도 expiry 문자열 표기를 바꾼 ref는 metadata 불일치다. alternate hash material의
None과 False를 구분하고, 저장 값의 integrity hash를 reference hash와 독립적으로 검사한다.

## 4. 보호 port와 보장 한계

보호 adapter의 pure hash/clock/expiry/text 실패는 seal을 부르지 않는다. 다만 seal 수락 후
ACK 오류나 그 뒤의 로컬 할당/삽입 실패에서는 외부 port 효과가 남을 수 있다. 예외를 받은
caller의 local counter/items는 보존하지만 외부 KMS/blob 상태를 rollback했다고 주장하지
않는다. 기존 port에는 이를 위한 transaction/abort 계약도 없으며 자동 seal 재시도는 없다.
시험 Vault의 수락 후 오류 사례는 이 차이를 의도적으로 드러낸다.

이 보장은 각 put의 local 상태와 정상 Python dict/객체 동작에 대한 것이다. 주입 callback이
직접 일으키는 별도 store/외부 상태 변경, 프로세스 종료·비동기 중단이나 운영 DB 분산
transaction을 되돌리는 보장이 아니다. 메모리 plaintext store·모의 Vault를 운영 암호화·
내구성·secure erase·실제 WRITE acceptance의 근거로 사용하지 않는다.

## 5. 고정 Oracle 대조

Oracle 28a949ec96581cbdc52c8133527b23bb5b72ee0a의 독립 archive 두 개에서 원래
Snapshot 생성기를 그대로 실행했다. 156개 TSV 관측의 전체 bytes·SHA-256이 두 archive와
수정 전 Python 모두에서 원본과 같다. 원본 생성기·코퍼스·manifest는 보존한다.
수정 후에도 같은 생성기를 source/expectation 수정 없이 실행한다.

| 원래 관측 | 수정 후 |
| --- | --- |
| 147개 일반 사례 | 전체 행 bytes 동일. 분류/값·hash material·접근 권한·ref 변조·timezone·TTL·delete/purge·civil/leap 경계 포함 |
| awareness 1개 | utcoffset=None을 Clock/ValueError로 거부하고 retry ID 1을 사용 |
| atomicity 8개 | 기존 hash/clock/overflow 오류 종류는 유지하고 실패 전 counter/items 보존, retry ID 공백 제거 |

atomicity 8개는 naive clock, expiry/day overflow, 4,301자리 값/hash-material의 hash 실패와
기존 레코드가 있는 조합이다. 기존 레코드의 hash·ref·조회 결과는 유지한다. 이 ID 공백을
중복 업무 WRITE나 저장 손상의 증거로 확대하지 않는다. protected adapter는 고유 ID 접두사와
SnapshotProtectionError를 가진 기존 별도 경계이며 메모리 corpus와 wire가 전부 같다고
주장하지 않는다. 별도 typed/fault/normal 대조로 검증한다.

추가 경계는 두 adapter의 plaintext/sealed 모드, hash 1/2단계·clock·copy·ISO text·record/ref
할당·dict 삽입·seal 전/수락 후/잘못된 blob, 빈/기존 레코드, 정상 retry·권한
검사·TTL −1/0/+1µs·정상 offset 보존, 최대로 표현 가능한 retention의 직전/정확/초과,
reference/integrity 분리·detached 복사·reentrant/동시 준비를 포함한다.

## 6. 품질·동결·운영 보류

첫 전체 실행은 7,116 passed / 3 failed였다. 새 delete-before-clock 시험의 principal에
필요한 nsl:snapshot:delete를 누락한 fixture 오류였다. 삭제 권한을 명시한 두 번째 전체
실행은 7,119 passed / 실패 0건이며 statement 99.31%·branch 98.20%다. 생산 권한 검사나 기준을 완화하지 않는다. 기존 99% statement·98% branch와
분모·제외 정책을 유지했으며 Linux/Windows CI도 같은 구현 SHA에서 통과했다.


| 환경 | 통과 테스트 | Statement | Branch |
| --- | ---: | ---: | ---: |
| 로컬 CPython 3.12.3 | 7,119 | 99.31% | 98.20% |
| Linux CPython 3.12.16 | 7,119 | 99.30% | 98.18% |
| Windows CPython 3.12.10 | 7,119 | 99.32% | 98.23% |

[Linux/Windows CI](https://github.com/nurigitdev/2608_nsl/actions/runs/50694957433)의 두 job 모두 success다.
Audit와 protected snapshot 모듈은 로컬 statement/branch 100%다. architecture CERTIFIED·
performance PASSED·v0.2 CERTIFIED이며 v0.1은 기존 2 PARTIAL·1 PLANNED를 남긴
CONDITIONAL이다. S05 native crypto qualification도 각 환경의 승인 wheel·native 파일
hash와 일치했다.

Windows CI의 `nex_skill_language-0.2.1-py3-none-any.whl` SHA-256:
`3fee1bce09a773f3d1f0c705907786b4a8034add3d5a1efda5aff609eee98ec6`.
artifact ZIP의 advertised digest와 실제 다운로드 SHA-256, 해제한 파일 전체를 대조했다.
wheel의 65개 NSL 파일도 구현 Git blob 또는 정확한 LF→CRLF checkout projection으로
대조했다. 원시 bytes 전체가 Git과 같다는 주장은 하지 않는다. 이 wheel은 CI 검증용이며
유지보수 release·Platform 설치·기존 admission 갱신은 하지 않는다.

고정 verifier 3100ccf58ff70658e3bc08f4670af2f9895ad8ae의 별도 checkout에서 16개
frozen 게이트 PASS를 확인했다. local frozen 자료 검증이며 원래 release artifact나 live
GitHub를 다시 검증했다는 뜻은 아니다. 새 Rust coverage를 수집하지 않는다.

Oracle·parity lock·Cargo.lock·동결 Rust Core·운영 보류 파일을 보존한다.
R15-S02 INCOMPLETE, R15-S03 OPERATING_ACCEPTANCE_DEFERRED, R15-S04 NOT_READY다.
실제 운영 접속·보호된 설정 참조 해석·설정 변경·Platform 설치·admission 갱신은 없다.
PYH-S17은 미착수다.
