# O4 · What was left after ENOMEM

| Mount | Call that got 12 | Paths checked | Second stat returned 0 | Name present once with size 4,096 | Old name present | New name present |
| --- | --- | --- | --- | --- | --- | --- |
| Original logging mount | stat | 2 | 2 | 2 | 2 | 0 |
| Original logging mount | rename | 2 | 2 | 2 | 2 | 0 |
| Unchanged plain mount | stat | 2 | 2 | 2 | 2 | 0 |
| Unchanged plain mount | rename | 2 | 2 | 2 | 2 | 0 |

**Neither of the two affected paths returned ENOMEM on the follow-up stat, on either the original mount or the plain remount. Both files appeared exactly once under the old name, each 4,096 bytes, with the same inode numbers on both mounts and neither destination name present.**

Tracker samples showed E0 shared cluster holds on both hosts. Each of the same two paths produced both errors, so the stat and rename rows overlap. There were two distinct file checks per mount.

## Method and commands

D was the last run with errno 12. I kept its cluster and original mount in place, returned the O3 holds and acquired a new shared pair for O4. The failed calls were at 12:22:00 UTC on 1 January 2027. The original-mount checks began at 12:33:31 UTC after the 45-minute workload finished. This tests a later follow-up, not an immediate retry. The prescribed checks were read-only. I did not issue a second rename.

I deduplicated the four error records by exact relative source path. For each path I called stat once and then listed that directory once, counting the old and new basenames. I detached the logging mount, then repeated the same checks once on the unchanged L binary with no timing helper. I verified the complete saved listings against the counts.

- `writer-21/batch-00003/a000032578` had inode 10,563,062. The directory contained 8,639 entries and no `r000032578`.
- `writer-23/batch-00003/a000032667` had inode 10,925,314. The directory contained 8,749 entries and no `r000032667`.

All three members agreed on member 1 leading groups 0 and 2 before and after both checks. The fresh plain mount used the original data from D. The three unchanged test servers on fcstor012 each kept one 64 GiB store over TCP. Both hosts used the normal login and build `7a1711b8fcea05ed47955c56dbe278e2334f2167`. I detached the plain mount and stopped all three members normally.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto"
python3 -B track.py take 'Package O / o4. Check the two paths with errno 12 on O3 D, ports 24340-24343, then unchanged plain mount and normal stop.' cluster
python3 -Bu control.py o3d after >o4/stop.log 2>&1
python3 -B track.py release >o4/releases.log
python3 -B report4.py --publish
```

The controller installed `follow.py` in the existing private run directory, signaled the waiting supervisor and collected both result sets and the shutdown records. See [paths.md](paths.md).
