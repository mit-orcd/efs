# TCP dry runs of the candidate run plan on devel (Task V2, Nov 22)

**Verdict: FAIL for all four runs (CT3, CT6, CT9, OT); NOTRUN for the plan itself.** Every failed gate except `topology`, `soak` and `ao-readdir-posix` passed on a rerun alone. No candidate is frozen, so no K row changes status because of this page.

- **Purpose and gate:** find harness problems and new defects early in the TCP runs of the [candidate run plan](candidate-run-plan-20261121.md) (runs CT3, CT6, CT9, OT), per [D48](../decisions.md). No RDMA run (no HCA is used) and no `ior`.
- **Tested source:** devel `65cc5b54f10ae423391571d3703ebe5f83059b4c` (wave 111 plus the soak harness), built from `git archive` on node9900 (gcc 11.5.0): `make -j24 all efsd`, a second tree with `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt` (`FAULTS`), and `make tests/faults/efsd` in the first tree. The first build had `EFS_GIT_ID` only; the reruns used a build forced with `make -B` and `EFS_GIT_DESCRIBE=v2-dry-<sha>`.
- **Environment:** node9900, 192 CPUs, RHEL 9, Python 3.9.25, TCP loopback, direct fragment I/O, libfuse from `/data1/efs/deps/libfuse` (read only), private ports from the matrix (18740 and the topology windows, 19500 to 19700 for OT), work under `/tmp/efs-v2-tcp` (local disk). The host is shared: other sessions ran merge gates and TSan lanes during all runs (load below).
- **Raw logs (outside Git):** `~/efs-artifacts/v2-tcp-dry-20261122/` on node9900 (user erbmi1): `ct3`, `ct6`, `ct9`, `ot`, `rerun`, `rerun2` to `rerun5`, `timing.tsv`, `SHA256SUMS` (2285 files; sha256 of `SHA256SUMS`: `17dcfc8d1c44b891b50c50fbe72c6013a8c1c7d367e4cf2f65f593cf70d26329`). The `/tmp` trees were deleted.

## Runs

Load average is the 1, 5 and 15 minute figures of `/proc/loadavg` at the start and the end of the run.

| Run | Command (plan table) | Verdict | Wall time | Plan estimate | Load at start / end |
| --- | --- | --- | ---: | ---: | --- |
| CT3 | `qualify.py run --topology loopback-3` | FAIL: `identity` NOTRUN, `topology` NOTRUN, `soak` FAIL, `ao-readdir` FAIL, `d5-expiry` FAIL; 20 other gates PASS | 54.1 min | 26 min | 6.0 / 32.6 |
| CT6 | `--topology loopback-6` | FAIL: `identity` NOTRUN, `topology` NOTRUN, `d4-progress` FAIL; 14 other gates PASS | 54.8 min | 60 min | 32.6 / 12.4 |
| CT9 | `--topology loopback-9` | FAIL: same as CT6 | 55.3 min | 90 min | 12.4 / 23.9 |
| OT | `own_runs.sh SRC FAULTS DIR tcp` | FAIL: `sigkill-8k` 0 of 2, `ao-readdir-posix` 0 of 1; every other line rc 0 (78 of 81 repetitions) | 69.0 min | 65 min | 23.9 / 8.3 |

Reruns, each alone, after the fixes below (load average at start 1.1 to 7):

| Rerun | Result | Wall time |
| --- | --- | ---: |
| CT3 `ao-readdir`, `d5-expiry` (with `tests/faults/efsd` built) | PASS, PASS | 2.7 min for four gates |
| `identity` (build with `EFS_GIT_DESCRIBE`, `make -B`) | PASS | 7 s |
| CT6 `d4-progress` | PASS | 23.7 min |
| CT9 `d4-progress` | PASS | 24.1 min |
| settled `sigkill-8k` x3, `combined-2k` x3 (`k110-settled-tcp.cmds`) | 6 of 6 PASS | 9 min |
| `soak` (three tries, load 2.5 to 8 each) | NOTRUN each time: "quiet host required", another session's `efsd` was running | seconds |
| `ao-readdir-posix` x9 | 2 of 9 PASS (see F5) | 0.3 to 0.5 min each |

**Correction to the plan's time figure.** The four TCP runs took 233 minutes together (3.9 hours); the plan said 241 minutes, but the split was different: CT3 took twice the estimate (26 to 54 min), CT6 and CT9 took about 55 minutes each (estimates 60 and 90). The time does not grow with the member count. About 35 of the 55 minutes are the `d4-progress` gate (600 s of load, then up to 900 s of drain) at 6 and 9 members, and 25 minutes at 3 members; `d3-efs-load` is 9 minutes at every size. So CT6 and CT9 are about 55 minutes, not 60 and 90, and the plan's "node9900 TCP about 14 hours" cannot be corrected from these four runs alone (the other TCP rows, SCt, SIt, E3, DC, were not run here). With reruns, the node9900 time spent here was about 5.5 hours.

## Failures

### F1. `identity` NOTRUN, "binaries carry no git identity": harness (plan build recipe)
The plan builds with `EFS_GIT_ID` only. The `identity` gate wants `EFS_GIT_DESCRIBE` and the branch as well, and `make` does not rebuild when only those variables change (only `EFS_GIT_ID` triggers the stamp), so a rebuild needs `make -B`. After `EFS_GIT_ID=<sha> EFS_GIT_DESCRIBE=<tag> EFS_GIT_BRANCH=devel make -B all efsd tests/faults/efsd` the gate passed. Fix for the plan: use that recipe for `SRC`. Not changed in code here (the Makefile stamp is product build code).

### F2. `soak` and `ao-readdir` FAIL in CT3: harness (plan build recipe)
`soak.py: error: build all and tests/faults/efsd first`; `ao-readdir` raised `FileNotFoundError: .../tests/faults/efsd`. The plan's build line does not build `tests/faults/efsd`. After `make tests/faults/efsd`, `ao-readdir` passed. Fix for the plan: add `tests/faults/efsd` to the build line.

### F3. `soak` NOTRUN in every try: environment
The soak gate requires a quiet host and refuses while any unrelated `efsd` runs; other sessions' merge and TSan gates ran on node9900 for the whole session (`/tmp/efs-merge113-tmp`, `/tmp/efs-y3f-tmp`, `/tmp/efs-x5-rb`). The 15-minute soak rehearsal of CT3 was therefore not exercised. Needs a quiet window; not a defect.

### F4. `topology` NOTRUN in CT3, CT6, CT9: known, finding 1 of the plan
"not distinct failure domains (A4)". Unchanged; needs the coordinator's decision on A4.

### F5. POSIX core fails in the `ao` and `d5-expiry` mounts: K146 family, plus two candidate new defects
The `posix-core` gate (218 of 218 in CT3, CT6 and CT9) passes, but the same suite run inside the `ao-readdir --posix` mount and the `d5-expiry` mount fails:

| Case | Failures | Message |
| --- | --- | --- |
| `flock_second_fd_exclusive` | 7 of 9 `ao-readdir-posix` runs, 1 of 2 `d5-expiry` runs, OT run 1 | `BlockingIOError: [Errno 11]` (the first `LOCK_EX|LOCK_NB` has no holder) |
| `flock_two_proc_exclusive` | 2 of 9 | same |
| `flock_unlock_on_close` | 2 of 9 | `LOCK_EX after other fd close: [Errno 11]` |
| `link_of_symlink` | 1 of 9 | `link() of a symlink followed the target` |
| 9 cases (create, rename, append, `dir_many_files`) | 1 of 9 | `OSError: [Errno 5] Input/output error` |

Reproducer: `python3 scripts/evidence/ao/qualify_ao_readdir.py --work W --output O --transport tcp --posix` (3 members, one mount; `S`, `F`, `T`, `EFS_TRANSPORT=tcp` as `run_cmds.sh` exports them); the POSIX log is `O/posix.log`. The logs are `rerun4/o1` to `o3` and `rerun5/o4` to `o9`.

Classification:
- **Flock cases: [K146](../k/K146.md).** Same signature: `LOCK_EX` returns EAGAIN with no holder, the K146 text names `flock_unlock_on_close` (here 2 of 9) and notes the same suite passes under the `qualify` `posix-core` mounts, as here. K146 is VERIFY and says "one failure reopens it". It reproduces in 7 of 9 runs in this mount configuration; the candidate-run owner should treat K146 as reopened. `flock_second_fd_exclusive` and `flock_two_proc_exclusive` are cases the K146 text does not name. K120 and Z3's flock path are the owner area.
- **New product defect candidate N1, `link_of_symlink`:** "link() of a symlink followed the target under the 3-member ao mount (POSIX core `link_of_symlink`)". 1 of 9 runs (`rerun4/o2`), 0 of the 3 `posix-core` runs and 0 in `d5-expiry`; 3 members, one mount. Single sighting; the Y1 session owns symlink checks, so it may be theirs.
- **New product defect candidate N2, EIO storm:** "POSIX core on one mount gets EIO on create, rename and append (9 of 218 cases) under the ao mount". 1 of 9 runs (`rerun5/o5`, `posix.log`), 3 members. The mount log shows `dcache-pressure ... failed=body` lines (three in that run, but one to three in every run, so they do not discriminate). Single sighting.

A first `ao-readdir-posix` rerun with the work directory on the NFS home failed with "storage: incompatible, busy or corrupt root" (my mistake: stores must be on local disk); it is not counted.

### F6. `d4-progress` FAIL in CT6 and CT9: K151
"backlogs not drained within 900 s after the load". In CT6 the pack backlog reached 0 at 1053 s, packer lag max 423 s; in CT9 at 1374 s (the window ends at 1500 s); the `.efs` index showed `pending: 256` throughout. Same gate on the same host passed alone at 3 members (drain 57 s, CT3), at 6 members (rerun, load 7) and at 9 members (rerun, load 8). The signature is [K151](../k/K151.md), the packer running behind under the D4 load; K151 says it moves to blocking when a gate fails on it. It failed at load 24 to 33 and passed at load 7 to 10, so the host load matters; it has not been shown at a quiet host.

### F7. `sigkill-8k` FAIL in OT: harness (plan batch), fixed here
`integrity: PASS`, `availability: false`, `final_fsync_zero: false`, 2 of 2 runs. The batch used `tcp-h01.cmds`, which holds the unsettled kill recipe; the K110 fix needs `--settle-before-fsync --post-fsync` (`scripts/evidence/task-gh/k110-settled-tcp.cmds`). With that recipe `sigkill-8k` 3 of 3 and `combined-2k` 3 of 3 PASS. `own_runs.sh` now runs `tcp-h01-live.cmds` (the first three lines of `tcp-h01.cmds`) and `k110-settled-tcp`. The RDMA list already kept the kill lines in a separate file.

## Changes on this branch
- `scripts/evidence/x6/own_runs.sh`, `scripts/evidence/x6/tcp-h01-live.cmds`: the settled K110 kill recipe (F7).
- Checks: `make docs-check` passes; `python3 tests/test_qualify_driver.py` passes on node9900 (it reads `/proc`).

## Limitations and remaining gates
- `soak`, `topology` and the whole RDMA side were not exercised. The CT3 rehearsal of `soak` has no result.
- `ao-readdir-posix` still fails in 7 of 9 runs; its verdict stays FAIL until K146 is understood.
- No gate was weakened; reruns were made one gate at a time on the same tree.

## Reproduction
1. Build: `EFS_GIT_ID=<sha> EFS_GIT_DESCRIBE=<tag> EFS_GIT_BRANCH=devel make -B -j24 all efsd tests/faults/efsd` in `SRC`; `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt` in `FAULTS`.
2. Run, one screen each (`SCREENDIR=$HOME/.screen`), the commands of the plan table: CT3, CT6, CT9 (`--gates` to rerun one), then `scripts/evidence/x6/own_runs.sh SRC FAULTS DIR/ot tcp`. Write `date +%s` and `/proc/loadavg` around each.
3. Keep `--work` and `$T` on local disk, never an NFS home.
4. Clean up: `~/bin/edelete --force --delete <work trees>`; check `/proc/mounts` and `pgrep` for leftovers.
