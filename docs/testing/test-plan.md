# Test plan: alpha, beta, production

Written Dec 19, 2026; the chain was replaced on Dec 29, 2026 (change, group, release). Status: the alpha rule is the user's. The beta and production
tiers are a proposal and wait for his decision. Nothing in the driver, the group
table or a run book was changed for this page.

## Why this page exists

A release candidate today runs every group in
[`scripts/candidate_groups.tsv`](../../scripts/candidate_groups.tsv): 69 rows, of which
13 are placeholders (a command that prints a line and exits 1). The 51 groups with a
measured time took 89,981 s (25.0 h) of test time in candidate 4 when added up, and
five more have no measured time. That is a production bar, applied to an alpha.

The user's rule for alpha (Dec 19, 2026):

> i think we have way too many tests, these are like production grade tests
>
> for alpha i think we have the posix suites and tests that specifically qualify a fix

## The three tiers

| tier | what it has to show | set | test time, one after another |
| --- | --- | --- | --- |
| alpha | POSIX behaviour holds over TCP and over RDMA, and every fix that is counted for the release has its own test green | unit gate, POSIX suites and fix tests, on both transports where an RDMA form exists | 5.6 h measured, plus the open items below |
| beta (proposal) | the same on a larger cluster, plus one long run | alpha, plus the groups in the beta table | 16.3 h |
| production (proposal) | endurance on both transports, fuzzing, all cluster sizes | every group | 25.0 h, plus what is not built yet |

Test time is the sum of the groups' run times in candidate 4 (24- and 32-core hosts).
Groups run side by side on several hosts, so a run takes as long as its longest lane:
the two 4-hour soaks set that for production and beta. Hosts with 8 cores are slower
and were not measured.

### Alpha runs on two clusters side by side

The user's rule (Dec 19, 2026): "this can be run in parallel on two clusters, tcp and
rdma, there are two clusters on orcd medium that support all of that". The tracker
names them `orcd-medium1` (4 nodes) and `orcd-medium2` (3 nodes), client `fstor007`.

| side | groups | test time | longest group |
| --- | --- | --- | --- |
| TCP | sections 1 to 3, with `SIT`, `Hg`, `SANA`, `SANT` | 25,162 s (7.0 h) | `SIT`, 8,352 s (2.3 h) |
| RDMA | `Q3R`, `OR`, with `SIR` | 15,838 s (4.4 h) | `SIR`, 6,966 s (1.9 h) |

With each side's groups spread over its hosts, an alpha run takes about as long as
its longest group: 2.3 h, or 84 min (`Q3R`) without `SIT` and `SIR`.

What stands in the way of the two medium clusters today (tech lead, from the
tracker): `orcd-medium1` is fcstor007 to 010 and `orcd-medium2` is fcstor011 to 013,
and those nodes are servers only, with no mounts allowed. Every group starts its own
members and its mount on the one host it runs on, so none can run there as it is.
Using the medium clusters as clusters, with members on their nodes and a mount from
`fstor007`, needs cells with members on separate nodes. They are not built.

What works now with the same run time: the two sides on the four mount-capable
hosts, TCP on fcstor003 and fcstor004, RDMA on fcstor005 and fcstor006.

## The chain: change, group, release (Dec 29, 2026)

The user (Dec 28, 2026): "make sure no sub sessions are testing more than they need, that is according to the test
process", and (Dec 29, 2026): "I think code changes can be made in a couple of areas and then grouped for testing".
The chain of Dec 19 ran every single change through the unit lists, the POSIX suites on a small cluster and the POSIX
suites over TCP and over RDMA, and the release gate ran them once more. This section replaces it. The chart is in the
EFS tracker at `/ui/board/test-chain.svg`.

A test runs at the lowest level that can show what it has to show, and once there.

| level | when | what runs, once | who |
| --- | --- | --- | --- |
| 1. Change | every change, before it is handed over | its regression test, red on the base commit and green on the change; the unit tests and the slicer tests that `scripts/tests_for.py` gives for a changed file or subsystem, and of the mounted tests only those that name the changed path (the other mounted tests it lists belong to the group: a change to a central file such as `raft_host.c` gets 277 units and 97 mounted lines, and the group runs those anyway); the sanitizer entries that hold a touched file, once (`EFS_SAN_ONLY`): the thread sanitizer's for threaded code, and the address sanitizer's (added Dec 29 on the tech lead's proposal: on Dec 13 a publication change was equal to devel in `make test` and only that entry showed the defect) | the session that makes the change |
| 2. Group | when the changes planned together are joined on one branch; they may come from several areas | `make test` and `make test-long`; one mounted run of each changed path; the four POSIX suites over TCP and over RDMA at the same time | one worker for the group |
| 3. Release | once per version, when everything planned for it is merged | the release gate: the alpha set, TCP and RDMA at the same time (no speed comparison: D260, Dec 30) | the gate sessions |

Between the levels: Fable reviews each change (code, its red and its green) and the group's results, and the tech lead
merges into local devel at a commit with Fable's go ([D206](../status/decisions.md)). The user decides what is his:
release scope, pushes, deletions.

**What a group is.** The changes meant for one release or one landing, made in one or several areas, joined on one
branch. A change waits for its group; it does not get the group's tests alone. One change can be a group of its own when
nothing else is ready and it should not wait.

**No test twice.** A test that has a result on a commit is not run again on that commit. A test runs again only for one
of these reasons, and the reason is written beside the run:

- the code it tests changed since its last result;
- it failed and the failure has to be placed (test, host or product);
- it never ran to an end (NOTRUN), and the cause is removed.

A repeat to get a green, a second series beside a first, a rehearsal on a head that is not the final one, and a whole
list run beside the gate part that holds the same tests are not reasons.

**After a late repair.** When a failure at level 2 or 3 is repaired, the repair is a change of its own (level 1), and
then only the failed test and the tests of the files the repair touched run again on the new head. The rest of the
group's or gate's results stand, with the commit they ran on named beside them.
The four POSIX suites over TCP and over RDMA always run once on the final commit, whatever the repair touched: they take
minutes, and a release has them on its own commit.

**The release gate and level 2.** A part of the gate whose tests ran at level 2 on the very commit the gate runs on is
not repeated; the gate cites that result. A gate script that changed and has no whole result of its own is tried once
before the gate; a script that did not change is not.

**Hosts.** The tracker alone says which hosts and clusters are free. Mounts only on the hosts it lists as mount
clients. The standing clusters of the Dec 19 chain (`orcd-mini-chain`, `orcd-medium1`, `orcd-medium2`) are not kept
running; a group starts its own members.

When a test finds an issue (user, Dec 19, 2026: "the test runnners report found issues
to tech lead. and finish the testing. tech lead kicks of new worker to fix the found
issues and coordinates with fable wuestions"):

- A. The test runner reports the issue to the tech lead: test, first error line,
  commit, run directory. It then finishes the rest of its testing. It fixes nothing.
- B. The tech lead searches the register, places the failure as a test fault, a host fault or a product defect, and
  starts a worker to fix it where a fix is due. Open questions go to fable, who rules or asks the user.
- C. The worker fixes the issue as a change at level 1. Its regression test is the test that found the issue. The
  repair joins the group it was found in, or the next one.

### The release tag

Mike's rule of Jan 2, 2027, typed in the reviewer's session and relayed: "each tag should also have a 3 bullet point very brief summary" of the
release's highlights, and a pointer to the release notes for the details. It holds from `v1.0.5.1-alpha` on. The text of an annotated tag:

```text
EFS alpha <version>

- <highlight>
- <highlight>
- <highlight>

Details: docs/release-notes/alpha-<version>.md
```

The bullets say nothing that the notes do not say. The reviewer reads the tag's text with the notes before the go for the tag. A tag is made and
pushed on Mike's word only.

### The chain of Dec 19, 2026 (replaced)

Kept for the record. Per change: (1) the fix, its regression test and `make test`; (2) `make test-long` and the four
POSIX suites on the standing cluster `orcd-mini-chain`; (3) the POSIX suites again on a TCP and on an RDMA standing
cluster; (4) fable's review; (5) the user's yes for each merge; (6) the merge; (7) the release gate once per version.
The user's words then: "workers fix problems run the fast posix suite on smaller clusters (mini) and then they move up in
the chain to standing workers the tcp and rdma tester", and "we don't need to run the candidate release testing all the
time. only if we think everything of a version has been achieved, one gate for it all". The last sentence still holds.
The merge on the user's yes was replaced by D206 on Dec 24.

## Trial: finishing alpha 1.0 by this plan

The user (Dec 19, 2026): "lets try to finish alpha 1.0 using the test plan. commit and
work with tech lead to schedule more alpha 1.0 work. test is a test of the test plan.
lets see if it works."

Schedule:

1. Candidate 5 (commit `3ecc1c370`) finishes; every failure in the alpha set is placed
   as a test fault, a host fault or a product defect.
2. Each failure that 1.0 needs fixed gets a worker (issue flow A, B, C) and goes
   through the chain. Until the standing clusters run, step 2 uses the POSIX gates on
   a private 3-member cluster on a mini host, and step 3 uses fcstor003/004 (TCP) and
   fcstor005/006 (RDMA).
3. `orcd-mini-chain` on node9900 and node9901 is stood up first, since both nodes are
   free; the two medium clusters follow when Grok's two workers have released them.
4. When the fixes are merged, the release gate runs once on the new head: the alpha
   set, TCP and RDMA at the same time.
5. Release step, on the user's yes.

The trial is judged from a log the tech lead keeps, one line per change and step:
who ran it, seconds, result, and where the chain did not fit. The log is
`docs/testing/chain-trial-log.md`, opened with the first change.

### What the first release gate showed (Dec 20, 2026)

The per-change chain worked on its first change. The release gate did not run as
written: its recipe had never been run end to end, and five faults of the recipe
surfaced in the first hours, each costing a lane a restart:

- run directories under `/tmp`, where the tests refuse to place stores;
- test binaries that only `make test` builds were missing from a plain build;
- binaries built from an archive tree reported no commit, and the gate tool refuses them;
- long directory names pushed the client's control socket path past the limit of a
  Unix socket path (the product side of this is K432);
- the gate tool runs every group that shares a plan line with a named group, so lanes
  ran other lanes' groups, four times.

Two more findings: the unit gate, run through `scripts/make_test_summary.sh`, could
not pass three fault-build tests since Dec 18 (K433) and nobody had seen it; and
instructions sent to lane sessions as messages arrived after the lane had acted.

Three changes for the next version's gate, decided by the user on Dec 20, 2026
("add those three changes to the test plan and commit"):

1. **One script per lane, kept in the repository.** The script does the build with
   the commit set, the checks (version line, store path, test binaries, path length)
   and the lane's groups in order, each with its own log and result file. It runs in
   a `screen` on the host, so it does not depend on a session or on the connection.
   The gate is not assembled from messages.
2. **A dry run of the whole gate first.** Replaced on Dec 29, 2026 (see The chain): a rehearsal of the whole gate is
   no longer run. A gate script that changed and has no whole result of its own is tried once before the gate; a script
   that did not change is not.
3. **The runner and the plan coupling are fixed first.** `make_test_summary.sh` runs
   the fault-build tests the way `make` does (K433), and one command per lane runs
   exactly the groups it names. Until then a lane names every group it skips.

None of the three is built yet. Until they are, the run book
`docs/testing/release-gate-run-book.md` is the recipe, with its corrections.

## Testing one code change

The user's rule (Dec 19, 2026): "you need to come up with a plan, that makes testing of
code change fast, our posix suites have broad coverage, the regression test for the
specific fix."

Since Dec 29, 2026 steps 1 and 2 are run for every change, and step 3 with `make test` and `make test-long`
once for the group the change belongs to (see The chain). Nothing else holds a change:

| step | what | time |
| --- | --- | --- |
| 1 | the regression test of the fix, run once on the base commit: it must fail there | the test's own time |
| 2 | the same test on the change: it must pass | the test's own time |
| 3 | the four POSIX suites on a 3-member cluster, over TCP and over RDMA at the same time on two hosts | 111 s measured over RDMA |

Step 3's figure is from candidate 5 on fcstor006 (24 cores), commit `3ecc1c370`:
`posix-core` 22.5 s (218 of 218 cases), `posix-extras` 39.5 s, `posix-2client` 34.9 s,
`posix-durability` 14.5 s. Build, cluster start and the two version checks come on
top and were not timed apart; the TCP figures were not read.

```
# TCP, any allowed host
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 \
    --candidate SHA --work DIR/w --out DIR/o \
    --gates identity,posix-core,posix-extras,posix-2client,posix-durability
# RDMA, a host with an RDMA device: the same line plus
    --rdma-dev DEV --rdma-ip IP
# The identity gate comes first: without it the driver has no starting build identity
# and the run's verdict is NOTRUN even when all four suites pass.
```

Rules that stay: step 1 is what makes the test a test of this fix, so it is not
skipped. A step that reports NOTRUN has not passed. A change without a behaviour to
test (a comment, a document) needs step 3 only if it touches source.

Every run builds in its own tree, one host per tree, and keeps its scratch files and
mounts on a local disk: under /tmp/efs/mounts on the fcstor hosts and
/data1/efs/mounts elsewhere. A runner refuses to start when its scratch or mount
directory is on NFS. Candidate 5 showed why: three hosts built in one shared tree,
and a run with its mounts on the NFS home left nine mounts that could not be
unmounted.

A skipped test is neither a pass nor a fail. A suite passes only when no test fails,
at least one passes, and every skip is on a named list with its expected reason; any
other skip fails the suite. The list has one entry: the extras test
`mmap_write_read`, because a shared writable `mmap()` returns `ENODEV` on every
EFS mount (release-note line L11). First step 2 run on the standing cluster
`orcd-mini-chain` (Dec 19, RDMA, about 80 s): core 218 of 218, two clients 72 of
72, durability 27 of 27 before and after a remount, extras 5 of 6 with that one skip.
The two medium clusters gave the same four results at the same commit
(`d003d9533405`, Dec 20): `orcd-medium1` over RDMA and `orcd-medium2` over TCP.

What this does not cover: the POSIX suites run on a healthy cluster. A fix in a path
with a member down, a crash or a recovery is covered only by its own regression
test.

Decided Dec 19, 2026. The user first answered "No, only at the gate" to whether the
unit tests run for every change, then, on learning that they need no standing
cluster, set this instead: "make test is run by the machine that implements the fix
(1) make test-long is run by machine worker (2), then posix suites are run". So the
unit tests stayed per change, split over steps 1 and 2 of the chain, until Dec 29, 2026: since then a change runs
the tests of what it touched, and the whole unit lists run once per group. The full
sanitizer lists are at the release gate only. One exception, decided the same day
(user: "Yes, add it", to the tech lead's proposal after K397): a change to threaded
code also runs, in step 1, the thread-sanitizer entries for the files it touched
(`EFS_SAN_ONLY` selects them), on a host that has the thread sanitizer.

## Alpha

### 1. Unit gate

| group | what | time |
| --- | --- | --- |
| `G` | `make test-all`: about 1,160 commands listed in [`tests/budgets.tsv`](../../tests/budgets.tsv) | 1,116 s |

In the Nov 24 mapping of rows to runs
([candidate run plan](../status/2026-11/candidate-run-plan-20261124.md)), `G` is the
only qualifier of 73 of the 133 rows.

How `G` runs at the release gate (fable's rulings, Dec 19, after two clean baselines on devel):

- One command, one build: `make -j16 all efsd && EFS_TEST_JOBS=8 EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh`, a plain build (no `EFS_FAULTS`), in a private tagged tree built only on the host that runs it, with `TMPDIR` and the stores on a local disk.
- The verdict of record comes from one host of the class the budgets and bounds were measured on: node9900 or amd, whichever the tracker gives. A line over its bound there is a finding.
- `G` also runs once per release on an fcstor host (no AVX-512). There, only lines that are not timing bounds or budgets count; timing lines are listed, not judged. On fcstor003 with eight jobs, both baselines had 42 `OVERBUDGET` rows and call latencies up to 1.7 times their bound.
- `G` has two parts on the host of record ([K416](../status/k/K416.md)'s invariant: every case that proves a fix runs in the gate).
  - Part 1 is the plain build above.
  - Part 2 uses `python3 scripts/run_fault_gate.py --archive <git-archive> --commit <full-sha> --run-dir <fresh-store-child> --mount-dir <fresh-mount-child> --work-dir <fresh-scratch-child>` inside the gate's screen. It builds a private fault tree via `make fault-gate-bins` and a separate plain library for `test_faults_env_ignored.py`. It executes the exact order from `tests/test_fault_gate_list.py --list` plus the explicit plain control when the list excludes it. It retains the private trees and per-command logs.
  - On the workstation, `python3 scripts/run_fault_gate.py --dry-run` prints both build recipes and every command with its tree, without building or running tests. The lane exits 1 on a failed command or build and 3 when commands return NOTRUN without a failure.
- `NOTRUN` (exit 77): in part 1 it is accepted only for a test on part 2's list that is PASS in part 2 of the same gate; any other `NOTRUN` fails `G`. In part 2 a `NOTRUN` fails. Any other `NOTRUN` is rerun once, alone, at the end; the rerun counts and must say why the trigger was missed. A `NOTRUN` is never a pass.
- Example: `test_k249_close_slot_put` is `NOTRUN` on every plain build (its order comes from a fault hold in efs-fuse) and PASS on a fault build (amd, `60c2aa753`, Dec 19).
- Before the gate, part 2 runs once as a dry run on amd on the current head; each red line gets its bin, and the run gives part 2's time.
- `test_k211_turn_content` is red by design in 1.0 ([K388](../status/k/K388.md), release-note L19).
- Baselines: devel `3b35d22c6` and `d003d9533` on fcstor003 (Dec 19), 13 and 14 FAIL lines, each with a bin. The last 8-job `G` with 0 FAIL found is Nov 10 at `696dbad58` (599 commands), so `G` has likely never been green at its current size.

### 2. POSIX suites

The POSIX suites are not a group of their own. They are four gates inside the
qualification cell: `posix-core` and `posix-extras`
([`tests/posix/posix_suite.py`](../../tests/posix/posix_suite.py),
[`posix_extras.py`](../../tests/posix/posix_extras.py)), `posix-2client`
([`posix_2client.py`](../../tests/posix/posix_2client.py)) and `posix-durability`
([`posix_persist.py`](../../tests/posix/posix_persist.py)).

| group | what | time |
| --- | --- | --- |
| `Q3T` | the whole qualification cell on 3 members over TCP: the four POSIX gates and the cell's other gates | 4,577 s |

`Q3T` is kept whole because its other gates qualify rows too (the mapping names `Q`
or `Q3T` for 16 rows). The four POSIX gates alone can be run with

```
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 \
    --candidate SHA --work DIR/w --out DIR/o \
    --gates identity,posix-core,posix-extras,posix-2client,posix-durability
```

Over RDMA they took 111 s together in candidate 5 (see Testing one code change).

### 3. Tests that qualify a fix

| groups | what | time |
| --- | --- | --- |
| 31 short groups: `Ha` `Hb` `Hc` `Hd` `He` `Hi` `K125` `K236` `K252` `K255` `K268` `K272` `K273` `K280` `K283` `K283C` `K284` `K289` `K291` `K293` `K293C` `K296` `K297` `K298` `K330` `LF` `ML` `PN` `RH` `RN` `SC` | one row's cell or one short harness each | 1,761 s together |
| `K106` | 30 runs of the halt-and-fsync live test | 1,007 s |
| `E3` | catch-up with 3 and 5 members | 456 s |
| `K111` | second-kill rounds, 3 and 5 members | 367 s |
| `OT` | the live tests of single rows, repeated, over TCP. Only qualifier (with its RDMA twin `OR`) of 13 rows: K001, K006, K035, K036, K037, K039, K041, K048, K050, K102, K110, K112, K148 | 2,042 s |
| `K379C` `K383C` `K392C` `IN` | newer cells, never timed; ceilings 300, 300, 600 and 600 s | not measured |

`Hi` (the `ior` hard cases 8:2, among the 31 short groups) is the test of K018 and K038
that runs. `Hh`, K018's 36-rank case, is not in the 1.0 run; it gates beta (user, Dec 21; see Beta).

Sum of sections 1 to 3 without the untimed four: 11,326 s (3.1 h) over TCP.

### 4. The same over RDMA

The user's rule (Dec 19, 2026): "for alpha tests these run over rcp and rdma", read
as TCP and RDMA.

| group | what | time |
| --- | --- | --- |
| `Q3R` | `Q3T` over RDMA: the four POSIX gates and the cell's other gates | 5,027 s |
| `OR` | `OT` over RDMA; K112 is an RDMA defect and has its real test here | 3,845 s |

[D210](../status/decisions.md) (Dec 24, 2026): the final gate run is without parts 10b and 10c, by the tech lead the
repeated live runs `OT` and `OR` and the six- and nine-member suites. They are listed here as groups that exist, not as
parts of the release run.

Sum of sections 1 to 4: 20,198 s (5.6 h).

Gap: the short fix cells of section 3 and the unit gate exist over TCP only in the
group table. No RDMA form of them is built, and this page does not invent one.
`SIR` is `SIT` over RDMA (6,966 s) and follows whatever is decided for `SIT` below.

### Open for alpha: long groups that are a row's only test

By the rule these belong to alpha, because a fix is qualified by nothing else. They
are listed apart because of their length. The user decides for each one: keep it,
cut it down to the rows' own commands, or accept the rows as verified in an earlier
candidate.

| group | time | rows it alone qualifies | what could replace the whole group |
| --- | --- | --- | --- |
| `SIT` | 8,352 s | K022, K108, K109, K113 (snapshot import and rejoin, stalled member) | the commands of these four rows out of the list, not the whole list |
| `Hg` | 3,651 s | K017 (stale replay convergence) | a shorter run, if the row's criterion allows it |
| `SANA` `SANT` | 815 s and 1,018 s | K049 (misaligned casts under UBSan), K084 (the sanitizer lists exist and pass) | nothing; they are the test |

With all three kept, and `SIR` beside `SIT`, alpha is 41,000 s (11.4 h) of test time.

### Not in alpha

| group | time | why it is outside | rows that name it, and their other test |
| --- | --- | --- | --- |
| `SK` | 14,600 s | 4-hour endurance soak | K015, K029, K043: also `OT` |
| `SR` | 14,614 s | the same soak over RDMA | none alone |
| `DC` | 7,237 s | 2 hours of decoder fuzzing | K002: also `Q` |
| `Q6T` `Q6R` | 3,147 s and 3,260 s | the qualification cell on 6 members | K157: also `G` |
| `Q9T` `Q9R` | 2,997 s and 3,126 s | the qualification cell on 9 members | none alone |

The 6- and 9-member cells and the soak stay out on both transports.


## Beta (proposal)

Decided by the user on Dec 21, 2026: "in generalt, very long testing, we will do
them to gate reaching beta, including days long ior". So every very long test gates
the step to beta and no alpha release: the soaks, repetition batches, fuzzing, and
the long ior runs, including `Hh`, K018's 36-rank case (D122 held it until 1.1 and
1.2 are implemented; it now belongs to the beta gate, not to the 1.2 gate). Alpha
gates keep the short ior group `Hi`. The table below is the earlier proposal and
is not yet extended with the ior runs and their times.

Alpha with its three open groups kept, plus:

| group | time | what it adds |
| --- | --- | --- |
| `Q6T` | 3,147 s | a 6-member cluster |
| `SK` | 14,600 s | one 4-hour soak, over TCP |

Sum: 58,747 s (16.3 h) of test time; about 4.1 h on four or more hosts, set by the soak.

## Production (proposal)

Every group that is not a placeholder: beta plus `SR`, `DC`, `Q6R`, `Q9T`,
`Q9R`. Sum of the measured groups: 89,981 s (25.0 h).

Not built yet, and needed before a production claim: a power-loss test (the soak
kills processes, which keeps the kernel's cache), a run with members on separate
hosts as the normal case, and an upgrade test.

## What can be removed

The 13 placeholder rows (`MT`, `K372C`, `K384C`, `K387C`, `K388C`, `K389C`, `K393C`,
`K395C`, `K397C`, `K398C`, `K399C`, `K403C`, `K407C`) stand for rows moved to 1.2 or
never built. They fail by design and are skipped. They can be deleted from the group table
until their rows have a real cell.

## Open decisions

1. Decided Dec 19, 2026 (user: "Apply to candidate 5"): the alpha set applies to
   candidate 5. 1.0 is judged on it; the groups outside it that were already running
   finish as information only, and none is waited for or rerun.
2. `SIT`, `Hg` and the sanitizer lists: keep, cut down, or accept the earlier
   verification of their rows?
3. Decided Dec 19, 2026 (user: "for alpha tests these run over rcp and rdma"): alpha
   runs over TCP and RDMA. `Q3R` and `OR` are in. Open: whether the short TCP-only
   fix cells need an RDMA form.
4. Are the beta and production tiers as proposed?
5. Decided Dec 19, 2026: `make test` in step 1, `make test-long` in step 2, the
   sanitizer runs at the release gate (see Testing one code change).
6. Two clusters: groups each on one node as today, or cells with members on separate
   nodes (not built)?

## Where the figures come from

- Groups, transports, ceilings and commands: [`scripts/candidate_groups.tsv`](../../scripts/candidate_groups.tsv).
  Where this page and that table disagree, the table is what runs.
- Run times: candidate 4's measured wall per group, as tabled in the candidate 5 run
  book (branch `claude/candidate-5-runbook`, commit `9a9d1e82f`; not on devel). `SIR`
  took 6,966 s there and about twice that in candidate 3.
- Rows per group: the table in the
  [candidate run plan of Nov 24](../status/2026-11/candidate-run-plan-20261124.md)
  (133 rows). Rows opened after that date are not in it; their cells are the `K...`
  groups above.
- Counts and sums on this page were computed by script from those two tables.
