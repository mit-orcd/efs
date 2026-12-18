# Candidate 4 run book: groups on today's hosts (Dec 13)

A plan, not a result. It replaces the [Dec 12 run book](candidate-4-runbook-20261212.md). No cluster was started for it. Operator steps and the driver's rules stay on the [instructions page](../2026-11/candidate-run-instructions-20261130.md) and the [driver page](../2026-11/candidate-run-driver-20261124.md).

**Candidate 4 is cut after [K363](../k/K363.md), [K369](../k/K369.md), [K367](../k/K367.md), [K342](../k/K342.md) and [K345](../k/K345.md) land, so no group runs twice.** K363 changes the store format, the wire and the client; K369 moves the metadata store's flush to its own thread and changes its on-disk format (numbered WAL files; old and new code refuse each other's stores); K367 and K342 change the member's pump and unit commit. A result taken before them does not carry over (table below).

## Hosts on Dec 13

Shared hosts: fstor007 is shared with codex-2 (mount client only, tracker checkout; codex-2's port 1981 cluster comes down by D130, after which fstor007 goes to codex-3's 1 to 32 writer part), node9900 and node9901 with codex-1 (its orcd-mini cluster); none is used here.

| host | state | use here |
| --- | --- | --- |
| fcstor003-006 | free; RDMA `mlx5_2`, 24 cores, mounts allowed (D117) | lanes A-D; every RDMA group |
| amd | held by the K363 session; that session ends before the cut | lane E |
| intel1, intel2 | held by the K342 and K367 sessions | spare after the cut: 8 cores, 15 GB, no wall measured |
| fcstor012, fcstor013 | free; servers only, no mounts | none: each group runs members and mounts on one host |
| fcstor007-010, fstor007, node9900, node9901 | held by Codex | not used |
| fcstor011 | free since Dec 13 (the user removed its 8 stale k210 mounts as root); servers only under D114 | RDMA rows (K021) and spare servers |
| fcstor011-013 members, fcstor003 mount client | held by codex-4 from Dec 14 (K365 cluster effects, the user's request via fable; scratch diff, no merge) | not used by these sessions while held; fcstor005 stays for ours |
| efs1, efs2, efs3 | held by codex-1 from Dec 14 (D132: packed-layout power loss and full device, K356 physically full store) | not used by these sessions; xefs1-3 stay ours |
| fcstor014, fcstor015 | down | not used |

The tracker decides which hosts are free ([D134](../decisions.md)); this table only records who got what. Read `/api/q/free-hosts` and `/api/held` again before the start.

## Lanes

No host runs two groups. Start each lane as one attempt per transport with `--skip`, as the [dry run](c4-plan-dryrun-20261213.md) shows: `--groups X` selects every row naming X and runs all of their groups, and one `--transport` skips the other's groups. Walls are candidate 3's, or the Dec 12 pre-flight's where marked † in the table; they are not predictions for a changed build.

| lane | host | groups, in this order | planned wall |
| --- | --- | --- | ---: |
| A | fcstor003 | SR K106 | 15,621 s (4.3 h) |
| B | fcstor004 | SIR Q3T Q9T Q6T | 17,687 s (4.9 h) |
| C | fcstor005 | Q3R Q6R Q9R OR SANA Hi | 15,727 s (4.4 h) |
| D | fcstor006 | SK SANT E3 K111 | 16,441 s (4.6 h) |
| E | amd | SIT Hg OT G Ha Hb Hc He K252 K272 K273 K280 K283 K283C K268 K284 K289 K293 K293C K255 K291 K296 K298 K297 K330 K236 Hd K125 PN RH IN SC RN ML LF | 16,766 s (4.7 h) |

- The whole run is about 4.9 h (lane B). `SIR` took 6,966 s in candidate 3 and 14,049 s in candidate 2. Run it as lane B's own attempt, and start `Q3T`, `Q9T` and `Q6T` on whichever of A, C or D ends first if `SIR` is still running then: the run stays near 5 to 5.5 h.
- `SANA`, `SANT`, `G`, `E3`, `K125` and `SC` took their candidate 3 walls on node9900 (192 cores). On 24 or 32 cores `G` (ceiling 1,800 s, was 1,116 s) and `SANT` (1,200 s, was 1,018 s) are the closest to their ceilings, and `SC` (200 s, was 150 s). A ceiling is never raised; a group cut at it is reported as cut.
- `SC` ran past its own 200 s ceiling in the [VM dry run](c4-dryrun-vms-20261213.md) (2 CPUs), with its repetitions passing. In the real run, compare its wall with candidate 3's before reading a FAIL from the ceiling. Fable, Dec 13: open nothing for it now, and do not raise the ceiling.
- `Hc` (seven mounts) stays on amd in lane E. There its three members share one NVMe (`/data1` on nvme1n1); no mount-capable host under D114 has a device per member. Candidate 3 passed it there in 62 s. A `dir_many_files` timeout on amd is read against the disk's utilisation and candidate 3's wall before any verdict, and the 75 s stays. On intel1, seven mounts on one NVMe time `dir_many_files` out in 3 of 7 runs on plain devel ([K342](../k/K342.md), wave 549); intel1 is not used for seven-mount groups in this candidate (fable, Dec 13).
- If amd is not free at the start, spread lane E over A-D: 82,072 s over four hosts, about 5.7 h. `SANA` and `SANT` have not run on fcstor.
- `Hi` is on a fcstor lane because `ior` 4.0.0 is built only there (D119, `$HOME/efs-tools/ior-4.0.0-ompi/`).

## Paths

| host | source | binaries, logs, scratch | store (`EFS_STORE_ROOT`) | mounts |
| --- | --- | --- | --- | --- |
| fcstor003-006 | `~/efs/src/<commit>-<tag>` | `/tmp/efs/{bin,logs}/<commit>-<tag>`, `/tmp/efs/runs/...` | `/data1/NN`, one slot the run owns | `/tmp/efs/mounts/<run>/` (`EFS_MOUNT_ROOT=/tmp/efs/mounts`) |
| amd | `/data1/efs/src/<commit>` | `/data1/efs/{bin,logs,runs}/...` | `/data1/efs/runs/<run>` | `/data1/efs/mounts/<run>/` |

- **Shared ORCD home: tagged trees (fable, Dec 17).** On hosts with the shared ORCD home (fcstor003-015, and any host whose home is that NFS export) a session's source tree is `~/efs/src/<commit>-<tag>`, the tag being the session id of its tracker hold; the same for `/tmp/efs/bin/<commit>-<tag>` and `/tmp/efs/logs/<commit>-<tag>`. A session removes only trees carrying its own tag, by exact name; before removing it shows that no process has its working directory or an open file under the tree on every host it holds, and says that hosts it does not hold were not checked. Untagged trees under `~/efs/src` are removed only after asking the coordinator, who checks the tracker for a session still building from them. How: build from a clean worktree checked out at the commit with `scripts/efs-build.sh --suffix <tag> <worktree> <host>...`; the build is named `<commit>-<tag>` and its version string carries the tag. The worktree must be clean: with `--suffix` the script also takes uncommitted changes. A bare commit builds untagged. Why: on Dec 17 two sessions on two hosts, each with its own hold, built devel `46f4a5f09825` at the same untagged path, and one session's cleanup removed the other's tree during its gate.
- The attempt `DIR` of the `qualify.py` groups (`Q6T`, `Q6R`, `Q3R`, `Q3T`, `Q9T`, `Q9R`) must be under `/data1/NN` or `/data1/efs/runs/<run>`: it refuses a `--work` elsewhere.
- Login: `amd_efs`; ORCD only through the `orcd` wrapper.
- libfuse 3.18.3 private: `scripts/deploy-libfuse.sh` on the host, then `scripts/efs-build.sh <commit> <host>...` with `EFS_SESSION_ID`. The `FAULTS` tree is a second `git archive` tree built with `EFS_FAULTS=1`: `efs-build.sh` makes none.
- `efs-build.sh` builds four binaries only. Before the run, build in **both** trees with the candidate's `EFS_GIT_ID`, `EFS_GIT_DESCRIBE` and `EFS_GIT_BRANCH=candidate` ([instructions](../2026-11/candidate-run-instructions-20261130.md)): `make all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client`, adding `EFS_FAULTS=1` in the faults tree. Without them `RN` and `RH` stop with `SETUP: ... is not built`.
- The frozen commit must carry `tests/store_root.py`'s `EFS_MOUNT_ROOT` (`53ea6c8eb`, on devel).

**Eight copies on one host** (budget and group ceilings). Give each copy its own `EFS_EVIDENCE_PORTS` range (300 ports
serves a three-member test). With one range shared by all eight, 2 of 24 `test_k392_mounted.py` runs failed at daemon
start on fcstor005 (Dec 14): `bind failed for 127.0.0.1:21015: Address already in use`. A harness matter, not a row.

## Groups

**Decided Dec 13 (the user):** [K370](../k/K370.md) is deferred to alpha 1.3 and is not in candidate 4; today's client behaviour stays. [K351](../k/K351.md) option 1 (fragment identity in the file name, 64 KiB files) is alpha 1.2 and not in candidate 4.

‡ `K283C`, `K293C`: the tests alone on xorinox on Dec 13 at `1149c6613a00`, without the build; not run on amd through the driver.

"keeps" means the group's command builds nothing the change touches, so a result taken now would still count; "rerun" means it does not.

| group | transport | members | host (lane) | ceiling s | wall s | K363 | K369 | K367, K342 |
| --- | --- | ---: | --- | ---: | ---: | --- | --- | --- |
| `Ha` | tcp | 3 | amd (E) | 600 | 11 | rerun | rerun | rerun |
| `Hb` | tcp | 3 | amd (E) | 600 | 11 | rerun | rerun | rerun |
| `Hc` | tcp | 3 | amd (E) | 600 | 62 | rerun | rerun | rerun |
| `He` | tcp | 3 | amd (E) | 600 | 14 | rerun | rerun | rerun |
| `K252` | tcp | 3 | amd (E) | 600 | 31 | rerun | rerun | rerun |
| `K272` | tcp | 3 | amd (E) | 600 | 67 | rerun | rerun | rerun |
| `K273` | tcp | 3 | amd (E) | 600 | 7 | rerun | rerun | rerun |
| `K280` | tcp | 3 | amd (E) | 600 | 4 | rerun | rerun | rerun |
| `K283` | tcp | 3 | amd (E) | 600 | 74 † | rerun | rerun | rerun |
| `K283C` | tcp | 3 | amd (E) | 600 | 150 ‡ | rerun | rerun | rerun |
| `K268` | tcp | 6 | amd (E) | 600 | 53 † | rerun | rerun | rerun |
| `K284` | tcp | 3 | amd (E) | 600 | 9 | rerun | rerun | rerun |
| `K289` | tcp | 3 | amd (E) | 600 | 8 | rerun | rerun | rerun |
| `K293` | tcp | 3 | amd (E) | 600 | 10 † | rerun | rerun | rerun |
| `K293C` | tcp | 3 | amd (E) | 600 | 20 ‡ | rerun | rerun | rerun |
| `K255` | tcp | 3 | amd (E) | 600 | 27 † | rerun | rerun | rerun |
| `K291` | tcp | 3 | amd (E) | 600 | 6 † | rerun | rerun | rerun |
| `K296` | tcp | 3 | amd (E) | 600 | 34 † | rerun | rerun | rerun |
| `K298` | tcp | 3 | amd (E) | 600 | 131 † | rerun | rerun | rerun |
| `K297` | tcp | 3 | amd (E) | 600 | 5 † | rerun | keeps | keeps |
| `K330` | tcp | 3 | amd (E) | 600 | 1 † | keeps | keeps | keeps |
| `K236` | tcp | 3 | amd (E) | 600 | 209 † | rerun | rerun | rerun |
| `Hd` | tcp | 3 | amd (E) | 600 | 66 | rerun | rerun | rerun |
| `K125` | tcp | 3 | amd (E) | 600 | 84 | rerun | rerun | rerun |
| `PN` | tcp | 3 | amd (E) | 600 | 188 | rerun | rerun | rerun |
| `RH` | tcp | 3 | amd (E) | 600 | 89 | rerun | rerun | rerun |
| `SC` | tcp | 3 | amd (E) | 200 | 150 | rerun | rerun | rerun |
| `E3` | tcp | 5 | fcstor006 (D) | 475 | 456 | rerun | rerun | rerun |
| `RN` | tcp | 3 | amd (E) | 600 | 17 | rerun | rerun | rerun |
| `SANA` | tcp | 0 | fcstor005 (C) | 900 | 815 | rerun | rerun | rerun |
| `SANT` | tcp | 0 | fcstor006 (D) | 1,200 | 1,018 | rerun | rerun | rerun |
| `Hh` | tcp | 3 | none | 3,600 | not run | NOTRUN (D122) | NOTRUN (D122) | NOTRUN (D122) |
| `Hi` | tcp | 3 | fcstor005 (C) | 3,600 | 156 † | rerun | rerun | rerun |
| `G` | tcp | 3 | amd (E) | 1,800 | 1,116 | rerun | rerun | rerun |
| `K111` | tcp | 5 | fcstor006 (D) | 7,200 | 367 | rerun | rerun | rerun |
| `ML` | tcp | 3 | amd (E) | 1,800 | 43 | rerun | rerun | rerun |
| `K106` | tcp | 3 | fcstor003 (A) | 1,300 | 1,007 | rerun | rerun | rerun |
| `LF` | tcp | 4 | amd (E) | 2,400 | 24 | rerun | rerun | rerun |
| `Q6T` | tcp | 6 | fcstor004 (B) | 3,700 | 3,147 | rerun | rerun | rerun |
| `Q6R` | rdma | 6 | fcstor005 (C) | 3,300 | 3,260 | rerun | rerun | rerun |
| `Hg` | tcp | 3 | amd (E) | 4,100 | 3,651 | rerun | rerun | rerun |
| `OT` | tcp | 3 | amd (E) | 4,800 | 2,042 | rerun | rerun | rerun |
| `Q3R` | rdma | 3 | fcstor005 (C) | 5,700 | 5,027 (rehearsal, Dec 13; was 4,525) | rerun | rerun | rerun |
| `Q3T` | tcp | 3 | fcstor004 (B) | 5,700 | 4,577 | rerun | rerun | rerun |
| `Q9T` | tcp | 9 | fcstor004 (B) | 4,800 | 2,997 | rerun | rerun | rerun |
| `Q9R` | rdma | 9 | fcstor005 (C) | 4,800 | 3,126 | rerun | rerun | rerun |
| `OR` | rdma | 3 | fcstor005 (C) | 5,650 | 3,845 | rerun | rerun | rerun |
| `DC` | tcp | 0 | none | 7,500 | 7,237 | rerun | rerun | rerun |
| `SK` | tcp | 7 | fcstor006 (D) | 16,200 | 14,600 | rerun | rerun | rerun |
| `SR` | rdma | 7 | fcstor003 (A) | 16,200 | 14,614 | rerun | rerun | rerun |
| `SIT` | tcp | 3 | amd (E) | 28,800 | 8,352 | rerun | rerun | rerun |
| `SIR` | rdma | 3 | fcstor004 (B) | 28,800 | 6,966 | rerun | rerun | rerun |

The Q3, Q6 and Q9 cells run all members on one host and one drive: they test function at that member count, not throughput scaling, and their rates must not be compared across member counts (fable, Dec 13; the rehearsal's d4 made 280,798 files on 3 members and 212,052 on 6 with the drive about 90% busy in both). Keep the member logs' stage times of every d3/d4 run until its table is written.

`OR` rdma-h01 (lostreply-2k): on fcstor004/005, lostreply-2k takes 73-89 s per rep on either c3's or today's build (c3 recorded 38 s on fcstor012): compare rate figures only within one host. Nine alternating pairs on fcstor005 ([rehearsal](c4-rehearsal-20261213.md)): today's build lost 8 of 9 (84.1 against 79.6 s); with the order reversed the result was mixed, so recorded and nothing follows (fable, Dec 13). OR's plan figure 3,845 s is c3's fast outlier; the rehearsal's 4,636 s is typical.

How the ceilings were derived (the note column of `scripts/candidate_groups.tsv`; Dec 13, for reading a crossing): `Q6R` 3,300 s is the run plan's 55 min (it passed in 2,704 s on fstor007 in the Nov 26 dry run), not candidate 3's wall rounded up; `Q3R` 5,700 s is 8% over the Nov 26 dry run's 5,284 s; `E3` 475 s is the sum of its two budget rows; `SANA` 900 s is a measured 510 s list plus a 68 s build with margin; `SR` and `SK` 16,200 s are the run plan's 4.5 h, with no passing whole run behind them. Five groups plan within 10% of their ceiling (`Q6R` 99%, `E3` 96%, `SANA` 91%, `SR` and `SK` 90%). Fable, Dec 13: a ceiling is never raised; a crossing is a red with its cause from per-test timings; `Q3R` at 5,027 s, 11% over candidate 3, is itself a finding (per-test comparison owed).

`d3-efs-load` converge (the wait after the load until `.efs stats` shows the exact file count and bytes, bound 180 s): 60.5 s in the rehearsal's Q3R against 2.1 s in candidate 3's Q3R, but candidate 3 itself took 60.5 s in Q6R and 60.7 s in Q9R, so about 60 s is normal and candidate 3's Q3R was the odd one; the catalog refreshes at most once per 60 s (an inference for the spread). Candidate 3 d3 files made and read back: Q3R 28,949, Q6R 27,829, Q9R 27,542; its d4 walls Q3R 994 s, Q6R 1,421 s, Q9R 1,162 s (no d4 counts or verify seconds kept). Every d3 and d4 run records files made, files verified and verify seconds (fable, Dec 13). The Q3R wall over candidate 3 sits in d4-progress (+426 s) and d3-efs-load (+113 s), which ran more operations in their fixed time; not a regression (fable). A ceiling crossing kills the group (FAIL, `candidate_run.py` 547-552, 463-468); d4 with `--working-set` at about 245,000 files is being measured as the tests-only answer (fable's order: (d) first; the user chooses between leaving the ceiling and a derived one only if it fails).

`K297` builds `test_reclaim` from the store sources, which K363 changes, and no `raft_host.c`. `K330` slices `rv_watch_pass`, the `rv_mark` range and two helpers from `recovery.c`; K363's two hunks there (lines 81 and 649 at the head read) fall outside every slice. Under K369 both keep: neither calls the metadata store. Its branch `claude/k369-flush-thread` (`7831b17fe`) so far holds only a WAL replay change in `src/kv`; the design keeps the work there, and names one possible `raft_host.c` call in snapshot prepare.

## test-long room (fable, Dec 14)

Check any "test-long is full" claim against this table and the output line of `tests/test_make_test_recipe.py`, not against an older sentence. Bound 1,750 s at 8 jobs.

| Entry | Seconds | State |
|---|---|---|
| devel at wave 762 | 1,620 | measured by the recipe check |
| K388 d3 model test | +5 (1,625) | in d3's branch, budget row 44 s |
| K382 | 55 | reserved |
| K392 `test_k392_mounted.py` | 41 | on claude/k392-cells: 1.25 x the larger of the eight-copies-at-once maximum (15.1 s) and the gate wall (32.1 s, intel2, 8618c8da6); budgeted gate with it 1,625 s; K392C keeps it too |
| K387 entry | the rest, about 60 | reserved, not measured |

## Groups no free host can run

| group | rows | why |
| --- | --- | --- |
| `DC` | K002 and the fuzz checks | needs 52 cores or more and `ptrace_scope=0`; only node9900 had both |
| `Hh`, 36-rank case | K018 | OpenMPI binds one rank to a core; fcstor has 24, amd 32. The 4-rank case passes |

Both need a large host Codex holds (node9900 or node9901), or stay NOTRUN.

## Cut prerequisites (fable, Dec 13)

Candidate 4 is not cut until each row below has landed and has a plan line whose group runs its cases. Until then, placeholder groups that fail on purpose stand in the plan (`MT` for K374/K376/K377: `exit 1`; `K283C` and `K293C` now hold their cases), so a cut cannot pass them; each is replaced by the real cases when they land. The dry run's "26 rows with a plan line" was counted before these rows existed.

| row | what must land first | plan line |
| --- | --- | --- |
| K342, K347, K369 | the landing chain and the K342 rerun | when each turns VERIFY |
| K374, K376, K377 | one fix: option B plus write age, the truncate stamp, explicit times (D126) | one group with the mtime cases and the XFS comparison, added when the cases land |
| K349 | the K342 fix head's seven-mount series, or a statement to the user | to rule |
| K378 | the K342 rerun's rebuild counts (fable's outcomes on the row) | none; decided by the rerun |
| D127 | d3 and d4 on a fixed count with the coverage condition (minimum = that cell's re-measure run: refreshes minus one, other counts minus 10%; counts the same for TCP and RDMA of one member count); lands only when Q3R, Q6R, Q9R, Q3T, Q6T and Q9T each have their run | none; counts, coverage figures and walls to fable before it lands |
| K383 | recovery forwards retried on transport failure, and the recovery state in `efs-mgmt status` | K383C fails until the cases land |
| K384 | fsync() waits for a background REPORT holding the file's chunk (with K347's background-holder progress record) | K384C fails until the cases land |
| san-runner | sanitizer runner runs entries in parallel (classified, slotted, every entry with its budget row; leftover-store check); then SANT and SANA re-run once in the rehearsal on their candidate hosts, and those walls become their plan figures | SANT 1,187 of 1,200 s and SANA cut at 900 s on fcstor without it |
| K382 | the times fix's own commit: no member decision reads a client clock (with K374, K376, K377) | MT fails until the cases land |
| K379 | the truncate sweep without both groups local: fix after K369, 4- and 6-member space-returns cases | K379C fails until they land |
| K033, K256 harness changes | `--transport`/`--rdma-dev`; mounts under `/tmp/efs/mounts` | existing; changed, neither run |
| lane E rehearsal | lane E (amd: unit and long groups, SC, ...) rehearsed once before the cut, as soon as amd is free of the K385 gate; any test red on devel in a candidate group is a cut item (K386, K213's k122 case) | existing groups |
| K387 | a refused dial for an additional connection never marks a member down while the mount holds an answering connection to it; connected mounts get no EIO and no degraded writes at the cap | K387C fails until the cases land |
| K388 | read() returns the bytes both writers wrote after pwrite() beside another mount's O_APPEND write(); the content case in G | K388C fails until the case is green and in G |
| K389 | the pin route (D128): bytes of a call that returned EIO never appear later, frozen member included | K389C fails until the cases land |
| K392 | the owner's write() after its own mount's chmod() 06755 returns its count, set-ID bits cleared (regression against candidate 1) | K392C fails until the non-root test lands |
| K393 | no chunk acknowledged with two of three copies while every member is up (the wait for the third reply ends on the answer, the down mark or the attempt's own budget, design on the row) | K393C fails until its red-before lands |
| K395 | hand-overs settle with six members and starved accept queues; no fsync() or close() EIO | K395C fails until its reproducer lands |
| K397 | in the sixcut starve, fsync() returns 0 or EIO within one 30 s budget, never later; no client loop retries after a no-progress end without an event for the call | K397C fails until the fix lands |
| K398 | a mount left up across a re-format never gets bytes or a size from the new cluster; every call after the restart returns the fence's errno | K398C fails until the fix lands |
| K399 | a group whose leader cannot hear from a majority for an election timeout gets a leader that commits; metadata calls to it end within one 30 s budget | K399C fails until the fix lands |
| K403 | after a give-up, a retried fsync() returns 0 and later write() and fsync() on that file store their bytes on the same mount | K403C fails until the fix lands |
| K372 | open() with O_CREAT and O_EXCL that returns -1 leaves no file; it returns only errors POSIX lists for it | K372C fails until the fix lands |
| K407 | a member whose MANIFEST cannot be opened or read in full refuses to start and every segment file is still there | K407C fails until the fix lands |
| K283, K293 cells | the cells fable asked for (leader change and restart before RETIRE; rmdir of a just-renamed directory and a cross-directory rename onto a name being unlinked) | `K283C`, `K293C` |

Ruling (fable, Dec 14, wave 725): group OR does not block the cut. Arm D on devel 39e654122, fcstor005 (24 cores, RDMA mlx5_2, load 11 to 27 at run start), leaders split 6/6/6: 18 of 18 green, 0 fsync() or close() errors of any errno, 0 REPORTs held over 30 s (longest report phase 0.489 s), 0 degraded lines. Limit: the group is green on its own hosts; K342's starvation and K393's two-of-three acknowledgements were shown only on the 8-core one-disk hosts and are not disproved by it. The cut stays blocked by the register's blocks-yes rows (among them K342, K393, K395, K388 with K386, K392, K389, K387, and K300 until its longest-call answer); the register decides, not this list. K348 stays parked.

Rule (fable, Dec 13, wave 682, after K388): a blocks-yes row is not VERIFIED on a by-hand case unless that case is in a candidate group or is run by name in the candidate run. Every by-hand case a blocks-yes row's VERIFY or VERIFIED rests on is listed and run once on current devel; reds are cut items. K211's content case goes into G.

## Runs outside the lanes (fable, Dec 13)

Rows that close outside the lanes must not be forgotten on cut day: each is listed here and on the candidate's summary page beside the lanes with PASS or FAIL. Commands, seeds and pass marks are filled in before the cut (the dry-run session drafts them).

| row | run | host | wall | started by |
| --- | --- | --- | --- | --- |
| K018 | concurrent RDMA run, serial step 1 below | fcstor012, 013, 005; client 006 | 45 min | coordinator |
| K015 | RDMA and TCP, 3 runs each, serial step 2 | fcstor012, 013, 005; mounts 003, 004 | 1 h | coordinator |
| K033 | H10 distinct hosts over RDMA, serial step 3 | members fcstor012, 013, 005; joiner 006; client 003 | about 10 min | coordinator |
| K329 | `stat()` cell, 20 runs, TCP, loaded | amd, not beside lane E | about 30 min | coordinator |
| K341 | read profile in the K342 rerun (EFS_READ_PROF=1) | intel1 | in the rerun | K342 session |
| K367 | long tier, decided by the K342 rerun | intel1 | in the rerun | K342 session |
| K255 | natural stall, disk-backed, 3 runs | fcstor006, after lane D | about 20 min | coordinator |
| K256 | create rate over RDMA, one leader against split, 6 runs each | fcstor003-005, after lanes A-C | about 15 min | coordinator |
| K283 | the batch harness under ASan and UBSan | amd, not beside lane E | 2 min | coordinator |

Walls marked "about" are estimates. No run here was started.

### Commands, seeds, pass marks

`$S` is the cut head (12 characters), `$SRC` and `$FAULTS` the two built trees of "Paths" on the host, `$B` = `/tmp/efs/bin/$S`, `$OUT` a new directory outside Git on the Mac, `$ORCD` the `orcd` wrapper. Mac commands run from the repository root; check each host out in the tracker first. Every RDMA run needs `transport rdma: rdma on <device>` from every member and mount, or it does not count. Result pages are under `docs/status/2026-12/`.

**K018** (seed 18). Result: the "Concurrent run" section of `k018-rdma-gate-20261213.md`.

```bash
EFS_SESSION_ID=<id> M3=fcstor005 CL=fcstor006 SLOT=05 SEED=18 scripts/evidence/k018/rdma_gate.sh $S c1 build start mount small packed mix compact cold scan stop
```

PASS: every step exits 0; no errno to a writer; at least 2 GiB live and 1,600 files packed; cold read 0 findings; scan 0 findings; no reclaim error counter.

**K015** (no seed). Result: `candidate-4-k015-<date>.md`.

```bash
for t in rdma tcp; do for n in 1 2 3; do R=k015-$t-$n; python3 scripts/evidence/task-gd/mk_cluster.py k015 $OUT/$R.json --transport $t --source $SRC --faults $FAULTS --store-root /data1/08/$R --mount-root /tmp/efs/mounts/$R --node fcstor012=172.16.223.66:18432 --node fcstor013=172.16.223.67:18432 --node fcstor005=172.16.223.59:18432 --mount fcstor003 --mount fcstor004; python3 scripts/qualify.py run --cluster $OUT/$R.json --out $OUT/$R --candidate $S --gates identity,topology,k15-lostreply --allow restart,turnover,remount; done; done
```

Both transports use the IPoIB addresses 172.16.223.x (the K033 TCP runs used 10.1.223.x). PASS: the `k15-lostreply` gate PASS in 6 of 6 (at least one lost reply each; the checks of [the rows plan](rdma-rows-plan-20261213.md), "Pass criteria"). `topology` reads NOTRUN, so the driver's overall verdict is NOTRUN; read the gate. Remove `/data1/08/$R` and the mount root after.

**K033** (load seed = run name). The `--transport` and `--rdma-dev` options are in the harness but have not been run, on TCP or RDMA. Result: a section in `k033-k044-addition-20261213.md`.

```bash
python3 scripts/evidence/k33/h10_distinct_hosts.py --ssh $ORCD --src $SRC --bin $B --run k033-h10-rdma --out $OUT/k033 --store-root /data1/08 --transport rdma --rdma-dev mlx5_2 --member fcstor012=172.16.223.66 --member fcstor013=172.16.223.67 --member fcstor005=172.16.223.59 --joiner fcstor006=172.16.223.60 --client fcstor003
```

PASS: exit 0 and `"verdict": "PASS"` in `result.json` (no errno, no call over the deadline, every file equal on the cold read), plus the transport lines.

**K329** (no seed; 40 `fdatasync()` writers). On amd, in `screen`, on the cut head (it holds K369 and K342, the row's "K342 rerun head"); the coordinator starts it. Result: a section in `k329-cause-20261211.md`.

```bash
cd $SRC && make -j16 all tests/faults/efsd && mkdir -p /data1/efs/runs/k329-c4 /data1/efs/mounts/k329-c4 /data1/efs/logs/$S/k329-c4 && EFS_STORE_ROOT=/data1/efs/runs/k329-c4 TMPDIR=/data1/efs/mounts/k329-c4 EFS_TRANSPORT=tcp bash scripts/evidence/k329/series.sh 20 0 40 /data1/efs/logs/$S/k329-c4/out
```

PASS: 20 of 20 print `EXIT 0` (`stat()` returns 0 and size 12288 inside 5 s). Any other run is red, and goes to fable "with the split": `scripts/evidence/k345/series.sh amd_efs 20 k329-c4-split head=$S` (stamped build, from the Mac), then on amd `python3 step2.py /data1/efs/logs/$S/k329-c4-split/out head`.

**K255** (no seed). Result: a section in `k255-packer-full-pause-20261210.md`. Three times, on the host:

```bash
cd $FAULTS && mkdir -p /data1/08/k255-nat /tmp/efs/mounts/k255-nat && EFS_STORE_ROOT=/data1/08/k255-nat TMPDIR=/tmp/efs/mounts/k255-nat python3 scripts/evidence/create-stall/create_saturation.py --seconds 300 --quota 1G --verify 4x8:1
```

A run counts only if a member's used bytes reached 1 GiB (`used_bytes_per_s`); otherwise NOTRUN: lengthen `--seconds`, never lower the quota. PASS: no `errno` but `ENOSPC`, `stuck` empty, `close` `max_ms` at most 10,000, read-back 0 wrong. An `ENOSPC` is allowed only if the members were full of data packing could not shrink: read it against `used_bytes_per_s` and `pack_counters_per_s`, which also names the site.

**K256** (no seed). `three_hosts.sh` now mounts under `/tmp/efs/mounts` (D114); not run since. It uses `mlx5_0` (25 Gb/s RoCE), where devel showed the gap (split / one leader 2.61), not the `mlx5_2` fabric. Build the tree at `~/build/k256/c4` (shared home: check the quota) with `tests/faults/efsd`. Result: a section in `k256-leader-cost-20261211.md`.

```bash
K256_BUILDS=c4 K256_STORE=/data1/08/k256-c4 bash scripts/evidence/k256/three_hosts.sh 6 $OUT/k256-rdma.jsonl fcstor003 fcstor004 fcstor005
```

The script puts the mount on member 1's host; [the rows plan](rdma-rows-plan-20261213.md) reads D117 as member or client, never both. If that applies, the script also needs a mount-host argument. `mlx5_0` was not re-checked today (the tracker names `mlx5_2` for these hosts).

PASS: median files/s split divided by one leader at most 1.2; leaders ended where asked in every run; `rdma on mlx5_0` in every member log.

**K283** (no seed). On amd. Result: a line in `k283-resolve-batch-20261211.md`. Not yet run under a sanitizer.

```bash
cd $SRC && UBSAN_OPTIONS=halt_on_error=1 CC='cc -fsanitize=address,undefined -fno-omit-frame-pointer' python3 tests/test_fin_abort_handoff.py
```

PASS: exit 0, mutants killed, no sanitizer report.

**Release-note lines, not covered** (proposed by the cells session, for fable):

- K283: `chmod()`, `utimens()` and growing `ftruncate()` while the recovery pass re-drives a publication, and after a restart of the member that itself re-drives it, have no live test. The `K283C` restart cell restarts member 1 (leader of group 0, the mount's member); the re-drive it logs is the decision sweep on member 2, which stayed up.
- K293: a `rename()` that ends aborted while another client `unlink()`s or `rmdir()`s either name has no test. Of the `K293C` cases, only `--cross` with a symlink goes red with the K293 fix removed; `--kinds dir` still passes, so `rmdir()` coverage does not guard that fix.

## RDMA rows on the cut head (fable, Dec 13)

These run on the head candidate 4 is cut from, after the last landing and before the candidate's groups start. All are on hardware RDMA (`mlx5_2`), and each host is released when its last step ends.

Serial: only six hosts with hardware RDMA are usable (fcstor003-006, 012, 013), and K018 and K015 share members. The four steps take about 2 h 35 min, so cut day is about 7 h 30 min plus builds (the [dry run](c4-plan-dryrun-20261213.md)). Commands, seeds, pass marks and result pages are in "Runs outside the lanes" above.

| order | row | members | client(s) | planned wall |
| --- | --- | --- | --- | --- |
| 1 | K018 concurrent run (full size: 8 writers, about 2.5 GiB live, 5 times rewritten, packed small files) | fcstor012, fcstor013, fcstor005 | fcstor006 | 45 min (about 35 expected, extrapolated from TCP) |
| 2 | K015 lost-reply and cold remount, RDMA and TCP, 3 runs each | fcstor012, fcstor013, fcstor005 | lossy mount fcstor003, peer mount fcstor004 | about 1 h |
| 3 | K033 H10 distinct hosts over RDMA | per K033 | fcstor hosts | short |
| 4 | K021, W119 seven mounts | fcstor012, fcstor013, fcstor005 (three, no fourth) | fcstor003, 004, 006 (mounts 3, 2, 2) | 40 min |

Not fcstor014 (down). K029 closes on the candidate's `SR` soak (D63); K015's W52 A/B is NOTRUN (D116).

## Dry checks, Dec 13

**Home file quota (ORCD, added Dec 13, wave 579).** The fcstor hosts share one NFS home (`erbmi1`). On Dec 13 it held 1,118k of its 1,125k-file hard limit, so `efs-build.sh` failed there with "Disk quota exceeded". Before any build on cut day, run `quota -s` on one fcstor host through the `orcd` wrapper. Stop if fewer than 50k files are free (the `files` column against `limit`): a source tree is about 7,000 files and a build more. Until the home is cleared, build under `/tmp/efs` on each host, not in `~/efs/src`. Clearing it is the user's call (fable holds the list). Re-read on Dec 13 after the removals: 757k of 1,125k files (368k free), 49 GB of 200 GB. Test mounts go only under `/tmp/efs/mounts` or `/data1/efs/mounts`, never under the NFS home: `fusermount -u` cannot unmount there (the setuid helper cannot enter the root-squashed home), so fcstor011's eight k210 mounts needed the user's root.

Login, checkout, libfuse and free space only; each host released after its check.

| host | login and checkout | libfuse 3.18.3 | free | paths |
| --- | --- | --- | --- | --- |
| fcstor003, 004, 005 | ok | present | `/data1/08` 7.0 T, `/tmp` 404 G or more | slots 01-14, `/data1/08` writable, `/tmp/efs/mounts` there, no daemon of ours |
| fcstor006 | ok | present | same | `/data1/08` writable; `/tmp/efs/mounts` to be created |
| amd | not checked out: held. From the Dec 12 pre-flight: `amd_efs` ok | present | `/data1` 369 G | stores and mounts accepted by the ten groups' run |
| xorinox | `xorinox_efs` ok | present | `/data1` 2.4 T | `/data1/efs/runs` writable |
| intel1, intel2 | not checked: held, and not assigned | - | - | - |

## VERIFY rows that can be gated now

"Touched by" lists the functions of the row's `src/` commits on devel that a pending change also edits, by diff hunk. Heads read: K363 `claude/k363-hash64` `b8ea356cf`; K367 `claude/k367-heartbeat` `c1763005a` (fault hooks only so far, the fix is not written); K342 has no fix head, so `k342-batching-wip` `e2b22f260` stands in for "pump and unit commit"; K345 `claude/k345-recall-priority` `dd02ea7fa`. Read the column as a lower bound. **Every "yes" below holds against these heads only: K367, K342 and K345's member side have no fix head yet, and the K329 tests build session and rights-change code and `apply_wait.h`, where K345's remaining work points. Re-check when the fix heads exist.** K369 (`src/kv`) does not change that answer: none of the four rows' tests builds `kv_lsm.c`.

| row | gate (`candidate_plan.tsv`) | touched by | result now holds? |
| --- | --- | --- | --- |
| K256 | b `G` `test_raft` | none | **yes, today's heads**: the test exercises `raft.c`, which none of the four changes |
| K335 | b `G` `test_k335_decided_lock.py` | none | **yes, today's heads** |
| K329 | b `G` `test_k329_resume`, `test_session_admission`, `test_namespace_authority`, `test_ticket_status_pair`, `test_apply_wait` | K342 (`host_wait_applied_mode`) | **yes for these five, today's heads**: they build none of the changed functions; the row's mounted behaviour is not covered |
| K343 | c, no plan command; the row owes `EFS_SAN_ONLY=tsan_tsd_destructor bash tests/sanitizer_check.sh tsan` on a toolchain that reports | none | **yes, today's heads** |
| K338 | b `G` `test_k190_cut` | K342 (`host_report_once`) | no |
| K340 | b `G` `test_k340_first_write`, `test_store_durability` | K363 | no |
| K341 | b `G` `test_k341_read_round_start.py` | K342 (`host_receive_persist`) | no |
| K344 | a `G`, `OT` | K363 | no |
| K350 | b `G` `test_store_durability` | K363 | no |
| K015 | a `OT`, `OR`, `SK`, `SR` | K363, K367 | no |
| K029 | a `OT`, `OR`, `SK`, `SR` | K363, K367 | no |
| K033 | a `Q3T`..`Q9R`, `Hd` | K363, K367, K342 | no |
| K038 | a `G`, `SC`, `Hi` | K363, K342 | no |
| K044 | a `Q3T`..`Q9R`, `Hd` | K342 | no |
| K018 | a `Hh` | no `src/` commit names the row | no: a live gate runs the changed store and pump code |
| K021 | a `Hc` | none | no: live gate, same reason |
| K183, K198 | a `SK` | no `src/` commit names the rows | no: live gate, same reason |
| K300 | a `OR` | none (`raft.c`) | no: live RDMA gate, same reason |

Gates that can run now, in one short session, if a result that may need repeating after the fix heads is wanted:

| rows | host | estimated wall (not measured) |
| --- | --- | --- |
| K256, K329, K335 | xorinox (free, 16 cores, dry-checked), after an `efs-build.sh` of the devel head | about 5 minutes |
| K343 | amd, when the K363 session releases it: the entry `tsan_tsd_destructor` needs a toolchain that reports, and amd's does | about 5 minutes |

SK in the rehearsal (Dec 13): PASS on fcstor006 in 14,594 s, all 33 of 33 events, where candidate 3's SK failed twice (the second on Dec 11) with a busy error during a clean leader stop. Most likely K298 (FIXED, merged at `516bd5691`: a refused barrier cancel was returned as ftruncate()'s result); K335 (`ce7d69666` and earlier) also changed ftruncate()'s busy handling. One pass: consistent with the fix, not proof.

SANT in the rehearsal (Dec 13): FAIL on fcstor006, 130 entries, 2 failed (data_commit, a test-stub race fixed at `bc6e2d2e4` and confirmed 0 TSan reports in 5 runs; tsan_tsd_destructor, NOTRUN scored as failed, fix pending), wall 1,187 s of the 1,200 s ceiling. Candidate 3: 124 entries, 1,018 s on node9900. Of the +169 s, the 6 new entries took 65 s and the slower host about 105 s: CPU-bound entries run about 15% slower on fcstor006 (EPYC 7402P, 24 threads) than on node9900 (meta_apply 2x, append_transaction 1.6x, pump_logging 1.35x). The runner ran mostly serially with EFS_SAN_RUN_JOBS=2 (sum of entry times about the wall); the runner change (parallel by entry with budgets.tsv slots, every entry with its own row, the 1,200 s ceiling unchanged) is the fix (fable). For reference only, not a ceiling and used by nothing: the budgets.tsv rows of 121 of the 130 entries sum to 1,925 s, plus a 31 s build, 1,956 s; those rows are plain test-long budgets at 8 jobs and loose for TSan; nine entries had no row and get one measured under their sanitizer build.

SANA in the rehearsal (Dec 13): TIMEOUT on fcstor005, cut at its 900 s ceiling (wall 910 s), no FAIL line; 139 of 142 ASan entries passed; not run: k109_stalled_member, k106_accept_starved, stop_blocked_stderr, which must show a verdict in the re-run after the san-runner change. ASan build 125 s; entries 686 s, 62 s from 5 entries new since candidate 3. Candidate 3: 815 s on node9900, 137 entries. Ceiling unchanged (fable).
