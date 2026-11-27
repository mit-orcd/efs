# Stage 3 bounded local measurement fixture

Purpose: P3-G/H/J accounting preparation. This runs production `raft.c` and
`raft_mem.c` with the synchronous transport prefix of `tests/test_raft.c`.
The fixture callback records committed applies; no product source is edited.
The application commands are two-byte opaque fixtures using current tag constants,
**not valid ticket encodings**. Ticket admission, host dispatch, disk persistence,
FUSE and scheduler latency are not exercised. Do not infer K13/K14 coverage.

```
python3 scripts/evidence/stage3/measurement.py --out /tmp/stage3-new-evidence
python3 scripts/evidence/p3j/p3j_windows.py < /tmp/stage3-new-evidence/p3j-input.json
python3 tests/test_stage3_measurement.py
```

Prerequisites: Python 3.9+, C compiler and this source checkout; no `libefs.a`,
daemons, cluster or privileges. C build deadline 60 s; fixture deadline 15 s;
maximum 4,096 records and 1 MiB input. `CC` and `EFS_TEST_CFLAGS` select compiler
and flags. Raw outputs are outside Git (or use ignored `artifacts/`); the output
directory must be new. Temporary build files clean up on exit. Retain evidence;
there is no pruning command or process-control/remote path.

`events.jsonl` retains exact stdout, `stderr.txt` exact diagnostic stderr,
`result.json` records their interpreted accounting plus source file hashes,
commit/dirty state, generated C hash, binary hash, compiler and exact build argv.
`p3j-input.json` can be fed directly to the existing analyzer. `failure.txt`
retains build/run failures, including compiler stderr. The generated binary is
scratch, reproducible from the source and recorded command (replace temporary
paths). No binary performance claim is made.

All records, including window markers and phase snapshots, are sequence checked;
a terminal event count and dropped count are mandatory. Missing, duplicated,
reordered, trailing, conflicting or truncated observations fail closed. Replica
apply callbacks deduplicate on `(group,index)` and must agree on term, tag and
fixture call identity. A call or accepted proposal is never counted as a commit.
The two J arrivals share a **harness-observed** queue window before submission;
this is not concurrent production admission. Opaque session/epoch/group labels
are emitted explicitly. The denominator is a declared synthetic 1 MiB, not bytes
written. Do not report its modeled reduction as an optimization result.

G samples use the real `write_prof.h` formatter with virtual durations. The
existing reducer preserves separate overlapping phases, cumulative quantile
bounds and no derived handoff or interval percentile. Source-bound does not
mean a live measured latency: `timing` labels these samples as virtual.

Metadata reuses P1 IOR runner field names (`tag`, `members`, `run`, `transport`,
`np`, `mounts`, `quota`, `efs_env`) but uses explicit in-process/no-mount values.
`p1_reference=null` and `performance_comparable=false` prevent this fixture being
represented as a frozen P1 run. No P1 runner is copied or changed. Live capture
must additionally pin the frozen candidate/build, topology/placement, workload,
phase, repetition, transport, features, I/O mode, observation overhead and loss,
with before/after run IDs. All live P1/private A/B/affected Stage 2/P3/P4 gates
are explicitly NOTRUN. The older ticket-owner RPC-call fixture remains useful
and intentionally unchanged.

The next [private G/H server capture](gh/README.md) prepares production source hooks; full-file correlation and all live gates remain NOTRUN.
