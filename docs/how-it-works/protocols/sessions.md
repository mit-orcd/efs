# Client sessions, fencing, open-unlinked files, and POSIX locking

**Implementation scope:** this page specifies the accepted design, not a
current deployment guarantee. The [public-path review](../../status/archive/spec-implementation.md)
records persistence, session, fixed-profile/repair and integrity limitations;
consult those gates before claiming this contract is implemented. Session and
revocation reads also depend on fresh quorum authority
([W82](../../backlog/work-items.md#w82)), not a cached completed read index.

[Architecture](../architecture.md) · [Transactions](transactions.md) ·
[Data protocol](data.md)

These four mechanisms share one foundation: a real client-session protocol.
It is specified here together with everything built on it.

## Client sessions and fencing

Several mechanisms — distributed locks, open-unlinked inode lifetime, append
reservation recovery, duplicate suppression — all depend on one magic
transition: "the client incarnation becomes stale." That transition is a
real protocol, because the naive version is one of the hardest problems in
distributed filesystems: **a network partition is indistinguishable from a
dead client**, and reclaiming a merely-partitioned client's locks or open
files on a timeout alone would change authoritative state on the word of a
failure detector.

**The protocol.** Every client operates under a **session**:

```text
session = { client_uuid, session_epoch, state }     (committed via Raft)
session authority for a client = shard hash(client_uuid) & 0xFFF
```

- Session records live on **sharded session authorities** (not one global
  session server — that would be a serializer and a single point of
  failure). A mount establishes its session with a Raft-committed epoch.
- Every mutating request carries `(client_uuid, session_epoch, op_id)`.
  **Shard leaders fence on the epoch**: a request naming a session epoch
  older than the committed one is rejected as stale (P3 — stale work is
  harmless, never accepted as authoritative). A leader answers from locally
  established session authority (below) — never from a cache it merely hopes
  is fresh, and never from a clock.
  **Storage members are sealed before the shards fence.** A storage member
  refuses a PUT from a session epoch below the floor it has sealed. Before a
  metadata shard's floor moves, the fence asks every storage member to seal
  the new floor: the member lets a PUT already in progress finish, then
  writes a synced certificate that survives a restart. The round needs a
  strict majority of the members and no explicit refusal; otherwise the fence
  does not complete. Before it stores a fragment, a member also asks the
  metadata group that owns the PUT's ticket whether the ticket is still
  admitted; a member the round did not reach learns of the fence from that
  answer and seals the epoch itself. It can still store a PUT whose ticket
  was confirmed before that group fenced. Such a fragment is an orphan: the
  metadata authority rejects its publication, so it never becomes visible
  (P3). The session check itself only reads the member's own certificate
  ([K54](../../status/k/K054.md), [K109](../../status/k/K109.md)).
- **The failure detector and the authority are separate roles:** heartbeat
  loss / connection death only decides *when* a session replacement may be
  **attempted**; **consensus decides *which* session is authoritative** —
  the epoch bump is a Raft commit on the session shard. A timeout alone
  never changes anything.
- Once the epoch bump has passed the **revocation barrier** below, the old
  session is dead everywhere: its **POSIX locks** are reclaimed by the lock
  authorities, its **open-unlinked leases** are dropped (the orphan inode
  becomes reclaimable, below), its pending **append reservations** are
  resolved as committed zero holes ([data protocol](data.md)), and its
  **dedup records are retained** so its in-flight retries are still
  recognized as duplicates rather than re-executed (I16).
- A fenced client learns on its next operation (`FENCED`) and must
  re-establish a session (new epoch, re-open state) before doing further
  work.

### Recovering a silent file delegation owner

A conflicting caller waits on a delegation whose owner is stopped, dead or
cut off, and fails after 30 s without progress. Nothing takes the delegation
over by itself: a disconnected callback, a leader election and elapsed time
prove nothing. The operator fences the owner's session, and that is all it
takes (D92):

```sh
efs-mgmt raft-session NODE:PORT fence UUID
efs-mgmt raft-session NODE:PORT termination-status UUID OLD_EPOCH
```

The release point is FINISH, which writes a receipt for exactly (UUID, old
epoch); the second command reads it. A fence that exits 1 before FINISH has
released nothing. One that exits 1 in `phase=cleanup` is past FINISH and has
released the rights, although lease and lock rows may remain. The fence also
ends a metadata barrier (truncate, setattr) of the fenced session, which is
then not applied. A later epoch of the same UUID inherits nothing.

The fenced mount may still be running. It uses a cache right only while it is
not known fenced and the session's owner group showed its epoch ACTIVE less
than 30 s earlier (asked at use, on a clock that counts suspend). It learns
of the fence from the first refusal: its recall long poll names a shard it
holds rights on, so an idle holder is told too. From then on `read()` and
`stat()` from its rights fail `EIO`, as do `write()`, `fsync()` and
`close()` (D86). Until then, and for at most 30 s after its last proof, it can
return bytes older than another mount has since stored, or accept a
`write()` that is never stored. Outside this bound: pages of a private or
`exec` mapping already in the kernel, and a paused virtual machine whose
clock does not advance.

### Revocation is a barrier, not an announcement

Committing `epoch+1` on the session shard does **not**, by itself, fence
anything. Metadata shards are independent Raft groups; a shard that has not
heard about `epoch+1` and is willing to act on its own cached view of epoch
`E` can still commit a mutation for the old client *after* the bump —
directly violating I23. "Leaders re-validate on doubt" is not a protocol,
because nothing tells a leader it should be in doubt.

So session state is a three-phase transition with a real barrier, and the
session record carries the set of shards that could possibly act on it:

```text
ACTIVE(E)  ->  FENCING(E+1)  ->  ACTIVE(E+1)

session record:
    { client_uuid, session_epoch, state, touched_shards }

touched_shards: a 4096-bit bitmap — bounded, and small (512 B)
```

**Registration (first use of a session on a shard).** Before shard S accepts
epoch E as authoritative, S must be recorded in that session's
`touched_shards`:

```text
S receives a mutation naming (client_uuid, E), and has no local record:
    S asks the session authority to register S for (client_uuid, E)
    session authority Raft-commits the bitmap bit
    -> only then may S cache "E is authoritative" and proceed
```

If the session authority and S share one Raft group, one committed command
may atomically record the bitmap bit and S's established epoch. Apply must
recheck the current ACTIVE epoch, preserve the rejection floor and respect
prepared key ownership. A preceding FENCING entry rejects this admission; a
following FENCING entry sees the committed participant. Different Raft groups
retain registration before establishment; missing rows never imply authority.

This is **once per (session, shard)**, not per request: a client that works
against 200 shards pays 200 registrations over the life of its mount. The
hot path is unaffected — an established shard answers from its own committed
state with no session lookup at all.

**Fencing.**

```text
1. session authority Raft-commits FENCING(E+1)
      -> no new shard may register for E from this point
2. touched_shards(E) is frozen by that same commit
3. FENCE(E+1) is sent to every shard in the frozen set
4. each shard, durably:
      rejects epoch E from now on
      resolves or aborts that session's undecided work
      ACKs the fence
5. only after every shard in the set has ACKed:
      session authority Raft-commits ACTIVE(E+1)
6. locks, open leases and append reservations of E may now be reclaimed,
   and the new session may begin authoritative work
```

Step 5 is the barrier: **nothing that depends on the old session being dead
may happen before it.** If a touched shard cannot be reached or cannot
establish authority, the new session **waits** — the correct
availability-for-safety trade, and not a new availability loss in practice,
since a shard that cannot establish authority cannot commit for the old
client either.

Note what this protocol deliberately avoids: it puts **no session lookup on
the I/O path**. Registration is once per shard per session; the barrier runs
only during recovery. Normal operations proceed on locally established
authority, which is exactly why the fence has to be explicit — nobody is
checking anything per request.

### Mutation coverage (K5: W134 with W72)

Every metadata mutation a mount sends names its session, and every apply
that changes session-owned state checks it. There is no stand-in identity,
no "absent row means OK" path and no compatibility switch.

**Mount lifecycle.**

```text
mount:        random client_uuid, epoch 1; CREATE the session on its owner
              shard (Raft commit). Mount fails if the cluster refuses it.
first use     the client (HOLD, FLOCK, APPEND, publication, REPORT, PUT
of a shard:   ticket, SETATTR, XATTR) or the serving host (namespace ops)
              REGISTERs the shard in touched_shards on the owner, then
              ESTABLISHes it on the shard (one REGISTER_ESTABLISH entry when
              both share a Raft group). The client caches the shard bit.
UNREGISTERED: the shard has no established row for this epoch. The client
              forgets the cached bit, admits the shard again and resends
              the same identity once.
FENCED:       the shard's rejection floor (or a newer established epoch)
              is above the request epoch. The mount stops mutating: every
              later mutation fails EIO locally without an RPC, and no
              request is ever resent under the old epoch.
unknown:      the owner has no session for this uuid (never created, or
              the cluster was re-formatted). Hosts never create a session
              on a client's behalf; the refusal is UNREGISTERED at the
              owner and the client treats it as FENCED.
```

The operation-ID retry identity (I16) is unchanged: a retry keeps its
`(uuid, epoch, seq)`, and the session check runs before any recorded
verdict is returned, so a fenced identity cannot read back a retained
result.

**Refusal codes.** `efs_session_accept` is the single local check.

| Local state on the shard | Result | Inode RPC status | FUSE errno |
| --- | --- | --- | --- |
| no row for the uuid | `EFS_ERR_UNREGISTERED` | `UNREGISTERED` (15) | re-admit once, else `EIO` |
| established epoch below the request | `EFS_ERR_UNREGISTERED` | `UNREGISTERED` (15) | re-admit once, else `EIO` |
| request epoch below the rejection floor | `EFS_ERR_FENCED` | `FENCED` (14) | `EIO`, mount fenced |
| established epoch above the request | `EFS_ERR_FENCED` | `FENCED` (14) | `EIO`, mount fenced |
| established epoch equals the request | `EFS_OK` | — | — |

**Coverage.** "Wire" is what the request carries. "Admit" is who registers
the touched shard. "Apply" names the replicated check that refuses the
identity after a fence, so a check that passed before proposal cannot
let a fenced mutation commit.

| Path | Wire | Admit | Apply check | Before K5 |
| --- | --- | --- | --- | --- |
| CREATE, MKDIR | opid suffix (mandatory) | host, served dentry shard | `efs_session_prepare_namespace` / opid window | opid optional; host created unknown sessions |
| retained CREATE (FUSE) | `efs_opid_req` in the request | host | same | already mandatory |
| UNLINK, RMDIR | opid suffix (mandatory) | host | same | opid optional |
| LINK | opid suffix (mandatory) | host | same | opid optional |
| RENAME_AT | opid suffix (mandatory) | host | same | opid optional |
| SETATTR size (truncate, D25) | opid suffix (mandatory) | client, inode shard | opid window on the inode shard | apply used the legacy accept |
| SETATTR mode/uid/gid | opid suffix (mandatory) | client, inode shard | SETATTR command session bytes | no identity |
| SETATTR times (utimens) | opid suffix (mandatory) | client, inode shard | UTIMENS command session bytes (inode copy) | no identity |
| XATTR set/remove | session suffix (mandatory) | client, inode shard | XATTR command session bytes | no identity |
| HOLD open/close (lease) | session suffix (mandatory) | client, inode shard | `efs_lease_open` | suffix optional, stand-in UUID |
| CREATE with `EFS_CREATE_F_HOLD` | opid suffix (mandatory) | host | lease key bound to the request session | stand-in UUID from owner |
| FLOCK / fcntl grant | session suffix (mandatory) | client, inode shard | `efs_lock_grant` | suffix optional, stand-in UUID |
| FLOCK / fcntl release, GETLK | session suffix (mandatory) | — | host gate before release; GETLK is a read | suffix optional |
| APPEND reservation | opid + ACK suffix (mandatory) | client, inode shard | `efs_meta_capture_append` / append apply | absent suffix accepted |
| lease edges (OPEN/CLOSE/CLEAR_PENDING, D25) | identity in command | client | guarded edge apply | already strict |
| publication / admit / retire (D25) | identity in request | client | publication apply | already strict |
| PUT ticket admit / retire | identity in ticket | client | ticket apply | already strict |
| REPORT_CHUNKS | session suffix (mandatory) | client, lane shards | REPORT mapping/activation guards | suffix optional |
| lane bootstrap | none | — | none | none |
| data PUT / DATA_COMMIT | none | — | none (targets do not fence) | none |
| `efs-mgmt` raft-* smoke commands | own session, created per call | mgmt | same as the path it drives | none |

Lane bootstrap only creates the empty lane rows a file's layout already
implies; it changes no user-visible state, so it is not session-scoped.
Data targets do not fence by design; the metadata publication that would
make a fenced write visible is refused instead. The raw command submit
RPC (`efs-mgmt raft-submit`, session commands) proposes commands whose
apply checks are listed above; it is an operator interface, not a client
path, and a command without session bytes is refused by those applies.

**Transaction-owned paths.** Multi-shard transactions (regular-file
utimens, APPEND reservation and completion, session-owned barrier
retirement) prepare the inode shard's local session row with its unchanged
exact image ahead of the plan. The executor authorizes that image from its
own bytes (`session_owner_capture` in `src/meta/append_plan.c`, the
`efs_session_accept` rules) before preparing it. A check on one read and a
CAS on a later read would let a fence landing between them become the
comparison base. A fence after the capture fails the owner PREPARE; a
fence after the PREPARE waits behind the standing guard until the
transaction resolves. Since K132 the unchanged image is prepared as a
shared exact-value guard (`host_owner_row_unchanged`), not an exclusive
intent, so the session's own transactions no longer exclude one another,
and the ATOMIC append entry applies under such guards without writing the
row or bumping its version; an exclusive intent on the row still refuses it.

**Client latch.** The mount's `session_started` and `session_fenced` flags
are read without a lock on every mutation, so every access is atomic
(acquire loads, release store, and an exchange that elects the one fencer
that logs).

### Duplicate suppression must be bounded state

I16 requires that a replayed mutation cannot apply twice, and the fencing
rules above require dedup records to survive an epoch bump. At billions of
files and trillions of RPCs that must **not** mean one permanent row per
operation — that is an unbounded, permanently growing table on every shard.
The retained state is a window, not a history:

```text
per (client_uuid, session_epoch) on each shard that served it:
    highest_contiguous_seq      one integer: everything at or below is done
    completion window           small bitmap for out-of-order completions
                                above the watermark
    bounded reply cache         responses for the few in-flight ops that
                                could still be retried
```

A request at or below `highest_contiguous_seq` is a duplicate by definition
and needs no per-op record. Only the ragged edge — operations completed out
of order above the watermark — costs a bit each, and the window is bounded
by the client's allowed in-flight depth.

**Reclamation is driven by acknowledgement, not by elapsed time.** The
failure model allows a message to be delayed arbitrarily and duplicated
([the spec §2](../architecture.md)), so no timer can *prove* that a
straggler will not arrive — a "retention window" would be an assumption the
network never agreed to. The client instead carries a **response-ack
watermark**: the **highest *contiguous*** sequence number whose reply it has
received, and the shard may release result state at or below it. Contiguity
is not pedantry — replies arrive out of order, so a watermark defined as
"the highest sequence whose reply arrived" would let reply 100 arriving
before 99 authorize discarding 99's result while 99's retry is still in
flight. A later duplicate at or below the watermark is then answered as
already-completed — cheaply, and without re-executing.

The reply cache matters more than it first appears, because for some
operations "it already happened" is not a sufficient answer. If an
`O_APPEND` reservation reply is lost, the retry of that same op-ID must
recover **the same offset** — a fresh reservation would allocate a second
range and leave a permanent hole. The retained reply, not merely a
completion bit, is what makes the retry idempotent.

For a **live** session, records are reclaimable once the client's ack
watermark has passed them. For a **fenced** one, requiring the watermark too
would leak forever: a dead client never sends another acknowledgement, so
its reply state could never be released. The revocation barrier is what
makes that unnecessary — once `epoch+1` is committed and every touched shard
has been fenced, a request carrying the **old epoch** is rejected on the
epoch alone, without consulting any per-request state. So the rule is:

```text
live session      release at or below the ack watermark
fenced session    once the revocation barrier has completed and the
                  outstanding ambiguity is resolved, drop the whole
                  epoch's dedup state — old-epoch requests are rejected
                  by epoch, not by lookup
```

Transaction decision records
([transactions.md](transactions.md)) have the matching condition:
reclaimable once every participant has acknowledged the decision and no
recovering participant can still ask for it.

### Ambiguous completion is resolved by identity (W155)

A request whose reply was lost after it was sent, or whose retry budget ran
out after a send, has an **unknown** outcome: the server may have applied
it. The client never turns that into an error by guessing. Before failing
it resolves the request against its receipt, under the **same identity**
and a fresh bounded window (8 s, built in):

```text
identified directory op    receipt = the op-id window above (durable)
  (CREATE/UNLINK/LINK/      re-send the identical request: a completed id is
   RENAME_AT)               answered from the window, a new one runs once
REPORT_CHUNKS (sync)       receipt = per-host table keyed by (session,
                            publication id), in memory and bounded
                            ask each host the REPORT reached
                            (EFS_REPORT_F_RECEIPT, runs nothing):
                              applied  -> success
                              partial  -> STALE (replay the CAS losers)
                              pending  -> wait and ask again
                              else     -> re-send the same publication id
```

The REPORT receipt is not in Raft on purpose (an entry per REPORT would undo
K32). Its absence (eviction, a restarted or different host) is never read
as "not applied": the same publication id is sent again, which the REPORT
path already makes idempotent (a committed record skips, a W77 unit joins
its deterministic transaction). A duplicate that reaches a host while the
first attempt still runs there joins it instead of running beside it.

**A publication id that was aborted (K211).** In a REPORT whose records all
publish in staged sets, the first set can be refused (another mount's
transaction on a row of the set, whether this member or the other group's leader
refused the PREPARE), or found decided ABORT (the finisher or recovery). Once
that ABORT is recorded, no resend of the id can succeed and nothing of the set
applied or will, so the REPORT answers "aborted"
(`EFS_INODE_RPC_REPORT_ABORTED`) instead of BUSY or STALE. The mount sends the
same records under a new id, inside the flush budget, after a pause that grows
while the answers repeat. For a waiting caller it starts again after a STALE
round's replay: records that waited the longest pause are mostly STALE when
sent. A background pass stops at its third such answer, and the loop yields to a
caller waiting for the inode; a flush that ends this way ends as EBUSY. A
record that an earlier send did publish is not applied twice: its PUT ticket
is keyed by the PUT identity, not the publication id. A set that stands behind
other units, and a REPORT split into single units, never answer this. The
resolution above maps an "aborted" answer to its resend to STALE (replay).

Only an outcome still unknown when the window ends is an error (EIO for a
flush or close), and the client line says so with the request identity
(`report-resolve id=… outcome=unknown`, `inode-rpc: resolve … outcome=unknown`).
The server lines carry the same identity (`report-receipt`, `opid-receipt`),
so a failure, its retries and the server's verdict join exactly. Nothing
here assumes rollback or old-or-new atomicity: a resolved request is the
server's recorded verdict, an unresolved one stays unknown.

## Open-unlinked inode lifetime

I6/I7 allow `nlink = 0` while a file is open. The lifecycle:

```text
nlink -> 0            => inode enters ORPHAN state
valid open references => still readable/writable (I19)
reclaim only when     nlink == 0 AND no valid open reference can exist
```

**All of this state is keyed by `FileID = (ino, inode_generation)`, not by
`ino`.** The data plane already scopes every object by the file's
incarnation ([data.md](data.md)); inode-scoped *ephemeral* state needs the
same protection, and for the same reason. An ino is reclaimed and reissued;
a delayed CLOSE, UNLOCK, or reservation-resolution naming `(ino=100, gen=7)`
must not touch `(ino=100, gen=8)`, or one file's straggler silently releases
another file's lock or drops its open reference. The rule is general: **an
operation acting through an inode handle validates the inode generation
before it changes anything**, and a generation mismatch is a stale-handle
error, never a successful no-op.

Open/close must **not** become heavyweight durable metadata mutations on the
hot path. The mechanism is **one session-scoped open lease per
(FileID, session)** — not one mutation per file descriptor:

```text
session's FIRST open of an inode:
    inode authority (inode_shard) Raft-commits  add open_session(session_id)
further local opens/dups of the same inode:
    free — tracked inside the client session, no metadata mutation
session's LAST close of the inode:
    inode authority commits  remove open_session(session_id)
session fenced:
    its open_session entries are stale; any authority may lazily verify
    against the session authority and drop them

reclaim when:  nlink == 0  AND  open_sessions == empty
```

This deliberately puts open-lifetime coordination on the inode shard, but
only **once per session/file lifetime** — not per I/O and not per
descriptor. That is a semantic serialization (P1): the coordination exists
because POSIX open-unlinked semantics require it, and it costs one Raft
entry at each end of a session's use of a file. A fenced (dead) client's
leases are safely retired by recovery, and a stale session's lease can
neither keep an inode alive nor be reused (I19). Reclaim is L6.

The production FUSE CREATE path combines its first OPEN with clearing the
exact pending-CREATE token in one sequenced lease edge. It retains the
exact combined edge and pending token while that edge is unresolved. A proven successful
edge settles adoption before releasing that ownership; cleanup first proves the
same edge, then compensates its OPEN with CLOSE and avoids a duplicate
CLEAR_PENDING. A proven negative OPEN leaves ordinary pending-token cleanup
responsible for the CREATE. Existing local open ownership retains the
separate adoption path, and all waits share the caller’s original deadline.

## Distributed POSIX locking

`fcntl()` byte-range locks and `flock()` must have **one global lock state**
across clients — a lock taken on client A must conflict with a lock requested
on client B. POSIX advisory locks do not fence ordinary reads/writes (an
application that ignores locks is allowed to), so the data path is untouched;
but every participating lock request must see the same authoritative state.

- **One lock authority per inode.** Lock state for a file lives on
  `inode_shard(ino)`, as `(FileID, start, end, owner)` records with overlap
  conflict checking, mutated through that shard's Raft log. This deliberately
  serializes lock *management* for one file — acceptable, because an
  application using record locks has explicitly asked for coordination; it is
  a semantic serialization (P1), not an accidental one. Splitting arbitrary
  overlapping ranges across shards is rejected: range overlap is not
  partitionable, and the common case (whole-file `flock`, small-range
  `fcntl`) is cheap on one authority.
- **Owner identity is per namespace, because Linux ownership is.** A single
  process-based owner token would model only classic `fcntl()`. Both
  `flock()` locks and OFD `fcntl()` locks are associated with the **open
  file description**, so duplicated descriptors (and descriptors inherited
  across `fork`) *share* them, while classic `fcntl()` locks are owned by
  the process and are dropped by closing any descriptor for the file. The
  owner token therefore differs by namespace:

  ```text
  classic fcntl  -> (client_uuid, session_epoch, process_id)
  OFD fcntl      -> (client_uuid, session_epoch, open_description_id)
  flock          -> (client_uuid, session_epoch, open_description_id)
  ```

  The client assigns a stable `open_description_id` per open file
  description and reuses it across `dup`/`fork`, which is what makes shared
  ownership work across a cluster. Locks are released on close/process exit
  as usual; a *dead client* is handled by the session protocol above — once
  its session is fenced, the lock authority reclaims every lock owned under
  that epoch, whichever namespace. Blocked waiters are woken in order.
- **Lock conflict domains (Linux target, stated precisely).** There are
  **two conflict domains, not three namespaces** — a distinction that is
  easy to get wrong, because the three lock *kinds* do not map one-to-one
  onto them:

  ```text
  record-lock domain (one domain, two ownership kinds)
      classic fcntl   owner = (client_uuid, session_epoch, process_id)
      OFD fcntl       owner = (client_uuid, session_epoch, open_description_id)
      -> the two kinds CONFLICT with each other by byte range, even
         within one process on one file descriptor

  flock domain
      flock           owner = (client_uuid, session_epoch, open_description_id)
      -> independent of the record-lock domain
  ```

  Ownership and conflict are separate questions. Classic and OFD `fcntl`
  locks differ in *who owns them* and in when they are released (any close
  vs. last close of the description), but they are the same kind of record
  lock and a conflicting pair blocks — POSIX.1-2024 specifies this for OFD
  locks, and Linux has behaved this way since 3.15. So the authority
  evaluates both kinds against one another in a single byte-range domain,
  keyed only by owner token. `flock()` is the genuinely separate one: it is
  not POSIX, and its independence from record locks is **Linux behavior**
  that efs reproduces because it targets Linux. Locks owned by an
  open file description are shared by duplicated and inherited descriptors
  in both domains. When a session is fenced, every lock owned under that
  epoch is reclaimed, in both domains.

### Blocking waits: the wait lives on the authority

`F_SETLKW` and blocking `flock` are where "distributed" stops being a
placement detail. The protocol:

```text
client -> lock authority (the inode's shard leader):
          LOCKW(FileID, range, type, owner, op_id)
    conflicting -> the request stays OPEN at the leader; the waiter enters
                   an in-memory queue in arrival order
    grantable   -> the lock record commits via Raft; the held RPC replies
release/unlock -> the leader scans the queue in FIFO order and grants every
                  waiter whose request no longer conflicts; a waiter that
                  still conflicts stays queued
```

- **The grant is the reply.** A blocking lock request is a long-lived RPC
  the leader answers only when the lock is granted or the wait fails. No
  polling, no client-side retry loop, no timer. The wait queue is leader
  memory, not Raft state: a wait has no durability value (the client can
  always re-ask), and replicating it would put lock *contention* on the
  WAL.
- **Fairness rule.** Grants are made in arrival order; a still-conflicting
  waiter does not block non-conflicting requests behind it — except that a
  queued *exclusive* request stops later overlapping *shared* requests from
  being granted ahead of it, so an exclusive waiter cannot be starved by a
  shared-lock stream. POSIX requires no fairness at all; this is the
  cheapest rule that makes starvation impossible rather than merely
  unlikely.
- **Failover: the client re-issues, and the op-id makes it safe.** If the
  lock authority's leader changes while a wait is outstanding, the held
  request fails with it; the client re-issues the *same* `(op_id)` request
  to the new leader. Idempotency (I16) covers the case where the old leader
  committed the grant just before failing — the re-issued request finds the
  recorded grant and returns it instead of queueing again. FIFO order is
  not preserved across a failover; failover is rare, and fairness is
  policy, not correctness.
- **A fenced waiter is dequeued and never granted.** The revocation barrier
  already requires every touched shard to "resolve or abort that session's
  undecided work"; a queued lock wait is exactly that. The fence drops the
  queue entry and fails the held RPC, so a dead client's blocked syscall
  cannot wedge behind a lock it will never release, and a session fenced
  while waiting is never granted the lock.
- **Interruption cancels by op-id.** A signal (`EINTR`) aborts the wait
  locally; the client sends a cancel naming the wait's op-id. The cancel is
  idempotent: if the grant raced the cancel, the client owns the lock and
  simply unlocks it.

### Range algebra is POSIX's, unchanged, on one authority

Because every record for one inode lives on one shard, the authority runs
exactly the local algorithm:

- a record covers `[start, end]`; `flock` is the whole-file range in its
  own domain;
- a partial unlock **splits** a record; adjacent same-owner, same-type
  records **merge**;
- a type change (`F_RDLCK`→`F_WRLCK`, `LOCK_SH`→`LOCK_EX`) converts in
  place, or queues like any other request while a conflict remains;
- `F_GETLK` is a leader read (no Raft entry) reporting the first
  conflicting record — the owner mapped back to a client-local pid for
  classic `fcntl` — or `F_UNLCK`.

**Resource bound.** Splitting makes the per-inode record count adversarial
— a process can lock and unlock alternating bytes and grow the table
without bound. The authority caps records per inode and returns `ENOLCK`
past the cap; that is the POSIX error for exactly this condition.

### Deadlock detection: same-inode only — and that is conformant

POSIX lists `EDEADLK` under errors `F_SETLKW` **may** fail with, not shall,
and Linux itself detects deadlock cycles only for classic `fcntl` locks
(OFD `fcntl` and `flock` waits are never checked). efs matches that
exactly:

- **Same-inode cycles are detected.** The lock authority holds the complete
  wait-for graph for its inode — the holder set plus its wait queue — so a
  cycle among byte ranges of one file is caught and the incoming request
  fails `EDEADLK`.
- **Cross-inode cycles are not detected.** A cycle spanning two files can
  span two shards and two clients, and no single authority ever sees the
  whole cycle; a distributed wait-for protocol is rejected as cost and
  complexity on a path that is rare and self-inflicted. This is conformant
  because detection is a MAY — and no wait is ever *stuck*: every blocked
  wait is interruptible by signal and is torn down by session fencing, so a
  deadlocked application can always be killed out of it.
