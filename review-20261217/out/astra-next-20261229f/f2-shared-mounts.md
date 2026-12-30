# F2 · Concurrent creates in one shared directory

**The one-CREATE limit was per mount.** One, two and four mounts had one, two and four simultaneous CREATE submissions awaiting replies from the same member. The combined rate rose from 153.99 to 449.87 creates/s. The four-way overlap lasted 36.36 seconds in aggregate, well beyond a boundary timing effect.

| Mounts | Creates/s per mount | Creates/s in sum | Mean ms/create | Highest CREATE submissions in service at one member, by mount timers |
| --- | --- | --- | --- | --- |
| 1 | 153.99 | 153.99 | 77.886 | 1 |
| 2 | 135.48, 135.51 | 270.95 | 88.535 | 2 |
| 4 | 112.93, 112.47, 112.75, 112.92 | 449.87 | 106.329 | 4 |

The main rate uses all completions divided by the interval from the first call on any mount to the last return. Individual rates use each mount's own interval. The table below includes their arithmetic sum. At two and four mounts, the CREATE callbacks still peaked at **one per individual mount**.

| Mounts | Sum of individual rates | CREATE callbacks | Peak across mounts | Probe RPCs | Submit RPCs | Seconds at peak, submit only | Seconds at peak, either phase |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 153.99 | 20,000 | 1 | 20,000 | 20,000 | 61.208 | 63.551 |
| 2 | 270.99 | 40,000 | 2 | 40,000 | 40,000 | 45.040 | 47.143 |
| 4 | 451.07 | 80,000 | 4 | 80,352 | 80,352 | 36.359 | 38.562 |

| Mounts | Peak at member 1 | Peak at member 2 | Peak at member 3 | Submits beyond one per create |
| --- | --- | --- | --- | --- |
| 1 | 1 | 0 | 0 | 0 |
| 2 | 2 | 0 | 0 | 0 |
| 4 | 4 | 0 | 0 | 352 |

Each peak here counts requests sent and still awaiting a reply. All timed CREATE_RETAINED exchanges went to member 1, leader of both groups at all endpoints. Queued and in-transit time can be included. **Simultaneous CPU-active member handlers are NOTRUN** because the mount timers have no server-side entry or exit timestamps. The observation establishes concurrent outstanding work and a throughput increase.

The four-mount case reached 80,000 names and crossed the default split threshold. It also had 352 extra probe and submit pairs. Their cause is unresolved. The one- and two-mount cases stopped at 20,000 and 40,000. This is the prescribed per-mount load, with different final directory sizes.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once. Ports 24300–24302. A fresh three-member cluster served all three cases with a different initially empty shared directory per case. F3 ran on a separate cluster. One process per mount, 12 native threads per process, 20,000 successful exclusive creates and closes per mount, no external tracer. Each writer used a preopened directory descriptor and a distinct name prefix per mount. I released the prepared workers together. Milliseconds per create are the mean of all monotonic openat-through-close durations.

The E2 timer was adapted to these private mounts and member ports, retaining only the kernel callback headers and CREATE_RETAINED timing records. It records the interval from send completion to the last reply byte on the client host's common monotonic clock. Probe and submit are distinguished using the compiled probe offset in `include/efs/protocol.h` lines 197–198 and 1512–1517. See `src/client/inode_rpc.c` `create_request_rpc` 2220–2225 and `efs_client_create_resume` 2260–2278. The main peak uses submissions only. The member-by-member peak includes both probes and submissions. I matched each FUSE CREATE to its reply by unique request number in that mount. The overlap calculation processes interval ends before starts at equal timestamps. The timer has some unmeasured overhead.

The size threshold is in `include/efs/common.h` line 41 and `src/meta/dir_layout.c` `efs_meta_dir_note_entry` 27–42. No layout was inferred from the extra submissions.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextf/series.py shared >nextf/shared.log 2>&1
```

The client ran `gcc -O2 -std=gnu11 -pthread writers.c -o writers` and `gcc -O2 -std=gnu11 -shared -fPIC -I /home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/include timing.c -ldl -o timing.so`. Only the test mount children received `LD_PRELOAD` pointing to that run's timing helper. The per-mount `.times.bin`, `.callbacks.bin`, `.pairs` and per-case `.report.json` files retain the raw intervals and reductions. The local table command was `python3 -B nextf/report2.py`.
