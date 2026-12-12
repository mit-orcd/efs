# One writer, stock `49b127718` against devel `1291d6e48`

**Verdict: PASS**: devel is not slower. On fcstor005 it is about 7% faster; on amd the two are equal, but amd's one disk limits both. Dec 12, for [K339](../k/K339.md) (one-writer rate) and the candidate 4 freeze. No fix, no bisect, no row changed. This says nothing about the Codex agent's fixture (0.115 GiB/s on `4f25c5c2a`, orcd-mini): that commit is in devel but was not built here.

**In POSIX terms:** one program `write()`s 1 GiB in 1 MiB calls to a new file and calls `fsync()`. Every call returned success and the bytes read back through a fresh mount matched (SHA-256) in all 20 runs.

## Setup

- Workload, both arms: three members and one mount on one host, TCP over loopback, 4 stores per member, `--quota 3G`, `--writers 8`, untraced, plain buffered `write()` (no `O_DIRECT`), default mount options. Both metadata groups led by node 1 and the writer's mount on node 1, checked before and after the writes in every run. One 1 MiB random buffer written 1,024 times, as in [the K340 driver](../../../tests/measure/k340_one_writer.py).
- One harness (devel's `tests/`) for both arms; only `efsd`, `efs-fuse` and `efs-mgmt` differ. Product `efsd`, not the fault build.
- Order old, new, old, new, ... , five pairs per host. Rate = 1 GiB / (first `write()` to the return of `fsync()`).
- fcstor005: 24 CPUs, 250 GB, RHEL 9.8 (5.14.0-687.39.1), one KCD6XLUL7T68 NVMe per store (`/data1/02`..`/data1/13`, XFS), mounts under `/tmp/efs/mounts/`. Idle before the series.
- amd: 32 CPUs, 119 GB, Ubuntu 26.04 (7.0.0-44), all 12 stores on one Samsung 980 PRO (`/data1`, XFS). 100 writes of 1 MiB, each followed by `fdatasync()`, averaged 8.9 ms.

`efs-fuse --version` (libfuse line identical on all four: `libfuse 3.18.3 io_uring=no`):

| host | arm | build | sha256 efsd / efs-fuse (first 16) |
|---|---|---|---|
| fcstor005 | old | `v0.3.2-pre-alpha-10368-g49b127718-owp` | `5648b3084f575e6c` / `a9401e9f5048d42a` |
| fcstor005 | new | `v0.3.2-pre-alpha-10524-g1291d6e48-owp` | `66b673669e55649e` / `cc43634944dc07aa` |
| amd | old | `v0.3.2-pre-alpha-10368-g49b127718-owp` | `68e2c9888ef2121f` / `c894bae88a3333e4` |
| amd | new | `v0.3.2-pre-alpha-10524-g1291d6e48` | `ab41526da0339732` / `9702c17de18de2b4` |

(`-owp` is only a build-directory suffix; the sources are the named commits.)

## Results

GiB/s, and `write()` p50 / p95 in ms:

| pair | fcstor005 old | fcstor005 new | new - old | amd old | amd new | new - old |
|---|---|---|---|---|---|---|
| 1 | 0.5657 (0.52 / 6.25) | 0.5863 (0.49 / 5.58) | +0.0206 | 0.0539 (0.17 / 22.2) | 0.0541 (0.19 / 7.0) | +0.0002 |
| 2 | 0.5359 (0.51 / 5.97) | 0.5780 (0.50 / 5.55) | +0.0421 | 0.0560 (0.19 / 5.6) | 0.0558 (0.18 / 12.7) | -0.0002 |
| 3 | 0.5407 (0.52 / 5.94) | 0.5817 (0.53 / 5.43) | +0.0410 | 0.0552 (0.17 / 23.5) | 0.0529 (0.18 / 22.5) | -0.0023 |
| 4 | 0.5440 (0.51 / 5.65) | 0.5863 (0.52 / 5.55) | +0.0423 | 0.0551 (0.21 / 4.4) | 0.0544 (0.21 / 8.0) | -0.0007 |
| 5 | 0.5525 (0.51 / 5.73) | 0.5802 (0.53 / 5.16) | +0.0277 | 0.0520 (0.17 / 27.1) | 0.0561 (0.22 / 6.7) | +0.0041 |
| **median** | **0.5440** (0.51 / 5.94) | **0.5817** (0.52 / 5.55) | **+0.0410** | **0.0551** (0.17 / 22.2) | **0.0544** (0.19 / 8.0) | **-0.0002** |

"Differs" means all five paired differences have one sign and the two arms' ranges do not overlap (a rule chosen with the numbers in hand, not before). fcstor005 meets it (old 0.536-0.566, new 0.578-0.586); amd does not.

## Where a write waits

Medians per arm, from what each build already logs in the rated runs:

| | fcstor005 old | fcstor005 new | amd old | amd new |
|---|---|---|---|---|
| `write()` loop, s | 1.651 | 1.550 | 15.86 | 15.66 |
| final `fsync()`, s | 0.172 | 0.163 | 2.55 | 2.50 |
| longest `write()`, ms | 58 | 70 | 2,821 | 2,646 |
| buffer admission refusals (`dcache-pressure` lines) | 138 | 128 | 66 | 63 |
| REPORTs (`report-split` lines, three members) | 15 | 15 | 26 | 25 |
| REPORT `finish_ms`, summed | 277 | 250 | 9,580 | 9,109 |

- The fcstor005 gain is almost all in the `write()` loop (-0.10 s of -0.11 s).
- Member PUT time (`iostats` line, printed once mid-run at differing operation counts, so only rough): node 1 p50 2.6-7.4 ms old, 3.2-5.6 ms new on fcstor005.
- PUT-queue wait and ticket-check time are not in these logs. Opt-in counters exist ([phase metrics](../../how-it-works/metrics.md)); no run with them was made, since devel is not slower.
- The cause of the 7% is not attributed. K340 (skip the per-root `access()` walk) is one of the changes between the commits; no run isolated it.

## Limits

- One host per cluster, loopback TCP: no network, no RDMA. The absolute rate is not the two-host figure.
- amd's `write()` p95 is bimodal (about 5 or 22 ms) in both arms, so its 22.2 against 8.0 ms medians are not a difference.
- amd cannot show a CPU or protocol difference of this size: at 0.05 GiB/s the disk is the wait.
- Five pairs, one file size, one writer. Nothing about many writers or `read()`.

## Reproduce

```sh
# on the Mac, hosts checked out in the tracker; a detached worktree per commit
git worktree add --detach /tmp/owp-old 49b127718
git worktree add --detach /tmp/owp-new 1291d6e48
EFS_SESSION_ID=<id> scripts/efs-build.sh --suffix owp /tmp/owp-old <host>
EFS_SESSION_ID=<id> scripts/efs-build.sh --suffix owp /tmp/owp-new <host>
# copy scripts/evidence/one-writer-pair/ into the new commit's source tree on the host, then there:
scripts/evidence/one-writer-pair/series.sh 49b127718951-owp 1291d6e48db9-owp 5 OUTDIR
# fcstor: prefix with BIN_ROOT=/tmp/efs/bin MOUNT_ROOT=/tmp/efs/mounts LOG_ROOT=/tmp/efs/logs
#         DRIVES="02 03 04 05 06 07 08 09 10 11 12 13"
```

The driver is `scripts/evidence/one-writer-pair/run.py`. `series.sh` needs `~/bin/edelete` and removes each run's store and mount directories; `OUTDIR` and `LOG_ROOT/<id>/owp-*` are left for reading and removed by hand. It uses ports 18900-18999. For this run, fcstor003 (group A's build host) was held by another session, so fcstor005's row in `scripts/build-groups.tsv` named itself as build host for the two builds, then was restored. The amd devel build was made with `scripts/efs-build.sh 1291d6e48 amd` (no suffix). Raw logs were not kept.
