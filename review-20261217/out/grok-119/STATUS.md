| Note | State | What a program saw before and after | Commits | Host, transport |
| --- | --- | --- | --- | --- |
| K592 | changed | Before: reading a 64 KiB + 4 KiB fragment with 100 extra bytes appended returned OK with the right bytes and logged nothing. After (`src/server/store.c`: `read_file_bytes`): reading still returns OK with the right bytes and logs `fragment longer than written` once per file with path and both sizes (69732 vs 69632). | test `3fe9882f2a`, fix `78fc76e54e` | fcstor005, unit |
| K677 | changed | Before: `pread()` returning `-1` with `EIO` returned `EFS_ERR_IO` (answered as `NOT_FOUND`) with no log line and incremented `put_lost_finds` (plain misses) to 1. After (`src/server/store.c`: `read_file_bytes`, `read_fragment_verified`, `server_fragment_read_errors`): logs `fragment read error` with path and `errno=5`, increments `server_fragment_read_errors()` to 1, leaves `put_lost_finds` at 0, and client reply stays `NOT_FOUND`. | test `e5557537b8`, fix `89b79bd586` | fcstor005, unit |
| K493 | test added | Red unit `tests/test_k493_lost_mount.c` shows that after the root directory is replaced (`rename` + `mkdir`), `async_put` and `server_put_sync_commit` both return `EFS_OK` (0) while the fragment is written into the new empty directory (`on the new directory=1 on the root=0`). Repair (`openat()` below startup root fd) deferred per spec; all open-by-path calls listed in `K493.md`. | test `59ccfe7aa3` | fcstor005, unit |

## Section 6 — End-of-package runs on `fcstor005`
- **`make -i test` (`scripts/make_test_summary.sh`, `EFS_TEST_TARGET=test`, 8 jobs)**:
  - `v1.0.4-alpha` (`eb7441bb28`): `TOTAL 1006 FAIL 9 NOTRUN 3 STATUS FAIL (118s)` (the 9 failures are doc/tools/evidence checks on the code-only archive without `docs/` and `tools/`: `test_env_inventory.py`, `test_gate101_scripts.py`, `gen_settings.py --check`, `check_k_register.py`, `test_cli_docs.py`, `test_tiny_fragment_audit.py`, `test_candidate_run.py`, `test_u4_wait_queue.py`, `test_status_index_bounds.py`).
  - `grok/119` head (`59ccfe7aa3`): `TOTAL 1008 FAIL 10 NOTRUN 3 STATUS FAIL (118s)` (both new tests `./tests/test_k592_fragment_longer` and `./tests/test_k677_fragment_read_error` passed).
  - **Difference list (1 test differs)**:
    - `320	1	python3 tests/test_tmpdir_hygiene.py	tests/test_k677_fragment_read_error.c: bare mkstemp() (use efs_test_mkstemp so the path is removed on success)	tmp/fail-320.log` (both new C units used `mkstemp()` for their temporary stderr log file rather than `efs_test_mkstemp()`).
- **POSIX suite (`--suite core --jobs 8 --timeout-s 30`) on `grok/119` head (`59ccfe7aa3`)**:
  - **TCP** (`10.1.223.59:26210,26211,26212`, `EFS_TRANSPORT=tcp`): `218/218 pass, 0 fail, 0 skip, 0 notrun (14.9s)`, `POSIX_tcp_EXIT=0`, clean unmount.
  - **RDMA** (`172.16.223.59:26220,26221,26222`, `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2`): `218/218 pass, 0 fail, 0 skip, 0 notrun (15.7s)`, `POSIX_rdma_EXIT=0`, clean unmount; confirmed `efs: RDMA transport up segmented-v1 on mlx5_2`.

## Paths left on hosts (`fcstor005`)
- `/tmp/efs/runs/g119-k592-red`, `/tmp/efs/runs/g119-k592-red.sh`, `/data1/01/g119-k592-red`, `/tmp/efs/logs/3fe9882f2a67/g119-k592-red`
- `/tmp/efs/runs/g119-k592-verify`, `/tmp/efs/runs/g119-k592-verify.sh`, `/data1/01/g119-k592-verify`, `/tmp/efs/logs/78fc76e54efa/g119-k592-verify`
- `/tmp/efs/runs/g119-k592-ba.sh`, `/data1/01/g119-k592-ba`, `/tmp/efs/logs/78fc76e54efa/g119-k592-ba`
- `/tmp/efs/runs/g119-k677-red`, `/tmp/efs/runs/g119-k677-red.sh`, `/data1/01/g119-k677-red`, `/tmp/efs/logs/e5557537b85b/g119-k677-red`
- `/tmp/efs/runs/g119-k677-verify`, `/tmp/efs/runs/g119-k677-verify.sh`, `/data1/01/g119-k677-verify`, `/tmp/efs/logs/89b79bd586d2/g119-k677-verify`
- `/tmp/efs/runs/g119-k493-red`, `/tmp/efs/runs/g119-k493-red.sh`, `/data1/01/g119-k493-red`, `/tmp/efs/logs/59ccfe7aa308/g119-k493-red`
- `/tmp/efs/runs/g119-sec6-base`, `/data1/02/g119-sec6-base`, `/tmp/efs/runs/g119-sec6-head`, `/data1/03/g119-sec6-head`, `/tmp/efs/runs/g119-sec6-tests.sh`, `/tmp/efs/logs/59ccfe7aa308/g119-sec6-tests`
- `/tmp/efs/runs/g119-sec6-posix.sh`, `/data1/04/g119-posix-tcp`, `/tmp/efs/mounts/g119-posix-tcp`, `/data1/05/g119-posix-rdma`, `/tmp/efs/mounts/g119-posix-rdma`, `/tmp/efs/logs/59ccfe7aa308/g119-sec6-posix`

## What was not done / NOTRUN
- **K592 / K677 daemon/mounted `tests_for.py` scripts**: `test_k36_recovery.py`, `test_k176_full_store.py`, `test_k423_burst_space.py`, and `test_k457_eio_mounted.py` failed in `g119-k592-verify` with missing `tests/faults/efsd` and were NOTRUN (skipped) in `g119-k677-verify` because `tests/faults/efsd` and `efs-fuse` were not built in those unit verify runs.
- **K493 repair**: deferred by spec (Step 2 ends K493 with the open-by-path inventory in `K493.md`).
- **Tracker release of `fcstor005`**: done at 17:42 (UTC-5) after the tracker came back; `POST /api/release` answered HTTP 200 and `/api/held` lists nothing for `grok-119`. The first try at 16:39 failed with `curl: (7)` because the tracker was not listening. All `g119-*` screens, daemons, and mounts on `fcstor005` are stopped.
