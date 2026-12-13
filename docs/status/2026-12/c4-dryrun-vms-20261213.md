# Candidate 4 dry run on the VMs (Dec 13)

Purpose: the S2 check before candidate 4: does each lane's group build, start its cluster under D114 with the private libfuse, and reach its first case. **No verdicts**; no product result is taken from it.

- **Commit:** `080e2c70a8efc42d563e2a5ab48acce9d029a030`, `git archive` trees `SRC` and `FAULTS` (`EFS_FAULTS=1`), built on xefs2 with that id as `EFS_GIT_ID`, copied to xefs3. `libfuse 3.18.3 io_uring=no` (`/data1/efs/libfuse/3.18.3`).
- **Hosts:** xefs2 and xefs3 (x86_64, Fedora 42, 2 CPUs, 2 GB, stores on xfs under `/data1/efs/runs/c4dry`, mounts under `/data1/efs/mounts/c4dry`), TCP over loopback. xefs1 was held by another session, so `efs-build.sh` (its group's build host) was not used. efs1-3 (aarch64, 1 GB) were not used.
- **Method:** each group in its own `candidate_run.py` attempt with every ceiling lowered to 240 s as a cutoff. A cut group reads FAIL or NOTRUN from the driver; that is the dry run's cut, not a product result.

## Results

"Lane" is the [run book](candidate-4-runbook-20261213.md)'s.

| lane | group | host | built | cluster up | first case | fault found | fix |
| --- | --- | --- | --- | --- | --- | --- | --- |
| E | `Ha` | xefs2 | yes | yes | passed, 18 s | none | - |
| E | `Hb` | xefs3 | yes | yes | passed, 18 s | none | - |
| E | `Hc` | xefs2 | yes | yes | not runnable on VMs: seven mounts | run once against that rule: `dir_many_files` over 75 s on all 7 mounts, 220 other cases pass on each | - |
| E | `He` | xefs3 | yes | yes | passed, 25 s | none | - |
| E | `K252` | xefs2 | yes | yes | passed, 26 s | none | - |
| E | `K272` | xefs3 | yes | yes | passed, 11 s | none | - |
| E | `K273` | xefs2 | yes | yes | passed, 6 s | none | - |
| E | `K280` | xefs3 | yes | yes | passed, 4 s | none | - |
| E | `K283` | xefs2 | yes | yes | passed, 80 s | none | - |
| E | `K268` | xefs3 | yes | yes | passed, 34 s | none | - |
| E | `K284` | xefs2 | yes | yes | passed, 19 s | none | - |
| E | `K289` | xefs3 | yes | yes | passed, 7 s | none | - |
| E | `K293` | xefs2 | yes | yes | passed, 8 s | none | - |
| E | `K255` | xefs3 | yes | yes | passed, 17 s | none | - |
| E | `K291` | xefs2 | yes | yes | passed, 5 s | none | - |
| E | `K296` | xefs3 | yes | yes | passed, 33 s | none | - |
| E | `K298` | xefs2 | yes | yes | passed, 119 s | none | - |
| E | `K297` | xefs3 | yes | - (unit binary) | passed, 3 s | none | - |
| E | `K330` | xefs2 | yes | - (unit binary) | passed, 0 s | none | - |
| E | `K236` | xefs3 | yes | yes | passed, 163 s | none | - |
| E | `Hd` | xefs2 | yes | yes | passed, 67 s | none | - |
| E | `K125` | xefs3 | yes | yes | passed, 183 s | none | - |
| E | `PN` | xefs2 | yes | yes | passed, 185 s | none | - |
| E | `RH` | xefs3 | yes | yes | passed, 168 s | first try: `symlink-replay-client` not built (run book gap) | run book |
| E | `SC` | xefs2 | yes | yes | repetitions passing when cut at its own 200 s ceiling | its own 200 s ceiling ran out (not the dry-run cut); not investigated | - |
| D | `E3` | xefs3 | yes | yes | passed, 214 s | none | - |
| E | `RN` | xefs2 | yes | yes | passed, 50 s | first try: `symlink-replay-client` not built (run book gap) | run book |
| C | `SANA` | xefs3 | yes | - | no: NOTRUN | host: no ASan runtime for gcc on the VM | - |
| D | `SANT` | xefs2 | yes | - | no: NOTRUN | host: no TSan runtime for gcc on the VM | - |
| - | `Hh` | - | - | - | - | not runnable: `ior` and MPI only on ORCD | - |
| C | `Hi` | - | - | - | - | not runnable: `ior` and MPI only on ORCD | - |
| E | `G` | xefs3 | yes | yes | unit commands running (5 of 1,100), cut | cut left a FUSE mount under `/data1/efs/mounts` | `04c5f53e7` |
| D | `K111` | xefs2 | yes | yes | rounds recorded, cut | none | - |
| E | `ML` | xefs3 | yes | yes | cluster mounted, cut | cut left a FUSE mount under `/data1/efs/mounts` | `04c5f53e7` |
| A | `K106` | xefs2 | yes | yes | 6 repetitions rc 0, cut | cut left a FUSE mount under `/data1/efs/mounts` | `04c5f53e7` |
| E | `LF` | xefs3 | yes | yes | passed, 38 s | none | - |
| B | `Q6T` | xefs2 | yes | yes | gates passing, cut | cut left `efs-fuse` and mounts under `/data1/efs/mounts` | `04c5f53e7` |
| C | `Q6R` | - | - | - | - | not runnable: RDMA hardware | - |
| E | `Hg` | xefs3 | yes | yes | cluster up, soak running, cut | cut left a FUSE mount under `/data1/efs/mounts` | `04c5f53e7` |
| E | `OT` | xefs2 | yes | yes | 2 repetitions passed, cut | cut left a FUSE mount under `/data1/efs/mounts` | `04c5f53e7` |
| C | `Q3R` | - | - | - | - | not runnable: RDMA hardware | - |
| B | `Q3T` | xefs3 | yes | yes | gates passing, cut | cut left `efs-fuse` and mounts under `/data1/efs/mounts` | `04c5f53e7` |
| B | `Q9T` | xefs2 | yes | yes | 9 members up, gates passing, cut | cut left `efs-fuse` and mounts under `/data1/efs/mounts` | `04c5f53e7` |
| C | `Q9R` | - | - | - | - | not runnable: RDMA hardware | - |
| C | `OR` | - | - | - | - | not runnable: RDMA hardware | - |
| - | `DC` | - | - | - | - | not runnable: 52 cores | - |
| D | `SK` | xefs3 | yes | yes | not runnable on VMs: warm-up | run once: working-set warm-up over 180 s on 2 CPUs, 2 GB; not investigated | - |
| A | `SR` | - | - | - | - | not runnable: RDMA hardware | - |
| E | `SIT` | xefs2 | yes | yes | 3 repetitions passed, cut | cut left a FUSE mount under `/data1/efs/mounts` | `04c5f53e7` |
| B | `SIR` | - | - | - | - | not runnable: RDMA hardware | - |

No kernel out-of-memory line was logged on either VM.

## Faults

1. **Driver, fixed (`04c5f53e7`).** The sweep after a group looked for processes and FUSE mounts only under `--dir` and `TMPDIR`; under D114 the mounts are under `/data1/efs/mounts/<run>`. After a cut, `efs-fuse` processes and mounts stayed. Red-before: `test_the_d114_mount_directory_is_a_root`; after the fix the `Q6T` cut on xefs2 logged two `LEFTOVER killed` lines and left nothing.
2. **Run book, fixed.** It did not say to build the fault clients; with only `tests/faults/efsd` and `fullwait-client`, `RN` and `RH` stopped with `SETUP: ... symlink-replay-client is not built`. Built, both pass.
3. **Hosts, not fixed.** The xefs VMs have no ASan or TSan runtime (`SANA`, `SANT`). `Hc` (seven mounts) should not have been run on a VM; it and `SK` ran out of time on 2 CPUs, not investigated. No limit was raised.

## Repeat

```bash
C=080e2c70a8efc42d563e2a5ab48acce9d029a030
git archive $C | ssh xefs2 "mkdir -p /data1/efs/src/${C:0:12} && tar -xf - -C /data1/efs/src/${C:0:12}"
# the same into ${C:0:12}-faults; then in each tree on the VM (add EFS_FAULTS=1 in the faults tree):
#   scripts/deploy-libfuse.sh
#   EFS_GIT_ID=$C EFS_GIT_DESCRIBE=$C EFS_GIT_BRANCH=candidate make -j2 all efsd efs-fuse efs-mgmt \
#       tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client
COMMIT=$C bash scripts/evidence/c4/vm_dry_run.sh Ha Hc        # on the VM; any group names
```

Run it in a screen (`SCREENDIR=$HOME/.screen`). Clean up by removing `/data1/efs/runs/c4dry` and `/data1/efs/mounts/c4dry`. The runs used an earlier copy of the script that also counted kernel out-of-memory lines; the committed one was run once (`K330`, PASS). On xefs2 the trees were built in two `make` calls (`all efsd efs-fuse efs-mgmt`, then `tests/faults/efsd tests/faults/fullwait-client`), and `symlink-replay-client` was added after `RN` and `RH` stopped.

## Limits

One run per group on 2-CPU VMs. Not run: the six RDMA groups, `DC`, `Hh`, `Hi`. A group cut at 240 s was checked only as far as its log and mounts show.
