# Alpha 1.0 release gate at d6c2a095ec2a (Dec 20 and 21, 2026)

Report of run book step 9, by the tech lead, for fable's review and the user's yes. Commit
d6c2a095ec2a1e48b3d21adad6650cb052bd5742; every counted binary prints that commit.

**Reading:** of the 143 rows that block alpha, 142 are VERIFIED and one, [K53](../k/K053.md), is CLOSED; none is open. No group in the set is left with an open product
failure that blocks alpha. The unit gate (G) and the address-sanitizer group (SANA) are FAIL as groups; each red line
is placed below. **Verdict: accepted.** Fable's review
found nothing that blocks, and the user answered "Yes, release 1.0" on Dec 21 with section 5's points shown
([D170](../decisions.md)).

## 1. G first: FAIL on every host

| Host | Total | FAIL | NOTRUN | OVERBUDGET |
| --- | --- | --- | --- | --- |
| node9900 (of record) | 1367 | 3 | 16 | 8 |
| fcstor006 | 1367 | 5 | 7 | 38 |
| fcstor003 | 1367 | 5 | 7 | 37 |
| fstor007 | 1367 | 4 | 7 | 11 |

| Red line | Hosts | Placement |
| --- | --- | --- |
| `test_k211_turn_content` (1250) | all four | the expected red: [K388](../k/K388.md), a stated 1.0 limit |
| fault-unit lines (1068, 1069, 1071) | 1069 on all four; the others on the three fcstor/fstor hosts | bin 1, the runner ([K433](../k/K433.md)); run by hand on node9900 with `make test-fault-units` and G part 2, rc 0 |
| `test_k236_cross_mount --concurrent-shared-writes` (1164) | node9900 | bin 2 (ptrace_scope 2); rc 0 on fcstor006, in G and alone ([K236](../k/K236.md)) |
| `test_k122_same_chunk multi8` (1199) | fcstor006, fcstor003 | bin 3, 1.2, blocks no: one call takes 8 to 12 s, the data is correct ([K122](../k/K122.md)); also red on fcstor004 (11.92 s), in a G that did not finish there; green on node9900 and fstor007 |

On none of the four hosts did `rdma_memcheck` run under valgrind, and `test_fault_gate_list` did not run.

## 2. Groups that count

| Group | Verdict | Where |
| --- | --- | --- |
| Q3T, Q6T, Q9T | PASS twice each | fcstor006, fcstor003 |
| Q3R, Q6R, Q9R | PASS once each | fcstor003 |
| OT | PASS twice | fcstor006, fstor007 |
| OR | PASS with a note | fstor007; one repetition's 3383 ms REPORT (bound 3.0 s) was within the bound in the solo re-run, bin 2, known errors ([K15](../k/K015.md)) |
| Hb, Hc, Hd, Hg, Hi, SC, E3, IN | PASS | fcstor006 (Hc: fstor007) |
| SIT, SIR | PASS | fcstor004 (TCP), node9901 (RDMA, fourth attempt) |
| K236, K255, K283, K293, K293C, K297, K298, K383C, K392C and the other short groups | PASS | fstor007 |
| RH, RN | PASS | fstor007, after one test binary the lane had not built was built |
| K283C | NOTRUN | missed its trigger in all three attempts (node9900, fstor007 twice); [K283](../k/K283.md) closes on its other two groups |
| SANT | PASS, 136 of 136 | xefs2, a VM used for correctness only; both source trees file for file the gate commit (6,783 files, 0 differing) |
| SANA | FAIL (group ceiling, 910 s) | fcstor006; in the group run 146 PASS and `meta_apply` FAIL by a leak in its own test harness; the 148th entry, `stop_blocked_stderr`, had not run when the ceiling hit and passed alone afterwards on the same host (31 s) |
| SK, SR | PASS | readings only (soaks are outside alpha, D168): SK on fcstor006 and fstor007, SR on fstor007 |
| Step 8: medium1 (RDMA), medium2 (TCP) | PASS | members on three hosts each, mounts on fstor007: core 218/218, extras 5/6 (the skip is `mmap_write_read`, published limit L11: shared mmap returns `ENODEV` by design), 2client 72/72, durability 27/27 |

SIT and SIR carry K22, K108, K109 and K113 through the repetition k22-snapshot-import-1gib (K22 also through
k22-leader-admission). K22 and K108 block and are VERIFIED; K109 and K113 do not block and stay VERIFY for 1.2.

## 3. Attempts left out, whole, with their cause

| Attempt | Cause |
| --- | --- |
| Q3R, Q6R, Q9R (fstor007) | mount path too long: `efs-fuse` refuses ([K432](../k/K432.md)) in k269-getattr-reuse |
| Q6T third copy (fstor007) | the same refusal in k269-getattr-reuse; also d4-progress and its cascade, see below |
| Q3T third copy (fstor007) | the same refusal; k269-getattr-reuse is its only failing gate |
| Q9T third copy (fstor007) | the same refusal; k269-getattr-reuse is its only failing gate |
| OR and OT (fcstor003) | the same refusal |
| SIR attempt 1 (node9901) | EFS_STORE_ROOT not set, 0 s |
| SIR attempt 2 (node9901) | K432, 14 s |
| SIR attempt 3 (node9901) | stopped by the lane before a repetition ended (rc -15) |
| first tcp attempt (fcstor006) | lane configuration; replaced by tcp2 |
| node9900 `gdir` | cut and re-run as `gdir2` with the coupled groups skipped |

The third Q6T copy also missed d4-progress's drain bound: load from another user of the host ([K147](../k/K147.md),
known errors). Its later failures are a harness cascade (K433).

The Q3T and Q9T failures were found when this table was built, after fable's ruling on Q6T, and fable then ruled them
excluded whole on the same ground. They show the k269 refusal without a d4-progress failure before it, and no cascade
followed: every later gate passed in both.

## 4. NOTRUN

- MT (K374, K376, K377, K382) and the placeholder groups K387C to K407C (K387, K388, K389, K393, K395, K397, K398,
  K399, K403, K407): out of the alpha set, 1.2.
- DC: fuzzing, needs 52 cores; beta gate (D168). Hh: beta gate (D168).
- The mounted cell of K283C (a leader change during the batch): not run in this gate.
- `rdma_memcheck` under valgrind and `test_fault_gate_list`: not run on any gate host (K433).

## 5. What the release yes accepts

A yes covers these points, and only as they are stated here:

- (a) [K38](../k/K038.md): the user's own acceptance. It closed on G, SC and Hi; its ior proof with 36 ranks (Hh) is beta work.
- (b) G is FAIL as a group on all four hosts, each red line placed: K388's expected red; the K433 runner lines, passed by
  hand; K236 on node9900 by a host setting, passed on fcstor006; K122's `multi8`, a real slowness left for 1.2.
- (c) SANA is FAIL as a group: its time ceiling, and one leak in a test's own harness.
- (d) Q3R, Q6R and Q9R stand on one valid attempt each, the exception to the two-attempts rule recorded in wave 1236.
- (e) K283C is NOTRUN: a leader change during a metadata batch was not exercised in this gate.
- (f) `rdma_memcheck` never ran under valgrind, and `test_fault_gate_list` never ran (K433).
- (g) OR counts as PASS although one repetition's REPORT took 3383 ms against 3.0 s; it was within the bound when run alone.
- (h) The published limits and known errors in the release note.

## 6. For 1.2

SANA's ceiling and its serial barriers, `meta_apply`'s harness leak, Q6R at 3,178 s of 3,300 s, K432's boundary, K433's
items, K283C's trigger, and the traceback of `test_k236_cross_mount`.

## 7. Kept on the hosts, for the removal sheet

- fstor007, `/data1/efs/runs/`: gate-d6c2a095ec2a-rdma2, -rdma2-smoke, -rdma2-smoke2, -rdma2-store, -short, -orsolo;
  k3c, k3c-store, r2-logs.
- node9900 and node9901: nothing. On the user's yes (Dec 21, after the release) the three gate directories on node9900, the
  ten on node9901 and `chain-mini` on node9901 were removed from `/data1/efs/runs/`; rows and pages that cite them keep
  their figures, but the raw logs no longer exist. The removal's lists and logs are in
  `~/orcd/scratch/efs/rm-gate-20261221-<host>/`.
- fcstor006, `/data1/13/`: gate-d6c2a095ec2a-tcp, -tcp2, -tcp2-smoke, -tcp2-store, -tcp2-sbs-store, tcp2t; `/tmp/efs/runs/`:
  -tcp, -tcp2, -tcp-tmp.
- fcstor003, `/data1/14/`: gate-d6c2a095ec2a-q69t, -q69t-store, -q69t-tmp, -rdma3, -rdma3-store, -rdma3-tmp;
  `/tmp/efs/runs/`: -rdma3.
- fcstor004, `/data1/01/`: gate-d6c2a095ec2a-f004g (no group finished there), -sit, -sit-smoke, -sit-store, -sit-tmp, sitt;
  `/tmp/efs/runs/`: -f004, -f004g, -sit.
- xefs2: gate-d6c2a095ec2a-sant.
- Step 8, both clusters stopped cleanly and released: stores `/data1/14/m1` on fcstor007 to 009 and `/data1/03/m2` on
  fcstor011 to 013; bin dirs `/tmp/efs/bin/d6c2a095ec2a-standing-medium1-<host>` and `-medium2-<host>` there; on fstor007
  `/data1/efs/bin/d6c2a095ec2a-standing-medium1-fstor007` and `-medium2-fstor007`; logs under `/tmp/efs/logs/d6c2a095ec2a/`
  and, on fstor007, `/data1/efs/logs/d6c2a095ec2a/`.
- The build trees under each host's source root.
