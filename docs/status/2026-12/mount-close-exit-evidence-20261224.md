# Mounts that the test harness kills at unmount: who runs them and what the evidence shows (Dec 24 2026)

Reading only, for the 1.0.1 release gate (asked by the tech lead after the [K543](../decisions.md) case e unmount). Source: devel `5ae80a04032c`. No script was changed; `tests/k33_daemons.py` stays as it is until the cut.

**Finding.** In the p7c trial at `c2c8de6c2598` (run 083558, fcstor004; the trial failed on its `k484` line) the `k398` line printed PASS while its fenced mount was, by inference, killed by the harness at unmount. Details under "Counts on finished trials".

## What `Mount.close()` does with the exit

`Mount.close()` (`tests/k33_daemons.py`) runs `fusermount3 -u`, waits `30 s × SLOW` (5 s when the unmount was busy) and then sends SIGKILL. It neither asserts nor prints `efs-fuse`'s exit code. It raises only when `fusermount3 -u` failed or the path is still mounted afterwards. A kill after a successful unmount is therefore silent. `SLOW` is 1 in a plain build, 5 with sanitizer flags, 10 under memcheck (`tests/sanitize_env.py`). In a plain build the 30 s equals the client's own no-progress bound at unmount (`drain_ms`, `src/client/efs_fuse/main.c`), which starts later, so the harness wins a tie.

`tests/test_xattr_replay_live.py` and `scripts/soak/probe_posix.py` are run by **no gate part**: the first is in the exclusion list of `tests/test_make_test_recipe.py` (manual), the second is named by no Makefile target, gate part, candidate group or qualify item.

## Which parts run mounts through `Mount.close()`

"Mount tests" counts the `.py` files under `tests/` or `scripts/` that a part's source names, that contain `k33_daemons` and match `\bMount\(`. "No exit read" counts those with none of `returncode|\.p\.wait\(|\.p\.poll\(|give_up_held`. It is a text proxy that errs both ways: a match may belong to another process (`soak.py`'s own `returncode` is a query's), or cover only some mounts.

Names come from the pattern `(?:tests|scripts)/[A-Za-z0-9_/.-]+\.py` over: the recipe lines of the Makefile targets `test`, `test-long`, `test-slow`; the output of `python3 tests/test_fault_gate_list.py --list`; and the whole text of each file named in the table.

| Part | Command (source read) | Mount tests / no exit read | What is done with a mount's exit |
|---|---|---|---|
| p1 | `make test-all`: `test`, `test-long`, `test-slow` | 3/2, 144/105, 11/8 | nothing, unless the test reads it |
| p1b | `run_fault_gate.py` (fault list) | 25/20 | same |
| p1c | `p1c.sh` | 2/1 | same |
| p2, p3 | `tests/sanitizer_check.sh asan`, `tsan` | 18/12 | same; `SLOW` is 5 there, a 150 s wait, so no tie (except `EFS_LEAK_WRAP` entries) |
| p4, p5 POSIX suites | `qualify.py` running `tests/posix/posix_suite.py` | `posix_suite.py` uses no `k33_daemons` | mounts are made and stopped by `scripts/client.sh`, not `Mount`. Loopback teardown falls back to a lazy unmount and prints nothing; `owned_teardown` records a failed stop |
| p4, p5 other gates | `qualify.py`, `qualify_matrix.json` | 5/1, 2/1 | nothing, unless the test reads it |
| p4, p5 soak gate | `scripts/soak.py` | 1/1 (by hand: it matches the proxy) | `m.close()` on the finals and at teardown, exit not read; one mount per client-crash event is killed on purpose |
| p6a, p6b | `x6/run_cmds.sh` with rows of `task-ey/controller/h/tcp-h15.cmds` | 1/1 | nothing; only the command's exit code is recorded |
| p6c | `p6c.sh` (K106) | 1/1 | nothing |
| p6d | `p6d.sh` (`k109_stalled_member_unmount.py`) | 1/0 (proxy only) | the file mentions it |
| p6e | `k111/second_kill.py` | 0 | no `k33_daemons` |
| p7a | `p7_ab.py` rate and compact, `k503/compare.sh` | no mounts | - |
| p7b, p7c, p7d, p7f | `part7-rows.tsv` | 13/10 over all lines | nothing, unless the cell reads it |
| p10a | `p10a.sh`; `candidate_groups.tsv` | 4/4; 38/29 | nothing, unless the test reads it |

Not traced: p7e (VM), p8, p8b (`compat101/gate.sh`), p9 (`k475/takeover.sh`), p10b, p10c.

## Can a reader count the kills afterwards?

**From a recorded exit: never.** Neither `-9` nor `137` is written anywhere by `Mount.close()`.

**From the mount's own log, only where the log was kept.** A mount that ended normally writes `finishing after unmount` and then `session revoked at unmount`. Count the mount logs (files holding `efs-fuse: transport`) that lack either line:

```bash
for f in $(find STORE -type f -name '*.log' ! -name raft.log); do grep -aq 'efs-fuse: transport' $f || continue; grep -aq 'finishing after unmount' $f && grep -aq 'session revoked at unmount' $f || echo $f; done
```

The pattern was checked on known cases: the killed mount of K543 run 073334 (`a5.log`) has the first line and not the second; the two mounts of the Dec 24 case e rerun that ended by themselves have both.

`STORE` and the host are in the part's `log.txt` first line. Limits: a mount the cell killed on purpose matches too; a mount that never started a session would match; a kill after the revoke line is not seen.

| Part | Where the logs are | Countable |
|---|---|---|
| p7a | no mounts | 0 by construction |
| p7b, p7c, p7d, p7f | `STORE/<line>/…/*.log` | only for lines whose cell keeps its work directory |
| p4, p5 POSIX suites | `$STORE/q3t/o/loopback/*.log`, `q3r` (copied before teardown) | not `Mount` mounts; a missing end line can mean the mount was still up when copied |
| p4, p5 soak | the soak gate's `--out` directory, `logs/*.log` | yes, by source: `soak.py` copies its mount logs there after teardown; not tried |
| p6a, p6b | `run_cmds.sh` deletes each repetition's directory and keeps only transport lines | cannot be seen |
| p1, p1b, p2, p3 | test work directories, removed by the tests | cannot be seen, except a test that keeps its directory on failure |
| p6c, p6d, p6e, p10a–c | not checked which keep their directories | not established |

## Counts on finished trials

| Trial | Host | Mount logs | Without the end lines |
|---|---|---|---|
| p7a `ec4dee975078` run 082048 (passed) | fcstor006 | 0 | 0 |
| p7b `ec4dee975078` run 081554 (passed) | fcstor006 | 11 | 0 |
| p7c `c2c8de6c2598` run 083558 (failed trial) | fcstor004 | 39 | **1** |

The one: `k398/cluster-fgtub9zn/a.log`, the mount left up across a re-format. It never prints `finishing after unmount`. Its last reply before `a.close()` (the reading descriptor's close, which the test asserts) is at 13:58:19.653, and it is still printing at 13:58:33, 14 s into the unmount. The next mount the cell closes (`idle`) begins finishing at 13:58:49.661, 30.0 s after that reply. The test's reader process had already ended on this path, so its own 30 s wait is not in that interval. So the harness waited its full 30 s and killed the mount (inferred: no line records the kill). The line still ends `K398: … PASS`, and the comment at that call says `efs-fuse ends`. One run, one trial. Why the mount had not ended was not examined.
