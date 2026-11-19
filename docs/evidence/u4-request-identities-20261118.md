# U4 request identities — resumed local evidence, 2026-11-18

**Verdict: LOCAL CANDIDATES PASS; U4 INCOMPLETE / NOT QUALIFIED.** Blocking
FLOCK WAIT still has an unsafe session-only wire/cancellation contract. Linux live/build/product
sanitizer and crash-durability gates remain NOTRUN. No new mutation reply cuts
are enabled. This page does not change K114/K120, a status README or a ledger.

Pinned base: `00d306feaf35400913ce9c24749470b11b858164`.
Branch: `u4-request-identities-20261118`. Exact tested source:
`7bcbe9b9044298d29df1a0d5e0f5219dc8dc8fcd`. The final evidence/graph commit changes no production, header, test,
recipe or reproduction-script bytes. Raw source manifests and final byte checks
establish that identity; no product daemon binary was built on this Mac.

## Changes and boundaries

| Family | Implementation | Local proof and remaining limit |
|---|---|---|
| READDIR | `6c962dc0a6d5b948d988925ac95dfcce5955e07c`: failed sends/replies repeat from unchanged input cookie on another voter; outputs publish after validation | Real client function; lost/partial reply, malformed replacement, exhaustion/deadline. Fresh page proofs, no snapshot across pages. Live false cut NOTRUN. |
| chmod/chown | `91023b26eed11a3f3b054c1a6778b0945858a5e9`: full sequence/ack in exact shared SETATTR command; strict atomic inode/result receipt, replay before current inode read | Reordered duplicate, stored missing/stale result, full window, failed batch, byte restart, host dispatch/codec. Linux tests NOTRUN. |
| XATTR | `c95f5b784e41d92791073412928e1296d49731ab`: full client/wire/log identity; strict inode/blob/result batch including no-op, EEXIST, ENODATA and blob-capacity refusal | Real client/handler/host/apply; delayed CREATE/SET/REPLACE/REMOVE after newer values, error replay and byte restart. Real transport/LSM NOTRUN. |
| HOLD | `63c8937a39c904bc6a785f36464340057b42e022`: atomic legacy-lease effect, result and durable close-step obligation, full identity on wire/log | Delayed opposing edges, close-marker identity, failure/full window/fence, host decoder/group check. Existing guarded lease/tombstone adoption boundary retained. Real GC/recovery NOTRUN. |
| nonblocking FLOCK | `81b1ee3671f042a7ef163f8728e6cf6e8ccc6955`: strict grant/unlock/no-op/conflict/cap receipts, identified FIFO refusal, exact new log kinds | Real lock/handler/host/forwarder/decoder. Later unlock cannot be undone, later grant cannot be dropped, recorded LOCKED cannot later grant. Later operation before reply does not reinterpret success. WAIT excluded. |
| UTIMENS | `94526263791ba7bac5320c82a32652e08fbe8e0b`: exact receipt image in the inode/lane COMMIT; transaction-visible replay before recapture; directory barrier preserves lane epochs/counts; strict atime/home receipts and terminal refusals | Real capture/execute/owned/row-codec/host bodies over controlled exact-image staging. Full window refuses before prepare; failed prepare aborts; committed unmaterialized receipt is known. Distributed/LSM recovery NOTRUN. |

`f2a92a8c8ee95654360738eeda6553b0fbf72fde` clarifies comments about cut policy and
receipt shard ownership. The original six-family 37-control run uses that
committed tree; the resumed WAIT/queue work and latest 50-control run below
use the newer exact source named above.

No backward format support was added. SETATTR old 61-byte log records, UTIMENS
old 93-byte records, session-only HOLD and nonblocking FLOCK/XATTR mutation
frames are refused. Identified FLOCK uses distinct exact-length kinds; existing
internal/unchanged WAIT records are separate current paths, not a length-based
fallback. GETLK and XATTR reads keep read semantics. Unknown UTIMENS reserved
bytes are refused. No REPORT, K129 automatic fencing, K131 design, K138 directory
removal or K137 review work changed.

The existing opid cache/window bounds remain 16/64. New families never apply
without room for a receipt. `opid_item` now honors EXCL intents so ordinary
namespace folds cannot overwrite a mtime receipt image while its transaction
stands. This is a required narrow shared-helper change; it does not change
RENAME's algorithm or the older no-receipt-on-full policy of other callers.
Mtime image buffers hold the existing 512-byte window; participant/ref/batch and
operation deadline/retry bounds are unchanged. No budget was increased.

## Reproduction and identity

From the exact source tree, with Python 3, a C compiler and pthread support:

```
python3 scripts/evidence/u4/local_receipts.py /absolute/outside-git/new-u4-run
```

The [runner](../../scripts/evidence/u4/local_receipts.py) creates a new output
directory, snapshots original baseline/current/mutant source, compiles the real
selected production bodies with documented seams, retains every command/env,
exit, generated C/executable, hashes and driver log, and refuses an existing
output directory. It does not mutate source, widen a timeout, rerun a failure,
connect to a host or delete anything. Baseline bodies come from the pinned base;
they are compiled against current interface headers (new-API adapters only pass
through to the exact original identity-less body). They are controlled local
regressions, not an original full-product binary build.

Historical six-family controls: six candidate passes, six baseline runtime assertion failures, twelve
local harness sanitizer passes (ASan/UBSan and TSan for each family), and thirteen
mutants that compile successfully then fail runtime assertions. No timeout,
compiler/linker error or setup failure counts as a mutant kill. The test driver
retains a 5-second bound. The runner records pre/post source equality.

Mutants remove READDIR's hook; setattr's apply probe or host identity; XATTR's
probe or error receipts; HOLD's probe or close obligation; FLOCK's grant probe
or durable-result handling; and UTIMENS's receipt image, ordinary-window intent
check, transaction-visible replay read or atime probe. Earlier family-specific
full-window and additional controls are retained separately, never relabeled as
final-tree runs.

Local environment: Darwin 25.6 arm64, Apple clang 21.0.0, Python 3.15. The
regressions use actual production functions, real bounded opid serialization,
real memory KV and, for mtime, current inode/lane codecs. Session authority,
intent/read visibility, transport and transaction callbacks are controlled
seams. Mtime stages exact images and resolves them through one memory-KV batch;
this is not a real multi-group coordinator. Byte-copy replacement of a memory
KV models retained records on restart, not fsync, WAL or process-crash recovery.
FLOCK WAIT concurrency/cancellation is not exercised by the nonblocking oracle.
No network topology, FUSE mount, disk fixture, quota, buffered/direct data I/O or
RDMA was involved. No timing/throughput qualification is claimed.

## Other checks and retained failures

PASS locally: existing readdir framing/collection/source-cursor/migration
oracles, six K114 read-site cases, mount identity/admission, lock apply business
verdicts, mtime PREPARE batch (including 67 images), unchanged-owner shared guard,
portable metadata syntax checks, shared codec golden/unaligned/size/identity
checks, recipe and generated-settings checks. The full docs gate initially
failed because the new reproduction script had no docs-page reference; this
page supplies it. Its subsequent result and canonical rebuild/checks are
recorded in the final handoff/raw records, with parser gaps retained.

`make all` and `make test` each fail during the unchanged Linux-only
`src/common/log_ts.c` build (`cookie_io_functions_t` / `fopencookie` unavailable
on Darwin). The suite did not complete and no product executable was generated.
These are preserved build/setup failures, not regression kills. Full product
ASan/TSan/leak checks are NOTRUN; harness sanitizers do not substitute for them.

Retained fixture/setup failures include the first setattr test expecting NOMEM
instead of the memory backend's injected IO error; missing standalone link
input; initial host seam declarations; a fixture-edit syntax error; and the
first mtime fixture's insufficient seed buffer. Corrected fixture runs have
separate directories. Nothing was deleted, hidden or counted as a kill.

## Remaining gates and design blocker

Intel1 approved bounded read-only retries still return `Network is unreachable`
for 10.0.0.208:22. No remote session/gate/source transfer/process/store/mount/port
was created. U3 retains first priority. Before any future workload: inspect all
users' processes, mounts, ports/resources and all existing five/six-task and
investigation gates; acquire/recheck the exact task cooperative lock. It is not
an exclusive reservation. No foreign workload may be stopped. Timing requires
quiet observed hardware with overlap monitoring.

NOTRUN: live Linux lost reply/false cut, duplicate/reordered requests after a
later operation, leadership change, replay/restart, HOLD GC and close-step drain,
full build/test, product sanitizers and quiet timing for every changed family.
The corrected ORCD brief/review were read; no ORCD connection was made, and
wave101 still excludes fstor007/node9900. No alternative-host workload was used.

Blocking WAIT remains unsafe and unimplemented: it has no durable request
identity, a duplicate can enqueue twice, and a handler can outlive its socket.
A complete fix must join by identity, race GRANT against a durable terminal
CANCEL, and retain pending identity/ACK ownership while the outcome is unknown.
It cannot return a definite canceled/not-granted result before cancellation is
proved, or infer cancellation from a dropped socket that may be a retry. No
automatic session fencing is authorized. The cancellation-vs-explicit-limitation
choice was asked asynchronously and is still pending. This page does not treat
leaving WAIT uncut as a fix for its pre-existing duplicate-waiter defect.

The prior K120 local investigation at
`/Users/mike/Documents/Codex/efs-k120/docs/status/2026-11/k120-flock-wait-reproduction-20261113.md`
was read only; it is a pinned seam reproduction, not a merged fix or live proof.

## Raw paths, hashes and cleanup

Authoritative final controls:
`/Users/mike/Documents/Codex/2026-11-18/efs-u4-20261118/work/raw/wait-joined-final-controls/`.
Historical six-family controls remain at `work/raw/resume-exact-committed/`.
`runs.json`, `source-manifest.json`, `source-unchanged.json`, per-run `record.json`
and `SHA256SUMS` retain full source/harness/binary hashes and exact commands.
Family-specific runs and failures are in sibling `setattr-family`, `xattr-family`,
`hold-family`, `flock-family` and `utimens-family` directories. The first resumed
passing runner output remains at `resume-final-local`; it predates comment-only
source clarification and is not substituted for the exact committed rerun.
The final handoff records the complete raw hash-manifest digest and cleanup.

No daemon or mount was started locally. Ordinary temporary harnesses self-clean;
explicit source/binary evidence, clone and ignored partial build objects are
intentionally retained. No process was killed or foreign tree deleted. The
shared checkout remains read only; original uncommitted files are preserved.
No merge, push or deployment. No sibling branch was merged.

Symbol conflict notes for the lead: `inode_rpc.c` client request functions and
shared recipe/catalogue; scalar `namespace.c` SETATTR; `xattr.c`; `session.c`
HOLD; `lock.c` receipt helpers; host handlers/pack/apply/group checks; and mtime
owner/capture/execute/receipt visibility and `opid_item`. In particular UTIMENS
and the window-intent guard overlap U2/U3's shared metadata files. Coordinate
those symbols explicitly; do not merge siblings to obtain progress.

## Blocking WAIT capacity witness

`scripts/evidence/u4/wait_cancel_capacity.py` links the actual opid fold/probe
implementation. With sequence 1 pending and completed sequences 2 through 17
occupying all 16 slots, recording sequence 1's terminal result returns NOMEM;
contiguous ACK cannot free the higher results first. Reserving sequence 1 before
higher operations avoids this capacity failure in the model. The original
inference that a new reservation format was necessary was too broad: the actual
client already bounds issuance to 16 positions above the oldest retained slot.
Thus sequences 2 through 17 cannot all be issued while sequence 1 is retained.
The new actual-admission control below demonstrates sufficient capacity without
a new reservation format or K131 change.
This is a design witness, not a WAIT fix or live qualification. Raw compile/run
commands, hashes and successful model assertions are in
`work/raw/wait-cancel-capacity/record.json` outside Git. Limits remain unchanged.

## Resumed WAIT work: terminal primitives and corrected capacity finding

New preparatory APIs `efs_lock_wait_grant` and `efs_lock_wait_cancel` share the
actual lock state machine and strict atomic receipt batch. A conflicting WAIT
returns AGAIN without recording a terminal refusal. Serialized CANCEL records
AGAIN; GRANT or CANCEL probes and replays whichever terminal result won first.
A delayed grant after cancellation cannot acquire; a delayed cancellation after
a grant cannot undo it. These APIs are not enabled by the existing WAIT wire,
queue, client wrapper or FUSE path; no production WAIT retry contract is claimed.

`tests/test_u4_wait_terminal.py` exercises actual lock bodies, memory KV and opid
code, GRANT-before-CANCEL, CANCEL-before-GRANT, duplicate-after-unlock, byte
restart, failed batches and the actual `opid_take_locked` admission function.
Holding low sequence 1 permits only sequences 2 through 16; the sixteenth higher
issuance is refused even when their local slots have retired. The oldest terminal
receipt then fits. The slot can retire only after terminal proof. No cache,
bitmap, deadline, timeout or fencing limits change. The prior capacity witness
is retained as a warning about bypassed admission, not an impossibility proof.

The updated `scripts/evidence/u4/local_receipts.py` has 45 controls: seven
candidates, seven runtime-failing compiled baselines, fourteen local harness
ASan/UBSan or TSan runs, and seventeen compiled assertion-killed mutants. New
mutants record conflict as terminal, omit cancellation receipt, bypass receipt
probe, or remove actual client issuance bounding. These are seam controls, not
product sanitizers or Linux qualification. Exact final source commit and raw
manifest are recorded in the external handoff. Initial passing resumed output:
`work/raw/wait-resume-controls/`; final committed-source output is recorded there.

`scripts/evidence/u4/wait_queue_witness.py` extracts the current production queue
functions with controlled ReadIndex/proposal/conflict seams and real pthreads.
It observes the same identity enqueued twice and both handlers proposing after
simulated socket loss. It joins both threads and verifies the queue drains.
This PASS reproduces the known defect; it is not a passing safety test, real
socket disconnect, quorum, fencing or shutdown proof. Raw output is retained at
`work/raw/wait-queue-witness-corrected/`. The first extractor incorrectly selected
a forward declaration; its compile failure is retained at `wait-queue-witness/`
and is not a mutant kill.

The remaining policy boundary is now precise: current synchronous FUSE lock
calls return an errno and discard their request state. Under a partition a
caller deadline can expire before GRANT/CANCEL is proven. Deadline-preserving
completion therefore needs an explicit unknown-outcome/retained-owner contract,
including close and drain handling, before it can safely replace the old path.
Alternatives presented to the user: retain the unresolved request in bounded
client state and refuse conflicting work until it resolves (recommended); wait
for terminal proof beyond the present deadline (requires explicit deadline-policy
change); or explicitly refuse WAIT until the new contract is approved. The
question remains pending. No answer or policy approval is inferred from elapsed
time. The queue ownership work below provides joins for identified callers; full
identity wire, durable command dispatch and retained client/FUSE ownership must
still be wired and proved before enabling mutation reply cuts.

## Shared waiter ownership, still behind the existing WAIT boundary

The host queue now allocates its entry on the heap. Identified duplicates join
one queued entry by UUID/epoch/sequence, share its result and hint, and retain a
reference while sleeping. Generation, inode, owner kind/id, domain, type and
range must match; a different immutable body fails PROTO. The completing owner
unlinks and broadcasts before releasing its reference; the final subscriber
frees the condition variable and entry. The old abort write now occurs under
wait_mu. Session-only WAIT remains unjoined because it lacks a request key.
This preparatory path does not put full identities on the WAIT wire or claim
that the host object, connection lifetime or cancellation contract is solved.

`tests/test_u4_wait_queue.py` invokes the now-updated
`scripts/evidence/u4/wait_queue_witness.py`: real pthreads and extracted production
queue functions prove one entry/one proposal for two identified subscribers,
changed-generation refusal, shared leader-loss completion, empty queues and
joined threads. The test deliberately still observes one proposal after simulated
socket loss: that remaining defect must not be hidden by the join fix. The
original duplicate/late-proposal witness remains retained unchanged externally.
The original source fails the new one-entry assertion after compiling. A
compiled no-join mutant fails that assertion too. Full source manifest and hashes
are retained by the expanded runner: 50 controls covering eight candidates,
eight runtime-failing compiled baselines, sixteen harness sanitizer runs and
eighteen compiled assertion-killed mutants. Wire and Linux/live gates remain
NOTRUN; reply cuts stay disabled. No deadline or retention limits increased.

The first expanded 50-control run retained one baseline fixture compile failure:
the extracted original host function requires HOST_LOCK_LEN=65, omitted by the
new harness. This is corrected explicitly in the fixture, with no product-code
change; the failed run at `work/raw/wait-joined-exact/` is retained and not counted
as a baseline kill. The corrected run is identified in the final handoff.

Final source controls PASS at `9790c245a` (full commit in raw source-manifest),
`work/raw/wait-joined-final-controls/`: all 50 controls passed, source unchanged.
The concern-map gate subsequently identified the two new waiter ownership
helpers as unmapped; both are now included in the lock/session concern. That
initial docs-check failure remains at `work/raw/wait-joined-docs.log`.

## 2026-11-19 resumed server work and fresh connectivity

Fresh bounded read-only Intel1 connectivity/inventory on 2026-11-19 returned 255,
Network is unreachable. No remote inventory executed, so no access, quietness or
reservation availability is inferred. No remote tree, gate, process, mount or
listener was created. U3 priority and ORCD fail-closed constraints remain. Full
Linux/live qualification remains owed; known unsupported Mac product builds were
not repeated. Raw log: `work/raw/20261119-intel1-inventory.log`.

Distinct current log kinds WAIT_GRANT=6 and WAIT_CANCEL=7 require the exact
81-byte full identity format and inode-owning group. Apply dispatch uses the
actual pending-conflict grant and first-terminal cancellation primitives.
Session-only encodings are refused for these kinds. Host wait proposals use
WAIT_GRANT for identified requests; production WAIT wire remains unchanged.
The host consumes exact stored terminal receipts before interpreting current
state and after proposals. A proven receipt survives a later lock/fence; an OK
proposal without a receipt remains BUSY/unknown. No timeout success is inferred.

Expanded production-body tests cover dispatch, wrong-group refusal, exact
length/identity checks, CANCEL replay after holder release/restart, GRANT before
CANCEL, cancellation visible while shared subscribers sleep, later competing
state/fence after commit, and proposal-without-proof. All threads are joined and
queues empty. Controlled ReadIndex/proposal/receipt seams are not live transport,
Raft, storage or FUSE proof. The new first failures at prior source are retained
in `work/raw/20261119-wait-log-before/` and `20261119-wait-proof-before/`.
A later fixture expected an OK proposal without a receipt to mean success;
that assertion failure is retained at `20261119-wait-proof-after/`, and the fixture
now supplies an explicit committed-result seam. It is not a mutant kill.

The reproduction runner now has 55 controls, adding five compiled mutants for
reinterpreted terminal state, later fence replacing a receipt, conflict recorded
as terminal by log dispatch, CANCEL dispatched as grant, and missing CANCEL group
ownership. Final verdict and exact tested commit are recorded in the external
handoff after qualification. Existing cache, bitmap, queue liveness interval,
caller deadlines and retry limits are unchanged; mutation reply cuts stay disabled.

The policy question has been narrowed: may FUSE return EIO at the existing
caller deadline while retaining the unresolved request and ACK slot, refusing
conflicting lock/close work until resolution? EIO would explicitly mean unknown,
not proof that no lock was granted. Alternative: refuse blocking WAIT until a
cancellation contract is approved. This question is pending; no policy change,
automatic session fencing or full WAIT wire/client integration is inferred.

The first 55-control run is retained at `work/raw/20261119-wait-exact-controls/`:
53 controls passed. The old FLOCK baseline lacked adapters for newly referenced
WAIT APIs (link failure); a fence mutant triggered -Wtautological-negation-compare
under -Werror (compile failure). Neither counts as a kill. Baseline adapters now
call only the original grant/refusal bodies, and the mutant uses a compilable
nonnegative terminal predicate to remove receipt precedence. Product code was
unchanged by these fixture corrections.

Final 2026-11-19 controls PASS at `work/raw/20261119-wait-final-controls/`:
all 55 (eight candidates, eight compiled baseline runtime assertion failures,
sixteen harness sanitizer runs, twenty-three compiled assertion-killed mutants).
Source-unchanged=true; final code/header/test/script/Makefile equality is retained
at `work/raw/20261119-source-equality.json`. Both fresh Intel1 retries remain
unreachable; final log is `20261119-intel1-after-server-work.log`.

The proposed bounded unknown owner is design only, not an enabled behavior:
retain immutable inode/generation, owner kind/id/session, range/type, request
identity and existing opid slot before the first send. An unproved GRANT or
CANCEL keeps the slot and contiguous ACK pinned; matching/conflicting lock,
close and drain paths must resolve that record before advancing. File-handle
memory may not own its lifetime after returning an errno. Terminal proof may
release the ACK slot, but a discovered GRANT still belongs to the caller's
lock state until a subsequent explicit lock/close operation handles it.
No automatic compensating unlock is assumed: a WAIT conversion may replace an
existing same-owner SH range, so blindly unlocking on a late GRANT would also
destroy that earlier ownership. Drain must report unresolved records within its
existing budget rather than deleting them or inferring session fencing. The
registry would be bounded by existing admission slots, never a timer or a larger
cache. These concrete consequences explain the pending FUSE policy question;
no retained-unknown behavior, timeout extension or rejection policy is silently
selected. Linux/product/live/cancel-on-real-disconnect gates remain NOTRUN.

## Retained client WAIT owner using existing unknown-result semantics

The earlier claim that a new errno policy necessarily blocks local retention
was too broad. EFS_ERR_NET already documents peer state unknown, and retained
lease owners already retain their ACK slot across that outcome. New internal
`efs_client_wait_request` begin/resume/cancel/reset APIs follow that existing
ownership pattern with no timeout, cache or fencing change. Immutable fields
include full identity, inode/generation, owner, type/domain and range. Admission
uses the existing nonblocking opid_try_begin; unresolved objects cannot reset
or be replaced. Cancellation is sticky before its first attempt; deadline
expiry invokes no transport and retains ownership. A never-submitted request
can retire locally. A callback must prove a terminal receipt before retirement;
OK without proof is BUSY, malformed proof remains PROTO/owned. No automatic
compensating unlock occurs on a discovered grant.

This is a caller-owned lifecycle primitive, with a synchronous transport callback
seam. It is not yet a global FUSE pending registry, close/drain integration or
an enabled WAIT wire. Callers must preserve the object's memory and serialize
it until terminal proof. No claim is made that the live WAIT path is now safe.
The remaining integration is engineering work and Linux/live qualification is
still owed; the earlier optional policy question does not authorize a different
errno meaning or automatic unlock.

`tests/test_u4_wait_owner.py` compiles actual client functions and the actual
shared admission tracker/current header. It checks unknown result/deadline
retention, identity/FileID/body consistency, sticky cancellation, invalid proof,
known grant/cancel outcomes, no retransmission after completion, local never-sent
cancellation and all 16 slots. `scripts/evidence/u4/wait_owner_controls.py` records
candidate, local ASan/UBSan and TSan harness controls plus six compiled assertion
mutants. Raw pre-fix callback-OK assertion is retained at
`work/raw/20261119-owner-before/`; corrected candidate at `20261119-owner-after/`.
That development failure exposed unproved success in the newly written primitive;
it is not represented as a pinned-base API regression. No unsupported Mac product
build was repeated. Exact final controls/source identity are in the handoff.

The first owner mutant run retained a never-retire mutant compile failure
(opid_end became unused under -Werror) at `20261119-owner-final-controls/`.
The mutant now references opid_end only for an impossible negative active slot,
so it compiles while deliberately leaking the live ACK slot. Compile failure
is not counted as a kill; all raw evidence remains.
