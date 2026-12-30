# K625: last close() on a full store drops what did not fit (Dec 30, 2026)

Item: [K625](../status/k/K625.md), D256. Branch `claude/104-k625` against base `4cfe00f5aa`. Host fcstor004, TCP, three members
on one host (member 3 quota 4 MiB), ports 24550-24559, buffered I/O. Stores under `/data1/05`, kept.

## Reproduce

On a mount host, with a built tree (`make all efsd efs-mgmt tests/faults/efsd tests/faults/fullwait-client`):

- cell: `EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k625_refused_append.py`
- timings: `python3 scripts/evidence/k625/close_open_time.py <built tree>` with the same variables, once per tree.

## close() and open() on the full store

Plain `efs-fuse`, five files a round, two rounds, `v1.0.3-alpha` (`cb0b11071875`) against the repair (`19bfc3bc6fca`, the last
source change of the branch). This session held fcstor004 (cluster use), with no other hold listed at the start. Short series,
not a rate result. Each cell is median (max) in ms.

| | 1.0.3 round 1 | 1.0.3 round 2 | repair round 1 | repair round 2 |
|---|---|---|---|---|
| refused `close()` | 3 (30039) | 3 (30051) | 4 (30048) | 4 (30022) |
| `open()` of the same file right after | 31 (33) | 31 (36) | 36 (50) | 40 (42) |
| worst `open()` of another file, same open-edge stripe | 7 (15) | 10 (28) | 22 (33) | 22 (24) |
| worst `open()` of another file, other stripe | 8 (15) | 10 (26) | 4 (5) | 3 (6) |

The first refused `close()` of a mount waits the whole 30 s budget on both trees. On the repair another file on the same
stripe waits for the drop, up to 33 ms here. No `close()` of a reopened descriptor failed in any of these 20 files a tree.

Found by this measurement and repaired: at `7ea7abed7448` a read-only descriptor opened just after the refused `close()` got
`EIO` from its own `close()` in 2 of 10 (the drop recorded a loss that descriptor picked up).

## Verdicts

Last source change: `19bfc3bc6fca`; later commits change tests and this page. Base: `4cfe00f5aa`.

| What | Head | Result |
|---|---|---|
| mounted cell, all arms | `19bfc3bc6fca` | PASS |
| `test_append_cleanup` (units g, h), `test_open_interface`, `test_declaration_gate` | `19bfc3bc6fca` | PASS |
| `make -i -j8 test` | `19bfc3bc6f` | only `test_cli_docs` and `test_k590_resend_unhosted` fail. `test_k590` prints the same line on base. `test_cli_docs` stopped before its check on both trees (the exported host tree had no `README.md`); run in the repository on the Mac at `a1d735ce39`: PASS |
| mounted cell with the extending `pwrite()` arm, both orders | `a1d735ce39` | PASS |
| 143 further test files that compile or read the changed sources (`test-long`, `test-slow`, unlisted) | `19bfc3bc6fca` and base | the same 5 fail on both: `test_k106_backlog_full`, `test_k114_read_sites`, `test_k527_refused_later`, `test_k629_mkfs_formed`, `test_node_waiter_cut` |
| sanitizer entries whose program names a changed source | `19bfc3bc6fca` | ASan 95 of 95, TSan 112 of 112 PASS |
| K106 accept, commit cut, halt, in-flight (3), poke wait, backlog `open`/`held`, flock guards 1-2; K109; `test_k191_close_step`; K285 `--quota-observation` | `3949af5de3` or `f5ff8faa41` | PASS |
| K106 flock guards arm 3 | `3d36c02d13` and base | FAIL on both, same lines (`flock` `EAGAIN` at `test_k106_flock_guards.py:88`, then the unmount left busy); `test_k106_backlog_full full` fails on both on `ms<10000` |

**The held CLOSE:** while the members answer the give-back `EBUSY`, another mount's `O_APPEND` `write()` to the file returned
`EIO` after 30.0 s ("another session holds OPEN appends") and the size stayed; once the CLOSE was answered a new append landed
at the old end.

**One member stopped** (SIGSTOP 40 s). `scripts/evidence/k625/stopped_close.py TREE` runs unchanged on base and head, three
rounds each at `f79ad81a2f` against `4cfe00f5aa`: the `close()` with member 2 stopped returned `EIO` in 5.7 to 6.0 s on both
("no quorum"), and 45 s later both showed the same: `stat()` `EIO` on the other mount, the grown size on the writing mount.
So that errno and time are not from this change. A second run with the `stat()` timed and repeated (`d835d13338`, two rounds
each on base and head, fcstor006): that `EIO` is the first `stat()` only (30001 ms, `reply-eio call=attr-resume`, the member
it had stopped hearing); the next answered in 162 ms with size 135168 and the appended bytes not there. Once member 3 had
room, both mounts read the appended bytes 45 s later, with no reopen; which background path stored them was not traced. On the repair the mount then logs `give-back-kept ... reason=flush rc=-8`
and sends the plain CLOSE, also for the file closed just before the stop, whose release was still in its last attempt. In the
cell (`K625_STOP=2`, `4403b6d33c`) the other mount saw the grown size without the appended bytes: the first "K625 remains
when" line.

**The drop and `pwrite()`:** it takes what is not published, from the published size (`write.c` `efs_client_give_back_drop`;
`ops.c` `efs_client_lost_note` clamps to it). A `pwrite()` extension cannot be in that range together with an append: an append
is not staged while a unit of the file is unpublished (`write.c` `efs_client_append_stage_enter`, `occupied`), and a
`write()` past a staged append publishes it first (`efs_fuse/write.c` `fuse_unit_begin`, `efs_client_append_ahead`), which on a
full store is refused. In the cell the `pwrite()` after the append returned `ENOSPC`, and the append after a `pwrite()`
returned `ENOSPC` with no give-back. That last refusal may not have reached the staging check (the log does not say which
refusal the `write()` got), so this order rests on the source: a chunk that is dirty, or uploaded and not committed, is not
empty (`write.c` `unit_empty`, `unit_chunk_state`). A `pwrite()` that does **not** extend past the staged append
(`efs_client_append_ahead`, `end <= granted`) is not published first, and where it overwrites unpublished appended bytes it
is dropped with them (source; not run).

## Review repairs (second read, lead's A to C)

Each red ran on fcstor004 before its repair.

| Item | Red | Repair |
|---|---|---|
| F1: the releaser held the publication slot and waited for the append stripe a flush held | `fa7a4181dd`: `open()` of another file on the same open-edge stripe did not return while a `truncate()` flush held the stripe | `append_lock_try`; refused goes again. Head: the `open()` returned in 1 ms |
| A: the give-back loop never ends on a take-back that answers OK and leaves the row | `342b9cac44`: `rc=0 after 8 calls` | the same offset twice is `EBUSY` |
| C: `t_give_back_held` outlived the release | none (by reading) | cleared in `efs_open_give_back_done` |
| F2a: a stage past the offset completed the reservation as a hole | `87f03e516c`: `rc=0 open=0 size=208` (a staged publication; no K211 pin case was run) | the give-back answers `EBUSY`; the fence and abandon paths unchanged |

**B (a REPORT between the rejections and the drop):** the cell's `rejected` arm asserts `fsync()` with no error, the bytes on
the other mount and `close()` with no error on the descriptor opened after the pass ended at the hook. PASS. No background
REPORT is forced inside that window.

**F3, repaired.** Found: the file's stored end (130072) lies in chunk 0; before the last `close()` a second descriptor's
`pwrite()` returned 100 for bytes at 128072, below that end, not yet stored. Both `close()` answered `ENOSPC`; after a reopen
with room every call succeeded and the 100 bytes were gone. Traced with prints in a host-only copy of `c5de3dcfa7` (fcstor006):
the drop cuts chunk 0 and keeps it dirty with the 100 bytes; `report_drop_rest` counted that entry as left, so the lost byte
outlived the CLOSE; at the next write the REPORT discarded the chunk as given up. Repair (`d359ccc498`): in the give-back an
entry left with bytes only below the lost one is kept, its earlier object and images are forgotten, it is marked to be uploaded
again from the cut body, and the lost mark ends. Before anything is dropped the mount now sends the plain CLOSE
(`give-back-kept reason=held`) if a write or PUT is still under way from that chunk on, a writer's own ranges are there, or the
kernel cannot be told the new end; if the drop runs out of memory the mark stays and the next `fsync()` hears a write error.

| Arm (`tests/test_k625_refused_append.py`) | before (`e2c659148d`) | after |
|---|---|---|
| `over`: overwrite below the end, in its chunk, after the append | 100 bytes gone | on the other mount |
| `ovf`: the same, reopened while still full | gone | `open()` for writing `ENOSPC`; `fsync()` on an `O_RDONLY` descriptor `ENOSPC`; after room on the other mount |
| `ove`: overwrite in an earlier chunk | kept | kept |
| `ovb`: overwrite before the append, same chunk (the append was accepted) | gone | on the other mount |

The full-store checks have no red of their own: they guard the repaired state (`795294226b`).

**F2b (`scripts/evidence/k625/lane_close.py TREE MODE`, base `4cfe00f5aa` and `229b5ccf08`, two rounds each):** none of the
three orders reached another mount's `pwrite()` landing in the range while the writer's bytes were unpublished.

| MODE | base | repair |
|---|---|---|
| `running` | 135168, the other mount's 2048 bytes then the writer's | the same |
| `stopped` | the other `open()` `EIO` after 60 s; 135168, the writer's bytes | the other `open()` `EIO`; 131072 (dropped) |
| `opened` | the writer's `O_APPEND` `write()` itself `ENOSPC`; 133120, the other mount's bytes | the same |

Both mounts read the same in every row.

**Final set after the review repairs** (`94a16c0069`, base results as above):

| What | Result |
|---|---|
| mounted cell | 1 FAIL at `94a16c0069`: no give-back line for `over`; its release met a later arm's give-back hold, then its own flush was stopped at the stripe hook, and member 3 got room. After a test-only change (`c5de3dcfa7`: wait for `over`'s line first) 3 of 3 passed, with a check on `over` too weak to see F3 |
| `make -i -j8 test` | only `test_k590_resend_unhosted` fails, as on base (`test_cli_docs` PASS with `README.md` in the exported tree) |
| 143 further test files | the same 5 fail as on base |
| sanitizer entries whose program names a changed source | ASan 95 of 95, TSan 112 of 112 PASS |

**Joined head** (`9c4956bf00`: the F3 repair merged with `claude/104` at `6cdfec2d37`; fcstor006, TCP, ports 24550-24559;
binaries and logs under `/data1/05/k625x-9c4956bf00a4`, comparisons under `k625y-31af7d0748a4`):

| What | Result |
|---|---|
| mounted cell | PASS |
| 7 unit binaries (append cleanup, transaction, interleave, `pub_stage`, `meta_apply`, `open_interface`, declaration gate) | rc=0 |
| `make -i -j8 test` | 2 fail, both from the join and green at `31af7d0748`: `test_k664_reply_stamp` (the new query unclassified), `test_append_taken_back` (a harness stub defined twice) |
| `test_k527_refused_later` (outside `make test`) | fails with the same error on plain `6cdfec2d37`; three other slicers were started without their arm name: not a result |
| ASan, whole list | 207 of 207 PASS |
| TSan, whole list | 200 run, 2 fail: `member_limit` (the run's 10-port range; alone without it at `31af7d0748`: PASS), `tsan_tsd_destructor` (NOTRUN with this toolchain, also on plain `6cdfec2d37`) |

The paths that leave the CLOSE plain or keep the mark (`give-back-kept reason=held` and `reason=mark`) printed in no run: by
source only.

**An append across a chunk boundary** (`48f12d5520`, src as `9c4956bf00`, fcstor006, `/data1/05/k625z-48f12d5520e8`): the
appends of `over`, `ovf` and `ovb` cross from the first chunk into the next, so each lists a unit of both. After the reopen an
`fsync()` of a write confined to the first chunk answers ok and the other mount reads it, the overwrite and every stored byte;
the whole cell PASS.

**Outside this repair, by source only:** an `EIO` give-up of a `write()` across a chunk boundary discards its chunks whole,
bytes below the lost byte included. For bytes not yet uploaded each file description open then gets `EIO` at its next
`fsync()` or `close()`, one opened later gets nothing; a copy uploaded but not yet reported can be dropped with no new error.

**An older lost byte** (`ff5ab779c5`, code changed; `/data1/05/k625n-ff5ab779c58d`): with a byte of an earlier `EIO`
give-up still standing below the published size, the drop's walk started there and discarded chunks the refused appends never
touched, recording nothing. `tests/test_k625_older_mark.py` was red (`22d1ab183c`); `give_back_blocked()` now answers held.
At `ff5ab779c5`: that unit, the 7 unit binaries, the whole cell, `make -i -j8 test` (no failure), ASan 56 of 56 and TSan 55 of
55 of the entries that hold `write.c`, `member_limit` under TSan alone: all PASS. Outside `make test`, by name:
`test_k249_slot_put_mounted` and `test_u1_flush_direct_mounted` need arguments and `test_k384c_report_race` a fault build (not
results), `test_k527_refused_later` as above.

**Known limits:** a remainder of many chunks costs up to three calls per ticket under the file's stripe; a mount that ends
before the pass leaves the plain CLOSE.

**Not run:** the give-back forwarded to another member; a mount ending before the pass completes; a remainder of many chunks
(every refused retry of a
chunk makes a new ticket). The size-record-only REPORT arriving late is argued from the source, not run.
