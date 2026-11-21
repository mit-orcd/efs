# Bounded PUT phase diagnostics

This is instrumentation, not a latency fix or release-acceptance mode. Normal
builds default `EFS_PUT_PHASE_DIAGNOSTICS` to0: timing calls compile away and no
snapshot path is read. A separate clean build with
`make EFS_PUT_PHASE_DIAGNOSTICS=1` includes the observer. Do not switch that flag
in an existing object tree or deploy a diagnostic binary as normal acceptance.
Record exact source, build command, binary SHA256 and observer/reader hashes.
No diagnostic build or fixture is authorized by this document.

An enabled FUSE build also needs `EFS_PUT_PHASE_PATH` at startup: an absolute,
new file in a private local directory outside EFS mounts, owned by the service
user. Setup occurs in the serving process after its daemon fork and before
session/mount workers. A private temporary file is created exclusively, no symlink following,
initially0600; it is sized/touched to exactly262272 bytes, mapped shared, then
made0400 and its descriptor closed. Only then is the final name published by an
exclusive hard link and the temporary name removed, so readers cannot see a
partially initialized header. A killed startup can leave its `.init.PID` file;
the coordinator removes that file only after confirming the producer exited.
Missing opt-in disables observation.
Initialization failure emits one startup diagnostic and disables observation;
it does not change filesystem operation results. Existing paths are never
truncated/reset. The mapping lasts until process exit. Keep its file unchanged
while the producer is alive: external truncation or backing-store failure can
fault a shared mapping and is outside the observer's error-isolation contract.
Unlinking after the producer exits is the coordinator's cleanup responsibility.
There is no reset, timer, thread, signal handler, shutdown join or per-call output.

## Producer and snapshot contract

`put_phase.c` owns256 fixed anonymous thread rows. Each producer claims a row
with at most256 single CAS attempts once, then owns it exclusively for life.
No thread ID, inode, filename, file/network content or argument buffer is stored.
The supported lifecycle does not fork after observer initialization; FUSE setup
places initialization after its daemon fork. Library users must do the same.
Rows are never recycled on thread exit or OS thread-ID reuse. A257th producer is
unobserved and sets the capacity flag; consumers must reject completeness.
No allocation, I/O, lock wait or unbounded retry occurs on the measured path.
Clock reads, bounded scans and lock-free atomic instructions do add overhead;
this is not a hard real-time or zero-overhead claim. The map is touched at setup,
but ordinary VM paging and scheduling remain outside those software guarantees.

Each row contains6 fixed phase records and a sequence. Every concurrent shared
word read/write is a GCC/Clang atomic operation, with a compile-time assertion
that64-bit atomics are always lock-free on the target. Producer payload updates
are between an odd sequence published with a full barrier and an even sequence
published with release ordering. `put_phase_snapshot.h` is the exact reader used
by both concurrency tests and the standalone collector: acquire the sequence,
atomically copy all words, acquire fence, read sequence again. Retry at most3
times per row, then skip it and flag incomplete. Sequence exhaustion refuses
further updates instead of wrapping into an ABA match. No plain concurrent C
payload access is justified merely by checking the sequence.

Rows are individually coherent, not one globally atomic instant. The reader
reports its scan interval. Counters record entered, completed and in-flight
(uncompleted entries), completed total/max nanoseconds,6 outcome classes and8
fixed latency bins. In-flight is stored under the same row sequence; no unsigned
subtraction from mixed samples. A thread/process that exits mid-call can leave an
uncompleted entry forever; this is not proof that it is still running. Four
nested measurements are supported; invalid nesting/phase, row exhaustion,
clock failure/regression and saturating counter/sequence overflow flag the
capture incomplete. Neither the observer nor snapshot reader changes an
operation's rc, deadline, retry decisions or errno. Missing/failed reader
processes cannot block a producer: there is no communication back to it.

| Phase | Exact source interval | Interpretation |
|---|---|---|
| body | public `efs_client_put_fragments_parallel`, including silent-mark setup/cleanup | Whole observed PUT call, including early errors |
| admit | each `efs_client_put_admit` call in the body | FileID/session/ticket admission |
| run | each `put_fragments_parallel_run` call in the body | Complete fragment phase, including attempts, retries and pressure pauses |
| attempt | each `put_fragments_parallel_once` call in run | Checkout, sends, quorum replies and remaining-peer drain of one attempt |
| pause | each explicit `report_retry_pause` call inside run | Retry delay, clipped by the inherited deadline |
| stripe | each `efs_client_stripe_note` call in the body | Bookkeeping, lock waits and possible COMMIT proof when its table is full |

Attempt and pause are nested within run; do not add them to run. Admission, run
and stripe are disjoint inside body. `other_body_ns` is emitted only for a
complete, quiescent snapshot with a nonnegative residual. It includes other
local work and observer overhead; it is not a network/storage measurement.
Errors and sub100ms calls are counted. Intervening re-placement/retry work can
remain outside the narrower attempt/pause totals. Zero-chunk paths that bypass
this public PUT entry are outside the observer's scope. Open/REPORT and server
STATUS/storage subphases are not instrumented by this patch.

## Independent reader

Build the small native reader locally for the diagnostic host, separately from
the product. It uses no EFS library or network connection:

```sh
mkdir -p work
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o work/put-phase-read
python3 scripts/soak/put_phase_snapshot.py /absolute/local/put-phases \
  --reader /absolute/path/to/work/put-phase-read --pid SERVING_PID \
  --source EXACT_40_HEX_SOURCE --binary-sha256 EXACT_64_HEX_BINARY_SHA
```

Run the reader on the producer host against its live mapping. Do not copy the
mutable shared file and treat that ordinary copy as a coherent snapshot; collect
the bounded JSON instead. Producer and scan clocks must be from the same host.

The Python driver opens the file read-only/no-follow, checks regular-file type
and exact size, and passes that descriptor to the native reader. The native
reader maps read-only, verifies native-endian schema and PID, reads with atomic
operations and emits a fixed numeric result under4KiB. Python validates and
formats a result under64KiB. The reader has a10s subprocess bound; failure,
truncated/wrong file or mismatched PID refuses the snapshot. Source/binary
hashes are caller-supplied provenance, not proof obtained from the process;
the coordinator must verify the running executable and PID/start identity before
and after capture and retain the producer_start_ns and reader hash. A stale file
is not evidence of a live process, and this snapshot is not crash-durable storage.

Take immutable boundary snapshots using the existing coordinator limits; keep
both and their in-flight/skip/error flags. Never reset cumulative counters while
workers run. Differences across a case boundary can include completions of calls
entered earlier and shared-client traffic; they are not an exact case-only
latency denominator. Keep the native suite markers and normal75s case deadline.
This patch supplies no service/unit, launch script, case runner or deployment.
Normal full-suite and many-files acceptance remain separate and unresolved.

## Local checks

```sh
python3 tests/test_put_phase.py
PUT_PHASE_TEST_CFLAGS='-fsanitize=address,undefined -fno-omit-frame-pointer' \
  python3 tests/test_put_phase.py
python3 tests/test_put_retry_budget.py
```

The tests link the real observer and reader, and execute the production PUT
body/run/wrapper with deterministic I/O owners and clocks. OFF/ON transcripts,
rc, retries and inherited deadlines must match for success, retry/pressure,
re-placement, admission failure, stripe failure and expired/short deadlines.
Mutants charging retry pause to attempt or omitting stripe timing must disagree
with exact phase totals. Tests cover concurrent writers plus the real atomic
reader, never-stabilizing rows, thread churn, nesting, clock/overflow faults,
output bounds, malformed snapshots, read-only path setup and initialization
failure preserving the operation transcript. These are local models; they do
not establish live performance or normal release acceptance. ON-mode overhead
can alter scheduling or which real-time deadline is reached; modeled equivalence
does not promise identical wall-clock outcomes under instrumentation.
