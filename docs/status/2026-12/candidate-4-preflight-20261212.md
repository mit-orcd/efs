# Candidate 4 pre-flight on devel `4f25c5c2a` (Dec 12)

**A pre-flight, not a candidate: no K row or ledger verdict comes from it.** It runs on current devel the groups candidate 3 failed or did not run, to find failures before the freeze ([candidate 3 TCP](candidate-3-tcp-20261210.md), [soak rerun](candidate-3-soak-rerun-20261211.md)). The [candidate 4 run book](candidate-4-runbook-20261212.md) maps all groups to hosts.

## Results

| group | rows | verdict | host | group wall |
| --- | --- | --- | --- | ---: |
| `SK`, TCP soak | K015, K029, K183, K198 | **PASS**, 33 events, every acknowledged write exact | fcstor004 | 14,597 s |
| `Q6T`, with `a13-node-addition` | K033, K044 | **PASS**, 19 gates | fcstor005 | 3,307 s |
| `Hc`, seven POSIX suites over TCP | K021 | **PASS**, seven suites rc 0 in 51 s, seven clean stops | fcstor003 | 55 s |
| `Hc` on efs2 | K021 | NOTRUN, host limit | efs2 | 0 s |
| `Hi` | K038 | **PASS**, `ior` hard 8 ranks over 2 mounts, 1,075 MiB | fcstor005 | 156 s |
| `Hh` | K018 | NOTRUN for the 36-rank case, host limit (the driver prints FAIL); 4-rank case PASS, 537 MiB in 17 s | fcstor005 | 21 s |

- **Commit:** `4f25c5c2a5fa897658ff3faf0bf47af83b8a6c41`, which carries the K341 fix. Devel moved to `95ec64ee8` and later during the run; `git diff 4f25c5c2a 8060624f6 -- src include scripts tests` is empty, so the newer head has the same code. The tech lead notes that K341's read-round change may be narrowed after a possible fast-disk slowdown now being checked: `SK` speaks to the `EBUSY` question, not to the final form of that code.
- **Binaries:** `efs-fuse 4f25c5c2a-pf (branch preflight)`, second line **`libfuse 3.18.3 io_uring=no`** on every host that ran a group (fcstor003, 004, 005, efs2). Two trees per host (`SRC`, and `FAULTS` with `EFS_FAULTS=1`) from `git archive`, gcc 11.5.0 (fcstor) with `EFS_FUSE_PREFIX=/home/erbmi1/efs/libfuse/3.18.3`.
- **Environment:** each group a private cluster on one host, TCP over loopback, `O_DIRECT`, quotas as each script sets them. fcstor: RHEL 9.8, 24 cores, stores under `/data1/08`, mounts under `/tmp/efs/mounts` (D117). efs2: Fedora 42 aarch64, 4 cores, 1.9 GB RAM, 20 GB `/data1`.

## `Hc` on efs2

`efsd` refused to start: `Storage quota 16.00 GiB exceeds safe maximum 6.84 GiB; refusing startup`. The group asks 16 GiB per member and efs2's `/data1` has 12 GB free. Nothing was tested. The plan had named efs2; the group ran on fcstor003 instead.

## `Hh`

The driver reads FAIL: the harness raised `FileNotFoundError` on the file the 36-rank write should have made. OpenMPI refuses to start 36 ranks on 24 cores (`A request was made to bind that would require binding processes to more cpus than are available`, reproduced with `mpirun -np 36 --host localhost:36 /bin/true`), so no system call of the file system was made. No host with 36 cores or more was available (node9900, node9901 and fstor007 are Codex's). Harness note, not fixed: `scripts/evidence/k18/ior_hard.py` reads the file's size before it looks at the `mpirun` exit status, so the refusal shows as a traceback.

## SK

`SK` PASS, rc 0, 14,597 s (04:28:20Z to 08:31:35Z), 7 members, 2 mounts, TCP, seed 12345, daemon stores under `/data1/08/pfsk`, mounts, run output and temporary files under `/tmp/efs/mounts/pf-sk/`.

- All 33 scheduled events completed: 23 clean server stops, 4 server crashes, 4 client kills, 2 member adds.
- Driver's reason: "every acknowledged current version and append exact on both mounts; protection/recovery bounds passed; RSS NOTRUN". 512 files; no `foreign` `efsd` process on the host at the end.
- **The candidate 3 `EBUSY` did not happen.** The node logs hold 6 voluntary group 0 leader step-downs: 05:09:26, 05:49:26, 05:59:26, 06:49:26, 08:09:26 (five scheduled clean stops) and 08:31:34 (teardown). The 05:09:26 one is the clean stop at 2,400 s of load; candidate 3 first failed at 2,470 s. No `ftruncate()` error stopped the workload.
- Memory trend (part of K183, K198): NOTRUN, the judge needs 12 h of load and the run has 4; both mounts stayed under their cap (peak 199.3 MiB, cap 823.2 MiB). The driver still marks K183 and K198 PASS, with that note.
- K015, K029 and K043 read NOTRUN in the driver's table only because their other groups (`OT`, `OR`, `SR`) were skipped; their `SK` part is PASS. K298 has no `SK` column (its groups are `G` and `K298`, not run here): this soak is the field check of its fix, not its row result.

## ior

Before this run no host had an `ior` (`command -v ior` empty; no MPI modules on the fcstor hosts). The user then allowed a build (D119). Built on fcstor005 with `scripts/evidence/ior/build_ior.sh` into `$HOME/efs-tools/ior-4.0.0-ompi/` (ORCD shared home, kept):

- ior 4.0.0, tarball `https://github.com/hpc/ior/releases/download/4.0.0/ior-4.0.0.tar.gz`, sha256 `510b7d4ad0f287375848121aa5a1f9842db077c1d81ad0dde738e96255298158` (the value recorded on the [Nov 24 baseline](../2026-11/ior-scaling-baseline-20261124.md));
- MPI: Open MPI 5.0.10rc2 from `/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430`, gcc 11.5.0;
- installed `ior` sha256 `5b4858343216942033a053921b2a9c8ffb011433bac55771f3666cfdb442c9e7`.

## Harness change on this branch

On a numbered slot the harnesses put their mounts inside the run's store directory. `EFS_MOUNT_ROOT`, when set, now maps `/data1/NN/<run>/X` to `$EFS_MOUNT_ROOT/<run>/X` (`tests/store_root.mount_path` and the two shell copies of the rule, in the k14 and k05 scripts). Unset, nothing changes. `tests/test_qualify_driver.py` failed on devel (`/data1/07/r/w` returned unchanged) and passes with the change, both on fcstor005. `Q6T` ran with it; its mounts were under `/tmp/efs/mounts/pfq6t`. The other groups ran the unchanged tree.

Candidate 3's `a13-node-addition` refusal of a `/data1/efs` layout is fixed on devel (`d560ffdc7`); here the gate ran on fcstor and tested the growth 3 to 4 to 5 members.

## Repeat it

On a booked host with a `git archive` of the commit extracted twice (`src`, `faults`) and built as on the [candidate 3 TCP page](candidate-3-tcp-20261210.md#repeat-it):

```sh
export EFS_STORE_ROOT=/data1/08/<run> TMPDIR=/tmp/efs/mounts/<run>/tmp EFS_MOUNT_ROOT=/tmp/efs/mounts
export EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3 LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib64:$HOME/efs/libfuse/3.18.3/lib
cd <src>
SKIP=$(awk -F'\t' -v g=SK '!/^#/ && NF>1 && $1!="group" && $1!=g {printf "%s%s", s, $1; s=","}' scripts/candidate_groups.tsv)
python3 scripts/candidate_run.py --sha <commit> --src <src> --faults <faults> --dir <new attempt dir> --transport tcp --skip $SKIP
```

Put `g=` the wanted group (`Q6T`, `Hc`; `Hh` and `Hi` together by excluding both). `<attempt dir>` is under `/tmp/efs/mounts/<run>/`, or under `/data1/08/<run>` for `Q6T`. Run it in `screen` with `SCREENDIR=$HOME/.screen`; do not run `screen -wipe` on another fcstor host, the directory is shared. Clean up with `~/bin/edelete --force --delete` on the run's own directories.

## Evidence and limits

- Raw captures were removed after this summary; the hashes below identify the `SK` record. `sk/o/result.json` sha256 `5e3d7b14258c47ddd9fd84af578f1db12344c6bdb034ec0adc67064e4920e00f`, `sk/o/timeline.jsonl` sha256 `1681861fd6f3b443ecc9798b14b160428b1f7cdaeb79005fba0bb1a2ebf4ca94`.
- One run of each group on one host; all members on one host, loopback, SIGKILL or clean stops, not power loss.
- `Q6T`'s rows read NOTRUN in the driver's table because other groups were skipped in the attempt; the group itself is PASS.

## Ten never-run groups (pre-flight, no verdict)

Dec 12, plan revision 6, item E. amd (32 cores, TCP, one host), devel `97972c434ac6a249b31711043fd20d95b49bdf24`, each group once, no retry; 14:50Z to 14:59:31Z. No FAIL, no refused path, no harness defect.

| group | result | group wall |
| --- | --- | ---: |
| `K283` | ran to the end, rc 0: three operations (grow, chmod, utimens) PASS | 74.5 s |
| `K268` | ran to the end, rc 0: 1 round: stop beside a hung leader under 10 s, no call succeeded | 53.1 s |
| `K293` | ran to the end, rc 0: 2 of 2 rename-then-unlink cells PASS | 9.5 s |
| `K255` | ran to the end, rc 0: `close()` returns once room can be made | 26.7 s |
| `K291` | ran to the end, rc 0: startup-signal regression PASS | 5.6 s |
| `K296` | ran to the end, rc 0: dead rights holder named, fencing it frees `stat()` | 34.4 s |
| `K298` | ran to the end, rc 0: 20 clean leader stops, 4,190 overwrites, no `ftruncate()` error | 131.3 s |
| `K297` | ran to the end, rc 0: inode and segment proof-lock cases ok | 5.2 s |
| `K330` | ran to the end, rc 0: watch cells PASS | 0.2 s |
| `K236` | ran to the end, rc 0: all four commands: three print 0 wrong runs, `--fenced-resume-late` exited 0; the mapped-writer cells did not run (below) | 209.3 s |

- **Binaries:** `v0.3.2-pre-alpha-10561-g97972c434`, **`libfuse 3.18.3 io_uring=no`** (`/data1/efs/libfuse/3.18.3`, library sha256 `e7b362f15fb978260ff908f549b71aad0aa08b2fbc81a2cd5338918acb27bd4f`). `SRC` from `scripts/efs-build.sh 97972c434ac6 amd`; `FAULTS` a second `git archive` tree built by hand with `EFS_FAULTS=1`, because `efs-build.sh` makes none.
- **Stores, all ten groups:** `/data1/efs/runs/c4ten-97972c434ac6/` on xfs, `/dev/nvme1n1` at `/data1`; **no stripe unit** (`xfs_info`: `sunit=0 swidth=0`). Mounts under `/data1/efs/mounts/c4ten-97972c434ac6/`. No `foreign` `efsd` process at any group's end.
- **`K236` mapped writers:** `mmap(MAP_SHARED)` returned `ENODEV` in all four sharing states, so the script printed `MMAP writer cells NOTRUN`. That is the published limit P1, as recorded on [K236](../k/K236.md), not a new failure.
- **Driver rows:** `K283`, `K268`, `K298` and `K236` read NOTRUN in `results.tsv` only because their `G` unit tests were not run here; their own group is PASS.
- **Repeat:** the `candidate_run.py` command above with `SKIP` set to every group but these ten.
- `results.tsv` sha256 `e78f67d35234906d2c7c730a3a7b3995afe0de47e4c9f9742199ae81317f0393`, `groups.tsv` sha256 `4d11ecd1494e8433be404b38e8595ebbe362af3e55c5c88853ecc4c9e19a950c`; raw logs removed after this summary.
- **`ior_hard.py`:** it now checks `ior`'s exit code first. With a stub `ior` that exits 1 (3 members, 4 ranks), devel ended in `FileNotFoundError` and the fix prints `VERDICT K18 FAIL ... write rc=1: ior: refused: ...`.
