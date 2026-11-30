# src/meta/ — meta — POSIX operation state machine

## Files

- `meta_apply/` — applies metadata commands to the KV (create/link/rename/setattr/append, publication, GC, packing, transactions' local steps), one file per area; its [README](meta_apply/README.md) maps symptom to file, header and tests. State beyond the KV: the two per-anchor counts in `gc.c` and the STALE reason in `publish.c`.
- `txn.c` — cross-shard transaction coordinator/participant records and decisions.
- `session.c` — pure session and open-lease state machine over one KV, no I/O.
- `lock.c` — POSIX/OFD lock state.
- `expiry.c` — expiry/scratch lifetime rules.
- `dir_layout.c`, `dir_spread.c` — directory placement, layout epochs and spreading.
- `name_index.c` — name→inode index helpers.
- `pack_mapping.c` — mapping of packed files to segments.
- `put_ticket.c`, `put_orphan.c` — durable PUT tickets (bounded admission, replay floors) and abandoned-upload collection (D31).
- `append_plan.c` — transactional APPEND completion.
- `metadata.c` — the client-side staging table (not the server state machine).
- `query_catalog.c`, `query_policy.c`, `query_disk.c`, `query_walk.h`, `query_disk_*.h`, `query_build_time.h` — rebuildable local query cache over the authoritative KV; helper headers are included by `query_disk.c` only.

## Contract

- Interfaces: [`efs/meta_apply.h`](../../include/efs/meta_apply.h), [`meta_cmd.h`](../../include/efs/meta_cmd.h), [`txn.h`](../../include/efs/txn.h), [`session.h`](../../include/efs/session.h), [`lock.h`](../../include/efs/lock.h), [`metadata.h`](../../include/efs/metadata.h), [`put_ticket.h`](../../include/efs/put_ticket.h), [`query_catalog.h`](../../include/efs/query_catalog.h).
- Invariants: I5–I9, I16–I19, I23, I24, stated in [architecture §4](../../docs/how-it-works/architecture.md#4-invariants); operation matrix in [§6](../../docs/how-it-works/architecture.md#6-operation--participant-matrix-authoritative).
- `metadata.h` states that its callers hold table locks; no socket or FUSE calls inline ([developing.md](../../docs/how-it-works/developing.md)).

## Calls

- May call: `kv/`, `raft/` headers and `common/` helpers (observed private includes: `common/query_stage_trace.h`, `common/stage_limit.h`).
- Called by: `server/` (handlers, raft host), `client/` (`metadata.c` staging table), `sim/`, `mgmt/`.

## Tests

Select the catalogue rows ([tests/budgets.tsv](../../tests/budgets.tsv), column `subsystem`) and print their commands (add `--run` to execute after `make all`):

- `python3 scripts/tests_for.py meta/append_plan`
- `python3 scripts/tests_for.py meta/expiry`
- `python3 scripts/tests_for.py meta/lock`
- `python3 scripts/tests_for.py meta/meta_apply` (per file: `meta/meta_apply.<file>`, see [meta_apply/README.md](meta_apply/README.md))
- `python3 scripts/tests_for.py meta/metadata`
- `python3 scripts/tests_for.py meta/name_index`
- `python3 scripts/tests_for.py meta/pack_mapping`
- `python3 scripts/tests_for.py meta/put_ticket`
- `python3 scripts/tests_for.py meta/query_catalog`
- `python3 scripts/tests_for.py meta/query_disk`
- `python3 scripts/tests_for.py meta/query_policy`
- `python3 scripts/tests_for.py meta/session`
- `python3 scripts/tests_for.py meta/txn`

## Open findings

- [K5](../../docs/status/alpha-1.0-2plus1-checklist.md) — session fencing (W134/W72), VERIFY.
- [K43](../../docs/status/alpha-1.0-2plus1-checklist.md) — writer `EBUSY`/`EIO` when a member is SIGKILLed; abort-decided reap fix, VERIFY.

**Receipt floor and collect (K150).** The per-shard local row carries `floor_epoch/floor_op/floor_wait` (28-byte row, any other length is `EFS_ERR_PROTO`). `efs_session_collect` deletes the OPID, WAIT and LEASE_EDGE windows of an epoch whose receipts are all at or below the client's contiguous ack and raises the floor in the same batch; it skips, never BUSY, while a transaction guards the row or a window holds a reply above the ack. Every window reader consults the floor: a seq at or below it answers `EFS_ERR_STALE` (probes, lock proofs, utimens replay, lease edges), a covered receipt put is dropped and never aborts a REDUCE resolve or a lock completion. The command is `EFS_MD_SESS_COLLECT`, the sweep `efs_session_collect_sweep` (`src/common/session_revoke.c`), the trigger the client's idle worker. Page: `docs/status/2026-11/k150-receipt-floor-build-20261124.md`. Local rows are still never deleted.

**Identified legacy HOLD (K114/U4).** `efs_lease_hold_apply` retains the existing bridge rule: observing an already normal guarded lease is allowed; replacing/closing a sequenced lease or tombstone is STALE. A strict opid receipt, legacy lease change and deferred close obligation commit together. Full receipt windows return BUSY without effects. The existing close-step processor owns cleanup; no inline cleanup is replayed. Wire HOLD requires the full suffix and logs an exact `EFS_MD_SESS_HOLD` command. The mount's reply wait for an identified HOLD is ended on a silent member since [the K114 U4 finish](../../docs/status/2026-11/k114-u4-finish-20261119.md), and a member's forward of one is ended by a new down mark ([K205](../../docs/status/2026-11/k205-down-mark-20261129.md)). `python3 tests/test_u4_hold_receipt.py` executes the actual effect/value/window and host packing/decoder paths with session/intent/inode-codec seams and a byte-restart model; real LSM/GC/live failover qualification remains required.

**Nonblocking FLOCK receipts (K114/U4).** A full request in `efs_lock_req.request` is probed before inode/conflict state. Grant, unlock, no-op and conflict/limit outcomes share the effect batch; full windows make no effect. The host replicates an identified FIFO refusal rather than returning an unrecorded LOCKED result, and does not reinterpret a committed identified grant using later conflict state. Distinct identified log kinds require their exact extended length. Internal lock calls and blocking WAIT remain separate, unchanged paths; WAIT cancellation/duplicate waiter work and live qualification are still owed. The mount's reply wait for an identified nonblocking FLOCK or unlock is ended on a silent member since [the K114 U4 finish](../../docs/status/2026-11/k114-u4-finish-20261119.md), and a member's forward of one is ended by a new down mark ([K205](../../docs/status/2026-11/k205-down-mark-20261129.md)). `python3 tests/test_u4_flock_receipt.py` executes real lock/window/memory-KV plus production handler, host, forwarder and decoder with controlled leader/transport/FIFO seams.
