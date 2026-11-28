# K178: why the RDMA parent mount fails on soft RoCE (Nov 28)

**Verdict: FAIL, a product defect.** The default (background) `efs-fuse` mount
cannot be made over `rxe0`. The same binaries mount over `rxe0` in the
foreground (`-f`). The host's `rxe0` works. No product code was changed.

- **Purpose / gate:** diagnose the blocker of the live check of task T1 (K178,
  the soak gate in the RDMA qualify cells).
- **Source:** devel `906c1791d`; for comparison `ced200c52`, the source of the
  [Nov 27 soft-RoCE soak](soak-rehearsal-amd-20261127.md#rdma-over-soft-roce-rxe0).
  Built on amd with `make -j8 EFS_GIT_ID=<id> efsd efs-fuse efs-mgmt tests/faults/efsd`
  (exit 0). `efs-fuse`: `703d91f5…` and `347db19f…`.
- **Environment:** amd, Linux 7.0.0-43, rdma-core 61.0, `rxe0` PORT_ACTIVE, MTU
  1024. Three members on 127.0.0.1:18680–18682 (fault daemon), quota 1G each,
  one mount at a time, `EFS_TRANSPORT=rdma EFS_RDMA_DEV=rxe0` (the variables the
  qualify loopback fixture and the soak both set). Another task's two `efsd`
  were running on the host.

## What an operator sees

`scripts/client.sh SEED MOUNT`, or `efs-fuse SEED MOUNT` without `-f`, exits 1
after about 4 seconds. The log holds eight
`RDMA send type=95 FAILED (segmented send failed)` lines with
`sends posted=0 reaped=0`, then
`Could not establish the mount session (network error)` and
`ERROR: efs-fuse did not start serving within 30s` (the 30 s in that message is
wrong here: about 4 s passed). Nothing is mounted, so no file call is possible,
and nothing reached a member: its end of each connection received no data.

## Results

[`rdma_mounts.py`](../../../scripts/evidence/k178/rdma_mounts.py) starts the
three members once and runs the cases in the order shown. "Calls" is create,
write, `fsync`, read back, `unlink` on the mount.

| source | case | how mounted | result |
| --- | --- | --- | --- |
| `906c1791d` | 1 | `efs-fuse … -f` | mounted, calls ok |
| | 2 | `efs-fuse …` (background) | exit 1, 8 failed sends |
| | 3 | `-f` again | mounted, calls ok |
| | 4 | background under `strace` | exit 1, 8 failed sends |
| | 5 | background, `IBV_FORK_SAFE=1 RDMAV_FORK_SAFE=1` | exit 1, 8 failed sends |
| | 6 | `scripts/client.sh` (what qualify runs) | exit 1, 8 failed sends |
| | 7 | `scripts/client.sh … -f` | mounted, calls ok |
| `ced200c52` | 1, 3 | `-f` | mounted, calls ok |
| | 2 | background | exit 1, 8 failed sends |

So nothing broke between the Nov 27 soak and `906c1791d`: that soak passed
because [its mounts run with `-f`](../../../tests/k33_daemons.py). No bisect was
needed. Sources older than `ced200c52` were not tried.

## The failing call

From the trace of case 4:

1. The launcher process opens `/dev/infiniband/uverbs0` (descriptor 3) during its
   startup transport check (`efs_transport_startup` →
   `efs_rdma_available` → `ibv_open_device`), **before** it forks.
2. It forks. The child, which serves the mount, builds its queue pairs on the
   inherited descriptor; those calls succeed and the pair reaches the
   ready-to-send state.
3. The child's first send is the mount session query, message type 95
   (`EFS_MSG_RAFT_MKFS`, the message that carries metadata commands and queries;
   it makes no file system here). Soft RoCE posts a send by `write()` on that
   descriptor (command 28, `POST_SEND`), and **`write()` returns `-1 EACCES`**:
   all 8 such writes failed and none succeeded.
4. `ibv_post_send` therefore fails, `post_send` returns `EFS_ERR_NET`, and
   `efs_rdma_send_frame` prints `segmented send failed` and breaks the
   connection. `posted` counts successful posts only, hence 0.

The kernel names the reason, once per boot: `uverbs_write: process 2149176
(efs-fuse) changed security contexts after opening file descriptor, this is not
allowed` (08:43:45Z, during T1's first attempt). A forked child does not count as
the opener.

## Host, fixture or product

- **Product.** The documented default start opens the RDMA device in one process
  and uses it in another. The K31 guard covers only the completion poller, and
  [`test_rdma_fork_poller.py`](../../../tests/test_rdma_fork_poller.py) reads the
  source and mounts nothing, so neither catches this.
- **Fixture:** qualify starts its parent mounts the default way. It exposes the
  defect; its variables are not the cause.
- **Host:** `rxe0` carried data between the members and for the `-f` mounts.
- **Hardware RDMA: not shown either way.** A hardware provider that posts sends
  through mapped memory would not make this `write()`; that is an inference, and
  no hardware mount was traced. In its favour, the
  [K31 record](../../../tests/test_rdma_fork_poller.py) (orcd-mini, Oct 23) has
  a forked daemon whose requests went out and whose replies arrived; that is
  older source. Today's K176 mount logs from fstor007 (`mlx5_0`, `e6efdec8c`)
  have no `efs-fuse daemon pid=` line, so those mounts ran in the foreground and
  do not decide it. **The deciding check:** a background mount on `mlx5_0` at
  current source.

Expected: the mount command returns 0 with the mount serving. Seen: exit 1,
nothing mounted. On-disk effect: none (inferred: the members received no data on
those connections).

**Possible fix (not made or tested):** open the device only in the serving
process, for example by closing the startup check's device and clearing its cache
before the fork. **Possible T1 workaround:** a foreground parent mount (case 7),
which needs the fixture to keep that process running and stop it itself.

Only the fixture's parent mount is affected; the soak's own mounts run with
`-f`. A hardware host is a third route if the check above passes there.

## Proposed row text (for the coordinator; no row file was edited)

> **K178, added line:** the live check on amd is blocked by a separate product
> defect (background `efs-fuse` mount over `rxe0`, `069f07ba9`), not by the
> T1 change or the host.

> **New row: the background `efs-fuse` mount fails over soft RoCE.** The
> launcher opens the verbs device before `fork()`; the child's first
> `ibv_post_send` fails (`write()` returns `EACCES`), the mount command exits 1
> and nothing is mounted. `-f` mounts work. Blocks alpha: proposed **no** if a
> background mount on `mlx5_0` passes at current source, **yes** if it fails.

## Reproduce and evidence

On a Linux host with `rxe0` and free ports 18680–18682, in a built tree:

```bash
python3 scripts/evidence/k178/rdma_mounts.py TREE WORK OUT fg daemon fg daemon-strace daemon-forksafe client-sh client-sh-fg
```

`WORK` and `OUT` must not exist. The script unmounts what it mounted and stops
only its own processes; remove `WORK` afterwards.

Evidence (Mac): `/Users/mike/efs-artifacts/k178-rdma-mount-20261128/` (build and
console logs, binary hashes, per-case and member logs, the trace, kernel lines,
host facts, the script as run, which differs from the committed one only in the
name in its usage line), `SHA256SUMS` of 30 files, verified on the Mac,
its own sha256
`5086d4dab427d072cee525f0ef05638e53ba00da74cab948e31dc19efebc605d`. The trees
and stores were removed from amd.
