# N3 · Drift over 90 minutes

**Create rates declined even with an empty tree of files, but keeping all files increased the decline from 6.31% to 22.11%. M5’s first 90 minutes fell between them at 11.45% with 875,633 files present. B recorded nine stat and three rename failures, all ENOMEM (12), while A recorded none.**

| Run | Creates/s 1–10 | 41–50 | 81–90 | Change | Files present | Store bytes 1 | Store bytes 2 | Store bytes 3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A · unlink all | 343.99 | 330.90 | 322.28 | -6.31% | 0 | 12,320,768 | 12,320,768 | 12,320,768 |
| B · keep all | 374.62 | 317.67 | 291.78 | -22.11% | 1,768,419 | 34,778,370,048 | 34,778,370,048 | 34,778,370,048 |

- **A** The initial leaders of groups 0 and 2 were members 1 and 3. I moved group 2 once to member 1 and waited for all three views to agree. All three raft-status views agreed on member 1 for both groups before and after all 2 cells. Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads.
- **B** The initial leaders of groups 0 and 2 were members 1 and 2. I moved group 2 once to member 1 and waited for all three views to agree. All three raft-status views agreed on member 1 for both groups before and after all 2 cells. Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads.

| Run | Call | errno | Count | First minute | Last minute |
| --- | --- | --- | --- | --- | --- |
| A | None seen | None seen | 0 | None seen | None seen |
| B | rename | ENOMEM (12) | 3 | 43 | 43 |
| B | stat | ENOMEM (12) | 9 | 30 | 70 |

M5’s corresponding ten-minute rates were 352.115, 320.465 and 311.785 creates/s on the same build with E0 sharing the hosts. M5 averaged 24.000, 23.000 and 23.998 active writers in those windows, respectively. Both new runs kept all 24 writers active. Relative to M5, A started slower and finished faster, while B started faster and finished slower. The decline tracks the number of files retained more closely than elapsed time alone. The runs also differed in unlink work, and one run per condition cannot separate elapsed time from cumulative operations, storage growth or shared load.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. Each run had a fresh cluster and one plain mount. The 24 writers started together and worked for 5,400 seconds each, rolling to a fresh directory after every 10,000 files. Each opened a new file exclusively, wrote 4,096 bytes containing the writer and sequence numbers, called fsync, closed, checked the size and renamed within the directory. A then unlinked each file. B kept every file. Writers logged failures as they occurred and continued without retrying failed calls. Each error record gives the writer, minute, operation, errno, batch directory number, name and monotonic timestamp. ENOMEM identifies the observed error code. These measurements do not locate the allocation failure.

Each writer logged 90 separate one-minute counts. Creates count successful write, fsync and close completions. Each reported rate sums its ten minute bins and divides by 600. Changes use unrounded rates. The end count includes operations that finished after the clock stopped. A completed 19 additional creates during drain. B completed 9 additional creates during drain. A created and removed 1,792,235 files. B completed 1,768,419 creates. I listed all 192 batch directories per run after the last status sample. Each listing total matched successful opens less successful unlinks, including files whose rename failed.

I collected `efs-mgmt raft-status` from all three members and `efs-mgmt status` at minute zero and every ten minutes through minute 90. All samples agreed with the boundary checks and terms stayed fixed within each run. Store bytes are the final valid `used` fields in member order. The comparison uses the first 90 rows of `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm/m5/minutes.csv` from [M5](../astra-next-20261231m/m5-four-hours.md).

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn"
python3 -Bu run.py n3a >n3a.log 2>&1
python3 -Bu run.py n3b >n3b.log 2>&1
```

```sh
python3 -B drift.py n3a
python3 -B report3.py --publish
```
