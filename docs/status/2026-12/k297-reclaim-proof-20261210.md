# K297: reclaim removes a file while recovery is proving it

Dec 10. Verdict: **VERIFY**. Branch `claude/k297-reclaim-proof-777cb4`, built on
devel `3e3cf3336`; code and tests were run at `9bf714653` (ASan, the candidate
row and the catalogued units at the final tree), and the later merge of devel
`fb1e00e63` brought documentation only. This page does not edit the [K297 row](../k/K297.md). Line
numbers are those of this branch.

## Defect and effect

After an unclean stop a member reads and hashes every fragment and segment file
it holds, and answers COMMIT with `EIO` until done. Each proof holds a per-file
guard. The reclaim journal worker, which `unlink()`s the files of deleted data,
did not take it.

**Effect for a program: none observed, and none follows from the source.
No acknowledged data can be lost by this race.**

- Reclaim only removes files whose data is already deleted (a dead inode, or a
  segment with no live file).
- A proof opens its file once and reads through that descriptor. `unlink()`
  does not change what an open descriptor reads, so the proof passes on the same
  bytes whether the name goes away during it or just after it.
- Reproduced on three real members with one proof held inside its `pread()`
  (`scripts/evidence/k297/recovery_race.py` with the preload
  `scripts/evidence/k297/shim.c`):

| Case | devel `3e3cf3336` | this branch |
| --- | --- | --- |
| `unlink()` of a 1 MiB file while node 3 proves its fragment | fragment removed during the proof; the read resumes on `st_nlink` 0 | fragment stays until the proof ends, then is removed |
| small packed files deleted, node 3 killed before it removed the segment, journal replayed during recovery | segment removed during the proof; read resumes on `st_nlink` 0 | the journal worker took the guard first, so the proof found no file |
| both: recovery | verified; `missing=0 marked=0 dropped=0` | same |
| both: client | kept file reads exact; new write, `fsync()`, read succeed; data-commit to node 3 rc 0 | same |

So the fix restores a stated invariant (reclaim never removes a file a proof
guards). It does not change anything a program can see.

Unreproduced, source only: if a proof finds a file corrupt and reclaim removes
it before recovery drops it, `server_recovery_drop` sees `ENOENT`, counts
nothing twice, and forgets the root's barrier history (the unreadable time counts
as covered). The guard now closes that window too.

## A separate finding this fix does not address

Present on devel and on this branch: `unlink()` a file while a recovering member
is in its **metadata** phase. Recovery has already fetched the page of published
objects; reclaim removes the file; recovery then finds it missing and, before
asking the leader (which answers "superseded"), forgets every root's barrier
history (`src/server/recovery.c:479`). Reproduced with the `inventory` case on
both builds:

    store: put sync root=... barrier history forgotten (1 entries): a published fragment is missing without a mark
    recovery: verified ... missing=16 marked=0 ... superseded=16

Not found recorded in the K rows, decisions, known errors or the K110 page. It is
not a reason to hold this fix; whether it gets a row is the tech lead's call.
Recovery still verifies and later writes are fine. By the comment at the top of
`recovery.c`, a client holding writes the crashed boot acknowledged can then no
longer count that member's fragments in its `fsync()`. That consequence was not
reproduced.

## What the branch changes

Two commits by Michel Erb (the Codex hand-off, applied unchanged with `git am`):

- `server_segment_delete` holds the segment guard for writing around its
  unlinks and directory sync (`src/server/segment_store.c:563`).
- `gc_dead_directory` unlinks `<ci>.<fi>.<gen>` files through
  `gc_dead_fragment`, which takes the fragment mutex and re-`lstat`s under it
  (`src/server/store.c:1082`). Two name parsers moved up unchanged.
- Two unit cases, `test_reclaim --inode-proof-lock` and `--segment-proof-lock`.

Added in review: the unit's observer stops watching the guard before releasing
it (the second root's file takes the same mutex afterwards and tripped an
assert on the fixed code); the reproduction and measurement scripts; candidate
group K297 and both sanitizer lists. Not in `make test-long`: its budget is full.

## Lock order

"Guard" is the fragment mutex or the segment read-write lock.

| Operation | Held when it takes the guard | Taken while holding it |
| --- | --- | --- |
| chunk PUT, chunk rebuild | inode guard, read (`store.c:3546`, `:3579`); guard at `:3550`, `:3583` | `s->lock` (`store.c:3420`, `:3459`, `:3490`, `:3524`), usage file lock (`:3483`, `:3515`), `put_sync_mu` (`:2092`), `zero_dio_mu` (`:2837`) |
| fragment drop (`server_delete_fragment_if_sum`) | nothing (`store.c:804`) | `s->lock` (`:889`); directory `fsync()` (`:818`, `:872`, `:897`) |
| recovery proof, chunk | nothing (`store.c:2604`) | in `server_recovery_drop`: root `mu` then `rec_mu` (`store.c:2419`, `:2420`), `put_sync_mu` (`:2440`), `s->lock` (`:2518`) |
| recovery proof, segment | nothing (`segment_store.c:640`) | same |
| segment PUT and rebuild (packer, `segment_rebuild.c:483`) | nothing (`segment_store.c:312`) | a Raft read (`:314`), `fence_mu` read (`:332`), `s->lock` (`:366`, `:380`, `:397`); file and directory `fsync()` |
| reclaim accept | `rj.mu` (`reclaim.c:566`); guard at `:611` (segment guard or inode guard) | `fence_mu` write (`:612`) |
| journal worker, whole inode (**new**) | nothing (`rj.mu` released before `reclaim.c:722`; guard at `store.c:1085`) | nothing |
| journal worker, segment (**new**) | nothing (`reclaim.c:710`; guard at `segment_store.c:564`) | nothing; directory `fsync()` |
| journal worker, superseded fragment | nothing (drop path, `store.c:804`) | as drop; the inode guard (`store.c:1417`) only after the mutex is released |
| segment read, audit, compaction read | take no guard (`segment_store.c:497`) | |

**No inversion.** Both new acquisitions are by a thread that holds no lock and
takes none while it holds the guard, so they add no edge to the lock graph. A
journal worker (there are 4) can now wait for a segment PUT that holds the same
guard slot across a Raft read.

## Who removes fragment and segment files

All `unlink`, `unlinkat`, `rename` and `gc_unlink_file` calls in `src/server`
on these paths. All can run while recovery is active.

| Site | Objects | Under the proof's guard |
| --- | --- | --- |
| `store.c:870` `server_delete_fragment_if_sum` (drop, superseded, put-orphan) | one fragment | yes (`:804`) |
| `store.c:1093` `gc_dead_fragment` | files of a dead inode | **now yes** |
| `store.c:2504` `server_recovery_drop` | unprovable file | yes, held by its callers |
| `store.c:3468` PUT refused on quota or disk after creating | the PUT's own new file | yes |
| `store.c:523` `server_unlink_fragment_files` | one fragment | no; `efsd` never reaches it (only through `efs_store_del`, whose one caller is the simulator, `src/sim/sim.c:1112`) |
| `segment_store.c:226` failed segment write | the PUT's own file | yes |
| `segment_store.c:359` bad copy replaced by a PUT | one segment fragment | yes |
| `segment_store.c:572` `server_segment_delete` | a deleted segment's files | **now yes** |

No other site removes or renames these files; there is no start-up sweep of
them. The other calls act on the journal, ledgers, death pages, usage file,
durability record, membership files, metadata snapshot images (`raft_host.c`),
probe files and test-hook markers. `rmdir` removes only empty
directories.

Files `gc_dead_directory` still removes without a guard: anything directly in
the inode directory (only chunk-group directories belong there) and any name
that is not `<ci>.<fi>.<gen>`. Recovery counts both as foreign and never opens
them, and no PUT creates them, so there is nothing to guard.

## The segment guard across the directory sync

`server_segment_guard` is a hashed table of 256 locks
(`segment_store.c:63`). Segment reads take no guard, so no `read()` waits. A
PUT, proof or accept of a segment in the same slot can wait for a delete. Left
as it is: the delete holds the slot less than a segment PUT already does.

## Numbers

amd (32 CPUs, store on `/data1`, NVMe), `scripts/evidence/k297/bench.sh`
(which builds `scripts/evidence/k297/bench.c`), two runs per build, real store,
journal and segment code in the unit fixture:

| | devel | this branch |
| --- | --- | --- |
| reclaim one inode of 8000 chunk files, 10 rounds | 129 to 166 ms | 130 to 165 ms |
| `server_segment_delete`, p50 / max of 300 | 6.1 / 16.3 ms | 6.1 / 13.7 ms (this is the guard hold) |
| `server_segment_put`, p50 / max (holds the same slot) | 15.7 / 75.2 ms | 15.5 / 69.3 ms |

Existing units, three runs each (store roots under `/tmp`, tmpfs on amd), same on both: `test_reclaim` 14.6 to 14.9 s,
`test_store_gc` 24 to 27 ms, `test_ba_upload_retire` 58 to 115 ms.

## Tests

Red before, on devel plus the test commit only (both exit 1):

    whole-inode journal deleter while proof guard held: lock attempts=0 unlink completions=1 rc=0 errno=0
    segment journal deleter while proof guard held: lock attempts=0 unlink completions=1 rc=0 errno=0
    test_reclaim: tests/test_reclaim.c:773: t_proof_reclaim: Assertion `guarded' failed.

On the branch (both exit 0):

    whole-inode journal deleter while proof guard held: lock attempts=1 unlink completions=0 rc=0 errno=0
    segment journal deleter while proof guard held: lock attempts=1 unlink completions=0 rc=0 errno=0

Eight copies of both at once, three rounds (store roots on tmpfs): 24 of 24
pass, 2.13 to 2.14 s. The candidate group's command, run as written: rc 0.

ASan: `sanitizer_check.sh asan` with `reclaim_inode_proof` and
`reclaim_segment_proof`: 2 run, 0 failed.

TSan: `sanitizer_check.sh tsan` with `reclaim`, `reclaim_inode_proof`,
`reclaim_segment_proof`, `put_orphan`, `k36_recovery`, `k36_segment_recovery`,
`k37_segment_rebuild`: 7 run, 0 failed. `test_store_gc`, `test_store_overwrite`,
`test_ba_delete_accounting` and `test_ba_upload_retire` (3 modes) under TSan: no
report. `test_store_durability` under TSan reports 3 data races and 1 thread
leak, the same on devel.

With TSan's deadlock detector on (the catalogue runs without it) the full
`test_reclaim` is clean; the two new cases report a cycle that the fixture makes
itself: its thread holds the guard and then takes `rj.mu` to release the worker,
the reverse of `accept`'s order. The product has no such path.

Every unit `scripts/tests_for.py` lists for `server/store`, `server/reclaim` and
`server/segment_store` passes on the final tree (or on the Mac, below).

Mounted, on the branch's normal build: `test_k36_recovery.py` PASS (77 s),
`test_k36_segment_recovery.py` PASS (33 s).

`make -i EFS_FUSE_PREFIX= test` on amd (Python 3.14.4), devel `3e3cf3336`
against the branch at `9bf714653`, both from `git archive` trees: 776 s and
796 s. Four failures are common to both (`test_build_libfuse.py`; two checks
that need a Git checkout, `gen_settings.py --check` and `check_k_register.py`;
the K25 scratch check on `test_store_durability.c`). The branch had one more:
`test_b6_room_claimant.py`, one of two refused `close()` calls returned 0
instead of `ENOSPC`, before the test deletes anything, so before reclaim has
work. Ten alternating reruns on each build: 20 of 20 pass.

On the Mac: `test_put_sync_commit_roots.py`, `test_storage_root_inventory.py`,
`test_store_tls.py` (they slice the changed sources), `gen_settings.py --check`,
`test_sanitizer_run.py`, `test_env_inventory.py`, `test_make_test_recipe.py`,
`test_candidate_run.py` PASS. `test_code_graph.py`: 14 of 15; the paraphrase
case has no entry for the route question "which session holds a file's cache
rights": devel has the route in `tools/graphify/routes.json` and no paraphrase
in the test.

## Reproduce

On a Linux host with FUSE, from a built tree
(`make EFS_FUSE_PREFIX= all tests/faults/efsd tests/test_reclaim`); `<run>` is an
existing directory under `/data1/efs/runs`:

    TMPDIR=/tmp/<dir> timeout 25 ./tests/test_reclaim --inode-proof-lock
    TMPDIR=/tmp/<dir> timeout 25 ./tests/test_reclaim --segment-proof-lock
    EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=/tmp/<dir> python3 scripts/evidence/k297/recovery_race.py
    TMPDIR=/data1/efs/runs/<run> sh scripts/evidence/k297/bench.sh

For the devel column, copy `scripts/evidence/k297/` into a devel tree.

## Not checked

- RDMA (no changed code is on a transport path).
- ASan beyond the two new cases, leak check and `make test-long` as a whole.
- Python 3.9: amd runs 3.14.4, so `py_compile` was under 3.14 only.
- Reclaim time under concurrent PUT load, where the fragment mutex buckets are
  shared.
- On real members the fixed build's segment case never reached a held proof (the
  journal worker won); only the unit holds that guard against the worker.
- Power loss; the stops here are `SIGKILL`.
- The client-side consequence of the separate finding above.
- A corrupt file racing reclaim on a real member.
