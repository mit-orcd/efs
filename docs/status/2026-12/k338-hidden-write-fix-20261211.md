# K338: a pwrite() past another mount's open append reservation, fixed (Dec 11 2026)

Purpose: [K338](../k/K338.md), blocks alpha 1.0. `pwrite()` and `fsync()` returned 0 beside another mount's open
`O_APPEND` reservation, yet a `pread()` on the same descriptor returned 0 bytes, when the 128 KiB block's metadata is in
the other Raft group than the inode's (an odd block).

**Verdict: PASS (VERIFY)** on branch `claude/keen-robinson-28231b`; not merged. Owed before closing: room in the long-test gate (the test, about 50 s, is not wired: the gate
stands at 1,746 s of 1,750 s; it runs in the ASan and TSan entries), the gate hosts' full run, and the TSan entry `k190_wave`, which reports a client race on the unfixed tree as well (below).

## Fix

`src/server/raft_host.c`, in `host_report_once`, just before `host_pub_place`: for each plain one-record unit whose lane
is in the other group than the inode, read the file's append cursor once per file (`efs_meta_apply_append_state`). With a
row open and the record's size claim past the watermark, the unit is marked `keep`, so `host_pub_place` leaves it as a
one-record pinned set. The inode group then refuses its PREPARE `BUSY` (`pub_stage.c:592`), as `publish.c:336` refuses
the same record in the inode's own group. No open row: published as before. An open row with a REPORT that carries no
publication id is refused `INVAL`, as K240 refuses other sets. A reservation opened after the read is not chased.

By reading, an appender's own record does not claim past the watermark (the watermark is the end of the last
reservation) and no second session can hold rows (`append_foreign_open`), so the appender is not pinned against itself;
the healthy-appender series below (0 failed calls) agrees.

The apply cell the plan asked for first already exists: `tests/test_k211_pin_claim.c` (a reservation taken while a pin
stands is refused `BUSY`, both orders and both append paths) passes on the merged tree.

## Results

All 8 hidden reads of the unfixed nuc series were odd blocks.

| check | devel `0629d300e` (unfixed) | fix |
|---|---|---|
| `tests/test_k338_hidden_write.py` (a reservation by `efs-mgmt raft-append`, B writes block 3) | FAIL 3 of 3 on nuc, 1 of 1 on amd: both calls return 0, `pread()` returns 0 bytes | PASS 3 of 3 alone, 36 to 38 s; 16 of 16 copies in two rounds of eight, 38.2 to 41.2 s (disturbed: see below, so an upper bound) (a first round started with no stagger lost 4 of 16 at startup: harness ports, not examined) |
| healthy appender, B writes an odd block past the size 50 times a run, 10 runs, `effects.py natural` | nuc: **8 of 500** hidden, none lost, no call failed; amd (5 runs, disturbed: see below): 12 of 250. Each hidden read returned 0 bytes; after the appender stopped, B's descriptor and a fresh mount returned B's 131,072 bytes | amd: **0 of 500**, no call failed; write+fsync median 80 to 120 ms, longest 8.2 s (unfixed on amd, disturbed: median 175 to 300 ms, so no latency comparison is claimed) |
| dead appender, cells `other`, `killb`, `same`, `alone`, `append`, 3 runs each | | odd block (`other`, `killb`): `pwrite()` `EIO` after 31.7 s, the `fsync()` after it 0, no bytes stored, `stat()` and a third mount agree; after the fence the file is intact. `same`: `EIO` 30.1 s. `alone` and `append`: as before (`stat()` `EIO` 30 s; `O_APPEND` `write()` `EIO` 30 s) |
| paused appender (`SIGSTOP` in a `write()`), cell `live`, 3 runs | hidden 10 of 10 on intel1 (readable 28 to 75 ms after the resume) | `pwrite()` `EIO` after 31.7 s, 3 of 3: refused, not hidden |
| operator fence while the odd-block `pwrite()` waits | | the fence returns only once the waiting write gives up, ~27 s later; the retried write then succeeds and reads back. The same on the unfixed build for an even block (30.4 s), so it is not new; it is K129's |
| `test_k211_pin_claim` (C), `test_pub_stage` | PASS | PASS |
| mounted: `test_k211_append_beside`, `test_k211_turn`, `test_k137_shared_append`, `test_k137_foreign_hold`, `test_k142_ordered_wait`, `test_k129_dead_appender`, `test_k129_idle_appender` | | PASS (6 to 36 s each) |
| mounted K190: `unmount_hold`, `size_past_refused` (12 modes and `dead-single`), `wave` none, prepare, decide, resolve, park, proto, lost, `dead_set` 3, `split` 5, `test_k240_report_no_id` | | PASS; `wave skew` FAIL on both trees (`the drain took 5.0 to 6.5 s` against its 4 x SLOW bound) |
| 12 unit tests that slice the REPORT path (`test_k190_cut`, `test_report_*`, `test_k165_*`, `test_k194_report_resolve`, ...), Mac | | PASS |
| `make -i test`, amd | one ignored error (a libfuse-prefix unit; I passed the prefix by hand) | the same one, nothing else |
| ASan + UBSan entries `k338_hidden_write`, `k211_turn`, `k190_wave`, `k190_split_live` | | PASS |
| TSan, the same four | | 3 PASS; `k190_wave`: 4 reports in the client (`credit_destroy` against `efs_buf_unreserve`, `bufpool.c`, a thread-exit destructor); the unfixed tree reports 2 in the same place |

**What changes for a user.** `pwrite()` past another mount's open append reservation no longer returns early with its
bytes unreadable. It waits for the reservation, as the same call on an even block always did. With a live appender it
completes when the appender's `write()` ends. With a dead or stopped one it fails `EIO` after about 30 s, as the even
block did; the fence then releases the file. The paused-appender case used to succeed 28 to 75 ms after the resume and
now fails after 30 s: the cost of the rule.

**Ordinary writes take no new path.** A temporary probe (one `fprintf` where `keep` is set; not committed) printed 12
times in the K338 case and 0 times in a single writer: streaming, extending `pwrite()`+`fsync()` alone, the same with a
second mount holding the file open, and a single `O_APPEND` writer (`scripts/evidence/k338/rate.py`, field `k338_pins`).
The cost for ordinary writes is one append-state read per file per REPORT.

**Write rate** (amd; 3 clusters per tree, base then fix alternating; per cluster: 256 MiB streamed, 200 extending
128 KiB `pwrite()`+`fsync()` alone, 200 with a second mount holding the file open, 50 `O_APPEND` `write()`+`fsync()`).
Median of the three, unfixed / fix: stream 46.9 / 43.5 MiB/s, alone 20.9 / 19.9 per s, shared 24.6 / 21.4 per s, append
3.1 / 3.4 per s. The disk moves about 25% between clusters of one tree (unfixed stream 39.1 to 54.2 MiB/s); the probe
build, the fix plus a print, gave 46.4 / 19.2 / 24.2 / 3.1 and 48.1 / 21.9 / 24.4 / 3.5. No difference beyond that
spread, and 0 pinned sets in these workloads. **Not measured:** a large multi-file REPORT (K339's shape) over files with
open reservations.

## Reproduce

Branch `claude/keen-robinson-28231b` (fix `5d65996a8`; later commits are tests and documents). Private libfuse 3.18.3
(`make libfuse LIBFUSE_VERSION=3.18.3`), then `make all tests/faults/efsd`. nuc (8 cores, libfuse `.so` sha256
`58ce5e346e6c...`) for the unfixed runs of the first two rows; amd (32 cores, kernel 7.0.0-44, libfuse sha256
`edcf077f91ca...`, copied from the K256 build) for the rest. TCP, buffered I/O, 3 members, stores in
`/data1/efs/runs/<run>`, mounts in `/data1/efs/mounts/<run>`.

```
export EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=/data1/efs/mounts/<run> EFS_EVIDENCE_PORTS=19400-19449
python3 -u scripts/evidence/k185/gate_ports.py tests/test_k338_hidden_write.py
python3 -u scripts/evidence/k185/gate_ports.py scripts/evidence/k129/effects.py --runs 10 --cells natural
python3 -u scripts/evidence/k185/gate_ports.py scripts/evidence/k129/effects.py --runs 3 --cells live,other,killb,same,alone,append
python3 -u scripts/evidence/k185/gate_ports.py scripts/evidence/k338/rate.py    # from the root of the tree under test
EFS_SAN_ONLY="k338_hidden_write k211_turn k190_wave k190_split_live" bash tests/sanitizer_check.sh asan   # and tsan
```

Expect `k338 hidden write: PASS` and 0 hidden reads in `natural`. The data on nuc and amd is deleted; this page is the
method.

**Placement and fuse.** Source and build trees were under `/tmp/efs-k338` on both hosts (before rule D114 reached
this session); stores and mounts were under `/data1/efs/runs` and `/data1/efs/mounts`. The libfuse 3.18.3 on nuc was
built with `make libfuse`; on amd it is a copy of the K256 build's 3.18.3 (FUSE-ONE allows a copy for this series).

**Disturbed runs.** The libfuse session also built and ran on amd (its run directory was created at 12:12 amd time and
written until 12:46; the load average was 10.9 over 15 minutes at 12:44, mine having ended at about 12:41). My runs
from about 12:20 on may have overlapped it: the mounted K190 cells, the ASan and TSan entries, the unfixed
healthy-appender series on amd and the two rounds of eight copies. The fixed healthy-appender and dead-appender cells
and the neighbouring K211 and K137 tests ran about 11:26 to 12:00, before its first file; the rate rows (about 12:05 to
12:20) saw a load average of 0.7 at 12:16, so they are not known to be disturbed, but I did not record the load for
each. The hidden-read counts and the pass or fail results stand; the timings of the runs named do not.

**Limits.** The unfixed series ran on nuc, the fixed ones on amd. The healthy-appender series is a rate of one shape,
not a count of every interleaving. A reservation opened after the host's read still lets a record through (the "not
chased" case); not seen in 500 runs.
