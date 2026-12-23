# K31 hardware counter verification

[Tracker #758](http://127.0.0.1:8765/ui/board/758) · 2026-12-23 · **PASS**

The K31 cell now requires hardware RDMA data counters to account for at least
1,048,576 bytes sent during the write and fsync and at least 1,048,576 bytes
received during the read through the other mount. It reads active port
counters from sysfs and converts the reported 32-bit word counts to bytes.
Absent counters give NOTRUN before the probe. Insufficient deltas or a
reset give FAIL. The cell still checks both mounts and their forked
strict-RDMA client PIDs and compares every read-back byte.

## Hardware run

- Client `fcstor003`, physical `mlx5_2` port 1, active InfiniBand.
  Members `fcstor007` / `172.16.223.61:31758`, `fcstor008` /
  `172.16.223.62:31758`, and `fcstor011` / `172.16.223.65:31758`.
  Per-member 1 GiB quota on a fresh local XFS store, ordinary buffered I/O,
  pinned libfuse 3.18.3.
- Built the exact devel snapshot `7f3df93955f2d79b036bb459fee2bfa972a28e4b`
  with `make -j8 EFS_GIT_ID="$head" EFS_GIT_DESCRIBE="$head" EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" efsd efs-fuse efs-mgmt`.
  The branch's verification scripts were overlaid on this source archive.
- The retained screen scripts launch the three members and mount the two
  client paths with `scripts/client.sh` in daemonizing mode. The client
  screen gave the explicit fixture to the qualification driver:

```sh
python3 scripts/qualify.py run --cluster "$run/fixture.json" --candidate "$head" \
  --gates identity,k31-rdma-mount --keep-work --out "$run/qualify" --work "$run/qualify-work"
```

| Check | Observed |
| --- | --- |
| `identity`, `k31-rdma-mount`, final identity | PASS, suite exit 0 |
| K31 command / complete K31 gate | 0.166 s / 0.515 s |
| Cell budget and gate outer deadline | 5 s, from eight-copy 0.2202 s × 1.25 rounded to the 5 s floor |
| `port_xmit_data` delta across write and fsync | 1,627,272 bytes |
| `port_rcv_data` delta across exact read on mount B | 1,083,904 bytes |
| POSIX call results | `stat()`, `mkdir()`, `open()`, 1,048,576 bytes written, `fsync()` successful, 1,048,576 exact bytes read through each mount |
| Expected and both observed SHA-256 values | `3dafbfe01d12d83fb37dd48460d06f84e40adcf94873fd76e2500a58a9809f00` |

The counter samples are port-wide and can include other traffic on the
shared host. Both verified clients used strict RDMA and their mount logs
also recorded established segmented-v1 data connections on `mlx5_2`.
The two daemon PIDs were 1900202 and 1900238. Both clients drained and
normally unmounted. All three verified member PIDs exited 0, and the
tracker released all four holds.

| Binary | SHA-256 |
| --- | --- |
| efsd | `205a73b1a20b0fc58806f35286da64a1186b8e32c79682623e79ea46642f7fba` |
| efs-fuse | `3b9a5329613db99fa35f8b59b10a47d1e94722548a5866b4c7946585cdba5368` |
| efs-mgmt | `707b971816ca1a7a68b5676c63aa9fccb629865b04e2206c13f1e2e6d24e683b` |

## Other checks

- On Linux `fcstor003`, both full regressions passed with exit 0 at
  `d2b9599ee649d4967a1e6f072d29bb990eb3ed0d`. This change leaves the
  tested driver, matrix and both regression scripts as they were for
  those runs. The [Linux regression evidence](k31-rdma-qualification-followup-756.md)
  records the commands and logs.
- An absent device returned NOTRUN (cell exit 77). Synthetic zero-change
  and reset counter samples each returned FAIL (cell exit 1).
- Full Q3R, Q6R and Q9R suites were NOTRUN. This run selected the K31
  gate with its identity checks on a private three-member fixture.

## Retained paths

- `/home/erbmi1/orcd/scratch/efs/k31-758-01a2a398` holds the source
  archive, binaries, build logs, screen scripts and logs, mount logs,
  and `qualify/gates/k31-rdma-mount/06-rdma-posix.log` with the cell's JSON.
- `fcstor007:/data1/10/k31-758-01a2a398`
- `fcstor008:/data1/10/k31-758-01a2a398`
- `fcstor011:/data1/10/k31-758-01a2a398`
- `fcstor003:/tmp/efs/mounts/k31-758-01a2a398` (unmounted directories).
- The earlier [hardware](k31-rdma-qualification-756.md) and
  [Linux regression](k31-rdma-qualification-followup-756.md) runs were retained.
