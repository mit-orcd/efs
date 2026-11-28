# The soak's memory rule, replaced (Nov 28)

Items: [K183](../k/K183.md) (server memory), [K198](../k/K198.md) (mount memory);
the endurance group of the candidate run. Session S8.

**Verdict.** **The candidate run will read K183 NOTRUN** (and the soak judges
no K198 trend): its endurance group lasts 4 h and a trend needs 12 h. At the
default schedule this does not improve with length: members 1 to 5 are restarted
every 50 minutes and each mount every 2 hours. Only members 6 and 7, never
stopped, could be judged in runs over about 13.3 and 14.3 h, and the run would
still read NOTRUN for want of a judged mount. The mount cap can fail any run.
The rule is built, its unit tests pass and it fails no saved run. It does
**not** pass the two 12.5 h runs as a whole: every judged `efsd` and one mount
pass, the other mount reads NOTRUN. Live check: pending.

## What the old rule could and could not detect

`rss_plateau.assess_points()` on each uninterrupted write-load window: 120 s
warm-up, at least 360 s measured, growth over the window's last third at most
5 % of its peak, from two 10 s samples. The endurance profile required PASS for
every role.

- Could detect: a rise above 5 % of the peak inside one window's last third
  (1 to 7 MiB on a member of 20 to 140 MiB).
- Could not detect: steady growth below that, which on a member is 23 to
  85 MiB/h ([earlier analysis](soak-rehearsal-amd-20261127.md#rule-or-leak-the-saved-samples-by-instance-k183));
  any growth across windows or restarts; a mount over any size limit.
- Failed correct runs: both 4 h runs (18 of 97 and 10 of 105 windows) and both
  12.5 h runs ended with exit code 1 from this rule after every I/O check passed.

## The rule

One implementation, [`scripts/soak/memory_rule.py`](../../../scripts/soak/memory_rule.py),
used by [`soak.py`](../../../scripts/soak.py) and by the K183
[`judge.py`](../../../scripts/evidence/k183/judge.py) (its `judge()` and
[`slopes.py`](../../../scripts/evidence/s8/slopes.py)'s `fit()` moved there).

| Item | Value |
| --- | --- |
| Slope test (the K183 rule) | 10 minute medians of one process from 2 h after the start of its life in the load window; whole window and its second half; 95 % intervals widened for lag-1 autocorrelation. Level: late upper bound under 0.5 MiB/h, or whole upper under 0.5 and late upper under 1.0. Growing: late lower above 0.5, or whole lower above 0.5 and late lower above 0. Else undecided |
| Minimum life | 12 h inside the load window (K183's `MIN_LOAD`), samples in at least 90 % of the blocks; shorter or gappier: NOTRUN |
| `efsd` | slope test on `VmRSS`. Level: PASS; growing: FAIL; undecided: NOTRUN |
| Restarted `efsd` (more than one process for the member in the window) | listed, not judged, never counted as a pass. A member added during the window is judged from its start, if it then lives 12 h |
| Mount cap, every sample of every process, any run length | `VmRSS` over `EFS_CLIENT_META_MB` + `EFS_DCACHE_HARD_BYTES` + `_DRAIN_BYTES` + `_READ_BYTES` (read with `efs-mgmt settings --mount` after each mount) + the static variables' virtual size (from `/proc/PID/smaps`) + 128 MiB: FAIL |
| Mount slope test | on the part outside the bounded regions: resident memory minus static variables and anonymous mappings of 1 MiB or more (malloc arena heaps and thread stacks excluded from those), sampled once a minute. Level: PASS. Growing while those large mappings are level: FAIL. Growing while they are growing or undecided: NOTRUN |
| Restarted mount | each process that lived 12 h is judged; a shorter one is held to the cap only |
| Run | any process FAIL: FAIL. PASS only if every counted process passes, with at least one `efsd` and one mount among them. Else NOTRUN |
| Soak exit | FAIL fails the soak; NOTRUN does not. One `MEMORY <role> pid=N <verdict>: <reason>` line per process; `plateau.json` and `result.json` keep the report |
| Candidate run | row K183 now names `SK=memory`: it needs the memory verdict as well as the soak's. Other rows on `SK`/`SR` are unaffected |

**The 128 MiB allowance** covers what no setting bounds: at most 49.4 MiB
outside the regions in the saved 12.5 h runs (code, heap, arenas, stacks) plus
the 13 MiB put-ID table ([K198](k198-fuse-memory-20261128.md)), doubled and
rounded up. With default settings and a 48.5 MiB static size the cap is
816.5 MiB; the largest saved resident sample is 485.8 MiB.

**Why a growing mount is not simply FAIL.** Staging table rows are small heap
allocations, so they sit in the part outside the regions, and `/proc` cannot
separate them. Under the K183 load one mount grew about 3 MiB/h there for
about 9 hours while its table filled. The rule therefore fails that growth only
when the large mappings, where the chunk array grows with the same table, are
level. `EFS_DCACHE_BYTES` is a reclaim target inside the pools, not a further
region.

## Detection lengths

200 seeded synthetic series per cell, one process; "found" means FAIL in at
least 95 %. Noise is the spread between 10 minute medians: 0.7 to 2.8 MiB for
members (the K183 power levels; the saved 12.5 h series show 0.1 to 0.6), 0.3 and
1.0 MiB for the part outside a mount's regions (saved: 0.03 to 1.0 after the
table filled).

| Failure | Noise MiB | Shortest load at which it is found | Slope test alone, without the 12 h minimum | Below that |
| --- | --- | --- | --- | --- |
| `efsd` +1 MiB/h | 0.7 | 12 h (100 %) | 10 h | NOTRUN |
| `efsd` +1 MiB/h | 1.1 | 12 h (99.5 %) | 12 h | NOTRUN |
| `efsd` +1 MiB/h | 2.8 | 20 h (97.5 %; 39.5 % at 12 h, 84.5 % at 16 h) | 20 h | NOTRUN; at 12 h passed 0.5 % |
| mount over its cap | any | any length, one sample | not a slope test | found |
| mount +1 MiB/h outside, large mappings level | 0.3 | 12 h (100 %) | 6 h | NOTRUN |
| mount +1 MiB/h outside, large mappings level | 1.0 | 12 h (98.5 %) | 12 h | NOTRUN |
| mount +1 MiB/h outside, large mappings growing | any | never: NOTRUN | never | NOTRUN |

A level series was never failed from 12 h on. The test allows a leak to pass
in 1 of 200 series at the noisiest member level: its first version allowed none
and saw one. Without the minimum, the slope
test failed up to 6 % of level series at 4 h. The whole table:

```bash
python3 tests/test_memory_rule.py --table
```

## The saved runs, replayed

[`memory_replay.py`](../../../scripts/evidence/s8/memory_replay.py) feeds the
saved samples to the same code. These runs recorded no mount settings, so it
assumes the product defaults, and 48.5 MiB static size where no mapping snapshot
exists. Mount regions come from the 10 minute snapshots of the 12.5 h runs (a
block then needs one sample, not five). The 4 h and 15 minute runs kept no
mapping snapshot, so only the cap can be checked on their mounts.

| Run | Load | Memory | Per process | Largest mount `VmRSS` MiB |
| --- | --- | --- | --- | --- |
| 12.5 h, no stops, amd, `42923e467` | 12.5 h | NOTRUN, no FAIL | members 1 to 5 PASS (+0.02 to +0.22 MiB/h); `client-1` PASS; `client-0` NOTRUN, undecided (whole +2.08 [+1.12, +3.05], late +0.12 [-0.46, +0.69]) | 478.5 |
| 12.5 h, members 1 and 4 stopped, intel1 | 12.5 h | NOTRUN, no FAIL | members 2, 3, 5 PASS; 1 and 4 restarted, not judged; `client-1` PASS; `client-0` NOTRUN, undecided (whole +1.88, late +0.17) | 485.8 |
| 4 h endurance, `ced200c52` | 4 h | NOTRUN, no FAIL | nothing judged (restarts; under 12 h) | 190.4 |
| 4 h, schedule scale 4, `0b2c6c583` | 4 h | NOTRUN, no FAIL | nothing judged | 192.3 |
| 15 minutes | 0.25 h | NOTRUN, no FAIL | nothing judged | 147.0 |

Member slopes here differ from the K183 tables for the same processes because
K183's judge reads 60 s samples (`k183.jsonl`) and this replay the soak's 10 s
samples, which smooth each 10 minute median (member 5 of the run without stops,
whole window: -0.03 [-0.15, +0.09] there, +0.02 [+0.01, +0.04] here). The
refactored `judge.py` reprints the committed K183 server tables of both runs.

With 1 MiB/h added to every process of the 12.5 h runs (`--leak 1`): all 8
judged members FAIL; one of the 4 mount series FAILs (`client-1`, stop run) and
3 read NOTRUN because their large mappings were growing or undecided; no
process passes. So on real mount series the slope test mostly cannot say FAIL.

With `A` the evidence root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/evidence/s8/memory_replay.py A/k183-12h-20261127/long A/k183-stop-20261127/stops A/s8-20261127/run4h/out A/s8-20261127/run4hs4/out A/s8-20261127/run15/out
```

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/evidence/s8/memory_replay.py --leak 1 A/k183-12h-20261127/long A/k183-stop-20261127/stops
```

Output and the detection table: `/Users/mike/efs-artifacts/memory-rule-20261128/`
(`SHA256SUMS` sha256
`58924fbf3477eaf92137916ad30d09ac48ef449dc87de714c1aa8b086ed860b2`).

## The change to the candidate runner

The task named the soak and the judge, not the candidate runner. Without a change
there, K183 would read PASS from a soak that exits 0 having judged no memory. So
`scripts/candidate_plan.tsv` gives row K183 the gate `SK=memory`,
`scripts/candidate_run.py` reads the memory verdict from the soak's
`result.json` for such a row, and `tests/test_candidate_run.py` accepts and
tests the name. The plan file's change moves the plan hash that `--combine`
compares, together with the commit. To revert, restore the plan cell, those
lines and the test.

## Checks of the code

On the Mac, Python 3.9.6 and 3.15.2: `tests/test_memory_rule.py` (new, 2 to 4 s),
`tests/test_soak_driver.py`, `tests/test_candidate_run.py` (54 tests, one new)
PASS; `judge.py --self-test` PASS.

## Limits

- The 12 h minimum, the 2 h warm-up and the 0.5 MiB/h limit are K183's, fixed
  before its runs. The allowance and the large-mapping condition were chosen
  after reading the saved runs they are replayed on.
- A mount leak while the large mappings move, and any leak in large mappings
  that stays under the cap, are not found. Finding them needs the mount to
  report its staging table's resident bytes (a product change, not made).
- A restarted member's memory is not judged.
- The soak does not sample `raft.log`'s inode, so `judge()`'s rotation
  exception is not applied: a member whose memory follows that file could read
  growing before a rotation. In the 12.5 h replay no member did.
- A member leading a Raft group is not treated differently; an 8 MiB step on
  gaining leadership inside a judged window can read as growth.
- `scripts/evidence/ez/ez_soak.py` overrides the sampler, so its runs read
  memory NOTRUN.
- The one-off scripts `scripts/evidence/s8/analyze.py`, `detail.py` and
  `slopes.py` read the old report's `windows` and do not run on a new
  `plateau.json`.
- The replay of the saved runs is a script over evidence kept outside Git, not a
  unit test.
