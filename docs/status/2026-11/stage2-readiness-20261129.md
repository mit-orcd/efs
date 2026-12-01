# Stage 2 readiness: would the candidate plan run today (Nov 29 and 30 2026)

**Purpose:** check the tooling of [the candidate run plan](candidate-run-plan-20261124.md) before Stage 2 of
[the alpha checklist](../alpha-1.0-2plus1-checklist.md) starts. **This is not qualification:** nothing here is evidence
for a row. Product, tests and plan are unchanged.

**Verdict: FAIL (not ready as it stands).** The plan covers every owed row and the groups that were run start and finish,
but four rows can never read PASS with today's plan and recipes, and most groups could not be started here.

## Identity and environment

- Source: devel `21e63d19a`, no change. Built on the host from the base archive of `6ede10a1e` plus
  `git diff --binary 6ede10a1e 21e63d19a`; both trees equal the commit in all 4,776 tracked files outside `graphify-out/`.
- Binaries (sha256, first 12): `efsd` `b348cbdfd0a6`, `efs-fuse` `6e34132faf28`, `efs-mgmt` `de6473cb9d9d`,
  `tests/faults/efsd` `1777fb86bd7b`; `EFS_FAULTS=1` tree: `a019d5ff1e7d`, `4f9f11b1513e`, `c988509097eb`, `578c17a73be0`.
- Host `fcstor012`: 24 cores, 250 GB, Linux 5.14.0-687.39.1.el9_8, Python 3.9.25, `/tmp` XFS (406 GB free), private
  libfuse 3.16.2, RDMA `mlx5_0` (RoCE, 10.1.223.66). All members of a cluster on this host; loopback cells listen on
  127.0.0.1 over both transports. Fragment I/O O_DIRECT (D42). Q cell quota 4 GiB per member. No other `efsd` at any
  group start.

## Reproduce

Static (Mac, no host): `python3 scripts/candidate_run.py --list`, the same with `--dry` and harmless paths,
`python3 tests/test_candidate_run.py` (and `--check-plan`), `python3 scripts/evidence/s2r/plan_static.py`.

Live, on an ORCD node with `$HOME/efs-base-6ede10a1e.tar.gz`, ports 19300 to 19399 free, `/tmp/efs-stage2-*` absent:

```bash
git diff --binary 6ede10a1e 21e63d19a | gzip -9 > patch.gz
```

Put `patch.gz` and `scripts/evidence/s2r/{build.sh,run_groups.sh,portwatch.py}` in `/tmp/efs-stage2-work/`, then there:

```bash
bash build.sh 21e63d19a
```

```bash
SCREENDIR=$HOME/.screen screen -dmS s2r bash /tmp/efs-stage2-work/run_groups.sh 21e63d19a DC K125 K111 Q6T Q9T
```

```bash
RDMA_DEV=mlx5_0 RDMA_IP=ADDRESS SCREENDIR=$HOME/.screen screen -dmS s2r-rdma bash /tmp/efs-stage2-work/run_groups.sh 21e63d19a Q6R Q9R
```

[`run_groups.sh`](../../../scripts/evidence/s2r/run_groups.sh) runs one `candidate_run.py` attempt per group with a
private groups file that adds **only port options**, skips every other group, and stops on a listener outside the range
([`portwatch.py`](../../../scripts/evidence/s2r/portwatch.py), every 2 s). Run the two chains one after the other, never
together. Each group stays under its ceiling in `candidate_groups.tsv`. Cleanup: `~/bin/edelete --force --delete` on each
`/tmp/efs-stage2-*` directory, one per call. Build: [`build.sh`](../../../scripts/evidence/s2r/build.sh).

For a set that spans hosts (Nov 30): in the same work directory,
`SHA=<sha9> bash chain-save.sh <tag> GROUP...` ([`chain-save.sh`](../../../scripts/evidence/s2r/chain-save.sh)) runs one
group per `run_groups.sh` call and then [`save.sh`](../../../scripts/evidence/s2r/save.sh) copies its logs and result
files, without runtime stores, to `joined-<sha9>/` on the shared home.
[`read-group.py`](../../../scripts/evidence/s2r/read-group.py) `RUNDIR GROUP` prints one saved attempt's verdict,
labels and transport lines. Every host of a set needs the same tree and the same rewritten groups file.

## Static results

`--list` 166 row lines and 34 groups, rc 0; `--dry` tcp and rdma rc 0; `test_candidate_run.py` 54 of 54;
`--check-plan`, `test_make_test_recipe.py` and `check_k_register.py` PASS (208 rows, FIXED 79, VERIFY 86). All 165 owed
rows have one line; K144 (OPEN) has an extra line, harmless. Every named test is in the tree and in `make test-all`;
every group and script path named exists. Q cells are 3, 6 and 9 members (D48 sizes, one host as D60 allows).

## Live results

| group | members | wall here | Nov 26 dry run | tool | listeners |
| --- | --- | ---: | ---: | --- | --- |
| DC | 0 | 0 s | 7,200 s cut | NOTRUN, exit 77: needs 52 cores | none |
| K125 | 3 | 155 s | 155 s PASS | **FAIL** | in range |
| K111 | 3 and 5 | 1,644 s | 984 s | PASS | in range |
| Q6T | 6 | 3,007 s | 3,098 s PASS | PASS, 18 of 18 gates | in range |
| Q9T | 9 | 3,296 s | 3,122 s PASS | PASS, 18 of 18 gates | in range |
| Q6R | 6 | 2,950 s | 2,704 s PASS | PASS, 18 of 18 gates, RDMA proof accepted | in range |
| Q9R | 9 | 3,022 s | 2,697 s PASS | PASS, 18 of 18 gates, RDMA proof accepted | in range |

With one group per attempt, a row that also needs another group reads NOTRUN; the verdicts above are per group and per
check. `--combine` of the seven attempts (from the run directories and from the copies) prints all 166 lines: 1 PASS
(K111), 1 FAIL (K125), 164 NOTRUN, rc 1. In the three Q cells `posix-extras` skips `mmap_write_read` (`mmap()`: ENODEV) and the gate passes by its own
rule.

**Not run (27 groups):** 22 have no option that confines their ports (`k33_daemons.free_port()` binds port 0; literal
19500 to 20000 in the own-run `.cmds`): Ha, Hc, He, Hd, PN, RH, SC, E3, RN, SANA, SANT, Hh, Hi, G, ML, K106, LF, Hg, OT,
OR, SIT, SIR. Hb is a 23rd such group and was not run (corrected Nov 30: this page said it isolates itself in a network
namespace; its command passes no `--partition netns`, so it uses none). Q3T and Q3R: one gate
(`fragment-integrity`) takes no port option. SK and SR take `--port-base` but run 4.5 h (this session stops at 2 h).
None of the 27 has been shown to start on this commit, and 31 files the groups run changed since the Nov 26 dry run
(driver `dade73e1d`).

### K125: product failure, no open blocking row matches by symptom

- Each of 4 writers' final `fsync()` returned -1 `EIO` after 0.016 to 0.088 s; expected 0.
- 8,000 of 8,000 records acknowledged, 0 failed writes, all present on the writer, a peer and a cold mount; nothing
  abandoned. The only failed check is `final_fsync_zero`.
- Member 3 was killed at 02:24:04 UTC and restarted at 02:24:09 (still `ReadIndex not proven yet` at 02:24:09.880); the
  `fsync` ran at 02:24:10.4. Client log: `fragments=PLD: 1 of 3 durable; need 2 (a member of another incarnation lost a
  fragment) (rc=-1)`, `579 fragments proven by their barrier history, 21 lost`, `13 more stripes without proof`.
- Nearest rows are FIXED: K125 (this is its reproducer) and K110 (same wording). K125's invariant allows a fail-closed
  `fsync` without two proven fragments and expects a later one to succeed; the harness requires every final `fsync` to be
  0 and does not retry. 1 PASS (Nov 26) and 1 FAIL (here) through the driver. Not investigated.

## To fix before the real run

| # | what | proposed fix | who |
| --- | --- | --- | --- |
| 1 | K031 always NOTRUN: `make_test_summary.sh` records only a command's first line (150 chars); `test_rdma_message`'s starts `bin=$(mktemp ...` | first recipe line `: tests/test_rdma_message; \`; make `--check-plan` require each plan test in a recorded head | Makefile and test owner |
| 2 | K178, K197 always NOTRUN: loopback-6 and loopback-9 have no `soak` gate (seen live: `Q6R/soak:NOTRUN`) | gates `Q3R=identity+soak;Q6R+Q9R=identity`; check gate names per topology | plan owner, test owner |
| 3 | K043 always NOTRUN (`OR=-`) | drop `OR` from the row's groups, or add `k43-rdma-variant.cmds` to the rdma list of `own_runs.sh` and name it (it writes a test copy into the candidate tree) | coordinator ruling |
| 4 | K183, K198 read NOTRUN (4 h soak, memory rule needs 12 h; intended, D68) | write the manual disposition into the run instructions, or drop `SK=memory` | coordinator |
| 5 | D48 / D60 ior scaling has no group, row or line (`scripts/evidence/ior/ior_scaling.py` exists) | a named step or a group | coordinator |
| 6 | SIT and SIR have never completed; K022, K108, K109, K113 need both. Nov 28: 1 of 4 needed snapshots per group on a 4-vCPU VM, cut at 8 h | rehearse on a fast host before the freeze, or change the fixture | coordinator, test owner |
| 7 | 27 groups unproven on current devel | a start check of each on a host without a port limit before the freeze | coordinator |
| 8 | host preconditions are nowhere in one place | run instructions: TCP host with 52 cores or more and `--copy-to` (DC, K002); private XFS `TMPDIR` (K016, K087 else NOTRUN); export `EFS_FUSE_PREFIX` (default is under `/data1`); ior in `$HOME/efs-tools/ior-4.0.0`; one attempt per host at a time (fixed ports shared by groups); `--groups X` also runs the other groups of X's rows, so split with `--skip` | coordinator |
| 9 | K125 can fail the real run on one attempt | decide before the freeze: product defect, or the group's criterion against the row's invariant | coordinator |

Not blocking: the plan page still describes `f6704c81d` (132 rows); `wall_min` and `ceiling_src` guesses are stale (Hh
0 vs 100 s, Hi 0 vs 30 s, K111 30 vs 27 min here, ML 30 vs 1 min, LF 40 vs under 1 min); columns of K178, K197
(`transport`), K191 (`wall_min`), K031, K153 (`tier`) disagree with their groups; the `tests` column misses reproducer
tests of K121, K122, K126, K136, K156, K177, K199 (a failure then shows as `no row: G`); in `results.md` a row's wall is
summed per check (two gates of one cell show twice the cell) and the skipped-group list repeats per check. Q6R used 89 %
of its ceiling on this host (2,950 of 3,300 s).

## Rows the tool cannot compute today

- Never PASS: **K031, K178, K197, K043**. NOTRUN by design: **K183, K198**. No command: **K092**.
- Only on a suitable host: **K002** (DC), **K016, K087** (XFS `TMPDIR` for `G`).
- Only if groups that never completed do: **K022, K108, K109, K113** (SIT and SIR).
- 153 of 166 lines name a group with no passing whole run through the driver (G, Q3R, OT, OR, SK, SR, SIT, SIR); 111 of
  them only through `G`, whose suite passes in wave gates outside the driver; 42 name one of the other seven.

## Wall time of the real run (one attempt, groups in sequence)

Per group: measured here (K125, K111, Q6T, Q9T, Q6R, Q9R), else the Nov 26 dry run (node9900 TCP, fstor007 RDMA); Hg
from its Nov 27 passing run; OT and OR at their ceilings (no whole batch on record).

| host | groups but soaks and SI | soak | SIT / SIR | total | if every group reaches its ceiling |
| --- | ---: | ---: | ---: | ---: | ---: |
| TCP, 52 cores or more | 9.2 h (DC 2.0 h of it) | SK about 4.5 h | up to 8 h | about 14 to 22 h | 29.3 h |
| RDMA | 4.7 h | SR about 4.5 h | up to 8 h | about 9 to 17 h | 17.9 h |

On the 24-core host the Q cells took 97 to 112 % of the dry run's time and K111 167 %. A failed group needs a new attempt
on top.

## Limitations and retained data

Single attempt per group, one host, port limit of this session. No unit suite, no soak, no SI run. Kept on the ORCD NFS
home, `~/efs-artifacts/stage2-readiness-20261129/` (535 MB): logs, tables, qualify outputs, build identity, the groups
file and its diff; `SHA256SUMS` (2,193 files below it; its own sha256 `76be6ece46869a9cbc0722a24e815d102b231ddf30835f7630d90ab48a50413d`). **Kept for
the open K125 question:** `K125-run.tar.gz`, the whole K125 run directory with member stores (133 MB, sha256
`2e96d8272d42634405befbfeb08de694e31e7842ff072f48c9a3ccf89bd87cd5`). The first, mistaken start (`--groups DC` without
`--skip`; stopped after 70 s, before the unconfined Q3T began) is under `aborted-DC/`. `fcstor012` was left without
processes, mounts, listeners or `/tmp/efs-stage2-*` directories.
