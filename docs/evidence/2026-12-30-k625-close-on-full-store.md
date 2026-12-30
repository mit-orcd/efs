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
So that errno and time are not from this change. On the repair the mount then logs `give-back-kept ... reason=flush rc=-8`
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

**Known limits:** a remainder of many chunks costs up to three calls per ticket under the file's stripe; a mount that ends
before the pass leaves the plain CLOSE.

**Not run:** the give-back forwarded to another member; a mount ending before the pass completes; a remainder of many chunks
(every refused retry of a
chunk makes a new ticket). The size-record-only REPORT arriving late is argued from the source, not run.
