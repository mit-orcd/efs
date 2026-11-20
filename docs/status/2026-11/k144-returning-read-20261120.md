# K144: returning member read, reproduction attempt (Nov 20)

**Not reproduced; no fix.** 0 of 30 runs at 3 members on two source commits and 12 of 12 at 5 and 12 of 12 at 3 members with the diagnostic added: 0 of 54. No product change, test or mutant, because a fix without a reproducer would be invented.
Item: K144 is owned by the coordinator; this page is the evidence for it.

## Purpose

Reproduce the wrong-bytes read from a probe mount on a just-restarted member ([E3 page](e3-catchup-20261119.md)), find the read path that answered, fix it fail-closed.

## Environment

fstor007 (96 CPUs, shared; load average 27 to 47 during the runs, the runs themselves were part of it), loopback, TCP, buffered I/O as the harness sets. libfuse from `$HOME/orcd/scratch/efs/orcd-test/deps/libfuse` through `EFS_FUSE_PREFIX`. Build id `unknown`, `EFS_FAULTS` test daemon `tests/faults/efsd`.

| Tree | Source | Test file |
|---|---|---|
| base | `02c3c2f02` (this branch, devel with wave 105: K127, K143) | HEAD `tests/test_e3_catchup.py` |
| old | `984751cf3` (the commit of the first failures) | the same HEAD test file copied in (the test is not in that commit) |

## Commands

`rep.sh` (kept at `~/efs-artifacts/k144-20261120/rep.sh` on fstor007, `SHA256SUMS` beside it): three workers in one `screen`, each running `python3 tests/test_e3_catchup.py 3` five times in sequence, a private `TMPDIR` per worker. Trees deleted with `edelete` afterwards; raw logs stay in `~/efs-artifacts/k144-20261120/{base,old}/`.

## Results

| Tree | Members | Runs | rc 0 | Wrong reads |
|---|---|---|---|---|
| base `02c3c2f02` | 3 | 15 | 15 | 0 |
| old `984751cf3` | 3 | 15 | 15 | 0 |

| b5, HEAD + diagnostic probe | 5 | 12 | 12 | 0 |
| b3, HEAD + diagnostic probe | 3 | 12 | 12 | 0 |

The host was quiet at the start (load 2.7) but the three parallel workers themselves drove it to 20 to 48. The probe now records, on a wrong read, the member's applied/commit per group, the leaders' commit and a second read of the file (`tests/test_e3_catchup.py`), so the next failure names its cause. Together with the 12 later passing runs on the E3 page: 0 of 42 since the 3 failures in the first 9. The first batch's failures (3 and 5 members) were never reproduced. Runs at 4 and 5 members were not repeated here.

## What the evidence says

- The old commit does not fail either, so the K127/K143 changes between the two (`raft.c`, `raft_host.c`, `client/efs_fuse/open.c`, `append.c`) are not shown to have cured anything; nothing differs in outcome.
- The kept logs of the failed runs (`~/efs-artifacts/e3c-20261119/mismatch-dirs/`) have no snapshot or resync line on the returning member, no read-proof timeout and no error. In the 3-member failure the returning member had applied 1665 (group 2) and 2089 (group 0) against a commit near 13594 when the probe read; it logged `apply-sleep` lines, and the probe mount lived 0.76 s. They do not name a file offset or length: the batch-1 probe did not record them.
- Those failures all happened in round 1, within about 9 to 12 s of cluster formation, with the first few acknowledged files.

## Code reading (not a proof)

- A mount on a follower reads metadata through `host_read_index_admitted` (`src/server/read_proof.c`): a non-leader asks the leader for its ReadIndex and then waits until its own published applied index reaches it (`read_proof_host_wait_applied` to `host_wait_applied_mode`, `raft_host.c:5255`), returning BUSY on timeout. The gate `read_proof_host_gate` (`raft_host.c:5336`) only refuses an incompatible or import-dirty group; it is a halted-replica guard, not a catch-up gate, and it does not need to be one: the applied wait is the catch-up gate.
- One path that returns OK without waiting: `host_wait_applied_mode` returns `EFS_OK` when the published view has no local replica (`!v.has`). `host_read_index_admitted` returns NOT_PRIMARY on `!v.has` before it gets there, so I could not construct a read that reaches it with a hosted group. Not tested.
- Chunk data (read after the metadata gate): `EFS_MSG_GET_CHUNK` (`src/server/handler.c:485`) serves a fragment from the local store by identity (export, ino, chunk index, fragment index, **chunk generation**); `efs_store_get` verifies the record identity and the payload hash and answers INTEGRITY or NOT_FOUND otherwise. It takes no ReadIndex and needs none: which generation to ask for comes from the gated metadata read (`server_raft_host_getchunks` calls `host_read_index` at `raft_host.c` about 26800; getattr, lookup, readdir and the pack-object reads call it too, checked by reading the entry points). A fragment of another generation or content cannot be served as OK. Packed objects (`pack_object_serve`, `pack_state`) take ReadIndex; the packer's min age is 60 s so the test's files are never packed. So by reading, no read reaches the data without the gate that picks the generation; a stale local fragment with the right generation and hash is the only way left, and I found no way to make one.
- The probe compared whole files, so the mismatch may as well be chunk data (a replica that lacks a chunk) as metadata. This session did not read the data path, and the logs do not say which.

So I have neither a reproduction nor a code path that serves stale metadata; I do not claim the finding is a test artifact either.

## Not verified

- 4 and 5 members, SIGKILL rounds repeated, a quieter or a busier host, and the exact load of batch 1 (it was lower than here).
- The chunk-data read path of a returning member.
- That the first 3 failures were not a mount or harness fault of that batch (the test file of batch 1 differs from HEAD only in the mismatch detail and the no-group wait).

## Remaining

K144 stays OPEN. To make it reproducible: keep the failing trees (the harness already does) and run the diagnostic test in a loop at 3 and 5 members on a loaded host, then read the first failure's `got_zero` and length before touching code.
