# K296: naming the session that holds a file's cache rights (Dec 10)

Purpose: [K296](../k/K296.md), a follow-up of [D103](../decisions.md) (limit P25). Verdict: PASS at VERIFY.

## What was missing

Under P25, `stat()`, `open()` and `unlink()` of a file held by a killed mount return -1 `EIO` after 30 s until the operator runs `efs-mgmt raft-session fence UUID`. Nothing on the cluster printed that uuid. Checked on devel `cf95f0f32` with `scripts/evidence/k294/watch.py 0` (both killed writers):

- The waiting mount's log (with `EFS_DCACHE_TRACE=1`) has phases and inode numbers, no uuid of another session.
- Member logs show only an 8-digit prefix on an incidental `opid-receipt: replay` line.
- `raft-append-holders` lists append rows only (`holders=0` in the new test). No other `efs-mgmt` command reads the rights row (by reading `src/mgmt/efs_mgmt.c`).

## What was added

`efs-mgmt raft-rights-holder NODE:PORT INO`, read-only: a leader ReadIndex, then the stored rights row. It proposes nothing. New request tag `EFS_MD_REQ_RIGHTS_HOLDER` (115). Output:

```
raft-rights-holder rc=0 ino=4097 phase=pausing
owner uuid=f3b1b42e98fa196f30adf1af121cc5c0 epoch=1 fenced=0
barrier uuid=e7d5ae6ac7c684522123803c5e841c23 epoch=1 fenced=0
```

`owner` is the session to fence; `barrier` is the one waiting. Runbook: [failure routes](../../how-it-works/failure-routes.md#raft-rights-holder).

The runbook gets the inode number from `efs-mgmt raft-lookup-path`, which the [surface page](../../using/alpha-1.0-surface.md) lists as a debug command (out). A mount cannot give it: `ls -1i` of the directory on another mount, first run after the kill, did not return within 20 s. `raft-lookup-path` does not follow the leader (a follower answers `status=7`).

For the coordinator to rule: the new command is entered as *in* on the surface page, and `raft-lookup-path` is used by a supported runbook while still *out*.

## Test

`tests/test_k296_rights_holder.py` (candidate group K296; not in `make test`, its budget is full): mount A writes with the file open; the query asked of each of 3 members names A; A is killed; `raft-lookup-path` gives the inode number; while B's `stat()` waits, the query names A as owner and B as barrier (`phase=pausing`); the `stat()` returns `EIO` and the query reads the same; fencing the owner it printed lets B's `stat()` answer, and the row then reads `owner none`.

| Tree | Result |
|---|---|
| devel `cf95f0f32` plus the test | FAIL: `Unknown command: raft-rights-holder` |
| `22b8832c5` plus the test | PASS |

`make -i -j8 test` on amd, `22b8832c5` against `cf95f0f32`: the same four `Error 1` lines on both (`Makefile:675` test_build_libfuse, which fails on both under this build; `:874` test_k33_setup; `:925` test_tmpdir_hygiene; `:953` test_qualify_driver). Twenty tests that slice or read the changed files, run on both trees: all pass except `test_k114_read_sites.py` (`IndexError`), on both. `make docs-check`, `test_env_inventory.py`, `test_candidate_run.py --check-plan` and `test_make_test_recipe.py` pass on the Mac.

Environment: amd, 3 loopback members, TCP, buffered I/O, system fuse3 3.18.2, stores under `/data1/efs/runs/k296-s1` (deleted). Binaries (sha256 prefixes): efsd `157de3297c391c9d`, efs-mgmt `ee754811976c9432`, efs-fuse `3da50d695f60254f`.

Reproduce (FUSE host; `<run>` is a run directory on the data volume, removed afterwards):

```
make EFS_FUSE_PREFIX= -j16 all tests/faults/efsd
EFS_STORE_ROOT=/data1/efs/runs/<run> python3 tests/test_k296_rights_holder.py
```

## Not done

- The waiting mount still logs no holder uuid (it would need a wire change).
- No liveness field: the server keeps no per-session activity time, as for appends (K155).
- The owner and the barrier are two reads with no check that the row did not change between them.
- Not run: RDMA, more than 3 members, a leader change during the query, the K296 candidate row exactly as written (it builds with `EFS_FAULTS=1`).
