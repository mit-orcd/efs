# Candidate run: operator instructions (Nov 30)

What an operator needs for the real Stage 2 run, in one place. The driver's rules (verdicts, ceilings, combine) stay on the
[driver page](candidate-run-driver-20261124.md); the findings behind these steps are on the
[readiness page](stage2-readiness-20261129.md). Nothing on this page is evidence. In the Nov 30 rehearsals (build
`442c86344`) two of its commands ran as written, their directories filled in: the section 4 line on the `SK` soak of
fcstor012 (it printed `PASS NOTRUN 8 True 0`) and `--combine` on the `OT` and `OR` attempts of fcstor003. The others have
not run as written here.

## 1. Hosts

| | TCP attempt | RDMA attempt |
| --- | --- | --- |
| host | 52 cores or more (group `DC`; K002 is NOTRUN below that) | `mlx5_0` port ACTIVE with an IPv4 address |
| also | `--copy-to` on another filesystem than `DIR` (`DC` passes only with a verified copy) | `--rdma-dev`, `--rdma-ip` |

Both, before the start:

- Idle: no `efsd` or `efs-fuse` of any user, no other build or test. `ss -lntu` shows nothing on 17430 to 17435, 27432 or
  27433, and `/proc/sys/net/ipv4/ip_local_port_range` starts above 27433.
- `DIR`, `TMPDIR` and both trees on a local disk, never the NFS home (`efsd` refuses the store). `TMPDIR` is a fresh XFS
  directory used by this attempt only: the driver does not set it, it kills processes that name it, and `G` answers K016
  and K087 NOTRUN without XFS.
- `/dev/fuse`, `fusermount3`, Python 3.9 or newer.
- **One attempt per host at a time.** Several groups use the same literal ports (`K125` and `OT` both use 19500).
- `Hh` and `Hi`: `scripts/evidence/k18/ior_hard.py` drives OpenMPI. The groups pass
  `--ior $HOME/efs-tools/ior-4.0.0-ompi/bin/ior`; build it once with `scripts/evidence/ior/build_ior.sh` (see its header,
  tarball hash on the [Nov 24 baseline](ior-scaling-baseline-20261124.md)). `Hh` needs 36 cores or more: OpenMPI binds one
  rank to a core and its second case runs 36. They keep the default
  `--mpivars /usr/mpi/gcc/openmpi-5.0.10rc2.2605121430/bin/mpivars.sh`. Both paths must exist. The IOR of section 5 is a
  different (MPICH) build.
- **Known source of false wrong reads on el9 hosts** (kernel 5.14; the [K010](../k/K010.md) fork limitation, how
  [K144](../k/K144.md) arose): `scripts/d4_progress.py`, run by gate `d4-progress` of the Q cells (rows K147, K157,
  K173), still forks while one of its threads reads a mount, so a read can return old bytes in part of a page. A wrong
  read it reports there may be this: the driver's verdict stands, keep the log and the bytes for the coordinator. Until
  changed, `tests/live/gc_reclamation.py --replication-pressure` and `tests/live/nfs_publication_stress.py` pointed at a
  mount do the same; no group runs either of them that way. The shared test harness no longer does (wave 171, so build
  from `de6538f3d` or later).
- `Hb` needs no namespace. The groups file (and the `k05-partition` own run) passes no `--partition`, so
  `partition_client.py` partitions by SIGSTOP. Only a hand run with `--partition netns`, which no group makes, re-executes
  itself under `unshare -rnm` and needs unprivileged user, network and mount namespaces with veth and FUSE (TCP only).

## 2. Build

Two trees from `git archive SHA`: `SRC`, and `FAULTS` with `EFS_FAULTS=1` added to the same `make` line.

```bash
EFS_GIT_ID=SHA EFS_GIT_DESCRIBE=SHA EFS_GIT_BRANCH=candidate make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client
```

`efsd --version` in both trees must name `SHA`; the driver refuses otherwise. Without `tests/faults/fullwait-client` in
`FAULTS` the `K102` repetitions of `OT` end `SETUP: <path> is not built` with exit 1 (a FAIL).

## 3. Start

Export in the shell that starts the driver: `TMPDIR`; `EFS_FUSE_PREFIX` (the libfuse prefix; `make_test_summary.sh`, which
`G` runs, falls back to `/data1/efs/deps/libfuse`); and `LD_LIBRARY_PATH=$EFS_FUSE_PREFIX/lib64` when that libfuse is
private. Start in `screen` with `SCREENDIR=$HOME/.screen`. One `DIR` (empty or absent, outside Git) is one attempt.

```bash
python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp --copy-to COPY
```

```bash
python3 scripts/candidate_run.py --src SRC --faults FAULTS --sha SHA --dir DIR --transport rdma --rdma-dev mlx5_0 --rdma-ip RDMA_IP
```

These run every group of their transport, the 4 hour soaks (`SK`, `SR`) and the 8 hour runs (`SIT`, `SIR`) included.

### Running part of the plan (`--skip`)

`--groups X` selects the **rows** that name `X` and then runs every group of those rows. To run only `X`, skip all others
and read the `--dry` output first: only the wanted groups may show `run`.

```bash
SKIP=$(awk -F'\t' -v g=X '!/^#/ && NF>1 && $1!="group" && $1!=g {printf "%s%s", s, $1; s=","}' scripts/candidate_groups.tsv)
python3 scripts/candidate_run.py --dry --groups X --skip "$SKIP" --src SRC --faults FAULTS --sha SHA --dir DIR --transport tcp
```

A second attempt of a group takes a new `DIR`. Join the attempts at the end; a FAIL cannot be ignored.

```bash
python3 scripts/candidate_run.py --combine DIR1 DIR2
```

## 4. K183 and K198: manual disposition (D68)

Both rows read **NOTRUN** in the tables, by design: the 4 hour soak cannot judge a memory trend
([D68](../decisions.md): the two 12.5 hour runs are their evidence, together with the cap check every candidate soak makes
on each mount process). The coordinator records them by hand. Check the TCP soak:

```bash
python3 -c 'import json,sys;r=json.load(open(sys.argv[1]));m=r["rss"];c=[x for x in m["judged"] if x["role"].startswith("client")];print(r["verdict"],m["verdict"],len(c),all(x["cap_mib"] is not None and x["peak_mib"]<=x["cap_mib"] for x in c),sum(x["verdict"]=="FAIL" for x in m["judged"]))' DIR/sk/o/result.json
```

The disposition applies only to `PASS NOTRUN n True 0` with `n` of 1 or more (`PASS PASS n True 0` needs none). A memory
`FAIL`, a mount without a cap (`False`) or a failed soak is not covered by D68: the rows keep the tool's verdict. Record the
printed line, the attempt directory and "D68" next to the two NOTRUN rows.

## 5. Step IOR: throughput rises with the member count (D48, D60 question 9)

No group, row or plan line runs this; it is a step of its own on an idle host, once over TCP and once over RDMA. `SRC` is
the production tree of section 2. IOR 4.0.0 and its MPI launcher are those of
[`scripts/evidence/ior/README.md`](../../../scripts/evidence/ior/README.md). The harness refuses any inherited `EFS_*`
variable (unset `EFS_FUSE_PREFIX`; keep `LD_LIBRARY_PATH`). Add `--rdma-dev mlx5_0 --tag rdma` for RDMA, with another `OUT`.
`--port-base` (default 18900) takes up to nine consecutive ports.

```bash
env -u EFS_FUSE_PREFIX python3 scripts/evidence/ior/ior_scaling.py run --tree SRC --ior $HOME/efs-tools/ior-4.0.0/bin/ior --mpiexec $HOME/anaconda3/bin/mpiexec --work /tmp/efs-ior-work --out OUT --tag tcp --members 3,6,9 --runs 3 --np 16 --mounts 4 --easy-b 2g --hard-s 4000
```

```bash
python3 scripts/evidence/ior/ior_scaling.py summarize --out OUT
```

**Pass rule.** `summarize` prints one line per category (easy write, easy read, hard write, hard read). PASS needs `rule met`
in **all four categories on each transport**: at least 3 valid runs per size, and the median higher at each step (3 to 6,
6 to 9) by more than the larger run-to-run spread (max minus min) of the two sizes. `rule not met` is a finding with its own
K row (D48). `NOT ENOUGH RUNS` is not a pass: rerun the invalid cells with `--resume`. The command exits 0 whatever the
verdict, so read the table. D48 also asks that the 3-member cluster, not the clients, be the limit; the
[Nov 25 baseline](ior-scaling-baseline-20261124.md) did not show that and did not meet the rule over TCP. State how the
limit was shown; without it the result does not show D48.
