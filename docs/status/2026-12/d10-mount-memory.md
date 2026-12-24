# D10 mount memory and CPU by files visited

Tracker #812, queue 152. **PASS** for the creation, walk, and observation protocol through 1,000,000 cumulative zero-byte files. The results describe one shared-host run..

## Fixture

Stock source `89c55a73d17ebae23c13c6f7a76d553185191f9f`. The shared build was at `/home/erbmi1/efs/src/89c55a73d17e-astra`, with private libfuse 3.18.3. All hosts had identical hashes for `efsd`, `efs-fuse`, `efs-mgmt`, and `scripts/client.sh`. Management printed `Versions: MISMATCH` alongside missing Git metadata for each member. The binary hashes directly establish identity.

| Member | TCP endpoint | XFS device | Store |
| --- | --- | --- | --- |
| fcstor003 | 10.1.223.57:24310 | /dev/nvme12n1 | /data1/13/d10-mount-memory-812b |
| fcstor006 | 10.1.223.60:24311 | /dev/nvme13n1 | /data1/13/d10-mount-memory-812b |
| fcstor007 | 10.1.223.61:24312 | /dev/nvme5n1 | /data1/13/d10-mount-memory-812b |

One drive per member. RHEL 9.8, kernel 5.14.0-687.39.1.el9_8, EPYC 7402P and 250 GB host memory per tracker. The members used default automatic quotas of 4.53, 4.68, and 4.75 TiB and reported direct I/O on for backing storage. The client used the stock mount arguments and no direct-I/O option was supplied to POSIX mdtest. All three grants were shared. One mount on fcstor003 at `/tmp/efs/mounts/d10-mount-memory-812b`. A single run supplies no run-to-run spread.

## Method

Start the seed with `EFS_TRANSPORT=tcp ./efsd --init-cluster "$addr" "$store" "$store"`, then `./efsd "$addr" "$store" --discovery-port 0`. Start the followers with `EFS_TRANSPORT=tcp ./efsd --join 10.1.223.57:24310 --listen "$addr" "$store" --discovery-port 0`. The seed listens before the followers start. Check `./efs-mgmt status 10.1.223.57:24310` for exactly three healthy members, both metadata leaders and full 2+1 protection before mounting.

On fcstor003 use `EFS_TRANSPORT=tcp` and set both `TMPDIR` and `PRTE_MCA_prte_tmpdir_base` inside the screen to `/home/erbmi1/orcd/scratch/efs/d10-mount-memory-812b/tmp/fcstor003`. From the shared build root run `scripts/client.sh 10.1.223.57:24310 /tmp/efs/mounts/d10-mount-memory-812b`. Use one Open MPI 5.0.10rc2 rank pinned to one core and installed IOR mdtest 4.0.0. For cohorts 1, 2, and 3, use new parents `cohort-1`, `cohort-2`, and `cohort-3` under the mount and set `items` to 100, 900, and 9000.

```sh
/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430/bin/mpirun \
  --stdin none --map-by core --bind-to core -np 1 \
  /home/erbmi1/efs-tools/ior-4.0.0-ompi/bin/mdtest \
  -a POSIX -F -C -w 0 -b 100 -z 1 -L -I "$items" \
  -i 1 -f 1 -l 1 --warningAsErrors -d "$cohort"
LC_ALL=C find "$cohort" -type f -exec stat --printf '%s %n\n' -- {} +
```

Aggregate the stat stream by parent directory and require size zero, exactly 100 parents, and exactly `items` regular files in each. Each walk visits only its new cohort. Leave all test files in place. Enforce a three-hour cap and at least 25% free bytes and inodes per drive. Project remaining use at four times the larger of 64 KiB or observed bytes per file and four times the larger of one or observed backing inodes per file.

Collect the empty-mount baseline, then sample immediately after create, immediately after walk, and after 600 seconds without mount workload. Record UTC wall-clock timestamps per host, mount and member `VmRSS` from `/proc/PID/status`, mount user plus system ticks divided by `CLK_TCK`, and unique established TCP socket FDs attributed to the mount PID from `ss -Htnp state established`. Verify process continuity with PID and start ticks. Report incremental bytes per new file by differencing consecutive cohort outcomes at the same checkpoint and dividing by the number of files added. The first cohort uses the empty-mount baseline.

## Observations

| Step | Files | Leaves | Mount RSS (KiB) | TCP FDs | CPU total (s) | CPU Δ (s) | Member RSS 003/006/007 (KiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| baseline | 0 | 0 | 3,988 | 3 | 0.00 | 0.00 | 13,928/13,932/11,948 |
| create1 | 10,000 | 100 | 14,916 | 10 | 2.30 | 2.30 | 27,224/27,080/24,648 |
| walk1 | 10,000 | 100 | 15,532 | 10 | 3.20 | 0.90 | 27,216/29,152/24,644 |
| idle1 | 10,000 | 100 | 15,532 | 3 | 3.23 | 0.03 | 27,572/29,312/25,244 |
| create2 | 100,000 | 200 | 53,440 | 9 | 23.94 | 20.71 | 34,720/35,868/32,292 |
| walk2 | 100,000 | 200 | 54,312 | 5 | 31.77 | 7.83 | 61,704/35,896/31,812 |
| idle2 | 100,000 | 200 | 54,312 | 3 | 31.81 | 0.04 | 61,584/35,872/31,812 |
| create3 | 1,000,000 | 300 | 306,284 | 12 | 244.39 | 212.58 | 52,880/49,384/44,764 |
| walk3 | 1,000,000 | 300 | 322,796 | 4 | 317.04 | 72.65 | 52,664/105,228/44,768 |
| idle3 | 1,000,000 | 300 | 322,796 | 3 | 317.10 | 0.06 | 52,648/104,884/44,768 |

| Cumulative files | Post-create mount RSS Δ B/new file | Post-walk mount RSS Δ B/new file | Idle mount RSS Δ B/new file |
| ---: | ---: | ---: | ---: |
| 10,000 | 1119.03 | 1182.11 | 1182.11 |
| 100,000 | 438.32 | 441.23 | 441.23 |
| 1,000,000 | 287.68 | 305.48 | 305.48 |

Sample delays measured against the completion timestamps on fcstor003.

- create1 ended 1798083473.059841728, client sampled 4.200s later
- walk1 ended 1798083485.117888476, client sampled 5.730s later
- idle1 client sample 606.116s after walk
- create2 ended 1798084357.424209524, client sampled 3.400s later
- walk2 ended 1798084408.967548286, client sampled 4.499s later
- idle2 client sample 605.238s after walk
- create3 ended 1798087710.311284262, client sampled 7.863s later
- walk3 ended 1798088289.165669550, client sampled 3.508s later
- idle3 client sample 603.826s after walk

Observed third-stage wall times were create3 2691.835 s and walk3 523.613 s. Earlier samples preceded the K520 checkout at 04:08 UTC. At 04:33:55 UTC the tracker no longer showed that reservation, before the third create finished.

| Third-stage sample | fcstor003 UTC | K520 shared reservation | Other shared reservations near sample |
| --- | --- | --- | --- |
| create3 | 2026-12-24T04:48:38+00:00 | Absent | D173 standalone start, K423 fix, K433 fix, K485/K482 fix |
| walk3 | 2026-12-24T04:58:12+00:00 | Absent | D173 standalone start, K423 fix, K433 fix |
| idle3 | 2026-12-24T05:08:12+00:00 | Absent | K433 fix |

## Evidence and teardown

The first staging attempt at `/home/erbmi1/orcd/scratch/efs/d10-mount-memory-812` returned empty capacity output before member launch. The corrected run staged a separate worker file and checked its nonempty byte count, SHA-256, Bash syntax, and three parsed drive and scratch baselines. The seed readiness predicate initially attempted to query membership before the first followers could join. The corrected check confirmed the same seed was listening. The initial three-member status sampled formation in progress. The single authorized repeat checked the existing PIDs, stores and executable, then confirmed the exact three-member roster, both leaders and full protection. No verification restart was used.

Remote worker and logs are retained in `/home/erbmi1/orcd/scratch/efs/d10-mount-memory-812b/run.sh` and `/home/erbmi1/orcd/scratch/efs/d10-mount-memory-812b/logs`. Local sample and control evidence is in `/Users/mike/Documents/Codex/2026-12-23/efs-discovery-d10/work/run-evidence-fresh`.

The same mount and all three member processes retained their PID and process start tick across every sample. During the final create a K520 shared cluster hold joined on fcstor003. The original controller stopped on the shared hold before Astra confirmed that observation should continue. The same active create was then observed to completion without a second create or mount. Tracker replies #5814, #5815, and #5817 record the interruption and resumption. Shared load is an uncontrolled variable.

The mount was stopped from a screen with the same TMPDIR using `scripts/client.sh stop /tmp/efs/mounts/d10-mount-memory-812b`. The three identity-verified members exited after SIGTERM. The final tracker query reported no D10 holds. The three private stores, cohort files and logs were retained. Inspect `capacity.*` and `watch-capacity.*` in the local evidence directory for the recorded free-space and backing allocation checks.

| Evidence | SHA-256 |
| --- | --- |
| `efsd` | `32680b186be0ff5a7e315314652ddebdf7d7d1e5173bfa7fef47c766d2b804e0` |
| `efs-fuse` | `80d9d77b80030da3972262cf3fb9c2d6b12a1e6a6d586611de3e7ad4e7de8336` |
| `efs-mgmt` | `f5d8beab0793ebb8196a9f061a37ff075055ad0dda60268c13c23c12035a0c84` |
| `scripts/client.sh` | `fc4fcccebdfcb4c036d79d4ffade99b3dfde441b22539d24b130a1bd7c45693e` |
| Remote staged worker (`run.sh`, 4733 bytes) | `2319c95d6793764f81edf1cbac1d823b0214077b95727aa3d17895fd7c0dcc03` |
| Local `remote-SHA256SUMS`, hashes for the retained remote worker and logs | `367106ec4464eaca129d2be170631971115f11395a9bebebef34253e9b9db37f` |
| Local `SHA256SUMS`, hashes for the retained sample and control evidence | `80d12388ab512cfd355c9ef01e95952ff02986e2401238f595c60d80e7d8c60b` |
