# P3-J private leader-window producer

Instrumentation-only preparation for [P3-J](../../../../docs/status/alpha-1.0-2plus1-checklist.md).
Normal `src/`, headers, production build rules, formats, protocol and admission
policy are unchanged; Makefile changes only add the local test. [instrument.py](instrument.py) clones into a **new** destination and
adds exact, count-checked source seams; it refuses source drift. The generated
private daemon requires a compile-time output prefix, not a product setting.
Its stream embeds a token covering the generated source and all tracked build
source/header/dependency bytes. Live CLI reduction requires the matching source
manifest; the build recorder separately preserves compiler, flags and binary hash.
Never use this binary for untraced P1 or performance acceptance.

## Observation contract

[host_adapter.h](host_adapter.h) observes `server_raft_host_submit` after the
group/command split and before admission handling, including malformed-ticket
refusal. It decodes through the real ticket decoder without changing the
product's decode/verdict. Published group view gives arrival leader/term;
actual Raft state under `h->mu` gives proposal leader/term. Request attempts
have unique local IDs; UUID, epoch, sequence, inode/generation, chunk, object,
encoded-ticket hash and logical object size preserve retry identity. No ticket
payload, checksum arrays, paths or data bytes are exported.

Only a singleton that reaches `host_propose_impl` after its sync hold is marked
ready. It is not eligible while establishing its session. Immediately before
each real `efs_raft_propose[_local]`, a window opens, explicitly takes **unassigned
ready** singleton arrivals of that group/leader/term, and closes. A member is
assigned once. Later arrivals belong to later boundaries. This is observed
proposal-path occupancy, not WAL adjacency, RPC count, simultaneous client
submission, a proposed queue implementation, or proof that coalescing is safe.
Session/epoch partitions and the existing 32-ticket cap are applied by
[p3j_windows.py](../p3j_windows.py). Existing batches never enter that model.

The proposal result is recorded immediately after Raft append, separately from
submit/persist/apply/reply results. Cleanup records every observed request's
final rc, mask/state and index plus its final leader view. Incoming network
absolute deadline (zero means absent), real apply-wait start/grant extension/
timeout and monotonic event times are retained. An unobserved remote deadline
is not guessed. BUSY alone is not labelled timeout. A successful proposal is
not a commit or a successful ticket verdict. A later leader may replace an
uncommitted index; this is not a conflicting committed entry.

The generated core observes each committed log read **before** configuration,
no-op or application dispatch, including retries after apply refusal. Its
node/boot/group lifecycle has initial and final cursors. The reducer refuses
missing close, undrained commit tails, index gaps, snapshot/import/restore skips,
reopened groups or conflicting node/boot identities. Repeated genuine callbacks
are deduplicated by group/index with matching term/tag/hash; duplicated serialized
records fail the sequence check. All entry kinds, including session, background,
settlement, configuration and no-op, count in the census. Internal Raft entries
have commit identities even when they have no host proposal call.

[recorder.h](recorder.h) uses a fixed 8,192 x 768-byte buffer and 256 request
slots (about 6 MiB plus slot metadata). A private mutex serializes records; it
is never held while acquiring a product lock; record paths do no output I/O.
Shutdown export holds the observation mutex while writing a consistent stream. Cohort scan
work is bounded by 256 slots. Overflow/truncation increments a nonzero loss
counter and invalidates the capture; product behavior continues. Graceful process
exit writes `<prefix>.<pid>.jsonl` exclusively with mode 0600. Kills, failed opens,
failed writes, unfinished requests, truncated streams and missing terminals
cannot pass analysis. Shutdown must free the observed cores. There is no signal
handler, timer, background flusher, remote transport or soak control.

[reduce.py](reduce.py) consumes at most 8 MiB. Every serialized record must have
the exact next sequence and nondecreasing monotonic timestamp. Lifecycle,
cohort, ticket cardinality, accepted proposal identity, commit identity and
terminal loss/active counts are checked. It emits existing `p3j_windows` input
and model only for successful committed singleton attempts with stable observed
leadership. Retries remain separate proposals but deduplicate the denominator.
The denominator is **admitted logical object bytes = 2 x fragment_len** (including
full-object tickets with zero delta length), for successful leader-local requests
with an observed local committed proposal. It is not user write bytes, unique
file size, encoded network bytes or IOR throughput. Successful tickets lacking
that local evidence are reported separately. Counts are one daemon's complete
observed lifetime above its initial cursor; do not sum replicas or compare
unmatched capture intervals. Zero denominator yields null ratios/model.

## Local controls (no daemon, disk workload or remote action)

```
python3 tests/test_p3j_private.py
python3 scripts/evidence/p3j/private/control.py --out /tmp/p3j-native-new
EFS_TEST_CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer' \
  python3 scripts/evidence/p3j/private/control.py --out /tmp/p3j-asan-new
EFS_TEST_CFLAGS='-O1 -g -fsanitize=thread' \
  python3 scripts/evidence/p3j/private/control.py --out /tmp/p3j-tsan-new
```

[control.c](control.c) exercises bounded recorder semantics, including two
concurrent threads, singleton/batch, retry, timeout, leader-term change and
refusal cases. [adapter_compile.c](adapter_compile.c) type-checks the adapter
against real headers using only a minimal enclosing host layout.
[core_control.c](core_control.c) uses the generated real Raft core and the
three-peer synchronous in-memory transport from `tests/test_raft.c`: election
no-op, three committed tagged entries and an accepted/no-quorum proposal.
These opaque commands are **not valid tickets** and do not exercise real host
admission, session establishment, verdict recovery or filesystem behavior.
The [tests](../../../../tests/test_p3j_private.py) remove every record and reject
reordering, duplicates, conflicts, wrong windows/boot IDs, missing committed
tails, terminal mismatch, slot/record overflow and retry-body conflicts.

[control.py](control.py) records exact commands, compiler/platform, source
commit/dirty state, per-file source hashes, generated core/fixture hashes,
binary hashes and stream hashes. Build deadline 60 s per control, execution
15 s per case; scratch builds use an auto-cleaned temporary directory. Output
directories must be new; retained raw outputs remain outside Git. This is
accounting validation, never production semantics or timing evidence.

## Future Linux/P1 handoff — all commands below NOTRUN here

Prerequisites: an explicitly allocated Linux host, the frozen source commit,
ordinary EFS build dependencies, P1's owned fresh stores/mounts, IOR/MPI/FUSE,
and an exclusive evidence directory. No command here grants resources or
restarts an existing cluster. First run the local controls above on Linux.
Build only the private daemon (two jobs, 600 s hard deadline):

```
mkdir -p /data1/efs/evidence/p3j-leader-new/capture
python3 scripts/evidence/p3j/private/build.py \
  --dest /tmp/p3j-leader-build-new \
  --out /data1/efs/evidence/p3j-leader-new/build \
  --capture-prefix /data1/efs/evidence/p3j-leader-new/capture/leader
```

[build.py](build.py) records source/generated hashes, exact make argv, build
log and daemon SHA-256; it never launches anything. The strict HELLO label
is the first 12 source-commit characters plus `-p3j`; do not append a suffix to
a full 40-character commit, which can exceed the wire field. Full source identity
stays in the manifest. The baseline daemon and
clients must be built separately from the **same frozen commit** with ordinary
flags. Keep their hashes and the private hash distinct. A private IOR tree uses
this daemon and those exact ordinary clients; retain the composition manifest.
Do not run `make all` in the generated tree: its instrumented Raft object has a
private host sink dependency. Never install it over the frozen baseline.

Use the existing [P1 runner and closure contract](../../ior/README.md), not a
second launcher. First collect P1's three ordinary untraced repetitions for
3/6/9 members on the unchanged workload/configuration. A bounded **diagnostic**
smoke command shape (after the coordinator supplies the owned tree and tools) is:

```
python3 scripts/evidence/ior/ior_scaling.py run \
  --tree /tmp/p3j-private-composed-tree --ior /path/to/ior --mpiexec /path/to/mpiexec \
  --out /data1/efs/evidence/p3j-leader-new/ior \
  --work /tmp/p3j-leader-run-new --tag tcp --members 3 --runs 1 \
  --np 2 --mounts 1 --easy-t 2m --easy-b 2m --hard-s 1 --quota 1G \
  --start-deadline 60 --phase-deadline 30
python3 scripts/evidence/p3j/private/reduce.py /path/to/leader.PID.jsonl \
  --manifest /tmp/p3j-leader-build-new/p3j-source.json
```

The small smoke may still exceed the recorder's fixed bound: refusal is an
honest failed capture, never permission to drop records. It is not a P1-sized
measurement. Retain all originals and failure results. The runner owns process,
mount and scratch closure; failed closure invalidates observation. No broad kill
or cleanup command is provided. Do not merge multiple daemon streams: each is
validated separately, and cluster-wide deduplicated phase alignment remains a
future collection gate. [Scoped Linux evidence](../../../../docs/status/2026-11/p3j-linux-live-20261127.md)
now covers sanitizer controls, mounted smoke and ordinary/private K13 correctness;
K13 crash measurement remains incomplete. Actual observation overhead, frozen P1,
private optimization A/B, full affected Stage 2 including K14, and performance
acceptance remain NOTRUN.


## Integration review corrections

Archived test trees run without `.git`. Controls record `EFS_SOURCE_COMMIT` when
supplied (validated as a full commit hash), the build ID separately, and unknown
Git cleanliness; exact per-file source hashes remain authoritative. They never
borrow an enclosing unrelated repository's HEAD. Missing or malformed capture
source tokens refuse reduction. The original 16-test handoff remains historical;
the integrated suite adds source-token and archive-identity controls.

Archive deployment: a shipped tree supplies `p3j-archive.json` containing the
original source commit, compressed archive SHA-256, and per-file SHA-256 mapping.
When this manifest is supplied, controls and materialization verify each listed
file before use; modified, missing, escaping or malformed entries refuse execution.
The deploying caller separately verifies the compressed archive hash. Archive Git
cleanliness remains unknown; file verification does not fabricate a clean Git state. The private copy uses only manifest-listed
files, preserving the original archive separately. No synthetic Git commit is
used to label an archive build.

Integration review retains the manifest-free control mode above, adds invalid-path
and identity controls, and passes 20 local tests. The historical 17-test Linux
receipt stays bound to bc6c8c0bc; these later review changes are not relabeled as
that live-tested source.
