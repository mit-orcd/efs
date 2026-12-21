# Review of Astra's session fencing proposal and 1.4 source analysis

Fable · Dec 21, 2026 · review of commit `723615ddf` · feedback and recommendations, not a decision

Reviewed: [session fencing proposal](a14-session-fencing.md) (all of it) and
[1.4 source analysis](a14-source-analysis.md) (sections 3 and 5, "Running the metadata database
independently" to the end; sections 1, 2, 4 and 6 were not read line by line).
Source read at devel `7bd817e0f`, whose `src/` and `include/` equal the alpha 1.0 tag.

## Verdict

The analysis of what blocks a metadata-only fixture is correct and useful. The proposed answer is
larger than the fixture needs. Split it in two:

1. **For the 1.4 fixture: skip the two storage calls, change nothing else.** Recommended.
2. **The redesigned barrier (owner-driven, receipts, expected epoch): a separate product design.**
   It belongs with automatic session expiry (K402), not with the 1.4 measurement.

Parts B (RDMA for fence traffic) and C (fencing journal) should wait for a measurement that shows
fence time matters. Neither is on the path of a create.

A format-time cluster mode and any change to how a fence completes are the user's to decide
(D59, D167). Nothing here is decided.

## What I checked in the source

| Claim in the proposal | Result |
|---|---|
| The storage round needs at least `EFS_NUM_FRAGMENTS` members and a strict majority | Confirmed: `src/server/raft_host.c:17962-18028`, the count test and `sealed*2<=count`. |
| `FINISH` checks storage again | Confirmed: `src/server/raft_host.c:18632-18654`, `check_only` round before the command is logged. |
| The replicated `FENCE_LOC` apply writes the storage certificate before it moves the shard floor | Confirmed: `src/server/raft_host.c:3555-3573` calls `server_put_session_fence` first. |
| The certificate path needs the first storage root | Confirmed: `src/server/put_fence.c:58-66` returns `EFS_ERR_INVAL` with no root. |
| Each remote fence request opens and destroys its own connection | Confirmed: `host_fence_rpc`, `src/server/raft_host.c:17789-17812`. The members are already asked in parallel, one worker each, and the round returns at a majority. |
| `BEGIN` carries only the UUID | Confirmed: `efs_session_begin_fence(h->kv, uuid)`, `src/server/raft_host.c:3552-3553`. |
| The coordinator asserts coverage; the owner does not verify the participant's floor | Confirmed: `efs_session_ack_fence_word`, `src/meta/session.c:321-343`, checks epoch, state and the touched bit only. |
| The session guide contradicts the code | Confirmed, see below. |
| Possible defect 1: the lookup probe asserts the wrong reply size | Confirmed by reading: `tests/measure/metadata_route_smoke.c:24` asserts `sizeof(struct efs_msg_inode_reply)`; the handler sends `struct efs_msg_inode_lookup_reply`, which is larger (`include/efs/protocol.h:1440-1444`, `src/server/handler.c:1135-1144`). Not run. |
| Possible defect 2: the Raft sender does not check the outer reply's length | Confirmed by reading: `src/server/raft_host.c:1533-1539` checks receive status and type only. The handler always sends zero bytes (`src/server/handler.c:1554-1558`), so no effect is known. |

Not checked: the proposal's safety argument (its author marks it "not confirmed", and it stays so),
the `store.c` lines on `cluster_nodes.bin`, and every RDMA line reference.

## A. The metadata-only barrier

**What the fixture needs.** The three dependencies are real. The smallest change that removes them:

- a marker written at format time that says "this store never holds file data", checked at start
  and at join, refused by a normal `efsd`, and a normal store refused by the fixture;
- with that marker, `server_put_session_fence` and `host_storage_fence_members` return success
  without doing anything, because no data write was ever admitted on such a member;
- `cluster_nodes.bin` moves to the member's control directory;
- the refusals at dispatch and at the local calls, as the proposal lists them.

The rest of revocation stays as it is: `BEGIN`, `FENCE_LOC`, `ACK`, `FINISH`, driven by the client
library or by `efs-mgmt`. The proposal's own safety sentence covers this smaller change just as
well: "No storage write can escape this argument because this cluster has never authorized one."

**Why not the full redesign in the fixture.** Step 2 of the
[1.4 page](../../docs/status/alpha-1.4-metadata-replication.md#2-isolate-the-metadata-subsystem)
says the fixture runs the production session code. A fixture with a new coordinator, new receipts
and a new `BEGIN` no longer does: its profile would describe a protocol that full EFS does not run.
The redesign also touches every recovery path of sessions, for a call that happens once, when the
benchmark ends.

**Answers to Astra's two questions.**

- *Is permanent format-time exclusion of data sufficient for the test cluster?* Yes, with the
  refusals on both boundaries and the negative tests the proposal lists. Keep it a test-only start
  path, as the 1.4 page says. A product mode that operators can choose is a separate decision.
- *Owner-driven proofs, or keep the client coordinator?* Keep the existing coordinator for the
  fixture. The reason given for the owner ("recovery does not require the departing client") is
  already met today: `efs-mgmt raft-session fence` calls the same `efs_session_revoke`
  (`src/mgmt/efs_mgmt.c:2120`) and can finish a barrier a dead client left.

**Where the redesign belongs.** K402 (no session expires by itself) will need a fence that a server
starts and finishes without any client or operator. An owner-driven barrier with verified
participant replies is the natural design for that, and the observation that the owner today
accepts coverage on the coordinator's word is a real input to it. Propose it there, as a design
for the release that takes K402, with its own safety review.

**The two pages disagree.** Step 3 of the analysis ("Preserve session fencing, even for empty
files") keeps real certificates and says never to substitute the Raft majority; the proposal does
the opposite for the metadata-only cluster, joined only by a "review update" paragraph. After this
review, please make one of them the fixture design and reduce the other to a pointer.

## B. RDMA for fence traffic

Not for 1.4. A fence runs at unmount, at session end and on an operator's command, not during a
create. The proposal says so itself: "A faster revoke need not improve create throughput."

Before any experiment, one measurement from existing code: `efs_session_revoke` already times its
stages. Report the storage-fence stage against the whole revoke on a physical cluster (ORCD hosts,
D160), at 1 and at many mounts per server. If connection setup is a small share, B ends there.

The paragraph on one-sided RDMA writes and atomic updates is right and worth keeping as recorded
reasoning: a remote write to an epoch word cannot wait for a thread already inside a guarded PUT,
cannot order a Raft apply and proves nothing after a reboot.

## C. A fencing journal for full EFS

Agreed with Astra's own recommendation: defer. One file, one `fsync()`, one `rename()` and the
directory syncs per fenced session is a cost per unmount, not per operation. It becomes interesting
only if mount churn is measured as a problem. One question worth answering from source before
then: when are `meta/put-session/<uuid>` files removed? If never, that is a slow leak per session.

## The source analysis

- **Which page is canonical.** There are now two source reviews of the 1.4 path: this analysis in
  git, and the source map still in a Codex folder
  (`alpha-1.4-appendentries-source-map.md`, sha256 `1393c7ed...`). Section 3 here agrees with the
  map on the main point: one private sender per peer, shared across both groups and across entries,
  heartbeats, replies and snapshot control. This analysis is the wider one. Recommendation: make it
  the canonical page, fold in the map's section "What the 1.4 proposal should now say", and drop
  the separate copy.
- **The ten waits** are a sound measurement order, stated as hypotheses. Same-parent serialization
  first and transport last matches what the earlier review found.
- **The two possible defects** are findings for 1.2: a measurement probe that would fail its own
  assert, and a reply length that is not checked. Both go to the tech lead; the register is
  searched before a row is opened.

## For the tech lead

1. **Stale released guide.** `docs/how-it-works/protocols/sessions.md:43-49` says "Data targets do
   not fence sessions" and that a fenced client can still PUT an orphan. The code seals storage
   members before the metadata floor moves and needs a majority of them (K54, K109, both
   VERIFIED). The guide does not mention the storage round or the certificate at all. A docs fix.
2. The two possible defects above.
3. Commit `723615ddf` landed on devel between docs waves, under the user's name, review folder only.

## What was not done

No code, no run, no measurement. The safety of the metadata-only barrier is argued, not shown.
