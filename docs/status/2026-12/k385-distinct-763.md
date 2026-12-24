# K385 · Distinct-host TCP restart check, 23 December 2026

**PASS for the observed restart and outage checks.** The stock client
reported zero degraded acknowledgements after 100 restarts. It reported
330 during 10 real outages. All 330 were rebuilt. This does not establish
how often a retry received three acknowledgements. The earlier
[forced test](k385-stale-mask-20261213.md) used a patched client for that
count. No product code was changed here.

## Run

Tracker #763. Stock devel `940bcb3aa16c988eaf6ab4cd977522f6749a6675`
matched launch head `b35a599288f808ef243fb662dc166f0693215623` outside docs.
Shared servers fcstor007, fcstor008 and fcstor009 ran members 1–3 on TCP
21763. fcstor003 ran one FUSE mount at a time. The restart arm had one
warm-up file, excluded from the timed results. A normal remount separated
the control counters. Each round stopped only member 3 by SIGTERM and
checked clean exit. R0–R99 wrote as soon as its listener was observed
again. O0–O9 wrote while it was stopped. Each read used a reopened
descriptor on the same mount and checked bytes and EOF before proceeding.

| Measured | Restart | Outage |
|---|---:|---:|
| Files with exact contents | 100/100 | 10/10 |
| Degraded acknowledgements at unmount | 0 | 330, all no-spare |
| Longest timed call, fsync(), ms | 38.193502 | 29.891179 |
| Longest write(), ms | 5.734031 | 4.281593 |

Each write() returned the requested 4,194,309 bytes. Each fsync() and
both close() calls per file returned 0. No file operation reported errno.
The controller timed calls at the client. Shared-host timings are indicative.

All 100 restart status samples had zero degraded, rebuilt and failed.
All six restart unmount counters were zero. Each outage file had 33
degraded chunks in the client log. After each recovery the outstanding
count was zero and the rebuilt count had grown by 33.

```text
R99 Degraded chunks: 0 (group 0: 0, group 2: 0); rebuilt=0 retired=0 failures=0
rebuilt0 Degraded chunks: 0 (group 0: 0, group 2: 0); rebuilt=33 retired=0 failures=2
rebuilt9 Degraded chunks: 0 (group 0: 0, group 2: 0); rebuilt=330 retired=0 failures=19
```

The rebuild failure counter rose during outages. Its cause was not
isolated. No chunk remained degraded. O0 was run once. The original
driver rejected status exit 1 with member 3 down and restored it in
finally. The 33 two-copy acknowledgements were verified in the mount
log and 33 rebuilds in status. The corrected driver continued at O1 on
the same mount. It allows exit 1 only during an outage with node 3 down
and one unreachable. O1–O9 each showed 33 degraded before restart.

## Reproduction and retained evidence

From the branch root, after tracker grants and preparing stock binaries,
copy [the recorded configuration](../../../scripts/evidence/k385/cluster-763.json)
to a fresh run location. Replace all run paths and select a free port.
The corrected driver runs both arms in one invocation. The second command
below was only for the recorded interruption after O0.

```sh
python3 -Bu scripts/evidence/k385/distinct.py "$out/cluster.json"
python3 -Bu scripts/evidence/k385/distinct.py "$out/cluster.json" --resume-after-O0
```

- Mac coordinator workspace `outputs/k385-763-a/` holds cluster.json,
  live.log, control-live.log, restart.log and control.log.
- Each server retains `/data1/11/k385-763-a` with its store and logs.
- Client mount root was `/tmp/efs/mounts/k385-763-a`.
- Each host retains `/tmp/efs/logs/940bcb3aa16c-astra763/k385-763-a`.
- Build tree is `/home/erbmi1/orcd/scratch/efs/940bcb3aa16c-astra763`.

Both clients stopped normally before final server shutdown. All four
holds were released. No run tree was removed.
