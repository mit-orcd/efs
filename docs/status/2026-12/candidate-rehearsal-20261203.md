# Candidate run rehearsal (Dec 3 2026)

**Purpose:** run the groups of [the candidate run plan](../2026-11/candidate-run-plan-20261124.md) through the driver on
current devel before the tree is frozen, to find what breaks in the harness, on the hosts or in the product. **This is
not qualification:** nothing here is evidence for a row, and no row changed state because of a result on this page, except
the one defect it found ([K240](../k/K240.md)), which was fixed and gated on its own.

**Verdict: the plan runs.** All 27 groups that were started finished through the driver, 26 of them with the driver returning 0 on their last
attempt; the one failure is a known timing bound on a slow host ([K213](../k/K213.md)). One product defect was found, a crash of
every member ([K240](../k/K240.md)); it is fixed on devel since wave 255 and the three groups it failed pass on the fixed
head. `DC` and `Hh`, which need 52 and 36 cores, ran on node9900 afterwards (the user's go). Not run: the five groups that
already passed through the driver in November.

## Identity and environment

- Source: devel `fcd8dc3f5` (first pass), devel `d926c667d` (the reruns after the K240 fix and the RDMA soak) and devel
  `be48542a0` (`Hh` and `DC`; it differs from `d926c667d` in documents only). Built
  on each host from the base archive of `6ede10a1e` plus `git diff --binary`, with
  `scripts/evidence/s2r/build.sh`; one driver attempt per group with `scripts/evidence/s2r/run_groups.sh` and its port
  watch (a copy that writes to the directory named below; nothing else changed).
- Hosts: fcstor003, fcstor006, fcstor009, fcstor012 (24 cores, Linux 5.14 el9, Python 3.9.25, `/tmp` on XFS, RDMA
  `mlx5_0`, all members of a cluster on the one host). Idle at every group start (no foreign `efsd`). The gate hosts were
  not used for these, because other workstreams start suites there without notice. `Hh` and `DC` ran on node9900 (192
  cores), idle at their start; the live client mounted on that host was not touched and was running before and after.
- No forbidden listener in any attempt (`violations 0` in every line of the port watch).

## Results

| group | transport | host | head | driver | wall | ceiling | note |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| Ha, Hb, Hc, He, Hd | tcp | fcstor003 | `fcd8dc3f5` | rc 0 each | 7 to 76 s | 600 s | never started through the driver on this devel before |
| K125 | tcp | fcstor003 | `fcd8dc3f5` | rc 0, 11 of 11 | 106 to 121 s | 600 s | once in the chain, then ten attempts in a row (readiness item 9: 1 FAIL of 2 on Nov 29) |
| PN, RH, SC, E3, RN | tcp | fcstor003 | `fcd8dc3f5` | rc 0 each | 18 to 347 s | 200 to 600 s | |
| Hi | tcp | fcstor003 | `fcd8dc3f5` | rc 0 | 65 s | 3,600 s | |
| G | tcp | fcstor003 | `fcd8dc3f5` | **rc 1** | 1,078 s | 1,800 s | 1,040 commands, FAIL 1: `tests/test_k122_same_chunk.py`, longest call 1.07 s of its 1.00 s bound ([K213](../k/K213.md)); 13 commands over their rows on this host; driver table 127 rows PASS, 1 FAIL (K122) |
| ML, K106, LF | tcp | fcstor003 | `fcd8dc3f5` | rc 0 each | 22, 1,051, 27 s | 1,300 to 2,400 s | K106: 30 of 30 |
| Hg | tcp | fcstor003 | `fcd8dc3f5` | rc 0 | 3,670 s | 4,100 s | |
| OR | rdma | fcstor006 | `fcd8dc3f5` | rc 0 | 3,827 s | 5,650 s | **first whole batch through the driver** |
| SIT | tcp | fcstor009 | `fcd8dc3f5` | rc 0 | 10,630 s | 28,800 s | **first completion anywhere** |
| SIR | rdma | fcstor012 | `fcd8dc3f5` | rc 0 | 11,584 s | 28,800 s | **first completion anywhere** |
| SK | tcp | fcstor003 | `fcd8dc3f5` | rc 0 | 14,587 s | 16,200 s | **first whole soak through the driver**; section 4 line of the instructions: `PASS NOTRUN 8 True 0` |
| Q3T | tcp | fcstor003 | `fcd8dc3f5` | rc 1 | 4,379 s | 5,700 s | gate `k13-tickets` only: all three members dead (K240) |
| Q3R | rdma | fcstor006 | `fcd8dc3f5` | rc 1 | 4,597 s | 5,700 s | gate `k13-tickets` only (K240); `d4-progress`, which failed on Nov 26, passed |
| OT | tcp | fcstor003 | `fcd8dc3f5` | rc 1 | 2,250 s | 4,800 s | `k13-tickets` repetition only (K240) |
| Q3T | tcp | fcstor009 | `d926c667d` | rc 0 | 4,496 s | 5,700 s | rerun on the fixed head |
| Q3R | rdma | fcstor006 | `d926c667d` | rc 0 | 4,614 s | 5,700 s | rerun; **first passing whole Q3R** |
| OT | tcp | fcstor012 | `d926c667d` | rc 0 | 2,212 s | 4,800 s | rerun; **first whole batch without a failure** |
| SR | rdma | fcstor006 | `d926c667d` | rc 0 | 14,583 s | 16,200 s | **first whole RDMA soak**; `PASS NOTRUN 8 True 0` |
| Hh | tcp | node9900 | `be48542a0` | rc 0 | 84 s | 3,600 s | K018 PASS in its own table (IOR hard, 4 ranks, 12,000 records) |
| DC | tcp | node9900 | `be48542a0` | rc 0 | 7,227 s | 7,500 s | 26 fuzz targets for two hours, output copied and verified; its row K002 also needs the Q cells |

`--combine` of the SIT and SIR attempts reads K022, K108, K109 and K113 PASS, the four rows that need both and that no
earlier attempt could compute.

With one group per attempt a row that also needs another group reads NOTRUN in its own table; the verdicts above are per
group.

## What it found

| # | class | what | state |
| --- | --- | --- | --- |
| 1 | product | A REPORT without a publication id killed every member with SIGSEGV; the K13 live case sends that form. In POSIX terms: after one such request every `open()`, `read()`, `write()` and `fsync()` of every mount fails until the members are restarted; nothing stored is damaged. It came in with waves 250 and 252 (Dec 2); the wave gates do not run the K13 live case. | [K240](../k/K240.md), fixed in wave 255, a mounted test for it is in every wave gate now |
| 2 | host | `G` on a 24-core host: one known timing bound fails and 13 commands run over their rows. | run `G` on a host of the gate hosts' class in the real run |
| 3 | watching | The ORCD control connection dropped twice (about every 80 minutes) during the day; runs on the hosts were not affected. | restart it and reread the logs; nothing to change in the plan |

No harness defect and no cluster defect was found.

## Against the readiness list of Nov 29

| item of [the readiness page](../2026-11/stage2-readiness-20261129.md) | now |
| --- | --- |
| 1 K031 always NOTRUN (recipe head) | already handled in the driver (`IN_HEAD` in `scripts/candidate_run.py`, with its unit cases) |
| 2 K178, K197 gate names; 3 K043 | fixed in the plan file before this rehearsal |
| 4 K183, K198 by hand (D68) | the instructions' line printed `PASS NOTRUN 8 True 0` for both soaks |
| 5 the IOR step (D48) | not run here; it is a step of its own (instructions, section 5) |
| 6 SIT and SIR never completed | both completed, about 3 h each on 24 cores |
| 7 27 groups unproven on current devel | 25 of them started and finished here; left: SANA and SANT (the sanitizer lists run in every wave gate) |
| 9 K125 can fail an attempt | 11 of 11; the group's criterion stays as it is (coordinator), a failure in the real run is a product finding |

## Still open before the real run

- Q6T, Q9T, Q6R, Q9R and K111 were not rerun on this devel (each passed through the driver on Nov 29 and 30).
- The IOR step for D48.
- The real run needs one frozen commit; [K208](../k/K208.md) and [K236](../k/K236.md) are still open and both change
  the write path.
- Wall time, measured here on 24 cores, groups in sequence: TCP about 3.8 h without soak, SI and DC, plus SK 4.1 h and
  SIT 3.0 h and, on 192 cores, DC 2.0 h; RDMA about 2.3 h (OR, Q3R) plus SR 4.1 h and SIR 3.2 h, plus the Q6 and Q9 cells
  of Nov 29 (0.8 h each).

## Limitations and retained data

- A whole-plan `--combine` was not made: the clean-up kept each attempt's result tables and logs but not the complete
  attempt directories, and the two heads cannot be combined anyway. The per-group verdicts above are from each attempt's
  own `results.md` and the chain logs.
- Kept (outside Git, shared ORCD home): `~/efs-artifacts/candidate-rehearsal-20261203/` (2.2 MB: per host the
  chain logs and each group's driver output; `attempts/` with each attempt's `results.md`, `results.tsv`, `groups.tsv`
  and logs, and the K13 gate's member logs with the SIGSEGV from both failed cells); sha256 of its `SHA256SUMS`:
  `5804d11645432247a0b14d16c6b21dc5761db667eb979e3d937dae65abc29e97` (344 files; the attempts' own `SHA256SUMS` are not
  in that list). The trees and run directories on the five hosts are deleted, and so is the 415 MB copy of the fuzz
  output: it is a rehearsal's.
