# Readers of efsd's I/O counters (Dec 24, 2026)

**47 files: 23 may read low, 2 read exact values, 22 read no counter value.** Figures that need a note:
[K212](../k/K212.md) ("0 with it" fragment GETs), [K256](../k/K256.md) with its [page](k256-leader-cost-20261211.md) (bytes per
created file), [K264](../k/K264.md) (disk bytes per byte), and the [K347 PUT BUSY page](k347-put-busy-20261213.md) (member put error
rises). K256's "equal between builds" rests on counts that can be off by more than the small difference between the builds, and its `put` column has no bound. Reading only, nothing was rerun.

Of the 23 that may read low, several only save the output or check presence; the "totals" column says so ("no number used").

## What is held back

Since `e2c914ea20` (Nov 13) each thread of `efsd` keeps its own counts and adds them to the member's totals every 64 completions or
when it ends (`efs_iostats_add`, [iostats.c](../../../src/server/iostats.c)). `efs-mgmt io-stats` and the `iostats:` log line show the
totals, so a running member can be low by up to 63 operations per thread that has counted. A difference of two readings can be off
by that much **either way**: operations from before the first reading can be published inside the window. The log line is printed only
while a member runs (no final dump), so a log read after the stop is no more exact. Readings from builds before Nov 13 are not affected.

- `disk_write`: counted in the writer threads, which live as long as the member: 8 by default (`EFS_DEFAULT_WRITERS`, `--writers`),
  so up to 504 operations a member; members started by `tests/k33_daemons.py` get `--writers 2`, so 126.
- `get_chunk`, `put_chunk`, `disk_read`, `gc_delete`: counted in the connection threads. There is no fixed number; a mount may hold up to
  256 connections per member (`EFS_CLIENT_CONNS_PER_NODE`). A connection's thread publishes when the connection closes.

At 2+1 a fragment is 64 KiB, so one thread can hold back 3.9 MiB.

## io_stats_smoke.py is red for this reason

[io_stats_smoke.py](../../../tests/live/io_stats_smoke.py) asserts `disk_write ops == 1` on a running member; that count is pending in
a writer thread. It is known to fail there (`disk_write ops=0`) on devel and branches: [K176 page](../2026-11/k176-full-store-20261127.md),
[K363 page](k363-hash64-verify-20261213.md), [gate small items](../2026-11/gate-small-items-20261129.md). No gate list runs it (the only
other reference, `test_declaration_gate_handler.py`, reads its source). Its `put_chunk` and `disk_read` asserts run after each request's
connection has closed. Not run here.

## Files

Files from `grep -rlE "io-stats|io_stats|iostats" scripts tests --include='*.py' --include='*.sh'` at `177b41f64aed`, without
`scripts/evidence/k531/cost.py` (its owner has it).

| file | reads | counters | read when | totals against the shortfall | figure resting on it |
|---|---|---|---|---|---|
| [ac/ac_measure.py](../../../scripts/evidence/ac/ac_measure.py) | may be low | all five classes and rdma (text saved; presence asserted) | running | no number used | none: [AC page](../2026-10/ac-iostats-rdma-scan-20261028.md) quotes no count; before Nov 13 |
| [ar/ar_collision_check.sh](../../../scripts/evidence/ar/ar_collision_check.sh) | may be low | `iostats:` log line, printed | running | no number used | none; AR page, before Nov 13 |
| [ar/ar_d4_measure.sh](../../../scripts/evidence/ar/ar_d4_measure.sh) | may be low | `iostats:` log lines: put, wdisk | running | 290 MB to 1.1 GB per member | [AR page](../2026-10/ar-put-retry-rewrites-20261028.md) table: measured before Nov 13, not affected |
| [fi/fi_summarize.py](../../../scripts/evidence/fi/fi_summarize.py) | may be low | last `iostats:` line: put and wdisk ops, avg_us | running (last line printed before the stop) | ops per member unknown here | `fi_all.tsv`, [K32 attribution](../2026-11/k32-ior-easy-attribution-20261110.md): before Nov 13, not affected |
| [k176/full_wait_cost.py](../../../scripts/evidence/k176/full_wait_cost.py) | may be low | put errors (sum of 3 members) | running | thousands of refused PUTs a second; short by at most 63 per thread | [K176 page](../2026-11/k176-full-store-20261127.md) "refused fragment PUTs/s": the page already says they can trail by 63 per worker; no new note |
| [k185/read_back.py](../../../scripts/evidence/k185/read_back.py) | may be low | get_chunk ops, difference around each read | running | 6,200 to 7,200 GETs a read; error up to 63 per serving thread either way | [K185 page](../2026-11/k185-read-truncate-20261127.md) GETs columns: the page already says "rough to a few hundred"; base and fix differ by less than that; no new note |
| [k212/follow.py](../../../scripts/evidence/k212/follow.py) | may be low | get_chunk ops, difference around each read | running | tens to hundreds of GETs: inside the shortfall | none: the [K212 page](../2026-11/k212-append-read-20261130.md) quotes the client's own counters for this script |
| [k256/bytes_per_file.sh](../../../scripts/evidence/k256/bytes_per_file.sh) | may be low | put and wdisk bytes, last minus first `iostats:` line of each member, summed over three | running | `wdisk`: the devel arm is about 1,300 files, so some 3,900 fragment writes, against up to 378 held by 6 writer threads (`k33_daemons.py` passes `--writers 2`): up to about 10 %. `put`: no bound (connection threads). Devel `put` reads below `wdisk` (101 and 104 KB against 152 and 148), which the lag would explain; not checked | **[K256 page](k256-leader-cost-20261211.md) "Bytes per created file" table, and [K256](../k/K256.md) "Bytes per created file equal between builds"** — needs a note |
| [k264/client.sh](../../../scripts/evidence/k264/client.sh) | may be low | disk_read bytes, difference around each read | running | several GiB an arm; 3.9 MiB a serving thread, so a few percent with tens of threads a member | **[K264](../k/K264.md) disk/app columns (0.99, 1.00, 1.21, 1.39, 1.64)** — needs a note: the differences (0.99 against 1.39) hold, the last digit does not (0.99 is below 1) |
| [k265/client.sh](../../../scripts/evidence/k265/client.sh) | may be low | disk_read bytes, difference around each arm | running | 286 to 332 GiB an arm on the page; even 1,000 threads holding 3.9 MiB each is 3.8 GiB, about 1 % | [K265 readers page](k265-readers-20261222.md), [K265](../k/K265.md) disk bytes per byte: conclusions hold (1.03 against 1.29); no note needed |
| [k347/read_logs.py](../../../scripts/evidence/k347/read_logs.py) | may be low | put errors from `iostats:` lines, difference over about 30 s | running | rises of 0, 1, 2, 17, 7, 13: inside the shortfall | **[K347 PUT BUSY page](k347-put-busy-20261213.md)** — needs a note: the rises are approximate; its conclusion (no upload refused for 30 s, which adds hundreds) holds |
| [k347/read_s17b.py](../../../scripts/evidence/k347/read_s17b.py) | may be low | put ops and errors from `iostats:` lines | running | error counts of 1 to 13 inside the shortfall; ops in thousands | **the same page, section 5 table** — covered by the same note |
| [k521/cells.py](../../../scripts/evidence/k521/cells.py) | may be low | all classes, difference around the load (in the JSON) | running (before and after the load, mount up) | per cell; not quoted | none: the [K521 page](k521-measure-20261224.md) quotes no member count |
| [k96/k96-probe.py](../../../scripts/evidence/k96/k96-probe.py) | may be low | put_chunk and disk_write ops and bytes | members running, the writers exited | 4,608 to 18,432 PUTs, up to 63 per thread | [write-size page](../2026-11/k96-write-size-20261130.md) "Fragment PUTs": the counts are exactly 3 x 1,536, 6 x and 12 x, so none was held back; no note |
| [measurement/measure_counter_cost.py](../../../scripts/evidence/measurement/measure_counter_cost.py) | may be low | all (text saved) | running | no number used | none |
| [measurement/write_cost_profile.py](../../../scripts/evidence/measurement/write_cost_profile.py) | may be low | all (text saved) | running | no number used | none |
| [mtime-comparison/run.py](../../../scripts/evidence/mtime-comparison/run.py) | may be low | all (text saved per phase) | running | no number used | none: [results](../../../results/mtime-comparison-wsl2-20261205.md) quotes no count |
| [orcd-mini/task_k_mini_sweep.py](../../../scripts/evidence/orcd-mini/task_k_mini_sweep.py) | may be low | command output saved | running | no number used | none |
| [pump-logging/pump_logging_profile.py](../../../scripts/evidence/pump-logging/pump_logging_profile.py) | may be low | all: saved; `ops` above 0 decides whether to wait for the `iostats:` line | running | under 64 ops per thread reads as 0 and the wait is skipped | none quoted |
| [task-k/task_k_routing.py](../../../scripts/evidence/task-k/task_k_routing.py) | may be low | command output saved | running | no number used | none |
| [live/io_stats_smoke.py](../../../tests/live/io_stats_smoke.py) | may be low | put_chunk, disk_read, disk_write ops and errors, asserted exactly | running | 1 to 2 ops: wholly inside the shortfall | no figure; already red, see below |
| [test_k212_append_read.py](../../../tests/test_k212_append_read.py) | may be low | get_chunk ops, difference around each cached pass; asserts fewer than one per read() | running | 2,048 reads a pass; without the fix 16,384 GETs, which stays red unless more than 228 threads hide 63 each. A small rise can be hidden entirely | **[K212](../k/K212.md): "16,384 fragment GETs for 2,048 cached 4 KiB reads, 0 with it"** — needs a note: 0 is what was published |
| [test_pump_logging.py](../../../tests/test_pump_logging.py) | may be low | `iostats:` line present, or ops 0 | running | a member below 64 ops per thread shows ops 0 and no line: the per-member check passes without looking; "at least one member printed" still needs one | none |
| [k96/k96-mount-puts.py](../../../scripts/evidence/k96/k96-mount-puts.py) | exact | put_chunk ops, bytes, errors | members running, after the mount is unmounted: its connection threads have ended and published | exact for what the mount sent | [K96 PUTs page](../2026-11/k96-mount-puts-20261130.md), [K222](../k/K222.md): no note |
| [test_metrics.py](../../../tests/test_metrics.py) | exact | builds and runs `test_iostats_snapshot.c`: the counters in its own process | the unit flushes or joins its threads | exact | none |
| [ac/ac_campaign.sh](../../../scripts/evidence/ac/ac_campaign.sh) | reads no counter value | runs the unit; hashes `iostats.c` | - | - | - |
| [ac/ac_instrument.py](../../../scripts/evidence/ac/ac_instrument.py) | reads no counter value | patches `iostats.c` in a scratch tree | - | - | - |
| [an/an_put_probe.py](../../../scripts/evidence/an/an_put_probe.py) | reads no counter value | patches the source at the `iostats:` comment | - | - | - |
| [k205/trace_forward.py](../../../scripts/evidence/k205/trace_forward.py) | reads no counter value | patches code that calls `efs_iostats_now_us` (a clock) | - | - | - |
| [k268/dial-log-patch.py](../../../scripts/evidence/k268/dial-log-patch.py) | reads no counter value | patch text using the clock | - | - | - |
| [measurement/analyze_counter_profile.py](../../../scripts/evidence/measurement/analyze_counter_profile.py) | reads no counter value | perf symbol names | - | - | - |
| [pump-logging/k216-runs.sh](../../../scripts/evidence/pump-logging/k216-runs.sh) | reads no counter value | patches `iostats.c` in a scratch tree | - | - | - |
| [pump-logging/pump_logging_measure.py](../../../scripts/evidence/pump-logging/pump_logging_measure.py) | reads no counter value | patches the source at the `iostats:` comment | - | - | - |
| [throughput-decay/summarize_block.py](../../../scripts/evidence/throughput-decay/summarize_block.py) | reads no counter value | Linux's block-layer iostats, not efsd's | - | - | - |
| [metrics_e2e_report.py](../../../scripts/metrics_e2e_report.py) | reads no counter value | checks the manifest's mode string | - | - | - |
| [live/metrics_e2e.py](../../../tests/live/metrics_e2e.py) | reads no counter value | sets `EFS_IO_STATS=counters`; reads the metrics stream, not these counters | - | - | - |
| [test_declaration_gate_handler.py](../../../tests/test_declaration_gate_handler.py) | reads no counter value | names `io_stats_smoke.py` | - | - | - |
| [test_gc_backlog_idle.py](../../../tests/test_gc_backlog_idle.py) | reads no counter value | source assert on the clock call | - | - | - |
| [test_gc_reap_shutdown.py](../../../tests/test_gc_reap_shutdown.py) | reads no counter value | clock stub | - | - | - |
| [test_host_read_deadline.py](../../../tests/test_host_read_deadline.py) | reads no counter value | clock stub | - | - | - |
| [test_k168_hint_unit.py](../../../tests/test_k168_hint_unit.py) | reads no counter value | clock stub | - | - | - |
| [test_k176_full_store.py](../../../tests/test_k176_full_store.py) | reads no counter value | a comment: it reads the mount's log, not the members' counters | - | - | - |
| [test_k457_eio_unit.py](../../../tests/test_k457_eio_unit.py) | reads no counter value | stubs | - | - | - |
| [test_live_ticketed_put.py](../../../tests/test_live_ticketed_put.py) | reads no counter value | a comment | - | - | - |
| [test_metrics_e2e_report.py](../../../tests/test_metrics_e2e_report.py) | reads no counter value | writes the mode string into a made-up manifest | - | - | - |
| [test_reap_fairness.py](../../../tests/test_reap_fairness.py) | reads no counter value | clock stub | - | - | - |
| [test_report_stepdown.py](../../../tests/test_report_stepdown.py) | reads no counter value | filters `iostats` lines out as noise | - | - | - |
