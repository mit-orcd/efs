# What a mount records about its own uploads, and when (Dec 23)

Source read at `406d747d0d09`: `write.c` and `put_ticket_owner.c` (in parts, at the setters), and `apply_chunk_recs` in
`ops.c`. Nothing was run, except where a unit is named. Line numbers are
`write.c` unless a file is named; "ledger" is `put_ticket_owner.c`. Readers of `base_gen` and `object_gen` are in
`review-20261217/in/k474-base-gen-readers-20261223.md` and are not repeated.

Three answers are in play: **PUT** (the members acknowledge the fragments), **REPORT** (the metadata accepts the
record), **ticket** (a status read says PUBLISHED or REJECTED). "Early" means: recorded before the answer that would
make it true. The "set at" column is **read**. The last column is marked **R** (the reader of the field was read),
**U** (a unit shows it) or **G** (guessed).

## Yes: recorded before the answer

| Field | Set at (function, line) | Answer it depends on | Early? | What a wrong value does |
|---|---|---|---|---|
| ledger `done` | `efs_client_put_done`, ledger 663; callers: `putid_note` 739 (and 692), `dcache_put_now_budgeted` 7450, `putid_drop` 822, `putid_drop_snapshot` 838 | REPORT of the superseded object | **yes**, when a newer upload of the part replaces one whose REPORT is out | the object reads as not stored; old bytes stored over another mount's (**U**, `claude/k497-superseded-stale`) |
| ledger `done` | settle pass, ledger 953 ("no table names it") | REPORT or ticket | only if every table dropped the object while its REPORT was out (truncate, give-up) | the ticket is retired and its verdict cannot be read; the next ask says "not stored" (**G**) |
| local chunk map: row, object name, delta list | `dcache_put_now_budgeted` 7367-7401 | REPORT | **yes**, at the PUT's end | this mount reads its own unaccepted object as the committed one; after a refusal, until a pull, old or unpublished bytes (**G**) |
| dcache `sent_whole` | `dcache_cycle_sent` 12007 | REPORT | **yes**, at send | the next image names this one as its base; if it was never stored the next REPORT is STALE and replays (**R**) |
| dcache `unheard`, `unheard_seq`, `unheard_put` | `dcache_cycle_sent` 12000 | REPORT | yes, on purpose: it records "not known" | none; it is what keeps the ticket unsettled (**R**). Set only for a whole UNCOND `write()`, so spans and compared images have no such record (**U**) |
| `unheard` cleared | `dcache_take` 8881, `dcache_patch_full` 8509, `dcache_apply_init` 8959 | REPORT or ticket of the old image | yes, when a new whole `write()` takes the chunk | the old ticket may be settled unread; the new bytes own the whole chunk, so nothing (**G**) |
| dcache `base_gen` | `dcache_steal_dirty_budgeted` 9535 (row just fetched, body not yet merged) | PUT | **yes** | old bytes read; a REPORT naming a base it was not built on (K500, K474 table) |
| dcache `committed_object`, `committed_seq` | `dcache_cut_at_lost` 9361-9362; `dcache_identity_abandon` 12161-12162 | REPORT (there is none: given up) | **yes**, on a give-up | the unit counts the chunk as settled; if a REPORT of the object is still out, a later STALE is handled as for a committed one (**G**) |
| dcache `base_gen` taken from the local chunk map | `dcache_apply_init` 8977, `dcache_merge_owned` 9113 (`in->base_gen`) | REPORT of this mount's own last upload | **yes**, when the row there is the one a PUT just wrote (first row of the chunk map above) | the flush reads it only as "not UNCOND" and fetches again (K474 table); a REPORT built before that flush could name it (**G**) |
| dcache `dirty` = 0, `snapshots`++ | `dcache_steal_dirty_budgeted` 9456-9459, `dcache_flush_slot_inner_budgeted` 9961-9964 | PUT | **yes**, at the copy, before the PUT starts | "nothing waits here" while the only copy is in flight; `dcache_note_committed` guards with `snap_seq`, a failed PUT marks dirty again (10131-10144). Other readers of `dirty` not checked (**G**) |
| dcache `nrange` = 0 | new whole image: `dcache_take` 8879, `dcache_patch_full` 8504, `dcache_apply_init` 8955, full PUT failed 10129; new partial load 8978 | none: the new bytes replace or re-add the ranges | yes, by design | none for ranges re-added; 7854 (truncate) and 9060 (lane write) not judged (**G**) |
| dcache `object_gen` = 0, `stored_end` = 0, `unheard` = 0 | `dcache_take` 8881-8883 | none: a new image | yes, by design | the entry forgets an upload whose REPORT may be out; the putid table still names it (**G**) |
| ledger `done` of a ticket **admit batch** (another field of the same name) | admit sender, ledger 542-543 | ticket admit reply | no: set after the batch RPC returned | listed so it is not mistaken for the object's `done` (**R**) |
| local inode size | `efs_client_append_stage_commit` 11856 | REPORT of the appended bytes | **yes**, at staging | this mount's `stat()` shows the reserved end before the bytes are stored; after a failure a longer file until the next fetch (**G**) |
| size owed `claimed` | `report_owed_claim` 2821 | REPORT | yes, at record build; becomes `end` only after a round applied (2810) | a claim counted as owed and sent again could undo a later `truncate()` (**R** for the guard comment, effect **G**) |
| ledger `sent` | `ledger_mark_sent`, ledger 322 | ticket admit | yes, before the request | conservative: the ticket is settled rather than dropped (**R**) |

## Only after the answer

| Field | Set at | Answer | Early? | What a wrong value does |
|---|---|---|---|---|
| dcache `object_gen`, `object_seq`, `object_*` (nodes, sums, span, base, epoch, ticket) | `dcache_put_now_budgeted` 7421-7440 | PUT | no | (it says "uploaded", not "stored") |
| dcache `object_*` for a delegated publication | `efs_dcache_finish_publication` 8063-8069 | PUT verdict | no | |
| dcache `stored_end` | `dcache_put_now_budgeted` 7424 | PUT | no | |
| putid table (`gen`, `seq`, `span_base_gen`, base list, `put_seq`) | `putid_note` 720-732 | PUT | no | |
| putid entry dropped | `putid_drop_snapshot` after REPORT OK 4287; `putid_drop` for a chunk truncated away 3751 | REPORT, or the truncate | no | |
| dcache `table_seq` | `dcache_table_stamp` 6991 | PUT | no | |
| ledger `putting`, `done` on a PUT failed or abandoned (`release(seq, 0)`: 7277, 7282, 7298, 7354, 7386, 6421, 6447) | `efs_client_put_release`, ledger 644-645 | PUT | no (a PUT that timed out may have reached members; no REPORT carries it) | orphan fragments at worst (**G**) |
| dcache `base_gen`, `sent_whole` from an accepted REPORT | `dcache_note_committed` 11909, 11947-11949 | REPORT | no | a span's answer names its base, maybe another mount's (**R**) |
| dcache `committed_*`, `nrange`, `wend`, `stored_end` cleared, body freed | `dcache_note_committed` 11921-11969 | REPORT | no. **Too late in one case:** with a newer snapshot owning the body, the accepted object's ranges stay listed | those ranges are stored again over another mount's (**U**, same branch) |
| dcache `committed_*`, ranges, body (delegated) | `efs_dcache_complete_publication` 8110, `efs_dcache_consume_publication` 8222 | REPORT verdict OK | no | |
| `g_cbase` hint (the object a chunk was accepted on) | `cbase_note` 913, from 4281 and 2658 | REPORT | no | |
| dcache `base_gen`, `image_epoch`, `pending_*` after a replay | `dcache_replay_stale_ex_budgeted` 12882-12895 | fetch and PUT | no | |
| unit span removed | `report_units_published` 11567 | REPORT | no | |
| published size | `efs_client_published_raise`, 4293 | REPORT | no | |
| local chunk map from the server | `apply_chunk_recs`, `ops.c` 291-304 | a metadata reply | no | replaces the rows written at a PUT's end; whether it can replace a newer own upload is K485/K473 ground (**G**) |
| local chunk map cleared | `export_forget_unreported` 12089-12090 (give-up, take-back, dropped chunk) | none: the upload is abandoned | by design | (**G**) |
| dcache `pending_sent` | `dcache_cycle_sent` 11996 | none: it records "sent" | no | |
| dcache `pending_*`, `stalled` after a STALE | `dcache_cycle_verdict` 12049-12066 | REPORT | no | |
| `g_cbase` cleared | `cbase_reconcile` 941, `cbase_hint` 954 | a fetch that shows the hint is gone | no | |
| dcache `given_up_seq`, `taken_back`; unit `dead` | 12122, 12348, `unit_kill` 12191 | none: marks for later work | no | |
| degraded mark (`dg_obj`) | `degraded_record` 6074 (`dgobj_note`) | PUT | no | |

## Not read

Truncate and clip paths (`efs_dcache_retire_clipped`, `dcache_drop_locked`), unit span edits for writers
(11164, 11191, 11469, 11717, 12257), `dcache_snapshot_done_locked`, the replay's `snap_seq` (12662). The delegated publication's own owner (`writer_state.c`, `publication_writeback.c`), the callers of
`efs_client_degraded_drop`, and the append stage's size-owed path through `efs_client_append_staged`.
