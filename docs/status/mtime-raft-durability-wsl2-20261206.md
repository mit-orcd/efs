# WSL2 append reservation and publication through Raft durability

Both mtime lanes passed in the new control and traced cycles under the original 80-write, 15-second limit. The trace ties 332 metadata log entries to successful WAL fdatasync operations and apply verdicts. It does not establish the cause of the earlier timeout.

## Source audit and validation

The v1 timeout, v2 passing pair, and this comparison used the same frozen product source, `687c6f9cc66a11311ad6650f1cb2ff0c2f1acb1d`, and the same normal EFS and libfuse ELF hashes. The archived source receipts matched across all three comparisons. Each new cycle checked all 14 running mount incarnations for the actual private libfuse 3.18.3 mapping. The comparison retained the existing TCP transport, default cache settings, four main clients, two four-worker backgrounds, original workload order and original suite, persistence and shutdown bounds.

The candidate includes canonical `e25da8d36`, its PREPARE batching, and the private K236 client at `f922c9ee2`. The read-only audit pinned canonical `113742933` before the run. The intervening canonical commits have no product source changes in src/. They add D84's private libfuse 3.18.x default and gate wiring (`ca113c4de`, `3dba45db1`, `282c6948d`, documented in `de9775ccc` and `113742933`) plus performance/design documents. The comparison already used the 3.18.3 release. None of those commits accounts for the outcome change between identical v1 and v2 binaries.

The two-worker smoke retained its first failed join. The second smoke matched six append reservations and six publications through exact term/index, verified apply verdict, and completed WAL sync. Lifecycle tests passed on both hosts. After the full run the reducer was corrected offline to handle successful forwarded replies with an omitted term. No capture was rerun. The retained raw data identifies a committed index in the forwarded reply and a unique leader-side proposal by group, index and command tag inside that RPC. The matching leader WAL record supplies the term and exact end offset. The matching apply and verdict must carry that term. A successful fdatasync on the same disk generation and covering byte offset supplies the WAL boundary. Ambiguous or absent joins are left unclaimed.

## Full-context outcomes

| Cycle | Basic A mtime | Basic B mtime | Full suite | Background passed |
| --- | --- | --- | --- | --- |
| Control | PASS 6.145 s | PASS 10.826 s | 652 PASS / 2 FAIL / 9 SKIP / 2 NOTRUN | 328 + 329 |
| Traced | PASS 10.371 s | PASS 10.485 s | 651 PASS / 2 FAIL / 10 SKIP / 2 NOTRUN | 361 + 364 |

Both cycles retain two strict pwrite(O_APPEND) failures. Peer passed 72. Persistence prepare and verify each passed 27. Identity passed 27 with 2 NOTRUN. Extended root passed 58 with 4 SKIP. Metadata groups 0 and 2 were led by nodes 1 and 2, respectively. At startup, the traced cycle had materially higher host load and I/O pressure than the control. The per-lane wall times cannot isolate recorder cost. The capture-start status put node usage near 6.4% of its 2 GiB quota. There is no measured packer stall attributable to a target request.

## Measured path

All 162 target FUSE writes paired by worker, connection and request. The observer reported zero ring drops and retained unmatched probe counts at its boundaries. The two lanes spent 1.13 and 1.25 seconds in append reservation and 2.50 and 2.78 seconds in append flush/publication. The PUT routine contributed 1.03 and 1.30 seconds within flush. Reservation gate admission itself took under half a millisecond per lane in the owner trace. The reservation owner spent 265 and 324 ms per lane up to the first proposal call, including any earlier work or waits. The corresponding publication totals were 216 and 229 ms.

| Operation | Matched owners | Exact Raft entries with apply/verdict | WAL sync covered entries | Median / max fdatasync | Median / max WAL write to sync end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reservation | 160 | 178 | 176 | 1.802 / 8.275 ms | 2.643 / 17.983 ms |
| Publication | 160 | 160 | 156 | 1.681 / 27.132 ms | 2.396 / 27.586 ms |

All joined entries were group 2. Reservation included 160 APPEND_ATOMIC and 18 APPEND_PRUNE_ATOMIC entries. Publication had one REPORT_APPEND entry per operation. The 332 covered target entries mapped to 328 distinct WAL sync rounds. Four rounds covered two target entries each. Other entries may share those rounds. For example, Basic A request 122066 published group 2, term 1, index 106067. WAL sync round 157472 took 2.377 ms, covered its logical end offset 25938825, and preceded the matching apply. Raw fsync times may be shared and are not additive with PUT, publication or request totals.

Six leader entries lack a covering sync endpoint under the strict join. Additional forwarded publication replies were not assigned entries by the reducer. The data PUT timing is client-side for this comparison. The trace does not tie individual data-store syncs to these publications. Its durability proof is for the matched metadata WAL entries, not the entire data and quorum path.

## Disposition and evidence

Disposition updated at the user's request on 2026-12-06: **not currently reproducible; investigation parked**. The latest bounded pairs passed, while the earlier failures remain recorded. Another code change may have removed the original cause, but no particular fixing commit is established; the timeout and subsequent passing comparisons here used identical product binaries. Reopen on a single recurrence of the stock 15-second timeout under supported full-context testing, or a repeatable append-latency regression under comparable pressure. Keep the older timeout, reproducer and trace gaps with the issue. C7 remains open and failing independently.

Both new cycles and both readiness fixtures closed. The systemd unit was inactive with no main PID and the scoped checks found no experiment mounts, processes, probes or trace instance. All earlier and current failures and fixtures remain on WSL2. The new local archive contains 303 files, 4,717,707 bytes, SHA-256 `982c45ef7a65867a2beec07567ac228c67b386b441b71737fda3c72b1ea91ac5`. All 240 included per-cycle manifest entries passed their individual hashes. The other 196 manifest members remain on WSL2 with the complete raw evidence under `/home/mike/efs-artifacts/efs-687c6f9-write-trace-v3-20261206`. No product change or merge was made.
