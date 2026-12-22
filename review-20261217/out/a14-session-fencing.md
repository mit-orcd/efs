# Session fencing without a fragment store

**Alpha 1.4 metadata-only mode under D172 and D173 · NOTRUN**

[Source analysis and isolation plan](a14-source-analysis.md#running-the-metadata-database-independently) · [Alpha 1.4, step 2](../../docs/status/alpha-1.4-metadata-replication.md#2-isolate-the-metadata-subsystem) · [Current session contract](../../docs/how-it-works/protocols/sessions.md#revocation-is-a-barrier-not-an-announcement)

**Owner decision.** [D172](../../docs/status/decisions.md#d172--the-metadata-only-cluster-skips-storage-fencing-under-a-format-time-marker-user-dec-21) selects the smaller fencing change from [Fable’s review](a14-session-fencing-review.md). D173 makes metadata-only startup a supported operating mode. Use the existing efsd binary through `./scripts/server.sh ADDR:PORT METADIR [JOIN-ADDR:PORT|join] --metadata-only`, as defined in the [metadata-only brief](a14-metadata-only-brief.md). Run production namespace, session, Raft, KV and recovery paths without fragment services. D167 schedules the investigation. Implementation and qualification are NOTRUN.

## Why even an empty-file benchmark needs a change

`efs-bench --meta` ends its session on shutdown. Revocation enters FENCING, asks storage members to seal the old epoch, advances each touched shard’s rejection floor, records the acknowledgments, then finishes and cleans up. The floor is the lowest epoch that may still be admitted. The current client sends the participant acknowledgment after the local fence succeeds (src/client/efs_bench.c:1187–1189, src/client/node_cache.c:1344–1358, src/client/inode_rpc.c:5765–5784, src/common/session_revoke.c:311–326, src/common/session_revoke.c:448–550).

Three dependencies defeat a simple startup switch.

| Current dependency | Consequence for isolation |
|---|---|
| `host_storage_fence_members` requires at least `EFS_NUM_FRAGMENTS` members, currently three, and a strict majority. FINISH checks storage again (include/efs/common.h:47, src/server/raft_host.c:17962–18028, src/server/raft_host.c:18632–18654). | An empty set cannot provide this proof. Counting metadata voters as storage members invents evidence. |
| Replicated `FENCE_LOC` calls `server_put_session_fence` before advancing the shard floor. The certificate path requires the first storage root. Sealing can also sweep PUT streams (src/server/raft_host.c:3555–3573, src/server/put_fence.c:56–66, src/server/put_fence.c:261–267, src/server/put_fence.c:297–324). | Removing just the client’s storage RPC leaves a file dependency inside Raft apply. |
| Peer discovery persists `meta/cluster_nodes.bin` under storage roots (src/server/store.c:3744–3748, src/server/store.c:3786–3808, src/server/store.c:3821–3825). | Move discovery records to the test member’s control directory. The database still needs durable local storage. |

The current [session guide](../../docs/how-it-works/protocols/sessions.md#revocation-is-a-barrier-not-an-announcement) incorporates waves 1260 and 1261. Storage members seal before shard fencing. Before taking the local session guard, PUT asks the ticket-owning metadata group for admission status. On FENCED it attempts to seal locally and rejects that PUT, including on a member the storage round missed (src/server/put_upload.c:119–137). Previously confirmed tickets can leave orphans whose publication is refused. The fixture leaves this behavior intact on data-capable stores.

## Metadata-only mode

- Write the never-holds-data marker on first start with `--metadata-only` in an empty METADIR. Require the flag and durable marker to agree at restart and join. Refuse a marked directory without the flag, the flag with an unmarked nonempty directory, and mixed-mode peers. Keep three real metadata members, each with a persistent control directory. Preserve discovery, peer transport, Raft and metadata recovery. Move `cluster_nodes.bin` to the member control directory in metadata-only mode.
- Reject all data duties at dispatch and at local entry points, including nested commands and background calls. Cover ticket admission, payload I/O, publication, packing, rebuild and fragment reclamation. Reject snapshots carrying data obligations. Fail loudly on a fragment or erasure-code call.
- For explicitly marked metadata-only members only, have `server_put_session_fence` and `host_storage_fence_members` return success without storage work, including the latter's FINISH check-only path. No data admission took place, so there is no local floor certificate or storage vote to create. Preserve production `BEGIN`, `FENCE_LOC`, `ACK`, `FINISH` and the existing coordinator. The operator can complete a fence without the departed client via `efs-mgmt raft-session fence` (src/mgmt/efs_mgmt.c:2120).

**LIST_NODES.** Marked members return the committed members and their count with the existing discovery contract. A client may mount the cluster for namespace operations on empty files. Each data request, including ticket, PUT, GET, COMMIT/publish, data-bearing REPORT, rebuild and pack, receives an immediate definite error rather than BUSY. Select and verify the client errno during implementation. Qualification requires one request per kind to return in under one second (thread #692, reply #3805; src/server/handler.c:876–888).

**REAP.** On a marked member, an inode whose lane mask is zero at the start of the pass completes REAP after the metadata checks with no remote GC_INODE_BATCH or local server_reclaim_accept. A nonzero mask contradicts the format marker. Keep the REAP marker, refuse completion and log one line with inode and mask. Metadata completion, decision sweeping and transaction recovery continue. Qualify held and unheld empty-file create/unlink across cold restart, checking for no REAP or ORPHAN row left, plus a planted nonzero mask that retains its marker and logs (thread #692, reply #3805; src/server/raft_host.c:11295–11320,12900–12941).

## Proposed qualification · NOTRUN

| Trial | Required observation |
|---|---|
| Fresh start, join and restart | Reject incompatible or missing markers, and verify both flag/marker mismatch directions and mixed-mode refusal first. |
| Empty creates, idle, stop and recovery | Zero data roots, fragment calls, storage-seal RPCs and PUT certificates. Force a forbidden dispatch request and a local data call separately. |
| Session fence, interrupted coordinator and recovery | Existing client or operator can finish the production barrier. Verify old-epoch rejection, pending opens, names and receipts across restart, snapshot and leader change. |
| Data-capable control | Keep real storage seals, strict majority, FINISH storage recheck and shard ordering. Verify that insufficient storage seals block completion and that a returning member obeys ticket authority. |

## Proposal for K402 (automatic expiry)

The following owner-driven barrier is an input to [K402](../../docs/status/k/K402.md). It needs its own owner decision, safety review and qualification. Metadata-only mode retains the existing coordinator and production session commands.

### How one fence completes

Let `U` be the client UUID and `E` its current epoch. In this proposed design, the coordinator is the leader of the existing session-owner shard. The client or operator can initiate a fence and later query its outcome. The coordinator drives it to completion even if the initiating client dies.

1. **Freeze.** Commit `BEGIN(U, expected=E)`. At apply compare the expected epoch, reject overflow, advance to `FENCING(E+1)` and freeze the touched bitmap. Key retries by cluster, UUID and old epoch. A retry resumes this barrier or reads its completion record. It must never start another epoch. The expected-epoch check is a proposed addition to the current UUID-only BEGIN (src/server/raft_host.c:3550–3554, src/meta/session.c:214–274, src/meta/session.c:277–297).
2. **Fence participants.** Group the frozen bits by their actual Raft group. Send bounded requests in parallel using the existing word and mask representation. Each group verifies the owner’s committed barrier and its own shard ownership. It orders the floor change against mutations and pending intents. Apply `reject_below = max(reject_below, E+1)`, invalidate prior replay windows and stop stale queued lock grants. Preserve BUSY on unresolved conflicting work. For a data-capable cluster, preserve the local PUT certificate call and storage-majority checks. Record a participant receipt with the floor change in the same apply batch. Return only the exact bits settled by committed, successful apply (src/common/session_revoke.c:311–326, src/server/raft_host.c:3555–3584, src/meta/session.c:505–550, tests/test_namespace_session.c:87–107).
3. **Collect proof.** Only the coordinator submits coverage to the owner log from verified participant replies. Remove the ability for an ordinary client to assert coverage or completion. Bind each reply to cluster, mode, UUID, source and target epochs, group, placement revision, request ID, exact mask and committed result. Validate the responding group through current peer identity and leadership. Reject foreign bits. Repeated matching bits are idempotent. On placement change stop, resolve the authoritative placement and re-prove affected bits before proceeding. A transport receipt or an index alone contributes no bits.
4. **Finish.** Commit `FINISH(U, E+1)` only when the owner is still fencing that exact epoch and every frozen bit is covered. Recheck this at apply. Atomically publish `ACTIVE(E+1)` and the completion record for `E`. This commit is the global revocation point. An empty touched set needs no participant RPC. It still needs an owner decision. Do not reopen old epoch admission on timeout (src/meta/session.c:321–347, src/meta/session.c:370–445).
5. **Clean up and recover.** Resume unfinished barriers from committed state after election or restart. Re-query uncertain participant receipts under fresh authority. Keep floor and receipt evidence in snapshots until the owner’s completed barrier makes it safe to discard redundant receipts. Never discard a still-needed rejection floor. Resume lease, lock, delegation, append and transaction cleanup separately. Report cleanup errors even after the barrier succeeds. Preserve the existing distinction between barrier completion and local reclaimability (src/meta/session.c:448–484, src/common/session_revoke.c:533–563, docs/how-it-works/protocols/sessions.md:142–156).

**Safety argument.** An old operation on an untouched shard cannot establish authority after BEGIN. A previously registered shard is in the frozen set. It must order the old operation before its local barrier or reject it afterward. If even one touched shard cannot prove that transition, FINISH cannot commit. The metadata ordering argument depends on retaining the existing storage checks in data-capable clusters. A delayed response from an earlier fence cannot satisfy a different epoch. This argument depends on checking every mutation path and recovery path. That coverage is **not confirmed**.

**Scope of success.** A new open cannot inherit an old session’s rights. A stopped client cannot publish old-epoch work after the barrier. Fencing does not synchronously invalidate bytes already cached on an isolated mount. Keep the existing local proof and refusal rules for mounted controls (docs/how-it-works/protocols/sessions.md:81–96).

## B. Fence-traffic RDMA and connection reuse · deferred

## C. Durable certificate journal · deferred

Measure first with the existing `efs_session_revoke` stage timings. On a physical cluster compare the storage-fence stage with total revoke time at one and many mounts per server. Record connection setup, guard drain and storage sync separately where available. Revisit B only if connection cost is material, and C only if certificate persistence is material under measured session churn. Revocation is outside the create path. Any journal must retain the current local durable floor and storage-majority behavior.

## PUT-session certificate lifetime

The first storage root holds one certificate pathname per UUID (src/server/put_fence.c:56–66). A higher floor replaces the previous certificate at the same path using a synced temporary, rename and parent directory syncs (src/server/put_fence.c:123–157,297–317). PUT admission reads the floor and rejects older epochs (src/server/put_fence.c:96–114,160–169). No normal unlink, expiry or garbage-collection path for published UUID certificates was found. Recovery validates and retains them, and removes only interrupted `<uuid>.tmp.*` seals under the UUID lock (src/server/recovery.c:295–349, src/server/put_fence.c:68–94). A failed write can also unlink its own temporary. Stream sweeping addresses separate PUT stream files (src/server/put_fence.c:261–295). The published pathname persists across restart and later fences until the backing store is removed or replaced outside this lifecycle.
