# K189: two `mkdir` of one name both succeed (Nov 27 2026)

Verdict: **PASS on intel2 for the two cases of row [K189](../k/K189.md), the mount root and a spreading directory. Two
related paths stay open, shown by held runs on the unfixed and the fixed tree. Unmerged, review and full gate NOTRUN.**

| two creations of one name, one delayed inside the server | after the branch |
|---|---|
| two `mkdir` in the mount root | **fixed** (held case `root`) |
| two `mkdir` in a directory that starts to spread | **fixed** (held case `spread`; split load) |
| `mkdir` delayed just before its commit, `open(O_CREAT\|O_EXCL)` in the mount root: both succeeded and the directory replaced the file | **fixed** (held case `file`) |
| two `mkdir` in the mount root while the root itself starts to spread | **open** (held case `late`) |
| `mkdir` in the mount root committing, `symlink()` of the same name landing before the commit is applied | **open** (held case `intent`) |
| `link()` onto a name created after its lookup | **open**, read from the code, not run |

Branch `claude/k189-mkdir-exclusive`, cut from devel `e567dd256`: hook points and failing tests `5472c9761`, fix
`2eb559385`, run script `90efa6cc4`, test corrections `015d404fd`. Devel was at `3cd6414d6` (one line file,
`scripts/candidate_plan.tsv`) when this was written; `git merge-tree` is clean; not merged here.

Later: `intent` and `link()` are changed on the branch `claude/k189-name-matrix` (`17ca11b3b`, not run on Linux); see the
[name matrix](k189-name-matrix-20261127.md#step-2-families-a-and-b-built-matrix-not-rerun). This page describes this branch.

## What an application sees

Healthy three-member cluster. Every row needs one request delayed inside the server at a named point; a test hold does
that. Without a hold the two `mkdir` of row 1 were not seen: 0 of 1,200 name pairs in the mount root and 0 of 1,200 in
a nested directory ([K184 page](k184-create-stale-20261127.md)).

| system calls and condition | before | POSIX expects | stored data (before) | after |
|---|---|---|---|---|
| two clients `mkdir` one name | success to both | one `EEXIST` | the name is the second directory; a file made in the first is `ENOENT` by its path; parent `st_nlink` 4 with one subdirectory | one success, one `EEXIST`, `st_nlink` 3 |
| `mkdir` and `open(O_CREAT\|O_EXCL)` one name, mount root | success to both | one `EEXIST` | the name is the directory; the file is gone from the namespace | `mkdir` returns `EEXIST`, the file stays |
| case `late` | success to both | one `EEXIST` | as row 1 | **unchanged** |
| case `intent` | success to both | one `EEXIST` | the name is the directory; the symlink is gone | **unchanged** |

## Cause

A `mkdir` whose entry, parent and new directory are not all in one metadata group runs as a transaction: always for
some names in the mount root (its children are placed in both groups), and for some names in a directory that is
spreading or spread. [`server_raft_host_mkdir`](../../../src/server/raft_host.c) looked the name up, reserved the inode
number, then read the entry's **version** and required that version at PREPARE. An entry made between the lookup and
the version read was the new baseline, and was replaced. A log-entry create does not change the version at all, so one
made after the read was replaced too.

A `mkdir` in a `LOCAL` directory commits as one log entry. If the directory started to spread first, the entry went to
the old key, which a transaction on the new key does not meet.

## Fix

- The transaction reads the entry's **bytes** after the reservation. A live entry is refused as stale; PREPARE requires
  the bytes unchanged (`EFS_TXN_EXCL_VALUE`). This is the step the file create transaction got in K184, now one helper
  (`host_dentry_capture_free`) used by both.
- The `mkdir` log apply (`mkdir_batch`, [create.c](../../../src/meta/meta_apply/create.c)) refuses an entry whose key a
  split has moved, as the file apply does since K184. Nothing is recorded.
- The refused caller gets `EEXIST`, not `EIO` or `EBUSY`: the client already resends a `mkdir` answered stale with the
  same identity (`rpc_send_recv_dual_once`; `inode_rpc.c` unchanged), and the server's lookup then finds the name.
- Parent link count: the refused transaction is dropped before commit, so its `nlink` delta is never applied; the held
  cases assert `st_nlink` = 2 + subdirectories on a third mount. By reading, its reserved inode number goes with the
  dropped intents and nothing is written.

No wire, KV or log format change.

## The two open paths: what each needs (not done)

**`late` (mount root only, while the root spreads).** `a` reads the root as `LOCAL`; the root starts to spread; `b`
looks the name up while `a` is uncommitted; `a` prepares and commits under the old key, `b` under the new one. Neither
meets the other. By reading, closing it needs all of: PREPARE apply on the parent's home shard refusing a name key that the
parent's current layout no longer uses; the new-layout transaction also guarding the old key; and the split not
finishing past a pending intent in the old range. That changes transaction prepare and the migration, so it is not in
this branch. A nested directory cannot reach this (its `LOCAL` `mkdir` is a log entry). By reading, the same window can
also lose a single `mkdir`'s entry if it commits after the spread finished; not run. At the product threshold the root
must cross 65,536 entries during the call.

**`intent`.** A log-entry create writes a name key without checking for a transaction's pending intent on it:
`meta_write_check_as` ([rows.c](../../../src/meta/meta_apply/rows.c)) guards inode, lane and append rows, not name rows.
Shown with `symlink()`; by reading `open(O_CREAT)` takes the same path. Closing it needs name rows in that check, with
every log apply that writes a name (create, symlink, unlink, rmdir, migration) answering busy: a change to other
operations that needs its own review.

## The other namespace operations (read from the code)

| operation | lookup-then-reserve gap |
|---|---|
| `rmdir` | none: the entry images it removes are captured against the looked-up inode and compared at PREPARE (`efs_meta_capture_dentry_drop`, `host_dent_drop_prep`) |
| `rename` onto a directory | none: the destination bytes are captured before the lookup and compared at PREPARE |
| `symlink` | none: the log apply decides existence itself and the transaction uses the K184 byte capture. It does have the `intent` path above |
| `link` | **has it**: looks the name up, then reads its version and requires only that (`server_raft_host_link`). Not run, not changed |

Also read, not changed: a `mkdir` refused with `EEXIST` records no receipt (file creates do), so a delayed duplicate of
that request arriving after the name is removed could create the directory.

## Evidence

Host intel2: 8 cores, 15 GB, Linux 6.12.0-211.67.1.el10_2.x86_64, gcc 14.3.1, Python 3.12.15, local home volume. Three
members and the mounts on loopback TCP (`EFS_TRANSPORT=tcp` in the held cases and the loads), buffered, ports 18800 to 18899 (18800 to 18817 seen where sampled), quota 1 GiB per member (split load 4 GiB). Fault
builds (`tests/faults/efsd`), spread threshold 4 in the held cases and 64 in the split load. Trees: `git archive` of
`5472c9761` (unfixed, "before") and of `90efa6cc4` / `015d404fd` (same product code). Binaries (sha256 prefixes
`tests/faults/efsd` / `efs-fuse`): before `224a480cb2de57a1` / `c0dd126b28816da6`, fixed `a212f03593bdcc0d` /
`f624a03f74b81af2`. No kernel I/O error line before, between series or after.

| check | before (`5472c9761`) | fixed |
|---|---|---|
| `test_meta_apply` | case `test_k189_mkdir_moved_route` fails (3 checks) | whole binary OK |
| held `root`, `file`, `spread` | each fails: both calls succeed | 6 runs of all three PASS, replicas identical (6.4 to 7.4 s in the 3 timed) |
| held `late`, `intent` | both succeed | both succeed (open) |
| K184 held create cases | | 3 runs of 4 cases PASS |
| mutants (fix tree, one change each) | | no live-entry refusal: `root` fails; version guard at PREPARE: `file` fails; no apply layout check: `spread` and the unit case fail |
| daemon-less tests reading the touched files (257, with `test_k150_reader_guard` and `test_txn_stack_frames`) | | all rc 0, no NOTRUN |
| daemon tests: K136, K138, K154 `cross rmdir` and `prepared rmdir`, K161, dir-ops-busy, K48 readdir, W130 | | all rc 0 |
| `test_sim`, `test_namespace_session` | | OK |

Load, fixed tree, one run each:

| load | calls ok | `EEXIST` | other errors | names won twice | notes |
|---|---|---|---|---|---|
| split load, `O_CREAT\|O_EXCL`, distinct names | 6,400 | 0 | 0 | 0 | 40 directories of 160 names, 8 writers on 2 mounts |
| split load, `O_CREAT\|O_EXCL`, shared names | 6,400 | 6,400 | 0 | 0 | |
| split load, `mkdir`, distinct names | 6,400 | 0 | 0 | 0 | parent `st_nlink` right in all 40; server logged refusals of log entries |
| split load, `mkdir`, shared names | 6,400 | 6,400 | 0 | 0 | as above; refusals at the log apply, the capture and the PREPARE |
| 600 shared names, mount root, product threshold | 600 | 600 | 0 | 0 | link count right |
| 600 shared names, nested directory, product threshold | 600 | 600 | 0 | 0 | link count right |

In the `mkdir` split loads the leaders' rate-limited refusal lines were: shared names 35 at the log entry, 1 at the
capture, 3 at PREPARE; distinct names 25 at the log entry. Every refused call ended in success or `EEXIST`. One run per
load says nothing about rates.

Two mistakes in the new test, corrected in `015d404fd`, then both open cases rerun on both trees (row above): the first
`intent` run hung because the test released the server's hold the wrong way (stopped by process id, mounts lazily
unmounted); the first unfixed `late` run asked for a name that cluster's placement could not give.

### Reproduce

On a private Linux host with FUSE and unprivileged user namespaces, ports 18800 to 18899 free:

```
R=$HOME/efs-k189; mkdir -p $R
git archive --prefix=src/hooks/ 5472c9761 | ssh HOST "tar -x -C $R"
git archive --prefix=src/fix/ 015d404fd | ssh HOST "tar -x -C $R"
# on HOST; each series is one command, every run in it capped under 300 s
for s in build unit held mutants load sliced long; do bash $R/src/fix/scripts/evidence/k189/intel2.sh $R $s; done
# the open cases on both trees need the newer test file in the unfixed tree
cp $R/src/fix/tests/test_k189_mkdir_exclusive.py $R/src/hooks/tests/
bash $R/src/fix/scripts/evidence/k189/intel2.sh $R open
rm -rf $R
```

Script: [intel2.sh](../../../scripts/evidence/k189/intel2.sh), with K184's `run.py`, `split_stress.py` (`K184_OP=mkdir`),
`mkdir_race.py` and `sliced.sh`. One held case alone, from a built tree:
`python3 tests/test_k189_mkdir_exclusive.py root`.

Captures: `/Users/mike/efs-artifacts/k189-20261128/` (series logs, daemon and mount logs, preflight and cleanup),
`SHA256SUMS` sha256 `e7886557709dd86fa9e5c53a7e3600fb9001d15bbccd1abde478ce86d9074189`. intel2 was left with no process,
mount, screen or listener of these runs, and the run directory removed.

## Stack frames under gcc 11 (gate failure, then fix `aa898fa88`)

The gate on devel `02af2b463` + `2974bd6fa` failed 1 of 896 commands on node9900 and fstor007 (gcc 11.5, reported by
the gate's session): [`test_txn_stack_frames.py`](../../../tests/test_txn_stack_frames.py), `server_raft_host_mkdir`
32,800 bytes (limit 25,600) and `server_raft_host_rmdir` 89,552 (limit 81,920), both about 9 KB over the devel values
in the test's table. The branch's own buffers are 69 bytes. Inferred, not seen: gcc 11 inlined a helper that holds a
PREPARE-sized buffer into both functions.

Fix: `host_prep`, `host_prep_async`, `host_prep_raw` and `host_prep_value` are `noinline`, and the new name's PREPARE
payload moved out of `mkdir` into `host_prep_dentry_value`. Same calls and bytes sent.

| frame, bytes (gcc 14.3.1, intel2, `-fstack-usage`, Makefile flags) | devel `02af2b463` | `2974bd6fa` | `aa898fa88` |
|---|---|---|---|
| `server_raft_host_mkdir` | 23,816 | 23,912 | 23,816 |
| `server_raft_host_rmdir` | 80,720 | 80,720 | 80,720 |
| `host_hashed_create_txn` | 21,872 | 21,872 | 4,592 |
| `server_raft_host_rename_at` | 122,584 | 122,584 | 107,096 |
| `host_unlink_txn` | 23,000 | 23,000 | 6,808 |

No frame over 4,096 bytes is larger than on devel. **gcc 11 NOTRUN here** (intel2 has gcc 14 and 15): the gate's session
runs the test on node9900 first. On `aa898fa88` (intel2): the frame test, `test_meta_apply`, K189 held `root`, `file`,
`spread`, K184 held cases, 269 daemon-less tests reading the touched files, `mkdir_alloc_claim_gate.py` and the 8 daemon
tests of the long series above all rc 0. `test_b6_unavailable.py` was started with no mode, hit the 250 s cap and was not
rerun (its gate commands run one mode each; it reads no server source). Load series and full gate NOTRUN.

The `version-guard` mutant of the run script still named the replaced call; `85f7a52cc` repoints it, and on that commit
all three mutants are killed again (`root`, `file`, `spread` each give two successes; the unit case fails without the
apply check). Captures: `mutants/SHA256SUMS` in the directory below, sha256
`f83d8fa82e4ac43dd2fe7f3251909a8a393ed8b489aec63618755d27d3e284b3`.

Reproduce, from a built tree on Linux: `python3 tests/test_txn_stack_frames.py --print` in each commit's tree, then
`bash scripts/evidence/k189/intel2.sh $R long` and `bash scripts/evidence/k184/sliced.sh $R/src/fix`. Captures:
`/Users/mike/efs-artifacts/k189-frames-20261127/`, `SHA256SUMS` sha256
`ceef2d4a690c7ad26da0963918bb0bbb1fc81093615562079c1ff60ab2c53ad3`. intel2 left with no process or mount of these runs,
the run directory removed, 0 kernel I/O error lines.

## Limits

- Full gate NOTRUN; TSan and ASan NOTRUN; `make test` not run as a whole.
- On the Mac `libefs.a` does not build (`log_ts.c` uses `fopencookie`), so `test_meta_apply` and the tests that link it
  ran on intel2 only.
- `late`, `intent`, `link()` and the missing `EEXIST` receipt are open.
- Not tried: failover or restart during a held `mkdir`; RDMA; the product spread threshold under a spreading load.
