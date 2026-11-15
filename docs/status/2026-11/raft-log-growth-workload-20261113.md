# Metadata Raft growth: 900-second workload and the original 211 MB

Investigation only, for tech-lead review. No product fix, merge, push or K-row
closure. This completes the workload/byte-attribution follow-up to the
[mechanism investigation](raft-log-growth-investigation-20261113.md).

**Observed:** metadata history grows with acknowledged rewrites, becomes nearly
stationary while the clients idle, then grows slightly as orphan deletion ACKs
are replicated after unmount. The measured groups never reach the production
snapshot threshold. These results explain the observed bytes; they neither
dismiss a possible beyond-threshold leak nor prove an eventual space cap.

## Source, fixture and method

- Product base: `8b619076a3915529a91e7e89ab91a55fadd51440`. Tested driver/source
  archive commit: `4f44f0c24498ec1cc39c3023c204d9daf9f7e900`. Every `src/` and
  `include/` file hash matches that base. No runtime instrumentation patches.
- Own branch/clone: `investigation/raft-log-growth-20261113` under
  `/Users/mike/Documents/Codex/2026-11-13/efs-raft-log-growth/work/efs`.
- amd-395, Ryzen AI Max+ 395, 32 CPUs, about 122 GB RAM, Linux
  `7.0.0-42-generic`, ext4 `/dev/nvme0n1p2` under `/home/efs`. Three private
  loopback TCP members, discovery off, default production settings, `16G`
  quota/member, 2+1 coding, two FUSE mounts. Four threads rewrite eight
  128 KiB chunks of the same 1 MiB file with buffered `pwrite` + `fsync`.
  Production `efsd`, `efs-fuse`, `efs-mgmt`; no fault build or fault variables.
- A fresh fixture, 900-second writer deadline, nominal 120-second mounted-idle
  and 180-second unmounted tails. Actual sample-to-sample idle intervals below
  include observation overhead. No timeout or durability weakening.
- `raft_rewrite_measure.py` samples separate physical classes, CRC-checked
  incremental Raft frames, per-group command bytes/floor/snapshot, and raw
  `raft-status`. Sampling is sequential across members, **not an atomic replica
  snapshot**. Its total cost grows to 15.59 s per round; it can affect throughput.
  All rates here use measured intervals or explicitly labelled nominal duration.
- Began 22:45:44 UTC; completed, including cleanup, at 23:07:02 UTC Nov 13.
  Initial all-user process/mount/port/resource inspections were quiet; exclusive
  `mkdir /tmp/efs-amd-investigation-gate.lock` recorded task/PID/ownedroot.
  A foreign tech-lead K121 test was visible late in the write phase and tails.
  It was untouched. This is a shared-host, instrumented measurement, not a quiet
  performance benchmark. The gate did not reserve the host against that session.

Build: `make -j4 efsd efs-fuse efs-mgmt`, GCC production flags from the pinned
Makefile, explicit build id `4f44f0c24498`, branch and timestamp
`2026-11-13T22:45:28Z`; exact commands/flags in retained `run.sh`/`build.log`.
Source archive SHA256:
`647a68eb947cbdae748861d7a91073ce0b51872d871f76a614d7268365888fe2`.
`efsd` SHA256:
`10d0fe9722ae4c5ed774da1f6d51fcef7c1507f851fbfc1ed5dbea76178e6b50`.
The other binary hashes and full product-source manifest are retained too.

Reproduction after acquiring the gate and inspecting all-user state, from a
fresh checkout/build with `SOURCE_COMMIT` set to the exact archive commit:

```sh
timeout --signal=INT --kill-after=60s 1450s python3 scripts/evidence/task-gb/raft_rewrite_measure.py NEW_OWNED_WORKDIR EVIDENCE_DIR --seconds 900
```

The script preserves logs and leaves stores for audit; verify owned process and
mount cleanup before pruning them. Do not point it at an existing fixture.
Keep jobs sequential. The retained wrapper records exact paths and cleanup.

## Measured workload and idle tails

**PASS, scoped:** 70,581 acknowledged `pwrite`/`fsync` cycles, no operation or
close errors, no daemon failure, 105 successful management samples, no observed
CRC/frame-length/sample errors. All sampled snapshots are 0 and logical floors
are 1; the largest reported unapplied count is 8. This is Raft progress evidence,
not a K136 KV-equality test or a crash/durability test.

Member n1; decimal MB/GB below. Exact counts are in `measure.jsonl`:

| Phase / sample time from writer start | Valid Raft MB | Group 0 / 2 new command MB | Physical WAL MB | KV files MB | Body files GB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Before writers | 0.001 | 0.0004 / 0.0002 | 1.049 | 0.033 | 0 |
| Writing, 199.4 s | 172.632 | 84.094 / 77.199 | 5.243 | 21.681 | 5.785 |
| Writing, 581.3 s | 359.115 | 174.442 / 160.670 | 15.729 | 45.886 | 12.475 |
| Writers done, 919.8 s | 498.537 | 242.104 / 222.898 | 9.437 | 59.751 | 17.862 |
| Mounted-idle last, 1053.6 s | 498.537 | 242.105 / 222.898 | 9.437 | 59.751 | 17.862 |
| Just unmounted, 1068.3 s | 498.548 | 242.113 / 222.898 | 9.437 | 59.751 | 17.851 |
| Unmounted last, 1262.7 s | 501.466 | 243.386 / 224.171 | 10.486 | 59.751 | 17.066 |

The writer deadline is 900 s; the end sample finishes later because it scans
all three members, then closes descriptors and samples again. Do not divide
each interval by the configured 30 s polling delay.

- Workload: 78.42 acknowledgements/s over the nominal 900 s. Growth from paired
  baseline/end captures is **0.542 MB/s of valid Raft records** over 919.76 s;
  nominal-900-s normalization is 0.554 MB/s. Per acknowledgement: 6,588 command
  bytes and 7,063 framed-record bytes, including workload-associated bookkeeping.
- End-of-workload n1 has 1,016,194 entries and 465,002,411 command bytes.
  `465002411 + 33*1016194 + 25*7 + 8 = 498536996`: command bodies, ENTRY framing,
  seven HARD records and file header account for every valid byte. No SNAP or
  TRUNC records occur. Its 499,122,176-byte physical file also has zero padding.
- Payload attribution: TXN_BATCH 34.04%, SETTLE_BATCH 29.76%, single ADMIT 17.56%,
  ADMIT_BATCH 11.51%, GC_ACK 4.89%; other commands 2.24%. The history is metadata
  command traffic, not copies of the rewritten 1 MiB file body.
- Mounted-idle: over **133.798 s**, Raft grows exactly **277 bytes**: one 46-byte
  CLOSE_STEP, two 66-byte SESSION/LEASE_EDGE_DEFERRED commands, and three 33-byte
  entry frames. Physical Raft, WAL, KV files and body-file sizes are unchanged.
- After unmount: over **194.405 s**, n1 removes **11,264 body files**, exactly
  784,334,848 bytes (69,632 bytes/file). The log adds **2,917,455 bytes**:
  `11264*(226-byte PUT_ORPHAN_ACK + 33-byte frame) + (46-byte CLOSE_STEP + 33)`.
  That is the complete observed log delta, about 15,007 B/s. Physical Raft grows
  by 3 MiB and WAL by 1 MiB in allocation steps; KV files remain unchanged.

The post-unmount rise therefore has a causal explanation: successful deletion
is acknowledged through new replicated metadata. Unmount is not a Raft trim
request. Body storage remaining at the tail is not a K133 closure claim.

## Exact attribution of the retained 211,147,889 bytes

The `growth-c900.log` names the retained fixture
`/home/maik/efs-taskGB/tmp/k133-w4fsv7ln`. After the new workload ended, a separate
short cooperative-gate interval verified no process or mount used that fixture.
`raft_retained_audit.py` performed plain read-only reads/stat/hash, **no EFS store
open/replay API** and no original-store changes. The retained n1 `mdraft` total
still exactly matches the original final sample:

Auditor commit: `510402c28`; its decoder is unchanged from the tested `4f44f0c24`
archive. After the gate/preflight above:

```sh
python3 scripts/evidence/task-gb/raft_retained_audit.py /home/maik/efs-taskGB/tmp/k133-w4fsv7ln/c/n1
```

| Class | Bytes |
| --- | ---: |
| `log/raft.log` physical length | 198,180,864 |
| `kv/wal` | 7,340,032 |
| Other KV files | 4,410,972 |
| Query cache, identity, applied hints and other metadata | 1,216,021 |
| **Total** | **211,147,889** |

The Raft file has 197,375,123 valid bytes, 805,741 bytes of zero EOF padding,
466,796 entries and five HARD records. Groups 0/2 contain **94,553,030 /
87,417,692** command bytes, snapshot 0, floor 1. Exact accounting:
`181970722 + 33*466796 + 25*5 + 8 = 197375123`.
No SNAP/TRUNC frames or snapshot images are present. The file is stable during
the read and full-file hash:
`a89f9e335fdb1ad81fb1efb0cf4a346ef55c88d1e5402d262a3860b0f162a19a`.

This resolves **what the historical 211 MB was**. The original `c` binary's
immutable build/source identity remains unavailable; do not label it an exact
devel run or use it as an A/B performance comparison. Its numeric frame/layout
audit is separate from the source-bound new workload above.

## What is established and what remains

Source references at the pinned base: threshold `include/efs/raft.h:174`;
per-group trigger `src/server/raft_host.c:4326`; byte calculation
`src/raft/raft_disk.c:618`; retained window `raft_disk.c:206`; physical rotation
`src/raft/raft_log.c:1096`. The first report traces KV persistence, export,
follower catch-up and checkpoint prerequisites with additional source lines.
ACK encoding is `include/efs/meta_cmd.h:117`, framing `raft_log.c:58`.

**PASS:** source-bound rewrite/idle accounting, exact historical byte partition,
post-unmount delta attribution, CRC/byte arithmetic, retained hashes and owned
cleanup. Every measured group stays below **536,870,912 new command bytes**;
no snapshot or physical prefix reclamation was expected from these runs.

**NOTRUN:** production metadata-host threshold crossing, successful export/KV
snapshot preparation under this workload, repeated-window physical reclamation,
and stalled-follower/apply conditions. The earlier production-window *disk-store*
probe passes retirement/reclamation, but bypasses these host prerequisites.
Neither subthreshold workload proves eventual boundedness or rules out a later
leak/liveness failure. A further agreed window needs a fresh fixture that can
cross the per-group threshold and continue across multiple windows without K133
body/quota exhaustion, with the same logical/physical measurements. Independent
writer files or more fixture space are diagnostic controls for review, not a
product fix. No additional long run or product change is made here.
The cause of the older throughput decline remains undetermined; this run is
not an uninstrumented A/B performance test.

## Retention and cleanup

Canonical new raw evidence:
amd `/data1/efs/evidence/raft-log-growth-20261113-4f44f0c24/`; verified local copy:
`/Users/mike/Documents/Codex/2026-11-13/efs-raft-log-growth/work/raw/amd-run/`.
Historical read-only audit/preflight/source copies are retained under
`retained-audit/` there, with the original historical fixture unchanged.
Local `measure.jsonl` SHA256:
`aefef8d886b5389d3c84bc23e3bb36b7ae42af1bc7854c9d9bf26bc4ea2eb1c7`.
The manifest includes build/run commands, source/binary identities, samples,
daemon/client logs, host/gate records, final frozen decoder summaries and hashes.

All owned daemons exit 0; no owned mounts/processes remain. After verification,
only the new owned stores/generated bodies/build tree were pruned at low CPU/I/O
priority; `PRUNED.txt` and stopped-log hashes record this. No original fixture,
foreign process/VM/mount, shared checkout/devel, K row or status index changed.
The original failed launch as `maik` (evidence-directory permission denial) is
retained; switching to the existing EFS test account changed no shared permissions.
No fix is authorized by this finding; tech-lead review is next.
