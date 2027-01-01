# J1 · Where one publication wrote its bytes

**Temporary sort files and `.d` together carried 81.3%, 89.5% and 90.3% of member 1's writes.** Total writes per directory name rose from **1,815.62** to **2,364.62** to **2,456.06 bytes** at the three sizes.

| File kind | Bytes at 10,001 | Bytes at 40,001 | Bytes at 60,001 | Bytes/name at the three sizes |
| --- | --- | --- | --- | --- |
| .a | 0 | 0 | 0 | 0.000000 / 0.000000 / 0.000000 |
| .d | 3,121,248 | 12,481,248 | 18,721,248 | 312.093591 / 312.023399 / 312.015600 |
| .i | 320,064 | 1,280,064 | 1,920,064 | 32.003200 / 32.000800 / 32.000533 |
| .n | 80,008 | 320,008 | 480,008 | 8.000000 / 8.000000 / 8.000000 |
| .r | 1,780,337 | 7,120,337 | 10,680,337 | 178.015898 / 178.003975 / 178.002650 |
| manifest | 1,212,544 | 1,212,544 | 1,212,544 | 121.242276 / 30.312842 / 20.208730 |
| sort .tmp | 11,643,520 | 72,172,800 | 114,351,680 | 1,164.235576 / 1,804.274893 / 1,905.829570 |
| .copy | 312 | 312 | 312 | 0.031197 / 0.007800 / 0.005200 |
| .c | 16 | 16 | 16 | 0.001600 / 0.000400 / 0.000267 |
| Total | 18,158,049 | 94,587,329 | 147,366,209 | 1,815.623338 / 2,364.624109 / 2,456.062549 |

These are logical bytes returned by successful writes, grouped by the pathname at the time of the call. The last column follows the size columns from left to right. The two small extra rows preserve the full measured totals. The three traces came from shared fcstor012 and fstor007, with E0 cluster holds on both around each publication. I2 started after the I3 measurements. H2, H3 and the earlier release overlap had ended before the H4 change.

## Growth across these three observations

| Kind | Observed growth with N names in the changed directory |
| --- | --- |
| .a | The published file grew in step at 24 bytes/name. No traced write used the final .a pathname. |
| .d | In step, 312 × N + 936 bytes, including the parent's .d. |
| .i | In step, 32 × N + 32 bytes. |
| .n | In step, 8 × N bytes. |
| .r | In step, 178 × N + 159 bytes. |
| manifest | Fixed at 1,212,544 written bytes. |
| sort .tmp | Faster than the name count across these sizes. The traces contain 9, 39 and 59 distinct sort paths. |
| .copy | Fixed at 312 bytes in 0001.d.copy. |
| .c | Fixed at 16 bytes in 0000.c. |

Only the sort writes grew faster than the directory population. The first and last samples differ by 640.44 total bytes/name. Sort bytes/name alone rose by 741.59, partly offset by spreading the fixed manifest cost over more names.

## Cross-check against the completed files

| File kind | Bytes at 10,001 | Bytes at 40,001 | Bytes at 60,001 | Bytes/name at the three sizes |
| --- | --- | --- | --- | --- |
| .a | 240,024 | 960,024 | 1,440,024 | 24.000000 / 24.000000 / 24.000000 |
| .d | 3,120,936 | 12,480,936 | 18,720,936 | 312.062394 / 312.015600 / 312.010400 |
| .i | 320,064 | 1,280,064 | 1,920,064 | 32.003200 / 32.000800 / 32.000533 |
| .n | 80,008 | 320,008 | 480,008 | 8.000000 / 8.000000 / 8.000000 |
| .r | 1,780,337 | 7,120,337 | 10,680,337 | 178.015898 / 178.003975 / 178.002650 |
| manifest | 1,212,512 | 1,212,512 | 1,212,512 | 121.239076 / 30.312042 / 20.208197 |
| Total | 6,753,881 | 23,373,881 | 34,453,881 | 675.320568 / 584.332417 / 574.221780 |

This second table gives lengths of the seven replaced files, excluding files carried over unchanged. It answers how much of each file kind remained in the new view. For example, the final .a files occupied 240,024, 960,024 and 1,440,024 bytes. Adding those lengths again to the write table would exceed the measured totals. The inventories do not reveal which earlier pathname supplied those bytes.

## Method and commands

I used the saved member 1 reductions and before/after file inventories for [I3 steps 2 and 5](../astra-next-20261230i/i3-one-create.md) and [the H4 create after the quiet hour](../astra-next-20261230h/h4-quiet-hour.md). All used EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. I checked for one publication, zero failed or unresolved catalogue calls, the same file names in both inventories and exact agreement with each original pwrite64 total. I grouped every name containing `.tmp` with temporary sort files. For the length check I selected the same paths with different inodes in consecutive inventories. These coefficients describe the measured names and layout. The records cover one member only.

J1 required no host work. [paths.md](paths.md) names the inputs, per-file CSV and report generator.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj
python3 -B report1.py
```
