# December 8 follow-up traces of timestamp updates and writes

**PASS for the stated joins.** On the measured clean timestamp path, proposal calls and a reference wait occupied most of the decision interval. In the separate write tests, server work occupied most of the time blocked on the matched REPORT messages. These timings cannot predict an application speedup.

This supplements the [initial latency observations](../../../results/stage3/orcd-latency-20261208.md), [K277](../../../docs/status/k/K277.md) and [K271](../../../docs/status/k/K271.md). The controls here were separate from the first incomplete sampler run. No new workload or release gate was run.

| Clean timestamp operation, 384 matched requests | p50 ms | p95 ms |
|---|---:|---:|
| Origin handler on fcstor007 | 5.444 | 7.179 |
| Executing handler on fcstor008 | 5.286 | 7.071 |
| Decision on fcstor008 | 2.684 | 3.489 |
| Two proposals inside that decision, combined | 1.910 | 2.346 |
| Reference wait inside the decision | 0.333 | 0.774 |
| Decision outside the three intervals | 0.382 | 0.796 |

Each clean request joined one decision and four prepares by transaction identity. The 20 longest decisions contained 89.871 ms in the three intervals out of 99.405 ms total. These are elapsed intervals. No comparison adds the two machines’ clocks. Dirty data with a publication still pending remains outside these measurements.

| Write test | Population | Measured observation |
|---|---|---|
| Pass 4, aligned extend | 1,024 writes and 92 matched REPORTs | All 1,024 had one successful 1 MiB callback. In the slowest 52 writes, 67 blocking attempts spent 95.94% of joined blocker time inside server processing before reply |
| Pass 6, extend | 59 batches and 1,672 members matched to slowest 52 stores | Exclusive prefix scans took 111.796 of 192.026 ms of apply, or 58.2% |
| Pass 6, rewrite | 52 batches and 812 members matched to slowest 52 stores | Exclusive prefix scans took 61.580 of 99.690 ms of apply, or 61.8% |

The last two rows break down a different test and a narrower interval. Applying their percentages to the pass 4 blocker time would be invalid.

## Reproduction

The ORCD fixture used four RDMA members on fcstor007–010 and a private FUSE client on fstor007. The historical servers were `1f28b0e28c149fcf8c2d80ca672ef11fa97e82ed`, ELF build ID `96fa654f1b152dbfb89690fd70186c3115c1a00c`. Check full protection, group 0 on fcstor007 and group 2 on fcstor008. Use grants and fresh private paths. The quota was not established in this review. Serialize the windows and detach only the private test mount afterward.

- For clean timestamps use eight workers, 384 clean files per operation and an exact peer timestamp check. Compare stock and the matching observer with collection disabled and enabled. The diagnostic ELF ID was `2e23d9367930d6a2232db1c782fce8d1660a6073`. The pass 3 driver used `K277_CLEAN_ONLY=1 bash run_v1.sh run OUT DIAG SERVER_IDS 384`. Retain complete matches on both leaders. Take the union of proposal and reference-wait intervals separately per decision.
- In pass 4 the client observer SHA-256 was `2f4c02751af49294744f9c67c413e06111d00be8c58ced58ef203187b12b7959`. Use an anonymous page-aligned 1 MiB buffer, exclusive new file, ordinary writes, final sync and close. Run `EFS_REPORT_COUNT=64 bash run-report-client.sh measure` for smoke. Only after positive joins, repeat with 1,024. Record the exact inode, position, session, epoch, publication sequence, recipient, reply and batch membership.
- In pass 6 use the `4ac2c10bf` client pair. Run the equivalent counts with `run-resolve-client.sh measure` on extend and rewrite separately, 27 s observation windows and a stock peer digest after each timed write. Join forwarded requests by actual group, proposal term, index, batch size and unique application inside the handler. Use `python3 analyze-resolve.py CLIENT_RUN SERVER_PATTERN extend`, then repeat with `rewrite`. Exclude ambiguous joins.

The retained kit lies under `2026-12-08/efs-alpha11-qualification/outputs/orcd-parallel-hotpaths-20261208` in the Codex workspace. These measured tables come from the following reductions. They were read alongside the drivers, without repeating the low-level joins.

| File | SHA-256 |
|---|---|
| attributes/pass4/findings.md | `d7c65bf0da70b5c5a8d66acc8708958af905fed1b9e0d016cea445beb59c0b32` |
| write/pass4/findings.md | `1137627454cc233e64fa75c84a0079057bdcd59be3f8fc3d95bd32026ae44795` |
| write/pass6/findings.md | `997b8e369fb556f75a95916bd61062835cdec7440532a12c804d7a2f211776e9` |
