# Private G/H server capture preparation

**PARTIAL tooling, not P3-G/H acceptance.** This is a bounded next server-side
measurement step. It does not implement full-file create/admit/PUT/publish/
settle/close correlation. There are no client lifecycle or cross-RPC identity
hooks. Per-file tag histograms and actual writer-blocked rounds remain null.
Never substitute these server waits for writer waits: fsync can kick settlement
without waiting for it; recovery/finisher/background work also commits entries.
See [ownership](../../../../docs/how-it-works/put-report-transfer.md) and
[evidence](../../../../docs/status/2026-11/stage3-gh-server-capture-20261126.md).

## Implemented boundary

[prepare.py](prepare.py) creates a new private archive from a clean committed
source tree and refuses changed/duplicate hook sites. Normal product source and
build defaults are untouched. The generated `raft_host.c` includes
[capture.h](capture.h), forces existing write phase measurement on, and adds:

- `host_apply` entry: real committed callback identity `(group,index,term,tag)`;
  includes no-ops and failed/retried applies. Commit does **not** imply successful
  application. Dedupe replicas and repeated callbacks; disagreeing term/tag fails.
- `wprof_add`: original per-phase elapsed microseconds, thread and observation
  time. Overlapping phases are separate and nonadditive. No aggregate subtraction,
  inferred scheduler handoff, or combined phase duration.
- `host_wait_verdict`: begin/end around the original function, including every
  failure return. These are only this server wait family, not every server wait
  and not client writer waits. Failed verdicts are preserved.

Records contain numeric identities only, no command bytes, filenames or contents.
The producer reserves at most 65,536 immutable slots (about 4 MiB static storage),
with at most 32 CAS attempts per reservation. Capacity/contention overflow is a
sticky loss flag. No event-path allocation, mutex or output; it does call the
monotonic clock and shared atomics. Constructor opens an exclusive mode-0600
output and touches rows before workers. Normal process exit writes a terminal
record; abnormal termination is incomplete evidence. A capture overlapping an
in-flight event at finalization is refused, not silently truncated. Output open
or write failure produces no acceptable stream. No ring reuse or overwrite.

[reduce.py](reduce.py) accepts at most 16 MiB/process and 64 supplied captures.
It checks sequence, complete boundaries, loss, types, phase ID/time, per-thread
clock order, wait pairs, source and session identities. It deduplicates committed
callbacks across supplied processes; exact hostname bytes (hex-encoded) plus PID identify processes. Repeated host/PID
within a session fails closed; use a fresh session for a restart.
It preserves phases per process, never compares clocks between hosts, and reports
population coverage and overhead as NOTRUN. A supplied subset is **not** a
complete cluster census. Empty/quiet captures can validate framing but prove no
workload coverage. Source binding hashes the complete git archive, producer and
generator; generated host/header hashes and exact commit are in the manifest.
Binary/compiler identity must also be recorded after the future Linux build. Hostnames must be unique in the admitted roster; hostname reuse is not a boot identity.

## Local validation (no daemon or cluster)

```sh
python3 tests/test_stage3_gh_capture.py
EFS_TEST_CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer' \
  python3 tests/test_stage3_gh_capture.py
/usr/bin/python3 tests/test_stage3_gh_capture.py  # macOS Python 3.9 lane
```

Eight tests: native two-thread duplicate committed callbacks and one server wait,
real source-spliced verdict-function returns with stub dependencies, native
capacity overflow, and negative removal/duplicate/reorder/truncation/conflict/
identity/schema/clock/wait/phase controls. The fixture has 32 slots and 11 events;
its overflow run attempts 100 events. Test compiler deadline 60 s and executable
deadline 10 s; catalogue ceiling 30 s (Linux calibration NOTRUN). `CC` and
`EFS_TEST_CFLAGS` apply to both fixture compiles. `GH_TEST_EVIDENCE=/new/path`
retains compact local metadata and raw controls outside Git. Temporary binaries
are automatically deleted. Full `raft_host.c` and daemon build on Linux, TSan,
real transport and actual workloads are NOTRUN.

## Prepare future parent-admitted measurement (does not run it)

Run from the committed tools tree. Pick a fresh session and output prefix for
each bounded private attempt; never instrument or restart an existing soak.

```sh
python3 scripts/evidence/stage3/gh/prepare.py \
  --out /tmp/efs-gh-private-source \
  --session p1-gh-attempt-001 \
  --output-prefix /data1/efs/evidence/p1-gh-attempt-001/server
```

The generator performs no build, remote access, process control or workload.
`/data1/efs/evidence/p1-gh-attempt-001` must already exist on each future admitted
Linux host. A bounded build example, only after parent admission on that host:

```sh
GH_BINDING=$(python3 -c 'import json; print(json.load(open("/tmp/efs-gh-private-source/gh-manifest.json"))["source_binding"])')
timeout 180s make -C /tmp/efs-gh-private-source -j2 efsd EFS_GIT_ID="gh-$GH_BINDING" \
  > /data1/efs/evidence/p1-gh-attempt-001/build.log 2>&1
sha256sum /tmp/efs-gh-private-source/efsd
cc --version
```

Retain the original timeout/build status even on failure; do not run a stale
binary. Record the hash/compiler output alongside the manifest. Parent must retain the generated manifest, exact build command and
compiler version, binary SHA-256, topology/daemon roster, source/build identities,
workload/size/quota/concurrency, transport, feature and I/O modes, run boundaries,
exit status and deadlines. Build the private archive using the already-admitted
P1 build procedure, preserving its build identity; this tool does not replace the
P1 runner. The per-process stream is `server.<pid>.jsonl` after normal exit.
Future invocation must be separately bounded by that runner's workload and stop
deadlines. Do not extend a run to avoid the capacity refusal.

Read-only reduction after collecting exact captures and checking the manifest:

```sh
python3 scripts/evidence/stage3/gh/reduce.py \
  --session p1-gh-attempt-001 --source <source_binding-from-gh-manifest.json> \
  /data1/efs/evidence/p1-gh-attempt-001/server.*.jsonl
```

Before interpreting latencies, pair instrumentation-disabled/enabled attempts of
the identical workload/source/topology and retain observation overhead and scheduler
traces. Observer costs include cache-line contention, phase clocks, forced existing
write-prof telemetry, output at exit and startup memory touching; do not subtract
a synthetic overhead estimate from samples. No overhead acceptance threshold is
invented here. Reducer PASS means framing/accounting only, never P1 comparability.

Do not declare H ready from this producer. Next required work is a loss-accounted
client lifecycle with FileID/session/epoch/ticket identity, explicit causal RPC to
committed-entry links (including multi-file batches), and actual writer wait
boundaries. Asynchronous settlement must remain linked to its ticket/file without
becoming a writer wait; background commits remain unassigned unless explicitly
linked. Refuse ambiguous/lost/restarted identity rather than infer from adjacency.
All frozen P1 repetitions/topologies, private A/B, affected Stage2 (K13/K14,
leader-change, slow follower, K1 stop, TSan) and P4 decisions remain NOTRUN.

Retain text records/hashes outside Git. Remove only newly generated private source
and build scratch after recording reproducibility; no cleanup command touches
live processes, stores, or prior evidence.
