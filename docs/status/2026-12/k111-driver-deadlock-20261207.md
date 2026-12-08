# K111 driver no longer deadlocks against its own mount (Dec 7)

**Verdict: PASS for the test fix: the 5-member half passed 60 of 60 rounds three times (160, 180, 249 s; ceiling 7,200 s).
NOTRUN: RDMA, the whole K111 group through `candidate_run.py`.** Linked: [K111](../k/K111.md). Test code only.

## Defect

`second_kill.py` held `mnt/rN` open O_WRONLY with unflushed data across member kills and then forked to start a member.
The child's `close()` of the inherited descriptor sent a FUSE FLUSH before `exec`. With two members down, the flush
waited for the member that child had not started yet.

## Change

A one-process writer (`multiprocessing` fork pool) opens, writes, fsyncs and closes the file, so the driver, which kills
and starts members, never holds a descriptor on the mount. Before each member start in a round the driver raises if
`/proc/self/fd` has an entry under `mnt/` or `peer/`. Assertions, seed, delays and bounds are unchanged.
`posix_spawn` would not do: close-on-exec inside `execve` sends the same FLUSH.

One behaviour changes with it: the child's `close()` no longer forces a flush during the restart. The client's background
flush and the round's `fsync()` do all of it. The stripe states the test is after still form (table).

## Runs

devel `68286009c`, fcstor004/005/011/013 (24 CPUs, Python 3.9.25), private clusters over TCP on 127.0.0.1, stores on
the local disk under `/tmp/efs-k111fix`, private libfuse, default build, no trace variables, seed 111, 8 MiB per round.
sha256 first 16 hex, efsd / efs-fuse: `68286009c` on fcstor005 and 011 `f5292441833e649e` / `d359dcc2fae5d08f`, on 004
`e8ebaa68d3d24ad9` / `79082de70614a610`, on 013 `2a4573bc14415b37` / `a3eb10825f0a4f0c` (same source; not examined why
they differ); `a80c3fc70` on fcstor005 `a0dc0021bd9613a3` / `4ef585ce0d6a0a35` (green), `a8ed2d1ec2273759` /
`3f822412667da01e` (red).

| host | driver | members | rounds | verdict | whole half | median / longest round |
|---|---|---|---|---|---|---|
| fcstor004 | devel | 5 | 6, stopped | stall in rounds 5 and 7 | not finished | round 5: 1,625 s |
| fcstor005 | fixed | 5 | 60 | PASS | 180 s | 1.5 / 20.9 s |
| fcstor011 | fixed | 5 | 60 | PASS | 249 s | 1.6 / 21.6 s |
| fcstor013 | fixed | 5 | 60 | PASS | 160 s | 1.4 / 21.6 s |
| fcstor005 | fixed | 3 | 60 | PASS | 165 s | 2.4 / 7.0 s |
| fcstor013 | devel | 3 | 10, stopped | every fsync 0, every read matches | not finished | `down` rounds 33-34 s, `back` 1-2 s |

After rebasing over wave 322 (K171 rule B, client `close()`/`fsync()`), both halves ran once more on devel `a80c3fc70`
plus the fix (fcstor005): 3 members PASS in 151 s, 5 members PASS in 251 s. The red case also holds there: on the same
host, devel's driver at `a80c3fc70`, 5 members, was still in round 1 after 240 s, its child in `request_wait_answer`
inside `close(4)` and only members 1, 4 and 5 alive; stopped by hand.

- All six PASS runs: no fsync stayed at EIO, no readback mismatch, no write error.
- Red (fcstor004, round 5): driver in `pipe_read`; child in `request_wait_answer` inside `close(4)`, descriptor 4 being
  `run/mnt/r5`; only members 1, 3 and 5 alive. In round 7 the same two process states were seen 45 s in; stopped by hand.
- 5 members, fixed: stripe states DDK, DKD, KDD only, as in the [Nov 21 run](../2026-11/k111-second-kill-20261121.md).
- 3 members, fixed: a degraded acknowledgement in 60 of 60 rounds, D/L/M stripes logged, first fsync EIO and then 0
  in 56 rounds.
- A few 5-member rounds per run do not see member A's first 256 KiB within the driver's 20 s clock (these are the longest
  rounds, about 21 s), so A's kill is not timed in the window there. The Nov 21 5-member run has such a round too (7).

## Reproduce

On a Linux host with the tree built (`make libfuse`, then `make efsd efs-fuse efs-mgmt` linked to it):

```bash
python3 scripts/evidence/k111/second_kill.py --rel $PWD --root /var/tmp/k111/run --port 19650 --members 5 --rounds 60
```

Pass is `VERDICT K111 PASS`. For the red case run the driver of `68286009c`; at the stall, read `/proc/<pid>/wchan` and
`/proc/<pid>/syscall` of the driver and its child. Which rounds stall varies by host. A stalled run needs its processes
killed and `fusermount3 -u -z` on `run/mnt` and `run/peer`. Raw logs are not kept.

## For the plan owner

The K111 row's 28 minutes and 7,200 s in `scripts/candidate_groups.tsv` are a guess; the two halves measured here take
about 3 minutes each. Not edited.
