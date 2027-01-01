# I1 · Cost of the repeated CREATE pauses

**The 316 pauses used 2.04% of the four mounts' combined run time. The median paused create took 83.946 ms longer than an ordinary create, a factor of 12.38.** The difference includes the rest of the retries and their server waits.

| Mount | Creates | Creates with a pause | Pauses | Summed pause time, s | Mount run time, s | Pause share |
| --- | --- | --- | --- | --- | --- | --- |
| shared2-m0 | 20,000 | 83 | 89 | 4.457496 | 194.392078 | 2.2930% |
| shared2-m1 | 20,000 | 62 | 65 | 3.255438 | 192.494091 | 1.6912% |
| shared2-m2 | 20,000 | 83 | 85 | 4.257494 | 194.971305 | 2.1837% |
| shared2-m3 | 20,000 | 76 | 77 | 3.856382 | 193.561574 | 1.9923% |
| All four | 80,000 | 304 | 316 | 15.826809 | 775.419049 | 2.0411% |

| Kernel CREATE to FUSE reply | Calls | Median, ms | 99th percentile, ms |
| --- | ---: | ---: | ---: |
| With a pause | 304 | 91.320082 | 156.775343 |
| Ordinary probe and submit, no pause | 79,695 | 7.374138 | 30.540153 |

The one remaining create, request 130800 on m2, retried twice after STALE and took 18.485855 ms without a 50 ms pause. It is included in the mount totals. Including it in the no-pause group gives 79,696 calls with a 7.374178 ms median and a 30.540153 ms 99th percentile. Twelve paused calls had two pauses each.

**Retry schedule.** At attempts 0, 1, 2, 3 and 4 or later, `EFS_BUSY_PACE_MS` gives **50, 100, 200, 400 and 800 ms**, respectively (`include/efs/busy_pace.h`, line 6, at the measured tag).

The combined row weights by mount time. On the common wall clock at least one mount was paused for 15.116108 of 194.971306 seconds (7.75%), counting simultaneous gaps only once. Other mounts could still work. Neither share estimates a speedup from eliminating the wait.

## Method and commands

I used only [H3's retained 80,000-name run](../astra-next-20261230h/h3-fifty-ms.md) with four mounts and 12 writers per mount. Both hosts were shared. The tracker also listed the E0 shared cluster on fstor007 and fcstor012. H4's separate cluster was splitting a directory. No new benchmark was run for I1. The retained binary records were on fstor007. I copied them read-only during I3's existing checkout, verified SHA-256 and performed the analysis on the Mac.

I paired kernel CREATE reads and FUSE reply writes by mount and request ID. No two CREATE callbacks on one mount overlapped. I assigned each retained CREATE exchange by containment, checked all 160,952 against H3's attempts CSV and independently matched the 316 gaps to the retries CSV. A pause starts at the NOT_PRIMARY answer to a probe and ends at completion of the next probe send. The mount run spans its first writer's open start through its last close return. Median averages the two central observations for even samples. The 99th percentile is the observation at rank ⌈0.99 × count⌉.

The tag `v1.0.3-alpha` resolves to `cb0b11071875293ca12c922ddaca019176bfc16a`. See [paths.md](paths.md) for the input files, checksums and per-call CSV.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexti
git -C /Users/mike/git/efs show cb0b11071875293ca12c922ddaca019176bfc16a:include/efs/busy_pace.h
python3 -Bu historic.py >historic.log 2>&1
python3 -B cost.py
python3 -B report1.py
```
