# Test plan: alpha, beta, production

Written Dec 19, 2026. Status: the alpha rule is the user's. The beta and production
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
| alpha | POSIX behaviour holds, and every fix that is counted for the release has its own test green | unit gate, POSIX suites, fix tests | 3.1 h measured, plus the open items below |
| beta (proposal) | the same on RDMA and on a larger cluster, one long run, memory and thread checkers | alpha, plus the groups in the beta table | 14.4 h |
| production (proposal) | endurance on both transports, fuzzing, all cluster sizes | every group | 25.0 h, plus what is not built yet |

Test time is the sum of the groups' run times in candidate 4 (24- and 32-core hosts).
Groups run side by side on several hosts, so a run takes as long as its longest lane:
the two 4-hour soaks set that for production and beta. Hosts with 8 cores are slower
and were not measured.

On every change, before any tier: the unit gate (`make test-all`, group `G`) and the
test of the fix at hand.

## Alpha

### 1. Unit gate

| group | what | time |
| --- | --- | --- |
| `G` | `make test-all`: about 1,160 commands listed in [`tests/budgets.tsv`](../../tests/budgets.tsv) | 1,116 s |

In the Nov 24 mapping of rows to runs
([candidate run plan](../status/2026-11/candidate-run-plan-20261124.md)), `G` is the
only qualifier of 73 of the 133 rows.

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
    --gates posix-core,posix-extras,posix-2client,posix-durability
```

Their time on their own was never measured.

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
that runs. `Hh`, K018's 36-rank case, is owed in 1.2 and is not in the 1.0 run.

Sum of sections 1 to 3 without the untimed four: 11,326 s (3.1 h).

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

With all three kept, alpha is 25,162 s (7.0 h) of test time.

### Not in alpha

| group | time | why it is outside | rows that name it, and their other test |
| --- | --- | --- | --- |
| `SK` | 14,600 s | 4-hour endurance soak | K015, K029, K043: also `OT` |
| `SR` | 14,614 s | the same soak over RDMA | none alone |
| `DC` | 7,237 s | 2 hours of decoder fuzzing | K002: also `Q` |
| `SIR` | 6,966 s | `SIT` over RDMA | the `SIT` rows, over RDMA |
| `OR` | 3,845 s | `OT` over RDMA | the `OT` rows, over RDMA; K112 is an RDMA defect and has only its TCP half in `OT` |
| `Q3R` | 5,027 s | `Q3T` over RDMA | K016: also `Q3T` |
| `Q6T` `Q6R` | 3,147 s and 3,260 s | the qualification cell on 6 members | K157: also `G` |
| `Q9T` `Q9R` | 2,997 s and 3,126 s | the qualification cell on 9 members | none alone |

Consequence to decide: with this set alpha has no run over RDMA at all. If one is
wanted, `Q3R` (5,027 s) carries the POSIX suites over RDMA.

## Beta (proposal)

Alpha with its three open groups kept, plus:

| group | time | what it adds |
| --- | --- | --- |
| `Q3R` | 5,027 s | POSIX suites and qualification over RDMA |
| `OR` | 3,845 s | the single-row live tests over RDMA |
| `Q6T` | 3,147 s | a 6-member cluster |
| `SK` | 14,600 s | one 4-hour soak, over TCP |

Sum: 51,781 s (14.4 h) of test time; about 4.1 h on four or more hosts, set by the soak.

## Production (proposal)

Every group that is not a placeholder: beta plus `SR`, `SIR`, `DC`, `Q6R`, `Q9T`,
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
3. One RDMA run in alpha (`Q3R`), or none?
4. Are the beta and production tiers as proposed?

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
