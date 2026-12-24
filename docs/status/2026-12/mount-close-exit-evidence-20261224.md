# Mounts that the test harness kills at unmount: who runs them and what the evidence shows (Dec 24 2026)

Reading only, for the 1.0.1 release gate (asked by the tech lead after the [K543](../decisions.md) case e unmount). Source: devel `5ae80a04032c`. No script was changed; `tests/k33_daemons.py` stays as it is until the cut.

## What `Mount.close()` does with the exit

`Mount.close()` (`tests/k33_daemons.py`) runs `fusermount3 -u`, waits `30 s × SLOW` (5 s when the unmount was busy) and then sends SIGKILL. It neither asserts nor prints `efs-fuse`'s exit code. It raises only when `fusermount3 -u` failed or the path is still mounted afterwards. A kill after a successful unmount is therefore silent. `SLOW` is 1 in a plain build, 5 with sanitizer flags, 10 under memcheck (`tests/sanitize_env.py`). In a plain build the 30 s equals the client's own no-progress bound at unmount (`drain_ms`, `src/client/efs_fuse/main.c`), which starts later, so the harness wins a tie.

`tests/test_xattr_replay_live.py` and `scripts/soak/probe_posix.py` are run by **no gate part**: the first is in the exclusion list of `tests/test_make_test_recipe.py` (manual), the second is named by no Makefile target, gate part, candidate group or qualify item.

## Which parts run mounts through `Mount.close()`

"Mount tests" counts the Python commands a part names that import `k33_daemons` and construct `Mount(`. "No returncode" counts those whose file never mentions `returncode`: a text proxy. A file that mentions it may still check only some of its mounts.

| Part | Command | Mount tests / no returncode | What is done with a mount's exit |
|---|---|---|---|
| p1 | `make test-all` (`test`, `test-long`, `test-slow`) | 3/2, 144/118, 11/9 | nothing, unless the test reads it |
| p1b | `scripts/run_fault_gate.py` (`test_fault_gate_list.py --list`) | 25/24 | same |
| p1c | the commands listed in `p1c.sh` | 2/1 | same |
| p2, p3 | `tests/sanitizer_check.sh asan`, `tsan` | 18/16 | same; the wait is 150 s with sanitizer flags, so no tie |
| p4, p5 | `scripts/qualify.py run` (the POSIX suites: `posix-core` and the others) | mounts are made by `scripts/client.sh`; 2/1 matrix tests also use `Mount` | `client.sh` mounts are not `Mount.close()`. Loopback teardown ignores `client.sh stop`'s result beyond a lazy unmount and prints nothing; `owned_teardown` records a failed stop |
| p6a, p6b | `scripts/evidence/x6/run_cmds.sh` with rows of `tcp-h15.cmds` | the cmds file names 1 mount test, no `returncode` | nothing; only the command's exit code is recorded |
| p6c | `test_k106_halt_fsync_live.py` and the K106 group | 1/1 | nothing |
| p6d | `tests/live/k109_stalled_member_unmount.py` | 1/0 | the file reads it |
| p6e | `scripts/evidence/k111/second_kill.py` | no `k33_daemons` | not `Mount.close()` |
| p7a | `p7_ab.py` rate and compact, `k503/compare.sh` | no mounts | - |
| p7b, p7c, p7d, p7f | lines of `part7-rows.tsv` | 13/11 over all lines | nothing, unless the cell reads it |
| p10a | `scripts/candidate_run.py` groups and items | 4/4 in `p10a.sh`; 38/32 in `candidate_groups.tsv` | nothing, unless the test reads it |

Not traced: p7e (VM), p8, p8b (`compat101/gate.sh`), p9 (`k475/takeover.sh`), p10b, p10c beyond the group table.

## Can a reader count the kills afterwards?

**From a recorded exit: never.** Neither `-9` nor `137` is written anywhere by `Mount.close()`.

**From the mount's own log, only where the log was kept.** A mount that ended normally writes `finishing after unmount` and then `session revoked at unmount`. Count the mount logs (files holding `efs-fuse: transport`) that lack either line:

```bash
for f in $(find STORE -type f -name '*.log' ! -name raft.log); do grep -aq 'efs-fuse: transport' $f || continue; grep -aq 'finishing after unmount' $f && grep -aq 'session revoked at unmount' $f || echo $f; done
```

`STORE` and the host are in the part's `log.txt` first line. Limits: a mount the cell killed on purpose matches too; a mount that never started a session would match; a kill after the revoke line is not seen.

| Part | Where the logs are | Countable |
|---|---|---|
| p7a | no mounts | 0 by construction |
| p7b, p7c, p7d, p7f | `STORE/<line>/…/*.log` | only for lines whose cell keeps its work directory |
| p4, p5 | `$STORE/q3t/o/loopback/*.log`, `q3r` (copied before teardown) | a missing end line can also mean the mount was still up when copied |
| p6a, p6b | `run_cmds.sh` deletes each repetition's directory and keeps only transport lines | cannot be seen |
| p1, p1b, p2, p3 | test work directories, removed by the tests | cannot be seen, except a test that keeps its directory on failure |
| p6c, p6d, p6e, p10a–c | not checked which keep their directories | not established |

## Counts on finished trials

| Trial | Host | Mount logs | Without the end lines |
|---|---|---|---|
| p7a `ec4dee975078` run 082048 (passed) | fcstor006 | 0 | 0 |
| p7b `ec4dee975078` run 081554 (passed) | fcstor006 | 11 | 0 |
| p7c `c2c8de6c2598` run 083558 (failed trial) | fcstor004 | 39 | **1** |

The one: `k398/cluster-fgtub9zn/a.log`, the mount left up across a re-format. It has no `finishing after unmount` line. Its last reply before `a.close()` is at 13:58:19.653; the next mount the cell closes (`idle`) begins finishing at 13:58:49.661, 30.0 s later. By these times the harness waited its full 30 s and killed it (inferred: no line records the kill). The line's output still ends `K398: … PASS`, and the test's comment at that call says `efs-fuse ends`. Why the mount had not ended was not examined.
