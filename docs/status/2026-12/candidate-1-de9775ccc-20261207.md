# Candidate 1: frozen commit `de9775ccc`, result and register update (Dec 7)

The first whole candidate run of the plan ([candidate run plan](../2026-11/candidate-run-plan-20261124.md), `scripts/candidate_plan.tsv`, `scripts/candidate_run.py`) on a frozen commit, `de9775ccc26af756c67d802dceb6b6b707957d6b` (devel after wave 293, Dec 6). It is not the final tree: devel has moved since (waves 294 to 305), candidate 2 on `d1b39f19b` is running, and the final candidate runs every row again after the five open blockers have landed.

## Result

206 plan rows: **PASS 194, FAIL 7, NOTRUN 5**. Five attempts were combined with the driver of the candidate commit: three on node9900 (TCP groups), two on fstor007 (SC and DC over TCP; Q6R, Q3R, Q9R, OR, SR and SIR over RDMA on `mlx5_0`). A check passes only if no attempt failed it and none left it NOTRUN; a row is the worst of its checks.

| Rows | Verdict | Why |
| --- | --- | --- |
| [K049](../k/K049.md), [K084](../k/K084.md) | FAIL | The ASan lane ended with 2 of 131 failed: `append_cohort` and `k190_cut`, both red on devel (left to another agent by the user). |
| [K075](../k/K075.md), [K161](../k/K161.md), [K190](../k/K190.md), [K219](../k/K219.md) | FAIL | `test_forward_once`, `test_k161_retained_create_parent`, `test_k190_cut`, `test_append_prepare_batch` failed in `make test-all`; all four are red on devel (same owner). |
| [K102](../k/K102.md) | FAIL | OT `k102-removed-inode` repetition 1 ended rc 1 in attempt 2. The session reports a setup error (the fault client `tests/faults/fullwait-client` was not built); attempt 3 passed 3 of 3. The driver does not let a FAIL be set aside, and the repetition log was not kept, so the row is not credited. |
| [K018](../k/K018.md), [K038](../k/K038.md) | NOTRUN | Groups Hh and Hi need `ior` (`$HOME/efs-tools/ior-4.0.0-ompi/bin/ior`), which is no longer installed under the shared home of the gate hosts. Installing it needs the user's word. |
| [K183](../k/K183.md), [K198](../k/K198.md) | NOTRUN | Gate `SK=memory`: the soak passed as a run, but its memory verdict is NOTRUN by its own method (12 h of load without a member restart; the plan soak is 4 h and restarts members). That contradicted [D68](../decisions.md) (the 4 h soak reads the trend NOTRUN by design, and that does not fail it): D68 says "does not fail it"; that it should not hold the row either is the coordinator's reading, not the user's words. Since the commits after wave 306 the driver passes such a row when the soak passed, every process is unjudged only for its short life or its restart, and a mount's peak was compared with its cap; an undecided or growing trend, an unread cap or a missing verdict still holds the row. Candidate 2 still runs the old rule (its driver is frozen at `d1b39f19b`). |
| [K092](../k/K092.md) | NOTRUN | Tier c: no command in the plan asserts the row. |

The unit suite as a group (`G`) is FAIL: 8 commands failed, exactly the eight that are red on devel (`test_append_cohort`, `test_append_extent`, `test_append_prepare_batch`, `test_forward_once`, `test_k161_retained_create_parent`, `test_k190_cut`, `test_publication_persistence`, `test_report_session_apply`). Each row is judged by its own named tests from that run. All 201 checks of the 99 rows that go to VERIFIED have a PASS in an attempt and nothing but SKIP in the others.

## What the register takes from it (wave 306)

Rule (coordinator, after K078 on Nov 9): a row becomes VERIFIED when every check the plan lists for it passed on a frozen candidate **and** the row owes nothing else. A row that owes more (a run on separate hosts, a decision, a mounted case, a measurement) keeps its state and gets a note with the pass. A row whose test is red on devel today, or whose row file changed after the candidate commit, keeps its state. K178 named "SR endurance", which is outside its plan line: the RDMA soak (SR) passed as a group on fstor007, and the driver passes an RDMA group only when every member and mount shows the transport; the soak's memory verdict belongs to K183 and K198, not to this row. Stated limits ("not assigned", "known limit", "timed on one host") stay in the Owed line and do not hold a row back.

- **VERIFIED, 99 rows.** From VERIFY (62): [K042](../k/K042.md), [K043](../k/K043.md), [K106](../k/K106.md), [K111](../k/K111.md), [K112](../k/K112.md), [K144](../k/K144.md), [K146](../k/K146.md), [K148](../k/K148.md), [K150](../k/K150.md), [K153](../k/K153.md), [K156](../k/K156.md), [K159](../k/K159.md), [K163](../k/K163.md), [K165](../k/K165.md), [K168](../k/K168.md), [K169](../k/K169.md), [K172](../k/K172.md), [K173](../k/K173.md), [K175](../k/K175.md), [K176](../k/K176.md), [K177](../k/K177.md), [K178](../k/K178.md), [K179](../k/K179.md), [K180](../k/K180.md), [K181](../k/K181.md), [K184](../k/K184.md), [K185](../k/K185.md), [K188](../k/K188.md), [K191](../k/K191.md), [K192](../k/K192.md), [K193](../k/K193.md), [K195](../k/K195.md), [K197](../k/K197.md), [K199](../k/K199.md), [K202](../k/K202.md), [K203](../k/K203.md), [K204](../k/K204.md), [K205](../k/K205.md), [K206](../k/K206.md), [K207](../k/K207.md), [K209](../k/K209.md), [K211](../k/K211.md), [K218](../k/K218.md), [K221](../k/K221.md), [K224](../k/K224.md), [K225](../k/K225.md), [K226](../k/K226.md), [K227](../k/K227.md), [K228](../k/K228.md), [K230](../k/K230.md), [K231](../k/K231.md), [K233](../k/K233.md), [K235](../k/K235.md), [K237](../k/K237.md), [K240](../k/K240.md), [K241](../k/K241.md), [K242](../k/K242.md), [K243](../k/K243.md), [K245](../k/K245.md), [K246](../k/K246.md), [K247](../k/K247.md), [K248](../k/K248.md). From FIXED (37): [K031](../k/K031.md), [K061](../k/K061.md), [K079](../k/K079.md), [K080](../k/K080.md), [K081](../k/K081.md), [K083](../k/K083.md), [K085](../k/K085.md), [K086](../k/K086.md), [K087](../k/K087.md), [K088](../k/K088.md), [K089](../k/K089.md), [K090](../k/K090.md), [K091](../k/K091.md), [K093](../k/K093.md), [K095](../k/K095.md), [K096](../k/K096.md), [K097](../k/K097.md), [K098](../k/K098.md), [K099](../k/K099.md), [K100](../k/K100.md), [K101](../k/K101.md), [K103](../k/K103.md), [K104](../k/K104.md), [K107](../k/K107.md), [K116](../k/K116.md), [K117](../k/K117.md), [K120](../k/K120.md), [K123](../k/K123.md), [K124](../k/K124.md), [K131](../k/K131.md), [K138](../k/K138.md), [K140](../k/K140.md), [K145](../k/K145.md), [K149](../k/K149.md), [K152](../k/K152.md), [K154](../k/K154.md), [K160](../k/K160.md).
- **Passed, state kept, 94 rows.** VERIFY (55): [K001](../k/K001.md), [K002](../k/K002.md), [K004](../k/K004.md), [K005](../k/K005.md), [K006](../k/K006.md), [K011](../k/K011.md), [K012](../k/K012.md), [K013](../k/K013.md), [K014](../k/K014.md), [K015](../k/K015.md), [K016](../k/K016.md), [K017](../k/K017.md), [K019](../k/K019.md), [K020](../k/K020.md), [K021](../k/K021.md), [K022](../k/K022.md), [K029](../k/K029.md), [K033](../k/K033.md), [K034](../k/K034.md), [K035](../k/K035.md), [K036](../k/K036.md), [K037](../k/K037.md), [K039](../k/K039.md), [K040](../k/K040.md), [K041](../k/K041.md), [K044](../k/K044.md), [K048](../k/K048.md), [K050](../k/K050.md), [K105](../k/K105.md), [K108](../k/K108.md), [K109](../k/K109.md), [K113](../k/K113.md), [K118](../k/K118.md), [K134](../k/K134.md), [K157](../k/K157.md), [K164](../k/K164.md), [K166](../k/K166.md), [K167](../k/K167.md), [K170](../k/K170.md), [K174](../k/K174.md), [K182](../k/K182.md), [K187](../k/K187.md), [K189](../k/K189.md), [K194](../k/K194.md), [K196](../k/K196.md), [K201](../k/K201.md), [K212](../k/K212.md), [K217](../k/K217.md), [K220](../k/K220.md), [K223](../k/K223.md), [K234](../k/K234.md), [K249](../k/K249.md), [K250](../k/K250.md), [K251](../k/K251.md), [K253](../k/K253.md). FIXED (39): [K028](../k/K028.md), [K045](../k/K045.md), [K046](../k/K046.md), [K047](../k/K047.md), [K054](../k/K054.md), [K055](../k/K055.md), [K062](../k/K062.md), [K063](../k/K063.md), [K064](../k/K064.md), [K066](../k/K066.md), [K069](../k/K069.md), [K070](../k/K070.md), [K072](../k/K072.md), [K074](../k/K074.md), [K082](../k/K082.md), [K094](../k/K094.md), [K110](../k/K110.md), [K114](../k/K114.md), [K115](../k/K115.md), [K119](../k/K119.md), [K121](../k/K121.md), [K122](../k/K122.md), [K125](../k/K125.md), [K126](../k/K126.md), [K127](../k/K127.md), [K128](../k/K128.md), [K130](../k/K130.md), [K132](../k/K132.md), [K133](../k/K133.md), [K135](../k/K135.md), [K136](../k/K136.md), [K137](../k/K137.md), [K139](../k/K139.md), [K142](../k/K142.md), [K143](../k/K143.md), [K147](../k/K147.md), [K155](../k/K155.md), [K162](../k/K162.md), [K216](../k/K216.md). Two of them for another reason than what they owe: K182 (its test `test_txn_stack_frames` is red on devel today) and K187 (row changed in waves 300 to 303).
- **FAIL 7 and NOTRUN 5:** a note on each row, no state change.
- K171 passed its checks and is OPEN; nothing recorded there.

A FAIL of a VERIFIED row on candidate 2 or on the final candidate puts the row back to VERIFY.

## After candidate 2's unit run (Dec 7)

Candidate 2 (`d1b39f19b`) ran its unit suite on node9900 the same day: 1,079 commands, 13 failed. Nine are among the ten known red tests. Four are not, each seen once and not rerun; candidate 1 passed all four in the same 8-job pool:

| Test | What the application call did | Rows |
| --- | --- | --- |
| `test_k201_mounted` | `pwrite()` of a held block returned -1 `EIO` after about 28 s on a healthy cluster; mount on RDMA | [K201](../k/K201.md): note, stays VERIFY |
| `test_k191_late_reserve` | the first `O_APPEND` `write()` returned -1 `EIO` | [K191](../k/K191.md): VERIFIED back to VERIFY |
| `test_k42_peer_stop_open` | an appender's `write()` with `O_APPEND` returned -1 `EIO` after 30.4 s; mount on RDMA | [K112](../k/K112.md) (its reproducer; the plan line did not name the test and does now): VERIFIED back to VERIFY. Note on [K042](../k/K042.md) |
| `test_k131_rename_open` | no wrong result; 0 of 200 unlink rounds raced, so the test says "race-not-exercised" | [K131](../k/K131.md) back to FIXED, [K159](../k/K159.md) and [K165](../k/K165.md) back to VERIFY |

Five of the 99 rows therefore leave VERIFIED: 94 remain. The cause is open. What the kept logs of the run show (read by the node9900 session, nothing rerun): in `test_k42_peer_stop_open` the write waited 30.4 s while the test's own fault hold answered the file's publication BUSY 41 times, then ended at the no-progress bound; in `test_k201_mounted` the `pwrite()` waited the 8.0 s of the test's own flush hold and failed with it, with no refusal by any member; the `test_k191_late_reserve` directory was not kept (TCP, the same hold is set before the failing write). On candidate 1 each of these writes returned while the held publication stayed behind it. Three of the four are a write that returns `EIO` with every member up, and the tree between the two candidates took the K236 cache-rights change, which has paths that end a wait with `EIO`; that is a lead, not a finding. A triage session (both trees on one host, alone, eight at once, in a full unit run, then the first failing wave) is proposed and not started.

## Repeat it

On a gate host, from a clean tree of the frozen commit built with the default libfuse (3.18.3):

```sh
python3 scripts/candidate_run.py --sha <commit> --src <tree> --faults <faults tree> --dir <new attempt dir> --groups <list> --transport tcp
python3 scripts/candidate_run.py --combine <attempt dir> ... --incomplete-ok
```

RDMA groups add `--transport rdma --rdma-dev mlx5_0 --rdma-ip <address>`; `--dry` prints the selection. The groups are in `scripts/candidate_groups.tsv`. One directory is one attempt on one host; a second attempt of a group is a new directory. Hosts used: node9900 (G; then the TCP groups; then OT again) and fstor007.

## Not checked

- Whether the K102 failure in attempt 2 really was the missing fault client: taken from the session's report.
- The memory verdict of both soaks (NOTRUN by method), and the RSS verdict of the RDMA soak.
- Hh and Hi (no `ior`).
- Anything on the tree after `de9775ccc`: 243 source, test and script files changed up to `d1b39f19b`.
- The plan keeps the lines of VERIFIED rows, so the next candidate runs them; nothing forces that (the plan check asks a line only of FIXED and VERIFY rows).
- Raw attempt records are not kept in the repository; the combined table was read on the coordinator's Mac and the hosts were cleaned.
