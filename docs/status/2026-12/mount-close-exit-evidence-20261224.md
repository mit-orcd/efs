# Mounts that the test harness kills at unmount: who runs them and what the evidence shows (Dec 24 2026)

Reading only, for the 1.0.1 release gate (asked by the tech lead after the [K543](../decisions.md) case e unmount). Source: devel `5ae80a04032c`. No script was changed; `tests/k33_daemons.py` stays as it is until the cut.

**Finding.** The `k398` line prints PASS while the harness kills its fenced mount at unmount: the mount needs 34.2 s to end and `Mount.close()` waits 30 s. All 8 kept p7c trials that ran the line show it. Details under "`k398`: the fenced mount".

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

p7e, p8, p8b and p9 do not use `Mount.close()` (under "p7e, p8, p8b, p9"). p10b and p10c are not traced.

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

The one: `k398/cluster-fgtub9zn/a.log`, the mount left up across a re-format. It never prints `finishing after unmount`. Its last reply before `a.close()` (the reading descriptor's close, which the test asserts) is at 13:58:19.653, and it is still printing at 13:58:33, 14 s into the unmount. The next mount the cell closes (`idle`) begins finishing at 13:58:49.661, 30.0 s after that reply. The test's reader process had already ended on this path, so its own 30 s wait is not in that interval. So the harness waited its full 30 s and killed the mount (inferred: no line records the kill). The line still ends `K398: … PASS`, and the comment at that call says `efs-fuse ends`.

## `k398`: the fenced mount

**Earlier trials** (kept logs, read only): in all 8 p7c trials that ran `k398`, `a.log` has no `finishing after unmount` and the `idle` mount begins finishing 30.0 s after the last reply of `a`. fcstor004: `gp7c-005a7e-012539`, `gp7c-05914b-063013`, `gp7c-cf44d9-020314`, `gp7c-c2c8de-083558`; fcstor005: `gp7c-12d683-040543`, `gp7c-1a5f76-041156`, `gp7c-9314c7-035229`, `gp7c-e18603-042422`.

**With a 120 s wait** (a copy of `tests/test_k398_reformat.py`, its `a.close()` replaced; source `dab6eef285`, `src` equal to `c2c8de6c2598`; fcstor006, plain build, store under `/data1/07/k485-k398`): in four valid runs the mount ended by itself with exit 1, 34.16 to 34.21 s after `fusermount3 -u`, and the test printed PASS. A fifth run with `gdb` attached ended the same, 34.21 s. One earlier run failed the test's own assertion before the unmount (below), and two were lost to a missing import in the copy.

**What it does.** One FUSE `release`, of the old reading descriptor, takes 33.95 s (`reply-eio call=ll_release ms=33950`). Stack at 10 s: `ll_release` → `efs_fuse_release_ino` → `efs_delegation_detach` → `reconcile(CLOSE_DESCRIPTION)` in its wait. By `gdb` (one sample) the delegation view query gets no connection (`raft_voter_conn_skip` returns NULL), which `delegation_query` returns as `EFS_ERR_NET` without sending. By source, `reconcile` retries that like an election until its 30 s no-progress budget, and nothing on the path looks at the session fence. Not explained: why there is no connection, and the time beyond 30 s. Teardown after the release takes 0.2 s: the unstored writes are discarded, the session revoke fails (`rc=-6`), `unmount did not complete cleanly; exit 1`, no `UNMOUNT DATA LOSS` line. [The design page](k398-fence-design-20261214.md) says `release` is left alone "so unmount works" and "the fenced mount unmounts cleanly".

### Run r1: the test's own assertion

`assert any(start >= after and label == 'fstat old descriptor' ...)`. Kept: `fcstor006:/data1/07/k485-k398/cluster-pvpbb4q1`.

- **Why it fired (from the log):** the reader process recorded 12 calls in its first 1.2 s and then none. Its last, `re-open old path`, returned `EIO` only at about 14:10:18.9, after the main process had touched `stop` (14:10:05.1). The reader stops after the call it is in, so it made no `fstat` that started after `after`. The test assumes the reader's calls are short.
- **Why that call was so long: only partly established.** Lookups in flight when the mount was fenced (14:09:51.8) replied after 27.8 and 30.0 s (`reply-eio call=ll_lookup`, 14:10:18.8), just before the reader's records were written. So a wait that started before the fence ran its whole 30 s. That the reader's call was one of these is inferred: the lines carry no process. The 16 s read of ino 20481 (ended 14:09:46.4) is not the reader's file and was not traced.
- **Rate:** 1 of 8 starts of my copy. Not established as a rate.

### The release, by source

- **No voter connection:** after the re-format every member answers the protocol declaration as another cluster, and the client refuses it (`EFS_ERR_FOREIGN`, `src/common/protocol.c:888`; `a.log` has `declaration: refused a member of cluster ...`). So there is no connection to give `delegation_query`.
- **The 3.95 s over 30: not established.** The stack at 10 s is in `reconcile`. After it the release still runs `efs_close_note` and, for a leased open, `efs_open_release_pending`, which has its own retries (`release.c`): a candidate. A stack at 32 s would settle it.
- **A mount that is not fenced but reaches no voter: the same wait.** `reconcile` (`delegation.c:603`) has no fence check anywhere, and `EFS_ERR_NET` is retried (`delegation.c:441`, `:628`) until 30 s without progress. It is entered for every last close of a handle with delegation state (`delegation.c:980`). `close()` itself does not wait for it (`RELEASE` is asynchronous); unmount does. There the wait is meant: the members may come back.

## p7e, p8, p8b, p9

None of the four ends a mount through `Mount.close()`. No mount ended by a harness kill was found. The 1.0 mounts are stopped by the 1.0 tree's own `client.sh stop` (`d6c2a095ec2a`): it waits for the process to exit and never signals it (`client_processes.py retire`), so rc 0 means the process ended by itself.

| Part, trial | How its mounts are ended | Result |
|---|---|---|
| p7e `13efbc2316` | `k508/plain_full_disk.py`: each wait after an unmount or SIGTERM raises on timeout, so a PASS had every process end first | by source only: the run's logs on efs4 are gone, so the trial itself **cannot be seen** |
| p8 `23602461089c` | `scripts/client.sh stop`, which never force-kills; 6 of 6 `clean unmount` PASS (devel and 1.0) | 0. Mount logs without the end lines: 3 of 6, the 1.0 mount (1.0 prints no `finishing after unmount`) and two starts that were refused |
| p8b `9802662a0705` | same, 5 of 5 PASS. The `kl` cell's 1.0 mount is killed on purpose | 0 by the harness's own wait. Without the end lines: 2 of 4, the 1.0 mount stopped cleanly and the one killed on purpose |
| p9 `b2532dce338a` | `mnt_down`: `client.sh stop`, not forced | 0: the one mount log, `/tmp/efs/mounts/efs-fuse-k475-20261224-011401.log` on fcstor006, has both end lines |
