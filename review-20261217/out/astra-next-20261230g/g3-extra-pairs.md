# G3 · The first repeated CREATE exchange

**Yes. In this run the first extra probe came after 65,580 successful creates, already past 65,536.** There were no extras at 40,000 names. At 80,000 there were 305 extra probe/submit pairs plus 305 additional probes. Every repeated exchange included a gap close to 50 ms.

| Names at end | Creates | Probe RPCs | Submit RPCs | Pairs beyond one per create | Names when first extra pair was sent | First submit reply status |
| --- | --- | --- | --- | --- | --- | --- |
| 40,000 | 40,000 | 40,000 | 40,000 | 0 | NOTRUN¹ | NOTRUN¹ |
| 80,000 | 80,000 | 80,610 | 80,305 | 305 | 65,580–65,584 at first extra probe, 65,586–65,590 at repeated pair (exact NOTRUN²) | NOTRUN³ |

¹ **NOTRUN** because no extra pair occurred.  
² **NOTRUN** for the exact committed count. Four callbacks were in flight. The lower bound counts successful openat returns, the upper bound counts CREATE callbacks started. No other application changed the directory.  
³ **NOTRUN** because the F2 timer stores reply message type (126) but omits the operation status.

## The 305 repeated pairs

For the 80,000-name case, let P mean probe and S mean submit. There were 79,706 PS callbacks, 283 PS-PPS and 11 PS-PPS-PPS. Thus 294 callbacks repeated, 11 twice. Each repetition added two probes and one submit. The four mounts accounted for 85, 71, 68 and 81 extra submits respectively.

The first affected callback was `shared2-m0`, FUSE request 131256. Offsets use the first probe's send completion as zero.

| Request | Member | Send complete, ms | Reply complete, ms | Reply type |
| --- | --- | --- | --- | --- |
| Probe | 3 | 0.000000 | 0.190156 | 126 |
| Submit | 3 | 6.055582 | 19.046451 | 126 |
| Probe | 3 | 20.085225 | 20.165987 | 126 |
| Probe | 1 | 70.236991 | 70.362530 | 126 |
| Submit | 3 | 70.375780 | 90.812836 | 126 |

The first extra probe went to member 3. Its reply was followed by a 50.071 ms gap, then an additional probe to member 1 and a submit to member 3. At both the latter sends 65,586 opens had returned and 65,590 callbacks had started. Across all 305 repetitions the gap from the first extra probe's reply to the next probe's send completion ranged from 50.042 to 50.148 ms, median 50.085 ms.

The leaders of groups 0/2 were 1/3 at every endpoint. All ordinary exchanges in the smaller case went to member 1. In the larger case every submit went to member 3, and the 305 probes to member 1 all occurred within repeated exchanges. [F2](../astra-next-20261229f/f2-shared-mounts.md) had leaders 1/1 and 352 extra pairs. The timing and routing narrow where to look. The missing status prevents a diagnosis of what triggered the repetition.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F. Ports 24260–24262. G2 was running on a separate cluster. Four fresh mounts per case, 12 native writers per mount, a new empty shared directory for each size, 10,000 then 20,000 exclusive creates and closes per mount. The F2 timing helper was pointed at G's private paths and ports. It stored callback IDs, monotonic intervals and CREATE_RETAINED request flags, member numbers and reply types. No product counters were added.

I matched incoming and outgoing callbacks on each mount by unique ID, then assigned each probe and submit by its complete interval within a CREATE callback. No callback overlapped another CREATE on its mount. All 120,000 callbacks closed and all timed RPCs matched. I sorted the four mounts' timestamps on the same monotonic clock and compared the first extra sends with the raw `.pairs` open-return timestamps. The saved `.attempts.csv` records each exchange. The counts are restricted to these successful creates.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextg/series.py shared >nextg/shared.log 2>&1
```

The client ran `gcc -O2 -std=gnu11 -pthread writers.c -o writers` and `gcc -O2 -std=gnu11 -shared -fPIC -I /home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/include timing.c -ldl -o timing.so`. Only the private G3 mounts had the timing helper preloaded.

```sh
python3 -B nextg/remote.py fstor007 first-extra
python3 -B nextg/report3.py
```
