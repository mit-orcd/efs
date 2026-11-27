# Full-file H observation contract

Bounded Linux/TCP live capture validation [PASS](../../../../docs/status/2026-11/stage3-gh-live-fixed-20261127.md); frozen P1, private
A/B, overhead, TSan and affected Stage2 remain **NOTRUN**. No performance acceptance claim.
[Generator](prepare.py), [exact source hooks](h_hooks.py), [runtime](correlate.c),
[interface](correlate.h), [reducer](correlate.py), [native control](native_control.c),
[tests](../../../../tests/test_stage3_h_correlation.py) and
[evidence](../../../../docs/status/2026-11/stage3-h-correlation-20261127.md).

## Identity and causality

The generated private archive links one process-wide observer into the common
library. All relevant translation units use that observer, so thread-local scopes
and explicit job identities survive calls across files. Normal source, build
configuration, protocol bytes, log commands, timeouts and results are unchanged.

| Boundary | Observation |
| --- | --- |
| FUSE create/write/write_buf/fsync/flush/release | Begin/end around the actual call; original result preserved. Successful retained-create responses bind export/inode/generation and operation UUID/epoch/sequence. |
| Ticket RPC | Bind each ticket's exact FileID and UUID/epoch/sequence. ADMIT, STATUS and SETTLE remain separate. Per-ticket result uses the single state, retired prefix or batch bitmask. A zero mask is not successful retirement. |
| PUT body | Bind its returned ticket and actual quorum-result outcome. No fragment body is saved. |
| REPORT | Bind each record's FileID and PUT sequence, and retain its result. Resolve UUID/epoch only from a unique exact ticket in the same client process; refuse ambiguous or missing matches. Up to 256 records per observed REPORT; larger input explicitly invalidates capture. |
| Accepted WB/PUT-pool jobs | Carry an observation-only origin ID in the private job struct. Record worker scope and exact completion condition-wait calls. No deadline or queue decision changes. |
| Client ADMIT cohort | Carry each slot's origin; the sender records explicit completion dependencies for the taken slots. This is attribution of the existing cohort, not a J queue producer or batching change. |
| Outbound request / inbound handler | Hash directed canonical socket endpoints, explicit per-stream request ordinal, request type and exact request bytes with BLAKE3. TCP and RDMA use their existing control-socket endpoints. No payload or path is retained. Raw sends and connection sends are covered; a nesting guard prevents double recording. CLIENT_HELLO declaration traffic is excluded on both sides of dispatch. |
| Propose / committed callback | Accepted proposal retains group/index/term/tag and causal dispatch scope. Join only to an observed committed callback with agreeing identity. Failed calls and accepted-without-observed-commit remain distinct. Replica callbacks and apply retries deduplicate. |

The reducer links the explicit graph, never timestamp-adjacent commits. Entry
identity is `(group,index)` with mandatory agreeing `(term,tag)` inside one capture
session/cluster. A multi-file batch's entry appears once globally and once in each
participating file's histogram; per-file counts are not additive across files.
Unassigned background commits remain unassigned, even while a writer is active.

H schema 2 records an ordinal at each send and handler-dispatch boundary,
including unscoped traffic, and hashes it with the directed endpoints/type/bytes.
The existing serialized connection framing provides the shared counter order;
the reducer never pairs captures by timestamp or post-hoc digest occurrence.
A fixed 4,096-stream table verifies Linux SO_COOKIE and socket inode/device.
Endpoint reuse with a different socket lifetime, overlapping sends, table exhaustion,
or an initializing-slot race fails closed. The send guard remains held through
the actual send result. CLIENT_HELLO is excluded on both boundaries. Non-Linux
socket identities are unsupported and refused. Repeated digests that still occur
remain ambiguous and **refused**.
Repeated unscoped internal traffic and inbound requests without a supplied sender
are retained as unlinked inbound requests, with no file attribution. The participant
roster must include all measured clients, servers and requesting helper processes.
An unmatched request from a supplied scoped sender fails the reduction. Unlinked
inbound counts and unassigned entries are coverage limitations, not proof that
those entries were unrelated to the measured files.

## Writer waits

Unscoped background receive waits are not recorded; they cannot establish a
foreground writer dependency. Server request scopes and causal requests, outcomes,
all committed callbacks and explicit client/job waits remain recorded.

A measured wait is the elapsed call to synchronous reply receive or an exact
accepted-job completion condition wait, including its original return code. It
is not kernel sleep time; runnable time and observer costs are included. No
handoff latency or scheduler state is inferred. Mutex contention, admission-space
waits and unrelated wakeups are not assigned committed rounds by this tool.

Only waits on a foreground FUSE create/write/fsync/flush request thread qualify
as writer wait calls here. RELEASE contributes lifecycle/entry evidence but is
excluded from writer counts: a RELEASE callback does not prove that the
application close syscall waited for it. Buffered/writeback kernel acknowledgement
and application scheduler waits are outside this observer; the output explicitly
identifies its EFS request-level meaning.
A worker's RPC does not become a writer wait merely because it concerns the same
inode. The writer must have an explicit accepted-job or cohort dependency. For
that dependency, count committed results whose reply wait completes during the
writer's completion-wait interval, using **only the client's local clock**. Do not
compare daemon and client clocks. A result already returned before the writer
wait started is excluded. Overlapping jobs/duplicate replies cannot multiply the
unique committed-round count. Dependency cycles and impossible local lifetimes
fail closed.

Settlement runs with ticket FileID independently of foreground scopes. A background
SETTLE can add a file's committed entry without adding a writer-blocked round.
A synchronous SETTLE genuinely awaited by a foreground call is counted normally.
`lifecycle_complete` is a local accounting field: observed successful create,
admit, PUT, publish, settlement and close, each observed ticket having successful
admit/PUT/publish/settle outcomes, and no linked accepted-but-unobserved commit.
It is not durability or performance acceptance. Scope errors, refused attempts,
incomplete tickets and missing phases remain in output. Unbound failed-create
scopes are counted separately rather than silently dropping the denominator.

## Bounds and capture requirements

The bounded workload requires one foreground writer per FileID. Concurrent
foreground work must carry an explicit job/cohort dependency. Async metadata
publication has a distinct background scope: overlap alone is not a writer
wait. Each actual timed publication-slot wait records its publisher owners
under dirty_mu and its original condition-wait result; missing owners refuse
capture. Background settlement remains independent. Socket-specific pending
requests identify reply waits, including the dedicated PUT-reply receiver;
declaration exchanges and inbound server reads are not replies. PUT readiness
polling and scheduler sleep are outside the measured receive-call duration.

- Fixed 65,536 immutable rows/process, at most 32 CAS reservation attempts. Sticky
  loss on capacity, contention, clock or setup failure; no slot recycling.
- Request hashing at most 1 MiB. No event-path allocation or output; hashing and
  endpoint queries do add work/syscalls, and shared atomic counters add contention.
- Start/end markers, source/session/hostname/PID, sequence, original outcomes and
  incomplete finalization are explicit. Unknown event/field/type, dropped records,
  malformed waits, conflicting identities and missing roster members fail closed.
- Reader limits: 32 MiB/process, 64 processes, 32,768 total events (16 MiB aggregate input before parsing), 1,024 waits,
  128 completion dependencies, causal depth 64, and 128 declared workload FileIDs.
  Exceeding a bound refuses the attempt; do not stretch the run or trim records.
- Require a fresh session for each cluster/run and unique hostnames. Run the
  instrumented FUSE client in its existing **foreground `-f` mode**, with the same
  mode in the disabled comparison. Forked children disable the inherited observer
  rather than write a stream carrying their parent's PID. An abnormal exit or
  detached daemon child cannot supply complete evidence.
- Take captures through orderly private-process exit under the parent-admitted
  runner's stop deadline. Do not restart an existing soak to produce them.

The manifest from [prepare.py](prepare.py) pins the complete source archive,
generator, support files and every transformed translation unit. Keep exact build
argv/compiler version and ELF hashes for each daemon/client/helper separately.
Preparation performs no build, launch, deployment or remote execution.
The H stream is `<output-prefix>.h.<pid>.jsonl`; the separate G/server stream is
`<output-prefix>.<pid>.jsonl`. Never feed H streams to the G reducer.

## Local reproduction and future reduction

```sh
python3 tests/test_stage3_h_correlation.py
EFS_TEST_CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer' \
  python3 tests/test_stage3_h_correlation.py
/usr/bin/python3 tests/test_stage3_h_correlation.py
```

Prerequisites: Linux with SO_COOKIE, C compiler, Python 3.9+, repository vendored BLAKE3, permission to
bind an ephemeral **127.0.0.1-only** socket. No EFS daemon, FUSE mount or remote
host is used. Two native fixture processes exchange 14 requests (including repeated identical PUT bodies) for two files;
two worker/dependency paths and post-close settlement are exercised. Real transformed
ticket-owner tests also run against their existing mocked RPC peers. Native
compile deadline 60 s, local port readiness 5 s, each fixture process 10 s,
ticket-owner subtest 25 s; catalogue ceiling 30 s (Linux calibration NOTRUN).
`CC`, `EFS_TEST_CFLAGS` and the repository sanitizer flags are honored. Set
`GH_H_EVIDENCE` to a new external directory for exact source/build metadata and
raw captures. Temporary binaries are deleted; never commit capture payloads.

Prepare the source as in [README.md](README.md), then use the parent-admitted P1
build/run procedure, with source/build/transport/features/I/O/workload/size/quota/
concurrency and exact deadlines recorded. Add two externally verified fields to
a copy of the generated manifest after collecting the run identities:

```json
{
  "session": "fresh-admitted-run-id",
  "source_binding": "64-hex-digest-from-generated-manifest",
  "participants": [["hex-encoded-exact-hostname", 12345]],
  "expected_files": [[1, 1001, 7]]
}
```

Use the full admitted roster and the workload's independently recorded exact
`[export,inode,generation]` FileIDs. Do not infer either roster from the captures
being checked. A missing entire file or process must be detectable.

```sh
python3 scripts/evidence/stage3/gh/correlate.py \
  --manifest /data1/efs/evidence/ADMITTED/h-roster.json \
  /data1/efs/evidence/ADMITTED/*.h.*.jsonl
```

Keep original failed attempts, including refused/overflowed traces. Pair unchanged
workload/source/topology disabled/enabled runs to assess observer overhead; do not
subtract guessed costs from samples. G phase windows remain separate/nonadditive.
Linux full-build/real-transport verification, scheduler traces, frozen P1 3/6/9
member repetitions, private A/B, affected Stage2, K13/K14, K1 stop, TSan and P4
are all NOTRUN. No performance-acceptance threshold is introduced here.

## Index-only completions

G retains term zero on verdict waits as `term_constraint=unspecified`; it never
fills a term from a neighboring callback. H kind 12 separately retains successful
index-only completions from the proposal wrapper, without treating them as
term-bearing local proposals. Committed callbacks and accepted local proposals
still require nonzero terms. An exact remote proposal may be attributed through
the explicit request graph; the index-only completion itself does not prove a
file's committed entry.

Index-only completions without an exact causal descendant proposal remain
unresolved; any affected file is lifecycle-incomplete, even if the same index
exists in the global committed census.
