# Candidate 4 run book: groups on today's hosts (Dec 12)

A plan, not a result. It places the 50 groups of [`scripts/candidate_groups.tsv`](../../../scripts/candidate_groups.tsv) on the hosts the tracker offers on Dec 12, so that no host runs two groups at once. Nothing here was started for it; the only checks are listed under "Path checks". Operator steps and the driver's rules stay on the [instructions page](../2026-11/candidate-run-instructions-20261130.md) and the [driver page](../2026-11/candidate-run-driver-20261124.md).

## Before the freeze

- The frozen commit must carry the `EFS_MOUNT_ROOT` harness change of the [pre-flight branch](candidate-4-preflight-20261212.md). Without it, every mount of a run whose work directory is under `/data1/NN` lands there, not under `/tmp/efs/mounts/<run>/` (D117).
- Re-read the tracker (`/api/q/free-hosts`, `/api/held`) at the start. fcstor003 is held by another Claude session now, fcstor005 and amd are free, fcstor004 is held by the pre-flight.
- amd has not run a candidate's long groups here; keep it quiet (candidate 3's Hc failed on a loaded amd).
- ior is built at `$HOME/efs-tools/ior-4.0.0-ompi/` on the ORCD shared home (fcstor only). amd needs its own build for `Hi` (MPI on amd not checked), or run `Hi` on a fcstor lane at its end.

## Lanes

Planned walls use candidate 3's figures (SK 14,600 s, a whole 4 h soak; 60 s for groups it did not have). They are the whole run if the walls repeat: about 5.8 h. The one large uncertainty is `SIR`: 6,966 s in candidate 3, 14,049 s in candidate 2, ceiling 28,800 s. At the higher figure lane B takes about 7.5 h.

| lane | host | groups, in this order | planned wall |
| --- | --- | --- | ---: |
| A | fcstor003 | SR Q6R Q9R | 21,000 s (5.8 h) |
| B | fcstor004 | SIR Q3R OR Q3T | 19,913 s (5.5 h) |
| C | fcstor005 | SK Q6T Q9T | 20,744 s (5.8 h) |
| D | amd | SIT Hg OT G SANT K106 SANA E3 K111 Ha Hb Hc He K252 K272 K273 K280 K283 K268 K284 K289 K293 K255 K291 K296 K298 K297 K330 K236 Hd K125 PN RH SC RN Hi ML LF | 20,467 s (5.7 h) |


RDMA groups (A and B, and nothing else) need a hardware RDMA device and mounts on the same host. That is fcstor003-006 under D117; fcstor006 is Codex's, fcstor011-013 are servers only. amd and the efs VMs have soft RoCE, which is for functional tests only.

## Paths

| host | store (`EFS_STORE_ROOT`) | mounts | scratch and attempt `DIR` | other settings |
| --- | --- | --- | --- | --- |
| fcstor003-005 | `/data1/08/<run>` | `/tmp/efs/mounts/<run>/` (`EFS_MOUNT_ROOT=/tmp/efs/mounts`) | `DIR` under `/tmp/efs/mounts/<run>/`; for the `qualify.py` groups (`Q6T`, `Q6R`, `Q3R`, `Q3T`, `Q9T` and `Q9R`) `DIR` under `/data1/08/<run>` | libfuse `~/efs/libfuse/3.18.3`; `EFS_FUSE_PREFIX` and `LD_LIBRARY_PATH`; RDMA: `--rdma-dev mlx5_2` (check which device is active), `--rdma-ip` its address |
| amd | `/data1/efs/runs/<run>` | `/data1/efs/mounts/<run>/` (by `tests/store_root.mount_path`) | `/data1/efs/runs/<run>` | login `amd_efs`; libfuse `/data1/efs/libfuse/3.18.3`; `/data1` 370 GB free |

`qualify.py` refuses a `--work` outside `/data1/efs/runs/<run>` or `/data1/NN`, so on fcstor the attempt directories of `Q6T`, `Q6R`, `Q3R`, `Q3T`, `Q9T` and `Q9R` cannot be under `/tmp`.

Build each host's `SRC` and `FAULTS` trees from `git archive` with `EFS_GIT_ID` and `EFS_GIT_DESCRIBE`; fcstor takes under 1 minute per tree pair. `scripts/efs-build.sh` needs the group A build host (fcstor003) checked out and builds no `FAULTS` tree, so the pre-flight built both trees by hand.

## Groups

The ceiling is the groups file's and is not to be raised.

| group | transport | members | host | ceiling s | candidate 3 wall s |
| --- | --- | ---: | --- | ---: | --- |
| Ha | tcp | 3 | amd (lane D) | 600 | 11 |
| Hb | tcp | 3 | amd (lane D) | 600 | 11 |
| Hc | tcp | 3 | amd (lane D) | 600 | 62; 62 s on node9901 (452 s FAIL on amd under load); pre-flight 55 s on fcstor003 |
| He | tcp | 3 | amd (lane D) | 600 | 14 |
| K252 | tcp | 3 | amd (lane D) | 600 | 31 |
| K272 | tcp | 3 | amd (lane D) | 600 | 67 |
| K273 | tcp | 3 | amd (lane D) | 600 | 7 |
| K280 | tcp | 3 | amd (lane D) | 600 | 4 |
| K283 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K268 | tcp | 6 | amd (lane D) | 600 | not in candidate 3 |
| K284 | tcp | 3 | amd (lane D) | 600 | 9 |
| K289 | tcp | 3 | amd (lane D) | 600 | 8 |
| K293 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K255 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K291 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K296 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K298 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K297 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K330 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| K236 | tcp | 3 | amd (lane D) | 600 | not in candidate 3 |
| Hd | tcp | 3 | amd (lane D) | 600 | 66 |
| K125 | tcp | 3 | amd (lane D) | 600 | 84 |
| PN | tcp | 3 | amd (lane D) | 600 | 188 |
| RH | tcp | 3 | amd (lane D) | 600 | 89 |
| SC | tcp | 3 | amd (lane D) | 200 | 150 |
| E3 | tcp | 5 | amd (lane D) | 475 | 456 |
| RN | tcp | 3 | amd (lane D) | 600 | 17 |
| SANA | tcp | 0 | amd (lane D) | 900 | 815 |
| SANT | tcp | 0 | amd (lane D) | 1,200 | 1,018 |
| Hh | tcp | 3 | none free (see the last list) | 3,600 | not run; 4-rank case 17 s, 36-rank case needs 36 cores |
| Hi | tcp | 3 | amd (lane D) | 3,600 | not run; pre-flight 156 s |
| G | tcp | 3 | amd (lane D) | 1,800 | 1,116 |
| K111 | tcp | 5 | amd (lane D) | 7,200 | 367 |
| ML | tcp | 3 | amd (lane D) | 1,800 | 43 |
| K106 | tcp | 3 | amd (lane D) | 1,300 | 1,007 |
| LF | tcp | 4 | amd (lane D) | 2,400 | 24 |
| Q6T | tcp | 6 | fcstor005 (lane C) | 3,700 | 3,147 |
| Q6R | rdma | 6 | fcstor003 (lane A) | 3,300 | 3,260 |
| Hg | tcp | 3 | amd (lane D) | 4,100 | 3,651 |
| OT | tcp | 3 | amd (lane D) | 4,800 | 2,042 |
| Q3R | rdma | 3 | fcstor004 (lane B) | 5,700 | 4,525 |
| Q3T | tcp | 3 | fcstor004 (lane B) | 5,700 | 4,577 |
| Q9T | tcp | 9 | fcstor005 (lane C) | 4,800 | 2,997 |
| Q9R | rdma | 9 | fcstor003 (lane A) | 4,800 | 3,126 |
| OR | rdma | 3 | fcstor004 (lane B) | 5,650 | 3,845 |
| DC | tcp | 0 | none free (see the last list) | 7,500 | 7,237 |
| SK | tcp | 7 | fcstor005 (lane C) | 16,200 | 2,473; 2,473 s is the failed run; a whole run is about 14,600 s (4 h) |
| SR | rdma | 7 | fcstor003 (lane A) | 16,200 | 14,614 |
| SIT | tcp | 3 | amd (lane D) | 28,800 | 8,352 |
| SIR | rdma | 3 | fcstor004 (lane B) | 28,800 | 6,966; 14,049 s in candidate 2 |

## Path checks

`qualify.py --plan` records commands without checking the work path, and `candidate_run.py --dry` only lists commands, so neither shows a refusal. What is established:

| host | checked how | result |
| --- | --- | --- |
| fcstor004 | the pre-flight's `SK` run | store `/data1/08`, mounts under `/tmp/efs/mounts`: accepted |
| fcstor005 | the pre-flight's `Q6T`, `Hi`, `Hh` | accepted; `Q6T` mounts under `/tmp/efs/mounts/pfq6t` with the harness change |
| fcstor003 | the pre-flight's `Hc` | accepted |
| amd | `tests/store_root.refusal()` and `mount_path()` over `ssh amd_efs`, read only, no directory made | no refusal; mounts map to `/data1/efs/mounts/<run>` |

Not checked: every other group's own command on any host (RDMA groups, `SIT`, `SIR`, `SR`, `G`, `SANA`, `SANT` in particular), and any command on amd.

## Groups no free host can run

One question for the user: **may candidate 4 use one of the Codex-held large hosts (node9900 or node9901, 192 cores) for a few hours, or do these stay NOTRUN?**

| group | rows | why |
| --- | --- | --- |
| `DC` | K002 and the fuzz checks | needs 52 cores or more and `ptrace_scope=0`; only node9900 had both |
| `Hh`, its 36-rank case | K018 | OpenMPI binds one rank to a core, so 36 ranks need 36 cores; fcstor has 24. The 4-rank case passes there. node9900, node9901 and fstor007 are large enough, all held by Codex |

`SC` (ceiling 200 s, cut at it on fstor007 in candidate 2, 150 s on node9900 in candidate 3) is placed on amd; whether it fits there is not known.
