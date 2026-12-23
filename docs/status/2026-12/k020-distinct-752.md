# K20 on distinct ORCD hosts, Dec 23

[Task 752](http://127.0.0.1:8765/ui/board/752) · [K020](../k/K020.md)

**FAIL on exhaustion.** The 33rd file reached `fsync()`, which returned
−1 with EIO (5). The cell expects ENOSPC (28) from `write()` or
`fsync()`. The first 32 files each returned 1,048,576 bytes from
`write()`, then succeeded at sync and close. The failing file's write
count was not captured. The harness only prints the count after sync and close succeed. Reaching
sync proves that write returned without raising. It does not prove a full
count. The one-shot Python process exited, so a second sync or close on the
same descriptor was unavailable.

The client log records a **measured 30,000 ms** in the FUSE fsync handler.
There is no driver-side syscall timer. The first quota message preceded the
reply by 29.998 s. Fable classified this as [K481](../k/K481.md) in #5141.

## Measured capacity

TCP with one client on fcstor003 and distinct servers on fcstor007,
fcstor008 and fcstor009. The grow phase added fcstor012. Each had a
1 GiB quota. All live members reported the expected 3-of-N bound.
The mounted `statvfs()` total matched that bound rounded down to 512 bytes.

| Members | Status bytes on every member | Mounted bytes | Result |
| --- | ---: | ---: | --- |
| 3 | 2147483648 | 2147483648 | PASS |
| 4 | 2863311530 | 2863311360 | PASS |

B1–B5 passed the exercised checks. Persisted inventory and cost, spread
over every member and the generic driver's membership and exhaustion
subchecks were NOTRUN. The distinct-host cell checked the addition itself.
Grow unmounted normally. All four daemons exited 0. Five through eight
members were NOTRUN. Four eligible servers were used. The fifth named
host had refused forwarding during K31 preflight.

## Full member and teardown

A fresh three-member fixture used 1 GiB, 1 GiB and 16 MiB quotas.
Initial capacity was 33,554,432 bytes. The mounted total matched.
After the EIO the harness stopped before repeat exhaustion, debt counters,
adding a fourth member, placement checks or fresh-mount readback.
Those checks remain NOTRUN. This result alone cannot establish silent debt.

Measured lines from the driver and client logs

```text
fill-31 [1048576, 0, '']
fill-32 [-1, 5, 'fsync']
2026-12-23T16:13:15.953Z put quota backpressure ino=135169 ci=0 ticket=257: retaining object and ACKs within existing retry budget
2026-12-23T16:13:45.951Z efs-fuse fsync: resource busy (efs_rc=-13) ino=135169 off=0 len=0
2026-12-23T16:13:45.951Z reply-eio call=ll_fsync_run ms=30000
dcache-flush-fail ino=135169 stage=put rc=-11
efs-fuse: stop control refused or unavailable (1); mount retained
```

Normal stop refused unresolved writes. The inherited close sequence
subsequently stopped the three members (each rc 0). At the post-run check
fcstor003 still had PID 1879412 serving /tmp/efs/mounts/k20-752-f1/mnt.
Astra released the initial server holds and retained the client grant
through recovery. No forced or lazy unmount and no deletion.

## Reproduction and evidence

Test branch astra/verify-k020-752, harness 4ea94a66f derived from
8797b1087. Grow preceded the full-phase write diagnostics and separate
close error label. Stock build on fcstor009 at 712c7a35cfe112896aabe65bbf9f5656c7868ca0
with `make -j2 efsd efs-mgmt efs-fuse`. Launch heads
99da6945ed5be01166b1a3f7702fa30291607438 and
93f4f3e256d25a5dc32e205fac393dd56e3173bd differed only under docs.
The build log records the commit. The archive build embeds an unknown ID.

These are historical arguments. Reusing the retained paths is unsafe.

```sh
src=/home/erbmi1/orcd/scratch/efs/712c7a35cfe1-astra752
# phase/run/port were grow k20-752-g1 21521 and full k20-752-f1 21522
python3 -B scripts/evidence/k20/distinct_hosts.py \
  --ssh "$HOME/git/efs/.claude/coord-scripts/orcd" --src "$src" --bin "$src" \
  --run "$run" --phase "$phase" --out "$dest" --client fcstor003 \
  --member fcstor007=10.1.223.61 --member fcstor008=10.1.223.62 \
  --member fcstor009=10.1.223.63 --member fcstor012=10.1.223.66 \
  --store-root /data1/12 --port "$port" --transport tcp
```

The driver imports scripts/evidence/k20/supervised.py, which runs each server
and each client command in a screen with its own log and exit code.

Stores under /data1/12/k20-752-g1 on all four servers and
/data1/12/k20-752-f1 on the first three. Corresponding run names under
/tmp/efs/logs/712c7a35cfe1-astra752 on participating hosts and
/tmp/efs/mounts on fcstor003. Build socket directory
/home/erbmi1/efs/screen-712c7a35cfe1-astra752.
Local records under /Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/outputs

```text
09957ba579155b18b3c17cb5929797e64e1ea9501824cfce86f7438f35f1591b  k20-752-g1/result.json
c2ac6259f5038de03617fed1759fedcd3b96661ccdd03ad7152ef888606486ea  k20-752-f1/result.json
64b6468db7d60bb5ccb7abcd5f63f8234894b63f4304e015f5917de31f740662  k20-752-client/receipt.tgz
```

## Recovery observations

Fable classified the 30 s EIO as K481 in reply 5141. Before restarting
any member, Astra copied fuse-mnt.log into the local receipt above.
The first recovery preflight stopped on the scratch path alias. Both
canonical executable paths agreed. The original mount reported size
1,048,576 for fill-32. Reading through that mount returned exactly the
expected 1,048,576 bytes, SHA-256
`bcd3f7528708f3cb8c93b3402bdf3d33ea706aae7ac9ab5f09119b0253cd4b1e`.
The first mount can serve cached bytes, so this does not establish durability
at the time of EIO.

After restart, before adding room, all three members were up. Free space
was zero. Protection was explicitly DEGRADED. Eight chunks (four per
group) had two fragments, zero segments were degraded. The 120 s formation
check for OK ended without reaching it. This was before any recovery drain
attempt. At the end of that wait the status showed zero rebuilt, zero retired and 125
rebuild failures. These are post-restart observations only.

The test supervisor now retains members if mount startup is unresolved,
a mount remains active, or any mount lacks a completed unmount check.
Three local synthetic checks exercised these guards. The original full
test ran before the guard was added.


## When protection debt appeared

All eight degraded chunks belong to fill-32 (inode 135169), the file
whose fsync returned EIO. While member 3 was up and full, quota
backpressure prevented publication. After the harness stopped the
members at 16:13 UTC, the retained client published the chunks to
members 1 and 2 during restart, before member 3 came back at
16:23:21.17 UTC (tech lead's timing in #5170). The missing third copy
arose while member 3 was down. Its full store then refused rebuilds.
The original full-but-up phase showed no degraded acknowledgement.

From fcstor003, k20-752-f1/fuse-mnt.log, copied after recovery

```text
2026-12-23T16:23:17.281Z put_fragments ino=135169 chunk=4 gen=4a78a43264121a6b nodes=3,1,2: degraded acknowledgement, fragment 0 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
2026-12-23T16:23:17.281Z put_fragments ino=135169 chunk=0 gen=86fe8e0e10fcb928 nodes=2,3,1: degraded acknowledgement, fragment 1 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
2026-12-23T16:23:17.282Z put_fragments ino=135169 chunk=2 gen=200a896053f60d91 nodes=1,2,3: degraded acknowledgement, fragment 2 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
2026-12-23T16:23:17.282Z put_fragments ino=135169 chunk=6 gen=11ad76be589860ac nodes=2,3,1: degraded acknowledgement, fragment 1 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
2026-12-23T16:23:17.282Z put_fragments ino=135169 chunk=7 gen=9a620026ab9cecd1 nodes=3,1,2: degraded acknowledgement, fragment 0 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
2026-12-23T16:23:17.282Z put_fragments ino=135169 chunk=1 gen=3afe1154145fbbc3 nodes=3,1,2: degraded acknowledgement, fragment 0 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
2026-12-23T16:23:17.282Z put_fragments ino=135169 chunk=3 gen=f9e6bb8dddebe56 nodes=2,3,1: degraded acknowledgement, fragment 1 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
2026-12-23T16:23:17.283Z put_fragments ino=135169 chunk=5 gen=99ffba54b6ffec01 nodes=1,2,3: degraded acknowledgement, fragment 2 for node 3 not acknowledged; published degraded for rebuild on return (why=no-spare marks=3:DA)
```

## Recovery outcome

**The bytes matched on both mounts. Protection debt was visible and
persisted through the last sample.** The failing file was fill-32, the
33rd file with zero-based numbering. The fourth member joined on fcstor012
with 1 GiB quota. The client then stopped normally. A fresh mount via
member 3 read the whole file to EOF, 1,048,576 bytes, with the same SHA-256
as the original mount and the expected payload. No offsets differed.
This establishes later readability, not durability when fsync returned EIO.
The original process had exited without recording a second sync or close.

Exact status lines measured on member 2, in order

### Immediately before joining member 4

```text
Usable bytes: used=33554432 free=0 capacity=33554432
Cluster state: DEGRADED (3 up, 0 down)
Degraded chunks: 8 (group 0: 4, group 2: 4); rebuilt=0 retired=0 failures=157
Degraded segments: 0 (group 0: 0, group 2: 0); unrecoverable=0 rebuilt=0 retired=0 failures=0 audit_checked=0 audit_marked=0
Protection: DEGRADED: 8 chunks and 0 packed segments on two of three fragments, no fault tolerance until rebuilt (W154/K37 rebuild when the missing node is up)
```

### First four-member sample

```text
  node 4: 10.1.223.66:21522  up  used=0 B  quota=1.00 GiB (0.0%)  storage(1):
Usable bytes: used=45787818 free=2112880640 capacity=2158668458
Cluster state: DEGRADED (4 up, 0 down)
Degraded chunks: 8 (group 0: 4, group 2: 4); rebuilt=0 retired=0 failures=163
Degraded segments: 0 (group 0: 0, group 2: 0); unrecoverable=0 rebuilt=0 retired=0 failures=0 audit_checked=0 audit_marked=0
Protection: DEGRADED: 8 chunks and 0 packed segments on two of three fragments, no fault tolerance until rebuilt (W154/K37 rebuild when the missing node is up)
```

### After readback and both normal unmounts

```text
  node 4: 10.1.223.66:21522  up  used=0 B  quota=1.00 GiB (0.0%)  storage(1):
Usable bytes: used=45787818 free=2112880640 capacity=2158668458
Cluster state: DEGRADED (4 up, 0 down)
Degraded chunks: 8 (group 0: 4, group 2: 4); rebuilt=0 retired=0 failures=190
Degraded segments: 0 (group 0: 0, group 2: 0); unrecoverable=0 rebuilt=0 retired=0 failures=0 audit_checked=0 audit_marked=0
Protection: DEGRADED: 8 chunks and 0 packed segments on two of three fragments, no fault tolerance until rebuilt (W154/K37 rebuild when the missing node is up)
```

Eight chunks remained at two fragments despite free capacity.
The last sample was collected about 28 s after the first four-member
sample by local receipt timestamps. Member 4 still reported zero used
bytes. No longer-term conclusion follows. These are recovery samples,
not the original four-member placement subtest.

Both mounts drained normally. The client PID was gone and the client
mount table contained neither path. All four private members exited 0.
Astra released all five tracker grants. The fourth store on fcstor012
is /data1/12/k20-752-f1. Recovery logs on participating hosts remain at
/tmp/efs/logs/712c7a35cfe1-astra752/k20-752-f1-recovery.
Local receipts include k20-752-join.log and k20-752-join/ under the
output directory above. Nothing was deleted.
