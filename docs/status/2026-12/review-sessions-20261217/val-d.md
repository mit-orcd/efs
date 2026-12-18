# Validation D: CREATE EBUSY becomes EIO (K372), val-d head

Read-and-test sub-session of the coordinator (local_f78da5ba-b5e9-4c85-9bfa-66d14d829502). Facts only. Nothing pushed, no `codex/*` branch changed. Rows: K372 and K406. The user has ruled EIO (D144).

## Head and picks

- Branch `claude/val-d` (worktree `/private/tmp/claude-501/s/709030231254/scratchpad/val-d`), head **`ac2684f7f94b`**.
- Base: devel `46f4a5f09` (`46f4a5f09825` in host paths).
- Pick 1: `10442669c` as **`ffdfb103f`**. Hunks dropped: `scripts/evidence/k372/retained.py` (file exists only on `codex/astra-alpha-integration`, created by `b4b8198a8`). Note added to the commit message.
- Pick 2: `50aeb4d69` as **`ac2684f7f`** (`ac2684f7f94b`). Same dropped hunk. Note added.
- Diff vs devel: `src/client/efs_fuse/namespace.c`, `src/client/inode_rpc.c`, `tests/test_create_credentials.py`, `tests/test_create_request.py`.
- Not picked: anything from `4cac73b32` (K389 fixture) is not needed by the src or unit-test hunks.

## Mac checks (on `claude/val-d`)

| Check | Result |
|---|---|
| `scripts/gen_settings.py --check` | PASS, rc 0 |
| `tests/test_sanitizer_run.py` | rc 0 |
| `tests/test_env_inventory.py` | rc 0 |
| `tests/test_make_test_recipe.py` | rc 0 |
| `tests/test_create_credentials.py` | rc 0 |
| `tests/test_create_request.py` | rc 0 |
| `tests/test_create_admission_wait.py`, `tests/test_fuse_open_reply.py`, `tests/test_pending_create_cleanup.py` | rc 0 each (devel also rc 0) |

Red-before facts (devel with the test but without the source hunk): `test_create_credentials` fails at `test.c:420`; `test_create_request` fails at `t.c:488`. On the Codex history, the parent trees fail the same way (`3ab631124`, `4cac73b32`).

## Linux gate (fcstor005, tracker hold `val-d-haiku`, released)

- Build: `make libfuse` and `make -j16` rc 0 for both trees.
- `make -i test`:

| Tree | PASS | expected-FAIL lines | `(ignored)` lines | rc |
|---|---|---|---|---|
| val-d `ac2684f7f94b` | 1137 | 34 | 0 | 0 |
| devel `46f4a5f09825` | 1137 | 34 | 0 | 0 |

PASS/FAIL line diff between the two: only timing numbers (`1516` vs `1553` threaded takes) and RDMA qpn numbers. No difference in verdicts.

- `tsan-check` on val-d: **VERDICT: FAIL (133 run, 1 failed)**. The failing entry is `tsan_tsd_destructor`: `tests/test_tsan_tsd_destructor.py` exits 3, which its own message reports as `NOTRUN: this toolchain does not show the case (no report without the suppression, rc=0)`. Under the brief, NOTRUN is not a pass. The test builds a standalone C program and is byte-identical on devel and val-d (no diff in `tests/test_tsan_tsd_destructor.py`, `tests/tsan_tsd_destructor.c`, `tests/tsan.supp`). I could not rerun it on devel: the devel tree was no longer on fcstor005 when I went to run it. No tsan report was produced for `namespace.c` or `inode_rpc.c`.
- `asan-check`: not run here (train 2 runs asan and tsan on the train head).

## mknod line

`mknod()` keeps EBUSY because `ll_run.c:777` calls `efs_fuse_create_at(parent, name, mode, NULL, …)` with `fi = NULL`, and the EIO conversion is guarded by `fi &&` at `src/client/efs_fuse/namespace.c:149` (and `:125` for the slot path).

## How to repeat

On a Mac with the repo at devel:

```bash
git worktree add -b claude/val-d /tmp/val-d devel
cd /tmp/val-d
git cherry-pick -n 10442669c; git rm -f scripts/evidence/k372/retained.py
git commit -F msg1.txt        # original message + "[val-d: retained.py hunks dropped ...]"
git cherry-pick -n 50aeb4d69; git rm -f scripts/evidence/k372/retained.py
git commit -F msg2.txt
python3 -B scripts/gen_settings.py --check
python3 -B tests/test_create_credentials.py
python3 -B tests/test_create_request.py
```

On a Linux host (through the tracker; fcstor005 used):

```bash
git archive ac2684f7f94b | tar -C ~/efs/src/ac2684f7f94b -x   # and devel 46f4a5f09 likewise
cd ~/efs/src/ac2684f7f94b && make libfuse && make -j16
EFS_STORE_ROOT=/data1/05/<run>/<commit> TMPDIR=/tmp/efs/runs/<run>/<commit>/tmp make -i test
EFS_STORE_ROOT=/data1/05/<run>/tsan TMPDIR=/tmp/efs/runs/<run>/tsan/tmp make tsan-check
```

Compare the `(ignored)` lines of both logs. Clean up stores and run directories by exact name.

## Remaining on fcstor005

Logs `/tmp/efs/logs/val-d-gate/ac2684f7f94b-make-test.log`, `46f4a5f09825-make-test.log` and `ac2684f7f94b-tsan.log` were removed on request. Build/libfuse logs, `*-ignored.txt` and two comparison files (`d.s`, `v.s`) remain in the same directory.
