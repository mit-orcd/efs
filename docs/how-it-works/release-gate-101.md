# The 1.0.1 release gate: scripts and parts

The gate for alpha 1.0.1 is the freeze's "The gate" section
(`docs/status/2026-12/alpha-1.0.1-freeze-20261223.md`). Each part has one script under
`scripts/evidence/gate101/`. This page names them. It does not change the gate's rules.

## How a part runs

Every part takes one commit (`COMMIT`, optional `--small` for its smallest case) and is
run from the Mac:

- `scripts/evidence/gate101/common.sh` is the shared runner. It sends the source with
  `.claude/coord-scripts/send-src.sh`, takes a host with `checkout.sh` as its first link,
  writes a run script with a timestamped run directory, and starts it in one screen
  (`gate101-<part>-<runid>`).
- Output goes to `~/orcd/scratch/efs/gate101/<C12>/<part>/<runid>/` on the host. The
  run prints `BUILD` lines (see below) and ends with one `RESULT` line in `result.txt`:
  `RESULT <part> <C12> passed|failed|NOTRUN <reason>`.
- Exit codes: 0 passed, 3 NOTRUN (the reason is in `notrun.txt`), anything else failed.
  A NOTRUN never counts as a pass.
- Holds are released from the Mac after the result is read (the tracker's
  `/api/release`). The runner does not release.
- Stores are never the `m1` or `m2` stores. A bare data slot (`/data1/NN`) takes
  `GATE_SLOT`, and each run owns a run directory under it.

Each part's file header gives its host and its minutes. Minutes come from the freeze page
and are estimates; a part with no measured time says so and uses 0.

## Build id: one head on every host

Every binary a part runs (`efsd`, `efs-fuse`, `efs-mgmt`) must carry the commit's build id
(`EFS_GIT_ID`). The run prints a `BUILD` line per binary, and a binary without the id
prints `BUILD-MISMATCH` and fails the part.

`scripts/evidence/gate101/compare-builds.sh COMMIT PART HOST...` reads those lines from
every host of a gate and stops when any host differs. It is run from the Mac after the
parts finish.

## The parts

| Part | Script | What it runs | Host (ORCD) | Minutes |
|---|---|---|---|---|
| 1 | `scripts/evidence/gate101/p1.sh` | `make test-all`, group G | node9901 | 30 (estimate) |
| 2 | `scripts/evidence/gate101/p2.sh` | AddressSanitizer list (`tests/sanitizer_check.sh asan`) | fcstor004 | 10 (estimate) |
| 3 | `scripts/evidence/gate101/p3.sh` | ThreadSanitizer list (`tests/sanitizer_check.sh tsan`) | node9900 | 15 (estimate) |
| 4 | `scripts/evidence/gate101/p4.sh` | POSIX suites, three members, TCP (`qualify.py`, Q3T) | fcstor003 | 79 (estimate) |
| 5 | `scripts/evidence/gate101/p5.sh` | POSIX suites over RDMA (Q3R) | fstor007 | 78 (estimate) |
| 6a | `scripts/evidence/gate101/p6a.sh` | SIT row `k22-leader-admission`, 3 repetitions | fcstor005 | about 2 (from the proof) |
| 6b | `scripts/evidence/gate101/p6b.sh` | SIT row `k22-snapshot-import-1gib` | fcstor004 | unmeasured |
| 6c | `scripts/evidence/gate101/p6c.sh` | frozen member cell K106, 30 runs | fcstor003 | 19 (estimate) |
| 6d | `scripts/evidence/gate101/p6d.sh` | K109 stalled-member clean unmount (live test) | fcstor005 | unmeasured |
| 6e | `scripts/evidence/gate101/p6e.sh` | killed member cell K111, two runs | fcstor004 | 28 (estimate) |
| 7 | `scripts/evidence/gate101/p7.sh` | one cell per row of the 1.0.1 list | fcstor004 | see the table below |

The rows of part 7 are in `scripts/evidence/gate101/part7-rows.tsv` (one line per row: status, where, command, red before, minutes, reason).
| 8 | `scripts/evidence/gate101/p8.sh` | the C1b session's `compat101/gate.sh 8` run from the Mac; this wrapper writes its RESULT line | fcstor006 (its holds) | — |
| 9 | `scripts/evidence/gate101/p9.sh` | the C1b session's `compat101/gate.sh 9`; waits for its hosts and Mike's word for RDMA | fcstor008–010, fcstor006 | — |
| 9 | — | owned by the C1b session | — | — |

Part 8 and part 9 belong to the C1b session. Its script runs on its own hosts; this
gate only records that the part is NOTRUN until that script is in the tree.

## Smallest-case proofs

Each script was proven on devel `09a1a81c8` with its smallest case (not the whole part):
p1 the recipe unit, p2 and p3 one sanitizer entry (k171_progress, PASS), p4 and p5 the
identity gate (p5 over RDMA), p6a one SIT repetition (rc 0 three times), p7 the K289 cell,
p8 the build step. Part 6c, 6d and 6e were not proven as separate parts.

## Part 7 rows

Part 7 runs one command per row of the 1.0.1 list. The table of commands and their red-before
evidence is in the handover; a row with no command is NOTRUN with the reason "no cell".
