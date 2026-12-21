# Session fencing without a fragment store

**Astra · proposal for Fable · Alpha 1.4 investigation · NOTRUN**

[Source analysis and isolation plan](a14-source-analysis.md#running-the-metadata-database-independently) · [Alpha 1.4, step 2](../../docs/status/alpha-1.4-metadata-replication.md#2-isolate-the-metadata-subsystem) · [Current session contract](../../docs/how-it-works/protocols/sessions.md#revocation-is-a-barrier-not-an-announcement)

**Decision requested.** For a freshly formatted, permanently metadata-only test cluster, let the session owner finish revocation from committed metadata evidence alone. Use the real namespace, sessions, membership, Raft, synchronous log, KV store and recovery. Start zero fragment services. Do not create dummy data roots, fabricate storage votes or put a file per session on the metadata volume.

Keep the existing storage barrier on every data-capable cluster. Evaluate persistent RDMA connections for fence traffic independently. A second, optional experiment below would replace individual storage certificate files with a batched durable journal. Neither optimization is required to isolate the database.

D167 schedules the investigation. This proposal changes no release decision. K402 concerns **when** to fence a dead client. This proposal concerns **how** an authorized fence completes. It adds no timeout, failure detector or permission to break a live session. Source references below use `devel` at `4a98e82a5199177eafb15e42bcb4d62f9c3d17f8` (docs/status/decisions.md:64–74, docs/status/k/K402.md:1–14).

## Why even an empty-file benchmark needs a change

`efs-bench --meta` ends its session on shutdown. Revocation enters FENCING, asks storage members to seal the old epoch, advances each touched shard’s rejection floor, records the acknowledgments, then finishes and cleans up. The floor is the lowest epoch that may still be admitted. The current client sends the participant acknowledgment after the local fence succeeds (src/client/efs_bench.c:1187–1189, src/client/node_cache.c:1344–1358, src/client/inode_rpc.c:5765–5784, src/common/session_revoke.c:311–326, src/common/session_revoke.c:448–550).

Three dependencies defeat a simple startup switch.

| Current dependency | Consequence for isolation |
|---|---|
| `host_storage_fence_members` requires at least `EFS_NUM_FRAGMENTS` members, currently three, and a strict majority. FINISH checks storage again (include/efs/common.h:47, src/server/raft_host.c:17962–18028, src/server/raft_host.c:18632–18654). | An empty set cannot provide this proof. Counting metadata voters as storage members invents evidence. |
| Replicated `FENCE_LOC` calls `server_put_session_fence` before advancing the shard floor. The certificate path requires the first storage root. Sealing can also sweep PUT streams (src/server/raft_host.c:3555–3573, src/server/put_fence.c:56–66, src/server/put_fence.c:261–267, src/server/put_fence.c:297–324). | Removing just the client’s storage RPC leaves a file dependency inside Raft apply. |
| Peer discovery persists `meta/cluster_nodes.bin` under storage roots (src/server/store.c:3744–3748, src/server/store.c:3786–3808, src/server/store.c:3821–3825). | Move discovery records to the test member’s control directory. The database still needs durable local storage. |

**Contract discrepancy for review.** The session guide allows a stale client to leave an immutable orphan and says targets do not fence. Current code checks a ticket, then holds a session and stream guard over the local PUT. K54 requires a returning member to reject the old epoch. Use the stronger implemented behavior for data-capable clusters. Reconcile the guide separately (docs/how-it-works/protocols/sessions.md:43–49, src/server/put_upload.c:119–145, src/server/put_upload.c:165–179, src/server/put_fence.c:380–388, docs/status/k/K054.md:10–14).

## A. A metadata-only barrier

### The condition that makes it safe

Choose `METADATA_ONLY` or `FULL` at format time. These are proposed values. Bind the selection to the cluster identity, durable member store, committed formation record in both groups, snapshots and peer declaration. Before serving, verify that all available records agree. A joining peer must agree before admission. Refuse unknown modes, missing evidence on restart, mixed clusters and attempts to open a data-capable store in the fixture. No in-place switch.

In `METADATA_ONLY`, refuse ticket admission, publication, file payloads, rebuild, packing and fragment cleanup before dispatch or proposal. Check nested commands, local calls and background work too. Reject a snapshot with data obligations. The test must fail if it reaches a fragment or erasure-coding operation. Never infer the mode from a client flag, an empty file, a missing device, an empty node list or zero recent PUTs. These checks are needed at both the command and storage boundaries (src/server/handler.c:511–706, src/server/handler.c:1554–1581, src/server/raft_host.c:18694–18710, src/server/raft_host.c:19219–19225, src/server/raft_host.c:14990–15071).

### How one fence completes

Let `U` be the client UUID and `E` its current epoch. The coordinator is the leader of the existing session-owner shard. The client or operator can initiate a fence and later query its outcome. The coordinator drives it to completion even if the initiating client dies.

1. **Freeze.** Commit `BEGIN(U, expected=E)`. At apply compare the expected epoch, reject overflow, advance to `FENCING(E+1)` and freeze the touched bitmap. Key retries by cluster, UUID and old epoch. A retry resumes this barrier or reads its completion record. It must never start another epoch. The expected-epoch check is a proposed addition to the current UUID-only BEGIN (src/server/raft_host.c:3550–3554, src/meta/session.c:214–274, src/meta/session.c:277–297).
2. **Fence participants.** Group the frozen bits by their actual Raft group. Send bounded requests in parallel using the existing word and mask representation. Each group verifies the owner’s committed barrier and its own shard ownership. It orders the floor change against mutations and pending intents. Apply `reject_below = max(reject_below, E+1)`, invalidate prior replay windows and stop stale queued lock grants. Preserve BUSY on unresolved conflicting work. In this mode only, omit the local PUT certificate call. Record a participant receipt with the floor change in the same apply batch. Return only the exact bits settled by committed, successful apply (src/common/session_revoke.c:311–326, src/server/raft_host.c:3555–3584, src/meta/session.c:505–550, tests/test_namespace_session.c:87–107).
3. **Collect proof.** Only the coordinator submits coverage to the owner log from verified participant replies. Remove the ability for an ordinary client to assert coverage or completion. Bind each reply to cluster, mode, UUID, source and target epochs, group, placement revision, request ID, exact mask and committed result. Validate the responding group through current peer identity and leadership. Reject foreign bits. Repeated matching bits are idempotent. On placement change stop, resolve the authoritative placement and re-prove affected bits before proceeding. A transport receipt or an index alone contributes no bits.
4. **Finish.** Commit `FINISH(U, E+1)` only when the owner is still fencing that exact epoch and every frozen bit is covered. Recheck this at apply. Atomically publish `ACTIVE(E+1)` and the completion record for `E`. This commit is the global revocation point. An empty touched set needs no participant RPC. It still needs an owner decision. Do not reopen old epoch admission on timeout (src/meta/session.c:321–347, src/meta/session.c:370–445).
5. **Clean up and recover.** Resume unfinished barriers from committed state after election or restart. Re-query uncertain participant receipts under fresh authority. Keep floor and receipt evidence in snapshots until the owner’s completed barrier makes it safe to discard redundant receipts. Never discard a still-needed rejection floor. Resume lease, lock, delegation, append and transaction cleanup separately. Report cleanup errors even after the barrier succeeds. Preserve the existing distinction between barrier completion and local reclaimability (src/meta/session.c:448–484, src/common/session_revoke.c:533–563, docs/how-it-works/protocols/sessions.md:142–156).

**Safety argument.** An old operation on an untouched shard cannot establish authority after BEGIN. A previously registered shard is in the frozen set. It must order the old operation before its local barrier or reject it afterward. If even one touched shard cannot prove that transition, FINISH cannot commit. No storage write can escape this argument because this cluster has never authorized one. A delayed response from an earlier fence cannot satisfy a different epoch. This argument depends on checking every mutation path and recovery path. That coverage is **not confirmed**.

**Scope of success.** A new open cannot inherit an old session’s rights. A stopped client cannot publish old-epoch work after the barrier. Fencing does not synchronously invalidate bytes already cached on an isolated mount. Keep the existing local proof and refusal rules for mounted controls (docs/how-it-works/protocols/sessions.md:81–96).

## B. Use RDMA for the control path

Today `host_fence_rpc` opens a private connection for a remote storage request, receives one reply and destroys the connection. Peer setup already attempts RDMA. The current reliable connected queue pair uses local-write registration and signaled SENDs. The sender copies each segment into a registered slot. These are source observations. The cost of setup relative to sync or quorum on the target fleet is **not confirmed** (src/server/raft_host.c:17787–17811, src/server/peer_pool.c:295–337, src/common/protocol.c:302–303, src/common/rdma.c:1076–1119, src/common/rdma.c:1406–1413, src/common/rdma.c:1535–1559, src/common/rdma.c:1611–1638).

**First experiment.** Reuse a bounded control connection per active peer. Give one worker ownership of each connection, its receives and its completions. Keep it independent of the Raft sender and bulk PUT queues. Close idle connections under a measured resource cap. Use the same framing, authority checks, deadlines, credits and work limits on TCP and RDMA. Start with a single outstanding exchange per connection. Measure setup saved before adding a window.

**Second experiment.** Group ready shard masks by destination. Pipeline requests with explicit IDs. Use inline SEND when the entire encoded segment fits the negotiated queue-pair limit. Batch ready work requests per queue pair only if posting costs matter. Keep a slot for credit traffic, progress receives during waits and bound outstanding work by negotiated credits and message slots. Do not wait for a batch to fill. A slow peer must not consume the slots needed by healthy peers. Retain the shutdown wake and drain behavior of the current private exchanges (src/common/rdma.c:1094–1111, src/common/rdma.c:1197–1207, src/common/rdma.c:1564–1596, src/common/rdma.c:1611–1638, src/common/rdma.c:1675–1704, src/server/raft_host.c:17815–17843, src/server/raft_host.c:17886–17899).

**What counts as proof**

| Event | Allowed effect in this proposal |
|---|---|
| Local send completion | Release the associated send buffer. |
| Receive credit, empty transport reply, heartbeat or disconnect | Update flow control or retry state. Add no barrier evidence. |
| Participant reports committed and applied floor for the exact request | Owner may propose the corresponding coverage bits. |
| Storage member reports a locally durable seal for the exact barrier | In FULL, count that distinct member once for that storage round. |
| Owner commits and applies FINISH | Report the old epoch revoked. Track cleanup separately. |

A one-sided RDMA write or atomic update to a remote epoch word cannot drain a CPU thread already inside a guarded PUT, order a Raft apply or prove persistence across a reboot. It would also require changing remote memory permissions and lifetime management. Leave it out of the first design. If a later measurement justifies a remote notification slot, treat its value only as a wakeup hint. Lose, duplicate and reorder hints in tests. The receiver must still verify durable authority. Compare against the existing SEND path (src/common/rdma.c:1103–1119, src/common/rdma.c:1264–1295, src/server/put_upload.c:142–179, src/server/put_fence.c:297–317).

## C. Optional change for full EFS

Keep FULL on the current path for the first implementation. A future replacement for individual PUT certificate files could use **one durable fence journal per storage member**, under its independently owned control directory. This is a separate experiment. It must preserve the storage fence even on a member hosting no metadata group.

- **Keep the two barriers distinct.** Retain the storage round before participant fencing, the local data seal before each FULL participant floor and the storage check at FINISH. Count a strict majority of the configured storage set. Revalidate membership before completion. Do not count a lost, slow or failed reply. An explicit authority or identity mismatch stops the round. A storage majority does not establish that every member has sealed or that every in-flight physical write has stopped (src/common/session_revoke.c:488–497, src/server/raft_host.c:17912–17920, src/server/raft_host.c:17962–18028, src/server/raft_host.c:18632–18654).
- **Serialize locally.** Keep the fresh ticket check outside the UUID guard. Under that guard, close admission below the requested floor and drain any previously admitted write. Queue the monotonic floor for persistence. A worker may group independent UUIDs into one sync. It must never need a guard held by a thread waiting on that sync. Never hold a UUID lock across a metadata RPC. Check the pending and durable floors and the existing per-stream sequence floor on every PUT (src/server/put_upload.c:18–22, src/server/put_upload.c:119–179, src/server/put_fence.c:380–404).
- **Acknowledge durable bytes.** Store cluster and member identities, UUID, floor, sequence and an integrity check. Loop on short `pwrite()` results. Acknowledge only the captured complete prefix after `fdatasync()` returns zero. After creating or replacing a journal, sync its parent directory too. On I/O error keep affected admission closed and report failure. A check-only request reads durable state. It cannot count a pending floor. The current file implementation syncs the file before rename and then its parent directories (src/server/put_fence.c:116–157, src/server/put_fence.c:297–317).
- **Replay before serving.** Recover the maximum proven floor per UUID. Bind checkpoints to the exact journal generation, retain the previous recoverable copy until the replacement is durable and reject ambiguous or missing acknowledged state. A member that missed a seal must still revalidate ticket authority and learn a fenced epoch on return. Preserve stream cleanup and its separate sequence guards. Do not enable this journal until crash, membership and missed-member behavior are demonstrated (src/server/put_upload.c:124–145, src/server/put_fence.c:261–267, src/server/put_fence.c:380–404, docs/status/k/K054.md:10–14).

## Review and qualification plan

All rows are proposed and **NOTRUN**. Use disposable, freshly formatted stores. Keep the two cluster modes isolated. Replay the same UUIDs, operations and fault schedule on TCP and RDMA.

| Trial | Required result |
|---|---|
| Metadata-only boot, empty files, idle maintenance and clean shutdown | Three real metadata peers. Zero data roots, fabricated votes, storage-seal RPCs, PUT certificates and fragment operations. Confirm that one forbidden client command and one injected local call each fail the fixture. |
| Concurrent old mutation, delayed registration, open lease and prepared transaction | Each operation is ordered before its shard floor or rejected. Blocked intents withhold coverage. No stale grant or early cleanup. Check the old UUID after cold restart. |
| Lose the coordinator after BEGIN, after a partial mask, after the last participant and after FINISH before its reply | A new leader resumes the same epoch. Retries never increment it twice. Remove one required bit deliberately and verify FINISH stays blocked. Repeat with a snapshot and replay. |
| Delayed, duplicate, reordered and wrong-epoch replies, disconnect, exhausted credits, sender completion before apply | Coverage changes only on the correct semantic result. A paused participant cannot be credited. Shutdown drains blocked work within its budget. |
| FULL with four storage members | One down permits clean stop and exact readback. The returned member rejects the old epoch. Two down fail the storage phase. A stalled minority cannot block a healthy majority (docs/status/k/K054.md:10–14, docs/status/k/K109.md:9–13). |
| FULL with a guarded PUT paused after ticket validation, then during store | A sealed member rejects the late entrant. An in-progress write drains before that member reports a seal. Verify stale publication rejection separately on a member that missed the round. |
| Journal fault tests, only if C proceeds | Fail a write, sync, rename or directory sync. Crash at each boundary. No false acknowledgment, no floor regression, no silent admission after corruption. |
| Physical-host profiles | Compare existing connections, reused TCP, reused RDMA, then batching. Hold membership, durability, concurrency and queue limits fixed. Report p50/p95/p99 revoke and unmount latency, CPU per completed fence, setup, guard drain, storage sync, participant apply, owner commit, retries and effects on foreground creates. |

Measure ordinary creates independently from teardown. A faster revoke need not improve create throughput. No performance threshold or measured gain is claimed. Keep the simplest transport that meets the agreed target.

**For Fable’s review.** Is permanent format-time exclusion of data sufficient for the test cluster? Should the owner drive participant proofs, or should the initial prototype keep the client coordinator and give the owner a separate verification step? I recommend the owner-driven version so recovery does not require the departing client. Defer the FULL journal until profiles show certificate persistence is material.
