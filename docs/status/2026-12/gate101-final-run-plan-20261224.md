# The final 1.0.1 gate run: a plan (Dec 24, 2026)

For fable and the tech lead. A proposal: it changes no gate rule. Parts and scripts:
[release gate](../../how-it-works/release-gate-101.md), [freeze](alpha-1.0.1-freeze-20261223.md). `H` is the release head.

## What blocks the start

| Blocker | What ends it |
|---|---|
| part 1 "again": the busy unmount on fcstor004, `test_k398_reformat.py` ([K398](../k/K398.md)) and a second one in K517's cell (05:56) | a reason; local_36d91ad6 runs the rounds |
| [K531](../k/K531.md)'s row is OPEN in `part7-rows.tsv`: with `GATE_RELEASE`, `check_rows.py` stops **every** part | the user's answer |
| K484 (`376a497548`, not on devel) | one gate half passed there (test run and named tests); the other half, fable's go, the merge |
| [K543](../k/K543.md) | the decision whether it goes into 1.0.1 |
| `coord/gate101-soak-local` (`bf15da2f05`: parts 4 and 5 alone, soak on local disk, part 5 on node9901) | its RDMA proof, then the merge: joined on devel, with `tests/test_gate101_scripts.py` run on the join |
| `claude/gate101-k106-judge` (`b8a6b004fa`: the judge accepts K538 only, note A; the `prlimit` wait repaired, note D) | the merge |
| parts with no whole PASS (below) | a whole trial each, before `H` is chosen |

The final run is never a part's first run. Whole trials still owed: 4 and 5 (each one, with the soak-local script once it
is on devel), 2, 3, 7a, 7b, 7f, and also 1 "again", 7c and 7d, whose whole trials failed. 10b and 10c are out of the final run
([D210](../decisions.md): the user's word). 64 + 18 and 62 + 18 minutes for parts 4 and 5 are sums of two runs, not a run.

**7a and 7b are estimates.**

| Plan | Total, first start to last result | Set by |
|---|---|---|
| without 10b and 10c ([D210](../decisions.md)) | 135 min (2 h 15) | 4, 7c, 7d on fcstor003 |

## Before any part starts

1. Nothing in "What blocks the start" is open. Every branch or sha a row of `part7-rows.tsv` names is in `H`.
2. Every command runs from the Mac with `GATE_RELEASE=H` and the session's own id; on fcstor hosts also `GATE_SLOT=NN`
   (a data slot the run may use, never `m1` or `m2`).
3. After the last part: `scripts/evidence/gate101/compare-builds.sh` over every part's host, then release the holds.

## The parts

Commands are under `scripts/evidence/gate101/`. "Minutes" is wall time from the part's last trial, build included; the
run directory follows `~/orcd/scratch/efs/gate101/`. "est" is the script's own figure, not a measurement. "When" is
minutes from the first start. Hold: `alone` is the tracker's `performance`, `shared` is `cluster`; this plan still puts
one part at a time on a host. 

| Final-run part | Last whole PASS | Command | Hosts it may use | Hold, net | Minutes, from | Ports | Waits for | When, host | Socket path, bytes (margin to 107) |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `0effc12e35` | `p1.sh H` | a mount host; default node9901 | shared, TCP | 20: `0effc12e35/p1/052754`, node9901, passed | the tests' own | nothing open | 0-20 node9901 | 80 (27), note F |
| 1, again | not proven | `p1.sh H fcstor004` | no AVX-512: fcstor004 or 006 | shared, TCP | 25: `4c681f3d47/p1/025029`, fcstor004, **a FAILED run** | the tests' own | 8b (same host) | 25-50 fcstor004 | 74 (33), note F |
| 1b | `f6af3d6335` | `p1b.sh H node9900` | a mount host; default fstor007 | shared, TCP | 34: `f6af3d6335/p1b/055148`, fcstor003, passed | the tests' own | 7f (same host) | 41-75 node9900 | 80 (27), note F |
| 1c | `a0512862ad` | `p1c.sh H` | fstor007 (ptrace, RDMA) | shared, both | 2: `a0512862ad/p1c/055024`, fstor007, passed | the tests' own | none | 0-2 fstor007 | 72 (35) |
| 2 | owed (`781232bcd4` is older than the judge and the test) | `p2.sh H` | ASan: not node9900 or 9901 | shared, TCP | 17: `781232bcd4/p2/014825`, fcstor005, passed | the tests' own | the merge of `b8a6b004fa`, and K484 landed | 0-17 fcstor005 | 77 (30), note F |
| 3 | owed (`ed97284255` is older than the judge and the test) | `p3.sh H` | x86 ORCD; default node9900 | shared, TCP | 25: `ed97284255/p3/034241`, node9900, passed | the tests' own | the merge of `b8a6b004fa`, and K484 landed | 0-25 node9900 | 83 (24), note F |
| 4 | not proven whole | `p4.sh H` | a mount host with no other efsd or make of ours; default fcstor003 | **alone**, TCP | 82 = 64 (a NOTRUN run: `5a0d77ece3/p4/054640`, fstor007) + 18 (soak alone: `ba144d7556/p4/062816`, fcstor006) | 18900, 18940 up, soak 19820 up; never beside 5 | the soak branch on devel | 0-82 fcstor003 | 97 (10) |
| 5 | not proven whole | `p5.sh H` | RDMA hardware and as part 4; default node9901; fcstor has `mlx5_2`, untried | **alone**, RDMA (three steps TCP) | 80 = 62 (**a FAILED run**: `5a0d77ece3/p5/055621`, node9901) + 18 (soak alone, TCP, fcstor006) | as part 4 | part 1 (same host); soak branch; note B | 20-100 node9901 | 103 (4) |
| 6a | `5a0d77ece3` | `p6a.sh H fcstor004` | an fcstor host only (note F); default fcstor005 | shared, TCP | 3: `5a0d77ece3/p6a/054339`, fcstor005, passed | the SIT harness's | 6c (same host) | 172-175 fcstor004 | 101 (6) |
| 6b | `5a0d77ece3` | `p6b.sh H fcstor006` | an fcstor host only (note F); default fcstor004 | shared, TCP | 107: `5a0d77ece3/p6b/054328`, fcstor004, passed; note G | the test's own | none; start first, nobody walks its directory | 0-107 fcstor006 | 105 (2) |
| 6c | `54558163aa` | `p6c.sh H fcstor004` | a mount host; default fcstor003 | shared, TCP | 18: `54558163aa/p6c/062004`, fcstor003, passed | the test's own | 10a (same host) | 154-172 fcstor004 | 80 (27) |
| 6d | `f6af3d6335` | `p6d.sh H` (fixed host: `GATE_HOST=fcstor003`) | a mount host; default fcstor006 | shared, TCP | 2: `f6af3d6335/p6d/054827`, fcstor003, passed | 19760-19799 | 6e (same host) | 142-144 fcstor003 | 84 (23) |
| 6e | `2a75e1085a` | `p6e.sh H` (`GATE_HOST=fcstor003`) | a mount host; default fcstor004 | shared, TCP | 7: `2a75e1085a/p6e/060348`, fcstor004, passed | 19600-19800; not beside 10a | 7d (same host) | 135-142 fcstor003 | 66 (41) |
| 7a | not proven | `p7.sh a H fcstor004` | a mount host; default fcstor005 | **alone**, TCP | est 40; one line alone took 24 (`fbf431ec95/p7a/050420`, fcstor006) | the cells' own | 7b (same host) | 80-120 fcstor004 | 77 (30) |
| 7b | not proven | `p7.sh b H fcstor004` | an fcstor host; default fcstor006 | **alone**, TCP | est 30; no whole run | the cells' own | 1, again (same host) | 50-80 fcstor004 | 78 (29) |
| 7c | not proven | `p7.sh c H fcstor003` | a mount host; default fcstor004 | shared, TCP | 22: `cf44d95ff4/p7c/020314`, fcstor004, **a FAILED run** | the cells' own | 4 (same host) | 82-104 fcstor003 | 77 (30) |
| 7d | not proven | `p7.sh d H fcstor003` | a mount host; default fcstor006 | shared, TCP | 31: `fa7ce4c725/p7d/024721`, fcstor005, failed (two lines at the build, so it may run longer) **(a FAILED run)** | the cells' own | 7c (same host) | 104-135 fcstor003 | 77 (30) |
| 7e | `13efbc2316` | `p7.sh e H` | the VM efs4 only | shared, TCP | 4: `13efbc2316` on efs4 (`/data1/efs/runs/gp7e-13efbc-050910`), passed | the cell's own | none | 0-4 efs4 | 75 (32) |
| 7f | not proven (the `9a18a35566` trial does not count: the script changes with `58cb481f2ffa`) | `p7.sh f H` | node9900, node9901, fstor007 (RDMA and /data1) | **alone**, RDMA | 16: `9a18a35566/p7f/074016`, node9900, by the older script | the cell's own | part 3 (same host) | 25-41 node9900 | 81 (26) |
| 8 | `2360246108` | `CELL_MOUNT=fcstor004 p8.sh H` | mount fcstor004 (proven) + fcstor008-010 | shared, TCP | 18: `2360246108/p8/g101p8-23602461-050933`, passed | 23601-23603 | none | 0-18, fcstor004 + 008-010 | not computed |
| 8b | `9802662a07` | `CELL_MOUNT=fcstor004 p8b.sh H` | as 8; RDMA only on the user's word | shared, TCP | 7: `9802662a07/p9/g101p9-9802662a-043531`, passed | 23601-23603 | 8 | 18-25, same | not computed |
| 9 | `f6af3d6335` | `TAKEOVER_MOUNT=fcstor005 p9.sh H` | mount fcstor005 (proven) + three server hosts | shared, RDMA | 7: `f6af3d6335/p9/k475-20261224-055209`, passed (run id to result) | 18620-18629 | 8b | 25-32, fcstor005 + 008-010 | not computed |
| 10a | `f6af3d6335` | `p10a.sh H fcstor004` | a mount host; default fcstor006 | shared, TCP | 34: `f6af3d6335/p10a/054832`, fcstor005, passed | 19600, 19650; not beside 6e | 7a (same host); note C | 120-154 fcstor004 | 75 (32) |
| 10b (out, D210) | not proven | `p10b.sh H fcstor005` | RDMA mount host; default fstor007 | shared, both | est 170; never run | `candidate_run.py` groups | 9 (same host); note C | 32-202 fcstor005 | 89 (18) |
| 10c (out, D210) | not proven | `p10c.sh H` | RDMA mount host; default fstor007 | shared, both | est 220; never run | `candidate_run.py` groups | 1c; note C | 2-222 fstor007 | the start check refuses it on fstor007 (112, -5) |

## Order, and who waits

Start at once: 1 (node9901), 3 (node9900), 1c (fstor007), 4 (fcstor003), 2 (fcstor005), 8 (fcstor004 + 008-010), 6b
(fcstor006), 7e (efs4). Then each host takes the next part in "When". Server-only hosts 007 to 012 serve 8, 8b and 9
only; they mount nothing. Whether the sanitizer lists could run there was not checked, so 2 and 3 stay on mount hosts.
8, 8b and 9 stay on mount hosts they have passed on.

Wanted twice: **node9901** by 1 and 5 (5 waits 20 min); **node9900** by 3, 7f, 1b (the last two wait); **fcstor003** by
4, 7c, 7d, 6e, 6d; **fcstor004** by 8, 8b, then "1, again", 7b, 7a, 10a, 6c, 6a in turn; **fcstor005** by 2, 9, 10b.

Without 10b and 10c (D210) the "When" column's later turns change: 10a (32-66), 6c (66-84), 6a (84-87), 6e (87-94) and
6d (94-96) go to fcstor005; the last result is then fcstor003's at 135. The column and the lists above still show the
plan with them.

If fcstor005 fails, 2 and 9 go to fcstor006 after 6b: at most 195 min.

## The parts whose last whole trial failed

| Trial | The red | Since |
|---|---|---|
| 1, again (`4c681f3d47`, fcstor004; [page](gate101-p1-trial-fcstor004-20261224.md)) | `test_read_errno.py` and `test_k485_errno.py` did not compile | closed: pass from `cc5fe59b1d`, on devel |
| the same | `test_k122_same_chunk.py`: 1.61 s for a 1.00 s bound | ruled ([K213](../k/K213.md), wave 1962): on an fcstor host a reading, never a pass; `p1_judge.py` prints it so (`ae6871f0ac`, on devel) |
| the same | `test_k398_reformat.py`: `fusermount3 -u` failed, no user found | **open**: [K398](../k/K398.md) says it holds part 1 and is being repeated |
| 7c (`cf44d95ff4`) | K484: "the message does not name the member"; K501's mounted cell reached 0 of 20 | K484's line passed at `05914b758928`; K501's `--alone` form left part 7 (`ce2c292b7f`); no whole 7c run since |
| 7d (`fa7ce4c725`) | k249 and k252 did not build: `fault-gate-bins runs alone` | closed in the script (`80b149106f`); both passed there, no whole 7d run since |

(The `test_k211_turn_content.py` red is the named known red K388.)

## A red

- **The reason is written down before the rerun starts. A second red of the same shape ends the run for that head.**
- Same head: the part's minutes again, on its own host after that host's chain (a part has no partial rerun that counts).
  4, 5, 7a, 7b and 7f need the host alone again. A red in 6b repeats 107 min, and a second teardown red
  there is a finding, not a retry.
- A red that needs a source change moves the head: every part repeats, 135 min.

## Notes

- **A.** `k106_accept_starved` (parts 2 and 3): a red counts as known only when the judge names its K538 end; any other
  end is a red, and the 40 runs before the parts are struck (tech lead, Dec 24). Judge proof at devel `05914b7589`, the
  current entry 60 times under each sanitizer (one build, then `EFS_SAN_ONLY=k106_accept_starved
  EFS_SAN_BUILD=<that build> bash tests/sanitizer_check.sh asan|tsan` per run, `p3_judge.judge()` on each red output): ASan (fcstor003) 55 passed, 5 K538; TSan (fstor007) 54 passed, 5 K538,
  1 other shape (note D). All 10 K538 reds were accepted and named, the other one refused. No K541 end came, so it left
  the judge (`d63219071e`): a K541 end in the final run is a red. One real output of each outcome, kept on ORCD:
  K538 accepted `~/orcd/scratch/efs/k106judge/070912-asan/red53.out` and `~/orcd/scratch/efs/k106judge/070912-tsan/red17.out`; refused `~/orcd/scratch/efs/k106judge/070912-tsan/red55.out`.
- **B.** `k31-rdma-mount` is a red of part 5 (`port_xmit_data` delta 0 in `5a0d77ece3/p5/055621`) until its owner shows
  otherwise. It passed with members on other hosts; part 5 has all on one. Its soak row in that run was stopped by hand.
- **C.** The freeze page asks for a page that maps every part 10 group before the first run; not checked here.
- Soak has not yet run to the end on node9901 (part 5's default host). No efsd or make of ours was on it at 06:55; a
  tracker hold alone does not show that at run time.
- 4 and 5: the soak step refuses beside any other efsd or make of the same user, held or not.
- **D.** The one other red (TSan run 55, `prlimit` scenario, "member 3 raising its flag did not happen in 10 s"). Member
  3 (`/data1/efs/runs/kj070912/c-08y7lgy6/n3.log` on fstor007) raised the flag from the real `EMFILE` at 13:05:08.680,
  90 ms after the leadership was put back on it, handed both groups over by .718 and cleared the flag at .720 on a
  successful `accept()`. The test's wait asks whether there are more "set" than "cleared" lines **now**, every 0.1 s, so
  it missed those 40 ms and ran out 50 s later (10 s, times 5 under a sanitizer): the server did its part, and a longer
  wait would not help. `live_conns` was 27 through `toggle`, 26 at the set and 24 at the clear, so connections of
  `toggle` were probably still closing when `prlimit` set the file limit, which let `accept()` succeed again at once
  (inference). Whether host load matters is not shown: no member log of a passing run was kept. 1 of the 55 TSan runs
  that reached `prlimit`, 0 of 55 under ASan. The repair is in `b8a6b004fa`: only `prlimit` also takes a "set" line
  written since before the limit was lowered; a scenario with a flag file waits as before; no time limit changed
  (`tests/test_k106_poke_wait.py` fails on the old wait and on the first repair). Not repaired: once under TSan the flag
  fell 20 ms after it rose, by a successful `accept()`, before any hand-over (`did not happen in 20 s`, kept store
  `/data1/efs/runs/kf082225/c-x8o1_ht7` on fstor007).
- **E.** The first repair (`2b11aa0a18`, an extra log read before every starved dial) failed far more often under TSan,
  mechanism unknown. Four test files on one TSan build on fstor007, 8 rounds in rotating order (`~/orcd/scratch/efs/k106fix/082225/four2.sh`,
  results in `four2.log`): old test 7 passed, 1 K538; old test plus only that read 3 passed, 4 K538, 1 early `EIO`;
  the first repair 2 passed, 6 K538; `b8a6b004fa`'s test file (run as `6cbcf0fcc2`) 8 passed, and 8 of 8 under ASan.
  The old test is red with K538 at times, so these 8 do not show a lower rate than its own.
  The early `EIO` (11.7 s, `put_fragments ... attempt 4 failed ... giving up`, kept store `c-4rpoloag`) is
  [K541](../k/K541.md)'s end (a), which note A's judge no longer accepts.
- **F.** The control socket is `$TMPDIR/efs-control-<16 hex>.sock` of the mount and must fit 107 bytes. The column is
  the longest one a part's cells make on the host in "When, host", computed from the part scripts and `qualify.py`
  (longest live gate: `k269-getattr-reuse`, `TMPDIR` `<store>/q3t/w/live/o/k269-getattr-reuse/run`; the k269 paths of
  `5a0d77ece3/p4/054640` and `p5/055621` are exactly these). A `/data1/efs/runs` store (node9900, node9901, fstor007,
  efs4) is 6 bytes longer than a `/data1/NN` one. 6a is 107 there and 6b 111, so both run on fcstor hosts (tech lead,
  Dec 24); 6b failed that way on node9900 (`177b41f64aed/p6b/114314`). The start check refuses 10c on fstor007 (112,
  computed; 10c is out of the run, D210, and never ran). Rows 1 to 3 and 7 are "plus harness directories not traced"
  (margin 23 bytes or more). 8, 8b and 9: passed whole on their hosts, names unchanged, `common.sh`'s `gate_main` not on
  their path.
- **G.** 6b's load. The whole pass `5a0d77ece3/p6b/054328` (fcstor004, 05:44-07:31) ran with `sar -q` 1-minute load
  mostly 9 to 18, peaks 29 and 52; `73b3bbaf1e/p6b/181532` (fcstor004, the day before) mostly 11 to 14, peak 26. In the
  trial at `e8898b7b5c49` (fcstor006, 11:50) the load was 90 before the cell started, 585 at 12:00 and 12 to 23 from
  12:04 with the cell doing the same work, while another session's hold there ended at 12:03. Several hundred is
  therefore not a property of 6b; where it came from is not shown.
- A PASS in the table is by the script of that day; the gate page lists which scripts changed since.
