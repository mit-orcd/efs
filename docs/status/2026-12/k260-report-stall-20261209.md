# K260: the REPORT stall, design (no RDMA run)

- **Purpose:** a design for [K260](../k/K260.md) (D95, alpha 1.1): how `write()` keeps being fed while a REPORT is out. Asked for by the "fable questions" session.
- **Verdict:** design only, **no product change**. The RDMA measurement was **NOTRUN**: no libfuse >= 3.17.4 exists on the ORCD hosts and a build needs a download (meson and ninja by pip, or a git clone), which this session may not do. The by-id wait was probed on amd (functional counts, a loaded host, no RDMA, not a timing). Source: devel `6288972af`, unchanged.
- **Gate:** none. Reproduction: `scripts/evidence/k260/report-stall/probe.py TREE` (timing probes on a scratch copy), `scripts/evidence/k260/report-stall/run_amd.py GIB OUT` (3 members, one mount, needs `EFS_STORE_ROOT`) and `scripts/evidence/k260/report-stall/reduce.py OUT`. Steps: `git archive 6288972af` to a scratch dir, `python3 probe.py src`, `make efsd efs-mgmt efs-fuse` (system fuse3 3.18.2 on amd, `EFS_FUSE_PREFIX=/usr`), link `tests/faults/efsd` to `efsd`, run, reduce, delete the run directory and the scratch tree.

## What the code says (read, not measured)

- A background REPORT is kicked by `report_idle_ask` (only when no PUT window of the file is open, so rarely in a stream) or by `REPORT_LANDED_CHUNKS` (8,192 landed chunks, `report_landed_note`). The landed count lives in the file's dirty record, and every REPORT detaches that record, so in a stream it restarts at 0 with each REPORT and never reaches 8,192 (2 GiB on amd: 0 `report-landed` lines in 16,384 landed chunks). **A stream has no rolling REPORT.**
- What does publish a stream is memory pressure: `fuse_write_admit_run` starts a drain when live buffers reach 1/8 of the budget (`efs_buf_should_drain`) and, with no room, the writing thread runs `fuse_pressure_flush(ino)`, a synchronous REPORT of its own file. Records wait in "stored, not yet in a REPORT" until then (about 150 ms on RDMA, [buffer stages](k260-buffer-stages-20261208.md)). This explains why about 24 REPORTs a run carry half the records (1,300 to 1,900 each): nothing else takes them.
- The REPORT holds the file's publication slot (`pub_get_locked`, taken before the snapshot in `report_dirty_ino_run`, freed after the answer is acted on) across the snapshot, the send RPC and the release of its buffers. While it holds the slot: `write_accept_begin` (a writer or a writeback job that starts an upload) waits in `pub_get_locked`; and its records keep their buffers until the answer (about 1,585 of 2,048 chunks in the big ones), so a writer that needs room waits at the buffer gate. The lent slot of wave 328 removed the first wait and the second took its place ([lent slot](k260-lent-slot-20261208.md)).

## The wait by id (amd, functional)

One 2 GiB streaming write, 3 members over TCP, one mount, devel + probes (`probe.py`: REPORT id, sync flag, records, hold time per send; slot wait with the holder's REPORT id; buffer gate wait; pressure flush time). amd was at load 18 to 30 from other sessions, so **no timing here is a result**; the counts are. Wall 72 s, `fsync()` 3.1 s, bytes identical by SHA-256 after a remount.

| | |
|---|---|
| REPORTs / records | 442 / 16,384 (373 carried no chunk record: size only) |
| sync (the writer's own pressure drain) / background | 32 / 410 |
| largest REPORTs | 512 records (sync, from pressure) and one of 736 (the final) |
| records by REPORT size | 616 in 24 REPORTs under 64; 1,856 in 14 of 64-255; 13,912 in 31 of 256-1,023 |
| slow `write()` calls (5 ms or more) | 221, of which 146 (89% of their time) ended in a wait at the buffer gate with no large REPORT involved, 47 (11%) ended in a wait for the slot behind a REPORT: 40 async small ones, 7 sync |
| bounced background tries (`pub_try_report_locked`) | 0 |

- What the writing thread waits for: on this host mostly the buffer gate, because the upload path was the slow part (a REPORT of 512 records took 0.4 to 1.4 s here against about 36 ms on RDMA). Which worker wakes it: the thread that releases buffers after a REPORT answer or a PUT lands. The tie to one REPORT is the `holder=` id on each `slotwait` line (the REPORT that held the slot at entry) and the REPORT id/`end_us` on `rep` lines (the same clock as the `gate` lines). The join is in `reduce.py`.
- **Not tied by id on RDMA.** The Dec 8 numbers below are the RDMA evidence; this session has none of its own.
- Pressure drain REPORTs on amd stopped at 512 records. On RDMA the large ones reach 1,900 (an earlier measurement); why they differ is not measured here.

## Share of the run (from the Dec 8 RDMA measurements, not remeasured)

| build | 10 GiB write | no upload while a REPORT is out | wait at the buffer gate |
|---|---|---|---|
| 32 uploads | 17.7 s | 3.0 s (17%) | 4.5 s |
| 64 uploads (devel) | 14.2 s | 0.5 to 0.8 s (3 to 5%) | 1.2 to 1.6 s |

With 64 uploads in flight the stall this row names is **0.5 to 0.8 s of about 14.3 s**, about the spread of the series (14.04 to 14.58 s). Removing it completely could not, by itself, pass the pass rule (faster beyond the spread). The rest of the gap to the upload-bound rate is time below 64 uploads (only 5.0 to 5.5 s of the run was at the cap), which the gate wait and REPORT hold time explain in part; the split is not measured with ids.

## Options

Gain figures use the 64-upload numbers above and are bounds, not forecasts.

1. **Rolling background REPORTs (a lower landed threshold, kicked from `report_landed_note`).** Keeps stored records from piling up, so no REPORT of 1,300+ and the buffer is not 77% pinned by one. Gain: at most the 0.5 to 0.8 s stall plus part of the 1.2 to 1.6 s gate wait. Cost: the fitted REPORT cost is 3.3 ms + 0.06 ms a record, so 128-record REPORTs add about 3.3 ms x 640 = 2.1 s of slot hold (sequential per file), and each holds the slot against upload starts (`write_accept_begin`). It may trade the stall for more, smaller ones; unknown without RDMA. Safety: same REPORT code path, same atomic publication of size and mappings, same receipts and fsync wait (it waits for the in-flight REPORT, then publishes the rest); a failure leaves marks as for any background REPORT (re-marked, a later REPORT or fsync() returns the error; D94 unchanged, queued uploads finish and are published by the next one). Another mount reads the previous size and mappings until the REPORT is acted on, as today, only more often. Member down or leader change: a REPORT of fewer records has a smaller outcome-unknown set. **Smallest build:** one constant (`REPORT_LANDED_CHUNKS` 8192 to a value below the buffer high-water) plus a test. It is the one option here that changes the kick and not the slot rules.
2. **A second publication slot per file.** Two REPORTs of one file in flight break the rule that one REPORT per inode owns the snapshot (`pub_enter_locked`), the STALE replay, the size claims (K188) and the fsync wait. Large; not small; rejected for alpha 1.1.
3. **Dirty intake while a REPORT is out (the lent slot, extended to writeback jobs and pressure REPORTs).** Tried for the whole-chunk writers in wave 328: slot wait fell 1.6 to 1.8 s, gate wait rose 1.4 to 2.6 s, wall did not move, p99 rose. Buffers pinned by the REPORT make it a swap. Step 2 of that page (pressure REPORTs) is not built.
4. **Release a REPORT's buffers at send.** Not safe: a failed or unknown outcome needs the bodies to resend, and D94 and the 2+1 receipts rely on them.
5. **Larger buffer budget.** A bound; not changed to make a row pass.

## Recommendation

Stop at the design (task item 4). The named stall is at most 3 to 5% of the 64-upload write. The smallest build is option 1: one constant, a count test (records per REPORT in a fixed write, red on devel because no kick fires), mutants, then five alternated RDMA runs a side at 3 and 4 members. **What a scope decision gives up:** at most about 0.5 to 0.8 s of 14 s on the 10 GiB write (the gate and hold share beyond it is unmeasured), and the rolling REPORT's lower exposure on a member down (fewer unknown records). Needs for the build: an RDMA client build (a libfuse >= 3.17.4 prefix on a fcstor host, copied, not fetched) and member hosts (fcstor003-006, with the K261 session).

## Not checked

RDMA runs, any timing; the by-id join on RDMA; 4 KiB random, rewrite and read rows; sanitizers; `make -i test`; `make docs-check` (see the hand-over). Evidence cleanup: amd `/data1/efs/runs/k260rs-1` and `/tmp/k260rs` were removed; no raw capture is kept.
