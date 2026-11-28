# The soak's memory rule, replaced (Nov 28)

Items: [K183](../k/K183.md) (server memory), [K198](../k/K198.md) (mount memory);
the endurance group of the candidate run. Session S8.

**Verdict.** **The candidate run will read K183 and K198 NOTRUN**: its
endurance group lasts 4 h and a memory trend needs 12 h. At the default schedule
this does not improve with length: members 1 to 5 are restarted every 50 minutes
and each mount every 2 hours. Only members 6 and 7, never stopped, could be
judged in runs over about 13.3 and 14.3 h, and the run would still read NOTRUN
for want of a judged mount. The mount cap can fail any run. The rule is built,
its unit tests pass, it fails no saved run, and the 15 minute live soak ended
with exit code 0 and memory NOTRUN on all 18 processes. It does **not** pass the
two 12.5 h runs as a whole: every judged `efsd` and one mount pass, the other
mount reads NOTRUN.

**Decided Nov 28 by the user** (relayed by the coordinator): the two existing
12.5 h runs are the evidence for K183 and K198, and no new 12 h soak is required
for alpha. The rule and both rows' `SK=memory` stay: a 4 h candidate soak that
reads them NOTRUN for the trend is accepted, and the cap check still fails a run.
Owed after alpha: a soak of at least 12 h that leaves members and one mount
unstopped. The decision does not change what this rule reads on those runs.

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
| Candidate run | rows K183 and K198 now name `SK=memory`: they need the memory verdict as well as the soak's. Other rows on `SK`/`SR` are unaffected |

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

## Live check

15 minute rehearsal soak, source `0d220a9b60bf15f61a7583037ffe98ac4b80d560` (the
rule committed first in `b81ec9f86`; `0d220a9b6` adds the sampler race fix and
the ez soak's load window; run before devel's wave 147 was merged, and
`scripts/soak.py` and `scripts/soak/` are unchanged since),
intel1 (8 CPUs, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python
3.12.15, stores on `/home`), TCP on loopback, O_DIRECT, quota 8G, fault
daemon, product default settings, 256 files per mount, verify every 180 s, ports
18700 to 18706. Binaries (sha256 prefixes): `efsd` `72218a5d`, `efs-fuse`
`e7073e28`, `efs-mgmt` `76522935`, `tests/faults/efsd` `5abc6c67`. Nov 28,
15:57:31Z to 16:15:59Z.

**Result: exit code 0, soak PASS, memory NOTRUN.** All 9 scheduled events ran;
5,194 `fsync` and 650 append-plus-`fsync` acknowledgements; 6 read-back verifies
passed. The settings of all 5 mount processes were read and each got a cap of
817.5 MiB (static 49.5 MiB). Largest mount `VmRSS` 175.4 MiB. Mount region
samples came every 60 s (largest gap 60.1 s); outside the regions 5.2 to
18.3 MiB. `candidate_run.py`'s failure and NOTRUN line patterns match nothing in
the soak's output. The old rule would have had no verdict on this run either (80
of 80 windows too short) and its rehearsal profile accepted that, so exit code 0
alone does not tell the rules apart: the run shows that the new sampling, the cap
read from a live mount and the report work on a real cluster. On the host, `test_memory_rule.py`, then without the saved
runs, took 1.7 s (budget row 5 s) and `test_soak_driver.py` passed.

| Process | Verdict | Reason printed |
| --- | --- | --- |
| `client-0`, 3 processes | NOTRUN | peaks 175.4, 171.9, 152.7 MiB within cap 817.5; 0.19 h and 0.06 h in the window, under 12 h; the last has no sample in it |
| `client-1`, 2 processes | NOTRUN | peaks 173.5, 148.8 MiB within cap; 0.25 h, under 12 h; no sample in the window |
| members 1 to 4, 2 processes each; member 5, 3 | NOTRUN | restarted in the load window |
| members 6 and 7 | NOTRUN | 0.03 h in the load window, under 12 h |

The settings are read about 5 s after mount. A pool that the mount shrinks to fit
a cgroup limit at its first buffer allocation may not show yet; shrinking only
makes the cap looser. On this host the values equal the defaults.

A first start at 15:56Z was refused before anything ran: `soak.py` accepts only
ports 19000 to 19993, and this session was given 18700 to 18799. The run used a
launcher outside the repository that sets the port after the check, as the K183
driver does:

```python
import sys
sys.path.insert(0, 'scripts')
import soak
init = soak.Soak.__init__
def on_task_ports(self, a):
    a.port_base = 18700
    init(self, a)
soak.Soak.__init__ = on_task_ports
sys.exit(soak.main(sys.argv[1:]))
```

Reproduce on a Linux host with fuse3 and `~/bin/edelete`, from a tree of that
commit (the work and output directories must not exist); on a host with free
19xxx ports, `scripts/soak.py` replaces the launcher:

```bash
make -j8 EFS_GIT_ID=$SHA all tests/faults/efsd
```

```bash
python3 ports.py --work $HOME/efs-s8/w --out $OUT --seconds 900 --profile rehearsal --verify-seconds 180 --source $SHA
```

Evidence: `intel1:/home/maik/efs-artifacts/s8-20261127/memrule2/` (41 listed
files, `SHA256SUMS` sha256
`6082f4084c87ad185775e17b904e950831539974f98998b1550ece78f08dc2e0`; the refused
start and the host unit test logs in `memrule/`, `81d4b41e8cc99a8d9ff64d1a8ea963ea2c9dbe52993f4fc22a135de8bfaf9c2e`),
copied to `/Users/mike/efs-artifacts/memory-rule-20261128/host/` and verified
there. The soak removed its work directory; `~/efs-s8` was removed afterwards.

### Rerun on the merged head

Same host, recipe, ports and launcher, source
`64869912eaeae906bbe9a2e8eef62c3bfe2e507f` (this rule with devel `595b1266d`,
waves 147 and 148, protocol 7), Nov 28, 16:54:25Z to 17:12:50Z. Binaries:
`efsd` `fe8e2198`, `efs-fuse` `2ed80c9e`, `efs-mgmt` `b281d496`,
`tests/faults/efsd` `9fc36fc3`. On the host `test_memory_rule.py` (1.6 s, with
the saved runs), `test_soak_driver.py`, `test_soak_transport.py` and
`test_candidate_run.py` passed.

**Result: exit code 0, soak PASS, memory NOTRUN on all 18 processes.** 9 events,
5,236 `fsync` and 656 append-plus-`fsync` acknowledgements, 6 verifies; 5 mount
caps of 817.5 MiB (static 49.5 MiB), largest mount `VmRSS` 194.9 MiB, region
samples at most 60.0 s apart; the candidate runner's failure and NOTRUN line
patterns match nothing. Evidence:
`intel1:/home/maik/efs-artifacts/s8-20261127/memrule3/` (46 listed files,
`SHA256SUMS` sha256
`fb15e561c47763016414aa80afe5ab9433fde3b0c10dc78ae157a15aa0c75ecf`), copied to
`host/memrule3/` of the Mac directory above and verified; that directory's
`SHA256SUMS` now lists 101 files, sha256
`b69178b95f2a86526a04f27a2d50147496d51a34e380b54c70282368e8b4958e`.
`~/efs-s8` was removed again.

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

Output and the detection table: `replay.txt`, `replay-leak.txt` and
`detection-table.txt` in `/Users/mike/efs-artifacts/memory-rule-20261128/`.

`tests/test_memory_rule.py` replays the same five runs from
`tests/memory_rule_saved.json` (95 KB): per process the first, last, window-edge
and peak samples, five copies of each 10 minute median for a member judged on its
trend, and the mapping snapshots. It requires all 131 printed lines, which were
checked equal to `replay.txt`, and the PASS and FAIL counts. Regenerate with:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/evidence/s8/memory_replay.py --reduce tests/memory_rule_saved.json A/k183-12h-20261127/long A/k183-stop-20261127/stops A/s8-20261127/run4h/out A/s8-20261127/run4hs4/out A/s8-20261127/run15/out
```

## The change to the candidate runner

The task named the soak and the judge, not the candidate runner. Without a change
there, K183 and K198 would read PASS from a soak that exits 0 having judged no
memory. So `scripts/candidate_plan.tsv` gives both rows the gate `SK=memory`
(K198's row arrived from devel in wave 147),
`scripts/candidate_run.py` reads the memory verdict from the soak's
`result.json` for such a row, and `tests/test_candidate_run.py` accepts and
tests the name. The plan file's change moves the plan hash that `--combine`
compares, together with the commit. To revert, restore the two plan cells, those
lines and the test.

## Checks of the code

On the Mac, Python 3.9.6 and 3.15.2: `tests/test_memory_rule.py` (new, 2 to 4 s),
`tests/test_soak_driver.py`, `tests/test_candidate_run.py` (54 tests, one new)
PASS; `judge.py --self-test` PASS. Not run: `make test` or the full gate on the
merged head on a Linux host.

## Proposed row text (for the coordinator; no row file was edited)

> **K183.** Owners: `scripts/soak/memory_rule.py`, `scripts/soak.py`. The soak's
> two-sample rule is replaced (Nov 28, S8;
> [page](../2026-11/soak-memory-rule-20261128.md)): members are judged by the
> K183 slope rule when they live 12 h without a restart, shorter reads NOTRUN and
> no longer fails the soak. A 15 minute live soak ended rc 0, memory NOTRUN. The
> candidate plan now asks the row for the soak's memory verdict, so the 4 h group
> will read it NOTRUN; at the default schedule members 1 to 5 are never judged at
> any length. Replayed on the two 12.5 h runs, the new rule passes every judged
> member. Decided Nov 28 by the user: the 12.5 h runs are the row's evidence. Owed
> after alpha: a soak of at least 12 h (20 h for a noisy member) that leaves
> members and one mount unstopped. Blocks alpha: no.

> **K198.** The soak now fails any mount sample over settings + static + 128 MiB
> (817.5 MiB at defaults; peaks seen 485.8), at any run length, and judges the
> growth outside the bounded regions only for a mount process living 12 h
> ([page](../2026-11/soak-memory-rule-20261128.md)). In the candidate's 4 h group
> the cap is checked and the row still reads NOTRUN. Replayed on the 12.5 h runs:
> the lighter mount passes, the heavier one is undecided while its table fills.
> Decided Nov 28 by the user: the 12.5 h runs are the row's evidence. Owed after
> alpha: a soak of at least 12 h that leaves members and one mount unstopped. Also
> owed: unlinked closed files stay in the staging table until the cap pushes them
> out; no hard cap on resident memory; the 210 MiB fall is inferred. Blocks alpha:
> no.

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
- K183 and K198 read one run-level verdict: a mount over its cap fails K183, a
  member leak fails K198, and K183 cannot pass without a mount that lives 12 h.
  A verdict per process kind would separate them (not built).
- `scripts/qualify.py`'s soak gate reads the exit code only, so it now passes an
  endurance soak whose memory is NOTRUN; the old rule failed that. The verdict is
  in the soak's `result.json`.
- `make test-soak` (not part of `make test-all`) prints the `MEMORY ... NOTRUN`
  lines, which `make_test_summary.sh` would list as NOTRUN if that target were run
  through it.
- `scripts/evidence/k183/run.py` subclasses the soak and now inherits the cap
  read; not run since, and a mount under massif may be refused by it.
