# O3 · Does looking up old files move the first failure?

| Run | First errno 12, minute | Files present then | Mount resident MiB then | Calls with errno 12 in sum |
| --- | --- | --- | --- | --- |
| O2 · 90 min | 36 | 742,269 | 276.11 | 31 |
| C · 45 min | 10 | 212,304 | 272.65 | 28 |
| D · 45 min | 38 | 783,385 | 283.42 | 4 |

Tracker samples showed E0 shared cluster holds on both hosts for all three runs. The RSS figures come from the first error handler, before the next operation. Each count includes all ENOMEM calls in that run.

**With one extra random stat per create, C reached its first ENOMEM in minute 10, compared with minute 36 in O2 and minute 38 in D. Neither file count nor resident memory gave a fixed threshold, while every failure coincided with insufficient space in the mount’s 8 MiB metadata budget.**

## Checks on the comparison

| Run | Errno 12 in first 45 min | 496-byte refusals, full run | 80-byte refusals, full run | Earlier peak sampled RSS, MiB |
| --- | --- | --- | --- | --- |
| O2 · 90 min | 1 | 20 | 11 | 349.59 |
| C · 45 min | 28 | 8 | 20 | 315.42 |
| D · 45 min | 4 | 4 | 0 | 350.52 |

The mount's sampled RSS had already exceeded its first-error RSS in every run. The first refusals had 144, 32 and 240 bytes available respectively for requests of 496, 80 and 496 bytes. C made 925,484 successful extra stats. Its 28 failures occurred on 15 ordinary stats and 13 renames. D created 929,036 files and logged two failed stats and two failed renames. Comparing single runs identifies when the failures appeared. It cannot separate the effect of the extra work from shared-host variation.

**D · fuse_inode count — NOTRUN, not readable.** The normal login received EACCES (13) on all 45 attempts to read `/proc/slabinfo`. There was no privileged read. The minute-by-minute results are in `o3d/window/client/slab.csv`.

## Method and commands

Each short run used a fresh cluster and the same logging executable as [O2](o2-line.md). The 24 writers followed the same create, 4 KiB write, fsync, close, stat and rename loop, retaining every file. In C each writer then drew one name uniformly with replacement from its own successful creates to date, including earlier batch directories. It tracked the old name if rename failed. The random seeds were 2027010100 plus writer number. D ran the O2 workload and attempted the slab read once per minute.

Both groups stayed on member 1 in C and D. The three views agreed at both run boundaries and at every ten-minute sample and minute 45. All status samples showed three members up. I verified the helper replies against the same three O2SITE records per failure. All 32 last member answers in the two short runs were OK. O2 waited idle until C showed a 12, then C waited until D did. I stopped each superseded cluster normally. D stayed attached for O4. I released each pair of tracker holds after its measurement.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto"
python3 -B make3.py
python3 -Bu short.py o3c >o3c.log 2>&1
# While C had the shared holds, after its first ENOMEM
python3 -Bu control.py o2 finish
python3 -B track.py release
python3 -Bu short.py o3d >o3d.log 2>&1
python3 -Bu control.py o3c finish
python3 -B track.py release
python3 -B report3.py --publish
```

The controller verified the executable by file identity. Its initial string comparison on the O2 cleanup failed because the login path was a symlink. No signal was sent in that attempt. The resolved paths matched and the original supervisor detached and stopped normally.
