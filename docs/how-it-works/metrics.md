# Phase metrics

Branch `devel-metrics` adds process-local phase metrics for diagnosing where
filesystem time goes. These are **inclusive aggregate observations**, not a
cross-host distributed trace or an application durability oracle. They never
change admission, retries, synchronization, quorum or deadlines.

## Enable and collect

Set these independently for each daemon and FUSE process before startup:

```sh
EFS_METRICS=sampled EFS_IO_STATS=counters \
EFS_METRICS_PATH=/tmp/efs-node1-metrics.json ./efsd ...
```

Use a distinct **new** file for every process/run. With collection on, existing
paths are refused, including symlinks (with `EFS_METRICS` off the path is not
opened); parent directories must exist. Files are private0600. The
optional reporter rewrites one bounded JSON snapshot (under16KiB), once per
second, on a separate thread. It does not fsync or append an ever-growing log.
No reporter or file is created without a path. Missing/stale files are not
zero-work evidence. A process crash can leave an incomplete snapshot; retry a
concurrent parse and retain selected snapshots outside the live file for history.
The file is monitoring state, not durable evidence or an acceptance receipt.

```sh
python3 scripts/metrics_report.py /tmp/efs-node1-metrics.json
python3 scripts/metrics_report.py later.json --before earlier.json --json
```

Interval comparison refuses different process identities/configurations,
non-increasing timestamps and inconsistent/reset counters. Take copies with a
successful JSON parse, not an assumed atomic filesystem read. Output includes
PID, process-start monotonic time, observation time, collection mode, sample
cadence and thread-capacity loss. These fields distinguish local restarts;
never compare monotonic timestamps between machines.

| Setting | Cost and meaning |
| --- | --- |
| `EFS_METRICS=off` (default) | No phase clocks, registration, allocation, histogram updates or reporter. Only disabled begin/end branches remain. |
| `EFS_METRICS=counters` | Completion counts only; no per-operation phase clocks or histograms. |
| `EFS_METRICS=sampled` | Counts all completed scopes; times first and every64th invocation of each stage per thread. Two clock reads per sampled scope. |
| `EFS_METRICS=full` | Times every scope and fills histograms; explicitly opt-in diagnosis. |
| `EFS_IO_STATS=full` (existing default) | Existing I/O counts, bytes, errors and timing, now merged in local batches. |
| `EFS_IO_STATS=counters` | I/O counts, bytes, errors; no I/O measurement clocks. Latency fields are unavailable/zero, not evidence of zero latency. |
| `EFS_IO_STATS=off` | Disable those I/O measurements and updates. Functional scheduling/GC clocks remain active. |

Modes are startup-only. Invalid values refuse daemon/FUSE startup. For a low-cost
production profile use phase `counters` (or `off`) and I/O `counters`. Existing
legacy `EFS_RPC_PROF`, `EFS_WRITE_PROF`, `EFS_READ_PROF`, `EFS_BATCH_OBS`, debug,
trace, `--perf` and `--strace` controls remain independent, normally disabled.
Do not enable those while assuming the new phase mode disables them. The
[settings inventory](settings.md#observability-and-trace-efsd-efs-fuse) lists them.
This change does not claim to eliminate every diagnostic clock or shared
counter in EFS; protocol/admission accounting is not disabled as if it were
optional telemetry.

## Follow the latency

| Stage | Boundary and interpretation |
| --- | --- |
| `fuse.read`, `fuse.write`, `fuse.fsync` | FUSE callback entry through reply/return, including refusals. Includes nested client work; excludes kernel queueing before callback and requests served from kernel cache. |
| `client.read`, `client.write`, `client.flush` | Named client library read/write and per-inode dcache flush. A write completion is not necessarily durable. Zero-copy reads can bypass `client.read`. |
| `client.metadata_rpc` | Shard RPC including its retries and receipt-resolution continuation. Does not cover every data-plane or dual-voter RPC. |
| `client.rpc_pool` | Connection/route acquisition on each shard attempt. |
| `client.rpc_send` | Send attempt (including failed/no-connection attempts). |
| `client.rpc_reply_wait` | Receive wait: server work plus transport/scheduling, not network latency alone. |
| `server.writer_submit` | Admission, queue, execution and resumption, inclusive. |
| `server.writer_run` | Actual writer job execution; nested within submit across worker threads. |
| `server.propose` | Leader proposal path including its local synchronization/waits. |
| `server.verdict_wait` | Wait for the applied operation verdict. |
| `raft.log_sync` | Log synchronization helper, including coalescing waits and already-durable skips; not a syscall-only fsync duration. |
| `server.apply` | State-machine apply callback. |

Start with FUSE distributions. Large metadata reply waits direct investigation
to server propose/verdict/apply/log-sync distributions; large pool time points
to connection/route acquisition. Writer submit and run identify storage-side
pressure but their independent aggregates cannot be subtracted to establish
exact queue time. Compare contemporaneous activity and distributions on each
process. **Do not sum these stages, subtract their percentiles, subtract
cross-host timestamps or claim a request-level causal link.**

## Collection contract and cost

Each participating thread owns ordinary local counters. Phase publication uses
atomic stores into its own cache-aligned slot after64 completions, only for dirty
stages. No global atomic increment, metric mutex, allocation, formatting or sink
I/O occurs on the steady-state phase recording path. Registration takes a
registry lock once per thread. Fixed64 live slots occupy less than1MiB; excess
threads stop collecting and increment `unavailable_threads` once per rejected
thread. They never block application work waiting for a slot. Thread exit merges
exact totals and releases the slot. A snapshot locks only registry membership
and reads atomic published fields; concurrent publication can be approximate.

Live workers can have up to63 unpublished completions each. Quiet tails remain
local until another batch, an explicit owning-thread flush or thread exit. This
lag is declared, not presented as exact immediate totals. Final snapshots are
not guaranteed on process shutdown/crash. Counts cover completed scopes,
including error returns; cancellation/abrupt exit can leave incomplete scopes.

I/O statistics similarly use64-completion thread-local batches, with one small
allocation per worker, exit flushing and a direct atomic fallback on allocation
failure. Their global last64 latency ring now reflects publication order, not
strict completion order. It was already approximate; it is not an SLO histogram.
No new delay, sleep, application lock or I/O barrier is added to recording.

The phase32-bin logarithmic histogram reports sampled mean and p95 upper bounds.
Bucket0 is zero microseconds; bucket i covers2^(i-1)..2^i-1 microseconds. The last
bucket is open-ended and reported unknown/overflow. Systematic1/64 sampling may
alias periodic work and miss rare stalls; these are not unbiased/full-population
SLO percentiles. A slow sink stalls only the optional reporter, not workers;
there is no unbounded event queue. The shared filesystem/device can still incur
reporter I/O load: measurements are not literally free.

## Validation

- `python3 tests/test_metrics.py`: modes, clock-free disabled/count paths,
  concurrent snapshots, thread retirement/reuse, capacity loss, errno, report
  identity/reset refusal, bounded private output and existing-file refusal;
  I/O batch exact exit totals and timing-off without disabling scheduling clocks.
- `tests/measure/metrics_overhead.c`: collector-only1/4-thread timing probe, not
  filesystem throughput acceptance. Build with the real `src/common/metrics.c`.
- `python3 tests/live/metrics_smoke.py --output NEW_DIRECTORY --mode sampled`:
  three private normal TCP/O_DIRECT members, two FUSE clients,128 fsynced files
  and independent exact reads, visible client/server phases and checked cleanup.
  Requires Linux/FUSE and built binaries; retains stores/logs. `counters` and
  `off` check production configurations with the same workload.

Status and exact retained evidence: [metrics implementation](../status/2026-11/metrics-20261113.md).

## End-to-end overhead comparison

On a dedicated Linux/FUSE machine with normal built binaries and enough space
to preserve every fixture:

```sh
python3 tests/live/metrics_e2e.py --output NEW_CAMPAIGN --blocks 8 --compact
python3 scripts/metrics_e2e_report.py NEW_CAMPAIGN --output NEW_REPORT.json
```

The driver refuses existing output directories and other active EFS daemons or
mounts. Both metadata groups are placed on member1 by default (`--leader`),
with all three leader views and transition-event counts checked before and
after timing; a change refuses the arm. It runs 32 fresh clusters in balanced four-mode order. Each arm has three
TCP/O_DIRECT daemons (2 GiB quotas), two FUSE mounts, and four application threads.
After identical untimed warm-up it measures 1,024 durable 4 KiB file round trips
(create/write/fsync/close plus exact independent-client read), 256 MiB stream
write with final fsync, and independent-client stream read/verification. Counts,
bytes, cleanup and telemetry-capacity checks must pass in every arm. With `--compact`, closed raw stores, logs, snapshots and latency samples are
removed after each arm; aggregate result and hash-bound cleanup receipts remain.

`EFS_IO_STATS=counters` is fixed in every arm, isolating phase collection and the
active once-per-second snapshot reporter. This does not compare against an
uninstrumented build or measure the separate I/O full-timing switch. Reporter
files use the same VM filesystem as the fixture; its CPU and I/O are included.
Timed phases exclude cluster setup, warm-up and shutdown. CPU seconds sum the
five EFS processes and the workload process; child thread CPU is included.
Reads include verification and may benefit from server/host caches: no global
cache flush or foreign-process changes are performed.

Reports pair modes with off within each time block and retain every result.
A median increase over 5% in elapsed time or CPU triggers investigation; this
is an experiment sensitivity threshold, not a changed release gate. Eight-block
bootstrap intervals are exploratory; shared-host variation and short phases
can leave small effects unresolved. Per-operation p95 is reported for the
durable round trip; stream sample timings mix writes and final fsync and are
retained for diagnostics, not interpreted as a common operation percentile.
The harness stops on failure and never automatically reruns a failed arm.

For a targeted sustained-read check, add `--profile read`: four 16 MiB files,
one untimed warm read, then 64 read/verify passes per file across four threads
(4 GiB per arm). Normal EFS FUSE opens use direct I/O and disable kernel page
cache retention; server/client caches are deliberately warm. This gives a longer
measurement of read-side collection cost, not cold-storage read performance.
Use `--profile read --read-passes 1024` to extend the timed pass to 64 GiB
without increasing stored payloads when the cached 4 GiB phase is too short.
The same balanced order, reporter, integrity and cleanup requirements apply.

The controlled combined workload used in the final comparison is:

```sh
python3 tests/live/metrics_e2e.py --output NEW_CAMPAIGN --profile combined \
  --read-passes 1024 --leader 1 --blocks 8
```

It combines 1,024 durable 4 KiB round trips, 64 MiB stream write/final fsync,
and 64 GiB cached read/verification. It retains four 16 MiB stream files per
arm and is distinct from the original mixed profile's 256 MiB stream fixture.
Always record profile, sizes and topology; do not pool unlike configurations.
Optional `--perf PATH` is for an individual `--mode ... --profile read` diagnostic
only. It uses sudo to attach software CPU sampling to owned fixture/workload PIDs
for a fixed 90-second window, including possible idle tail. Dependencies are
looked up beside the private perf executable (`../lib64`). Raw captures stay in
the arm directory. Comparison reports refuse profiled arms.

[Measured results and limitations](../status/2026-11/metrics-e2e-20261113.md).

### Sustained overwrite/fsync comparison

Use `--profile write --write-passes 32 --leader 1 --blocks 8` to measure a
longer write-only phase in the same four modes. Each of four workers overwrites
its own 16 MiB file for 32 passes, fsyncing every pass: 2 GiB written and 128
fsync calls per arm. Initial creation is untimed, pass patterns are precomputed,
and final exact 64 MiB verification through the independent mount is untimed.
This is steady-state overwrite work, not an enlarged create/write workload.
The report checks pass, byte and fsync receipts as well as existing topology,
coverage and cleanup requirements. Use `--compact` for per-arm cleanup; retain aggregate results and cleanup
receipts, not raw fixtures. Check capacity before starting, without pruning earlier evidence. With a VM,
check the physical host disk as well as the guest: guest preallocation inside
a growable qcow2 image does not reserve physical host headroom. Stop launching
new work before host space is exhausted; a host-capacity interruption invalidates
the affected timing even if the guest later returns success.

Follow-up evidence: [sustained-write comparison](../status/2026-11/metrics-write-20261113.md).

The completed [bounded comparison](../status/2026-11/metrics-bounded-20261113.md)
uses `--profile write --write-passes 64 --blocks 8 --leader 1 --compact`:
4 GiB/256 fsyncs per arm, 32 fresh arms, automatic raw cleanup between arms.
The temporary VM had a fixed 16 GiB data disk and 20 GB OS overlay, checked
physical host headroom >100 GiB, and was removed after verified compact export.
No enabled mode showed a repeatable >5% elapsed/CPU regression in that workload;
see the evidence page for uncertainty and environment limits.
