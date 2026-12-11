# Inventory: process-wide state written on a per-call path (Dec 11 2026)

**Result: 19 findings, none of them a correctness defect, none measured.** Draft rows G1 to G19 are [below](#draft-rows)
for the tech lead to number and open for alpha 1.1. Source read at devel `c30ad34d8`. The rule applied is the one the
user set for new telemetry ([D110](../decisions.md#d110--observability-per-operation-totals-call-ids-span-records-goes-to-alpha-12-user-dec-11),
[K302](../k/K302.md)): nothing shared by all threads is written on a per-call path.

## Method

- Every `__atomic_*` and `__sync_*` write in `src/` and `include/efs/` was listed by function (791 lines; the tree has
  no `_Atomic` and no `<stdatomic.h>`). Callers were found by name search (the code graph was barely used).
- File-scope mutexes were listed, and plain `static` scalars incremented with `++`, `--`, `+=` or `-=` were scanned.
  A lock is a finding only where what it does per call is mainly accounting (G1, G7), ID assignment (G5) or bumping a
  serial (G6). Locks over lists and tables that callers search or wait on are not, even if they also number an entry
  (`put_win_mu`, `g_unit_mu`); they are listed under [Not checked](#not-checked).
- "Hot" means written once per system call, RPC, fragment PUT or GET, chunk, Raft entry or FUSE request.
- Line numbers are those of the write or the lock. Chains name the shortest path seen; other callers exist.
- **The ranking is from reading the code, not from a profile.** It orders by how many threads write the line and how
  often per operation.

Classes: **a** statistic (per-thread, summed by the reader, would do); **b** ID or sequence; **c** limit or budget
that decides behaviour; **d** reference count or state flag. Counts: a 4, b 5, c 6, d 4.

## Findings, most expensive first

Paths are under `src/`. "Client threads" are the FUSE request workers and the PUT, GET and reclaim pools; "handler
threads" are the member's per-connection threads.

| # | Finding | Writes | Hot call chain | Class | Writers | False sharing | Direction |
|---|---|---|---|---|---|---|---|
| G1 | Member quota accounting under the server lock `s->lock` | `server/store.c:3459`, `:3490` (charge, `charged_since_save` `:3473`, `:3507`); `:889`, `:1031` (credit); `full_quota_freed` `server/server_internal.h:832`; `usage_dirty` `server/store.c:272`; the quota check before an overwrite also locks, `store.c:3422` | PUT: `handler.c:603` -> `writer.c:584` -> writer thread `writer.c:212` -> `store.c:3557` -> `server_write_fragment_to_path`, new fragment `store.c:3459`/`:3490` | c | all writer threads, once per new fragment; delete threads | `usage_dirty` beside read-mostly `nwriters`, `mstore` in `struct efsd_server` | reserve quota to threads in blocks; take `s->lock` only to refill |
| G2 | One LRU clock for the whole read cache (`g_rdcache.tick`), and one per export for shard tables | `client/read.c:1398`, `:1422`, `:1547`, `:1588`, `:1693`, `:2212`; `meta/metadata.c:2523`, `:3193`, `:3635` (the comment at `:2521` says a global lock covers these today, so they add less than the cache clock) | `read()`: `ll_run.c:381` -> `client_read_run` `read.c:2848` -> `efs_rdcache_copy` `read.c:1422` | b (need not be unique) | every reading thread, once per chunk hit | `g_rdcache.tick` follows the slot array; the 64 stripe locks do not protect it | a clock per stripe, or a coarse time read |
| G3 | Dirty-byte total and reclaim kick counters | `client/write.c:6852`, `:6859` (`dirty_bytes`); `:12919` (`kicks`), `:12945`, `:12946` (`full_kicks`, `complete`), `:12973` (`cursor`), `:12701`-`:12890` (sweeper side) | `write()`: `efs_fuse/write.c:455` -> `efs_dcache_maybe_reclaim` -> `reclaim_kick` `write.c:12919`; full chunk: `write.c:8515` -> `:12945` | c | every writing thread and 16 sweepers; a source comment records 8 kicks per 1 MiB write | `g_dcache.dirty_bytes` beside read-mostly `inited`; `complete`, `full_kicks`, `owed`, `planned`, `waiters` adjacent in `g_reclaim` | per-thread dirty deltas folded at a step; kick only on a state change |
| G4 | Per-reply member health and leader notes rewritten even when unchanged | `client/node_cache.c:552` (`node_reply_ms[]`) and `conn_lock[idx]` in `efs_client_node_note_ok` `:555`; `client/inode_rpc.c:773` (`exchange` on `g_group_leader`); `server/raft_host.c:5522` (`g_fwd_leader`) | fragment GET: `read.c:1010` -> `note_ok` -> `node_cache.c:552`; metadata reply: `inode_rpc.c:1355`, and `rpc_learn_leader` -> `:773`; member forward: `raft_host.c:7288` -> `:5522` | d | every client thread, once per reply; every forwarding handler | `node_reply_ms[]` for all members shares lines; both groups' leaders share one | load first, write only on change; coarse timestamp |
| G5 | Operation ID assignment under one mutex `opid_mu` | `client/inode_rpc.c:341` (publication ID), `:355` (PUT ID), take in `opid_begin` (`opid_take_locked` `:433`) and its release | `unlink()`: `ll_run.c:173` -> `inode_rpc.c:3785` `opid_begin`; PUT: `write.c:6183` -> `put_ticket_owner.c:288` -> `inode_rpc.c:355` | b | every client thread: twice per namespace change, once per chunk PUT, once per publication ID | `opid_next`, `put_next`, `opid_inflight[]` in `g_client` | copy the fixed UUID without the lock; atomic or per-thread ranges for PUT IDs. Namespace sequences need their contiguous ACK window kept |
| G6 | Lookup memo: one mutex and serial for every lookup, getattr and mutation | `client/efs_fuse/getattr.c:45`, `:57`, `:67`, `:83`, `:134` | `stat()`: `ll_run.c:25` -> `getattr.c:45`, `efs_fuse/lookup.c:252` -> `getattr.c:83`; mutation: `ll_run.c:90`/`:142`/`:173` -> `getattr.c:57` and `:67` | d | every FUSE worker doing metadata | serial, active count, ring index adjacent | per-thread memo checked against a read-mostly mutation generation |
| G7 | Client buffer budget under `g_bp_mu` | `client/bufpool.c:556` (`buf_alloc`), `:629` (`efs_buf_free`), `:444`, `:468` (reserve) | `write()`: `write.c:8407` `dcache_load_and_patch` -> `efs_buf_alloc` -> `bufpool.c:556` | c | every client thread, per chunk buffer taken and returned | `g_live`, `g_reserved`, `g_heap`, free-list count adjacent | per-thread free buffers and byte credit; global lock to refill |
| G8 | Write-unit wake generation | `client/write.c:10798` (`g_unit_gen`, seq_cst); sleepers `:10874`-`:11091` | `write()`: `main.c:301` -> `efs_fuse/write.c:438` -> `efs_client_unit_end` `write.c:11010` -> `unit_wake`; PUT landing `write.c:7206` | d | every writing thread, per `write()` (there already under `g_unit_mu`) and per landed PUT | `g_unit_gen`, `g_unit_sleepers`, `g_unit_dead` are adjacent statics | bump only when a sleeper is registered, or a generation per hashed file |
| G9 | Writer pool slot cursor and per-disk load counters | `server/writer.c:332` (`g_slot_rr`), `:419`, `:420` (`inflight[]`, `assigned_bytes[]`), `:271` | PUT: `writer.c:584` -> `submit_and_wait_inner` `:419` -> `slot_handoff` `:332` | c (picks the disk) | handler threads 3 per PUT, writer threads 1 | `g_slot_rr` beside read-mostly `g_slots_live`, `g_stats_enabled`; both arrays adjacent in `g_pool` | per-thread cursor; skip the counters with one disk, else a line per disk |
| G10 | Queued-proposer count `propose_q` | `server/raft_host.c:6219`, `:6225` | metadata change: handler -> `host_propose_impl` `raft_host.c:6740` -> `:6219` | d (pump waits while non-zero) | every proposing handler, twice per proposal, for both groups | one counter for both groups | one per group on its own line |
| G11 | Publication and transaction finisher statistics on the Raft host | `server/raft_host.c:30576`-`30582` (`obs_pub_n`, `obs_pub_ring`, max), `:31024`, `:31025`, `:31274`, `:31275`, `:31319`, `:31320` (`obs_pub_units`, `obs_pub_sets`), `:11354`, `:11386`, `:11685` | fsync publication: `host_report_once` `raft_host.c:32575` -> `host_pub_batch_wait` -> `:30576` | a | every publishing handler, finisher thread; 2 to 4 per publication | `apply_progress` (written by the apply thread, read by every waiter) sits among the `obs_*` fields of `struct efs_raft_host` | per-thread slots summed by the status reader; `apply_progress` on its own line |
| G12 | GETATTR cache hit and miss counters (the cache also has one mutex) | `meta/meta_apply/attr.c:107`, `:113`; lock `:100`, `:117` | member GETATTR: `handler.c:1159` -> `raft_host.c:19579` -> `attr.c:107` | a | every handler serving GETATTR | `stat_hits`, `stat_misses` adjacent | per-thread counts; stripe `stat_cache_mu` in the same change |
| G13 | RDMA receive-memory budget shared by all connections | `common/rdma_message.c:95`, `:103`; `common/rdma.c:1776` | RDMA receive: `rdma.c:1688` `efs_rmsg_rx_feed` -> `reserve` `rdma_message.c:95` | c | every thread receiving a multi-frame message. **Unclear** how often: depends on which traffic takes this path | not checked | take credit per connection in blocks |
| G14 | Paired-read in-flight cap `read_pairs` | `client/read.c:2562`, `:2586`; the `read_known_mu` copy before it | `read()`: `read.c:2609` `read_open_view` -> `read_view_paired` -> `:2562` | c | every reading thread, twice per `read()` that qualifies | `read_pairs` beside `read_known_mu` | per-stripe share of the cap |
| G15 | Client sequence numbers | `client/write.c:6537` (`g_dcache_seq`), `:3219` (`report_sequence`); `client/efs_fuse/delegation.c:125`, `:908`, `:1999`; `client/ops.c:276` (`g_map_snap`) | `fsync()`: `write.c:9720` -> `:6537`; `write.c:3603` -> `:3219` | b | flushing and publishing threads, once per chunk or report | separate statics | per-thread ranges where order is not read (check each reader) |
| G16 | Round-robin cursors of the client pools | `client/read.c:2058`, `:2119`, `:1184`; `client/write.c:13214`, `:13263` | `read()` batch: `read.c:2058`; `write()` flush: `write.c:13214` | b (need not be unique) | every submitting thread, once per batch or PUT | `rr` beside read-mostly `ready`, `shutdown`, `nworkers` in `g_get_pool`, `g_put_pool` | thread-local cursor |
| G17 | Reclaim accounting counters on `struct efsd_server` | `server/store.c:598`-`601` (`gc_io[]`), `:879`-`885`, `:1041`-`1044` (`gc_removed_*`, `gc_last_delete_us`) | delete: `reclaim.c:707` `deleter_main` -> `server_delete_fragment_if_sum` -> `store.c:879` | a | delete and handler threads, about 12 writes per fragment deleted | `gc_*` block contiguous; `gc_io[]` classes adjacent | per-thread slots summed by status |
| G18 | Transaction ID counter | `server/raft_host.c:8275` (`issued`) | `rename()`: handler -> `server_raft_host_rename_at` `raft_host.c:29169` -> `fill_txid` `:8275` | b (K196 needs uniqueness) | every handler starting a transaction | none seen | thread number plus per-thread count in the same bits |
| G19 | Small client totals | `client/stop_control.h:180`, `:182` (`pending_opens`, class d); `client/efs_fuse/append.c:70`, `:91` (`g_append_ents`); `client/write.c:9449` (`g_puts_done`) | parked `open()`: `delegation.c:1530` -> `stop_control.h:180`; flush: `write.c:13301` -> `:9449` | a | one write per parked open, append entry or flushed chunk | `pending_opens` beside the stop gate lock | per-thread counts summed by the reader |

## Confirming the top five

| Finding | Measurement that would confirm it |
|---|---|
| G1 | `perf lock contention` (or `perf record` of `futex` waits with call chains) on one member while many clients write new files in 4 KiB to 1 MiB pieces; look for `store.c:3490` |
| G2 | `perf c2c` on the client during a many-thread cached re-read (`fio --rw=randread`, file in the read cache); the `g_rdcache.tick` line should lead the HITM list |
| G3 | `perf c2c` on the client during many-thread sequential writes above the dirty soft limit; compare `g_reclaim` and `g_dcache` lines |
| G4 | `perf c2c` on the client during a many-thread cold read; look for `g_client.node_reply_ms` and `g_group_leader` |
| G5 | `perf lock contention` on the client during a many-thread create/unlink run; wait time on `opid_mu` |

## Left out

Of the 791 atomic write lines: 98 belong to a finding above (counted by name match, approximate); 54 run only with a
diagnostic switch on; 33 fill a value written once; 10 are in the benchmarks and simulator; the other 596 are cold
(start, stop, errors, refusals, recovery, elections, reclaim scans, operator commands), per object (per request, job,
connection, hashed slot, segment), have one writing thread, or write only when a value changes.

- **Written once, read per call** (the `env_*` pattern): harmless, not reported.
- **Diagnostic switches** (`EFS_RPC_PROF`, `EFS_READ_PROF`, write profile, batch observation, writer statistics which
  only the benchmark enables): off they write nothing. [K304](../k/K304.md) and [K306](../k/K306.md) replace and retire
  them; no row drafted.
- **Already per-thread:** `common/metrics.c` (thread slots) and `server/iostats.c` (folds into the shared totals once per
  64 operations).
- **One writer thread:** apply-thread and pump counters (`apply_progress`, apply ring slots, group view sequence),
  packer statistics, single-writer RDMA connection counters. `apply_progress` appears in G11 only for its neighbours.
- **Hashed or per object:** `g_vic_epoch[]`, map-open stamps, KV segment reference counts, wait records.
- **Writes only on change:** read-index round requests (`ri_begun`, `ri_request`), health marks of full or away members.

## Not checked

- Nothing was run or measured; no host was used.
- **Data-structure locks were not audited**, although several are taken per call and may cost more than any row here:
  client `g_client.idx_mu`, `g_open_mu`, `g_client.dirty_mu`, `g_unit_mu` (per `write()`), `put_win_mu` (per chunk PUT),
  `g_putid_mu`, `g_gen_mu`, `state_mu` (waits), `g_lru_mu`; member `h->mu`, `s->lock` outside G1, `put_sync_mu`
  (locked per PUT acknowledgement to read a flag set at start), `h->fin_mu`.
- Plain counters: the scan matches only simple declarations, and its roughly 80 hits were **not each opened** to confirm
  a lock. One unlocked one was seen: the log throttle at `client/read.c:910` reads and writes `last_us` from several
  threads (a data race that can only double or drop a log line).
- Call chains came from name search; calls through function pointers were not followed everywhere.
- False sharing was judged from declaration order, not from the linked layout (`pahole` was not run).

## Draft rows

Opened Dec 11 (wave 392) as [K309](../k/K309.md) (G1), [K310](../k/K310.md) (G2), [K311](../k/K311.md) (G3), [K312](../k/K312.md) (G4), [K313](../k/K313.md) (G5), [K314](../k/K314.md) (G6), [K315](../k/K315.md) (G7), [K316](../k/K316.md) (G8), [K317](../k/K317.md) (G9), [K318](../k/K318.md) (G10), [K319](../k/K319.md) (G11), [K320](../k/K320.md) (G12), [K321](../k/K321.md) (G13), [K322](../k/K322.md) (G14), [K323](../k/K323.md) (G15), [K324](../k/K324.md) (G16), [K325](../k/K325.md) (G17), [K326](../k/K326.md) (G18), [K327](../k/K327.md) (G19).

Searched `docs/status/k/` (through K308), `decisions.md` and `known-errors.md` for these names, "cache line", "false
sharing" and "contention": no row owns the fix of any finding. [K308](../k/K308.md) names `opid_mu` (G5) and the
`gc_*` atomics (G17) as examples and lists an inventory as owed, but its gate covers the new telemetry of K302 to K305.
[K259](../k/K259.md) covers REPORT record building under the index locks, not these.

Every draft has: **State: OPEN. Blocks alpha: no (alpha 1.1). Kind: Alpha 1.1 hot-path shared state (speed; no wrong
result).** Each "Owed" starts with the measurement, so a row whose cost does not show is closed without a change.

### G1: concurrent PUTs of new fragments take one member-wide lock to charge quota

- Cause: Read from source: each new fragment locks `s->lock` to add to `used` and to a since-last-save total; deletes lock it to credit.
- Owners: `src/server/store.c` (`server_write_fragment_to_path`, `server_delete_fragment_if_sum`, `gc_account_removed`, `server_usage_mark_dirty`).
- Reproducer: `perf lock contention` on a member under many-client writes of new files.
- Invariant: Quota and disk-full refusals stay exact at the limit; a PUT below it writes no member-wide lock or line.
- Owed: Measure; then block reservations with the exact check near the limit.

### G2: every cached read() writes one counter shared by all reading threads

- Cause: Read from source: each read-cache hit takes the next value of `g_rdcache.tick`; shard tables do the same with `ex->shard_tick`.
- Owners: `src/client/read.c` (`efs_rdcache_copy`, `_get`, `_pin`, `rdcache_put_inner`, `rdcache_exact`, `rdcache_acquire`); `src/meta/metadata.c` (`efs_export_table`, `shard_route`, `chunk_tab_peek`).
- Reproducer: `perf c2c` during a many-thread cached random read.
- Invariant: A cache hit writes only state of its stripe; eviction still prefers old entries.
- Owed: Measure; then a per-stripe or time-based clock.

### G3: concurrent write()s all update the dirty-byte total and the reclaim kick counters

- Cause: Read from source: `dirty_bytes` changes per chunk dirtied or cleaned; each kick is one to three seq_cst increments in `g_reclaim`.
- Owners: `src/client/write.c` (`dcache_note_dirty_bytes`, `efs_dcache_maybe_reclaim`, `reclaim_kick`, `dcache_kick_complete`, `dcache_reclaim_main`).
- Reproducer: `perf c2c` during many-thread sequential writes above the dirty soft limit.
- Invariant: The memory bound and the no-lost-wakeup order between kick and sleeping sweeper hold.
- Owed: Measure; then batched deltas and kicks only on a state change.

### G4: every reply from a member rewrites health and leader notes shared by all threads

- Cause: Read from source: unconditional stores to `node_reply_ms[]` and `g_group_leader[]` (an exchange), a `conn_lock` round in `efs_client_node_note_ok`, and a store to the member's `g_fwd_leader[]`.
- Owners: `src/client/node_cache.c`, `src/client/inode_rpc.c` (`rpc_note_leader`), `src/server/raft_host.c` (`host_fwd_leader_note`).
- Reproducer: `perf c2c` on the client during a many-thread cold read.
- Invariant: A silent or moved member is detected as quickly as now.
- Owed: Measure; then write only on change and age timestamps coarsely.

### G5: concurrent creates, unlinks and chunk PUTs queue on the one operation ID mutex

- Cause: Read from source: `opid_mu` guards ID assignment, and is also taken to copy the mount UUID that never changes after seeding.
- Owners: `src/client/inode_rpc.c` (`opid_begin`, `opid_take_locked`, `efs_client_put_id`, `efs_client_publication_id`).
- Reproducer: `perf lock contention` on the client during a many-thread create/unlink run.
- Invariant: IDs stay unique per session; the contiguous ACK never passes an in-flight operation; the receipt window stays bounded.
- Owed: Measure; UUID copy without the lock and atomic PUT IDs first; the namespace window needs a design.

### G6: every stat() and lookup on a mount takes one mutex for the lookup memo

- Cause: Read from source: `g_lookup_memo_mu` is taken to start a lookup, to store and to take a row, and twice per mutation with a table clear.
- Owners: `src/client/efs_fuse/getattr.c`.
- Reproducer: `perf lock contention` during a many-thread `stat()` run.
- Invariant: No reply older than a completed mutation of this mount is served from the memo.
- Owed: Measure; then a per-thread memo against a mutation generation.

### G7: every chunk buffer the client takes or returns goes through one mutex

- Cause: Read from source: byte budget, reservations and the free list are all under `g_bp_mu`.
- Owners: `src/client/bufpool.c` (`buf_alloc`, `efs_buf_free`, `efs_buf_reserve_request`, `efs_buf_unreserve`).
- Reproducer: `perf lock contention` during many-thread writes and cold reads.
- Invariant: The hard memory limit and the drain credit rules hold exactly.
- Owed: Measure; then per-thread caches whose bytes count against the limit.

### G8: every write() increments one wake generation shared by all writers

- Cause: Read from source: `unit_wake` does a seq_cst increment of `g_unit_gen` whether or not anyone sleeps.
- Owners: `src/client/write.c` (`unit_wake`, `unit_wait_change`).
- Reproducer: `perf c2c` during many-thread small writes to separate files.
- Invariant: No lost wakeup for a held write unit (K237's order).
- Owed: Measure. `write()` also takes `g_unit_mu` there, so measure both before changing either.

### G9: every PUT updates a shared writer cursor and per-disk counters

- Cause: Read from source: `g_slot_rr`, `g_pool.inflight[]` and `assigned_bytes[]` are updated per fragment.
- Owners: `src/server/writer.c` (`submit_and_wait_inner`, `slot_handoff`, `writer_thread`, `pick_write_path`).
- Reproducer: `perf c2c` on a member under many-client writes.
- Invariant: Load stays spread over disks; a full set of busy slots still returns BUSY after the same wait.
- Owed: Measure; then a thread-local cursor and one line per disk.

### G10: every metadata change updates one proposer count twice

- Cause: Read from source: `propose_q` is incremented and decremented around each proposal; the pump holds its send while it is non-zero.
- Owners: `src/server/raft_host.c` (`propose_q_add`, `propose_q_sub`, `propose_q_busy`).
- Reproducer: `perf c2c` on the leader during a many-thread create run.
- Invariant: The pump still gathers all queued appends into one send.
- Owed: Measure; then one per group on its own cache line.

### G11: concurrent fsync() publications write shared statistics beside the apply progress word

- Cause: Read from source: `obs_pub_*`, finisher and decision counters on `struct efs_raft_host`, next to `apply_progress` that waiters read.
- Owners: `src/server/raft_host.c` (`host_pub_batch_wait`, `host_pub_unit_commit`, `host_pub_wave_run`, `host_fin_add`, `host_retire_send`, `struct efs_raft_host`).
- Reproducer: `perf c2c` on the leader during a many-file fsync run.
- Invariant: Status totals stay correct once the writers are idle.
- Owed: Measure; then per-thread slots, `apply_progress` aligned.

### G12: every member GETATTR writes a shared cache hit or miss counter

- Cause: Read from source: `stat_hits`/`stat_misses` atomics after a cache lookup under the single `stat_cache_mu`.
- Owners: `src/meta/meta_apply/attr.c`.
- Reproducer: `perf c2c` on a member during a many-client `stat()` run.
- Invariant: The status counts stay correct once idle.
- Owed: Measure; per-thread counts, stripe the cache lock.

### G13: RDMA connections share one receive-memory counter

- Cause: Read from source: each multi-frame message reserves and releases bytes on `r->global->used`.
- Owners: `src/common/rdma_message.c` (`reserve`, `unreserve`), `src/common/rdma.c` (`efs_rdma_message_take`).
- Reproducer: `perf c2c` on an RDMA host under many connections; first count how many messages take this path.
- Invariant: Total receive memory never exceeds the limit.
- Owed: Establish the rate; then per-connection credit blocks.

### G14: every qualifying read() updates one in-flight pair count twice

- Cause: Read from source: `read_pairs` bounds paired GETATTR and map requests to a quarter of the connection pool.
- Owners: `src/client/read.c` (`read_view_paired`).
- Reproducer: `perf c2c` during a many-thread read of open files.
- Invariant: Pairs never exhaust the connection pool.
- Owed: Measure.

### G15: flushing threads draw sequence numbers from shared counters

- Cause: Read from source: `g_dcache_seq`, `report_sequence`, the delegation `sequence` and `g_map_snap`.
- Owners: `src/client/write.c`, `src/client/efs_fuse/delegation.c`, `src/client/ops.c`.
- Reproducer: `perf c2c` during a many-thread write and fsync run.
- Invariant: Uniqueness, and order wherever a reader compares two values (`dcache_seq_now`, `efs_client_last_report_sequence`).
- Owed: Measure; list each reader's need before changing any.

### G16: read and write batches pick a worker through a shared round-robin cursor

- Cause: Read from source: `g_get_pool.rr`, `g_put_pool.rr`, `g_rdcache_steal_cursor`, each beside read-mostly pool flags.
- Owners: `src/client/read.c`, `src/client/write.c`.
- Reproducer: `perf c2c` during many-thread reads and writes.
- Invariant: Jobs stay spread across the workers.
- Owed: Measure; thread-local cursors.

### G17: reclaim updates about a dozen shared counters per deleted fragment

- Cause: Read from source: `gc_io[]` and `gc_removed_*` on `struct efsd_server`.
- Owners: `src/server/store.c` (`gc_io_add`, `server_delete_fragment_if_sum`, `gc_account_removed`).
- Reproducer: `perf c2c` on a member while a large tree is being reclaimed beside foreground writes.
- Invariant: Status totals stay correct once idle; they stay monotonic for the progress checks that read them.
- Owed: Measure; per-thread slots.

### G18: every rename(), link() or rmdir() takes a transaction number from one counter

- Cause: Read from source: `fill_txid` increments `issued` to keep two IDs made in one nanosecond apart (K196).
- Owners: `src/server/raft_host.c` (`fill_txid`).
- Reproducer: `perf c2c` on the leader during a many-thread rename run.
- Invariant: No two transactions share an ID; bits 0..15 stay free for coordinator choice.
- Owed: Measure. Expected to be small next to the commits each transaction costs.

### G19: opens, appends and chunk flushes update small shared totals

- Cause: Read from source: `g_stop.pending_opens`, `g_append_ents`, `g_puts_done`.
- Owners: `src/client/stop_control.h`, `src/client/efs_fuse/append.c`, `src/client/write.c`.
- Reproducer: `perf c2c` during a many-thread open/append/close run.
- Invariant: Stop still sees every pending open; readers of the totals see them reach zero.
- Owed: Measure; expected to be small.
