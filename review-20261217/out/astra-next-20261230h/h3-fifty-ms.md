# H3 · Which reply precedes the 50 ms pause?

**All 316 pauses followed a NOT_PRIMARY (7) probe reply from member 1 and preceded a probe to member 3. The first began after 65,595 successful opens, past 65,536 names.** This establishes the order in this run. It does not establish a universal threshold.

| Reply before the pause | Member | Role for group 0 / group 2 | Count |
| --- | --- | --- | --- |
| NOT_PRIMARY (7), CREATE_RETAINED probe | 1 | Leader / follower | 316 |

The gap from receipt to the next probe's send completion ranged from 50.019586 to 50.130532 ms, with a median of 50.075814 ms. The next probe went to member 3, follower for group 0 and leader for group 2, in every case. The submit **before** the redirected probe returned BUSY 232 times and STALE 84 times. Those replies are one step earlier in the exchange.

## Source path at the measured tag

| File and line under `src/client/` | Which answer leads to the wait | What is sent again |
| --- | --- | --- |
| `inode_rpc.c` 548–584, 2189–2190 | No member answer. When no operation ID slot is free, `opid_begin` waits on `opid_cv` for **at most 50 ms**. A signal or the deadline can shorten it. | Nothing has been sent for that new identity. Retry allocation locally. |
| `inode_rpc.c` 1645–1673, 1690–1697, 1785–1792, 2220–2225, 2763–2784 | NOT_PRIMARY. A missing or self hint makes the client skip that member. A different hint selects the target. Both paths call `rpc_writer_retry_pause`. The hinted path at attempt 15 or later can pause twice under a deadline. | The same RPC. Here it was a retained CREATE probe sent again to another member. |
| `efs_fuse/namespace.c` 84–99, 149–158 and `inode_rpc.c` 291–295, 1577–1592, 2230–2245, 2260–2278 | A separate **1 ms** wait after BUSY, network failure or STALE when the request remains active and incomplete. Retained CREATE returns BUSY to its caller and is outside the generic STALE retry set. A completed, unrevoked STALE can instead renew the identity once. | Resume with a probe, then submit if routed, admitted and unresolved. |

**NOTRUN for the numeric retry schedule by source alone.** The five permitted files reference `EFS_BUSY_PACE_MS(attempt)` without defining it. The helper established the actual gap and status. It did not record the hint or a sleep stack. No mount log contains the no-hint diagnostic from line 1667. That and the change of member support a redirect. The cap on operation-ID admission occurs before the first probe. The pending-create condition at `efs_fuse/open.c` 1002–1021 uses the caller's deadline. The background abandon retry at 1105–1110 does not run in this foreground exchange. The other two allowed files, `ops.c` and `progress.c`, supplied no additional fixed 50 ms create wait.

## G3 cells and the first two events

| Names requested | Probe RPCs | Submit RPCs | Pairs beyond one per create | Names at first extra pair | First submit reply of that callback |
| --- | --- | --- | --- | --- | --- |
| 80,000 | 80,634 | 80,318 | 318 | 65,537 OK replies, 65,534 opens returned, 65,538 creates submitted. Exact committed count **NOTRUN**¹ | STALE (11), member 1 |

¹ At both the extra probe and the extra submit of `shared2-m2`, request 130800, there were 65,537 successful final submit replies. This tightens G3's open-to-callback bounds to 65,537–65,538 using the wire replies and first submits. No simultaneous member count or receipt flag was recorded. This callback saw STALE twice and succeeded on its third submit, with **no** 50 ms pause. Across the 305 callbacks that repeated, the first submit returned BUSY in 225 and STALE in 80. The two 40,000-name cells in the original G3 remain **NOTRUN** because no repeat occurred there. The original G3 binary timing records lack status, so these statuses apply only to the requested new 80,000-name case.

The first **pause** was later, in `shared2-m3`, request 131224. At its start 65,595 opens had returned and 65,596 successful submit replies had arrived. At its end 65,601 opens had returned. Times are milliseconds from the first probe's send completion.

| Request | Member | Status | Sent, ms | Answer, ms | To next send, ms |
| --- | --- | --- | --- | --- | --- |
| Probe | 1 | BUSY | 0.000000 | 0.161283 | 2.636552 |
| Submit | 1 | BUSY | 2.797835 | 17.208782 | 1.071534 |
| Probe | 1 | NOT_PRIMARY | 18.280316 | 18.360547 | 50.069691 |
| Probe | 3 | BUSY | 68.430238 | 68.560114 | 0.011186 |
| Submit | 1 | OK | 68.571300 | 86.650734 | End |

With P for probe and S for submit, the patterns were 79,695 PS, 292 PSPPS, 12 PSPPSPPS and one PSPSPS. The 304 callbacks with consecutive probes accounted for all 316 pauses. The remaining gaps in repeated callbacks were at most 9.203 ms.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F and G. Ports 24240–24242. H4's split ran separately. The release holds had cleared before this run. Four mounts each created and closed 20,000 new names in the same fresh directory with 12 writers. Group roles and terms agreed on all three members at both endpoints. The G3 helper now saves the one-byte `rpc.status` at frame offset 5, including across split receives. The F build's protocol declarations supply field offsets and numeric status values when compiling the helper. It retained no names or payloads. Only the five listed C files were inspected for H3a.

I paired kernel CREATE callbacks by unique ID on each mount and placed complete retained CREATE intervals within them using a common monotonic clock. All 80,000 callbacks closed with no per-mount CREATE overlap, unmatched exchange or missing status. I initially selected gaps from 45 to under 60 ms in repeated callbacks. An independent scan of all recorded exchanges checked every consecutive probe pair without that filter and counted successful opens at the **start** of each gap.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nexth/series.py pause >nexth/pause.log 2>&1
```

Only the four private measured mounts loaded `timing.so`. The client built the helper and status map with the following commands.

```sh
B="$HOME/orcd/scratch/efs/astra-f-build-fstor007-20261229f"
gcc -O2 -std=gnu11 -shared -fPIC -I "$B/include" timing.c -ldl -o timing.so
gcc -O2 -std=gnu11 -I "$B/include" timing.c -ldl -o codes
./codes >codes.json
```

The source commands and logs are listed in [paths.md](paths.md). Verification and reduction used the saved results.

```sh
python3 -B nexth/remote.py fstor007 verify-pause
python3 -B nexth/report3.py
```
