# K31 hardware RDMA mount qualification

[Tracker #756](http://127.0.0.1:8765/ui/board/756) · 2026-12-23 · **PASS**

The `k31-rdma-mount` qualification gate runs in the RDMA variants of the
3-, 6- and 9-member matrix entries (Q3R, Q6R and Q9R). It checks active
hardware RDMA, two distinct EFS mounts, and the live session-leading
`efs-fuse` processes configured for strict RDMA. On an explicit run without
an active hardware device the cell reports NOTRUN with a reason. TCP
qualification omits this RDMA-only entry.

## Fixture and identity

- Source and embedded build ID
  `dd1d97565902a5c2ad099ac0804ff68da6b45a56`, the devel head at build start.
  Devel advanced during preparation. The differences through hardware launch
  were documentation. The test and suite scripts were overlaid on that build.
- RHEL 9.8, client `fcstor003`; members `fcstor007` / `172.16.223.61:31756`,
  `fcstor008` / `172.16.223.62:31756`, and `fcstor011` /
  `172.16.223.65:31756`. Each member used 1 GiB quota on its local XFS
  store. Before mounting, status showed 3/3 members up, both metadata groups
  led and full 2+1 protection.
- Strict hardware RDMA on `mlx5_2` (active InfiniBand). Both client logs
  recorded `RDMA transport up segmented-v1 on mlx5_2`. The two FUSE clients
  forked as PIDs 1808122 and 1808157. The probe used ordinary buffered POSIX
  calls and build-default packing and command policy.
- Existing private libfuse 3.18.3. Build command:
  `make -j8 EFS_GIT_ID="$head" EFS_GIT_DESCRIBE="$head" EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" efsd efs-fuse efs-mgmt`.

| Binary | SHA-256 |
| --- | --- |
| efsd | `6e5eaedf8fdb1d236306285ca223e94052ce7f947c942c02ab612a10addbda2a` |
| efs-fuse | `37b0fcee20f6e0980ed1875269c05272fe4abac667c3b7e0508b5050efc9e27b` |
| efs-mgmt | `0143f89f97773a6fb2516f956d6f6cf370e77dfa2702349ed30e92cba8efea6e` |

## Reproduction

Use tracker-granted cluster holds, an authorized fresh store on each member,
and a unique port and mount root. The retained `k31-launch.sh`,
`k31-member.sh` and `k31-client.sh` contain the screen commands, exact member
launches and mount procedure for this run. Start the seed with
`efsd ADDR STORE --quota 1G --discovery-port 0` and the other members with
`efsd --join SEED --listen ADDR STORE --quota 1G --discovery-port 0`.
From the built tree on the client, mount from the seed and the first peer
with `scripts/client.sh ADDR MOUNT` and strict RDMA in the environment.
Use two daemonized mounts, then run the suite entry against the explicit
cluster description and repeat the cell eight ways for timing.

```sh
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 TMPDIR="$run/tmp"
python3 scripts/qualify.py run --cluster "$run/fixture.json" --candidate "$head" \
  --gates identity,k31-rdma-mount --keep-work --out "$run/qualify" --work "$run/qualify-work"
python3 scripts/evidence/k31/measure.py "$mount_a" "$mount_b" "$run"
```

Use normal `scripts/client.sh stop MOUNT` with the same TMPDIR. Confirm
both unmounts and signal only the member PIDs whose executable and store
arguments match the run. Release the tracker holds. Store and log deletion
requires Mike's approval.

## Results and budget

`identity PASS`, `k31-rdma-mount PASS`, `_identity-end PASS`. The gate
took 0.515 s including the live identity checks, and the cell command took
0.166 s (exit 0). The cell observed successful `stat()` on the mount and
new directory, `mkdir()`, `open(O_CREAT)`, 1,048,576 bytes written,
successful `fsync()`, and an exact 1,048,576-byte read through each mount.
The expected SHA-256 and both read-back digests were
`9bc3ebbaf180ca4a6384005df1827bb070086e5458c6c8698ecdcfe6a4edb2dc`.

| Cell | Concurrent copies | Durations (s) | Batch wall (s) | Cell budget (s) |
| --- | ---: | --- | ---: | ---: |
| `k31-rdma-mount` POSIX command | 8, all overlapping and all PASS | 0.2202, 0.1915, 0.1757, 0.1905, 0.2085, 0.1995, 0.2114, 0.1850 | 0.2206 | 5 |

The budget is the slowest command times 1.25, rounded up to the project's
5 s floor. It measures the cell on two pre-mounted paths in one private
cluster, under granted shared host activity. Build, formation, mounting and
suite identity probes are outside the timing sample. Existing suite bounds
were preserved.

- Local negative fixture with `rdma_dev=no_such_hca` returned suite exit 3
  and `NOTRUN: no active hardware RDMA device no_such_hca`.
- The local qualification plan, standalone qualification tests and Make recipe
  inventory passed. The driver regression reached and passed the matrix
  assertions on macOS. Its later Linux process-identity section could not
  complete because macOS has no `/proc/<pid>/stat`.
- Full Q3R/Q6R/Q9R runs were NOTRUN. The four-host fixture exercised only
  the requested K31 suite entry and the identity checks.
- A read-only inspection of alternate `fcstor013` was NOTRUN because the
  existing ORCD connection refused stdio forwarding for that host.
- Both clients drained and normally unmounted. The three verified server
  PIDs exited with status 0.

## Retained paths

- Shared ORCD scratch `/home/erbmi1/orcd/scratch/efs/k31-756-01a2a398`
  (resolved as `/orcd/scratch/orcd/001/erbmi1/efs/k31-756-01a2a398)).
  Includes both build receipts, per-screen logs and status files, fixture
  description, qualification report under `qualify/` and each budget log
  and status file.
- `fcstor007:/data1/10/k31-756-01a2a398`
- `fcstor008:/data1/10/k31-756-01a2a398`
- `fcstor011:/data1/10/k31-756-01a2a398`
- `fcstor003:/tmp/efs/mounts/k31-756-01a2a398` (unmounted directories).
