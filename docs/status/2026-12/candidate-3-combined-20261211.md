# Candidate 3 combined: frozen commit `2e855776f` (Dec 11)

**Verdict: FAIL.** 221 plan rows: **PASS 208, FAIL 10, NOTRUN 3**. 118 rows move from FIXED or VERIFY to VERIFIED; 10 do not. 90 rows that were already VERIFIED passed again, and 3 that were already VERIFIED failed.

- **Purpose and gate:** the [candidate run plan](../2026-11/candidate-run-plan-20261124.md) on `2e855776f0988995a1632c77a146cb250e3d9fcc`, both transports. Inputs: the [TCP half](candidate-3-tcp-20261210.md) and the [RDMA half](candidate-3-rdma-20261210.md), which record builds, environment and commands. No test was run for this page; no K row is changed here.
- **Row states** are those on devel `b3ea31020`; none of these 221 differs from the candidate commit.

## Rows that move to VERIFIED (118)

From FIXED (55): K028, K045, K046, K047, K054, K055, K062, K063, K064, K066, K069, K070, K072, K074, K075, K082, K084, K094, K110, K114, K115, K119, K121, K122, K125, K126, K127, K128, K130, K131, K132, K133, K135, K136, K137, K139, K142, K143, K147, K155, K162, K171, K216, K252, K262, K272, K273, K274, K280, K284, K285, K286, K287, K288, K289.

From VERIFY (63): K001, K002, K004, K005, K006, K011, K012, K013, K014, K016, K017, K019, K020, K022, K034, K035, K036, K037, K039, K040, K041, K048, K049, K050, K102, K105, K108, K109, K112, K113, K118, K134, K152, K157, K159, K161, K164, K165, K166, K167, K170, K174, K182, K187, K189, K190, K191, K194, K196, K201, K210, K212, K217, K219, K220, K223, K229, K232, K234, K249, K250, K251, K253.

## Rows that stay (10)

| Rows | State | Verdict | Reason |
| --- | --- | --- | --- |
| K015, K029, K183, K198 | VERIFY | FAIL | soak SK (fcstor004): `ftruncate()` returned -1 `EBUSY` while the metadata leader was being stopped cleanly ([K298](../k/K298.md)) |
| K021 | VERIFY | FAIL | group Hc failed on a loaded host and passed on another; see below |
| K033, K044 | VERIFY | FAIL | test defect: `a13-node-addition` on node9900 refuses a layout under `/data1/efs` and tested nothing. The same check passed in other attempts |
| K018, K038 | VERIFY | NOTRUN | groups Hh and Hi need `ior`, which is not installed |
| K092 | FIXED | NOTRUN | no command in the plan asserts the row |

## Already VERIFIED, but FAIL on this candidate (3)

The coordinator decides whether their state changes.

| Row | Reason |
| --- | --- |
| [K031](../k/K031.md) | RDMA group OR: `k21-seven-clients`, two directory tests on one of seven mounts missed their time limits; no error returned ([K300](../k/K300.md)). The plan charges this row all of OR |
| [K042](../k/K042.md) | host: `fuser -m` hung in the kernel on fcstor006 during `e2-client-stop`. The same check passed on node9900 and fcstor005 |
| [K043](../k/K043.md) | soak SK, as K298 above |

## One passing row to read with care

[K204](../k/K204.md) (already VERIFIED) reads PASS, but its plan checks are four unit tests, and the soak on this candidate showed its symptom, `ftruncate()` `EBUSY` across a leader change ([K298](../k/K298.md)).

## K021's two Hc runs

| Attempt | Host | Verdict | Group time | What a program saw |
| --- | --- | --- | ---: | --- |
| `amd` | amd, loaded by other sessions | **FAIL** | 452 s | all 7 POSIX suites failed, mostly cases over their 30 s limit |
| `n9901-short` | node9901 | PASS | 62 s | all passed |

Load as the cause of the amd failure is inferred from the difference between the two hosts; it was not reproduced. The combine keeps a FAIL, so the row reads FAIL. Separately, the RDMA run of the same seven-mount shape also stalled ([K300](../k/K300.md)); the plan does not charge that to K021.

## Soak rerun

At the user's request the TCP soak SK was started again on Dec 11 (same commit, seed 12345, fcstor004, attempt `sk-a2`). At about 04:00 UTC it was 5,000 s into about 14,400 s and still running with no failure. The event that failed the first run, the clean stop of member 1 (4th event, about 2,470 s), ran and completed in the rerun. This is not a result, it is not part of the combine, and a later PASS would not remove the recorded FAIL.

## Per row

Which attempt ran which check is in the two halves' pages and in the combine output.

| Row | Combined | State | Result |
| --- | --- | --- | --- |
| [K001](../k/K001.md) | PASS | VERIFY | moves to VERIFIED |
| [K002](../k/K002.md) | PASS | VERIFY | moves to VERIFIED |
| [K004](../k/K004.md) | PASS | VERIFY | moves to VERIFIED |
| [K005](../k/K005.md) | PASS | VERIFY | moves to VERIFIED |
| [K006](../k/K006.md) | PASS | VERIFY | moves to VERIFIED |
| [K011](../k/K011.md) | PASS | VERIFY | moves to VERIFIED |
| [K012](../k/K012.md) | PASS | VERIFY | moves to VERIFIED |
| [K013](../k/K013.md) | PASS | VERIFY | moves to VERIFIED |
| [K014](../k/K014.md) | PASS | VERIFY | moves to VERIFIED |
| [K015](../k/K015.md) | FAIL | VERIFY | stays VERIFY |
| [K016](../k/K016.md) | PASS | VERIFY | moves to VERIFIED |
| [K017](../k/K017.md) | PASS | VERIFY | moves to VERIFIED |
| [K018](../k/K018.md) | NOTRUN | VERIFY | stays VERIFY |
| [K019](../k/K019.md) | PASS | VERIFY | moves to VERIFIED |
| [K020](../k/K020.md) | PASS | VERIFY | moves to VERIFIED |
| [K021](../k/K021.md) | FAIL | VERIFY | stays VERIFY |
| [K022](../k/K022.md) | PASS | VERIFY | moves to VERIFIED |
| [K028](../k/K028.md) | PASS | FIXED | moves to VERIFIED |
| [K029](../k/K029.md) | FAIL | VERIFY | stays VERIFY |
| [K031](../k/K031.md) | FAIL | VERIFIED | **VERIFIED before, FAIL here** |
| [K033](../k/K033.md) | FAIL | VERIFY | stays VERIFY |
| [K034](../k/K034.md) | PASS | VERIFY | moves to VERIFIED |
| [K035](../k/K035.md) | PASS | VERIFY | moves to VERIFIED |
| [K036](../k/K036.md) | PASS | VERIFY | moves to VERIFIED |
| [K037](../k/K037.md) | PASS | VERIFY | moves to VERIFIED |
| [K038](../k/K038.md) | NOTRUN | VERIFY | stays VERIFY |
| [K039](../k/K039.md) | PASS | VERIFY | moves to VERIFIED |
| [K040](../k/K040.md) | PASS | VERIFY | moves to VERIFIED |
| [K041](../k/K041.md) | PASS | VERIFY | moves to VERIFIED |
| [K042](../k/K042.md) | FAIL | VERIFIED | **VERIFIED before, FAIL here** |
| [K043](../k/K043.md) | FAIL | VERIFIED | **VERIFIED before, FAIL here** |
| [K044](../k/K044.md) | FAIL | VERIFY | stays VERIFY |
| [K045](../k/K045.md) | PASS | FIXED | moves to VERIFIED |
| [K046](../k/K046.md) | PASS | FIXED | moves to VERIFIED |
| [K047](../k/K047.md) | PASS | FIXED | moves to VERIFIED |
| [K048](../k/K048.md) | PASS | VERIFY | moves to VERIFIED |
| [K049](../k/K049.md) | PASS | VERIFY | moves to VERIFIED |
| [K050](../k/K050.md) | PASS | VERIFY | moves to VERIFIED |
| [K054](../k/K054.md) | PASS | FIXED | moves to VERIFIED |
| [K055](../k/K055.md) | PASS | FIXED | moves to VERIFIED |
| [K061](../k/K061.md) | PASS | VERIFIED | already VERIFIED |
| [K062](../k/K062.md) | PASS | FIXED | moves to VERIFIED |
| [K063](../k/K063.md) | PASS | FIXED | moves to VERIFIED |
| [K064](../k/K064.md) | PASS | FIXED | moves to VERIFIED |
| [K066](../k/K066.md) | PASS | FIXED | moves to VERIFIED |
| [K069](../k/K069.md) | PASS | FIXED | moves to VERIFIED |
| [K070](../k/K070.md) | PASS | FIXED | moves to VERIFIED |
| [K072](../k/K072.md) | PASS | FIXED | moves to VERIFIED |
| [K074](../k/K074.md) | PASS | FIXED | moves to VERIFIED |
| [K075](../k/K075.md) | PASS | FIXED | moves to VERIFIED |
| [K079](../k/K079.md) | PASS | VERIFIED | already VERIFIED |
| [K080](../k/K080.md) | PASS | VERIFIED | already VERIFIED |
| [K081](../k/K081.md) | PASS | VERIFIED | already VERIFIED |
| [K082](../k/K082.md) | PASS | FIXED | moves to VERIFIED |
| [K083](../k/K083.md) | PASS | VERIFIED | already VERIFIED |
| [K084](../k/K084.md) | PASS | FIXED | moves to VERIFIED |
| [K085](../k/K085.md) | PASS | VERIFIED | already VERIFIED |
| [K086](../k/K086.md) | PASS | VERIFIED | already VERIFIED |
| [K087](../k/K087.md) | PASS | VERIFIED | already VERIFIED |
| [K088](../k/K088.md) | PASS | VERIFIED | already VERIFIED |
| [K089](../k/K089.md) | PASS | VERIFIED | already VERIFIED |
| [K090](../k/K090.md) | PASS | VERIFIED | already VERIFIED |
| [K091](../k/K091.md) | PASS | VERIFIED | already VERIFIED |
| [K092](../k/K092.md) | NOTRUN | FIXED | stays FIXED |
| [K093](../k/K093.md) | PASS | VERIFIED | already VERIFIED |
| [K094](../k/K094.md) | PASS | FIXED | moves to VERIFIED |
| [K095](../k/K095.md) | PASS | VERIFIED | already VERIFIED |
| [K096](../k/K096.md) | PASS | VERIFIED | already VERIFIED |
| [K097](../k/K097.md) | PASS | VERIFIED | already VERIFIED |
| [K098](../k/K098.md) | PASS | VERIFIED | already VERIFIED |
| [K099](../k/K099.md) | PASS | VERIFIED | already VERIFIED |
| [K100](../k/K100.md) | PASS | VERIFIED | already VERIFIED |
| [K101](../k/K101.md) | PASS | VERIFIED | already VERIFIED |
| [K102](../k/K102.md) | PASS | VERIFY | moves to VERIFIED |
| [K103](../k/K103.md) | PASS | VERIFIED | already VERIFIED |
| [K104](../k/K104.md) | PASS | VERIFIED | already VERIFIED |
| [K105](../k/K105.md) | PASS | VERIFY | moves to VERIFIED |
| [K106](../k/K106.md) | PASS | VERIFIED | already VERIFIED |
| [K107](../k/K107.md) | PASS | VERIFIED | already VERIFIED |
| [K108](../k/K108.md) | PASS | VERIFY | moves to VERIFIED |
| [K109](../k/K109.md) | PASS | VERIFY | moves to VERIFIED |
| [K110](../k/K110.md) | PASS | FIXED | moves to VERIFIED |
| [K111](../k/K111.md) | PASS | VERIFIED | already VERIFIED |
| [K112](../k/K112.md) | PASS | VERIFY | moves to VERIFIED |
| [K113](../k/K113.md) | PASS | VERIFY | moves to VERIFIED |
| [K114](../k/K114.md) | PASS | FIXED | moves to VERIFIED |
| [K115](../k/K115.md) | PASS | FIXED | moves to VERIFIED |
| [K116](../k/K116.md) | PASS | VERIFIED | already VERIFIED |
| [K117](../k/K117.md) | PASS | VERIFIED | already VERIFIED |
| [K118](../k/K118.md) | PASS | VERIFY | moves to VERIFIED |
| [K119](../k/K119.md) | PASS | FIXED | moves to VERIFIED |
| [K120](../k/K120.md) | PASS | VERIFIED | already VERIFIED |
| [K121](../k/K121.md) | PASS | FIXED | moves to VERIFIED |
| [K122](../k/K122.md) | PASS | FIXED | moves to VERIFIED |
| [K123](../k/K123.md) | PASS | VERIFIED | already VERIFIED |
| [K124](../k/K124.md) | PASS | VERIFIED | already VERIFIED |
| [K125](../k/K125.md) | PASS | FIXED | moves to VERIFIED |
| [K126](../k/K126.md) | PASS | FIXED | moves to VERIFIED |
| [K127](../k/K127.md) | PASS | FIXED | moves to VERIFIED |
| [K128](../k/K128.md) | PASS | FIXED | moves to VERIFIED |
| [K130](../k/K130.md) | PASS | FIXED | moves to VERIFIED |
| [K131](../k/K131.md) | PASS | FIXED | moves to VERIFIED |
| [K132](../k/K132.md) | PASS | FIXED | moves to VERIFIED |
| [K133](../k/K133.md) | PASS | FIXED | moves to VERIFIED |
| [K134](../k/K134.md) | PASS | VERIFY | moves to VERIFIED |
| [K135](../k/K135.md) | PASS | FIXED | moves to VERIFIED |
| [K136](../k/K136.md) | PASS | FIXED | moves to VERIFIED |
| [K137](../k/K137.md) | PASS | FIXED | moves to VERIFIED |
| [K138](../k/K138.md) | PASS | VERIFIED | already VERIFIED |
| [K139](../k/K139.md) | PASS | FIXED | moves to VERIFIED |
| [K140](../k/K140.md) | PASS | VERIFIED | already VERIFIED |
| [K142](../k/K142.md) | PASS | FIXED | moves to VERIFIED |
| [K143](../k/K143.md) | PASS | FIXED | moves to VERIFIED |
| [K144](../k/K144.md) | PASS | VERIFIED | already VERIFIED |
| [K145](../k/K145.md) | PASS | VERIFIED | already VERIFIED |
| [K146](../k/K146.md) | PASS | VERIFIED | already VERIFIED |
| [K147](../k/K147.md) | PASS | FIXED | moves to VERIFIED |
| [K148](../k/K148.md) | PASS | VERIFIED | already VERIFIED |
| [K149](../k/K149.md) | PASS | VERIFIED | already VERIFIED |
| [K150](../k/K150.md) | PASS | VERIFIED | already VERIFIED |
| [K152](../k/K152.md) | PASS | VERIFY | moves to VERIFIED |
| [K153](../k/K153.md) | PASS | VERIFIED | already VERIFIED |
| [K154](../k/K154.md) | PASS | VERIFIED | already VERIFIED |
| [K155](../k/K155.md) | PASS | FIXED | moves to VERIFIED |
| [K156](../k/K156.md) | PASS | VERIFIED | already VERIFIED |
| [K157](../k/K157.md) | PASS | VERIFY | moves to VERIFIED |
| [K159](../k/K159.md) | PASS | VERIFY | moves to VERIFIED |
| [K160](../k/K160.md) | PASS | VERIFIED | already VERIFIED |
| [K161](../k/K161.md) | PASS | VERIFY | moves to VERIFIED |
| [K162](../k/K162.md) | PASS | FIXED | moves to VERIFIED |
| [K163](../k/K163.md) | PASS | VERIFIED | already VERIFIED |
| [K164](../k/K164.md) | PASS | VERIFY | moves to VERIFIED |
| [K165](../k/K165.md) | PASS | VERIFY | moves to VERIFIED |
| [K166](../k/K166.md) | PASS | VERIFY | moves to VERIFIED |
| [K167](../k/K167.md) | PASS | VERIFY | moves to VERIFIED |
| [K168](../k/K168.md) | PASS | VERIFIED | already VERIFIED |
| [K169](../k/K169.md) | PASS | VERIFIED | already VERIFIED |
| [K170](../k/K170.md) | PASS | VERIFY | moves to VERIFIED |
| [K171](../k/K171.md) | PASS | FIXED | moves to VERIFIED |
| [K172](../k/K172.md) | PASS | VERIFIED | already VERIFIED |
| [K173](../k/K173.md) | PASS | VERIFIED | already VERIFIED |
| [K174](../k/K174.md) | PASS | VERIFY | moves to VERIFIED |
| [K175](../k/K175.md) | PASS | VERIFIED | already VERIFIED |
| [K176](../k/K176.md) | PASS | VERIFIED | already VERIFIED |
| [K177](../k/K177.md) | PASS | VERIFIED | already VERIFIED |
| [K178](../k/K178.md) | PASS | VERIFIED | already VERIFIED |
| [K179](../k/K179.md) | PASS | VERIFIED | already VERIFIED |
| [K180](../k/K180.md) | PASS | VERIFIED | already VERIFIED |
| [K181](../k/K181.md) | PASS | VERIFIED | already VERIFIED |
| [K182](../k/K182.md) | PASS | VERIFY | moves to VERIFIED |
| [K183](../k/K183.md) | FAIL | VERIFY | stays VERIFY |
| [K184](../k/K184.md) | PASS | VERIFIED | already VERIFIED |
| [K185](../k/K185.md) | PASS | VERIFIED | already VERIFIED |
| [K187](../k/K187.md) | PASS | VERIFY | moves to VERIFIED |
| [K188](../k/K188.md) | PASS | VERIFIED | already VERIFIED |
| [K189](../k/K189.md) | PASS | VERIFY | moves to VERIFIED |
| [K190](../k/K190.md) | PASS | VERIFY | moves to VERIFIED |
| [K191](../k/K191.md) | PASS | VERIFY | moves to VERIFIED |
| [K192](../k/K192.md) | PASS | VERIFIED | already VERIFIED |
| [K193](../k/K193.md) | PASS | VERIFIED | already VERIFIED |
| [K194](../k/K194.md) | PASS | VERIFY | moves to VERIFIED |
| [K195](../k/K195.md) | PASS | VERIFIED | already VERIFIED |
| [K196](../k/K196.md) | PASS | VERIFY | moves to VERIFIED |
| [K197](../k/K197.md) | PASS | VERIFIED | already VERIFIED |
| [K198](../k/K198.md) | FAIL | VERIFY | stays VERIFY |
| [K199](../k/K199.md) | PASS | VERIFIED | already VERIFIED |
| [K201](../k/K201.md) | PASS | VERIFY | moves to VERIFIED |
| [K202](../k/K202.md) | PASS | VERIFIED | already VERIFIED |
| [K203](../k/K203.md) | PASS | VERIFIED | already VERIFIED |
| [K204](../k/K204.md) | PASS | VERIFIED | already VERIFIED |
| [K205](../k/K205.md) | PASS | VERIFIED | already VERIFIED |
| [K206](../k/K206.md) | PASS | VERIFIED | already VERIFIED |
| [K207](../k/K207.md) | PASS | VERIFIED | already VERIFIED |
| [K209](../k/K209.md) | PASS | VERIFIED | already VERIFIED |
| [K210](../k/K210.md) | PASS | VERIFY | moves to VERIFIED |
| [K211](../k/K211.md) | PASS | VERIFIED | already VERIFIED |
| [K212](../k/K212.md) | PASS | VERIFY | moves to VERIFIED |
| [K216](../k/K216.md) | PASS | FIXED | moves to VERIFIED |
| [K217](../k/K217.md) | PASS | VERIFY | moves to VERIFIED |
| [K218](../k/K218.md) | PASS | VERIFIED | already VERIFIED |
| [K219](../k/K219.md) | PASS | VERIFY | moves to VERIFIED |
| [K220](../k/K220.md) | PASS | VERIFY | moves to VERIFIED |
| [K221](../k/K221.md) | PASS | VERIFIED | already VERIFIED |
| [K223](../k/K223.md) | PASS | VERIFY | moves to VERIFIED |
| [K224](../k/K224.md) | PASS | VERIFIED | already VERIFIED |
| [K225](../k/K225.md) | PASS | VERIFIED | already VERIFIED |
| [K226](../k/K226.md) | PASS | VERIFIED | already VERIFIED |
| [K227](../k/K227.md) | PASS | VERIFIED | already VERIFIED |
| [K228](../k/K228.md) | PASS | VERIFIED | already VERIFIED |
| [K229](../k/K229.md) | PASS | VERIFY | moves to VERIFIED |
| [K230](../k/K230.md) | PASS | VERIFIED | already VERIFIED |
| [K231](../k/K231.md) | PASS | VERIFIED | already VERIFIED |
| [K232](../k/K232.md) | PASS | VERIFY | moves to VERIFIED |
| [K233](../k/K233.md) | PASS | VERIFIED | already VERIFIED |
| [K234](../k/K234.md) | PASS | VERIFY | moves to VERIFIED |
| [K235](../k/K235.md) | PASS | VERIFIED | already VERIFIED |
| [K237](../k/K237.md) | PASS | VERIFIED | already VERIFIED |
| [K240](../k/K240.md) | PASS | VERIFIED | already VERIFIED |
| [K241](../k/K241.md) | PASS | VERIFIED | already VERIFIED |
| [K242](../k/K242.md) | PASS | VERIFIED | already VERIFIED |
| [K243](../k/K243.md) | PASS | VERIFIED | already VERIFIED |
| [K245](../k/K245.md) | PASS | VERIFIED | already VERIFIED |
| [K246](../k/K246.md) | PASS | VERIFIED | already VERIFIED |
| [K247](../k/K247.md) | PASS | VERIFIED | already VERIFIED |
| [K248](../k/K248.md) | PASS | VERIFIED | already VERIFIED |
| [K249](../k/K249.md) | PASS | VERIFY | moves to VERIFIED |
| [K250](../k/K250.md) | PASS | VERIFY | moves to VERIFIED |
| [K251](../k/K251.md) | PASS | VERIFY | moves to VERIFIED |
| [K252](../k/K252.md) | PASS | FIXED | moves to VERIFIED |
| [K253](../k/K253.md) | PASS | VERIFY | moves to VERIFIED |
| [K262](../k/K262.md) | PASS | FIXED | moves to VERIFIED |
| [K272](../k/K272.md) | PASS | FIXED | moves to VERIFIED |
| [K273](../k/K273.md) | PASS | FIXED | moves to VERIFIED |
| [K274](../k/K274.md) | PASS | FIXED | moves to VERIFIED |
| [K280](../k/K280.md) | PASS | FIXED | moves to VERIFIED |
| [K284](../k/K284.md) | PASS | FIXED | moves to VERIFIED |
| [K285](../k/K285.md) | PASS | FIXED | moves to VERIFIED |
| [K286](../k/K286.md) | PASS | FIXED | moves to VERIFIED |
| [K287](../k/K287.md) | PASS | FIXED | moves to VERIFIED |
| [K288](../k/K288.md) | PASS | FIXED | moves to VERIFIED |
| [K289](../k/K289.md) | PASS | FIXED | moves to VERIFIED |

Unit group G has no row of its own and reads FAIL (2 test-code failures, in the TCP page).

## Repeat it

On node9900, from a tree at the candidate, with every attempt directory under `$A` (the two RDMA ones copied to `$A/rdma`):

```bash
A=$HOME/build/cand3-tcp-2e855776f/attempts
```

```bash
python3 scripts/candidate_run.py --combine $A/amd $A/n9901-short $A/n9900 $A/n9900-dc $A/f003-sit $A/f004-sk $A/f005-ot $A/f005-q6 $A/f006-k $A/f006-q6 $A/f011-hg $A/rdma/a012b $A/rdma/sr013b --ignore $A/amd:K273 --incomplete-ok
```

Left out of the list: the node9901 DC attempt, which failed because that host forbids `ptrace` (ruled out by the coordinator; control and rerun in the [TCP page](candidate-3-tcp-20261210.md)), and the launches stopped within minutes that both pages describe.

It exits 1 because rows failed. The one `--ignore` drops a group that was stopped before it finished (NOTRUN) and ran in full elsewhere. The output stays at `$A/combined-all.md`.

## Not checked

- Anything on devel after `2e855776f`; product code has changed since.
- The limits listed in the TCP and RDMA pages.
