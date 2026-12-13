# Candidate 4 run book: groups on today's hosts (Dec 13)

A plan, not a result. It replaces the [Dec 12 run book](candidate-4-runbook-20261212.md). No cluster was started for it. Operator steps and the driver's rules stay on the [instructions page](../2026-11/candidate-run-instructions-20261130.md) and the [driver page](../2026-11/candidate-run-driver-20261124.md).

**Candidate 4 is cut after [K363](../k/K363.md), [K369](../k/K369.md), [K367](../k/K367.md), [K342](../k/K342.md) and [K345](../k/K345.md) land, so no group runs twice.** K363 changes the store format, the wire and the client; K369 moves the metadata store's flush to its own thread and changes its on-disk format (numbered WAL files; old and new code refuse each other's stores); K367 and K342 change the member's pump and unit commit. A result taken before them does not carry over (table below).

## Hosts on Dec 13

Shared hosts: fstor007 is shared with codex-2 (mount client only, tracker checkout), node9900 and node9901 with codex-1 (its orcd-mini cluster); none is used here.

| host | state | use here |
| --- | --- | --- |
| fcstor003-006 | free; RDMA `mlx5_2`, 24 cores, mounts allowed (D117) | lanes A-D; every RDMA group |
| amd | held by the K363 session; that session ends before the cut | lane E |
| intel1, intel2 | held by the K342 and K367 sessions | spare after the cut: 8 cores, 15 GB, no wall measured |
| fcstor012, fcstor013 | free; servers only, no mounts | none: each group runs members and mounts on one host |
| fcstor007-010, fstor007, node9900, node9901 | held by Codex | not used |
| fcstor011 | free since Dec 13 (the user removed its 8 stale k210 mounts as root); servers only under D114 | RDMA rows (K021) and spare servers |
| fcstor014, fcstor015 | down | not used |

Read `/api/q/free-hosts` and `/api/held` again before the start.

## Lanes

No host runs two groups. Start each lane as one attempt per transport with `--skip`, as the [dry run](c4-plan-dryrun-20261213.md) shows: `--groups X` selects every row naming X and runs all of their groups, and one `--transport` skips the other's groups. Walls are candidate 3's, or the Dec 12 pre-flight's where marked † in the table; they are not predictions for a changed build.

| lane | host | groups, in this order | planned wall |
| --- | --- | --- | ---: |
| A | fcstor003 | SR K106 | 15,621 s (4.3 h) |
| B | fcstor004 | SIR Q3T Q9T Q6T | 17,687 s (4.9 h) |
| C | fcstor005 | Q3R Q6R Q9R OR SANA Hi | 15,727 s (4.4 h) |
| D | fcstor006 | SK SANT E3 K111 | 16,441 s (4.6 h) |
| E | amd | SIT Hg OT G Ha Hb Hc He K252 K272 K273 K280 K283 K268 K284 K289 K293 K255 K291 K296 K298 K297 K330 K236 Hd K125 PN RH IN SC RN ML LF | 16,596 s (4.6 h) |

- The whole run is about 4.9 h (lane B). `SIR` took 6,966 s in candidate 3 and 14,049 s in candidate 2. Run it as lane B's own attempt, and start `Q3T`, `Q9T` and `Q6T` on whichever of A, C or D ends first if `SIR` is still running then: the run stays near 5 to 5.5 h.
- `SANA`, `SANT`, `G`, `E3`, `K125` and `SC` took their candidate 3 walls on node9900 (192 cores). On 24 or 32 cores `G` (ceiling 1,800 s, was 1,116 s) and `SANT` (1,200 s, was 1,018 s) are the closest to their ceilings, and `SC` (200 s, was 150 s). A ceiling is never raised; a group cut at it is reported as cut.
- `SC` ran past its own 200 s ceiling in the [VM dry run](c4-dryrun-vms-20261213.md) (2 CPUs), with its repetitions passing. In the real run, compare its wall with candidate 3's before reading a FAIL from the ceiling. Fable, Dec 13: open nothing for it now, and do not raise the ceiling.
- `Hc` (seven mounts) stays on amd in lane E. There its three members share one NVMe (`/data1` on nvme1n1); no mount-capable host under D114 has a device per member. Candidate 3 passed it there in 62 s. A `dir_many_files` timeout on amd is read against the disk's utilisation and candidate 3's wall before any verdict, and the 75 s stays. On intel1, seven mounts on one NVMe time `dir_many_files` out in 3 of 7 runs on plain devel ([K342](../k/K342.md), wave 549); intel1 is not used for seven-mount groups in this candidate (fable, Dec 13).
- If amd is not free at the start, spread lane E over A-D: 82,072 s over four hosts, about 5.7 h. `SANA` and `SANT` have not run on fcstor.
- `Hi` is on a fcstor lane because `ior` 4.0.0 is built only there (D119, `$HOME/efs-tools/ior-4.0.0-ompi/`).

## Paths

| host | source | binaries, logs, scratch | store (`EFS_STORE_ROOT`) | mounts |
| --- | --- | --- | --- | --- |
| fcstor003-006 | `~/efs/src/<commit>` | `/tmp/efs/{bin,logs,runs}/...` | `/data1/NN`, one slot the run owns | `/tmp/efs/mounts/<run>/` (`EFS_MOUNT_ROOT=/tmp/efs/mounts`) |
| amd | `/data1/efs/src/<commit>` | `/data1/efs/{bin,logs,runs}/...` | `/data1/efs/runs/<run>` | `/data1/efs/mounts/<run>/` |

- The attempt `DIR` of the `qualify.py` groups (`Q6T`, `Q6R`, `Q3R`, `Q3T`, `Q9T`, `Q9R`) must be under `/data1/NN` or `/data1/efs/runs/<run>`: it refuses a `--work` elsewhere.
- Login: `amd_efs`; ORCD only through the `orcd` wrapper.
- libfuse 3.18.3 private: `scripts/deploy-libfuse.sh` on the host, then `scripts/efs-build.sh <commit> <host>...` with `EFS_SESSION_ID`. The `FAULTS` tree is a second `git archive` tree built with `EFS_FAULTS=1`: `efs-build.sh` makes none.
- `efs-build.sh` builds four binaries only. Before the run, build in **both** trees with the candidate's `EFS_GIT_ID`, `EFS_GIT_DESCRIBE` and `EFS_GIT_BRANCH=candidate` ([instructions](../2026-11/candidate-run-instructions-20261130.md)): `make all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client`, adding `EFS_FAULTS=1` in the faults tree. Without them `RN` and `RH` stop with `SETUP: ... is not built`.
- The frozen commit must carry `tests/store_root.py`'s `EFS_MOUNT_ROOT` (`53ea6c8eb`, on devel).

## Groups

**Decided Dec 13 (the user):** [K370](../k/K370.md) is deferred to alpha 1.3 and is not in candidate 4; today's client behaviour stays. [K351](../k/K351.md) option 1 (fragment identity in the file name, 64 KiB files) is alpha 1.2 and not in candidate 4.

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
| `K268` | tcp | 6 | amd (E) | 600 | 53 † | rerun | rerun | rerun |
| `K284` | tcp | 3 | amd (E) | 600 | 9 | rerun | rerun | rerun |
| `K289` | tcp | 3 | amd (E) | 600 | 8 | rerun | rerun | rerun |
| `K293` | tcp | 3 | amd (E) | 600 | 10 † | rerun | rerun | rerun |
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
| `Q3R` | rdma | 3 | fcstor005 (C) | 5,700 | 4,525 | rerun | rerun | rerun |
| `Q3T` | tcp | 3 | fcstor004 (B) | 5,700 | 4,577 | rerun | rerun | rerun |
| `Q9T` | tcp | 9 | fcstor004 (B) | 4,800 | 2,997 | rerun | rerun | rerun |
| `Q9R` | rdma | 9 | fcstor005 (C) | 4,800 | 3,126 | rerun | rerun | rerun |
| `OR` | rdma | 3 | fcstor005 (C) | 5,650 | 3,845 | rerun | rerun | rerun |
| `DC` | tcp | 0 | none | 7,500 | 7,237 | rerun | rerun | rerun |
| `SK` | tcp | 7 | fcstor006 (D) | 16,200 | 14,600 | rerun | rerun | rerun |
| `SR` | rdma | 7 | fcstor003 (A) | 16,200 | 14,614 | rerun | rerun | rerun |
| `SIT` | tcp | 3 | amd (E) | 28,800 | 8,352 | rerun | rerun | rerun |
| `SIR` | rdma | 3 | fcstor004 (B) | 28,800 | 6,966 | rerun | rerun | rerun |

`K297` builds `test_reclaim` from the store sources, which K363 changes, and no `raft_host.c`. `K330` slices `rv_watch_pass`, the `rv_mark` range and two helpers from `recovery.c`; K363's two hunks there (lines 81 and 649 at the head read) fall outside every slice. Under K369 both keep: neither calls the metadata store. Its branch `claude/k369-flush-thread` (`7831b17fe`) so far holds only a WAL replay change in `src/kv`; the design keeps the work there, and names one possible `raft_host.c` call in snapshot prepare.

## Groups no free host can run

| group | rows | why |
| --- | --- | --- |
| `DC` | K002 and the fuzz checks | needs 52 cores or more and `ptrace_scope=0`; only node9900 had both |
| `Hh`, 36-rank case | K018 | OpenMPI binds one rank to a core; fcstor has 24, amd 32. The 4-rank case passes |

Both need a large host Codex holds (node9900 or node9901), or stay NOTRUN.

## Runs outside the lanes (fable, Dec 13)

Rows that close outside the lanes must not be forgotten on cut day: each is listed here and on the candidate's summary page beside the lanes with PASS or FAIL. Commands, seeds and pass marks are filled in before the cut (the dry-run session drafts them).

| row | run | host | wall | started by |
| --- | --- | --- | --- | --- |
| K018 | concurrent RDMA run, serial step 1 below | fcstor012, 013, 005; client 006 | 45 min | coordinator |
| K015 | RDMA and TCP, 3 runs each, serial step 2 | fcstor012, 013, 005; mounts 003, 004 | 1 h | coordinator |
| K033 | H10 distinct hosts over RDMA, serial step 3 | fcstor hosts per K033 | to fill | coordinator |
| K329 | separate run, to fill | to fill | to fill | to fill |
| K341 | read profile in the K342 rerun (EFS_READ_PROF=1) | intel1 | in the rerun | K342 session |
| K367 | long tier, decided by the K342 rerun | intel1 | in the rerun | K342 session |

## RDMA rows on the cut head (fable, Dec 13)

These run on the head candidate 4 is cut from, after the last landing and before the candidate's groups start. All are on hardware RDMA (`mlx5_2`), and each host is released when its last step ends.

| order | row | members | client(s) | planned wall |
| --- | --- | --- | --- | --- |
| 1, in parallel | K018 concurrent run (full size: 8 writers, about 2.5 GiB live, 5 times rewritten, packed small files) | fcstor012, fcstor013, fcstor005 | fcstor006 | 45 min (about 35 expected, extrapolated from TCP) |
| 1, in parallel | K015 lost-reply and cold remount, RDMA and TCP | the K015 harness's own, on fcstor003-004 | fcstor003-004 | about 1 h |
| 1, in parallel | K033 H10 over RDMA | with the K015 hosts, after K015 | fcstor003-004 | short |
| 2, after K018 | K021, W119 seven mounts | fcstor011-013; if fcstor011 is still blocked by its stale mounts, a host from 003-006 freed by K015 | the remaining three of 003-006 (mounts 3, 2, 2; the result says so) | 40 min |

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
