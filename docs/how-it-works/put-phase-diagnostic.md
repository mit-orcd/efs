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

## Future one-round lifecycle (`put-attribution`)

This opt-in lifecycle is implemented for coordinator review; it does not authorize
building or running it. It uses a fresh `mac-continuous-diagnostic-*` identity.
`prepare_continuous.py --diagnostic put-attribution` alone accepts the explicit
instrumentation-ON build receipt below. Normal, many-close and deep-phase-only
modes retain their normal-binary gate and reject this build. There is no generic
`allow-diagnostic-binary` switch. The source/hash refers to the ON product, never
to the current normal acceptance binary.

On a separately authorized Linux build host, use a new source/object directory
from the exact committed revision (not a normal build tree), the project's
usual installed prerequisites, and these commands from that directory:

```sh
make EFS_PUT_PHASE_DIAGNOSTICS=1
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o put-phase-read
nm --defined-only efs-fuse | rg 'efs_put_phase_(init|begin|end)$'
sha256sum efsd efs-fuse efs-mgmt put-phase-read
cc --version
```

Require all three observer symbols, successful build exit and a clean exact
source checkout. Record the exact source, all hashes, compiler version and build
command. The local controller's `build.json` must use this schema (replace all
placeholders with measured values; the reader must come from the product source):

```json
{
  "source": "<40 lowercase hex source commit>",
  "probe": null,
  "fault_scope": "none; instrumentation-only",
  "build_variant": "put-phase-instrumentation-on",
  "compile_definitions": {"EFS_PUT_PHASE_DIAGNOSTICS": 1},
  "build_command": ["make", "EFS_PUT_PHASE_DIAGNOSTICS=1"],
  "hashes": {"efsd": "<sha256>", "efs-fuse": "<sha256>", "efs-mgmt": "<sha256>"},
  "reader": {
    "source": "<same 40 hex product source>",
    "sha256": "<put-phase-read sha256>",
    "compiler": "<cc version, at most 1024 characters>",
    "command": ["cc", "-O2", "-std=gnu11", "-Isrc/client", "scripts/soak/put_phase_read.c", "-o", "put-phase-read"]
  }
}
```

After authorization, prepare with `python3 scripts/soak/prepare_continuous.py
LOCAL mac-continuous-diagnostic-NAME /data1/efs/evidence/BUILD_DIRECTORY
--diagnostic put-attribution` and optionally an exact `--harness-source COMMIT`.
All product executables and the native reader must exist in BUILD_DIRECTORY.
Preparation hashes every staged harness and reader byte, starts no services and
leaves leases denied. Start with the existing `start_continuous.py LOCAL` only
when separately authorized. The client and coverage services retain `MemoryMax=250M`;
node limits, quota, leases, background workload and shutdown protocol are unchanged.

Only efs1/client-b receives `EFS_PUT_PHASE_PATH=ROOT/put-phase.map`. The full ordered
POSIX suite uses mount-b for this mode (normal coverage uses mount-a), with
`--suite all --jobs 1`, original case deadlines including many-files75s, and the
original1200s outer ceiling. Exactly one full coverage round is allowed; no
case filter, repeated round, retry campaign or budget widening is introduced.
Background activity remains enabled. After that round, coverage drains; the
coordinator still initiates ordinary workload/fixture shutdown.

Before and after the round, the efs1 collector verifies the native reader ELF
hash, mapping owner/mode/size, producer PID, PID start ticks, exact command and
mount, client-b cgroup, observer environment and running `/proc/PID/exe` path
and SHA256. It checks identity again after reading and pins mapping device/inode
and producer start timestamp across boundaries. A missing/wrong pre-round proof
halts coverage before the suite. A missing post-round capture is retained as
unavailable, never a zero-time result; suite verdicts are retained independently.
The pre-round snapshot is saved before launching the suite. On hard termination,
that receipt may have only one boundary; the RUNNING state is interrupted, never
restarted or inferred complete.

Each snapshot retains entered/completed/in-flight, completeness flags and scan
windows. Two snapshots and bounded provenance together are capped at64KiB.
They include the whole process lifetime and concurrent background work, not
case-exclusive samples. No aggregate subtraction or nested phase sum is emitted.
Reader identity is a checked ELF hash tied to a declared source/build receipt;
it is not reproducible-build proof. This lifecycle adds no case event hooks,
producer signaling, reset or mapping copy. Capacity/overflow and per-row coherence
limitations above still apply; observer timing overhead can affect live deadlines.

Close through `close_continuous.py LOCAL`. Only its explicit `--prune` path can
remove `put-phase.map`, after fresh verification that owned units, processes and
mounts have closed and compact receipts were saved. No reader ever truncates,
chmods or unlinks the live map. A startup `.init.PID` orphan requires separate
inspection after closure; this mode does not glob-delete it. Keep compact
coverage/provenance receipts and prune raw files only through that existing path.

Local regression: `python3 tests/test_soak_put_attribution.py`; also run prepare,
start, coverage, deep-phase-only, fixture-archive and close lifecycle tests.
These tests use local synthetic identities, not a Linux deployment or live ELF.
