"""Hash the R9 gate and its original R7/R8/R9 evidence; emit deterministic JSON."""
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[5]
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
WRITE='rust/crates/nsl-write/tests/fixtures/'
RUNTIME='rust/crates/nsl-runtime/tests/fixtures/'
paths=[WRITE+name for name in ('write-invocation-models-oracle.tsv','write-invocation-invocation-oracle.tsv','write-faults-oracle.tsv','write-outcomes-models-oracle.tsv','write-outcomes-records-oracle.tsv','write-outcomes-persistence-oracle.tsv','verification-models-oracle.tsv','verification-hashes-oracle.tsv','verification-normal-oracle.tsv','verification-exceptions-oracle.tsv')]
paths += [RUNTIME+name for name in ('controlled-runtime-base.json','controlled-runtime-oracle.tsv','controlled-runtime-manifest.json','approval-gate-manifest.json','controlled-write-gate-oracle.tsv','generate_controlled_write_gate.py')]
paths += ['rust/crates/nsl-integration/tests/fixtures/write-gate-manifest.json']
fixtures=[]
for path in paths:
 data=(ROOT/path).read_bytes();fixtures.append(dict(path=path,sha256=hashlib.sha256(data).hexdigest(),rows=len(data.splitlines())-1 if path.endswith('.tsv') else None))
manifest=dict(schema_version=1,gate_id='R9-GATE',oracle_commit=PIN,oracle_lock_sha256=hashlib.sha256((ROOT/'rust-transition/baseline/python-oracle-lock.json').read_bytes()).hexdigest(),cases=83,exact_scenarios=77,approved_exception_scenarios=6,independent_archive_generations=2,identical_bytes_and_sha256=True,profile='Full prefix/checkpoint/suspension/claim/resume/guard/reservation/requested/provider/outcome/verification/suffix; deterministic in-memory host adapters, no business I/O',approved_difference_ids=['R8-S01-SNAPSHOT-METADATA','R8-S03-CURRENT-PRINCIPAL-SCOPE','R8-S04-RESERVATION-DISPOSITION','R8-S05-DECLARED-CONTRACT-BINDING','R9-S04-ORIGINAL-CONTRACT','R9-S04-OBSERVATION-FRESHNESS','R9-S05-VERIFICATION-TERMINAL-STATUS'],comparisons=['result','semantic','events','writes','mutations','cleanups','verification','requested','outcomes','journal','requested_hashes','outcome_hashes','automatic_retry_allowed'],required_cases=['committed','not-committed','unknown-commit','duplicate','conflict','verification-verified','verification-failed','verification-unknown'],fixtures=fixtures)
print(json.dumps(manifest,ensure_ascii=False,indent=2))
