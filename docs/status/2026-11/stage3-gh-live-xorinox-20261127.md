# Stage3 G/H first live validation on xorinox

Follow-up: [bounded live G/H capture fixes PASS](stage3-gh-live-fixed-20261127.md). This page preserves the original failed attempts.

Verdict: **PASS full Linux build and bounded TCP/FUSE workload; FAIL live G/H
capture reduction**. This supersedes only the Linux-build/real-TCP-workload
NOTRUN portions of the [local handoff](stage3-h-correlation-20261127.md).
P3-G/H acceptance is not established. Frozen P1, paired overhead, private A/B,
affected Stage2, K13/K14, K1 qualification, TSan, scheduler traces, RDMA,
leader change/slow follower and P4 remain **NOTRUN**. No soak restart or push.

## Identity and environment

Prepared clean source `e97ef6b45bda940874d98b2e10061f689af17dcc`, generated
using [prepare.py](../../../scripts/evidence/stage3/gh/prepare.py).
Attempt `gh-live-20261127-a2`, source binding
`9624b87d43ffda907793709a7c08cb982b882b30e0205bb4b8791e004aad98ee`.
Build command: `timeout 240s make -C /tmp/efs-gh-live-20261127-a2 -j4 efsd efs-fuse efs-mgmt EFS_GIT_ID=gh-live-20261127-a2`.

| Binary | SHA-256 |
| --- | --- |
| efsd | `a0ad5341b5440aba0ca415abe5ba7d1bb2cdd4f5b36b08c822a10c9fbb12f1e9` |
| efs-fuse | `f7a27e33a1d4acf691e22ca70699ff763a57a9e8d16d95dfc6856318f15f6a74` |
| efs-mgmt | `b6624d94cd8fc83bf7f638210af3d595170a6bf83f337f936b53b90c33871b12` |

Host `xorinox`, account `efs`, 16 logical CPUs, 61,805 MiB RAM; initially
zero sampled load, no EFS processes. GCC 14.3.1, Python 3.12.15, FUSE 3.16.2,
libibverbs 1.15.61.0. One physical host, three members over loopback TCP on
28470–28472, one foreground `-f` FUSE client, buffered application I/O,
1 GiB quota/member, two writers/member, discovery disabled, otherwise defaults.
Private stores on `/data1` (NVMe); no hardware-RDMA claim. No performance
comparison: G/H enabled, no disabled baseline or scheduler recording.

## Reproduction and results

[Bounded live runner](../../../scripts/evidence/stage3/gh/live.py) requires the
three built binaries and FUSE access. Use a fresh prepared session and evidence
directory; its compiled output prefix must equal `EVIDENCE/server`. Copy the
manifest there before invoking:

```sh
timeout 360s python3 scripts/evidence/stage3/gh/live.py \
  --source /tmp/efs-gh-live-20261127-a2 \
  --evidence /data1/efs/evidence/gh-live-20261127-a2 --port 28470
python3 scripts/evidence/stage3/gh/correlate.py \
  --manifest /data1/efs/evidence/gh-live-20261127-a2/h-roster.json \
  /data1/efs/evidence/gh-live-20261127-a2/server.h.*.jsonl
```

The original exact executed driver is retained as `live.py` in each evidence
directory. The committed version makes its paths/port configurable and adds
an overall alarm and nonzero failure exit. It retains 30 s listen/mount/workload,
20 s management-call, 40 s formation-retry, 10 s unmount, 30 s client-exit and
30 s daemon-exit deadlines. Only its own Popen processes may be signalled;
forced cleanup fails the workload. Raw stores must be pruned after recording
results and checking the mount/processes are gone.

Two sequential files, each one 4 KiB write followed by fsync/close/readback:
exact bytes PASS. Independent management LOOKUP replies established FileIDs
`(1,4097,1)` and `(1,8193,1)`; participant identities came from runner PIDs,
not inferred capture contents. The first raft-mkfs returned NOT_PRIMARY and
its bounded retry succeeded. Client and all three daemons exited 0; daemon
logs reported orderly shutdown. This is not the full K1 stop gate.

H had 10,106 events across eight independently listed participants, all with
`lost=0` and `incomplete=0`. The unchanged reducer refused its 8,192-event
bound. An explicitly diagnostic in-memory check with larger limits also found
1,648 wait records exceeding 1,024 and repeated scoped RPC digests. Examples
include GETATTR (47), inode flush (69), and internal traffic (95). Digests bind
endpoints/type/bytes, so repeated identical requests on a reused connection
cannot identify an individual occurrence. No records were trimmed and no
relaxed reduction is accepted as evidence. A future observer needs a proven
request identity mechanism and bounded useful coverage before another claim.

G's unchanged reducer also refused: `invalid unsigned integer` on a
`host_wait_verdict` record with term zero. The production call permits such
waits; the observer/reducer contract needs to represent their semantics
without guessing a committed term. G and H reductions therefore **FAIL**;
no per-file committed-round or writer-wait count is claimed.

## Retained failures and follow-up

Attempt `a1` built successfully but its first daemon refused safe quota
headroom on `/tmp` (root filesystem about 84% full). No workload ran.
Attempt `a2` used `/data1` with ample space; the refusal was not bypassed.

The initial GCC strict control compile failed on two misleading-indentation
warnings in [correlate.c](../../../scripts/evidence/stage3/gh/correlate.c).
This commit splits those statements onto separate lines, with no behavioral
change. The first local rerun hit the known sandbox loopback-bind denial;
that failure is retained. Linux control rerun results are recorded below.

Raw manifests, exact commands, binaries' hashes, driver/build/process logs and
captures: `xorinox:/data1/efs/evidence/gh-live-20261127-a1` and `gh-live-20261127-a2`.
Local copies: chat `work/live-a1`, `work/live-a2`, and `work/node-readiness` under
`/Users/mike/Documents/Codex/2026-11-26/efs-stage3-gh-live-producer-20261126`.
No raw captures or runtime stores are committed.

Linux controls after the formatting fix: **12 PASS**, 1.903 s. Source was
an uninstrumented archive of `e97ef6b45bda940874d98b2e10061f689af17dcc` with
only the two statement splits; correlate.c SHA-256
`9cba48e30ff1d2e13a74d43550cbdfe811fef6ac78c83e169bb8ccaf887a7a4e`, archive
`16ae93458895075254841440f0f54d6ffefc079a4bae5e5031079ad66a8ab109`.
Exact command: `timeout 60s python3 tests/test_stage3_h_correlation.py`.
The original generated live binaries were not rebuilt with this formatting-only
change and their failures remain unchanged. The configurable runner passes
Python syntax compilation; the archived original runner is the live-tested one.

Bulk cleanup is recorded in each evidence directory's `PRUNED.txt`: private
runtime stores, mount directories, source/build trees and transfer archives
removed after process/mount verification. Text evidence and captures retained.
