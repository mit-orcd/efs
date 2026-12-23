# K109 clean unmount with one stalled member

[Tracker #760](http://127.0.0.1:8765/ui/board/760) · 2026-12-23 · **PASS on the observer-only rerun**

The [K109 row](../k/K109.md) requires a clean unmount to succeed when one
of three reachable storage members answers a storage fence with an error.
The other two form a strict majority. This run uses the three clean rounds
from `tests/test_k109_stalled_member_unmount.py` on three distinct TCP servers
and one separate FUSE client.

## Fixture and caps

- Devel at build start `65ed8e896b9ea1fe66adb1d198255c511c019965`.
  The products used the exact embedded source ID. The branch adds testing
  and evidence only.
- `fcstor003` client using pinned private libfuse 3.18.3. Members
  `fcstor007` (`10.1.223.61:31760`), `fcstor008`
  (`10.1.223.62:31760`) and `fcstor011` (`10.1.223.65:31760`).
  One fresh local XFS root per member, quota 4 GiB, discovery disabled.
- Production connection defaults, with no reduced test connection pool:
  64 lazily populated TCP pool slots per server per client and 4,096
  accepted connections per server. The client array ceiling is 256 slots
  per peer. There was one active mount at a time, for three mount lifetimes.
  This is a clean-stop test below connection and mount saturation.
- The stalled member used the existing test's 1 MiB L0 and 256 KiB
  memtable fault caps. The historical production-cap S2 run used a
  1 GiB L0 cap and 128 MiB member KV memory budget. This shortened rehearsal
  changes the stalled member's fault caps and time to reach the apply
  barrier, and keeps the transport and client settings at their defaults.
- Each mount performed four ordinary `open(O_CREAT|O_EXCL)`, `write()`,
  `fsync()` and `close()` sequences before `scripts/client.sh stop`.

## Reproduction

Build the pinned tree with
`make -j8 EFS_GIT_ID="$head" EFS_GIT_DESCRIBE="$head" EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" efs-fuse efs-mgmt efs-bench tests/faults/efsd`.
Use tracker-granted holds, private ports and stores, and one screen per host.
Start the seed with `tests/faults/efsd ADDR STORE --quota 4G --discovery-port 0`
and the other two with `--join SEED --listen ADDR STORE --quota 4G --discovery-port 0`.
The victim alone sets `EFS_FAULT_COMPACT_STALL=1`,
`EFS_FAULT_COMPACT_FILE="$run/compact.armed"`,
`EFS_FAULT_L0_BYTES=1048576` and `EFS_FAULT_MEMTABLE_BYTES=262144`.
Then run the client screen with the same private TMPDIR for mounting and stop.

```sh
export EFS_TRANSPORT=tcp TMPDIR="$run/tmp"
python3 scripts/evidence/k109/distinct_hosts.py "$run" "$mount_root" --runs 3 \
  --endpoints 10.1.223.61:31760 10.1.223.62:31760 10.1.223.65:31760 \
  --hosts fcstor007 fcstor008 fcstor011
```

The driver puts both leaders on the seed, arms the original compactor
marker, and runs the existing metadata fill until Raft reports the victim
is reachable, at its L0 cap and deferring apply. It records
that condition before every normal stop and checks for the non-sealing
member's fence error in the leaders' logs. It renames the marker to release
the compactor and retains that marker as evidence. Verify every client
stopped normally before signalling the member PIDs, then release the holds.

| Binary | SHA-256 |
| --- | --- |
| `efs-fuse` | `a9f6c0a9e6f31a7d2389dfe2b0ee49b3ef1fd3db664b331ba8aa88885a057617` |
| `efs-mgmt` | `e21f561096792bed0f0d97d94b9749db4db7f0d2a646546effb0354a61a77e30` |
| `efs-bench` | `3044c5dfcd7ee0b9c83a8d20c9b3ca51229e71d67d1eab6f94ed071b4cf1689d` |
| `tests/faults/efsd` | `6317aa7523df39f9770e87ec1572ca1760b83b669507ed5c474083519cf915a8` |

## First attempt and harness correction

All three normal stops and all three foreground FUSE processes returned 0.
The stop command took 0.222, 0.217 and 0.217 s, with successful revokes in
15, 11 and 14 ms. The third member's L0 was 1,133,739 bytes against its
1,048,576-byte cap before all three stops. Its apply-deferred count increased
from 240,686 to 241,845 across the pre-stop samples. The leader logged
`sealed 2 of 3 members, unreached mask 0x4` at each stop.

The harness initially read the leader log once and returned 1 because it
did not yet see the asynchronous fence-worker error. The retained log
then showed `storage-fence: member=3 floor=2 check=0 rc=-15`, including
replies at 16:35:37.635 and 16:35:38.000 UTC after the clean stop's
majority had already sealed. The harness now waits for that log receipt
within 30 s, independently of the unchanged 5 s unmount bound. The
compactor resumed and the three member screens exited 0 after the clients.

The first mount reported these built-in settings: `EFS_CLIENT_META_MB=256`,
`EFS_DCACHE_HARD_BYTES=268435456`,
`EFS_DCACHE_DRAIN_BYTES=67108864` and `EFS_DCACHE_READ_BYTES=67108864`.
No connection, mount-memory or time-bound overrides were used.

## Observer-only rerun

The second run used the same binaries, members, caps, clean-stop workload and
5 s bound, with fresh stores and TCP port 31761 on each server. It used the
existing bounded log poll to observe the reply. There was no fixed delay
added between stops and no change to their time bounds.

| Stop | Command wall (s) | Revoke (ms) | Stop / FUSE exit |
| --- | ---: | ---: | --- |
| 1 | 0.225 | 16 | 0 / 0 |
| 2 | 0.227 | 17 | 0 / 0 |
| 3 | 0.225 | 12 | 0 / 0 |

The third member reached the stall after 31 s. Before all three stops,
management requests to that member returned successfully. Its L0 was
1,068,762 bytes against the 1,048,576-byte cap. The apply-deferred counts
were 310,354, 310,927 and 311,522. The leader recorded
`storage-fence: member=3 floor=2 check=0 rc=-15`. The client screen
reported `PASS 3/3`, exit 0. The observed harness SHA-256 was
`9ea3b8e1d4c9cbeaa919f05f3b59e3a75c8b6d23b0b6d5cb4c3f83c0b47d114b`.

The compactor logged release at 16:40:44.308 UTC. After verifying no client
PID or mount remained, all three verified server PIDs were stopped normally
and exited 0. All tracker holds were released.

## Scope

NOTRUN: the historical production-KV-cap, four-hour S2 plateau and its
multi-mount load, the two-stalled-member refusal arm, the
parked/frozen-worker shutdown arms, and RDMA. The assignment isolates the
three clean stops over TCP while one member defers apply; those other
arms have different fault or traffic conditions.

## Retained paths

- Shared ORCD evidence and screen exit receipts:
  `/home/erbmi1/orcd/scratch/efs/k109-760-01a2a398` and
  `/home/erbmi1/orcd/scratch/efs/k109-760-01a2a398-r2`.
- On each of `fcstor007`, `fcstor008` and `fcstor011`, the retained
  stores are `/data1/10/k109-760-01a2a398` and
  `/data1/10/k109-760-01a2a398-r2`.
- On `fcstor003`, the unmounted directories are
  `/tmp/efs/mounts/k109-760-01a2a398` and
  `/tmp/efs/mounts/k109-760-01a2a398-r2`.
