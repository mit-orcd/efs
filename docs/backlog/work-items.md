# Work items — long-form text for the open W items

Companion to [the status page](../status/README.md). The status page holds the queue,
the plan and the decisions; this page holds the full text of the open
long-form items that the plan rows point at: the source evidence, the
numbered steps with their status, and the binding **Forbidden** list.
Nothing here is a queue position — the order is the status page §1a. A step
marked done here is a document claim about the date given; the gate
result directory is the evidence. Closed items (W1–W5, W7, W11, W13,
W26, W28–W35) are in [project-history.md](../archive/project-history.md)
"START-HERE closed items". `§1b <time> block` references point at the
"START-HERE handoff archive" there. Every item below opens with its
current status, remaining action, governing decision and gate; what
follows that block is the dated record. W23 is the server compaction
item; the client connection-liveness item is W49 (renamed Oct 2).

**Durability and visibility.** The normative statement is
[architecture.md §3](../how-it-works/architecture.md) (the three "Data —" bullets) and
is not repeated here — earlier copies drifted. Vocabulary used by the
items below, defined there: a buffered byte is *pending* (not yet
published, in flight, or retrying on contention), *transiently failed*
(one drain hit a transport/budget failure: that `fsync`/`flush` returns
EIO, the byte stays pending) or *stalled* (D27: sticky EIO on every
description until it lands, bytes retained). Publication happens at
`fsync`, at every `flush`, and at the D24 landed-PUT REPORTs; `release`
publishes nothing; `fsync` waits for this client's writes only.

---

#### W6 — Run IO-500 (IOR easy, IOR hard, mdtest) — CORRECTNESS DONE, perf residuals open

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** correctness DONE (Sep 20; every IO-500 phase, 0 read errors). Of the three perf residuals: (1) ior-hard-write rate is W17/D1 (span publish in the tree, Sep 30 36-rank hard-write 0.640 GiB/s, 0 errors) with W38 (fold tombstone, 1 read error Oct 1) the open residual; (2) 1 GiB open is D2, implemented (`open()` adopts the row only; see the project-state rule); (3) rmdir rate fixed Sep 27.
>
> **Remaining action:** none under this number. W38 is plan row 4 in [the status page](../status/README.md) §1a; hard-write scaling beyond that is measured by the 9×4 debug run after each roll.
>
> **Governing decision:** D1 (span publish commutes), D2 (open adopts the row), D3 (no raised REAP gate). A chunk lock stays forbidden.
>
> **Gate:** IO-500 9×4 debug: every phase finishes, 0 `-R` errors on both reads, cold `hardscan bad=0` (`results/io500/20261001-074905-rdma` has the one W38 error; `20260930-183504-rdma` is the 0-error reference).

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Correctness gate met Sep 20 2026** (commit `cc828d8`, servers
`708b350`+, TCP, 9 clients × 4 ranks): 9×4 debug
`results/io500/20260920-debug-9x4/` — **every phase finished, ior-easy-read
and ior-hard-read 0 verification errors, every unlink OK**. The path from
the Sep 18 numbers (hard-write DNF in 2 h 18 m, `-W` 4244 errors, 76108
easy-read errors, 27 undeletable files) to this is in
[../project-history.md](../archive/project-history.md) "W6"; the fixes were: client
STALE retry cost + server partial-commit on STALE (hard-write livelock);
`dcache_image_current` / `snap_seq` ordering / forwarded-cmd reply index
(read coherency, `concurrent_appends`); Raft follower dedupe + leader AE
flow control (005 catch-up); **duplicate ino on concurrent CREATE**
(`alloc_hint_or_next` — apply is the allocator); reaper `lane-sweep`
batch-full misread as error (no file >8 MiB/lane was ever reclaimed).

| phase | Sep 30 18:35Z 9×4 RDMA | Sep 20 9×4 | Sep 18 9×1 |
| --- | --- | --- | --- |
| ior-easy-write | **4.563 GiB/s** | 0.814 | 0.263 |
| ior-hard-write | **0.640 GiB/s** (52.6 s, 0 fsync fail) | 0.044 (495 s) | 0.025 (9×4: DNF) |
| ior-easy-read | 16.8 GiB/s same-mount, 0 errors | 1.80, 0 errors | 0.60 (`-R` 512 errors) |
| ior-hard-read | **1.034 GiB/s, 0 errors; cold hardscan bad=0** | 3.55, 0 errors | 1.26 (`-R` 15982 errors) |
| mdtest-easy-write | **4.632 kIOPS** | 0.050 | 0.053 |
| mdtest-hard-write | 2.612 kIOPS | — | — |
| mdtest-easy-stat | 16.478 kIOPS | — | — |

Sep 30 row: `results/io500/20260930-183504-rdma/NOTE.txt` (handoff archive, [../project-history.md](../archive/project-history.md)).
Not a list submission (stonewall 1 s). Do not quote the Sep 19 easy-read
4.0 GiB/s — it was zero-fill. Do not quote stonewall intra GiB/s.

**Open under this item (performance, not correctness):**

1. **ior-hard-write** — **spans are the data path (Sep 27).**
   NP=4, SEGS=3000, 47008 B, one file, cold remount: write
   **481.56 MiB/s** (1.12 s), read **91.35 MiB/s** (5.89 s), pattern
   12000 records bad 0. posix2 **63/63**
   (`results/posix2/20260927-190509`). Prior curve
   `results/measure/20260921-162514-ior-hard-scaling`: **372 / 33 /
   69 / 82 MiB/s at 1 / 4 / 9 / 36**, about half of REPORTs
   `EFS_ERR_STALE`. The 4-rank point moved 33 → 482. 1/9/36 were not
   remeasured: group 2's REAP_DONE tail stayed ~11–16 entries/s
   (distinct inodes) and preflight fails above 5/s. Do not raise it
   (**D3**). Do not add a chunk lock. Do not tune 47008.
   **Sep 28, NP=9 via `run.sh ior`: STALE storm, fsync EIO, D-state
   ranks — W17.** **Decision D1 (Sep 28): the span publish commutes
   (no base-gen CAS for spans; sub-range writers always publish spans;
   fold by the chain-filler or a reader). Implement as W17 step 3.**
2. **1 GiB open costs 20 s of a 22 s easy-read** — 128 sequential
   GETCHUNKS + a 64-lane stat per open. Spec §8 per-lane range fetch
   ([performance.md](../how-it-works/performance.md)) is the fix. **Decision D2 (Sep
   28): `open()` adopts the inode row only; `pull_layout_miss` is the
   one pull path, one GETCHUNKS per lane group in parallel, a metadata
   window one data window ahead of the prefetcher, size adaptive and
   internal (no knob).** Steps: (a) remove `pull_file_layout` from
   adopt for regular files; (b) make `pull_layout_miss` issue the
   window's lane-group GETCHUNKS concurrently and record the covered
   range per ino; (c) have the read prefetcher request the next
   metadata window when the data window advances; (d) keep the 64-lane
   size stat at open (size authority is not the map). Gate: 1 GiB cold
   open under 10 ms with 36 concurrent openers
   (`tests/measure/` open-cost script); easy-read not worse than
   `results/io500/20260928-150609-rdma`; `-R` errors 0 on both reads;
   posix 1 jobs=1 200/201. Forbidden: a whole-map pull anywhere;
   zero-fill on a miss; a mount option or env var for the window.
3. ~~mdtest `rmdir` ENOTEMPTY/EIO under load~~ — **FIXED Sep 21** (it was
   the parent-row lost update, not transient; §7.2 reductions). **Rate
   fixed Sep 27.** The flat 138 / 134 / 159 ops/s
   (`results/measure/20260921-161931-samedir-rate`) was one AppendEntries
   per create: a proposer that arrived while a fsync hold was open
   broadcast that single entry under the raft lock. Those proposers now
   append locally; the hold owner fsyncs the burst and marks every
   covered index durable; the pump sends one batch.
   `results/measure/20260927-211953-samedir-rate` (ROUNDS=100, storm
   PASS, parent `children=0 nlink=2`): **333 / 1385 / 1241 ops/s at
   1 / 9 / 36 procs**, `busy_n` 0 / 0 / 1. Idle mkdir median 3.1 ms.
   Do not change the backoff or the txn protocol. Do not lower
   `EFS_DIR_SPREAD_MIN`.

Harness (`tests/perf/io500/run.sh`): `SLOTS=4 NP=36 … debug` detaches
`prterun` and logs to `$IO500_DIR/last-run.log` (the ssh timeout used to
kill it); `ior-easy-write|verify <mb>` and `ior-hard-write|verify <segs>`
run IOR directly so a cold verify is possible (the io500 driver deletes
its data at the end of a run).

- **Read:** `tests/perf/io500/README.md`; the fio rule's FUSE check
  applies to every rank.
- **Gate (met):** 9×4 debug with 0 `-R` errors on both reads. For the
  three open sub-items the gate is the number in the table moving with
  the same harness and 0 errors kept.
- **Forbidden:** quoting a rank that fell back to local disk; tuning
  IOR's transfer size (47008 is the point); a chunk lock (W1); `pkill -f`
  (matches the agent). Kill hung `io500` with `pkill -9 -x io500`. **Do not remount as the
  next step:** a remount is a client teardown and the killed ranks may
  hold unpublished bytes. Follow D27's procedure in
  [decisions.md](../status/decisions.md) (decisions table): `scripts/client.sh stop` must
  complete its drain; if it refuses, the stalled recs it lists are part
  of the run's result, and a forced teardown is the explicit
  `--force-discard` only. The old pre-D27 drain behavior is historical. The current controlled
  stop implementation must refuse unresolved work; its remaining fault/RSS
  gates are in the handoff. Retain every forced-discard report with the run. (D-state `request_wait_answer`
  ignores SIGKILL until `efs-fuse` answers or dies.) Never gdb-attach an MPI rank through a timeout'd ssh
  (left a rank T-stopped, job unrecoverable).

#### W8 — 9-node POSIX suite 1 (gate: 201 rows, 0 NOTRUN, every host)

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** gate MET (Oct 1: 9-host **200/201 on all nine**, `results/posix/20261001-160049`; the one skip is `mmap_write_read` by spec). Sub-items 0–2 closed (I17 `46d54e6`, I16 op-id window `43bdf6a`, W13 background compaction); sub-item 3's many-op floor was the per-peer sender wakeup bug (Sep 20).
>
> **Remaining action:** none; this is the standing 9-host regression gate. Anything below 200/201 on any host is a regression, not noise.
>
> **Governing decision:** none open.
>
> **Gate:** `tests/run_tests.sh posix` on nine hosts: 200/201 each, 0 NOTRUN, no `[None]` rows, under the 385 s cap.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**State (Sep 21 22:15): 191–195 / 201 on every host, 0 NOTRUN, all nine
finish in ~62 s** (`results/posix/20260922-020950`). History and the
three fixes that got here are in the handoff archive ([../project-history.md](../archive/project-history.md)) (harness clock at
submit; `h->mu` contention after `read_mu`; KV WAL fsync per apply).
Earlier symptoms — nine hosts at the 385 s cap with `[None]` rows
(`results/posix/20260917-191430`), the 1.2 s / 1.03–1.08 s root mkdir,
`rmdir` ENOENT on a just-created name, `EBUSY` after the 10.4 s backoff —
are closed: whole-shard txn scans (`165e779`), stranded txn records
(`9534e53`, `3291c6d`), `read_mu` (`223da15`), peer-pool starvation
(`f10fec0`), harness (`a683def`), view (`4eb1419`), WAL hold (`84a2a55`).

What still fails, in order (details in the handoff archive, [../project-history.md](../archive/project-history.md)):
0. Half-applied cross-shard txns (I17) — **fixed `46d54e6` and gated**
   (Sep 22): freeze both leaders during `same_parent_storm`. The parent
   row stayed consistent (`nlink=5 nents=3` with three real children on
   the run that left names behind; the other run removed the parent).
   `arc_term_miss` moved. Details in the handoff archive ([../project-history.md](../archive/project-history.md)).
1. Retry of a committed non-idempotent op after a BUSY (EEXIST on a
   fresh LINK name, EIO, empty read) → I16 op-id dedup for
   LINK/UNLINK/MKDIR/RENAME. Mechanical, spec §7.9.
2. The synchronous full-L1 compaction: 2.4 s under `h->mu`+`l->mu` on
   every replica at once, costs the leader its term. **Decision.**
3. Six many-op tests at 144 concurrent jobs (mkdir p50 21 ms under
   load; apply 0.3 ms/entry of KV reads). Measure, then decide.

Run it as `bash tests/measure/w8_stall_timeline.sh` (runs the suite,
gives the raft/latency timeline) and read `raft-obs:` from the four
`efsd.log`s. Do not raise the 70 s warmup, the 15 s per-test budget,
or the 400 s suite timeout; do not point the suite at a subdirectory;
do not raise the election timeout.

- **Forbidden:** reporting `[None]` rows as failures, or as passes;
  the clock-at-submit bug coming back (a queued test cannot time out).

#### W9 — The client staging table is unbounded

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE (Sep 27: pin rules + LRU evictor, walk of 1M files levels at 233 MB RSS, `results/measure/20260927-w9-walk`). The per-tab floor residual was D18, implemented Oct 1 (`evict_cold_tabs`, `test_stage_evict`). The "Steps, once ratified" list below is **implemented; superseded as instructions**.
>
> **Remaining action:** none.
>
> **Governing decision:** D18 (evict whole cold tabs).
>
> **Gate:** the walk-RSS gate in [client-cache-design.md](../archive/landed/client-cache-design.md); `test_stage_evict`; posix 1 + 2; `leaks`.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

`g_client.export` in `efs-fuse` keeps one row per inode this client has ever
touched and one entry per chunk it has written or pulled, and evicts nothing —
so a client that walks a large namespace holds the whole tree in RAM and the
server-side memory wall reappears per client. This is step 12 part A.
The evictor and the pin rules are in the client as of Sep 27.

The plan, the pin rules that make eviction safe (a report builds its records
out of this table, so evicting a dirty row is data loss), and the gate are in
[client-cache-design.md](../archive/landed/client-cache-design.md). The Sep 23
recommendation below is in the client as of Sep 27. Posix 1 is
200/201, posix 2 is 59/63, the leak gate is clean, and a cold stat
of 1M files leveled at 233 MB RSS
(`results/measure/20260927-w9-walk`). Done.

**Recommendation (Sep 23), implemented Sep 27:** (1) The pin rules —
dirty / publishing / dirty dcache, ghost with an open fd, in-flight op pin,
live append reservation or lock — are exactly the set of rows whose absence
a report or an open fd could observe; anything narrower loses a write,
anything wider is not a bound. (2) `EFS_CLIENT_META_MB` = 256 MB default,
soft: at ~200–300 B per row plus chunk maps that is on the order of a
million rows, above any FUSE working set we have measured (IO-500 9×4,
the posix suites, `find` over the 410-name root), and a table where
everything is pinned grows and logs once rather than evicting work. Pick
a different number only if a client RSS measurement says so; the cap is
an env var, not a protocol.

Steps as planned Sep 23 — **all implemented Sep 27; superseded as instructions:**
1. Pin bookkeeping: a per-row pin count set by the dirty/publishing sets,
   `efs_open_note`/`close_note` for ghosts, and a scoped pin in every
   dual-apply window (create, rename, link, unlink). Unit test: a report
   built while eviction runs never skips a dirty row.
2. LRU by last-touch tick over unpinned rows; evict chunk maps of clean
   closed files first, then rows. Ghost reclaim at last close.
3. `statfs` from server numbers; `efs_export_fits_page_cap` becomes a
   best-effort early-out (the doc's §4).
4. Gate: `make test`; posix 1 (jobs=1 and 9-host) and posix 2 with no new
   failures; the walk-RSS gate — one client walks a multi-million-file
   tree and RSS stays near the cap where it grew linearly before; the
   valgrind leak gate (eviction is a new free path).

- **Gate:** the walk-RSS gate in that doc, plus posix 1 + 2 and `leaks`.
- **Forbidden:** evicting a row that is dirty, publishing, a ghost with an open
  fd, or pinned by an in-flight op. Bounding it by dropping records instead of
  refetching them.

#### W10 — RDMA — live on 19810 Sep 28, not faster than TCP

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE as a transport switch: 19810 and every client run RDMA (`EFS_TRANSPORT=rdma EFS_RAFT_OBS=1`) since Sep 28, suites at the standing signature, 9-client dd 2551–2810 MiB/s (Sep 28) against the TCP bar of 1478–1984 — the step-3/4 speed bar is met by document claim. The Oct 1 RDMA fixes (`getifaddrs` cache, zero-copy send W39) are in the project-state rule.
>
> **Remaining action:** none. Do not roll back to TCP unless a suite fails; do not debug RDMA on 19810 — `tests/rdma_first_inode.sh` is the private gate.
>
> **Governing decision:** none open (W39 done; zero-copy receive is deferred, plan row K).
>
> **Gate:** posix jobs=1 200/201 and 9-host 200/201 on RDMA; `tests/rdma_first_inode.sh` 5/5 on an empty private table.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

Sep 28 gate on `db2b88c4802a-dirty` (`EFS_TRANSPORT=rdma`,
`EFS_RAFT_OBS=1`). posix jobs=1 199/201 in 90.1 s
(`results/posix/20260928-033823`); 9-host 199/201 on all nine,
56.7–59.1 s, 0 fail, mmap + xattr SKIP
(`results/posix/20260928-034049`); posix2 63/63 in 76.8 s
(`results/posix2/20260928-034350`). After user xattr, jobs=1 is
**200/201** (`mmap_write_read` SKIP only,
`results/posix/20260928-043918`); 9-host was not remeasured.
9-client 8 GiB dd+fsync
**1326.6** MiB/s, walls 28.55–55.57 s, every file 8589934592
(`results/measure/20260928-033420-dd-wall`). TCP bars are posix
9-host ~13–15 s and 9-client dd 1478. The outbox fix that let
fcstor004 catch up is in this build. The speed bar in step 3
below is still open. Do not roll back to TCP unless a suite fails.

The Sep 27 live switch below was rolled back the same hour. It is
history, not the current cluster.

Private gate passed 5/5 (`tests/rdma_first_inode.sh` on fcstor007).
The live switch (`EFSD_ENV='EFS_TRANSPORT=rdma EFS_RAFT_OBS=1'`,
`roll_efsd.sh --all`, clients remounted `EFS_TRANSPORT=rdma`) did not
match TCP. 9-host posix jobs=1 was 193–196/201, skip
`mmap_write_read`, 0 not-run, duration 385 s on every host
(`results/posix/20260927-044348`). The TCP bar on this tree is
200/201 in 30.4–31.3 s. What failed that passes on TCP: the many-op
tests (`dir_deep_nesting`, `dir_deep_nesting_beyond_64`,
`names_crazy_dirs`, and on some hosts `concurrent_creates_same_dir`
and `mtime_monotonic_many_writes`) hit the 15 s cap, plus a few
EIO/EEXIST one-offs. During that run `apply_max` on fcstor003 stayed
under 1 ms. Step 5 rolled 19810 back to
`EFS_TRANSPORT=tcp EFS_RAFT_OBS=1` the same hour; clients
fcstor007–015 are TCP and a mkdir/rmdir on fcstor007 returned
immediately. Freeze, idle `md_latency`, and the dd rebaseline were
not run on RDMA. Do not debug this on the live cluster.

The private-cluster gap (100 mkdirs, fcstor007, ports 19950–19952)
was two bugs in `src/common/rdma.c`, both fixed in tree and not
rolled. The shared recv poller acked the completion-channel event
and then slept 100 ms, so a work completion already in the CQ
stalled every conn (11 of 100 mkdirs; 9-host posix then hit the
15 s cap). It now harvests again before a 1 ms backstop. Every
SEND also called `ibv_query_qp` and read a port counter, which made
a raft AppendEntries ~380 µs against ~15 µs on TCP; those reads
happen only after a send has already failed. With both fixes, one
clean run was 642 ms RDMA vs 507 ms TCP and raft RTT ~50 µs
(`~/efs-runs/rdmaprof7.log`). The Sep 28 live gate is the paragraph
above this section. 19810 is RDMA. The "same numbers as TCP or
better" speed bar is not met.

The steps below are the procedure that was followed, kept so the
gate stays findable.

The client connection-pool lifecycle fix is in tree and unit-gated
(`test_conn_fd`): a pooled conn pins its socket identity, checkout evicts on
mismatch, destroy refuses to close a recycled fd. The **live** repro was never
re-run, because it only reproduces on a freshly `mkfs`'d / effectively empty
table, and 19810 is populated. A remount there is *not* this gate.

19810's transport is RDMA as of the Sep 28 gate (the handoff archive in [../project-history.md](../archive/project-history.md)). Suites pass.
Posix and the 9-client write are still slower than TCP, so the speed
bar in step 3 is open. Every ceiling in the table above assumes the
data path can use the fabric; TCP over IPoIB will not reach it.

**Recommendation (Sep 23): do not wipe 19810 for this.** The repro needs an
*empty* table, not *the* table: `tests/rdma_first_inode.sh` stands up a
private 3-node efsd on one host (fcstor007, ports 19950–19952, storage
under `/tmp/efs-rdma-first`, `EFS_TRANSPORT=auto`) and runs the first
`mkdir`. That is the gate, and it touches nothing on 19810. The live
switch of 19810 to RDMA then needs no fresh table either — the project
state rule records that a populated table drove millions of creates over
RDMA with 0 errors; the empty-table hang was the only open defect. A wipe
buys nothing here that the private cluster does not; keep it for W11
(below), whose gate is easier on a table that grows from zero.

Steps:
1. `efs-bg.sh start w10-first 'bash tests/rdma_first_inode.sh'` with
   `EFS_RUNNER=fcstor007.ib`, ×5 (the tree must be built on 007 first:
   `efsd`, `efs-mgmt`, `efs-fuse`). Pass = every run prints
   `MKDIR_RC=0 WRITE_RC=0` and exits 0 (the first `mkdir` and a write
   inside it each have an 8 s `timeout`). Fail = any `MKDIR_RC=124`, and
   the fix is not in; stop and bring `/tmp/efs-rdma-first/fuse.log`'s
   `RDMA transport|WAIT TIMEOUT|SOCKET CLOSED` lines.
2. Switch the live cluster: `tests/roll_efsd.sh --all` with
   `EFSD_ENV="EFS_TRANSPORT=rdma EFS_RAFT_OBS=1"`, then remount the
   clients with `EFS_TRANSPORT=rdma`. Wait for `commit` flat on both
   groups (post-roll election churn is ~2–5 min).
3. Gate on RDMA, same numbers as TCP or better: posix jobs=1 (200/201),
   9-host posix (≥185/201, 0 not-run), `i17_leader_freeze.sh` ×2 with
   0 worker errors, idle `md_latency.py` within the TCP reference.
4. Re-baseline the write wall (`efs-fio-honest`: 8 GiB dd+fsync 1/4/9
   clients) and record it in the ceiling table of [performance.md](../how-it-works/performance.md). Then TCP is no longer
   the default in the deploy rule and the status page.
5. If step 3 fails on anything that passes on TCP, roll back to TCP with
   the same `roll_efsd.sh --all` and bring the failure; do not debug
   RDMA on the live cluster with the suites down.

- **Read:** the root cause and what was already disproven is in the project
  state rule — the RNR-NAK/recv-buffer hypothesis is **dead**, do not re-chase
  it.
- **Forbidden:** re-deriving the diagnosis; wiping 19810 without being asked
  (this item no longer needs it).

#### W14 — Server: snapshot install and the fragment probe are on the write path

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE by document claim: steps 1 (`7eecf1d`, `bbcbcb5`), 2 (a)–(b) (rolled Sep 29 02:35Z, `drop=0`), 3, 4 (D7 sentinel hint) and 5 landed; the remaining election triggers moved to W22 (D4/D5, done) and to the Sep 30 sender-channel fix (`85f5b31c`).
>
> **Remaining action:** none under this number.
>
> **Governing decision:** D7 (`path_hint = 0xffffffff` sentinel).
>
> **Gate:** no term change on either group during a 9-host posix or a 9×4 IOR; `access()` under 1 % of a single-client dd's server syscalls.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Status (Sep 28 evening).** Step 1 is done in `7eecf1d` (the diff is
prepared on the GC thread; the pump applies it on the ack) and
`bbcbcb5` (the pump's `host_snap_open` no longer flushes a memtable it
cannot place; a no-progress snapshot ack waits one heartbeat). The
`send_snap` and `kv_flush_locked` stacks are gone from the run-3
profiles. Step 3's reap runs at `efsd` start. Step 4 carries
`path_hint` on the next PUT and probes the other roots only on a
miss. Step 5 sizes the send-buffer pool to `EFS_WRITE_PIPELINE`.
Step 2 (the election trigger) is still open. The
L1 cap that kept fcstor004/005 from compacting is removed in
`bbcbcb5` (growable L1 list; L0 still 64).

**Source (Sep 28 2026, 13:30–13:45 EDT).** `perf record -F 499 -g` attached
to all four `efsd` on 19810 (RDMA, `2f086f5a0ef8-dirty`) while fstor007 ran
`ecopy` and then a `dd` that did not start. Reports:
`~/orcd/scratch/efs/perf/efsd-19810-fcstor00{3,4,5,6}/{flat,by_thread,callers}.txt`.
The recorded binary was replaced on disk by the roll, so user frames are
raw addresses in the reports; resolve them with
`addr2line -f -C -e /tmp/efs/efsd <addr>` on that host (the file there is the
same build). fcstor005, 265K samples:

| share | stack | what |
| --- | --- | --- |
| 16% | pump → `drain_inbox` → `on_snap_req` → `host_snap_chunk` → `efs_kv_group_import` → `efs_kv_scan` (`lsm_scan_from`), `memcmp` 12% self | a follower installing a snapshot: full local KV scan under `l->mu`, then sort + diff of every key, **on the pump thread under `h->mu`** |
| 12% | `writer_thread` → `run_job` → `server_write_fragment_with_sum_sync` → `pwrite` | fragment writes (the useful work) |
| 10.6% | `server_handle_conn` → `recv` (`copyout`) | PUT payloads over TCP |
| 10.4% | `server_handle_conn` → `server_find_fragment_root` → `access()` ×6 (`__d_lookup_rcu`, `link_path_walk`) | six path walks per PUT to find which of the six roots has the fragment |
| 8.6% | `host_gc_thread` → `host_snap_export_pass` → `vx_pop` / `msort` | a leader exporting a snapshot |
| 7.5% | `compactor_main` → `kv_compact_locked` → `cm_push` | L1 compaction |

`raft-obs` in the same window: group 0 changed term at 13:31, 13:37, 13:40,
13:43–13:44; group 2 at 13:39–13:40. Every leader change re-exports and
re-ships a snapshot. Every server holds 5–12 abandoned
`/data1/01/efs/mdraft/snap-*.kvx.tmp` files (34 MB–960 MB each, from 00:41
through 11:24 that day); nothing removes them.

**Why the `dd` did not start.** `create` is a group-0 commit that waits in
`host_wait_settled` for the pump. The pump was inside
`efs_kv_group_import` under `h->mu`, and group 0 was re-electing. The
client's 16 BUSY/NOT_PRIMARY retries back off to 800 ms each, so the
`open()` sat for over ten seconds with nothing printed.

Steps, in this order; each is its own change with its own gate:

1. **Take `efs_kv_group_import` off the pump thread.** The scan and the sort
   run on the GC thread (the export already does). Only the resulting diff
   batch is applied under `h->mu`. `on_snap_req` hands the finished `.part`
   file to that thread and answers the leader when the diff has been
   applied. Gate: `perf` on a follower during a forced InstallSnapshot
   (`tests/measure/i17_leader_freeze.sh` or a bounce of one voter) shows
   `efs_kv_scan` off the pump, and `raft-obs` `apply_max` stays under
   70 ms while the install runs.
2. **Find the election trigger and stop it.** Run
   `tests/tools/raft_log_tail.py` on fcstor004's `raft.log` for the
   13:37 and 13:43 windows. If step 1 removes the term changes under the
   same load, this is done. If not, the follower that cannot answer
   AppendEntries during an import needs the heartbeat answered from a
   thread that is not importing. Do not raise the election timeout.

   **Measured cause candidate (Sep 28 22:19 EDT, after step 1 landed in
   `bbcbcb5`).** Terms still move: group 0 9309 → 9368 and group 2
   2763 → 2789 between 00:39Z and 02:19Z with no roll in between.
   fcstor004 (`raft_id` 1; follower in group 2 whose leader is
   fcstor006 = `raft_id` 3) prints
   `raft-obs: tx->3 enq=50698 drop=72114 sent=50695 hi=2048`: the
   per-peer outbox to the group 2 leader hit `HOST_OUTBOX_MAX` (2048)
   and **dropped more frames than it sent**. `outbox_must_keep` protects
   only `SNAP_REQ` and entry-carrying `AE_REQ`; the victims are
   AppendEntries **replies**, heartbeats, and vote traffic. A leader
   whose follower's replies are dropped re-sends after the `ae_inflight`
   timeout and never sees the match advance; a follower whose heartbeats
   are dropped on the way in campaigns. `rtt_avg=239us` on that link and
   a synchronous request/reply `host_sender` bound one peer link to
   roughly 4 000 frames/s, which the leader's AE rate under 36 writers
   exceeds; the excess is dropped, not queued. `wait_timeouts=366`
   on the same node are the client-visible BUSYs (W16).

   Fixed implementation, in this order:

   **(a)–(b) are in tree and rolled 02:35Z Sep 29.** Gate result: `drop=0`
   on every `raft-obs tx->` line on all four nodes over a 9-client
   `run.sh ior` (was `drop=72114 > sent`), but terms still moved
   (group 0 +45, group 2 +105). The drops were not the trigger; the
   follower's InstallSnapshot import is — see **W22** / D5. `hi` still
   reaches 2048 on fcstor003→1 and fcstor004→2 (entry lane full → AGAIN
   to `send_ae`, no drop), which is (c)'s measurement.

   a. **Coalesce instead of drop.** An AE reply to peer P supersedes any
      older AE reply to P still queued (only the latest `match`/`term`
      matters); a heartbeat (empty `AE_REQ`) supersedes an older queued
      heartbeat to P; a vote/pre-vote message is never dropped. When the
      outbox is full, replace the superseded item in place; only if
      nothing is replaceable return `EFS_ERR_AGAIN` to the caller (as
      `send_ae` already handles for entry AEs). Gate: `drop=0` in every
      `raft-obs tx->` line over a 9-client `run.sh ior`; both groups'
      terms unchanged across the run.
   b. **Do not let one peer's backlog hide a heartbeat.** If (a) leaves
      `hi` at the cap, the sender needs the heartbeat ahead of queued
      entry AEs: dequeue heartbeats and replies before entry AEs
      (two-lane outbox), keeping entry AEs in order among themselves.
   c. **The per-link rate is a design question.** `host_sender` waits
      for `RAFT_REPLY` per frame. Letting more than the one in-flight
      batch ride a link is pipelining and is forbidden below; batching
      several reply frames into one RPC is not, but it changes the wire.
      Measure after (a)+(b): if `hi` still reaches the cap with
      `drop=0`, bring the frames/s and RTT numbers to the user.
3. **Reap dead `snap-*.kvx.tmp`.** At `efsd` start, and whenever an export
   is abandoned (`send_snap` BUSY path, leader step-down), unlink every
   `snap-<group>-*.kvx.tmp` that is not the one in progress. Gate: after
   a roll, `ls /data1/01/efs/mdraft/*.tmp` is empty on all four.
4. **Drop the six `access()` calls per PUT.** **Review after the Sep 29
   02:35Z run:** the hint as specified only helps a re-PUT of the same
   fragment; a first write has no previous PUT to carry a hint from, so
   IOR-easy and a fresh `dd` still walk all six roots (fcstor004: 1.59M
   `access()`, 192 s across six handler threads). **Step 4 (b), decided
   D7 (Sep 29):** the client sends `path_hint = 0xffffffff` when its
   dcache slot has never PUT this fragment generation (no recorded hint,
   not a STALE replay, not a retry of a failed reply); the server then
   skips `server_find_fragment_root` and creates on the writer's
   least-queue root. A fragment name is `{ci}.{fi}.{gen}`, so a first
   write of a new generation cannot collide with an existing file; the
   quota charge stays on the create path. Any re-PUT sends the recorded
   root or 0. Gate: the step-4 gate below (under 1 % on a single-client
   dd) plus `peer_shared_pwrite` / `concurrent_appends` (re-PUT paths
   still probe). Order-table row 8c. A global fd cache hung the
   9-client dd; a thread-local fd cache removed the sample and made the
   slowest client worse (both reverted, see `docs/project-history.md`
   Sep 28). Do not retry either. The PUT reply already tells the client
   which storage path took the fragment; carry that `path_index` back on
   the next PUT of the same `(ino, ci)` as a hint and probe only on a
   miss. Gate: `server_find_fragment_root` under 1% in a single-client
   8 GiB dd profile, and the 9-client dd slowest wall not worse than
   `results/measure/20260928-134637-dd-prof-r5b` (2551.5 MiB/s).
5. **`send_buf_pick` spin.** `pthread_spin_lock` inside
   `efs_rdma_send_frame` is 2.3% of the client and has a server
   counterpart. Size the send-buffer pool per QP so a pick does not
   contend, or hand each sender its own ring. Gate: the spin is gone from
   `flat.txt` on both sides.

- **Gate:** items above, plus posix 1 jobs=1 and 9-host, posix 2, and a
  1-client and 9-client 8 GiB dd with the flush in the clock, none worse
  than the Sep 28 numbers in `docs/how-it-works/performance.md`.
- **Forbidden:** raising the election timeout or `HOST_TICK_US`;
  chunking InstallSnapshot differently (W11 is done; [../project-history.md](../archive/project-history.md)); the global or
  thread-local fd cache; changing `EFS_RAFT_SNAP_CHUNK`, `HOST_PUB_BATCH_N`
  or `EFS_RAFT_AE_BYTES` (all three were measured worse on Sep 28).

#### W15 — Client: copies and busy-waits are the write CPU

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** PARTIAL. Steps 1–2 done (`bbcbcb5`); step 3 in tree for `size == chunk` only; step 4 superseded by W39 (two-SGE zero-copy send, Oct 1); step 5 (`FUSE_CAP_SPLICE_READ`) has its kernel prerequisite (`fs.pipe-max-size`, Sep 29) but no roll record names it as landed — treat as not done. The remaining FUSE write copy is **W40**, deferred until `efsd --bench` (plan row J).
>
> **Remaining action:** none until W40 is taken; then W40's own text. Do not re-profile for this item before the bench.
>
> **Governing decision:** plan row J (W40 deferred); W39 done.
>
> **Gate:** the W28 gate (8 GiB dd+fsync, remount, read) and client CPU per GiB.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Status (Sep 29).** Step 2 is done in `bbcbcb5`
(`efs_rdma_reply_ready_us` pauses at most 16 times, then the caller
blocks on the CQ fd); on the run-3 profile the vDSO is 0.87% and the
symbol is under the 0.5% floor. Step 1's fresh profile is run 2 /
run 3 (handoff archive, [../project-history.md](../archive/project-history.md)): `ll_write_buf` `memmove` 7.5%, RDMA send `memmove`
6.3% (step 3 stands), and no `memmove` caller under
`dcache_flush_slot_inner` above the 0.5% floor (the body-drop path is
taken). Run 2's client report files were overwritten by run 3 (same
`efs-mount` directory); those three numbers survive only here. The
larger client item was the reclaim walk, W18, which is in tree.
Step 3 hands a whole chunk to the dcache after one `fuse_buf_copy`
(the request buffer does not outlive the reply). Step 4 is the
same send-buffer pool as W14 step 5.

**Source.** `client.sh --perf` on fstor007 during the same `ecopy`
(`~/orcd/scratch/efs/perf/efs-mount/{flat,by_thread,callers}.txt`,
371K samples). This profile is of the binary **before** the Sep 28
dcache changes (full-chunk body drop, no snapshot copy, running
`staged_bytes`); take a fresh one first and strike whatever those already
removed.

| share | where |
| --- | --- |
| 36% | `memmove`: 15.4% in `ll_write_buf` (FUSE copy-in + dcache patch), 3.5% into the RDMA send buffer, the rest under `dcache_flush_slot_inner` (snapshot copy + `dcache_install_image` copy-back) |
| 7.5% + 5.8% | vDSO `clock_gettime` and `efs_rdma_reply_ready_us` from `efs_conn_reply_watch_us`: busy-waiting for the PUT reply |
| 7.1% | `blake3_hash_many_avx512` |
| 5.2% | `efs_export_staged_bytes` (the evictor walk; replaced by a running total Sep 28) |
| 4.6% | `xor_into` (parity) |
| 2.3% | `pthread_spin_lock` in `efs_rdma_send_frame` (`send_buf_pick`) |
| 2.2% | `__lll_lock_wait` from `dcache_put_now` |

Kernel futex + schedule under 3%: the client is not lock-bound. It is
copying and spinning. `ecopy` and `dd` on the same mount were not blocked
by each other; the `dd` was blocked on the server (W14).

**Re-profile, Sep 28 20:36–20:39 EDT (fstor007 `client.sh --perf`,
214K samples, same report dir, binary with the body-drop and
`dcache_ensure` changes).** `memmove` is still 35%. Resolved by call
address (`perf report --no-children --symbol-filter=memmove -g
caller,address` on fstor007): 14.6% under `ll_write_buf`
efs_fuse.c:2569 (the `efs_dcache_try_patch` copy bounce → dcache),
3.6% into the RDMA send buffer, and **~17% with no caller at all**.
That last share is `fuse_buf_copy` in `efs_fuse_write_buf` (libfuse
is built without frame pointers, so the chain stops at `memmove`).
Every written byte is copied kernel → libfuse buffer (`memcpy_erms`
1.6%), libfuse buffer → bounce (`fuse_buf_copy`, ~17%), bounce →
dcache (14.6%), dcache → RDMA send buffer (3.6%). Step 3's gate counts
the bounce copy too, not only the `ll_write_buf` line. `memmove` under
`dcache_flush_slot_inner` is gone (body drop landed). The vDSO share is
back at 5.7%, but from a different place: 2.5% `now_us()` in
`send_buf_pick` (inlined into `efs_rdma_send_frame`) plus 1.7%
`pthread_spin_lock` there — waiting for one of `EFS_RDMA_NSEND` = **2**
pool send buffers per QP; a third 64 KiB PUT on the same conn spins.
That is step 4 / W14 step 5, with its cause named. Two things in this
profile are not on any item and are now **W20** and **W21** (their own sections in this file):
`ll_setattr` → `efs_fuse_getattr_ino` → `fill_stat_from_inode` is 8.9%
(a stat walks every chunk of the file), and `efs_export_staged_bytes`
is 6.6% self on the evictor thread (it was not replaced by a running
total; the per-call loop over `shard_tabs` and up to 1024 passes per
wake are still there).

Steps:

1. **Re-profile on the current binary** (one client, 8 GiB `dd bs=1M
   conv=fsync`, non-zero source, `client.sh --perf`, `stop` writes the
   reports). Record the three shares above again. If `memmove` under
   `dcache_flush_slot_inner` is still above 5%, the body-drop path is not
   being taken for the sequential write; find out why before anything
   else.
2. **Replace the reply busy-wait.** `efs_conn_reply_watch_us` +
   `efs_rdma_reply_ready_us` spin on `clock_gettime`. A PUT reply is
   behind a disk write, tens of milliseconds. Spin for at most ~50 µs,
   then block on the CQ event fd (`rc->efd`) the way `efs_rdma_recv_wait`
   already does. Gate: the two symbols together under 2% on the dd
   profile; the 1-client dd wall not worse.
3. **Cut the FUSE copy-in for whole chunks.** `ll_write_buf` copies the
   libfuse buffer into the dcache. When one write covers a whole 128 KiB
   chunk, hand the libfuse buffer to the slot as the body (the body-drop
   path then sends it and frees it). Check `fuse_buf_copy` ownership in
   libfuse 3.10.2 before assuming the buffer outlives the reply. Gate:
   `ll_write_buf` `memmove` under 5%.

   **Review of the in-tree version (Sep 28 22:00, `efs_fuse_write_buf`
   "W15.3").** It copies once only when `size == cs && offset % cs == 0`,
   i.e. a write of exactly one chunk. `max_write` is
   `EFS_WRITE_PIPELINE × cs` (≥ 1 MiB), so `dd bs=1M`, IOR `-t 1m`, and
   every `cp` deliver 1 MiB writes = eight chunks, and those all fall
   through to the bounce + `efs_dcache_try_patch` path. The 22:11
   profile of this binary shows it: `fuse_buf_copy` ~19% + `ll_write_buf`
   16%. Fixed implementation: walk the write in chunk-aligned pieces.
   For every whole chunk inside `[offset, offset+size)` allocate the
   dcache-owned buffer (`efs_buf_alloc(cs)`), set `dst` to that one
   buffer and call `fuse_buf_copy(&dst, buf, FUSE_BUF_NO_SPLICE)`;
   `fuse_bufvec` keeps the source position (`buf->idx`, `buf->off`), so
   successive calls consume the request buffer in order without a
   bounce; store each with `efs_dcache_store_full_owned`. Only a partial
   head or tail chunk goes through a bounce of its own length into
   `efs_dcache_try_patch`. Keep the O_APPEND reservation and the
   `stage_unpin` exactly where they are. If a mid-write store fails,
   fall back to the old path for the rest of the request (no partial
   success visible to the caller). Gate: on a 1-client `dd bs=1M`
   profile, `memmove` under `ll_write_buf` under 2% and total `memmove`
   with no caller under 5% (that is the single remaining copy); posix
   2 `peer_shared_pwrite` / `concurrent_appends` unchanged.
4. **`send_buf_pick` spin** (superseded by W39) — same as W14 step 5, one change for both
   sides.

   **Review (22:11 profile, `NSEND = EFS_WRITE_PIPELINE` in the binary).**
   The vDSO + `pthread_spin_lock` share did not move (6.9%). The
   callers are `now_us()` and the spin at `efs_rdma_send_frame`
   lines ~1257–1301: after `post_send` the sender **waits for its own
   send CQE** (spin 200 µs, then `sched_yield` until `send_busy[idx]`
   clears). More pool buffers cannot help; each PUT fragment still costs
   the thread one HCA round trip before it can post the next. The
   comment says the wait exists so a failed first SEND after upgrade
   surfaces as EIO instead of hanging in recv. On the 22:48 single-`dd`
   profile the vDSO share was 0.8%, so the wait costs CPU mainly when
   several writers share one QP; the gate below still applies to the
   seven-`dd` shape. Fixed implementation:
   post and return; reap send CQEs where they are already reaped
   (`send_buf_pick` on the next send, and in the reply wait —
   `efs_rdma_recv_wait` / `efs_rdma_reply_ready*` call `reap_sends`
   before blocking, and a send CQE with an error status marks
   `rc->broken` and makes the pending reply wait return `EFS_ERR_NET`).
   That preserves the "failed send becomes EIO on the reply path"
   property without a synchronous wait. Keep the 5 s
   `EFS_RDMA_SEND_WAIT_US` as the reply-wait's dead-QP bound. Gate:
   vDSO + `pthread_spin_lock` under 1% on the dd profile;
   `tests/test_rdma_xprt` and `tests/rdma_first_inode.sh` pass
   (the first-SEND-after-upgrade case is the one the wait was added
   for); 9-client dd not worse than 2551.5.
5. **The last user-space copy: let the kernel fill the dcache buffer.**

   **Checked Sep 29 15:33Z on fstor007 (`~/efs-runs/rec-splice1.log`):
   cannot take effect on this cluster as configured.** libfuse
   3.10.2's `fuse_session_receive_buf_int` uses the pipe only if it
   can grow it to `se->bufsize` = `max_write` + 4 KiB; `efs_fuse_init`
   sets `max_write` to `EFS_WRITE_PIPELINE × cs` = 4 MiB, and
   `/proc/sys/fs/pipe-max-size` is 1048576, so `F_SETPIPE_SZ` fails
   for a non-root process and libfuse falls back to the buffer path
   for good (`can_grow = 0`). **Resolved 15:45Z: the user set
   `fs.pipe-max-size=8388608` on node9901, fstor007, fcstor003–015
   (`sysctl -w`, runtime only — it reverts on reboot like
   `ptrace_scope`; ask the user to re-apply, do not edit
   `/etc/sysctl.d`).** `efs_fuse_init` now sets `FUSE_CAP_SPLICE_READ`
   when libfuse offers it. Rolled 16:09Z on the servers; clients are
   not mounted, so this is not gated. The gate
   below stands; the `fuse_copy_page` share is the number to compare.
   Lowering `max_write` under 1 MiB was the other route and was not
   taken (every `dd bs=1M` write would become two requests).

   After step 3 (verified 22:48: `ll_write_buf` `memmove` gone) every
   written byte is still copied twice: kernel → libfuse request buffer
   (`fuse_copy_page`/`memcpy_erms`, ~7% + 2.5% kernel) and libfuse
   buffer → dcache (`fuse_buf_copy`, ~22% user, caller-less in perf
   because libfuse has no frame pointers). libfuse 3 can receive a
   write's payload through a pipe instead of its buffer
   (`FUSE_CAP_SPLICE_READ`; `fuse_session_receive_buf` marks the
   payload `FUSE_BUF_IS_FD`), and `fuse_buf_copy` from an fd buffer
   into a memory buffer is one `read()` from the pipe into the
   destination — the dcache buffer step 3 already allocates. Net: one
   kernel copy per byte, none in user space. Do this as its own
   change: in `efs_fuse_init` set `conn->want |= FUSE_CAP_SPLICE_READ`
   when `conn->capable` has it; keep `FUSE_BUF_NO_SPLICE` on the
   `fuse_buf_copy` calls (it only forbids `splice()` for fd→fd, which
   we never do). Verify first, on fstor007, three things libfuse
   3.10.2 decides at runtime: that a 1 MiB write is actually delivered
   as an fd buffer (libfuse copies small requests to memory; check the
   threshold in `fuse_session_receive_buf_int`), that the pipe can hold
   `max_write` + header (`F_SETPIPE_SZ` vs `/proc/sys/fs/pipe-max-size`,
   1 MiB default — if the cap is below `max_write` + 4 KiB the request
   falls back to the buffer path and nothing changes), and that the
   `write_buf` path is the only consumer (`efs_fuse_write` with a plain
   pointer must not be reachable for fd buffers). Gate: on the 1-client
   `dd bs=1M` profile, caller-less `memmove` under 3% and total
   `memmove` under 12%; `fuse_copy_page` unchanged or lower; posix 1
   jobs=1 200/201, posix 2 63/63 (`peer_shared_pwrite`, appends,
   O_DIRECT tests); 1-client dd wall not worse than 947 RDMA.

- **Gate:** posix 1 jobs=1 (200/201, `mmap_write_read` SKIP only), posix 2
  63/63, 1-client 8 GiB dd ≥ 977 MiB/s TCP / 947 RDMA (the Sep 27–28
  numbers), 9-client dd not worse than 2551.5.
- **Forbidden:** clearing `FOPEN_DIRECT_IO`; touching `entry/attr_timeout`;
  replacing blake3 (the hash is not the wall; W3); putting the
  `sched_yield` loop back in `recv_poller` or the 200 µs clock spin back
  in `efs_rdma_recv_wait`.

#### W16 — Under a write flood, a metadata read fails after 10 s and surfaces as ENOENT

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE by document claim: step 1 (RPC BUSY/NET/IO → EBUSY/EIO, never ENOENT — "the W16 mapping" that W43/W45 rely on) landed; step 2's D8 was answered (~3 ms per batch); step 3 did not arise. The Sep 23/29 hintless-NOT_PRIMARY backoff is the other half.
>
> **Remaining action:** none.
>
> **Governing decision:** D8 (answered).
>
> **Gate:** a FUSE op on an existing object never returns ENOENT because of an RPC failure: `grep 'but getattr\|inode-rpc:' fuse.log` empty across posix 1/2 and a 9×4 IOR.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Source (Sep 28 2026, ~18:30 EDT).** fstor007-mgmt mounted 19810 with
`client.sh --perf` while the 9×4 IOR was writing. Mount succeeded
(`fuse serving`, RDMA up). `df -h /tmp/efs-mount/` printed
`No such file or directory`. The fuse log has one line for it:
`inode-rpc: shard=0 type=47 exhausted 16 BUSY/STALE retries (10.3 s) -> EBUSY`.
Type 47 is `EFS_MSG_INODE_GETATTR`; shard 0 is the root's shard (even →
group 2). The mount was alive; `client.sh stop` unmounted cleanly. Same
class as the `INODE_LOOKUP` on shard 3745 that aborted IOR's `stat` in the
22:00Z run (handoff archive, [../project-history.md](../archive/project-history.md)). Not data loss, not a dead mount, not RDMA.

Two defects, one visible and one underneath:

1. **Error mapping.** `efs_client_stat_ino` and `efs_client_stat_refresh`
   (`src/client/ops.c`) return `EFS_ERR_NOT_FOUND` for *any* RPC failure;
   `ll_getattr` (`src/client/efs_fuse.c`) maps every non-ACCES failure to
   `-ENOENT`. An overloaded cluster therefore looks like a missing
   directory to `df`, `ls`, and every path walk. The comment above the
   `no-hint` retry in `rpc_send_recv_shard` already names this.
2. **The read starves.** A GETATTR is a linearizable read:
   `host_read_index` records `commit` on arrival and waits for a read
   round and `applied ≥ read_index`; `host_wait_applied` has the same
   budget. Both give up after `HOST_READ_TRIES × HOST_TICK_US` = 400 ms
   with BUSY (`obs_wait_timeouts` counts it). The client
   (`rpc_send_recv_shard`) retries 16 times with `50 ms << min(attempt,4)`
   backoff, ~10.35 s total, then returns `EFS_ERR_BUSY`. So the observed
   line means group 2 could not satisfy a read for ten seconds straight:
   either `applied` trailed `commit` by more than 400 ms the whole time
   (36 ranks publishing; REPORT/publish applies on the pump; L1 pressure
   from this same IOR is recorded in the handoff archive, [../project-history.md](../archive/project-history.md)), or group 2 was re-electing
   (a hintless NOT_PRIMARY lands in the same BUSY/STALE bucket). A fresh
   client is the victim because its first op is the root GETATTR and it
   has no cached row; the IOR ranks mostly write and read their own
   dcache.

Steps, in this order:

1. **Fix the mapping first (client, small).** Carry the RPC rc out of
   `efs_client_stat_ino` / `efs_client_stat_refresh` (return it, do not
   fold to NOT_FOUND). In `ll_getattr` and the `lookup_fill` path map
   `EFS_ERR_BUSY` and `EFS_ERR_NOT_PRIMARY` to `-EBUSY` (rmdir/unlink
   already use EBUSY for `EFS_ERR_BUSY`), `EFS_ERR_NET`/`EFS_ERR_IO` to
   `-EIO`, and only a real `EFS_INODE_RPC_NOT_FOUND` to `-ENOENT`. Grep
   every caller of both functions (there are ~10 in `efs_fuse.c`) —
   some legitimately treat "cannot read parent" as ENOENT for a *child*
   lookup; those need the same split. Gate: posix 1 jobs=1 200/201,
   posix 2 63/63, and a forced 10 s BUSY (step 2's repro) makes `stat`
   return EBUSY, never ENOENT. If the user prefers EIO over EBUSY for
   stat, that is a one-line choice; ask before choosing EIO.
2. **Reproduce and attribute, then decide which server fix applies.**
   Script under `tests/measure/` (runbook in runbooks.md): start the 9×4
   IOR (`run.sh debug`), mount a 10th client on node9901 or fstor007
   (TCP or RDMA, whichever the cluster runs), and once a second run
   `stat /tmp/efs-mount/` recording errno + wall, while sampling
   `efs-mgmt raft-status` (`commit − applied`, `leader`, `term` per
   group) and grepping the leaders' `efsd.log` for
   `raft-host: read-sleep` / `apply-sleep us=` and `raft-obs`
   `obs_wait_timeouts`. Outcome A: `commit − applied` on group 2 stays
   above what 400 ms of apply covers for the whole IOR → the read is the
   messenger and the fix is apply throughput (W14 step 1 plus the cost of
   publish/REPORT apply under load; measure `apply_max` and per-cycle
   apply count first). Outcome B: term changes line up with the BUSY
   window → it is the W14 step 2 election trigger. Outcome C: lag is
   bursty (compaction/flush stalls of ≥ 400 ms) → it is L1/L0 pressure
   (W13's follow-on, closed), not the read path. Record which; do not
   guess.
3. **Only after step 2:** if the lag is steady-state and apply throughput
   cannot close it, bring the trade-off to the user: readers currently
   wait for `applied ≥ commit-at-arrival`, which is the linearizable
   contract; a read that gives up after 400 ms and a client that gives
   up after 10 s are policy numbers the spec does not set. Do not change
   either number on your own.

**Step 2 outcome, first sample (Sep 28 22:11–22:19 EDT, no script yet).**
Seven parallel `dd bs=1M` from fstor007 into new files in one directory;
one `dd` got `open: Device or resource busy` (step 1's mapping is in
the binary, so this is the same failure that printed ENOENT before).
The fuse log for that mount holds **249** `exhausted 16 BUSY/STALE`
lines: LOOKUP 98, SETATTR 50, GETATTR 47, RENAME 31, CREATE 23. Every
`inode-rpc: retry … why=no-hint` line is a NOT_PRIMARY with no leader
hint. `raft-status`: group 0 term 9368 (was 9309 at 00:39Z), group 2
term 2789 (was 2763), both `commit == applied` when sampled;
fcstor004 `raft-obs`: `wait_timeouts=366`, `apply_max=30us`,
`apply-sleep` up to 57 ms on single entries, and the outbox
`drop=72114 > sent=50695` to the group 2 leader. **That is Outcome B:
elections, not apply lag.** The fix is W14 step 2 (a)–(c); W16 step 3's
policy question does not arise until W14 step 2 is done and this is
re-sampled with the script. Still write the script: it is the gate.

**Sep 29 02:35Z re-sample, and D8 (decided).** With W14 step 2 (a)–(b)
rolled, `drop=0` on every outbox and the terms still moved (+45 /
+105) — the trigger is the InstallSnapshot import (W22, D5). The
write-side wait now has a number: `report-split nrec=86234
pack_ms=1431 push_ms=9869 finish_ms=9227` — 337 publish batches at
~29 ms each through the one in-flight batch. **D8:** before any
read/wait policy or budget question, add `pub_batch_ms` (p50 / max
per group, the time from a batch's propose to its apply) to
`raft-obs`, run one 9-client `run.sh ior` after W22 steps 1–2 are
rolled, and bring the number: ~2–6 ms per batch means the 29 ms is
queueing behind the other eight clients' batches and the lever is
fewer, larger entries per REPORT (a wire question — ask); ~100 ms
means the `fsync` mode and D6 is the lever. Pipelining past one
in-flight batch stays forbidden. Order-table row 10.

- **Gate:** step 1's mapping gate; step 2's script committed with one
  attributed run in `results/measure/`; START-HERE §1b updated with the outcome.
- **Forbidden:** raising `HOST_READ_TRIES`, `HOST_TICK_US`, or the
  16-attempt client budget to make the symptom go away; serving a
  GETATTR from the follower's or client's local state without the read
  round (that is the linearizability I2/I10 guarantee); touching
  `entry/attr_timeout`; clearing `FOPEN_DIRECT_IO`.

#### W17 — Nine writers on one file: publish STALE storm, fsync EIO, and a FUSE request that outlives its process

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** PARTIAL. Step 1 (a FUSE request returns): D24's landed-PUT REPORTs and the record-sized REPORT wait removed the 20-minute class; the unconverging STALE loop itself is now **D27** (stalled publication: stop, retain, sticky EIO, refuse clean teardown). Step 3 (D1 span publish) is in the tree per the Sep 30 IO-500 (36-rank hard-write 0.640 GiB/s, 0 errors). Open residuals: **W38** (a fold tombstone without the span's bytes, plan row 4) and **W41** (`report_mu`, decided, plan row C). Step 2's per-chunk attribution counters are not recorded as landed.
>
> **Remaining action:** W38, then W41, in the status page order; implement D27 under 0a.
>
> **Governing decision:** D1, D24, D27, W41 (decided). **Fold actors, precisely:** a fold may be performed only by (a) the publisher whose span fills the last delta slot, inside that publish, or (b) a reader that observes a full chain, as a background PUT off the read path that never blocks the read. No other rank's `fsync`/`close` folds; no fold on a chain that is not full; a fold's observation must come from a body that holds every span it folds (W38).
>
> **Gate:** ior-hard NP=36 SEGS=3000 cold `hardscan bad=0`; `pkill -9 -x io500` mid-run leaves no D-state rank once D27 is in; D27's `stalled_publish.sh` g1–g9 including **g8 recovery at a full cap** and **g9 whole-call bound**; posix 1 200/201, posix 2 63/63.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Source (Sep 28 2026, 22:14–22:56Z, `bbcbcb5`).** ior-hard, 9 ranks,
one file (ino 1166063), 47008-byte records, `run.sh ior`. Evidence:

- fcstor004 `efsd.log`: a run of `raft-host: apply publish rc=-14
  index=… ino=1166063 ci=…` with distinct chunk indexes (512867,
  617329, 566269, 856797, …). `-14` is `EFS_ERR_STALE`: the CAS base
  the client reported is no longer the published generation because
  another rank published that chunk in between.
- Every client `fuse.log`: `inode-rpc: retry type=67 … why=recv rc=-6`
  then `inode-rpc: dual type=67 exhausted 16 BUSY/STALE retries
  (10.3 s) -> EBUSY`, several times per client. Type 67 is
  `EFS_MSG_REPORT_CHUNKS`. The BUSY is the server's
  `host_wait_applied` 400 ms budget inside `host_pub_batch_wait`
  (group 2 apply lagging under nine clients' publish batches), and the
  STALE is `host_pub_batch_wait` reporting any STALE verdict for the
  batch.
- fcstor013: `efs-fuse fsync: resource busy (efs_rc=-13) ino=1166063`
  → `efs_fuse_fsync_ino` returns `-EIO`. IOR: `WARNING: fsync(19)
  failed` ×8, `ERROR: close(20) failed`, rank 8 `MPI_ABORT`.
- After the abort, `io500` on fcstor007–010 and 012–014 sat in
  D-state `request_wait_answer` for 20+ min (SIGKILLed, still waiting
  on a FUSE reply). The reply they wait for is a `flush`/`release`/
  `fsync` whose `efs_client_report_dirty_ino(ino, sync=1)` is still in
  its loop: up to 64 STALE rounds, each a `stale_repull_replay` (GET +
  PUT of every moved chunk) plus a REPORT that can itself take the full
  16-retry 10.3 s, and up to 8 BUSY rounds on top. The loop is bounded
  in code and unbounded in practice.

This is the W1 N-1 CAS shape (36-way sub-chunk CAS on Sep 21 gave
hard-write 0.046 GiB/s) with nine whole ranks instead of sub-chunk
writers. The 4-rank shared-file IOR passed on Sep 27 (481.56 MiB/s,
`results/posix2/20260927-190509`); nine did not.

What to implement, in this order:

1. **A FUSE request returns.** `efs_client_report_dirty_ino` with
   `sync=1` must have a wall-clock bound that is shorter than what the
   kernel will wait, and the bound must cover the whole loop (STALE
   rounds × REPORT retries × BUSY retries), not one leg. When the bound
   is hit, `fsync` returns EIO with the dirty set merged back (the data
   is not lost; the next fsync retries). Measure first: add a counter
   line at loop exit (`report-loop ino= rounds= stale= busy= ms= rc=`)
   and run ior-hard NP=9 once to record the distribution. Then bring the
   number to the user — the 64-round and 16-retry budgets are policy
   the spec does not set. Gate: after `pkill -9 -x io500` mid-ior-hard,
   `pgrep -x io500` is empty within that bound on all nine clients
   and `efs-fuse` is still serving (`stat` OK).
2. **Attribute the STALE per chunk.** Log, on the server, how many
   publishes of one `(ino, ci)` lost the CAS within one fsync window
   (`raft-obs` counter `pub_stale` per group is enough), and on the
   client how many bytes each `stale_repull_replay` re-PUT versus how
   many bytes it owned. If a 47 KB record costs a 128 KiB GET + PUT +
   re-REPORT per losing rank, that ratio is the number to show the user.
   The `delta_off`/`delta_len` fields in `efs_chunk_rec` exist for a
   sub-chunk span publish; check whether the replay path fills them or
   always re-publishes the whole chunk, and record which.
3. **Decided (D1, Sep 28): make the span publish commute.** Three
   changes, in `efs_meta_apply_publish` and `dcache_flush_slot_inner`:
   - **Server:** for `delta_len > 0`, drop the `expected_gen != committed
     → STALE` check; a span attaches to whatever base is current. Keep
     the check for full-image publishes (`delta_len == 0`), which still
     require the live delta list to match exactly. When a fold replaces
     the base, write the folded spans' `candidate_gen`s into the new
     trailer (≤ `EFS_CHUNK_DELTA_MAX` entries); a span whose
     `candidate_gen` is in that list is a replay → OK, no-op. Overlap
     with a live span stays STALE (the client re-pulls that span's
     bytes only). A full chain still returns STALE to the publisher,
     who folds — that publisher, not the others.
   - **Client:** a slot whose dirty ranges cover less than the chunk
     publishes a span **even when `have_base` is set**
     (`span_of` regardless of `have_base`); the full-image path is for
     `dcache_full_overwrite` and for the fold. `stale_repull_replay`
     on an overlap STALE re-pulls and re-publishes the overlapping span,
     not the chunk.
   - **Reader:** `efs_meta_apply_get_chunk_deltas` and the client's
     base+spans overlay are unchanged; a reader that sees a full chain
     may fold as a background PUT, off the read — the second of the
     two allowed fold actors (status block); it never delays the read.
   Gate: `test_meta_apply` gains "span after fold is OK",
   "replay of folded span is no-op", "overlapping span is STALE";
   `peer_shared_pwrite` and `concurrent_appends` pass; ior-hard NP=9
   and NP=36 SEGS=3000 cold verify bad 0 with `pub_stale` per fsync
   at 0 in steady state and the write rate rising from NP=4's 481.56
   MiB/s.

- **Gate:** step 1's bound + kill test; step 2's numbers in
  `results/measure/` with the script under `tests/measure/`; step 3's
  gate; ior-hard NP=4 SEGS=3000 cold verify still 12000 records bad 0;
  posix 1 jobs=1 200/201; posix 2 63/63.
- **Forbidden:** a distributed chunk lock; splitting REPORT into
  several RPCs; widening the 16-attempt RPC budget or `HOST_READ_TRIES`;
  making `fsync` return success on a merged-back (unpublished) dirty
  set; `hard_remove`; raising `EFS_CHUNK_DELTA_MAX` to avoid the fold;
  a fold by any actor other than the two named in the status block
  (the chain-filling publisher inside its publish; a reader as a
  background PUT off the read path); a fold that blocks a read; a
  fold whose observation does not hold every span it folds (W38).

#### W18 — Client: the dcache reclaim is a table walk, and it is most of the client's CPU under a long write

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE by document claim: reclaim pops per-shard dirty lists, `dcache_init` once, `dirty ⟹ on_dirty` (`b6c1712d`, Sep 30/Oct 1); the `g_reclaim` herd fix (Oct 1) is the follow-on.
>
> **Remaining action:** none.
>
> **Governing decision:** none.
>
> **Gate:** `dcache_flush_slot_inner` self under 5 % and no `dcache_reclaim_main` scan at the top of a client profile during an 8 GiB dd.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Source (Sep 28 2026, run 3, fcstor007 `efs-fuse`, 917K samples over
~40 min).** `by_thread.txt`: `dcache_flush_slot_inner` 43.8% **self**,
`pthread_once@GLIBC` 25.0% self, `pthread_mutex_lock` 8.3% +
`unlock` 3.5%, blake3 3.3%, `memmove` 2.4%. `callers.txt`:
`dcache_reclaim_main` is 73.5% of the process. The 5-minute profile
from run 2 (36K samples) had blake3 at 27% and this function's self
time under the floor; the long capture is the one that shows the
steady state.

Why it looks like this (`src/client/write.c`):

- `DCACHE_SLOTS` is 65536 hash buckets of chained `dcache_ent`;
  `DCACHE_RECLAIM_THREADS` is 16; each wake walks
  `DCACHE_RECLAIM_SCAN` = 64 slots via a shared cursor and, in
  `dcache_flush_slot_inner`, walks each slot's whole chain under the
  shard mutex skipping clean entries (`!e->dirty || !e->data`). With
  the staging table "over EFS_CLIENT_META_MB (256 MB) with nothing
  evictable; growing" (every client logged this), the chains are long
  and mostly clean. The self time is the chain walk.
- `dcache_mu()` and `dcache_io_mu()` call
  `pthread_once(&g_dcache_once, dcache_init)` on every call; the walk
  calls them per slot. 25% of the client is that check.
- 64 shard mutexes for 65536 slots, 16 walkers plus the FUSE write
  threads (`efs_dcache_try_patch`) on the same locks: the 12% in
  lock/unlock.

What to implement:

1. **Reclaim from a dirty list, not a table scan.** When an entry
   becomes dirty (`dcache_note_dirty_bytes(+len)` call sites), put it on
   a per-shard dirty list; reclaim pops from that list. A popped entry
   that is no longer dirty is skipped in O(1). The chain walk in
   `dcache_flush_slot_inner` stays only for `have_only=1` (close/fsync
   of one inode), which can also use a per-inode index if the profile
   still shows it. Gate: `dcache_flush_slot_inner` self under 5% and
   `dcache_reclaim_main` under 15% of a 30 s-stonewall easy-write
   profile; `dirty_bytes` accounting unchanged (posix 2 63/63;
   `concurrent_appends` and `peer_shared_pwrite` pass).
2. **Initialize the dcache once.** Call `dcache_init` from client
   startup (the export mount path) and drop the `pthread_once` from
   `dcache_mu` / `dcache_io_mu`. Gate: `pthread_once` gone from
   `flat.txt`.
3. **Re-measure W15 steps 1 and 3** on the same profile: `memmove` in
   `ll_write_buf` (7.5% in run 2) and in the RDMA send (6.3%). Those
   items stand; this one goes first because it is the larger share.

- **Gate:** the two profile gates; 9-client 8 GiB dd not worse than
  2551.5 MiB/s; 1-client dd not worse than 947 RDMA; posix 1 jobs=1
  200/201, posix 2 63/63.
- **Forbidden:** changing the 2 GiB reclaim limit or the 2× inline-help
  cap to hide the walk; dropping the `have_base` guard for reclaim
  (the `concurrent_appends` NULs); clearing `FOPEN_DIRECT_IO`.

#### W19 — Server: the Raft pump copies every AppendEntries twice, and `try_commit` re-walks the log per reply

> **Current status (Oct 2 2026 05:45Z): CLOSED by measurement (P0.3).** Both group leaders profiled 20 s during the untraced 16 × 10 GiB dd (3.8 GB/s): libc `__memmove_avx_unaligned_erms` 1.59 % / 1.39 %, `try_commit` not in the top 60 (< 0.2 %); the leaders' top user-space cost is `__memcmp_avx2_movbe` 9 % of which 6.6 % is the GC frag pass's key scan (D26) (`results/measure/20261002-054132-p0-x16/perf-w19-*`). Steps 1–2 below are not taken.
>
> **Remaining action:** none.
>
> **Governing decision:** none needed (mechanical).
>
> **Gate:** the two profile shares above; both groups `commit == applied` with no term change during the measurement.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Source (Sep 28 2026, run 3, fcstor003 = group 0 leader, 1M
samples).** `flat.txt`: `memmove` 18.5%, kernel `rep_movs_alternative`
17.0%, `try_commit` 4.0% self, `__d_lookup_rcu` 2.6%. `callers.txt`:

| share | stack |
| --- | --- |
| 12.6% | `host_pump` → `efs_raft_recv`/`efs_raft_flush` → `send_ae` → `host_send` → `memmove` |
| 5.2% | same → `send_ae` → `memmove` (the arena fill) |
| 6.9% | `host_sender` → `efs_conn_send_msg` → `writev` → `tcp_sendmsg` → `copyin` |
| 10.5% | `host_pump` → `efs_raft_recv` → `try_commit` (4.0% self, `log_term` → `disk_get` → mutex) |

On fcstor004 the receiving side is `server_handle_conn` → `recv` →
`copyout` 15.4%. The peer connections are TCP for frames above the
72 KiB RDMA buffer (`conn_pick_send_chan`), which is every catch-up
AppendEntries batch.

What the code does (`src/raft/raft.c`, `src/server/raft_host.c`):

- `send_ae` mallocs an `EFS_RAFT_AE_BYTES` arena and `store->get`s each
  entry into it (copy 1, `disk_get`). `host_send` encodes the message
  into a stack buffer or a heap buffer (copy 2) and, when the stack
  buffer sufficed, `malloc`+`memcpy`s it again (copy 3) before queueing
  it for `host_sender`, which `writev`s it (kernel copy 4). All but the
  last run on the pump thread, under whatever the pump holds.
- `try_commit` runs on every AE reply and walks `n = last_i` down to
  `commit_index`, calling `log_term` (a `disk_get` under the store
  mutex) for each `n`, until it finds a quorum. When a follower is
  behind, `last_i − commit_index` is large and the walk repeats per
  reply.

What to implement:

1. **One user-space copy per AppendEntries.** Encode the wire frame
   directly into the buffer `host_sender` will write: `send_ae` asks
   `host_send` (or a new `net->alloc`) for a frame buffer sized from
   the entries' `clen`, fills header + entries in place, and hands
   ownership to the outbox. Drop the arena and the stack-then-heap
   re-copy. Gate: `memmove` under `host_send` + `send_ae` under 3% of
   the leader's profile during a 9-client write; `test_raft` OK.
2. **`try_commit` from the reply's match index.** The only index whose
   match changed is the replying peer's; a commit can only advance to
   an `n` in `(commit_index, match_index[from]]` whose term is current.
   Start the walk at `min(last_i, match_index[from])` and stop at the
   first quorum; cache the term of the highest entry so the common case
   is one `log_term`. Gate: `try_commit` self under 0.5%; `test_raft`
   commit/term tests OK; no change in `commit_index` sequence on a
   replayed unit log.
3. **Measure, do not change, the transport choice.** Record how many
   AE frames per second exceed 72 KiB and their size distribution
   (`raft-obs` line). `EFS_RAFT_AE_BYTES` and the RDMA buffer size are
   not to be tuned here; if the numbers say the peer path should ride
   RDMA with a different framing, that is a design question for the
   user.

- **Gate:** the two profile gates; both groups commit==applied and no
  term change during a 9-client 8 GiB dd; posix 1 9-host not worse
  than `results/posix/20260928-034049`.
- **Forbidden:** changing `EFS_RAFT_AE_BYTES`, `EFS_RAFT_AE_MAX`,
  `HOST_PUB_BATCH_N`, `HOST_TICK_US`, or the heartbeat/election
  timeouts; taking `h->mu` in `host_sender`; pipelining more than the
  one in-flight batch per behind peer.

#### W20 — Client: `stat` is O(chunks) — `st_blocks` walks every chunk of the file under two locks

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** steps 1–2 DONE (Sep 29, `present_chunks`/`present_extra`, `ll_setattr` reads `size` from the row). The residual — `st_blocks` is 0 for files this client did not write — is **D17, decided Oct 2** (per-lane present-chunk count in the lane stamp), plan row E.
>
> **D17 closure (Oct 7):** the actual ecrawl false-positive gate passes on NUC direct and buffered private four-node TCP fixtures: dense files zero false positives, true sparse files two, errors zero. Cold non-writing-client dense, partial-tail, truncated, empty and sparse allocation counts pass. See [the acceptance ledger](../status/2026-10/allocation-gc-fold-gates-20261007.md). The under-1-ms idle stat performance claim is separate and is not established by these allocation correctness tests.
>
> **Historical remaining action (superseded for D17):** implementation landed; the ecrawl false-positive gate remained owed. D17 landed Oct 4 (dev cluster): lane stamps carry a present-chunk count, getattr sums it into the row image, the client takes the max with its local table; `du` on a non-writing client = size/512 (16 unit suites + posix2 two-client PASS; the ecrawl false-positive check is owed to 19810, which is down).
>
> **Governing decision:** D17.
>
> **Gate:** `stat` of a 16 GiB file under 1 ms idle; after D17, `du` of a file written by another client ≈ size/512.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Status (Sep 29, in tree, not measured).** `efs_inode_mem` keeps
`present_chunks` (table inserts and removals) and `present_extra`
(a dirty dcache slot that is not in the table). `st_blocks` reads
that sum and probes only a partial tail. `ll_setattr` reads `size`
from the row.

**Source (Sep 28 2026, 20:36–20:39 EDT, fstor007 `client.sh --perf`,
214K samples, `~/orcd/scratch/efs/perf/efs-mount/callers.txt`).**
`ll_setattr` 8.9% of the process, all of it
`efs_fuse_getattr_ino` → `fill_stat_from_inode` → `inode_allocated_bytes`
(`src/client/efs_fuse.c`). Inside that: `efs_dcache_has` 3.7% self,
`pthread_mutex_lock`/`unlock` 2.5%, `__lll_lock_wait` 2.0% (the futex
sleeps under `fill_stat_from_inode` are 1.4% of the kernel time; the
flush path holds `idx_mu` and the dcache shard mutexes).

Why: `inode_allocated_bytes` computes `st_blocks` as "present chunks,
not holes" by looping `ci = 0 .. size/128 KiB` and, per chunk, taking
`efs_client_lock_dir` + `idx_mu` for `efs_export_get_chunk`, then the
dcache shard mutex for `efs_dcache_has`. A 16 GiB IOR file is 131072
chunks, so one `stat` is 262144 lock/unlock pairs and hash probes, and
`ll_setattr` calls `efs_fuse_getattr_ino` **twice** (before, for
`old_size`; after, for the reply). `ls -l`, `du`, `cp -p`/`ecopy`
(utimes + chmod after each file), IOR's `stat`, and every `getattr`
the kernel issues with `attr_timeout=0` pay this per file. It was ~0%
when added (project-history: small files) and is now a scaling bug by
the §1 rule: `stat` cost grows with file size.

What to implement:

1. **Make `st_blocks` O(1).** Keep a per-inode "present bytes" (or
   present-chunk count) in the staged inode row, maintained where chunks
   are inserted/removed in the client table (`efs_export_*chunk*` add /
   remove / truncate) and where the dcache admits a dirty chunk that is
   not yet in the table (`dcache_note_dirty_bytes` call sites already
   count bytes per entry). `inode_allocated_bytes` reads that counter.
   Holes stay holes: a chunk that is neither in the table nor dirty in
   the dcache is not counted, same as today.
2. **`ll_setattr` asks for `old_size` from the row, not a full
   `getattr`.** Only `FUSE_SET_ATTR_SIZE` needs the old size, and it
   needs `size`, not `st_blocks`.
3. **Gate:** a `stat` of a 16 GiB file on an idle mount under 1 ms
   (measure with `tests/measure/md_latency.py`'s stat row on a large
   file, add that row); `ll_setattr`/`fill_stat_from_inode` under 0.5%
   in the W15 re-profile; `st_blocks` unchanged for the posix suite
   (`size_and_mtime`, sparse and truncate tests) — posix 1 jobs=1
   200/201, posix 2 63/63.

- **Forbidden:** reporting `st_blocks` from `size` alone (sparse files
  and truncate stubs must still show holes); touching
  `entry/attr_timeout`; caching a stale `st_blocks` across a peer's
  REPORT (the counter is updated when the table adopts chunks, not
  time-based).

#### W21 — Client: the staging evictor recomputes the table size up to 1024 times per second and evicts nothing

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE by document claim: steps 1–2 rolled Sep 29; the Sep 30 targeted-evict fix; D18 (cold-tab eviction) Oct 1.
>
> **Remaining action:** none.
>
> **Governing decision:** D18.
>
> **Gate:** two consecutive `du` runs with 0 syscalls over 10 ms in a client strace; `test_stage_evict`.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Status (Sep 29 16:09Z, steps 1 and 2 rolled with the servers,
not measured; clients are not mounted).** Step 1: a wake that evicts nothing while over the cap
sets a 1 s idle deadline that `stage_evict_kick` honours; an unpin
clears it. Step 2: `efs_export_staged_bytes` returns the root's
`staged_total`, a running sum of every table's `staged_est`;
`staged_refresh` re-derives one table's estimate wherever a capacity
or arena changes (slab and name arenas via `staged_slab_add`, the
slab directory, chunk array growth and shrink, the ino/name/chunk/icnt
index rebuilds, the child index and vectors, `compact_one_tab`, tab
attach and free). `test_stage_evict` checks the total across a
compaction. Step 3 stays behind a measurement. The earlier in-tree
state, for the record: one `efs_export_staged_bytes` per wake, a
wake walks at most four oldest bands, a fully pinned band advances a
cursor for the next wake instead of looping 1024 times.

**Re-review on the 22:48–22:55 profile (single `dd bs=1M`, 260K
samples).** `efs_export_staged_bytes` **7.4% self** and
`stage_evict_main` **5.4% self** (the inlined LRU scan in
`evict_pass`) — 12.8% of the client, more than before. The per-wake
cap works; the wake *rate* is the problem. `efs_client_stage_evict_kick`
is called from the staging paths on every write and is gated only on
`g_stage_bytes_seen > cap`. Once the table is over the cap with every
entry pinned (the "growing" state every writer reaches), that gate is
permanently true, so each 1 MiB write kicks the evictor, which wakes,
walks up to 4096 `shard_tabs` in `efs_export_staged_bytes`, scans the
LRU array up to four times, evicts nothing, goes back to
`pthread_cond_timedwait`, and is kicked again by the next write. The
1 s timer never gets to run because the kicks arrive faster.

Fixed implementation (replaces steps 1–2 above):

1. **A kick must not wake a scan that cannot evict.** Keep a
   `g_evict_idle_until` (monotonic) set to now + 1 s whenever a wake
   ends with `bytes > cap && evicted_total == 0`; `stage_evict_kick`
   returns without signalling while now < that deadline. Clear the
   deadline (set 0) where an entry becomes evictable — the unpin paths
   (`efs_client_stage_unpin`, last close, dcache clean-and-unpinned
   transitions) — so a real opportunity wakes the evictor at once.
   Gate: with one writer over cap, the evictor wakes at most once per
   second (count wakes in `EFS_STAGE_DBG` output).
2. **`efs_export_staged_bytes` in O(1).** Maintain one cross-tab
   running total in the root export, updated by `staged_slab_add` and
   the child/name-arena accounting where each tab's counters change
   (they already update per-tab totals); the shard-tab loop goes.
   `efs_fuse.c:5047` (the mount log line) reads the same total.
   Gate: `efs_export_staged_bytes` under 0.2% on any profile.
3. **The LRU scan is the remaining cost per real wake** (5.4% here
   because of the wake rate; with step 1 it is 1 scan/s). If it still
   shows above 0.5% after step 1, keep the LRU in tick order (a
   min-heap or a circular array indexed by tick) so "the 256 oldest
   above a cursor" is a slice, not a pass over `g_lru_mask + 1` slots.
   Do not do this before measuring after step 1.
4. **Gate:** as below, plus `stage_evict_main` self + children under
   0.5% on a 1-client `dd bs=1M` profile with the table over cap.

**Source (same profile as W20).** `efs_export_staged_bytes` 6.6%
**self**, caller `stage_evict_main` (`src/client/stage_evict.c`).
`stage_evict_main` itself 2.4%. W15's table said this was "replaced by a
running total Sep 28"; it was not. `export_staged_bytes_one` reads
running totals for one tab, but `efs_export_staged_bytes` still loops
`s = 1 .. shard_tab_cap` over `shard_tabs` (up to 4096) per call, and
`evict_pass` calls it once per pass.

Why the call count: when `bytes > cap` and the SCAN_BATCH (256) oldest
LRU entries are all pinned, `evict_pass` returns `evicted=0,
band_full=1`; `stage_evict_main` sets `min_tick = band_max` and loops,
up to 1024 rounds per wake, each round recomputing staged bytes and
scanning the **whole** LRU array (`for i in 0..g_lru_mask`) to find the
next 256 candidates. Every client logged "staging table over
EFS_CLIENT_META_MB (256 MB) with nothing evictable; growing" during the
IOR, so this is the steady state under a write flood: O(rounds × (tabs
+ LRU)) per second, no eviction, on a core the writers wanted.

What to implement:

1. **One `staged_bytes` per wake.** Compute it once in
   `stage_evict_main` before the round loop and adjust by what each
   round actually freed (`evict_pass` knows the bytes it dropped), or
   keep a true running total across tabs (`staged_slab_add` already
   exists per tab; add the cross-tab sum there). Gate:
   `efs_export_staged_bytes` under 0.5% in the W15 re-profile.
2. **Stop the pinned-band loop from rescanning the LRU.** Walk the LRU
   once per wake in tick order (or keep it ordered) so advancing past a
   pinned band is a cursor move, not a fresh O(N) scan. If the whole
   table is pinned, log the "growing" line once (already done) and
   sleep until the next kick or 1 s — do not spend 1024 rounds proving
   it. Gate: `stage_evict_main` + children under 1% while a client is
   over cap with all entries pinned (the IOR steady state).
3. **Gate:** W9's RSS result still holds (cold stat of 1M files levels
   near 233 MB, `results/measure/20260927-w9-walk`); posix 1 jobs=1
   200/201; posix 2 63/63.

- **Forbidden:** raising `EFS_CLIENT_META_MB` to hide it; evicting
  pinned (dirty or open) inodes; changing the 1 s wake period to
  something longer so the walk is merely rarer.

#### W49 — Client: five liveness syscalls per connection checkout, plus an `fstat` per send (was "W23"; renamed Oct 2 — W23 is the server compaction item)

> **Current status (Oct 2 2026 05:47Z): CLOSED by measurement (P0.4).** `strace -c -f -p efs-fuse` 10 s during an ecopy of 18 705 files: 534 894 syscalls, fstat 0, getsockopt 156, recvfrom 78 (all EAGAIN) = 0.04 % < 1 % (`results/measure/20261002-054132-p0-x16/w49-strace-c.txt`). Steps 1–2 below are not taken.
>
> **Remaining action:** none.
>
> **Governing decision:** none needed (mechanical).
>
> **Gate:** the syscall counts above; posix 1 jobs=1 200/201.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Source (Sep 29 2026 00:18–00:22 EDT, `client.sh --perf --strace` on
fstor007, `~/orcd/scratch/efs/perf/efs-mount/strace-summary.txt`,
230 s window, `ecopy --verify` + one `dd`).** Syscall counts:
`fstat` 1 171 561, `getsockopt` 1 172 007 (586 035 `SO_ERROR`,
585 972 `TCP_INFO`), `recvfrom` 598 781 (all `MSG_PEEK`), `poll`
1 121 932, `read` 1 195 618 (297K on the FUSE fd, the rest eventfds and
sockets), `write` 583 579 (`recv_poller` eventfd wakes). In the
untraced 22:11 profile the same path was `__fstat64` 1.2% +
`__getsockopt` 1.2% + `efs_client_conn_get` 0.6%; under ptrace it is
`efs_client_conn_get` 5% and `raft_voter_conn` 8%.

Why: `efs_client_conn_get` (`src/client/node_cache.c`) calls
`conn_fd_is_dead` on **every** checkout: `efs_conn_fd_matches` (an
`fstat`), `getsockopt(TCP_INFO)`, `poll(0)`, `recv(MSG_PEEK)`,
`getsockopt(SO_ERROR)`. Then `efs_conn_send_msg_parts`
(`src/common/protocol.c`) does `efs_conn_fd_matches` again before the
RDMA send. Six syscalls per checkout, three checkouts per chunk PUT,
one per metadata RPC — ~586K checkouts in this window, ~15K
syscalls/s. The probe exists for a real reason (the comment: a pooled
fd in CLOSE-WAIT after a peer FIN looked like a live checkout and every
PUT then failed; IPoIB CLOSE-WAIT sometimes reports no POLLIN/HUP), and
`fd_matches` exists because a recycled fd number once sent into a dead
QP. Neither reason needs a probe per checkout.

What to implement:

1. **Pool generation instead of `fstat`.** The pool is the only closer
   of pool fds. Give each slot a `gen` that `efs_client_conn_drop` /
   destroy bumps, store it in `struct efs_conn` at checkout, and make
   `efs_conn_fd_matches` compare integers. Keep the `fstat` form only
   for conns not owned by the pool (server side, tests) behind the
   existing `fd_id_ok` flag. Gate: `fstat` count in an
   `EFS_STRACE_EXPR='trace=fstat'` summary under 1% of the PUT count.
2. **Probe once per idle period.** Record `last_ok_ms` on a conn at
   every successful send/recv. In `efs_client_conn_get`, run
   `conn_fd_is_dead` only when `now - last_ok_ms > 1000` (the CLOSE-WAIT
   case is a conn that sat idle while the peer went away; a conn that
   completed an RPC a few milliseconds ago is not in CLOSE-WAIT). A
   checkout that skipped the probe and then fails in send/recv already
   drops the conn and marks the node (`efs_client_conn_drop`,
   `note_fail`); that path stays. Gate: `getsockopt` + `recvfrom(MSG_PEEK)`
   under 1% of the PUT count on the same summary; the Sep 20 CLOSE-WAIT
   repro (bounce one `efsd` while a client is idle for 30 s, then write)
   still recovers without an EIO.
3. **Gate:** posix 1 jobs=1 200/201, posix 2 63/63, 9-client dd not
   worse than 2551.5; `efs_client_conn_get` + `__fstat64` +
   `__getsockopt` together under 0.5% of an untraced dd profile.

- **Forbidden:** removing the dead-conn detection (the probe's reasons
  are real); probing on a timer thread (it would need the pool lock the
  hot path uses); changing `EFS_NODE_DOWN_FAILS` / `EFS_NODE_DOWN_MS`.

#### W24 — Client: `open(O_TRUNC)` of a large existing file did not return; SETATTR is the most-exhausted RPC

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** SUPERSEDED by W43 / D25 (plan rows 1, 3, A): the truncate path's silent NOMEM was the idle-cluster half of this symptom; W43 b made it an honest EIO, D25 (decided) makes it complete. The BUSY→EBUSY mapping is W16's.
>
> **Remaining action:** none under this number; D25 under W43.
>
> **Governing decision:** D25.
>
> **Gate:** `tests/stress/truncate_big.sh` exit 0 with gates t1–t9 (retained prefix, zero tail after re-extension, no stale beyond the fence, sweep vs new-epoch writes, restart mid-sweep, apply bound, **durable truncation history across repeated shrink/extend/partial-rewrite**, history bound, boundary rewrites); a loaded `open(O_TRUNC)` of a 10 GiB file returns within the SETATTR budget.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Source (same window).** `dd.trace.txt`:
`openat(AT_FDCWD, "/tmp/efs-mount/001/dat08", O_WRONLY|O_CREAT|O_TRUNC, 0666) = ?`
followed by `+++ killed by SIGKILL +++` — the create-with-truncate of
the 1.7 GB file the previous `dd` had left never returned before the
user killed it. The fuse log's `exhausted 16 BUSY/STALE` count by type
went from 50 → **136** for SETATTR (type 63) between 22:19 and 00:27,
the largest of any type (RENAME 106, LOOKUP 98, GETATTR 47, CREATE
37). `clock_nanosleep`: 564 sleeps of 0.8 s in 230 s — the tail of
the BUSY backoff — plus `report-loop … busy=1 ms=8435..24182 rc=-13`
lines.

Why an `open` can outlive every budget in the tree:

- Kernel `open(O_TRUNC)` on an existing inode becomes FUSE `setattr(size)`
  → `efs_fuse_truncate_ino` (`src/client/efs_fuse.c`) →
  `efs_dcache_flush_ino` (flush every dirty chunk of the ino; each PUT
  waits on the writer pool), then `efs_client_truncate`
  (`src/client/ops.c`) → `efs_client_report_dirty_ino` (a REPORT loop
  — `report-loop … ms=24182` is one of those), then the SETATTR RPC,
  then `ll_setattr`'s getattr. Three to four RPC chains in sequence.
- Each chain is 16 attempts, but an attempt is bounded by the socket
  `EFS_IO_TIMEOUT_MS` = **30 s**, not by the 400 ms server read
  deadline: when the server holds the RPC (a REPORT was measured
  holding 20.5 s in W22's source; `host_truncate` in `raft_host.c`
  does a `host_read_index`, then proposes a LANE_FENCE per cross-group
  lane, then the truncate entry, each a commit wait), one chain can be
  minutes. The 10.3 s figure in the log line is the sum of the sleeps,
  not the wall.
- With W16 step 1 the final answer is EBUSY; the caller still waits
  through all of it first. The seven D-state `io500` processes in W17
  are the same shape seen from the other end.

What to implement:

1. **Measure one truncate, idle and loaded.** `truncate -s 0` of a
   2 GiB file on an idle cluster and under a 9-client write, with
   `strace -f -tt -T` on the fuse daemon filtered to that worker, and
   the `inode-rpc: slow-recv` / `report-loop` lines. Record per-RPC wall
   (`REPORT`, `SETATTR`, `GETATTR`) and the server-side
   `raft-host: setattr … rc=` pair. This says whether the time is the
   REPORT loop, the SETATTR's commit chain, or the retry sleeps.
   `results/measure/<stamp>-truncate-wall/`.
2. **Bound the whole operation, not each RPC.** `efs_fuse_truncate_ino`
   gets one deadline (the same 8 s W17 step 1 gave `fsync`, measured
   from entry); `efs_dcache_flush_ino`, `efs_client_report_dirty_ino`,
   and the SETATTR RPC each receive the remaining budget and return
   `EFS_ERR_BUSY` when it is gone. `fuse_stat_errno` maps that to EBUSY
   (already). Do not retry a SETATTR whose reply was lost: the server's
   op-id window (I16) answers the replay. Gate: under a 9-client write,
   `truncate -s 0` of a 2 GiB file returns (EBUSY allowed) within 10 s;
   idle it completes in under 1 s; posix 1 `truncate*` and
   `peer_o_trunc_visible` unchanged.
3. **`host_truncate` should not need a read round for the size path.**
   The `host_read_index` at the top is what pays the 400 ms BUSY under
   election churn before the proposal even starts; the proposal itself
   is the linearization point. Check whether the pre-read is only
   fetching `row` for lane splitting; if so, read the row from the
   local KV without a read round and let the truncate entry's apply
   re-validate (it already CASes the tail). This is a server change; if
   the pre-read is load-bearing for a fence ordering, stop and say so.

- **Gate:** step 1's measurement committed; step 2's bounds; posix 1
  jobs=1 200/201 (the truncate tests), posix 2 63/63,
  `posix_persist` shrink/remount cases once they exist.
- **Forbidden:** lowering `EFS_IO_TIMEOUT_MS` to make the chain shorter
  (a slow server reply is not a dead peer); returning success for a
  truncate whose SETATTR did not commit; touching the 16-attempt budget
  (W16 forbids it).

#### W25 — `futimens` fails with EINVAL on any file with a lane in the other Raft group; atime loses its nanoseconds; `ftruncate` says EAGAIN where `stat` says EBUSY

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE by document claim: `futimens` on multi-lane files no longer EINVALs and `atime_nsec`/`ctime_nsec` ride the staged row (Sep 30 ecopy review); the mtime-lost-at-close case was fixed Sep 30 (utimens flushes pending writeback first); BUSY mapping is W16's.
>
> **Remaining action:** none.
>
> **Governing decision:** none open.
>
> **Gate:** `ecopy --verify` on a multi-lane tree: 0 `futimens: Invalid argument`, 0 atime mismatches; `mtime_repro.py` rows print the set time.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Source (Sep 29 2026 00:1x EDT, `ecopy --verify /data1/erbmi1/knouse/
→ /tmp/efs-mount/knouse/` and the `software/` copy, operator's
terminal).** Three error strings, thousands of times:

- `<path>: futimens: Invalid argument` — only on large files (R and boost
  tarballs, cuDNN `.a`/`.so`, a MATLAB tar).
- `ecopy: verification metadata mismatch: <path> (atime)` — only on small
  files (conda-meta `.json`, headers).
- `ftruncate: Resource temporarily unavailable` — during the same window
  in which the fuse log's SETATTR `exhausted` count went 50 → 136.

**Confirmed from `ecopy.strace.txt` (00:35 EDT, `strace -f`, 585
threads, 255 931 lines, the `software/` copy, ended by Ctrl-C).**
Non-ENOENT failures: `utimensat` EINVAL **40** (516 succeeded),
`ftruncate` EAGAIN **19** (43 succeeded), `fallocate` EOPNOTSUPP 62,
`copy_file_range` EXDEV 423; `pwrite64` 29 905 and `pread64` 4 635 with
**no short or failed call**, no `close` errors, no `fsync` at all
(ecopy does not call it). Every EINVAL `utimensat` is on an fd that had
just had `fallocate` → `ftruncate` to tens or hundreds of MB (e.g. fd 74:
`ftruncate(74, 104082560)` then `utimensat(74, …) = EINVAL`); every
successful `utimensat` is on a file that went through the small-file
`copy_file_range` fallback. That is the lane split below, seen from
userspace. **Consequence:** after `futimens: Invalid argument` and after
`ftruncate: Resource temporarily unavailable`, ecopy `close`s and
**`unlinkat`s the `.ecopy.tmp.*` file** (56 unlinks in the trace): each
of those files was *not copied*. On this tree that is every file larger
than a few MB. The `ftruncate` that failed for `fd 47`
(923 946 888 bytes) was issued at line 6 123 and returned at line
137 107 of the trace — it blocked for most of the run before failing
(W24's chain; no `-tt` in this trace, so no wall figure). The 303
`verification metadata mismatch` lines are all `(atime)` and all on
files whose `utimensat` succeeded, i.e. item 2. `fallocate`
EOPNOTSUPP and `copy_file_range` EXDEV are the kernel's answers for a
FUSE mount without those ops and a cross-device copy; ecopy falls back
correctly and they cost one syscall each — not defects, noted so nobody
chases them. **`posix_fallocate` returning `EINVAL` is the same gap,
seen through glibc (Oct 1).** `efs_ll_ops` has no `fallocate`; libfuse
replies `ENOSYS` and the kernel turns that into `EOPNOTSUPP` for the
`fallocate` syscall. glibc's `posix_fallocate` does not return that: on
`EOPNOTSUPP` it writes zeros itself, and it does **not** emulate
`EINVAL`. On an `O_DIRECT` fd the fallback `pwrite` is not 4 KiB-aligned,
so it returns `EINVAL` (`fuse_odirect_unaligned` does the same for an
application `O_DIRECT` write). A normal fd's `posix_fallocate(0, 4096)`
succeeds only because of that zero-fill — `opt_fallocate` PASS is not
the filesystem reserving blocks. There is no preallocation. A tool that
treats the `EINVAL` as fatal writes nothing. **Implement the handler:
W26.**

Each is a code path, read from the tree, not from a profile:

1. **EINVAL on `futimens` = cross-group lanes.** `host_utimens`
   (`src/server/raft_host.c` ~9100): when the mask has MTIME it walks
   `row.active_lanes` and, for every lane whose shard is in the other
   Raft group, sets `rc = EFS_ERR_INVAL` with the comment
   `/* cross-group lane fence later */`. Lane shards straddle both
   groups (every odd lane of an inode is in the other group, project
   state), so any file that has written into two or more lanes — any
   file past the first few chunks — cannot have its mtime set.
   `efs_rc_to_errno` turns that into EINVAL. Small files (one lane, or
   all lanes in the row's group) work, which is exactly the split in the
   ecopy output. `host_truncate` already handles the same case (it
   proposes a LANE_FENCE per cross-group lane, then the entry);
   `host_utimens` was left as a stub.
2. **atime mismatch = seconds only.** `efs_fuse_utimens_ino`
   (`src/client/efs_fuse.c` 3228) keeps `tv[0].tv_sec` and drops
   `tv[0].tv_nsec`; `efs_client_set_atime` / `efs_client_utimens_both`
   carry `atime` as seconds; `host_utimens` stores
   `u.atime = atime * 1000000000`. mtime keeps its nanoseconds
   (`msec`, `nsec`), atime does not. ecopy compares full timespecs, so
   every file whose `futimens` *succeeded* then fails the atime check.
   Reads do not touch atime anywhere in the tree, so this is the whole
   cause.
3. **`ftruncate` EAGAIN = the SETATTR BUSY budget (W24), mapped
   differently.** `efs_fuse_truncate_ino` returns
   `efs_rc_to_errno(EFS_ERR_BUSY)` = **EAGAIN**; W16 step 1's
   `fuse_stat_errno` maps the same BUSY to **EBUSY** for
   getattr/lookup/create. Two errnos for one condition; ecopy treats
   EAGAIN as a failure and moves on. The cause is W24/W22; the mapping
   is this item.

What to implement:

1. **`host_utimens` fences cross-group lanes the way `host_truncate`
   does** (propose the LANE_FENCE entries on the other group first, then
   the UTIMENS entry; the same helper). If the fence is unnecessary for
   a pure mtime set — the fence exists so an in-flight REPORT on another
   lane cannot re-stamp "now" over the set time — then the UTIMENS entry
   needs the `mtime_gen` bump the apply already checks, per lane group;
   decide by reading `efs_meta_apply` UTIMENS/REPORT ordering, and say
   which. Gate: `futimens` on a 2 GiB file returns 0 and `stat` shows
   the set mtime; posix 1 `utimens*` and posix 2 `peer_utimens_visible`
   unchanged; `cp -p` / `ecopy` of a 1 GiB file reports no `futimens`
   error.
2. **Carry `atime_nsec` end to end**: `efs_fuse_utimens_ino` →
   `efs_client_set_atime` / `_utimens_both` → `efs_msg_inode_setattr`
   (add the field; wire change, bump nothing else) → `host_utimens`
   `u.atime = atime*1e9 + atime_nsec` → `efs_meta_setattr` → row. Gate:
   `touch -a -d '@1500000000.123456789'` then `stat` shows
   `.123456789`; ecopy's atime check passes on the small-file tree.
3. **One mapping for BUSY.** `efs_rc_to_errno` returns `-EBUSY` for
   `EFS_ERR_BUSY` (keep EAGAIN for `EFS_ERR_AGAIN` only), so truncate,
   utimens, chmod, and the stat path agree. Gate: posix 1 jobs=1
   200/201; grep the suite for tests that assert EAGAIN on BUSY (there
   should be none; if one exists, that test is wrong about the
   contract, not this change).

- **Gate:** the three above plus posix 1 9-host not worse than the
  last run.
- **Forbidden:** setting mtime without fencing or bumping `mtime_gen`
  (a later REPORT would restore "now" — the exact bug
  `setattr_rpc_dual_apply`'s comment describes); rounding atime on the
  server to hide step 2; mapping BUSY to EIO.

#### W12 — Repo hygiene

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** STANDING RULE, not a queue item. Pruned to the rule Oct 1.
>
> **Remaining action:** apply it whenever a run directory is cited or stops being cited.
>
> **Governing decision:** none.
>
> **Gate:** `results/` contains only directories a live document cites.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

`results/` holds only runs that a live document cites (this page, the
rules, `docs/`, `tests/`; `project-history.md` and `design-history.md` are
archives and do not count). Commit a run directory when it is cited as a
gate; otherwise delete it. Pruned to that rule on Oct 1 2026; `git log --
results/` keeps the rest.

Run `python3 docs/gen-architecture-full.py` (or `make docs-check`) after any doc edit: it regenerates
`architecture-full.md` **and** `architecture.html` from the markdown sources
and validates links plus every `I1..I25` reference. Never edit either
generated file. `make test` must be fully green — there is no
accepted-failure list.

---

**Idea checked Oct 1 2026 — synchronous encryption. Not a decision. Do not implement.**

The user asked how transport and at-rest encryption could work, and whether a key created with the cluster would let only the Linux user who mounts with that key see the contents. Conclusions, for a later design pass:

- Nothing encrypts today. `EFS_MSG_HELLO` checks the build id. Any host that can reach 19810 is a peer. Modes are enforced in the FUSE process; the client tells the server its uid (`docs/backlog/product-gaps.md`).
- One key, created at `raft-mkfs` and shown once. The cluster stores a verifier, not the key. A mount proves it knows the key. The key file is mode `0600` and the mount is not `allow_other`, so other uids on that machine see nothing at the mount point. Root on that machine can still read the key (ptrace is open here). Any other host that has the key can mount. Every holder of the key sees every byte it encrypts. Per-user secrecy is a different key per user.
- Fragments, on the client, after parity. Split the chunk, XOR the parity, then encrypt each of the three fragments with its own IV stored beside the fragment. `PUT` and the disk see only ciphertext. A read decrypts, then XORs if it must rebuild one fragment. XOR of ciphertext does not reconstruct, so encryption sits outside the parity. The object name stays a hash of the plaintext, so two clients still agree on one object; the IV is not part of that name. The server stores opaque fragments and does not need the key to hold them.
- Metadata is the open choice. Names and directory updates are applied by the servers. Without the key they cannot apply encrypted names, so either the namespace stays plaintext on disk (a pulled NVMe reveals names, not file bytes) or `efsd` is unlocked with the key at start and the KV and Raft log are encrypted on the way to disk. The key must not live in the Raft log, or the disk contains the key that decrypts the disk. A server that was not unlocked cannot serve.
- Transport is the same idea on the frame: encrypt before send, decrypt before the handler, on the RDMA path and on the TCP side channel large frames already use. A traffic key derived from the cluster key at connect. Ciphertext fragments on the wire still show sizes and which object was touched; the frame hides names and the access pattern.
- "Synchronous" means the `pwrite` and the wire only ever see ciphertext. There is no later encryption pass.

**Decisions only the user can make — bring the evidence, do not start.**
These came out of reviewing efs as an HPC parallel filesystem. Each one
changes what efs *is*, so an agent must not pick a side; but each has a
cheap measurement an agent can produce first, named here:

- **Per-file layout control.** Chunk size and the EC profile are per export;
  there is no per-file or per-directory equivalent of Lustre's `lfs
  setstripe`. A 4 KiB-record checkpoint and a 1 GiB-per-rank dump therefore
  get the same 128 KiB geometry, and the declared 32× small-write
  amplification ([architecture.md §9](../how-it-works/architecture.md)) has no opt-out.
  Evidence to bring: W6's IOR-hard/IOR-easy ratio and rw-4k from W4.
- **An interface beyond FUSE.** FUSE is the only client. libfuse 3.10.2 cannot
  negotiate `FUSE_MAX_PAGES`, so every request is ≤128 KiB regardless of
  `max_write`; it cannot emit `FOPEN_PARALLEL_DIRECT_WRITES`; and Linux takes
  the inode lock exclusively for extending direct writes and the parent
  directory lock for `O_CREAT`, **per mount** (already in
  [architecture.md §9](../how-it-works/architecture.md) as an open kernel-interface item).
  So 64 ranks on one node writing one file serialize in the kernel before efs
  is called. Every production PFS has a kernel client, a user-space library,
  or an MPI-IO ADIO driver. Evidence to bring: W4's per-client scaling and a
  1-node 8-rank IOR-easy vs 8-node 1-rank IOR-easy comparison from W6.
- **Whether `write()` is durable** — W2 closed: spec says `fsync`/`close`/
  `O_SYNC`. Do not reopen as publish-on-write. `O_SYNC` wiring is a later
  item, not a silent side-cut.
- Already listed before this review: C1 relaxed coherence; a pressure-triggered
  directory-spread bound (unspecified; now indexed as [W81](#w81)); cutover of a 36T `efs-test`; any new
  REPORT or SNAP wire shape.

**Bigger than this queue.** [product-gaps.md](product-gaps.md) inventories
what is missing before efs is a filesystem anyone could run — including the
things that contradict a guarantee the spec already makes (no fragment
repair, no protection-debt tracking, no session/fencing on the client, and
W1/W2 in [../project-history.md](../archive/project-history.md) "START-HERE closed items"). That was the historical review's scope, not the current index: W71–W77 and
W81 now give these source gaps canonical queue identities and gates. Accepted
contracts remain binding; unresolved design choices stay in the decision
register. Do not treat the queue as the whole distance to a product.

#### W22 — Server: the snapshot cadence makes InstallSnapshot the steady state, and a follower inside an import campaigns

> **Current status (Oct 2 2026; a document claim — the cited gate directory is the evidence):** DONE by document claim: D4 (snapshot by log bytes, retained window) and D5 (sliced import) rolled Sep 29; D6 closed by D11 (not the sharing; `--meta-storage` exists, default unchanged); the rotated-SNAP-record replay bug was fixed Oct 1 (`test_rotation`).
>
> **Remaining action:** none.
>
> **Governing decision:** D4, D5, D11.
>
> **Gate:** `import start` count 0 on every node across a 9×4 IOR; no term change; `make test` (`test_raft_store`).

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Status (Sep 29 2026, 04:27Z).** Steps 1 and 2 are in tree and rolled
(04:08Z, `54a500da9dc8-dirty`): a group snapshots at 512 MiB of log
commands past `snap_idx` (`EFS_RAFT_SNAP_BYTES`), `raft_group_snap`
keeps that window (`log_base`, recorded in the SNAP record so a rotated
log replays it), `send_ae` InstallSnapshots only below
`efs_raft_log_floor`; the import diff is applied 1024 keys per pump
cycle (`HOST_SNAP_SLICE`, state `SNAP_IMP_APPLY`) and the last-chunk
retry stays BUSY until the cursor finishes. First 20 minutes on the
cluster, with a 7-minute write in them: zero `raft-snap: start` on any
node, no import. The byte counter's first version walked the log on
every tick (1–1.25 % of every server); the O(1) version is in tree, not
rolled. Step 3's flag `--meta-storage` is in tree with the default
layout; its measurement is **closed by D11** — the per-thread `fsync`
histograms from that trace put the Raft log at 0.4 ms and the 100 ms
mode on the compactor's own segments. What the trace found instead is
W23. Order-table rows 8a, 8b done; 8d closed.

**Source (Sep 29 2026 02:35–02:41Z, `results/io500/20260929-023447-iorperf2/ana`,
9-client `run.sh ior`, perf + `strace -f -tt -T` on every daemon).**

- `host_maybe_snapshot` (`raft_host.c`, `HOST_SNAP_MIN` = 256) starts an
  export as soon as 256 entries have applied since the last one and the
  previous export has finished. The export is the whole KV: 2.67 GB,
  4.6–12 s each, so every node exports back to back for the whole run
  (`raft-snap: start/end` pairs 256 entries apart; fcstor005 twelve of
  them in six minutes). `efs_kv_lsm_view_export` `memcmp` +
  `vx_sift_down` is the top user symbol on all four servers (14 % of
  fcstor004's samples on the GC thread).
- `send_ae` (`raft.c:672`) sends InstallSnapshot to a peer whose
  `next_index ≤ snap_idx`; with the snap point moving every 256
  entries, a follower 257 entries behind gets the 2.67 GB file instead
  of 257 log entries. fcstor006 imported group 2 twice (`import diff
  n=685534 ms=12132`, `n=130398 ms=16467`), fcstor003 imported group 0
  once (`n=380716 ms=12041`).
- The import diff is applied on the follower's pump on the ack (W14
  step 1 moved the scan and sort off the pump; the apply stayed). For
  those 12–16 s the follower answers no heartbeat. Group 0 term moved
  9370 → 9415 and group 2 2792 → 2897 across the run with `drop=0` on
  every `raft-obs tx->` line on all four nodes — the outbox coalesce
  (W14.2 (a)–(b)) removed the drops and the terms still moved. The
  group-2 leader answered 15 REPORTs NOT_PRIMARY and fcstor005 answered
  32 as a transient leader.
- fcstor004's busiest thread (22 % of samples) is the compactor:
  sequential 8050-byte `pread` of one segment, 4 KiB `write`s of the
  new one, and a segment `fsync` at a flat 100 ms, 97 times.
  `persist_max` reached 254 ms. The twenty writer-pool threads create
  fragments on the same XFS (`/data1/01`, ~14 s of `openat`/`write`/
  `close` each). The Raft log, the KV WAL, the segments, and the data
  share one journal.
- Net effect on a client: one REPORT of 86 234 records held the RPC for
  20.5 s (`pack_ms=1431 push_ms=9869 finish_ms=9227 rc=-13`), which is
  the client's `recvfrom` of 19.36 s and the `rounds=1 rc=-13` fsync EIO
  that aborted IOR. The pump itself was not held: `pump_hold_max` 59 ms,
  `apply_max` 69 µs on the leader in this run.

**Steps, each its own change with its own gate (D4–D6 decided):**

1. **Snapshot by log bytes; keep a log window (D4).** In
   `host_maybe_snapshot`: replace `applied ≥ snap + HOST_SNAP_MIN` with
   "bytes appended to this group's log since `snap_idx` ≥ 512 MiB"
   (the store knows its size; count entry `clen` at append if it does
   not). In the store's `save_snap`: keep the log entries after the
   snapshot point instead of truncating at it — retain a window of the
   last `W` entries (start with the same 512 MiB worth; the window is
   internal, no knob) and drop only what falls out of it. In `send_ae`
   (`raft.c:672`): send InstallSnapshot only when `next_index` is below
   the retained window's first index, not when it is `≤ snap_idx`.
   `snap_ensure` / `send_snap` keep re-exporting on demand for a peer
   that is genuinely below the window (fresh node, wiped `mdraft/`).
   Gate: over a 9-client `run.sh ior`, `raft-snap: start` per group at
   most once per 512 MiB of log; `import start` count 0 on every node
   unless one was restarted; `efs_kv_lsm_view_export` under 2 % of
   every server's samples; `test_raft` OK; fcstor005 bounce-and-rejoin
   still catches up (from the log now, not a file).
2. **Slice the import-diff apply (D5).** Today the pump applies the whole
   diff batch on the ack. Make the import state machine resumable: the
   pump applies at most one `HOST_TICK_US` of diff keys per cycle
   (measure keys/µs once; a fixed count per cycle is fine), releases,
   drains the inbox and answers AppendEntries as a follower, and
   continues on the next cycle; the SNAP_REP that acks the last chunk
   goes out when the final slice is in (until then the retry of that
   chunk keeps getting BUSY, as it does now). Gate: force an
   InstallSnapshot under load (bounce one voter after wiping its
   `mdraft/`, with a 9-client write running); `apply_max` under 70 ms
   throughout, no term change on the importing group during the
   import, `tests/measure/i17_leader_freeze.sh` still passes; the
   follower's `commit == applied` catches up to the leader after the
   import.
3. **Metadata root off the fragment root (D6).** Measure first, on one
   server, with the cluster serving a 9-client write: `dd if=/dev/urandom
   of=<root>/fsync-probe bs=4k count=1 conv=fsync` 200 times on
   `/data1/01` (shared) and on a root with no writers (stop one path
   from `--storage` on a scratch efsd, or use a directory on `/` for the
   comparison only), p50/p99 of each into
   `results/measure/<stamp>-fsync-root/`. If the shared root shows the
   100 ms mode and the quiet one does not: add `--meta-storage <root>`
   to `efsd` (default the first `--storage` root — today's layout, no
   migration of existing `mdraft/`), then redeploy 19810 with `mdraft/`
   on a root none of the six `--storage` paths use (ask which device;
   this is a cluster layout change). Gate: compactor and pump `fsync`
   p99 under 10 ms in an `EFS_STRACE_EXPR='trace=fsync,fdatasync'`
   trace of a 9-client write; `persist_max` under 20 ms. If the quiet
   root shows the same 100 ms mode, this step is closed as "not the
   sharing" and the number goes to the user.

- **Gate:** the three above; posix 1 jobs=1 200/201 and 9-host, posix 2
  63/63; a 9-client `run.sh ior` that completes ior-easy-write with zero
  `report-loop … rc=-13` lines; 9-client 8 GiB dd not worse than 2551.5.
- **Forbidden:** raising the election timeout or `HOST_TICK_US`; widening
  the 400 ms apply budget or the 16-attempt RPC budget to hide the wait;
  putting the import scan/sort back on the pump (W14 step 1); changing
  `EFS_RAFT_SNAP_CHUNK`; a global or thread-local fd cache (W14 step 4).

**Two measurement notes from this run.** Both perf profiles carry the
concurrent strace (`ptrace_do_notify` 4–5 % on every host; ~40 % of the
client's `children` view is ptrace stops), so shares are inflated toward
syscall-heavy threads — profile with one recorder at a time when a share
matters. And an un-narrowed server `--strace` is ~2 GB per 6 minutes;
use `EFS_STRACE_EXPR`.

#### W23 — Server: the apply path blocks on L0 back-pressure, and compaction rewrites the table to absorb a few MiB

**K22 update (Oct 22, branch `devel-k22`, not merged):** the universal
follower memory/lag bound is implemented; its unit test and `make test`
pass; the plateau measurement is NOTRUN ([summary](../../results/measure/20261022-k22-follower-bound/SUMMARY.md)). The KV budget is derived as
`max(4 memtables, min(L0 cap / 8, RAM / 16))`; apply defers at it. The
Raft unapplied log is capped at `budget / 256` entries. A follower at
the cap refuses AppendEntries busy, the leader withholds entries from it,
and leaders refuse proposals `EFS_ERR_BUSY` at 3/4 of either bound. A
replica under pressure does not campaign, and a pressured leader steps
down. The plateau measurement on a real cluster and InstallSnapshot into a
stalled follower remain NOTRUN.

**Acceptance update (Oct 7, three-package round):** an owned NUC engine reaches
the actual 1 GiB L0 cap. Idle deferred-memtable recovery and unsafe concurrent
WAL truncation are repaired and tested against their old-binary failures.
The memtable still grows while the compactor remains parked; a universal
follower memory/lag bound is not established. See the
[round ledger](../status/2026-10/three-package-gates-20261007.md).

> **Current status (reviewed Oct 7, round 6):** D9–D13 implementation and Sep 29 rollout are historical acceptance. The follower memory/lag bound remains unproven. The first [completed Oct 5 measurement](../../results/measure/20261005-040810-w23-stalled-compactor/SUMMARY.txt) wrote 4352 MiB and stopped after 27 seconds at the RSS threshold. The summary's zero-L0/no-effect interpretation is invalid: [W89](#w89) finds four KV values packed into one TSV field. Re-expanding the retained samples shows node3 reached 22 L0 files / 3,367,253 bytes, versus node1 4 / 105,281. Raw server logs confirm L0=22 during the park. The run still does not validate the pressure bound. The earlier [setup failure](../../results/measure/20261005-014440-w23-stalled-compactor/SUMMARY.txt) is superseded, not the only run.
>
> **Remaining action:** repair TSV serialization/validation and derived summaries, then force enough L0 pressure to test the bound, compare follower RSS with healthy leaders, and record lag/catch-up under the finite stop conditions below. D26 watermark/cursor acceptance is separate; it does not prove W23.
>
> **Current source distinction:** `kv_maybe_flush_locked` keeps the memtable when L0 bytes hit the cap or no file slots fit; with the production compactor started it kicks compaction and returns, rather than waiting. A `kv-compact: backpressure` line marks deferred flushing, not proof that the pump blocked. `host_pub_batch_propose` gates legacy REPORT batches on local L0 bytes; that is not cluster-wide follower-lag admission or a universal metadata proposal gate. Snapshot bytes are a trigger, not a memory budget.
>
> **Governing decisions/gates:** D9–D13 and D26; real pressure measurements, unchanged metadata latency and bounded recovery. Preserve the historical correction below, but do not use its old “64-file pump stall” description as current source behavior.

**Historical record (dated).** Evidence and steps as they were written at the time. A step marked *done* or *superseded* in the status block above is not to be executed; its text stays so the gate directories and the reasoning remain findable.

**Status (Sep 29 2026, 05:11Z).** In tree and rolled
(`a53b253f2455-dirty`, RDMA, `--perf --strace`). Step 1: the apply path
does not wait in `kv_maybe_flush_locked`; a publish batch returns BUSY
from `host_pub_batch_propose` while L0 is within one flush of the cap.
Step 2: a range is compacted when its L0 bytes are at least 1/8 of its
L1 bytes (or when L0 is at the file cap, whichever comes first);
`key[0]==0` is 16 subranges (`key[1]`'s top nibble) at flush and at
compaction output; compaction iterators read 1 MiB ahead. Not gated.
The 1 GiB L0 byte cap in place of the 64-file array is not in this
change — the file cap still forces a compaction, but of one subrange.

**Source (Sep 29 2026 04:07–04:27Z, `results/measure/20260929-040800-idle-trace/ana`,
perf + `strace -f -tt -T` on every daemon, a user `ecopy` 04:15–04:22Z
writing 408K fragments per server; the handoff archive in [../project-history.md](../archive/project-history.md) has the full list).**

- `kv_maybe_flush_locked` (`kv_compact.c:711`) waits on `l->cv` while
  `n_l0 + KV_LSM_RANGE_MAX > KV_LSM_MAX_SEGS` (i.e. L0 ≥ 48 files). The
  caller is the apply path on the pump under `h->mu`. On fcstor004 the
  pump's `futex` waits were 4.14, 1.68, **24.23**, 2.70, 3.57 s, each the
  length of one `kv-compact: end ms=`; `pump_hold_max` 4.4 s (history
  6.4 s), `apply_max` 4.4 s. fcstor005 2.14 s. W13 step 2 documented
  this wait as "the only stall left" and logged it (`kv-compact:
  backpressure n_l0=`); the log shows it continuously through the write.
- While the pump is held: `host_wait_applied` hits its 400 ms deadline
  (`raft-host: apply-sleep us=400xxx`, dozens per hold) → the REPORT
  answers BUSY (`report-split nrec=76757 … finish_ms=1881 rc=-13`; 12 of
  116 on 004) → the client's `fsync` returns EIO (W17.1) — the same
  abort the last two IORs died of. No heartbeat leaves either: group 0
  9418→9421 (04:15:43Z), group 2 2902→2904 (04:16:17Z), inside the
  holds. With W22.1–2 rolled and zero snapshot activity, this is the
  multi-second pump hold that is left.
- Why L0 is always near the cap: a flush writes one L0 file per
  `key[0]` range (W13 step 5, ≤ 16 files of ~256 KB from a 4 MiB
  memtable); compaction takes one range's L0 files (`inputs=` 5–11) and
  rewrites that range's whole L1 — 190–330 MB for ranges 1–15, **1.8 GB
  for range 0**. 433 compactions in 20 minutes on 004 (441 / 648 / 656
  on 005 / 003 / 006) summed to **159 GB** of `bytes=` against a 5.3 GB
  table; range 0's 34 rewrites are 61 GB of that and the 24 s hold. The
  compactor thread is 48 % / 55 % of fcstor004 / fcstor005's samples
  (`cm_sift_up`, `memcmp`, `cm_pop`, `kv_seg_probe`), with 5.25M 4 KiB
  `write`s (stdio default buffer) and 3.7M ~8 KB `pread`s (one per
  input block).
- The compactor's segment `fsync` is the 100 ms mode (299 of 695 on 004
  in 90–120 ms, avg 51 ms; 407 of 733 on 005); the pump's Raft-log
  `fsync` averages 0.38–0.40 ms. That closes D6 (D11): not the sharing.

**Steps as written Sep 29 (D9–D10 were DECIDED the same day and rolled 05:31Z; D12/D13 followed — historical):**

1. **The pump never waits for the compactor (D9).** In
   `kv_maybe_flush_locked`, when the caller is the apply path (pass a
   flag, or make the apply's flush a separate entry point), do not wait:
   flush what can be placed, or let the memtable grow past
   `memtable_max` and return OK; the memtable is bounded by what the log
   can commit ahead of the KV (512 MiB since W22.1). Back-pressure moves
   to admission: `host_propose` (or the REPORT handler before it)
   returns BUSY when the local L0 bytes are over the cap, so the client
   retries on its existing 16-attempt / 10 s budget and no follower's
   pump ever stalls. `kv_compact_locked` for tests and `--compact` keeps
   the synchronous path. Gate: a 9-client `run.sh ior` with `pump_hold_max`
   under 100 ms on every node throughout (`raft-obs`), zero
   `apply-sleep` lines above 100 ms, zero `report-split … rc=-13`, no
   term change on either group; `make test`.
2. **Compaction by bytes, and a bounded range (D10).** (a) A range is
   compacted when its pending L0 bytes reach 1/8 of its L1 bytes
   (`kv-compact: start` logs both); the L0 cap becomes a byte budget
   (1 GiB) and the 64-file cap goes — the read path already probes every
   L0 file, so the file count is not the constraint. (b) A range whose
   L1 exceeds ~256 MB is split on the next key byte at flush and at
   compaction output, so no single rewrite exceeds that. (c) The merge
   reads each input segment through a 1 MiB sequential buffer instead of
   one `pread` per block. Gate: over the same IOR, `kv-compact: end`
   `bytes=` sum under 10× the KV's growth for the run; no compaction over
   1 s; compactor under 15 % of any server's samples; `test_kv_lsm` and
   `test_partitioned_flush` pass; a KV copy from a live node reopens and
   verifies every key.
3. **Already in tree (8g), roll with the next build:** `disk_log_new_bytes`
   O(1); `kv_seg_w_open` `setvbuf` 1 MiB.

**Correction (Oct 2 2026) — the bound in step 1 is unproven.** Step 1
says the memtable "is bounded by what the log can commit ahead of the
KV (512 MiB since W22.1)". It is not: the 512 MiB figure is a
*snapshot trigger*; it neither admits nor refuses writes, and a
follower acknowledges AppendEntries on log persist, not on apply, so
a follower whose compactor is stalled accumulates unapplied log (on
disk) without the leader noticing except through follower-served
`host_wait_applied` timeouts. The mechanisms that actually exist:
(a) `memtable_max` flushes the memtable to an L0 file; (b) the 64-file
L0 cap, at which the apply path **blocks** (`kv-compact: backpressure`)
— a pump stall, which is the thing D9 forbids, so today the bound is a
stall; (c) D9's admission BUSY on local L0 bytes over 1 GiB applies to
the leader's own KV only; (d) D12/D13 keep `n_l0` under the cap by
L0→L0 merges while the compactor runs. **Remaining action (no
decision needed to measure).** Fault hook `EFS_FAULT_COMPACT_STALL=1`
(compiled only with `EFS_FAULTS=1`), **fault location:** `compactor_main`
parks at the top of its loop, *between* iterations, holding neither
`l->mu` nor `h->mu` and owning no pinned view — i.e. the compactor is
alive but never starts a merge. Memtable flushes to L0 (`kv_flush_locked`,
apply-path) continue; only L0→L1 and the D12/D13 L0→L0 merges stop.
Parking while holding `l->mu` would test a lock-hold, a different
failure, and is not this experiment. **Run:** private 3-node cluster
(`tests/rdma_first_inode.sh` layout on one fcstor, `/dev/shm` or a scratch
dir), one client, `dd bs=1M` of a non-zero source to fresh files, the
hook set on **one follower only** (the leader keeps compacting, so the
leader-side admission (c) is not what fires). **Sample every 5 s per
node:** memtable bytes, `n_l0`, `pump_hold_max`, `apply-sleep` count,
`kv-compact: backpressure` count, `commit − applied`, RSS. **Bounded
stopping condition — stop at the first of:** the follower logs
`kv-compact: backpressure` (bound = the stall at 64 L0 files, name the
bytes written at that point); follower RSS exceeds 2× its pre-run RSS;
follower `commit − applied` exceeds 10 000 entries for 30 s; 10 GiB
written; 10 minutes. **Then** clear the hook (`/tmp/efs/fault`) and
record how long the follower takes to reach `commit == applied` (must be
under 2 min, else that is a second finding). **Result:** the dir under
`results/measure/` names which of (a)–(d) stopped the run and at what
size. A finite run can show a bound that fired, or lag that grew for the
whole run with no bound observed; it cannot prove unbounded growth —
write whichever it is. If the answer is "a pump stall at 64 L0 files" or
"no bound observed within 10 GiB / 10 min", that is a design ask (a
follower-lag admission rule) — bring the numbers, do not pick.

- **Read:** `src/kv/kv_compact.c` (`kv_maybe_flush_locked`, `compactor_main`,
  `kv_compact_locked`), `src/kv/kv_lsm.c` (`kv_flush_locked`), `src/kv/kv_seg.c`,
  W13 (closed; [../project-history.md](../archive/project-history.md) "START-HERE closed items") and the
  "L1 compaction is a background thread" learning in the project-state rule.
- **Forbidden:** raising `KV_LSM_MEM_DEFAULT` or `KV_LSM_L0_DEFAULT` as the
  fix (W13, closed); raising the election timeout, `HOST_TICK_US`, or the 400 ms
  apply budget; any compaction step under `h->mu`; making `fsync` succeed
  on a merged-back dirty set; moving `mdraft/` to another device to hide
  the compactor's I/O (D11 says it is not the sharing).

**When the status page's queue is empty,** the next task comes from a measurement,
not from this page: run the gates in [testing.md](../how-it-works/testing.md), and take
the largest gap between what a gate reports and what the ceiling table in
[performance.md](../how-it-works/performance.md) says the hardware allows. If closing it needs a design
decision the spec does not contain, stop and ask ([developing.md](../how-it-works/developing.md) §4).

---

---

## Queue rows and plan texts moved from the status page (Oct 3 2026)

The sections below are the full texts of the status page's queue rows and
plan rows, moved here verbatim so [the status page](../status/README.md)
can be a one-line-per-item index (table cells reflowed to sections; the
text is unchanged). The queue order and the one-line rows live in
[../status/README.md](../status/README.md) §1a; references of the form
"§1a", "§1b", "row N" and "plan row N" below refer to that page's tables
and its archived handoff blocks unless they are linked. D-numbered
decisions cited here are in [../status/decisions.md](../status/decisions.md).

**Open correctness rows (Oct 1–2 2026; these go before every
performance row). Rows that are done (1j, 0f, 1i, 0d, 1a–1h) are in
project-history.md "START-HERE closed items".**

## W54 · a fold's GC deletes the live base (queue row 0i)

**Oct 8 AMD follow-up:** AMD direct-I/O/RXE real four-rank IOR verifies 12,000 records by cold IOR read and independent hardscan, zero bad/short; two-peer folds, physical GC, unavailable-member ledger retention, restart/quota and late-PUT fences pass. The harness now requires actual fragment absence alongside sampled queue counters. One FUSE client/one host is not the nine-physical-host gate.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**TCP scope follow-up (Oct 7):** supported NUC fold/GC/cold-read gates pass. RDMA is deferred at the user’s request; nine physical hosts remain owed, so W54/W38 is not closed. See [five-package ledger](../status/2026-10/tcp-five-gates-20261007.md).

**Oct 7 acceptance:** real traced IOR cold verification and separate-remount hardscan pass on NUC direct at 4/36 ranks and buffered at 4 ranks. Nine independent FUSE clients on one physical host verify 108000 records with zero bad/short reads; the complete nine-client GC/restart fixture passes. Nine physical hosts/RDMA remain open. [Evidence and limitations](../status/2026-10/allocation-gc-fold-gates-20261007.md).

**Gate follow-up (Oct 7):** NUC direct/buffered authoritative chunk views
observe eight fold transitions and verify cold bytes after physical GC/restart.
Historical cold IOR-hard/hardscan and nine-host acceptance remain. See the
[gate ledger](../status/2026-10/gate-30-rounds-20261007.md).

**Oct 5 implementation checkpoint — IN TREE, local gates pass; uncommitted,
cluster gate pending.** `efs_meta_apply_publish` now skips GC for a superseded
base or span (including replay tombstones) whose generation matches the new
base or whose nodes/checksums alias it. Distinct superseded objects still emit
GC records. `test_gc_fold_live_alias` covers live-span and tombstone aliases,
same-generation and different-generation cases, fold replay, and a non-alias
reclamation control. The regression produced 12 failed assertions before the
fix; the complete `test_meta_apply` suite passes after the fix, including under
ASan/UBSan. No GC-side guard was added; that remains undecided below. Remaining:
roll and the two-peer fold / wait-for-GC / remount cold-read gate in (c), plus
cold IOR-hard verification and hardscan. No cluster rollout performed here.

**W54 · a fold's GC deletes the live base: when the folded image's object is also a tombstoned span (same content hash → same generation), `efs_meta_apply_publish` queues that generation for GC and the reaper unlinks the fragments the row still names; the next cache-miss read is EIO (Oct 2 17:04Z, IO-500 9×4 ior-hard-read `MPI_ABORT`). MUST FIX before any performance row; data loss with no repair**

**Follow-up steps.** (a) **fix the apply (mechanical, L7 already says a fragment set the live row names is not an orphan):** in the fold branch of `efs_meta_apply_publish` (`meta_apply.c` ~3625, "A full image replaces the spans") skip a span whose `generation == stored.generation` or whose `(nodes, checksums)` alias `stored` (`chunk_aliases`); apply the same filter to the tombstone walk, which today would also GC the previous base when a new image aliases it; (b) `test_meta_apply`: span of object X, then full image with `candidate_gen == X` → the batch holds no GC key for X; (c) repro + gate: two peers write adjacent ranges of one chunk so both merge to the identical image (ior-hard shape; or a posix2 `peer_shared_chunk_fold_gc`), wait past the GC latency (≥ 2 s), remount, cold read; plus a cold `ior-hard-verify` + `hardscan` after every 9×4 run (this run surfaced it only because a same-mount read missed the cache); (d) **ask (not decided):** a GC-side guard — `host_gc_record` point-gets the chunk row before each delete and skips a generation it still references (one get per record on the GC thread = D26's cost; the GC key lacks the inode generation the chunk key needs); (e) stop-all/start-all roll of the four servers, then the gate in (c)

**Evidence and limits.** `results/measure/20261002-165956-redeploy-posix-ior/SUMMARY.txt`; fcstor015 `fuse.log` 17:04:40Z `fetch published ino=656804 ci=181944 rc=-9 then pull rc=0 rc=-9` (row unchanged across the pull — not a stale map), `efs-fuse read: decode error (efs_rc=-9) off=23847816512 len=47008`; `raft-getchunks 656804 181944`: `base_gen=15366554570668337119 spans=2` with tombstones `4218386339069290638 seq=1088` and `15366554570668337119 seq=3731` — the base IS the second tombstone; on disk under `…/0065/6804/177/` only `181944.{0,1,2}.3089159234672355549` (one per fcstor003/004/005), the live generation gone. `gc_queue` (`meta_apply.c:3154`) checks nothing; `host_gc_local_del` → `efs_store_del_if_sum` passes on the same object's sum. Server code unchanged since `2b5a25df`; the hit is probabilistic (same-gen collision, GC runs, cache miss) so the 15:21Z clean hard-read does not clear it. The file `/tmp/efs-mount/io500/2026.10.02-13.02.57/ior-hard/file` is unrecoverable (test data; delete it). Forbidden: zero-filling the read (I9); a longer GC latency to hide it; a client-side retry loop


## W55 · span committed to raft, fragment PUTs never landed → read EIO, data loss (queue row 0k)

**Oct 9 validation follow-up:** macOS NFSv4.0 data-only copies pass fresh
gateway/Mac mount verification. Eight writers pass 640 copy/overwrite/truncate/
name-reuse operations; independent gateway and peer clients verify 184 final
files, and all 331 live nonzero base/span generations have two exact fragment
indices on their named nodes. Plain cp still fails source provenance attribute
copying. This adds original-protocol coverage without proving the historical
missing-object cause or storage power-loss durability. W55 remains open; see
[current evidence and blockers](../status/2026-10/known-bugs-create-negative-verdict-20261008.md).

**W55 · a span is committed to raft naming generations/node sets whose fragment objects do not exist on any node — nothing was ever PUT, nothing was reaped — and every subsequent read of the chunk fails with `EFS_ERR_DECODE` (-9) → EIO (Oct 5 2026, xorinox test cluster: 3-node libvirt, 2+1, gateway nfsd re-export mounted by a macOS client). Data loss with no repair; same user-visible signature as W54 but a different mechanism — W54's reaper deletes objects that exist, here the objects never exist.**

**Follow-up steps.** (a) **trace the span write path stage → PUT fragments → report span:** a committed span whose PUTs never ran must be impossible; find where the PUT leg is skipped or its failure swallowed while the REPORT still lands (start at the `putid miss` fallback — "identity from staging table" — in the client report path, cf. W27); (b) add two log lines first, then repro: the span REPORT (putid/gen + node set) and per-fragment PUT completion/failure keyed by that gen — one repro then shows which leg vanishes; (c) repro loop on the test cluster: `cp <file> /mnt/nfs-export/` from the Mac, then `efs-mgmt raft-getchunks <seed> <ino>` + `find /data1 -path '*<ino>*'` on each node — span-without-objects = hit, objects present + read back = clean; (d) decide the relation to W27 (REPORT identity / `putid miss`) — possibly one root; (e) gate: the repro loop clean 20/20 plus a posix suite run on the nfsd re-export mount

**Evidence and limits.** xorinox cluster, Oct 5 2026 (efsd built 20:59Z; both hits on gateway xefsgw, fuse log `/mnt/efs-fuse-efs.log`, server logs `/data1/efsd.log`). **Hit 1** — ino 8193, written 21:38:06Z (pre-`all_squash` export, macOS EXCLUSIVE4 mode-0 create, uid 501): read 21:39:45Z → `fetch published ino=8193 ci=0 rc=-9 then pull rc=0 rc=-9`, row identical before/after the pull (`gen=0 nd=1 seq=5`), empty `{…}/8193/0/` fragment dirs on all nodes; raft applied only lease open/close (kind 8/9) for the ino; the staged span's **seq advanced 5→9 across pure read attempts** (22:00:04 → 22:00:25Z, no writes — reads mutating the staged record). **Hit 2** — ino 32769 (`/tiny_files.py`, 2922 B), written 22:00:38Z *after* the export fix, cluster fully up (no efsd restarts 21:14 → 22:05Z): `raft-getchunks 32769` = `ci=0 nodes=0,0,0 base_gen=0 ck0=00000000 spans=1 seq=1; span off=0 len=2922 gen=5683377705060155088 nodes=3,1,2`; `find /data1/data/exports/1 -path '*32769*'` on all three nodes: **zero fragment objects**; reads EIO persistently from Mac NFS and FUSE-direct on the gateway. **Excluded:** GC/reaper (no delete records near either hit; W54's mechanism needs objects that exist); the export uid/squash (hit 2 post-dates the `all_squash` fix by 20 min); a stale client map (row identical across pull). **Controls, same window, same mount, all landed + read back fine:** rsync of a git tree (20:44–21:08Z), fresh 2922 B random file (21:48Z), same content to a new name (21:49Z), create-then-overwrite (21:52Z), FUSE-direct write on the gateway. Both hits were `cp` of the same source file from the same Mac client; the trigger is not isolated (a third cp onto the broken name at 22:05Z also failed but is contaminated — it raced an efsd roll). Client log in the same window shows `efs: report rec … identity from staging table (putid miss, n=1)` for two other inos (29918, 31158) whose files read fine. Both hit files unrecoverable (objects never existed; test data — delete). Forbidden: zero-filling the read (I9); treating this as NFS-export configuration (FUSE-direct reads fail identically); a read-side retry that papers over the missing objects


## W56 · root-level rename leaves a ghost name in the renaming client's local lookup (queue row 0l)

**Closed (Oct 7):** root rename/reuse passes64 NUC repeats. Xorinox’s running FUSE binary and installed binary have identical SHA256 and version cb5e86de, containing f8fef814. W60’s missing historical tree does not reopen W56. See [ledger](../status/2026-10/tcp-five-gates-20261007.md).

**Oct 6 fix:** `f8fef814` drops matching old-directory-name cache rows from both lookup tabs after authoritative rename. It preserves other names/chunks and ignores a replacement inode. NUC full POSIX jobs=4/jobs=1 and full posix2 PASS; the root directory regression now passes. Xorinox roll remains owed.

**W56 · after `mv /export/A /export/B` with the parent the export root (or any spread directory), the renaming FUSE client keeps resolving the old name in LOOKUP — stat/open on the old path still succeed and return the renamed inode — while the server metadata and every other view (parent READDIR, other clients, fresh mounts) are correct. The ghost lasts until remount (Oct 5 2026, xorinox test cluster, gateway FUSE mount). User-visible trigger: a tool that stats the output dir before creating refuses to run against the ghost of a just-renamed directory.**

**Follow-up steps.** (a) fix: the rename local-apply must resolve the old dentry with the same tab order as `efs_export_lookup` (dentry-hash tab first for root/spread parents) and delete the name-index entry there — today `efs_export_rename_at` (`metadata.c`) probes only the parent's shard tab, so for a root-level entry `name_idx_get` misses, the by-ino fallback `efs_export_rename` upserts the row under the new name, and nothing removes `(root, old_name)` from the hash tab; (b) audit `efs_client_unlink`'s local apply for the same tab asymmetry (rmdir tested clean Oct 5 at both levels, but confirm the code uses the lookup tab order rather than the parent shard only); (c) gate: IN TREE Oct 5 — `tests/posix/posix_suite.py` `@root` group (`root_rename_dir_old_name_gone` FAILS on the Oct 5 build, reproducing the ghost within the suite; the sibling root-level rename/create/unlink/mkdir tests pass) — then full posix jobs=1 + posix2 on the dev cluster after the fix

**Evidence and limits.** Repro on xefsgw (xorinox 3-node libvirt, bits=12 export, efsd built Oct 5 22:05Z): root-level `mkdir rt; mv rt rt2; stat rt` → still resolves ≥ 65 s later (bug); nested `nt/sub → nt/sub2` → ENOENT (clean); root-level and nested `rm -rf` → ENOENT (clean). Narrowed Oct 5 by the new posix `@root` group on xefsct1: only **directory** renames with a root parent ghost — root-level **file** renames and root→nested dir moves are clean, i.e. the missed tab holds directory dentries, not file dentries. Ghost is not the 0j 50 ms lookup memo (old dir name still resolves ≥ 2 s later). Mechanism chain: `efs_fuse_lookup_at` answers directory LOOKUPs from the local staged table with no RPC (by design, the mkdir-walk O(n²) note in `efs_fuse.c`); on a sharded export, dentries of root/spread parents live on the `hash(parent,name)` dentry shard and `efs_export_lookup` (`metadata.c`, the "Dentry shards only" fix) checks that tab first — the rename local-apply never does. Not server-side: parent READDIR, other clients and fresh mounts are all correct; it is not the kernel dentry cache either (the VFS moves the old dentry on a same-mount rename — the stale answer comes from efs-fuse). Forbidden: routing directory LOOKUPs via RPC as the "fix" (that path exists for files and was deliberately not taken for dirs); a time-based expiry that papers over the missed removal


## 0j · the client's 50 ms lookup memo returns pre-mutation stats (queue row 0j)

**Oct 5 implementation checkpoint — IN TREE, uncommitted; local gates pass,
Linux integration gates pending.** FUSE mutation requests clear the 32-slot
memo at entry and exit, and a balanced active-mutation count suppresses memo
use while operations overlap. LOOKUP captures a mutation serial before reading
its row; a reply spanning a mutation cannot reinsert stale attributes after
invalidation. Coverage includes write/write_buf, setattr (chmod/chown/size/times),
namespace mutations and replacement targets, O_TRUNC, fallocate, xattrs,
flush/fsync/release publication, and asynchronous writeback. Clearing all slots
is conservative: unrelated mutations also cause misses; no inode-resolution
RPC is added solely for invalidation. No-mutation LOOKUP → GETATTR still gets
its one-shot 50 ms hit, and attr_timeout remains zero.

`make test-lookup-memo` extracts the production memo and representative FUSE
callbacks with RPC stubs: writes, setattr reply attributes, link/unlink/rename,
O_TRUNC, failures, fallocate early exits, overlapping mutations, stale RPC
completion, TTL expiry and read-only/fresh hits pass. ASan/UBSan pass; earlier
client-memory tests pass again. An adapted-copy Mac FUSE syntax check passes;
this is not a production Linux build. Remaining gates: Linux posix jobs=1 back
to the recorded 200/201 baseline and Spark du performance measurement. No roll
performed. Next code item in the agreed sequence is W38.

**Client regression in `20745142`/`efc0f499` (not W54, same gate run): `lookup_memo_take` answers a GETATTR within 50 ms of the LOOKUP from the LOOKUP row — a stat right after write/chmod/link/utimens on the SAME client shows the pre-mutation row.** posix jobs=1 **164/201, 36 fail** (`results/posix/20261002-170119`: `basic_dd_rw` size 0, `attr_chmod` mode 420, `hardlink_basic` nlink 1, `attr_utimens_ns` old mtime …); posix2 63/63 (the peer holds no memo). The 15:19Z tree was 200/201

**Follow-up steps.** mechanical: the memo must be invalidated by every local mutation of that ino (write/truncate/setattr/link/unlink/rename/utimens — the same set that already drops `g_lookup_memo` candidates on nothing today), or consumed only when no local op on the ino happened since `lookup_memo_put`; gate: posix jobs=1 back to 200/201 on one client and the Spark `du` number the commit cites not lost

**Evidence and limits.** `efs_fuse.c` `lookup_memo_put`/`lookup_memo_take` (`LOOKUP_MEMO_US` 50 ms, 32 slots, keyed by ino only). `attr_timeout` stays 0 (decided). Not a server change


## W38 · ior-hard fold tombstone without the span's bytes (queue row 0e)

**Oct 8 AMD follow-up:** AMD direct-I/O/RXE real IOR, independent cold hardscan and authoritative fold transitions pass with physical GC/restart and retained live bytes. The nine-physical-host obligation remains. The IOR gate was corrected to wait for physical deletion as well as sampled-empty GC queues.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**TCP scope follow-up (Oct 7):** RDMA deferred; nine physical hosts remain owed. Actual nine-process IOR cold verification and physical GC/restart pass on NUC. See [ledger](../status/2026-10/tcp-five-gates-20261007.md).

**Oct 7 acceptance:** real traced IOR cold verification and separate-remount hardscan pass on NUC direct at 4/36 ranks and buffered at 4 ranks. Nine independent FUSE clients on one physical host verify 108000 records with zero bad/short reads; the complete nine-client GC/restart fixture passes. Nine physical hosts/RDMA remain open. [Evidence and limitations](../status/2026-10/allocation-gc-fold-gates-20261007.md).

**Oct 5 implementation checkpoint — IN TREE, uncommitted; deterministic
local regressions pass, historical IOR gate pending.** Two unsafe paths were
identified in the current client. STALE replay fetched a base plus live spans,
then copied the older local image over it when the base still matched this
client's object (including the no-range branch); the PUT named the fetched
span list despite lacking its bytes. Replay now preserves fetched live spans
and overlays only owned dirty ranges; tombstones do not count as live bytes.
A full image without a byte-backed observation now names an empty list unless
it is a true whole-chunk overwrite, forcing a server STALE/refetch if spans
exist. Metadata-only list/sequence learning is removed. A span whose local
chain fills during PUT can become a full image only with the captured byte
observation; otherwise it returns STALE without replacing the staged mapping
or PUT identity. The existing flush failure path retains/re-dirties its body
for a later retry; this race can surface an error on the current flush rather
than silently publish an incomplete fold.

`make test-fold-observation` compiles production replay and PUT functions with
separate byte images and metadata plus RPC stubs. Restoring the old replay
conditions in a temporary copy reproduces loss of the acknowledged 4256-byte
span. Tests cover owned ranges, cleared ranges, tombstones, table changes during
PUT, missing observations, chain-full fallback, whole overwrites, failed PUTs
and no failed-object publication. Local regression and ASan/UBSan pass; write.c
syntax, earlier client-memory/0j/D25-helper tests and metadata suite pass. This
proves the identified paths, not that the cited historical IOR run has been
reproduced on the cluster. Remaining: traced one-client four-rank IOR-hard,
cold hardscan, inspect bad rows, then the 9×4 cold verification gate below.
Next code item in the agreed sequence is W43/D25 production wiring.

**W38 · ior-hard: a client's full image folds its own published span without the span's bytes (4256 B of zeros, committed)**

**Follow-up steps.** the F3 block in §1b (Oct 1 08:05Z): one-client 4-rank IOR hard with `EFS_DCACHE_TRACE=1 EFS_REPORT_DBG=1`, `hardscan` cold, `raft-getchunks` on each bad chunk; fix on the client (the fold observation must come from a body that holds the span)

**Evidence and limits.** `results/io500/20261001-074905-rdma` (NOTE.txt, hardscan.txt, getchunks-118842-118844.txt): ino 10897 ci 118843 base 1774…2861 + len-0 tombstone 1838…0185 seq 1222; 1 of 747720 records; first IOR with W30 in the client. Data loss: goes before 0c


## W36 · rename-vs-unlink of one source both succeed, dangling dentry (queue row 0c)

**Current acceptance, reviewed Oct 7.** The exact-source/value PREPARE and
UNLINK verdict changes passed the named `peer_rename_vs_unlink_src` gate
20/20 on xorinox `b4a75492` and again on final NUC `128f6b7d`, with broad
peer acceptance. W36 is accepted for those recorded builds; repeating the
gate on a new rollout is a release obligation, not evidence that the old
implementation remains unaccepted. The historical recurrence/next-rollout
instructions below are superseded by the
[round-2 ledger](../archive/queue-review-20261007-round2.md).


**Oct 6 reply-path fix:** `75b06624` makes simple UNLINK wait for the actual apply verdict. Previously an apply NOT_FOUND/BUSY was hidden by `host_wait_settled`, allowing both operations to report success even when unlink lost. This is distinct from the earlier exact-source PREP protection against dangling entries. NUC race gate 20/20 and full posix2 PASS; repeat on the current xorinox build before closing its recurrence.

**W36 · rename-vs-unlink of one source both succeed, dangling dentry** (posix2 `peer_rename_vs_unlink_src`, 1 in 6)

**Plan row 5 (in tree).** the hole was one path: `efs_meta_apply_unlink_op` / `rmdir_op` probed the inode row for a pending intent (`efs_txn_key_busy`) but not the DENTRY they delete unversioned, so an unlink could drop the source name + row under a RENAME whose dentry EXCL had landed and whose inode-row REDUCE had not; the rename's RESOLVE then PUT the dest dentry over a dead row (`-?????????`). Both log paths now probe `k_loc`/`k_hash` and answer BUSY (client retries → ENOENT after the rename resolves). The silent NOT_FOUND→OK in `apply_unlink_cmd`/`apply_rmdir_cmd` is gone (W45) Gate: posix2 `peer_rename_vs_unlink_src` 20/20.

**Follow-up steps.** the F1 block in §1b (Oct 1 07:45Z): trace the two txns with `APPLY_LOG`, decide between `apply_unlink_cmd`'s silent NOT_FOUND→OK and an EXCL DEL that passes on an absent key, fix that one

**Evidence and limits.** evidence `/tmp/efs-mount/posix-2c-r422-6/peer_rename_vs_unlink_src/b` on 19810 (`-?????????`), `~/efs-runs/p2r422.log`, `results/posix2/20261001-073048`. Correctness: goes before 1a–1h

**Recurrence (Oct 6 2026, xorinox cluster).** The same dangling dentry appeared at `/mnt/efs/posix-2c/peer_rename_vs_unlink_src/b` (found by the user's `find -ls`: readdir lists `b`, stat → ENOENT), created ~00:41Z by a posix2 run on a fresh (mkfs Oct 5 19:31Z) 3-node cluster running `v0.1.0-pre-alpha-12-g3d3f17c2-dirty` — a build that **contains** this fix (`2b5a25df`) plus the uncommitted Oct 5 D25 transaction/`meta_apply.c` work. KV-level proof, no client cache involved: `raft-readdir 3492` lists `b`, `raft-lookup 3492 b` → `ino=0 mode=00 nlink=0`. So either the fix's BUSY-probe does not cover the path this run took, or the dirty tree's txn changes reopened the hole — the owed 20/20 gate would have caught this; run it before anything else on the next cluster. The dangling name is still in the KV for inspection (cleanup: `efs-mgmt raft-unlink <node> 3492 b` — itself a probe of the fixed path).

**Guarded cleanup (Oct 6, b4a75492).** The retained `b` was still present after
xorinox deployed d0e8dce4; its parent mtime/ctime still matched 00:41:38 UTC.
This is persisted damage, not evidence of a new occurrence on d0e8dce4.
Unlink now removes a dangling regular-file name only when its missing inode and
LOCAL parent are in the same shard, with parent/dentry/inode/dseq intent guards
and atomic directory/opid updates. No inode or object is fabricated or erased.
Directory and foreign-shard corruption still fails closed.
[Repair and live acceptance checkpoint](../../results/measure/20261006-xorinox-orphan-unlink/SUMMARY.md).


**Local follow-up (Oct 6 2026, uncommitted).** Reproduced the complementary
race before rename's first source PREPARE: log-path unlink deletes the source
and its last-link inode without bumping the dentry's transaction version, so
version-only EXCL DEL still accepts the absent source. The original BUSY probes
protect already prepared names, not that earlier window. The committed code
already has this mechanism; the dirty build does not prove D25 introduced it.
`efs_meta_capture_dentry_drop` now checks the original dentry identity and
captures exact local/hashed bytes or absence. The shared server source-drop
helper for rename/unlink/rmdir prepares those comparisons through EXCL_VALUE;
unlink or name reuse before capture/PREPARE answers STALE, and prepared keys
continue to reject log deletion with BUSY. Split tombstones mask local copies
and cannot satisfy a live source. Regression tests reproduce old unsafe
acceptance and cover both race orders, ABA, split/hashed captures and a live
resolved destination. Full metadata/transaction tests pass normally and under
ASan/UBSan, simulator and strict local server syntax pass. Still owed: Linux
server/FUSE build and cluster `peer_rename_vs_unlink_src` 20/20, first on the
next rollout. No cluster rollout or artifact cleanup in this follow-up.



## W42 · df / efs-mgmt status report the 3-node capacity model on any node count (queue row 2a)

**October 11 ORCD correction:** unlimited stores formerly reported zero capacity
and skipped files-engine usage accounting. STATUS now carries deduplicated
filesystem capacity/free bytes, shared by FUSE and management; the portal accepts
TiB. Native-RDMA unlimited-store and guarded-session reclamation gates pass.
See [capacity and test evidence](../status/2026-10/orcd-capacity-tests-20261011.md).
Live ORCD deployment confirms nonzero matching capacity, preservation of the
100 GiB file samples, 1526 live POSIX passes and 264 peer passes. Other W42
protection-debt/repair gates remain open.


**Gate follow-up (Oct 7):** NUC full-node gate: one member limited to 64 KiB, 32 MiB write, cold remount bytes, physical deletion and restart all pass. This does not prove three-fragment protection debt/repair or the named 19810 capacity gate. See [gate ledger](../status/2026-10/gate-30-rounds-20261007.md).

**Current state, reviewed Oct 7.** Both FUSE statfs and management status
use `efs_capacity_logical`. Final four-node NUC evidence reports 500 GiB
capacity from four 187.5 GiB quotas, with the FUSE total agreeing. The old
mechanical replacement steps below describe the original defect, not missing
implementation. The named fcstor capacity gate has not been established by
this review. The full-stripe protection question remains open: current PUT
returns OK with two ACKs and fewer than two quota failures, and its outer
retry loop returns immediately on OK, without rerouting a quota-rejected
third fragment. Trace and validate protection debt/repair before closing W42.
[Evidence and limits](../archive/queue-review-20261007-round2.md).


**W42 · `df` / `efs-mgmt status` report the 3-node capacity model on any node count** (Oct 1 2026, user). **IN TREE Oct 2:** `efs_capacity_logical` (placement.c, binary search on the Σ min(cᵢ, M) ≥ 3M bound), used by `efs_fuse_statfs` (filesystem capacity and available bytes, optionally quota-bounded; used = total − avail) and `efs-mgmt status`; `test_placement` covers 3 equal / 4 equal / 100/100/1000 → 200 / 6 equal / < 3 nodes → 0. Still to do: verify on 19810 (`df` vs `4 × 36T × 2/3`) and the one-QUOTA-member PUT question

**Follow-up steps.** mechanical: replace `total_logical = 2 × min_quota` (`efs_fuse_statfs`, `efs_fuse.c:3108–3120`) and `usable_cap = 2 × min_quota` / `usable_free = 2 × min_free` (`efs_mgmt.c:129–185`) with the 3-of-N placement bound: the largest `M` (chunks) with `Σ_i min(c_i, M) ≥ 3M`, `c_i` = node `i`'s quota (or free) in 64 KiB fragments, times 128 KiB; count only up nodes with a quota, as today. Reduces to `2 × min` on three nodes and to `Σ × 2/3` on N equal nodes. Also make `f_blocks` and the used figure come from the same model (statfs today derives used from `Σ phys × 2/3` and total from `2 × min`, so on four nodes used can exceed total and `avail` clamps to 0 while writes still succeed). Unit test with 3 equal, 4 equal, 3 unequal (100/100/1000 → 200, not 800). Then verify on 19810 (`df` vs `efs-mgmt status` vs `4 × 36T × 2/3`)

**Evidence and limits.** Both comments say "every chunk places one fragment on each node" — true for three nodes only. Four 500 GiB nodes show 1000 GiB instead of 1333. Not a data-path change; no decision needed. **Verify while there:** what a PUT does when exactly one stripe member answers `EFS_ERR_QUOTA` (`put_fragments_parallel_once`: `quota_errors >= 2` → QUOTA, `acks >= 2` → OK) — if the chunk publishes with two fragments, a full node creates protection debt silently ([product-gaps](product-gaps.md) §1.2); if `reroute_down_fragments` moves it, say so in [the failure-tolerance table](../how-it-works/failure-tolerance.md). **Answered Oct 24 (B5, [evidence](../status/2026-10/b-geometry-capacity-20261024.md)):** it published with two fragments (silent debt); now a QUOTA refusal is never a degraded acknowledgement: the object is placed again on a member that is neither down nor full, or the write fails ENOSPC; [failure-tolerance](../how-it-works/failure-tolerance.md) says so


## W27 · REPORT identity from the staging table (queue row 0b)

**Closed on NUC acceptance (Oct 7):** both initial and STALE-rebuilt REPORTs
share an explicit successful-local-PUT ownership predicate. The earlier claim
that nonzero staging nodes still authorize publication was stale: `3a1b4a52`
already removed it. `5d26932e` consolidates that guard, tests rejection despite
nonzero observed nodes while retaining genuine dirty ownership, and makes the
rate-limited miss counter race-free. The diagnostic now says rejection rather
than claiming a staging mapping was published. A 2048-file fsync/close tree
verifies cold with zero identity misses and passes physical GC/restart and full
POSIX. See [next-five ledger](../status/2026-10/next-five-gates-20261007.md).

**Oct 6 drain follow-up:** `febc55e5` distinguishes a phantom span-only
staging-row mark from actual local ownership before requeuing a missing PUT
identity. The old zero-node branch requeued indefinitely and blocked clean
stop even after all data tests passed. Both report construction paths now
retain dirty/stalled/pinned/unreported local cache work, but drop an ownership-
free mark. NUC full posix2 64/64 and both fresh client clean stops PASS. The
nonzero-node staging-identity fallback remains; this is not a complete W27 close.

**W27 · REPORT identity from the staging table**

**Follow-up steps.** (a) find the path that leaves a dirty chunk with neither a putid nor a dcache object (`write.c:1103`: putid table eviction, reclaim after `b6c1712d`'s pin release, or an irec-only threshold REPORT); one traced ecopy of a small-file tree on an idle cluster; (b) rerun on the current client first — if `putid miss` is 0 there, record and close; (c) only if (a) names the cause: a chunk with no PUT of ours is not ours to publish (keep dirty, replay from the row), as the `fragment_nodes[0] == 0` branch already does for span-only rows

**Evidence and limits.** ≥ 9016 recs (`n=8812…9016` in the last rate-limited second, all `ci=0`) reported with a mapping that "may be the server's row, not this client's PUT" — the Sep 30 (gen, off, len) / conflated-table class that lost ior-hard records. Forbidden: silencing the line, or "committing" such a rec client-side


## W43 · truncate/O_TRUNC of a file with > 32 chunks in a lane is a silent no-op (queue row 0g)

**Removed from devel October 16, 2026:** the staged D25 logical resize (PREPARE kind 9, the resize capture/execute path). PREPARE kind 9 stays reserved and is refused; oversized truncate keeps its explicit failure. The code is preserved at tag `archive/experimental-group-a-20261016`; the text below is the record up to that point.

**Current checkpoint (Oct 7):** the original silent-success bug is historical.
Explicit failure is implemented; `3a1b4a52` also makes oversized legacy truncate
reject atomically, preserving all fragment references on capacity failure
(`tests/test_meta_apply.c` covers the refusal). D25 logical resize/public FUSE
activation and the named live acceptance gates remain open. The heading is
retained for existing links; the following dated observations describe earlier
builds, not a new finding that current truncate silently succeeds.

**W43 · `truncate`/`O_TRUNC` of a file with > 32 chunks in a lane is a silent no-op; the apply answers OK on NOMEM** (Oct 1 22:00Z review, §1b). **Steps b and c IN TREE Oct 2** (the truncate now FAILS with EIO instead of lying; `tests/stress/truncate_big.sh`); step a is **D25, decided and revised Oct 2** (logical truncation + background reclamation), step d follows it

**Follow-up steps.** (a) **D25 (decided):** the fence entry sets epoch + size, the reaper reclaims; (b) mechanical regardless of D25: `apply_truncate_cmd` / `apply_lane_fence_cmd` put the apply's rc on the ring instead of `EFS_OK`, so SETATTR fails (EIO/EBUSY, W16 mapping) rather than lying; (c) repro + gate: `dd bs=1M count=10 conv=fsync` of a non-zero source onto an existing 1 GiB file, then `stat` (size 10 MiB), `md5sum` (the new bytes), `efs-mgmt raft-getchunks` on chunk 100 (gone); same with a 300 MiB file (every lane > 32 chunks) and with different content; add it to posix (`truncate_big_*`) and posix_persist; (d) then the apply drains per D25 and `apply truncate rc=` never appears in `efsd.log` during the 16× dd

**Evidence and limits.** servers `efsd.log` 20:56:41–43: `apply truncate rc=-2` ×16 inodes on every replica, `apply lane-fence rc=-2` ×661; client `slow-ok type=63 … status=0`; all 34 REPORTs `skip=8192 push_ms=0`. `TRUNC_IT_CAP` = 64 + 1 + 64×32×2 + 3, `efs_meta_apply_lane_fence` `it[1+32+32]`; `trunc_del_cb` → NOMEM at the 33rd chunk of a lane. Forbidden: raising the cap (a 1 TB file is 8192 chunks per lane); deleting chunk rows from the handler thread outside the entry; returning OK for an apply that wrote nothing



**Plan row 1 (in tree).** `apply_truncate_cmd` / `apply_lane_fence_cmd` return the apply's rc as the ring verdict (both on `host_apply`'s ring-only list, so a failed apply never halts the log); SETATTR surfaces EIO (W16 mapping) Gate: `tests/stress/truncate_big.sh` exits 3 (`TRUNC_ERR`, file unchanged) until D25, never 1 (a lie).

**Plan row 3 (in tree).** repro + gate for big-file truncate: `dd bs=1M count=10 conv=fsync` onto an existing 1 GiB and a 300 MiB file, same and different content, plus `truncate -s 0`; `stat`, `md5sum` through `iflag=direct`, `raft-getchunks` on chunk 100 Gate: exit 3 = truncate refused and file unchanged (today); exit 0 = all four PASS (after D25); exit 1 = a lie.

**Oct 6 note (nuc bare-metal cluster, posix `truncate_big_ftruncate_honest` / `truncate_big_o_trunc_honest`).** Two lane-spanning truncates in flight at once (the two tests at jobs ≥ 2) make the REFUSED file's subsequent reads fail with EIO for ~1 s while the lane settles; size and bytes stay intact and reads recover (solo runs are clean, verified 3/3 rounds). The tests are now `@serial` and `_verify_big_unchanged` retries reads through that window, so the lie gate is deterministic again. Whether the transient EIO is acceptable (vs EAGAIN/queued behind the in-flight truncate) is open — no bytes at risk, but an honest EIO on an intact file can still spook a reader that races a refused truncate.

## 0a · STALE replay that never converges (queue row 0a)

**STALE replay that never converges** (no W number; the earlier `W26` label here collided with the `fallocate` item)

**Oct 21: one cause found and fixed (C1 variant).** A cross-group lane's
stamp could fall behind the inode's `content_epoch`. Three paths caused it:
the external tail stub on an unregistered lane, a `LANE_FENCE` that skipped a
lane with no stamp, and an `ACTIVATE_LANE` racing the truncate's lane
snapshot. After that every publish on the lane captured the old epoch and the
REPORT precheck refused it silently (`why=authority`), until D27 stalled it
into EIO. The fix checks activation against the epoch, makes the truncate
BUSY on a lane registered since its snapshot, stamps absent lanes, and
registers the tail lane. Private C1-workload runs: unfixed 2 stalls and
11 EIO in 15 min; fixed 0 stalls and no publish EIO in 3 runs (~64 min); orcd-mini rerun NOTRUN (stopped at the user's request). Evidence:
[status page](../status/2026-10/w0a-lane-epoch-lag-20261021.md). Open:
- orcd-mini C1 rerun after deploy;
- whether the fstor007 and ior-hard captures below share this cause;
- the same-length read mismatch, probably the `4058d8141` defect (status page).

**Follow-up steps.** (a) identify ino 116202 on 19810 from a KV copy and compare its chunk row with what the classifier (`write.c:880–968`) would replay; (b) repro: eight `dd bs=1M` into one mount, SIGINT mid-write, client stop, `EFS_DCACHE_TRACE=1`; (c) mechanical: the unmount drain names the inos and rc it abandons, and a `report-stale` round that replays the same single chunk > 16 times logs ino/ci/row gen/verdict once; (d) **DECIDED Oct 2 03:50Z = D27** ([decisions table](../status/decisions.md)): detect non-progress as repeated STALE against the *same* server generation (a gen advance is contention), stop the loop, keep the dirty bytes pinned, errseq-style EIO on `fsync`/`fdatasync`/`flush` of that inode, `client.sh stop` refused while a stalled rec exists, forced teardown reports ino/ci/off/len/cause per rec. Spill (Oct 1 23:00Z) and drop-after-N (Oct 2 01:45Z) were both rejected. **D28 (ask):** loss on forced teardown as written policy vs server-held write intents. Note: 2768 rounds prove a stalled operation, not a content mismatch — (a) decides which

**Evidence and limits.** fstor007 Oct 1 00:05: 2768 rounds of `report-stale: chunks=1 … committed=0 replayed=1` and then `UNMOUNT DATA LOSS … rc=-14 after 60s`. Acknowledged writes were discarded; the log cannot say whose. Forbidden: widening the 60 s drain, dropping the STALE check, or publishing a rec the server rejected


## W44 · the group leader's GC frag pass scans the whole prefix every 1.2 s (queue row 0h)

**W44 · the group leader's GC frag pass scans the whole prefix every 1.2 s and is 80 % of the leader's `efsd` cycles** (Oct 1 22:00Z review, §1b). **Step a IN TREE Oct 2** (`gc-pass … fsegs= fkeys= ftomb=`); **D26 implemented Oct 4 (dev cluster)** — the per-anchor pending-GC watermark gates the scan (a 5120-record `rm` drained at ~514 records/pass, then no `gc-pass` line for 10 idle min; the recovery derive consumed the table's 19664 GC-prefix tombstones once at startup); the idle-hour reading on the live table is owed to 19810 (down), as is the raft-tail 99.7 % GC_ACK check

**Follow-up steps.** (a) count what one `host_gc_frag_pass` scan visits (`EFS_GC_DBG`, plus a per-scan key/segment counter on the `gc-pass` line) on the live table while idle; (b) if the 205 ms empty scan is the 50–54 L0 segments, that is D12/D13's file count — bring the number to the user (**D26**); if it is tombstones under the GC prefix, the fix is a per-anchor "GC records pending" watermark the apply maintains so an empty pass costs one get; (c) gate: idle leaders show no `gc-pass` line (> 5 ms) for 10 min, `md_latency.py` medians unchanged, a 10 GiB `rm` still drains at ≥ today's 140 records/s per group

**Evidence and limits.** fcstor003 `perf-pid.txt`: tid 1056219 79.7 % of 780 K samples, flat `__memcmp_avx2_movbe` 24.9 % + `merge_scan` 16.7 % + `kv_seg_iter_next` 4.1 % + `kv_msrc_advance` 2.8 %; `gc-pass ms=205 frag=205 reap=0` every 1.2 s from 20:11 to 20:56 with nothing to collect; `kv-compact: end … l0=54 l1=149` once per 7 min. Forbidden: a longer `GC_LOOP_MS` to hide it (the rm drain rate is already 78 min per 160 GiB); scanning from a handler thread


## 0m · parent directory mtime/ctime must bump on entry create/unlink/rename/link (queue row 0m)

**Acceptance update, Oct 7.** Final NUC raw TSVs show all seven directory-time
tests and `peer_dir_mtime_bump_visible` passing on `128f6b7d`; this supersedes
the 6/7 single-client and peer-gate-pending statements below. The row is archived
as accepted on that build. [Raw evidence](../archive/queue-review-20261007-round2.md).


**Parent directory mtime/ctime must bump on entry create/unlink/rename/link/mkdir/rmdir — POSIX, and ruled a bug if missing (user, Oct 6 2026: "EFS is as much as possible POSIX compliant").** The open "bug vs. intended" question is closed: intended = POSIX.

**Status (Oct 6).** Code audit: the apply implements the bump for all six entry ops — create (`efs_meta_apply_create_file_op`), mkdir, unlink, link, rename (src and dst parents via `stamp_dir_items`), rmdir. A LOCAL directory's times ride the parent row in the same atomic batch; a HASHED directory's live in the dentry shard's dir lane (`dir_lane_stamp`, §7.4); `efs_meta_apply_getattr` reduces the `used_shards` lanes for a spread directory. **Unverified end-to-end:** client-side visibility (the getattr path, dcache, the 0j memo window) — the tests below are the arbiter, and a failure is a bug. **Gate ran Oct 6 (nuc bare-metal 3-node loopback cluster):** create/unlink/mkdir/rmdir/link and same-dir rename all bump same-client (posix `dir_times_*` 6/7 after the test-wait fix below); the only failure is `dir_times_rename`'s cross-dir dst parent — localized to the renaming client's attr invalidation and filed as **W57**. Note the Oct 5 session's `dir_times_bump_on_child_mutation` (posix) was added as a *failing* gate on the Oct 5 build — since the apply is verified correct, a same-client failure localizes the bug to the client's directory attr path (0j-adjacent).

**Tests in tree Oct 6.** posix: `dir_times_create`, `dir_times_unlink`, `dir_times_mkdir_rmdir`, `dir_times_rename` (same-dir and cross-dir, both parents), `dir_times_link`, `dir_times_write_no_bump` (the negative: content writes never touch the directory). posix2: `peer_dir_mtime_bump_visible` (A creates, B sees the directory's mtime+ctime advance). Every re-stat waits a full wall-clock second (the original 0.06 s — meant only to sit outside the 50 ms lookup-memo window, 0j — could not see a legitimate bump: creation rows show whole-second granularity, and on a fast loopback cluster the mutation lands in the same second as the baseline; 1 s crosses a boundary under any client/server clock offset).

**Follow-up steps.** run both suites on a live cluster; if a `dir_times_*` test fails, the failing op's stamp path (above) is the suspect; if only the posix2 test fails, look at the peer's getattr reduction or the client's directory attr caching. The spread-directory case (≥ `EFS_DIR_SPREAD_MIN` = 65536 entries) is not covered by these tests — add it when a spread-dir fixture exists.

**Forbidden.** declaring the bump "intended to be absent" to avoid the cross-shard stamp — §7.4 already solved that with dir lanes.


## W57 · cross-directory rename never refreshes the dst parent's attrs on the renaming client (queue row 0n)

**Oct 6 fix:** `f8fef814` refreshes both parents after committed rename, updates cached directory attrs from authoritative rows, and prevents dirty namespace state from overlaying stale directory attrs. The existing directory LOOKUP shortcut remains. NUC full POSIX jobs=4/jobs=1 and full posix2 PASS, including cross-directory parent-time phases.

**W57 · after any cross-directory rename (`mv a/f b/f`), the renaming FUSE client keeps serving the DST parent directory's pre-rename attributes indefinitely — mtime/ctime still show the pre-rename value ≥ 25 s later, a readdir of the dst parent does not refresh them, only another mount shows the truth — while the server stamps BOTH parents correctly (verified from a second mount on the same cluster: ns-resolution bumps). With a SIBLING layout (`a/f → b/f`, no shared ancestors) the SRC parent goes stale as well; with a parent→child layout (`d/f → d/sub/f`) the src parent survives because it is an ancestor of the dst path and gets refreshed along it (Oct 6 2026, nuc bare-metal 3-node loopback cluster, build `4e4c10ff-dirty`). This is the same-client failure 0m predicted would localize to the client's directory attr path.**

**Follow-up steps.** (a) fix: the rename reply/local-apply path must invalidate (or restamp) the client's attr state for BOTH parent inos, including when the dst parent is not on the source path — today only the components along the two rename paths are refreshed and the dst parent's dir-lane-reduced GETATTR row is never re-fetched; (b) audit `link(2)` into an already-statted directory for the same gap (`dir_times_link` passes, so likely clean — confirm in code); (c) gate: IN TREE Oct 6 — `tests/posix/posix_suite.py` `dir_times_rename` cross-dir phases (parent→child dst-parent check and sibling src+dst checks, each with a 0.1 s post-rename wait to sit outside the 50 ms rename-reply memo; both FAIL on the Oct 6 build) — then full posix jobs=4 and jobs=1 after the fix

**Evidence and limits.** nuc bare-metal cluster (3× efsd on loopback, efs-fuse mount): `dir_times_rename` fails on the dst-parent check with identical before/after ns values; a second mount on the same cluster shows the server bumping BOTH parents at ns resolution (e.g. `:55.641246728`) while the renaming mount still shows the pre-rename whole-second row 25 s later; a sibling-layout probe shows the src parent ALSO stale at +0.15 s and +2 s. Not the 0j 50 ms memo (persists ≥ 25 s); not `attr_timeout` (0 per 0j). Same-dir rename and the create/unlink/mkdir/rmdir/link bumps are all visible same-client (`dir_times_*` pass once the test waits cross a wall-clock second — creation rows were observed at whole-second granularity, so the old 0.06 s re-stat wait could not see a legitimate bump and failed spuriously on a fast cluster), i.e. the invalidation gap is specific to the rename's implicit dst parent (and a non-ancestor src parent). Forbidden: a time-based expiry that papers over the missed invalidation; routing every dir GETATTR through an extra RPC as the "fix" (0m's dir-lane reduction already makes the fresh answer cheap — the client just has to ask)


## W58 · open(O_EXCL) create answered EEXIST for a name the same client's own create just landed (queue row 0o)

**`open("xb")` on a never-before-used name raised `FileExistsError`** (user, Oct 6 2026, xorinox cluster, build `3d3f17c2-dirty`): `tiny_files.py --depth 4 --files-per-folder 100 --total 1000000 --workers 16 /mnt/efs/tiny_files7/` died at `folder_000231/…/file_000049.txt`.

**Analysis (Oct 6, evidence on the cluster).** The script is innocent by construction: every leaf path is namespaced by a unique `folder_index`, each leaf is written by exactly one task, each file index once — no duplicate path is generatable, and `open("xb")` failed at file 50 of 100 in that leaf. The filesystem state contradicts the verdict: `file_000049.txt` **exists** (ino 623812, created 05:17:31.319Z, **size 0** — the create landed, the write never happened because the caller got an error). Server logs: xefs1 `05:17:31.733Z raft-host: create parent=419012 name=file_000049.txt rc=-13` (BUSY) — after the successful apply; **no server ever logged rc=-17 (EEXIST) for anything in the run**. Client log: `05:17:32.459Z inode-rpc: slow-ok type=67 attempts=2 saw_busy=1 status=0 us=1173252` ×4 — concurrent creates each taking >1 s through BUSY. Chain: the create applied (05:17:31.319), a retry saw BUSY (.733), and the application ultimately received EEXIST — a verdict the server never logged, so it was either fabricated client-side or returned by a retry whose opid no longer matched its own recorded verdict (I16: a replay in the window returns the recorded verdict). BUSY on *unique-name* creates is itself new behavior on this build — the uncommitted D25 intent probes make plain creates contend.

**Follow-up steps.** (a) in the client create path, check that every retry of one logical create carries the *same* opid and that a post-BUSY retry re-probes the opid window before falling through to the name-exists check; (b) decide where the EEXIST was born — server name check on a new opid, or a client-side lookup fallback after an ambiguous verdict; (c) repro is cheap: rerun the same tiny_files command into a fresh dir under 16 workers — recurred within 23k files on Oct 6; (d) a posix2 or stress gate: parallel `open(O_CREAT|O_EXCL)` of unique names must never yield EEXIST.

**Forbidden.** "Fixing" it by having the client swallow EEXIST on create retries (that hides real EEXIST for genuinely existing names); treating BUSY as terminal.


## W59 · write(2) via FUSE fails ENOSPC with 156 GiB free — client cache-admission mapped to ENOSPC; the 8 MiB metadata budget never drains (queue row 0p)

**Oct 8 AMD follow-up:** AMD RXE whole-fixture 1 GiB stress initially OOMed during publication recovery. Commit `ec5e0387` lazily registers/reuses send slots while preserving 32-slot capacity. The same 256+64 MiB cache/drain settings now pass at 596.8 MiB whole-fixture peak with zero OOM events, retained sparse writes and same-mount recovery.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**Current status — closed (Oct 7 memory follow-up):** NUC direct/buffered
live publication failure plus physically exhausted recovery scratch passes
at 32+32 and production 256+64 MiB values inside a 1 GiB/no-swap cgroup.
Same-mount new admission, cold bytes, GC/restart/quota and zero OOM events
are verified. Earlier remaining-gate statements below are historical and
superseded by this closure. D27's broader recovery/timing is separate.
See the [closure ledger](../status/2026-10/memory-closure-20261007.md).

**Acceptance update (Oct 7, three-package round):** NUC direct/buffered
withheld-publication gates reach finite refusal, preserve the refused write
size, recover every accepted range on cold clients and drain physical GC.
Effective 32+32 MiB budgets and allocator drain exhaustion are checked.
Combined live reserve failure and small-host RSS acceptance remain owed.
See the [round ledger](../status/2026-10/three-package-gates-20261007.md).

**W59 · `dd bs=1M count=1024 conv=fsync` on a FUSE mount died on the FIRST write with `No space left on device` (0 bytes) while the export showed 156 GiB free and every node disk 85 GiB free (Oct 6 2026, xorinox cluster, xefsct1). Not a capacity problem: the client maps its internal write-cache budget exhaustion to ENOSPC, and one of the two budgets — the fixed 8 MiB dcache metadata pool — never drains, so once it pins at its cap every subsequent write on that mount fails ENOSPC until remount.**

**Local implementation (Oct 6, uncommitted; no deployment).** Admission now logs metadata live/reserved/cap/request plus the failing budget leg before reclaim. Under metadata pressure, scan linked heap entries under their shard locks and free only body-less, published entries eligible for reuse; stalled records, uncommitted object/sequence identities, pins, dirty-list members, reclaim claims and present-extra accounting remain protected. The existing 8 MiB cap stays enforced. Retry after read-cache and metadata trim, after each successful REPORT drain, and with eight 100 ms backoff waits for concurrent reservations/REPORTs to release capacity. Exhausted local admission returns EAGAIN; allocation failure returns ENOMEM. Local allocator admission now returns BUSY rather than QUOTA, separating it from backend verdicts; genuine backend QUOTA, including during pressure drain, remains ENOSPC. Code review corrects the original suggestion to remap every flush-returned QUOTA: the drain does not call request reservation, and its QUOTA originates from backend PUT/inode RPC verdicts. This bounds the additional admission backoff, not the duration of a blocking REPORT RPC.

**Validation.** The actual allocator/cache/FUSE admission harness saturates metadata at 8 MiB with zero live body bytes, reproduces rejected admission, then proves admission succeeds and metadata falls to precisely the two protected unresolved/stalled entries. Removing their protection releases the remaining charge. It also checks local congestion returns EAGAIN and genuine pressure-drain QUOTA remains ENOSPC without discarding accepted bytes. Local memory gates and ASan/UBSan pass, as do D27 runtime/fault/STALE, controlled-stop, fold, fence-view and REPORT-pressure regressions. Live gates remain open: rebuilt client process/remount, multi-GiB sequential writes followed by more writes on the same mount, and posix jobs=1. Do not close W59 from local tests alone.

**Follow-up ENOMEM (Oct 6, xefsct1; local fix uncommitted).** User deployed the first fix and `dd bs=1M count=10024 conv=fsync` failed after 251 MiB. Read-only inspection confirms the new `546f8647-dirty` client process, ~2 GiB available host RAM and `write_buf` failures without a preceding admission-pressure log; subsequent close/flush succeeds. The actual allocator regression reproduces a reservation violation: reserve the normal budget, allocate flush scratch from the drain reserve, then the admitted writer's fully credited allocation fails because allocation rechecks total live+reserved against the normal cap. Fully credited allocations now use the already enforced combined hard+drain bound; uncredited/partially credited ordinary allocations still use the normal bound. Neither configured bound is raised. The regression fills both budgets, proves the reserved allocations succeed and the next unreserved allocation fails, then verifies complete release. It fails before the fix and passes afterward; local memory and D27 recovery suites plus allocator/cache ASan/UBSan pass. `write_buf` failure logging now uses POSIX strerror/errno, correcting its former interpretation of `-ENOMEM` as EFS `NOTEMPTY`. Live causation is consistent with this reproduced race, but the same deployed dd and subsequent writes remain required to close the gate.

**Follow-up steps.** (a) **log first, then fix:** the `dcache-pressure` line (`efs_fuse.c:2799`) prints only body counters (live/reserved/backing/limit/request) — add `g_metadata`/`g_meta_reserved` and which admission leg failed, so the exhausted resource is visible on the next occurrence; (b) **errno semantics:** a server QUOTA verdict (cluster genuinely full) → ENOSPC; a client-local admission failure → block with bounded backoff, worst case ENOMEM/EAGAIN — never ENOSPC (the two sites: `efs_fuse.c:2815` flush-returned-QUOTA and `:2824` drains-exhausted); POSIX apps (dd, rsync, git) treat ENOSPC as fatal-full and abort a transfer that could have proceeded; (c) **metadata reclaim:** body-less dcache entries are kept per published chunk for report/CAS base (`write.c` `dcache_find_meta`; `dcache_keep_on_drop` blocks dropping the unreported) and chain nodes stay charged when reused ("Heap nodes remain charged when reused", `bufpool.c`), so `g_metadata` grows to a peak and never shrinks — release or evict body-less entries once their report has landed (cap per-slot chains; reclaim reported-clean entries in the pressure path), so the 8 MiB cap cannot pin; (d) **relation to mem1** (sparse writes bypass reclaim; admission hard bound — in tree): mem1 bounds the body side; W59's metadata cap is the remaining leg — confirm the mem1 implementation does not already reclaim these entries; (e) **gate:** repro loop — a multi-GiB sequential dd through one FUSE mount (thousands of 128 KiB chunk entries), then keep writing while `df` shows free space: after the fix no ENOSPC; plus posix jobs=1 regression

**Evidence and limits.** xorinox 3-node libvirt cluster, xefsct1 FUSE mount, Oct 6 2026. Symptom: `dd if=/dev/urandom of=/mnt/efs/002.dat bs=1M count=1024 status=progress conv=fsync` → `No space left on device`, 0+0 records. Capacity checks all green: `df -h /mnt/efs` = 200G total / 45G used / 156G avail; `/data1` on xefs1-3 = 112G with 85G avail each, inodes 2%; no `nospc` in any efsd log. Client log `/mnt/efs-fuse-efs.log` shows two regimes. **(1) 06:16–06:18Z, genuine transient pressure:** `dcache-pressure live=266993664 reserved=0 backing=301989888 limit=335544320 request=1572864` in a minutes-long storm — live pinned at 254.6 MiB so `g_live + g_reserved > g_hard − bytes` (266862592), failing the byte leg (`bufpool.c:93`) — while `inode-rpc: slow-ok type=67` (= `EFS_MSG_REPORT_CHUNKS`) took 5.2 s with `saw_busy=1`: the server answered REPORT with BUSY, drains could not keep up, the 16 pressure-drain rounds were insufficient → `-ENOSPC`. Real congestion, wrong errno. **(2) 06:26Z, the dd, permanent failure:** `dcache-pressure live=0 reserved=0 backing=301989888 limit=335544320 request=5242880` — cache EMPTY, yet a 5 MiB admission fails. The byte leg provably passes (0 ≤ 256 MiB − 5 MiB); per-thread credits are clean (reserved=0); the only remaining leg is metadata (`g_metadata + g_meta_reserved ≤ 8 MiB − metadata`, `bufpool.c:94-95`) → `g_metadata` pinned at the 8 MiB cap. backing=301989888 is NOT a leak: 9 warm slabs × SLAB_BYTES (256 × 128 KiB = 32 MiB) that stay registered for process lifetime by design, and slab bytes do not count against admission. Arithmetic checks out: chunk size 128 KiB → a 1 MiB dd write = 8 chunks + 2 guard = 10 → request `10 × 4 × 128 KiB = 5242880`, metadata `10 × 1024`; the drain loop finds no dirty ino (live=0, `efs_dcache_pressure_ino` → 0, break) → `-ENOSPC` at `efs_fuse.c:2824`. Persistence: identical failures minutes apart on an idle cluster — a pinned counter, not congestion. The mount had accumulated entries over its lifetime (≈45 GiB written into the export earlier; posix 2client runs on xefsct1/2). Red herring: the user's first `dd bs=1m` failed on coreutils argument parsing (lowercase `m`), unrelated. Forbidden: returning ENOSPC for any client-local budget condition; raising the 8 MiB cap (or `EFS_DCACHE_HARD_BYTES`) as "the fix" without metadata reclaim; a time-based expiry that papers over the missing release

**Confirmation (Oct 6, nuc bare-metal cluster — second independent site, user-reported).** posix suite `/data1/efs/logs/posix-20261006-023609.tsv` (mnt=/data1/efs/mnt): **183/217 FAIL, 180 of them `Errno 28`**, starting with the very first write test (`basic_write_read`); `basic_empty_file` (no write) passes. The export is essentially EMPTY (`df -h /data1/efs/mnt` = 200G total, 4.2M used) and the data disk has 731 GiB free. Fuse log `/data1/efs/efs-fuse-mnt.log` (413 `dcache-pressure` lines) replays both regimes: 04:06–04:10Z genuine byte pressure (live 247–263 MiB during heavy write tests); the 05:03Z and 06:05Z suites still pass 214/217 with zero ENOSPC; from **06:18:15Z** the signature flips to `live=2883584 reserved=0 request=1572864` — 2.75 MiB live, the byte leg trivially passes, only the metadata leg can fail — and the 06:18Z suite fails 172 tests ENOSPC, the 06:36Z suite 180. Once pinned it never recovers (two suites 18 min apart, idle cluster). Rules out anything specific to the libvirt VMs or to a filled export: the budget accumulates over the mount's lifetime across suite runs, then bricks writes permanently.


## W60 · a concurrent sequential reader's prefetch queue can park the entire read-side body budget; demand reads then fail NOMEM, surfaced as EIO (queue row 0q)

**Current status (Oct 9): CLOSED.** The user accepts AMD direct-I/O/TCP
mixed-tree coverage in place of the historically named Xorinox deployment gate.
2000 tiny files and four 128 MiB files verify under concurrent prefetch with
32 MiB normal/32 MiB drain budgets; zero failures, core212/212, peer64/64 and
cold physical GC pass. [Evidence](../../results/measure/20261009-w60-amd-tree/README.md).
Historical gates below are superseded for closure; optional diagnostics and
sub-chunk charging remain enhancements, not outstanding W60 correctness gates.


**W60 · `rg --hidden --no-ignore --stats 'search text' /mnt/efs/` on xefsct1 (Oct 6 2026, xorinox cluster, build `b4a75492-dirty`) emitted thousands of `Input/output error (os error 5)` on tiny files (`tiny_files*/folder_*/level_4/*.txt`) while all three efsd logged zero errors. The client log holds 19,112 `efs-fuse read: out of memory (efs_rc=-2)` lines between 21:58:16Z and 22:57:01Z (per-10-min: 950, 6433, 4879, 2085, 1665, 1704, 1396 — onset ~40 min into the scan, decay as rg moved off the large files). The EIO is `efs_fuse_read_ino` mapping any `efs_client_read` error to -EIO while the log keeps the real code (`efs_fuse.c:2166-2169`). Root cause established by controlled A/B reproduction (below): queued prefetch buffers can hold the full 256 MiB read-side body budget, and the demand-read scratch allocation has no trim/wait/retry — best-effort readahead starves real reads.**

**Mechanism (code).** The shared body pool (`bufpool.c`) admits demand reads only up to `EFS_DCACHE_HARD_BYTES` (default 256 MiB; the 64 MiB drain reserve is write/drain-only — `efs_buf_alloc` uses `g_hard` without a full reservation or drain context) and charges every buffer a minimum of one chunk (`buf_charge`, 128 KiB — a 3-byte file costs a full slot). A sequential reader arms prefetch after two in-order reads (`t_seq_run >= 2`, `read.c:1725-1732`); `prefetch_ahead` (`read.c:1508-1553`) allocates one pool buffer per queued chunk (`:1536`) into the GET pool, which queues up to `GET_POOL_QDEPTH=32` × `GET_POOL_N=64` (`:1194-1204`) = 2048 jobs ≈ 256 MiB — 100% of the read budget. Prefetch's own alloc failure is silent (`:1537-1539`). Any non-chunk-aligned read (every sub-chunk tiny file, every tail) needs a scratch buffer at `read.c:1797` and fails `EFS_ERR_NOMEM` (`:1802`) with no recovery — unlike the write path, which trims the read cache, drains and retries (`fuse_write_admit`, `efs_fuse.c:2900-2978`, the only `efs_rdcache_trim` caller). The log line blames the victim; the culprit is invisible.

**Reproduction (controlled A/B, Oct 6, xefsct1).** Throwaway second mount of the same cluster with `EFS_DCACHE_HARD_BYTES=33554432 EFS_DCACHE_DRAIN_BYTES=33554432` (64 MiB total = 512 chunk buffers): tiny-file loop alone (`head -c 4` × 3000 files of `tiny_files9`) → **0/3000 failed**; same loop with `cat 001.dat > /dev/null` (10 GiB sequential) concurrently → **2000/2000 failed**, first failure on file #1, 2000 NOMEM lines. Ruled out by measurement: kernel OOM (none in the window), staging-table cap (no `EFS_CLIENT_META_MB` line), rdcache body accumulation (reads leave the pool empty when no sequential reader runs), chunk-size geometry (128 KiB, confirmed by the `request=5242880` admission arithmetic). Full write-up with evidence: [fuse-memory.md](../status/archive/fuse-memory.md) §"Read-path ENOMEM storm".

**Follow-up steps.** (a) read-path backpressure: on scratch-alloc failure, trim clean unpinned rdcache bodies and wait briefly (bounded), mirroring `fuse_write_admit`, instead of failing the read; (b) prefetch admission watermark: best-effort prefetch must never consume the last of the budget — skip submission when live+reserved exceeds a fraction of `g_hard`, and/or cap queued prefetch bytes well below the demand budget; (c) distinct log lines for prefetch-drop vs demand-read failure (the single `read: out of memory` line hides the pressure direction); (d) consider sub-chunk body charging so tiny-file reads do not pay a full 128 KiB slot; (e) gate: the 64 MiB A/B must flip to 0/2000 with the sequential reader running, and a full-root `rg` over the xorinox tree (four ~10 GiB `00*.dat` + `tiny_files2..9`) must complete with zero `efs_rc=-2` lines. Cousin of W59's errno semantics: W59 maps client-local write admission to ENOSPC, W60 maps read admission to EIO — both should be backpressure, not terminal errors.

**Forbidden.** Raising `EFS_DCACHE_HARD_BYTES` (or shrinking the GET queue) as "the fix" — that moves the onset, the starvation remains; disabling or serializing prefetch (it carries sequential throughput — DIO arrives as 128 KiB requests, see the Oct 1 read review); an unbounded retry spin on the demand path.


**Implementation and NUC gate (Oct 6).** `73ce8aaa` adds atomic half-budget
speculative/cache-body admission and clean-cache trim plus bounded demand
retry. Same four-node NUC cluster, same 32 MiB normal + 32 MiB drain budget,
same 512 MiB sequential fixture and 2000 tiny files: pre-fix read/allocator
code **2000/2000 failed**, fixed code **0/2000 failed**, zero read-NOMEM log
lines. Concurrent admission, credit/drain protection and pending/pin ownership
regressions pass. Xorinox full-tree acceptance and optional diagnostics/
sub-chunk charging remain follow-ups.

#### Plan after the Oct 1 22:00Z review — what runs without a decision, what is asked

Tie-break for every row, in this order: **no lost or misreported bytes
→ fewest surprises for a user → speed.** Effort: quick = hours, medium
= 1–2 days plus gate, long = days or a wipe. Source: the §1b 22:00Z
block and `~/orcd/scratch/efs/perf/efs-mount/server-2056/`.

**Runs without the user (take in this order; one cluster roll covers
the quick ones).** Each row is a queue item; the W number is binding.

## W48 · four of the 16 dd streams ended early — INVESTIGATE (plan row 12)

**W48 · four of the 16 dd streams ended early — INVESTIGATE (Oct 2 05:30Z; not an implementation)**

**What.** nodeids 0x36f2e / 0x3df2e / 0x41f2e / 0x3cf2e stopped at 5234 / 4498 / 4151 / 3670 MiB between 04:04:17 and 04:04:48Z with a normal FLUSH and no error reply in the FUSE trace (`results/measure/20261002-040242-dd16x10g-review/client/ana-fuse-early-stop.txt`)

**Effort.** quick

**Gate.** the four dd's exit status, signal, stderr and byte counts from the user's harness dir; if EIO/ENOSPC, the server log at that second and the client `inode-rpc` lines name the cause — W42 is a candidate, not a conclusion; if a timeout/kill, close the item


## W52 · a REPORT after thousands of O_APPEND writes answers after > 30 s (plan row 15)

**Oct 22 K15 (`devel-k15`):** shape A is in tree (`32b472c5b`: one
`APPEND_CATCHUP` proposal per REPORT); K15 changes no W52 code. A new live gate,
`tests/live/append_failover.py`, checks 4 KiB records from several writers,
the final fsync within the 30 s REPORT bound, no type-67 receive retry, and
exact-once warm/peer/cold bytes. The exact 20k gate and the before/after A/B
are **NOTRUN**. One efs3 attempt was stopped at 1,640 records: rate fell
1.57 to 0.3 records/s, and one APPEND_RESERVE exceeded 30 s during a transaction
recovery. A node9901 attempt was stopped by direction at 6,535 records with
zero REPORT retries. The current client publishes every 32 writes or 1 s, so
no REPORT carries thousands of reservations.
[K15 evidence](../status/2026-10/k15-w52-w64-20261022.md).

**Oct 11 follow-up candidate:** REPORT now submits one inode-group
`APPEND_CATCHUP` proposal for every caught-up reservation, then waits for a
separate guarded lane-barrier retirement transaction before replying. No
per-reservation completion loop remains. The existing atomic scope bounds the
admitted backlog at 32,766; concurrent growth refuses before mutation for
recapture. Actual-KV 20k/maximum-count, atomic-scope rollback, session/fencing,
partial publication and cold/lost-COMMIT regressions pass on NUC. The full native
suites passed for the initial matched builds. Release coordination then found
that command tag 45 collides with a reserved tag; APPEND_CATCHUP is reassigned to
52 before any NUC admission. Both corrected-tag native suites pass.
Direct/buffered live, deployed 20k and cold gates remain pending. All voters must
support the new log command; no timeout or durability guarantee is relaxed.
[Implementation and acceptance ledger](../status/2026-10/nuc-w52-w97-resume-20261011.md).

**Oct 11 client feedback fix:** `f52cd2dd` starts append burst age after
successful publication. Previously a flush exceeding one second immediately
expired its successor and collapsed batching toward one write per REPORT.
Failed drains now retry before new admission. The actual-function regression
passes and fails under the old timing behavior. No RPC budget or durability
barrier is widened. The complete Linux native suite passes after retained
documentation-fixture failures are repaired without changing the core. The
full direct and buffered live suites pass, each with POSIX 216/216, peer
67/67, 2,000 exact 4 KiB records, final fsync and cold bytes. Direct writes
take 169.046 seconds; buffered writes take 164.413 seconds. The unchanged
accepted images are installed after a retained startup BUSY and read-only
readiness retry verifying all prior samples. The separate preserved-store
20k/cold gates remain pending;
the earlier candidate's corrected direct fixture times out and is not installed.

**Oct 11 continuation:** `4afc063c` shares one guarded completion transaction
across up to eight reservations, shrinking to the unchanged per-shard image
bound when needed. Actual transaction/cold recovery/session-fencing/gap and
host fallback regressions pass. Full new-build/live performance acceptance and
the agreed all-caught-up single proposal remain open.
[Continuation ledger](../status/2026-10/nuc-w52-w97-resume-20261011.md).

**Oct 11 NUC partial optimization:** guarded per-reservation REPORT completion
PREPARE operations share the existing bounded pipeline after owner/inode guards.
Every applied verdict is checked before COMMIT; refusal cleanup remains durable.
The actual-loop regression fails on the old synchronous loop. Matched controls
pass all four 400-record ABBA peer/cold/fsync cells, with no sustained write
gain established. Both 20,000-record runs decline and are cleanly stopped as
incomplete. The exact long gate remains open. The accepted
single-proposal completion of all caught-up reservations remains open; this
smaller pipeline is not that implementation.
[Integration ledger](../status/2026-10/devel-nuc-integration-20261011.md).

**Implementation check, Oct 7.** Approved shape A is still pending:
`host_resolve_caught_up()` loops over each eligible reservation and calls
`host_propose_wait()` separately. The ordinary append POSIX/concurrency
passes do not prove the agreed one-batch proposal gate. No batching
implementation or new acceptance is claimed by this review.


**W52 · a REPORT after thousands of O_APPEND writes answers after > 30 s — NEW Oct 2 13:45Z (both builds); DECIDED Oct 5 2026 (user): fix shape A — one batched proposal for all caught-up reservations before the reply**

**What.** `host_resolve_caught_up` (raft_host.c, after the `report-split` line, before `set_inode_rc`) runs one serial `host_propose_wait` per OPEN reservation at/below the published size — N appends = N proposals before the reply. Client: `inode-rpc: retry type=67 why=recv rc=-6 recv_ms=30312`, byte-identical resend, server `skip=all`, dd `fsync: I/O error`; the published size lags (completed prefix) then converges. ~5 ms per O_APPEND write. fcstor004 `report-split nrec=1133` 06:03:30Z then `skip=1133` 06:04:01Z (old build); `nrec=625` ×3 at 06:06:45/07:15/07:46Z (P1 build) — `results/measure/20261002-060052-p1-d23-w41/SUMMARY.txt` §5

**Effort.** medium

**Gate.** the shape question was brought to the user Oct 5 2026 — decided: **shape A, batch all caught-up reservations into one raft proposal before the REPORT reply** (not per-reservation serial `host_propose_wait`, not resolve-after-reply); gate = `tests/measure/append_gate` 20 000 × 4 KiB O_APPEND then fsync returns 0 and the size is exact. Forbidden: widening the client's REPORT timeout


## W53 · W41's create/close-storm tail under concurrent big writers — INVESTIGATE (plan row 16)

**W53 · W41's create/close-storm tail under concurrent big writers — INVESTIGATE, then user decides keep/revert (Oct 2 13:45Z)**

**What.** same host fcstor010, old → P1 build: 4 × 8 GiB dd wall 9.70 → 8.30/8.37 s, storm p50 4.9 → 3.8/5.5 ms, **p99 37.2 → 100.7/121.6 ms, max 52.8 → 277/217 ms**; the P1.2 gate said p99 ≤ 51 ms. fcstor008 passes 2–5: p99 66–128 ms (`…p1-d23-w41/SUMMARY.txt` §4, `wedge-*-fcstor010*.txt`)

**Effort.** quick

**Gate.** per slow close: time in its own REPORT RPC vs in a client lock (`EFS_DCACHE_TRACE=1` `report` lines + a server `report-split` for the small inode); if the RPC is the whole wait, it is the small proposal queued behind the pool's 8192-record batch applies on the server (then the remedy is D30 territory or a smaller D24 batch — ask); if client-side, name the lock. Not a fix without the table


## W50 · the repeating GC record set — CLOSED (plan row 13)

**Performance-plan row P2.1 — CLOSED.** Status: **CLOSED 14:57Z** — not stuck; `…w50-gcdbg/SUMMARY.txt` What (as run): one `EFS_GC_DBG=1` pass: identities, delete verdicts, ACK flush rc Result: table: all del/flush rc=0, 0 consecutive-pass repeats; `ex=(nil)` skip documented separately Forbidden: naming a cause from counts.

**W50 · the repeating GC record set — INVESTIGATE (Oct 2 05:30Z)**

**What.** `gc-frag group=0 scans=1 records=126 ms=428` identical for minutes on the group-0 leader after the dd (`fcstor003/ana-log.txt`)

**Effort.** quick

**Gate.** one pass with `EFS_GC_DBG=1`: the 126 record identities, each fragment delete's verdict per node, and whether a GC_ACK for them committed; identical counts alone prove nothing — only a record seen in two passes with a non-OK delete verdict and no ack is "stuck"


## W51 · what the follower apply lag is made of — CLOSED (plan row 14)

**Performance-plan row P2.4 — CLOSED.** Status: **DONE 14:38Z** — table only; `…w51/SUMMARY.txt` What (as run): 144 apply-sleep episodes from the P0.2 file Result: compact-overlap 47, small-gap 89, lag-gap 0; D30 was subsequently accepted Oct 8 as bounded pre-proposal admission and replica-aware pacing; see the decision register. The historical measurement does not prove pressure acceptance.

**W51 · what the follower apply lag is made of — INVESTIGATE (Oct 2 05:30Z)**

**What.** `apply-sleep` 20–400 ms and `fail=wait/-13` REPORTs on fcstor004/005 during the 16× write while `kv-compact` ran 3–5 s merges

**Effort.** medium

**Gate.** on the private cluster or 19810 with `--perf --strace` on one follower: per `apply-sleep` episode, was the pump blocked on `l->mu` / the compactor (lock blocking), inside `efs_meta_apply_*` (slow application), or idle waiting for AppendEntries (transport)? One table, one episode class per row; D30 is decided only on that table. Raw material so far: `p0-x16/apply-sleep-compact-gc.txt` (144 episodes, 20–34 ms), fcstor006 `apply_max` 100–160 ms during the 8192-record REPORT applies 06:01–06:08Z, the 12:54Z `l0=143` compaction storm (P1 gate pass 4, dd fsync tails 5.4–6.4 s)


## Single-node storage bench `efsd --bench` — ASKED Oct 2 2026 (user). Queue position: after W41 / D23 / D17 / D26 in "Plan after the Oct 1 22:00Z review"; its number decides the fragment layout, W40 and zero-copy receive.

**CLI relocation (Oct 6 2026).** Local `data|meta` modes moved to
`efs-bench --bench`, reusing the same storage backends without daemon/network
startup. `efsd --bench` is removed. The original Oct 5 results below keep their
historical command labels; future measurements use `efs-bench`. See
[local usage](../how-it-works/performance.md#local-storage-benchmarks).

**Status (Oct 5 2026).** **Tool in tree + gated (dev cluster): 16 unit suites PASS.** `efsd --bench data|meta` as specified below (fio ceilings in the same log, store + writer pool exactly as the handlers drive them, paths × QD 1/16/64/256 ladders with exact p50/p99, iostats cross-check, diskstats util, `--perf` top symbols; the old pwrite loop is deleted). First numbers measured on efs1 (dev VM, one virtio disk — not an fcstor node): `results/measure/20261005-045140-p3-benches/SUMMARY.txt`. Write ≈ 82 % of the single-disk fio ceiling at QD16 with the disk at 82–99 % util (the engine reaches the disk's limit on this host); meta sits exactly on the fsync wall (27 puts/s QD1 = fio wsync4k, batch32 ×32). **Owed:** the 1→6 real-NVMe curve on a named fcstor host — the dev VM's six roots share one device, so the path-scaling question the plan asks is not answered by this run.

**Current checkpoint (Oct 7):** production-backend tools are implemented;
corrected latency/window and metadata validation checkpoints are indexed in
[queue row P3](../status/work-queue.md#1a-the-work-queue). The named fcstor six-NVMe
curve and two-host client ladder remain owed. The original design/evidence below
is retained as history: its old “what exists” pwrite-loop description and
“what to add” instructions are not a claim that the current tool is missing.
Use `efs-bench --bench` for local storage measurements.

**Why this goes before the client tests (Oct 1 04:50Z).** The cluster write wall is ~2.5–2.8 GB/s logical with nine clients (`results/measure/20260928-134637-dd-prof-r5b`): ×1.5 for 2+1 EC ≈ 4.2 GB/s of 64 KiB fragments ≈ **16 K fragment writes/s per server**, each a file create plus an `O_DIRECT` write on XFS. That is an ordinary filesystem-metadata rate, not the 16.7–21.4 GB/s the `results/nvme/` fio shape measures, and only a bench that calls the fragment store the way the PUT handler does can say whether it is the number. Same for metadata: 4.6 kIOPS mdtest-easy-write across two groups against a 0.4 ms Raft-log `fsync` is an inference that the disk is not the limit; `--bench-meta` makes it a measurement. The bench needs no cluster, no clients, no quorum, no network, no wipe, and none of the things that have confused every cluster measurement (strace on the daemon, elections, a dead mount). **What it will not find:** the ~1 GB/s single-client wall — every client profile shows the server near idle; that one needs the client-side ladder (04:30Z §1b block: one dd, Little's law on one reclaim thread, then a `/dev/shm` private cluster), which comes after this.

**What.** One server, its six NVMe, the code `efsd` already uses, driven until the disk is the limit. Two workloads: data-fragment read and write, and metadata read and write (KV segments, the KV WAL, the Raft log — metadata is not an EC fragment). The same run records the hot path, so the next edit is the symbol that is on CPU while the disk is not full.

**What exists.** `efsd --bench <path>` (`src/server/bench_local.c`) `pwrite`s zeroed `EFS_FRAGMENT_SIZE` buffers into one `.efs-bench` file, rotating 1024 offsets, then deletes the dir. No `fsync`, no read, one path, and it never calls the fragment store, the writer pool, the KV, or the Raft log. That number is not a storage result. **Replace it; do not keep it as a second line next to the real one.** `results/nvme/` is the per-host ceiling (16.7–21.4 GB/s) and is the bar.

**What to add.**

1. **Ceiling, same host, first.** The `results/nvme/` fio numbers for that host are the ceiling; re-run only if the host is not in that dir. Four numbers: sequential write with the flush in the clock, sequential read, and the metadata shape (small synchronous writes, random reads of a segment block). Print them in the bench output. The engine run is judged against them.
2. **Data, through the engine.** `efsd --bench <kind> --storage <p1>[,<p2>,…]` — the same comma list `efsd` takes, so the bench runs on **1, 2, 3, … 6 paths from one invocation set** and the output shows how the engine scales from one drive to many (one drive at the fio ceiling and six at 1.3× is a serialization point in the writer pool or the store, not the disks). Kind `data`: call the fragment store and the writer pool exactly as the PUT handler does — fragment name, the probe/`path_hint` logic as shipped, create, `O_DIRECT` write of a **non-zero** payload, whatever `fsync` policy PUT applies, and the publish/rename step if the store has one — then read those fragments back the GET handler's way (`O_DIRECT`, so it is not the page cache). No cleaner path than production: the gap to fio is only meaningful if it is the engine's own.
3. **Report latency at fixed queue depth, not only GiB/s.** For each path count and for QD 1, 16, 64, 256 per path: fragment ops/s, p50/p99 latency per op, and aggregate GiB/s. A client has 16–32 chunks in flight; what it sees is the latency at that depth, and `in-flight × 64 KiB ÷ latency` on the server side either matches the 2.8 GB/s cluster number or does not. A GiB/s-only number at unlimited depth hides the problem the system actually has.
4. **Metadata, through the engine.** Kind `meta`, on `--meta-storage`. Drive `efs_kv_lsm_*` and `efs_raft_disk_*` with sync on (the simulator's `EFS_KV_LSM_NOSYNC` / `EFS_RAFT_DISK_NOSYNC` is the wrong tool): puts that cross the memtable and compact, Raft appends that `fsync` at QD 1 and batched, then point gets and a log reopen. Report MB/s, ops/s and p50/p99 next to the small-IO fio lines; include the compactor segment `fsync` time (the 100 ms mode of D11). Flush is in the clock; bytes must show up in `du`.
5. **Hot path, same process.** `--perf` on that run (attach or the existing efsd flag; do not start `efsd` under strace). One line in the bench output per run: the top symbols and whether the wall was disk (`iostat` util per device) or CPU. A change that moves neither the GiB/s nor that line is not a result.
6. **Where.** One fcstor, no quorum, no clients, no port 19810, no wipe. Bench dirs under the `/data1/0N/efs`-style paths of a node that is not serving 19810 are off limits while it serves; use an unused directory on the same devices or a node the user names. Screen on that host (`EFS_RUNNER=fcstor0NN.ib`). Build in `/tmp/efs` on the node.

**Done when.** One log has the four fio ceilings, then for 1 and 6 paths (and the steps between) the engine's data write and read ops/s, p50/p99 at QD 1/16/64/256, aggregate GiB/s, and the meta read/write lines, each beside its fio ceiling, with the top symbols and `iostat` util. The 1-path → 6-path curve is part of the result. Anything short of the ceiling names the symbol to change next. Do not tune from the current `--bench` line, and do not add an IO path the server does not already have.

## Client bench `efs-fuse --bench` — ASKED Oct 2 2026 (user); after `efsd --bench`.

**Status (Oct 5 2026).** **Tool in tree + gated (dev cluster).** `--bench cpu|put|write` as specified below, entry in `efs_fuse.c`'s main before `fuse_session_new`, production path only (per-chunk hashes, REPORT on fsync, non-zero payloads). First numbers on efs1 → dev cluster (TCP): `results/measure/20261005-045140-p3-benches/SUMMARY.txt`. cpu 2.85 GiB/s (2 vCPU saturate) ≫ put 0.26 GiB/s stored at QD1 (p50 458 µs) ≈ write — on this host the per-fragment round trip is everything and the pipeline adds nothing, per the reading key below. 64-file write level OOM-killed on the 2.8 GiB VM (resource limit, recorded). **Owed:** the two-host ladder (rule 6) and any fcstor-backed run; the dd level stays the fcstor number we have.

**Why.** The single-client write wall (~1 GB/s whatever the transport, host, stream count or build; §1b 04:30Z) has never been located: no measurement separates the kernel FUSE path, the client pipeline, the per-fragment round trip and the client's own arithmetic. `ll_write` is a shim around `efs_fuse_write(NULL, buf, size, off, fi)`, and open/flush/fsync/release are the same kind of shim, so the whole client write path runs in-process with no kernel and no `/dev/fuse`. Four levels, one variable apart, replace the dd ladder:

| kind | what runs | what it isolates |
| --- | --- | --- |
| `cpu` | no network, no server: synthetic non-zero 128 KiB chunks → dcache store → blake3 + XOR parity + the RDMA bounce copy into a registered buffer, then drop | the client's arithmetic ceiling per thread and its scaling with threads (`memmove` + `blake3` + `xor_into` are ~11 % of today's profile; this says what they cost at full speed) |
| `put` | `efs_client_put_fragments_parallel` straight to the servers at a fixed queue depth; no FUSE, no dcache, no REPORT | the per-fragment round trip the client sees: fragments/s, p50/p99 at QD 1/16/64/256, GiB/s — the client side of Little's law. Against a `/dev/shm` private cluster it is network + handler + poller only; against NVMe it adds the store, which `efsd --bench` measured alone, so the difference is attributable |
| `write` | `efs_fuse_create` → `efs_fuse_write` 1 MiB at a time → `efs_fuse_fsync` → release, in-process, N files in parallel — the `ll_*` handlers minus the kernel | the full client pipeline (dcache, reclaim/put pool, dirty-byte throttle, REPORT) with the flush in the clock; the gap to `put` is the pipeline's own cost |
| dd through the mount | the number we have (fcstor007 1000 MiB/s, 32 GiB + fsync) | the gap to `write` is the kernel FUSE path: request dispatch, the `fuse_buf_copy`s, `max_write`, libfuse worker count — W15's splice/`max_write` questions become measurable |

Reading: `cpu` ≫ `put` ⇒ latency-bound (more in flight or a shorter RTT; not more poller threads); `put` ≈ `write` ≈ dd ⇒ the RTT is everything; `write` ≫ dd ⇒ the kernel FUSE path is the wall; `put` on `/dev/shm` ≈ `put` on NVMe ⇒ the store is not in the client's RTT.

**Rules, or it is another `--bench` that lies.**

1. **Production path only.** `efs_fuse_write` / `efs_fuse_fsync` and `efs_client_put_fragments_parallel` as they are: no bench-only shortcut, no skipped hash, no skipped REPORT in `write`. A hook the handlers do not have means the bench is measuring something else.
2. **Honest clock.** `write` counts bytes after fsync/REPORT returns; `put` counts a fragment on its reply. Non-zero payload (all-zero chunks skip the PUT).
3. **Fixed queue depth, latency reported** — ops/s, p50/p99, GiB/s per QD (1/16/64/256) and per thread count, like the server bench. The dd ceiling is `in-flight × 128 KiB ÷ latency`; print both factors.
4. **Never against 19810's export.** `put` makes fragments no row references; `write` makes real files. Target the private 3-node cluster on fcstor007 (`tests/rdma_first_inode.sh` layout, ports 19950–19952, storage on `/dev/shm` or a scratch dir) or a bench export the user names. No wipe, no roll.
5. **Untraced.** `perf record -g` on the bench process for the top symbols; never strace.
6. **One host, then two.** The same `put` / `write` from two hosts against the same servers separates the per-client wall from the cluster wall (4 clients = 578 MiB/s each, 9 = ~290 each today).

**Where in code.** A `--bench` entry in `efs_fuse.c`'s `main` before `fuse_session_new`; a driver loop per kind; a latency histogram; a non-zero chunk generator. The heavy lifting is existing functions.

**Done when.** One log per host count has the four levels side by side (dd from the honest-fio rule's run dir), each with ops/s, p50/p99 at the four depths, GiB/s, thread count, and the top symbols; the two largest gaps between adjacent levels name the next item. Forbidden: a cleaner code path than the handlers use, a GiB/s number without its queue depth and latency, zero payload, running against port 19810's export, tracing the bench process with strace.

## Performance plan — PROPOSED Oct 2 2026 05:45Z, STARTED 05:33Z on the user's "implement performance plan"; P0 and P1 DONE 13:30Z, P2 next (status per row below)

**Scope.** Every item in this page and in work-items.md whose motivation
is throughput, latency, CPU or memory. Correctness items (D25, D27,
D28, W36, W38, W27, W48) are not here; they come first per §1a. Each row
below names its status class — **decided** (implement as its row
reads), **in tree** (gate owed), **investigate** (evidence only),
**ask** (no code until the user decides), **deferred** (no code until a
bench number says so) — so a reader cannot mistake a proposal for an
approval. Discipline for every row: one change per roll; before/after
on the same tree and the same files; servers `--perf` only, client
untraced (plan row M); flush in the clock; a results dir cited from
the row; `md_latency.py` medians and the posix/posix2 signature
unchanged or the change is reverted.

**Where the time goes today (from the Oct 2 review, `results/measure/20261002-040242-dd16x10g-review`):**
one client writes 663 MB/s with 16 streams (~4 % of its 16.7 GB/s
ceiling); the servers' writer pools are ~10 % busy; the client's CPU is
0.9 core; the walls are (1) the publish path — 2.7 k rec/s against 5 k
chunks/s of PUTs, every REPORT packed twice because of
BUSY-after-commit — (2) the group leaders burning 38 % of a core on a
GC pass that re-walks 1 M tombstones to find 257 records, (3) follower
apply lag under compaction (`apply-sleep`, 400 ms BUSY). Nothing below
is a tuning knob; each row removes a software serialization point or
measures where the next one is.

**P0 — close the gates owed on what is already in the tree (one roll, no recorders on the client).**

Rows P0.1–P0.4 are DONE; one-line records are in [../archive/README.md](../archive/README.md).

**P1 — decided client items (no spec change; take in this order).**

Rows P1.1 and P1.2 are DONE (archive index); P1.3 (D29) is accepted Oct 8; durable receipt integration and gates remain — its contract is in [../status/decisions.md](../status/decisions.md).

**P2 — decided server items.**

Rows P2.1 and P2.4 are DONE (archive index); P2.2 and P2.3 follow as sections below; P2.5 (D30) is accepted Oct 8; bounded admission/pacing and gates remain — its contract is in [../status/decisions.md](../status/decisions.md).

## P2.2 · D26 — the GC pass (performance plan row)

**Oct 7 acceptance follow-up:** 10 GiB logical deletion reclaims 245760 fragments / 15 GiB payload to zero physical usage. The retained-table probe after a 180-second startup wait still has a transient 1393-ms active pass (1377 ms reap; 41271 fragment keys, 41231 tombstones), and create/append medians 44.342/60.650 ms before returning near baseline. D26/W44 remain open for retained-table latency; do not equate drained namespace or queues with this gate. [Ledger](../status/2026-10/allocation-gc-fold-gates-20261007.md).

**Item.** **D26** GC pass

**Status.** decided (shape); **cursor in tree, rolled 19:22Z; watermark landed Oct 4 (dev cluster).** Oct 4 gate: 16 unit suites PASS (`test_gc_watermark`: bump at `gc_queue`, lower on retire, replay no-op, derive folds inserts-during-unknown upward, `zero_if` rejects a stale expect); live on the dev cluster — 40 × 16 MiB written then deleted drained 5120 records at ~514 records per pass (2 scans × ~257), then both leaders printed no `gc-pass` line for 10 idle min (an empty pass is one peek; the startup derive scanned the table's 19664 GC-prefix tombstones once). Owed to 19810 (down): the idle-hour reading and the raft-tail GC_ACK share. 19:22–19:52Z profile (`results/measure/20261002-195156-servers-perf-idle`): with the cursor the tombstone walk is gone (`ftomb=2`) and the pass cost is the deletes — two 256-record scans per 200 ms budget, ~0.5 ms/record = 3 serial fragment deletes, ≤ ~400 records/s per group; a 100 GiB overwrite is ≥ 34 min of GC. The delete fan-out (parallel/remote-batched deletes) is a shape question for D26 (ii), not in the decided text

**What changes (server).** (a) per-anchor pending-GC watermark maintained in the apply (insert bumps, ack/removal lowers, re-derived at recovery from a prefix scan once) so a truly empty pass costs one get; (b) **bounded scan progress**: the frag pass resumes from a per-anchor cursor instead of restarting at the prefix head (`efs_kv_scan_from` + skip the inclusive start); (c) tombstone-aware emit already on the `gc-pass` line — prefix compact on `ftomb/fkeys` only if D26 (ii) is taken

**Gate / done when.** idle leaders: no `gc-pass` line > 5 ms for 10 min and leader `efsd` CPU < 5 % idle; `md_latency.py` medians unchanged; a 10 GiB `rm` still drains at ≥ 512 records per pass; the raft tail of an idle cluster is no longer 99.7 % GC_ACK (preflight's "idle" becomes true)

**Forbidden.** a longer `GC_LOOP_MS`; scanning from a handler thread; a watermark that is not updated in the same apply as the record


## P2.3 · W23 — the stalled-compactor test (performance plan row)

**Item.** **W23** stalled-compactor test

**Status (Oct 22, K22).** **Bound implemented on `devel-k22`; unit test and `make test` PASS; plateau measurement NOTRUN ([summary](../../results/measure/20261022-k22-follower-bound/SUMMARY.md)).** Earlier status: **Test/hook in tree; valid stalled-compactor bound still owed.** The [completed Oct 5 run](../../results/measure/20261005-040810-w23-stalled-compactor/SUMMARY.txt) supersedes the earlier setup failure: it recorded 4352 MiB in 27 seconds, but its zero-L0 interpretation comes from shifted TSV columns ([W89](#w89)). Corrected samples show real L0 accumulation; the cap/lag bound remains untested. Use the [current W23 checkpoint](#w23--server-the-apply-path-blocks-on-l0-back-pressure-and-compaction-rewrites-the-table-to-absorb-a-few-mib) for the source distinction and next measurement. This private-cluster gate does not depend on the historical 19810 endpoint.

**What changes (server).** the test written in [W23](#w23--server-the-apply-path-blocks-on-l0-back-pressure-and-compaction-rewrites-the-table-to-absorb-a-few-mib) "correction": compactor stalled by a fault, measure memory and lag bound

**Gate / done when.** numbers in `results/measure/`; feeds W51/D30

**Forbidden.** —



## P3 — the benches (asked; they decide P4)

`efs-bench --bench` per its
plan above (ceiling first, 1→6 paths, QD 1/16/64/256, meta kind,
`--perf` in-process, one fcstor not serving 19810), then `efs-fuse
--bench` (`cpu` / `put` / `write` / dd ladder against the private
3-node cluster, never 19810). Done when each log has the four levels
beside the fio ceiling; the two largest adjacent gaps name P4's first
item.

## P4 — deferred until P3's numbers (long; one is a wipe)

| row | item | taken only if | what |
| --- | --- | --- | --- |
| P4.1 | plan row I — fragment on-disk layout (W34 residual) | `efs-bench --bench` shows the server PUT path (create + O_DIRECT write per 64 KiB fragment, 16 K/s per server at the cluster wall) is the wall | fewer path components per fragment; versioned mixed-format rollout, no required wipe; design row first |
| P4.2 | plan row J — **W40** FUSE write copy | `efs-fuse --bench` shows `write` ≫ dd (the kernel FUSE path is the wall) | own `/dev/fuse` receive loop into pool buffers; W15 step 5 (`FUSE_CAP_SPLICE_READ`, kernel prerequisite done Sep 29) rides with it |
| P4.3 | plan row K — RDMA zero-copy receive | `efs-fuse --bench` shows `put` ≈ `write` ≈ dd with RTT the whole wall and reads in-flight bound | per-request posted receives into chunk buffers; transport change, design row first |
| P4.4 | 9-client scaling | after P1/P2 | `dd_wall.sh` 1/4/9 and `fio_honest_matrix.sh`; if 9 clients still share one ceiling (Sep 28: 2.5–2.8 GB/s = 6 % of 44 GB/s), the shared point is on the servers — P3's `efs-bench --bench` meta line vs data line says which |

## P5 — re-baseline and close

After each of P1.2, P2.2 and P4.x: 1-client
8/16 GiB dd+fsync, 16× dd, 4-reader cold read, 9-client dd, IO-500 9×4
debug; update the ceiling table in `docs/how-it-works/performance.md`; commit the
results dirs; move this plan's finished rows to project-history.


<a id="w61"></a>

## W61 · Local GC discards failed lane-sweep apply verdicts (queue row 0r)

**Class:** correctness bug. **Status:** repaired in `3a1b4a52`; private-store acceptance is recorded in the [GC checkpoint](../status/2026-10/gc-implementation-20261007.md). Existing-service rollout and reconciliation of the incident remain open; this review did not inspect the remote raw fixture logs.

**Evidence and required change:** [GC reclamation review](../status/archive/gc-reclamation-review.md#w61--local-gc-proposals-discard-the-apply-verdict). The reported xorinox 40 GiB deletion remains an investigation; these entries do not claim its cause is established.

**Gate:** Fault local and forwarded sweeps with BUSY/I/O errors; retain the reap marker on failure or unknown verdict; retry to complete fragment cleanup. Include verdict-ring eviction and term changes.

**Forbidden:** Removing a reap marker based solely on an applied index; hiding errors with longer retries.


<a id="w62"></a>

## W62 · Sweep/truncate batch boundaries lose delta GC records (queue row 0s)

**Class:** correctness bug. **Status:** repaired in `3a1b4a52`; private-store acceptance is recorded in the [GC checkpoint](../status/2026-10/gc-implementation-20261007.md). Existing-service rollout and reconciliation of the incident remain open; this review did not inspect the remote raw fixture logs.

**Evidence and required change:** [GC reclamation review](../status/archive/gc-reclamation-review.md#w62--batch-capacity-can-drop-delta-gc-records). The reported xorinox 40 GiB deletion remains an investigation; these entries do not claim its cause is established.

**Gate:** Sweep and truncate across batch boundaries with eight live deltas per chunk; durably queue every generation before deleting its references; verify all fragments are removed, including retry/crash cases.

**Forbidden:** Deleting chunk references while omitting live delta GC records; silently clipping delta counts.


<a id="w63"></a>

## W63 · GC progress and backlog visibility (queue row gc-obs)

**Class:** observability enhancement. **Status:** reporting implemented in `3a1b4a52`; [GC checkpoint](../status/2026-10/gc-implementation-20261007.md) records private-store testing. Operational rollout, reliable interpretation and the original incident remain open; remote raw logs were not inspected in this review.

**Evidence and required change:** [GC reclamation review](../status/archive/gc-reclamation-review.md#w63--missing-operational-visibility). The reported xorinox 40 GiB deletion remains an investigation; these entries do not claim its cause is established.

**Gate:** Expose bounded periodic backlog, actual fragment/byte reclamation, stage/error retries, oldest marker and last-progress times; distinguish idle, blocked and failing cleanup without per-fragment debug flood.

**Forbidden:** Calling scan counts freed bytes; claiming a root cause from quiet logs or unchanged record counts.


<a id="w64"></a>

## W64 · Durable append reservation replay across leader changes (queue row 0t)

**Oct 22 K15 part 2 (`devel-k15b`, not merged):** a reservation granted with
a lost reply now retires decide-once. Session fencing resolves it as
FENCED_HOLE, or the live owner abandons that exact identity: the receipt
result becomes STALE and an OPEN row resolves as ABORTED_HOLE. The resolved
row records its outcome. A late completion is refused STALE; a retirement
never overtakes a completion. The client abandons after a failed sent reserve
(`EFS_APPEND_ABANDON`). Unit tests through the real apply path pass
(`tests/test_append_cleanup.c`). The live gate with injected lost replies
(`append_failover.py --lose-reserve-every`) is **NOTRUN**, so W64 stays
**INCOMPLETE**. [K15 evidence](../status/2026-10/k15-w52-w64-20261022.md).

**Oct 22 K15 (`devel-k15`):** a step-down gate (4 writers, both group
leaders stepped down every 20 s) kept integrity: 596 acknowledged records
exactly once warm/peer/cold, failed writes invisible, no holes. It failed
availability: four writes returned EBUSY. An interrupted reservation
transaction stayed PREPARED until the 5 s recovery scan (ABORT at 7.0–7.4 s),
beyond the client's 8 s budget. Fix: a failed coordinator DECIDE ABORT is
handed to the finisher, which re-proposes ABORT at the new leader and resolves;
COMMIT is never converted (`tests/test_fin_abort_handoff.py`). New
`efs-mgmt raft-step-down`. The matched after-fix failover gate is **NOTRUN**,
so W64 stays **INCOMPLETE**. K5/W72 must provide production sessions whose
fencing lets `cleanup-appends` retire a reservation abandoned after an unknown
outcome. [K15 evidence](../status/2026-10/k15-w52-w64-20261022.md).

**Oct 10 NUC regression:** integrated d4f2ddb3 private 100 ms checkpoint gate
fails sequence-2/ACK-1 replay: 31/32 identical requests return offset 16 rather
than the required 8. Initial/cold/leader-death cases pass. Longer cadence is
not adopted; this is a safety blocker. Check dual-host receipt visibility and
exact-image retry; Append-only controls at 10 and 100 ms both pass; these omit the preceding
sync/crash cases of the failing full batch. Cause/cadence attribution remains
open; retain the failure before any adoption.
[Evidence, limits and restoration](../archive/status-20261011/w93-checkpoint-cadence-20261010.md).

**Oct 8 New York / Oct 9 UTC RXE acceptance:** integrated source `f6233987`
passes direct and buffered RXE core POSIX 212/212, peer 64/64, sync/failure
recovery, durable replay/32-identical-request/leader-death and exact 800-record
cold append/GC gates on AMD. The same binaries are deployed direct/RXE with
all six processes verified using verbs. W72 session/unknown-outcome and broader
physical-host obligations remain open. See the
[RXE report](../status/2026-10/amd-rxe-gate-closure-20261009.md).

**Oct 9 NUC continuation:** commits `795a17c2`, `e5d95c1d` and `393f5bae`
repair a required-close apply deadlock, legacy truncate retaining/conflicting
with append reservations, and starvation between active append writers. Full
units, captured-store deferred cleanup replay/restart, eight focused peer
append/truncate races and mount-sync in both TCP I/O modes pass. Final direct and buffered TCP
POSIX are each 213/0/4 and peers each 64/64; both cold 800-record append/GC
audits pass. Evidence is recorded in the
[NUC gate report](../status/2026-10/nuc-gate-closure-20261009.md). These gates do not
activate D25 or replace W72 production-session/unknown-outcome acceptance.

**Oct 8 coordinated-authority acceptance:** `593becf3`, `3a2033d8` and
`dc9fded0` coordinate one authoritative EOF and identical reservation images
across shard groups, complete lane barriers atomically and prune DONE rows in
bounded pages. Capture/OPEN queries stream rather than copying entire bursts.
AMD direct/TCP repeated append+fsync, peer extension, lost replies, 32 identical
requests, explicit inode-leader death, cold exact bytes, 216 POSIX/64 peer tests
and 800 concurrent append records during GC pass. The cross-group redirect
cycle below is corrected. Production sessions/unknown-outcome recovery and
broader failover/mode acceptance remain open; D25 is not activated.
See the [readiness ledger](../status/2026-10/replay-readiness-20261008.md).

**Oct 8 durable-receipt continuation:** Production ACK-bearing append requests
now select inode-shard receipts committed atomically with reservation creation.
The client holds identity across the entire FUSE BUSY loop and sends a safe
contiguous acknowledgement. Window exhaustion refuses allocation; retired
identities fail STALE. AMD memory/LSM abrupt-exit tests and initial actual-host
lost-reply, cold replay, exact-byte, full POSIX/peer and GC checks pass. Explicit
leader-death replay and full units now pass. A W73 candidate exposed a
single-group inode-leader / dual-host redirect cycle after cross-group lanes
activate. That blocker and remaining EOF authority are tracked in the
[implementation ledger](../status/2026-10/replay-readiness-20261008.md). Legacy suffixes
remain legacy; mount-session fencing and stream-floor reclamation require W72.
Concurrent cross-lane EOF/failover coverage remains required before closure.

**Oct 8 AMD follow-up:** Real 32 simultaneous identical APPEND RPCs reproduced duplicate reservation (offset 8/end 16). Commit `311c4e4e` uses nonblocking per-inode reserve/reply ownership, with routing outside the lock. The repaired real-RPC gate and exact cold extent pass; durable restart/leader-change receipts remain open.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**Class:** correctness / recovery. **Status:** open; indexed Oct 7, 2026.

**Historical evidence:** The host-local replay race was fixed in ec1500ec; durable receipts and coordinated authority were added in the Oct 8 continuations above. The round-20 first-record-loss trace remains unresolved evidence; these passes do not identify its sole cause.

**Home:** [current detail](../status/archive/in-flight.md).

**Gate:** Leader churn, lost reservation replies, identical-op replay, server restart and exact offsets/bytes; demonstrate a durable identity and fail-closed behavior for unknown outcomes.

**Forbidden:** Treating host-local cache state or clean concurrent repeats as durable failover proof.


**Oct 8 AMD hardening:** host-local replay now compares all UUID bytes and the
session epoch, rejects a changed reservation length, and requires fresh inode/lane
authority before answering a cached offset. Metadata refuses overflow without
advancing the append cursor. Production-helper regression tests and AMD
direct-I/O/TCP full units, POSIX 216/0/1 skip, peer 64/64 and durability 26/26
in both phases pass. The cache is still volatile: leader-change/restart receipts,
bounded retirement and the original W87 broad-load acceptance remain open.

<a id="w65"></a>

## W65 · Daemon exceeds graceful shutdown wait (queue row 0u)

**Oct 8 AMD follow-up:** AMD RXE active fsynced writes, 16 idle TCP readers, 16 partial TCP frames and connection churn pass graceful leader stop and exact cold acknowledged-byte verification. Earlier RXE stops pass too. This extends supported-TCP evidence to software RXE, not hardware RoCE/native IB.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**Closed for supported TCP (Oct 7):** six writer-active-at-signal leader SIGTERM fixtures pass, three direct and three buffered. All acknowledged fsynced bytes verify after full restart/cold remount; physical GC and quota drain also pass. RDMA is deferred, not tested. This supersedes earlier open TCP mutation gates below. See [ledger](../status/2026-10/tcp-five-gates-20261007.md).

**Class:** liveness investigation. **Status:** open; indexed Oct 7, 2026.

**Evidence/current state:** The final NUC rollout observed n1 exceeding a ten-second SIGTERM wait twice after clean client drains; deployment tooling used SIGKILL. The blocking path is not identified.

**Continuation repair (Oct 7):** accepted TCP handlers explicitly disable idle
receive timeout. Shutdown previously waited fifteen seconds and then destroyed
shared state under those detached handlers. A registered-fd set now wakes read
waits with SHUT_RD, protects against descriptor reuse by unregistering before
close, and drains handler/TLS cleanup before destroying shared state. Slow active
handlers retain state; operator timeout is not permission for forced teardown.
NUC owned fixtures with 49 idle/partial-frame sockets plus descriptor churn stop
in about 64 ms across three buffered and three direct repeats. Active mutation
recovery, RDMA peers and original incident attribution remain owed; W65 stays open.

A second owned fixture delivers SIGTERM specifically to a non-main task after
connection churn stops: baseline main remains blocked in accept beyond five
seconds. The listener now polls the stop flag every 250 ms and accepts without
blocking. All six NUC buffered/direct repeats pass, including worker-delivered
signals (63–215 ms); handlers still drain before teardown.

**Home:** [current detail](../status/archive/in-flight.md).

**Gate:** Capture userspace stacks during a controlled stop; remove the actual blocker and show bounded graceful shutdown without discarding accepted data.

**Forbidden:** Raising a timeout or sending SIGKILL as the correctness fix; claiming graceful shutdown from client drain alone.


<a id="w66"></a>

## W66 · Metadata leadership distribution and routing (queue row meta-scale)

**Oct 10 AMD routing repair:** a prepared namespace transaction can require a
coordinator group outside a serving replica's placement. A per-read context
now redirects only that explicit condition during LOOKUP/GETATTR instead of
returning EIO before the competing MKDIR; genuine hosted authority/storage
errors remain errors. Direct and buffered TCP each pass 64 competing MKDIR
races, exact cold directory recovery and reclamation; the combined candidate's
full native suite passes. Default placement/quorum and W66/D36 protection
obligations remain unchanged. [Checkpoint](../status/2026-10/amd-non-rdma-20261010.md#w66--unresolved-namespace-coordinator-routing).

**Class:** scalability enhancement / metadata protection protocol. **Status:** open; indexed Oct 7, 2026.

**D36 (Oct 9):** topology work must satisfy the user-required four-node,
any-two-loss preservation of acknowledged authoritative metadata. Current Raft
majority placement does not meet it. Select and prove the metadata protocol;
never substitute a five-node minimum for the accepted requirement. Larger
clusters must scale metadata service while retaining the same protection target.
See [binding decision](../status/2026-10/node-count-protection-20261009.md).

**Evidence/current state:** Oct 10 AMD engine and explicit private host four-voter
membership, persistence-error fencing, snapshot ordering, GETCHUNKS endpoint
failover and staged quorum-preserving leader distribution gates pass. Full
native/docs, POSIX 212/212 and peer 64/64 pass. Default
two fixed parity groups/dual-group routing remain; durable two-loss commit
identity/recovery, versioned routing/migration and measured scale are open.
Logical shard count is not independent leadership capacity.

**Home:** [current detail](../status/archive/metadata-scaling.md).

**Gate:** Follow the staged topology/routing plan and measured hotspot, transaction, restart and capacity gates in the linked home.

**Forbidden:** Claiming 1000 active-client capacity from connection counts; enabling an unvalidated topology.


<a id="w67"></a>

## W67 · Sparse dirty writes and bounded body admission (queue row mem1)

**Oct 8 AMD follow-up:** The AMD RXE memory follow-up fixes eager transport-send registration (`ec5e0387`), with production 256+64 MiB body/drain budgets unchanged. Actual 1 GiB/no-swap failed-publication/scratch exhaustion, eight concurrent sparse writers, cold bytes and physical reclaim pass. See W59 for the original failing transport footprint.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**Current status — closed (Oct 7 memory follow-up):** NUC direct/buffered
live publication failure plus physically exhausted recovery scratch passes
at 32+32 and production 256+64 MiB values inside a 1 GiB/no-swap cgroup.
Same-mount new admission, cold bytes, GC/restart/quota and zero OOM events
are verified. Earlier remaining-gate statements below are historical and
superseded by this closure. D27's broader recovery/timing is separate.
See the [closure ledger](../status/2026-10/memory-closure-20261007.md).

**Acceptance update (Oct 7, three-package round):** live withheld-publication
pressure reaches finite refusal, retains accepted bytes and recovers on NUC
direct/buffered clients with traced 32+32 MiB budgets. Allocator unit exhausts
both capacities; live combined drain exhaustion and small-host RSS remain.
See the [round ledger](../status/2026-10/three-package-gates-20261007.md).

**Budget evidence correction (Oct 7):** earlier 32 + 8 MiB requests actually
used a 32 + 64 MiB bound because 8 MiB is below the drain's 32 MiB slab minimum.
New direct/buffered sparse and mixed gates request and trace 32 + 32 MiB.
Old byte/RSS evidence remains valid but does not prove an 8 MiB drain reserve.
Failure/recovery-reserve exhaustion acceptance remains open.

**Class:** correctness / resource exhaustion. **Status:** closed after NUC memory acceptance, Oct 7, 2026.

**Evidence/current state:** Committed foundation 033a842a and later regressions implement body admission and retained-byte ownership. Targeted pressure/failure/RSS acceptance remains open.

**Continuation acceptance (Oct 7):** NUC live eight-file concurrent sparse
pressure gate uses 32 MiB body + 8 MiB drain budgets. 256 writes above 1 GiB
with 1 MiB spacing complete without retries; observed peak client RSS is
121,556 KiB. Cold remount verifies every range and zero holes; physical GC,
restart quota/inventory and valid delayed-PUT gates pass. This is a workload
measurement, not a general RSS ceiling. Failed-publication/recovery-reserve and
extended append/pressure fault coverage remain open.

**Home:** [current detail](../status/archive/fuse-memory.md#sparse-dirty-writes-bypass-reclaim-and-cache-admission-has-no-hard-bound).

**Gate:** Sparse/append concurrent pressure, failed publication, cold-byte checks and small-host recovery-reserve/RSS gates.

**Forbidden:** Calling the body allocator budget a process RSS ceiling; discarding retained dirty data on pressure.


<a id="w68"></a>

## W68 · Reply-buffer lifetime on FUSE worker retirement (queue row mem2)

**Class:** resource lifetime bug. **Status:** closed on the NUC acceptance gate, Oct 7, 2026.

**Evidence/current state:** Committed foundation 033a842a implements pthread-key reply owners; local retirement/failure tests pass.

**Continuation acceptance (Oct 7):** optional EFS_REPLY_BUFFER_TRACE records
successful ownership/growth and destructor retirement without changing default
logging. NUC real FUSE read/readdir bursts with max_threads=16 and idle=1 retire
4,581 owners / 77,746,176 bytes of capacity; no owners remain after the burst.
Forty cycles show 3,292 KiB RSS span after warmup. Production helper units also
cover 128 retired workers, failed allocation/growth/TLS ownership. Subsequent
physical GC/restart gates pass. The final buffered combined gate retires 5,121
owners / 103,487,696 capacity bytes with zero remaining owners and 2,648 KiB RSS
span. Trace attribution includes PID so exited remounts cannot be counted as live
owners. Real fault-injected RSS variants remain separate acceptance.

**Home:** [current detail](../status/archive/fuse-memory.md#readreaddir-reply-buffers-leak-when-fuse-workers-exit).

**Gate:** Repeated real Linux FUSE worker creation/retirement and RSS with TLS/allocation-failure coverage.

**Forbidden:** Closing from mocked retirement tests alone.


**Gate completion (Oct 7):** normal direct/buffered real-worker retirement
and compile-only allocation/TLS/growth fault variants pass. Respectively
282/318/283 injected failures, 165/155/161 surfaced ENOMEMs, zero surviving
reply owners and 4156/2556/3792 KiB post-warm RSS spans. The key/failure units
also pass, and normal binaries exclude fault strings. See the
[30-round gate ledger](../status/2026-10/gate-30-rounds-20261007.md).

<a id="w69"></a>

## W69 · Lookup memo returns pre-mutation stats (queue row 0j)

**Oct 10 Intel directory-binding follow-up:** A creator's cached directory name survived a peer rename: both old and new paths appeared to exist while readdir listed only the new name. Ordinary LOOKUP now obtains authoritative name binding before adopting any inode, including directories. The production lookup fixture and a primed two-host peer case retain failing old-build controls; actual-function checks pass on both Intel Linux hosts. [Repair and limits](../status/2026-10/intel-peer-directory-cache-20261010.md). This does not close the broader original stale-reply/partition gate.

**Targeted correctness acceptance (Oct 7):** a fault-build real LOOKUP reply
is held across local fchmod, then released; later stat returns the new mode
instead of a stale memo. Direct/buffered checks, immediate mutation stats,
POSIX and GC/restart pass. Cold GNU du allocation/elapsed samples are recorded.
The historical, unidentified “Spark du” performance workload still needs its
tool/input specified; this package remains open only for that measurement.
See [next-five ledger](../status/2026-10/next-five-gates-20261007.md).

**Class:** correctness bug. **Status:** open; indexed Oct 7, 2026.

**Evidence/current state:** Existing queue row 0j now has a W identity. Mutation serial/invalidation code exists; historical dates do not establish current targeted rollout acceptance.

**Home:** [current detail](work-items.md#0j--the-clients-50-ms-lookup-memo-returns-pre-mutation-stats-queue-row-0j).

**Gate:** Follow the original 0j POSIX/Spark du and stale-reply concurrency gates; record the build and current result.

**Forbidden:** Serving a pre-mutation reply as a fresh memo or closing from unrelated tests.


<a id="w70"></a>

## W70 · shrink-quota falsely reports background migration (queue row op1)

**Class:** operator observability bug. **Status:** closed Oct 11 for truthful
running-quota reporting. Current-code NUC direct/buffered × one/two-root
acceptance passes accepted/refused reductions, unchanged quota on refusal and
exact retained bytes. No migration or restart-persistent quota is claimed.
[Closure evidence](../status/2026-10/devel-nuc-closure-20261010.md).

**Historical Oct 7 evidence:** `src/server/handler.c` handles SHRINK_QUOTA by subtracting the
requested amount from the running node quota, refusing a result below usage.
It starts no migration worker, but returns the legacy IN_PROGRESS status.
`cmd_shrink_quota()` in `src/mgmt/efs_mgmt.c` then prints "background migration
started". The capability inventory already says evacuation/migration is absent.

**Continuation repair (Oct 7):** the CLI reports the actual reduction of running
quota and keeps the legacy success enum/wire format. NUC real-daemon buffered/
direct × one/two-root gates reduce 16 MiB to 8 MiB, observe the new quota, refuse
a reduction below stored usage, verify quota is unchanged on refusal and retain
valid file bytes. No migration or restart persistence is claimed.

**Change/gate:** make the successful CLI response describe the actual quota
reduction and keep the wire response compatible or explicitly version it.
Exercise accepted and rejected reductions, verify the updated running quota,
and assert no migration is advertised. Do not promise restart persistence
without checking the startup quota source.

**Forbidden:** implementing an unreviewed evacuation protocol as a wording
fix; claiming migration/repair from an IN_PROGRESS enum name alone.


<a id="w71"></a>

## W71 · Fragment PUT success is not a durable persistence acknowledgement (queue row spec1)

**October 15 contract update:** asynchronous PUT acknowledgement from
`d8af2c325` supersedes the historical per-PUT barrier below. The user explicitly
retained early acknowledgements. [AMD durability follow-up](../status/2026-10/amd-async-durability-20261015.md)
adds all-node COMMIT, boot verifiers and fail-closed unclean recovery; its
exact-source qualification is separate from these older barrier passes.


**October 15 review:** The original missing-production-barrier evidence below is historical. Current production PUTs have file and parent barriers; later barrier grouping is implemented. Remaining hardware qualification is distinct from reimplementing durability. See [reconciliation](../status/2026-10/open-item-reconciliation-20261015.md).

**Class:** durability correctness. **Status:** implemented, hardware acceptance open.

**Oct 8:** `e77e1f13` establishes a production file barrier and ancestor
pathname barriers before PUT success for buffered/direct/bounce paths, including
repeated writes. Actual production fault tests refuse success on file/directory
flush and close failure, retry EINTR, and verify ordering. AMD direct/TCP full
units and private live POSIX/peer, replay/leader-death, 800-record cold append,
active shutdown and physical GC/restart pass. Bench O_SYNC remains opt-in.
Installed service binaries were not upgraded. Physical power-loss behavior
and any future barrier-batching optimization remain separate acceptance work.
See the [ledger](../status/2026-10/replay-readiness-20261008.md).

**Evidence:** `src/server/store.c:server_write_fragment_to_path` zero-initializes
`shard_io_arg`; `sync_write` is assigned only under `EFS_BENCH_BUILD`.
`shard_io_thread` adds O_SYNC only in that benchmark build. `finish_shard_write`
flushes only when `sync_write` is set, so the production PUT path can return OK
after write/length/close without a persistence barrier. Buffered PUT explicitly
omits fsync. `handler.c` then ACKs a successful store. `efs_fuse_fsync_ino`
drains/REPORTs but issues no separate fragment-store flush. Direct I/O alone
does not establish the spec's durable-ACK boundary; process restart tests do
not simulate losing the OS/device's volatile state. This is not proof of the
cause of the 40 GiB reclamation incident or W55.

**Change/gate:** establish the required persistence boundary for fragment
payload, stored checksum, final length and necessary directory entries before
acknowledged durable publication, with batching allowed if the acknowledgement
ordering remains correct. Inject write/flush/close failures; reject publication
on a failed barrier; test buffered/direct paths, new and existing objects,
crash and power-loss behavior on the supported hardware assumptions. Check
metadata/data ordering and retain raw build/configuration evidence.

**Forbidden:** equating RDMA completion, O_DIRECT, successful close or a
benchmark --sync result with production persistence; silently weakening the
accepted durability contract or fixing only FUSE flag handling.

<a id="w72"></a>

## W72 · Production mount session lifecycle is not connected to I23 (queue row spec2)

**Oct 11 NUC integration follow-up:** REGISTER-first namespace admission was
masking the real missing-owner verdict, causing a false ENOENT on the first
cold-mount mutation. Preserve REGISTER/ESTABLISH apply verdicts and advance Raft
for business refusals while retrying IO/NOMEM. Actual-dispatcher and apply-policy
regressions fail on their respective old sources. Six cold-mount first-mutation
paths pass in each mode; full direct/buffered each pass POSIX216/216 and
peer67/67 plus the selected sync/append/cold/fault/GC gates. Intermediate failed
fixtures are retained. This does not close production publication integration.
[Integration ledger](../status/2026-10/devel-nuc-integration-20261011.md).

**Class:** fencing integration. **Status:** partial; full mount identity, retained
FUSE CREATE/adoption/OPEN/CLOSE and namespace shard admission are implemented and
AMD gated. REPORT mapping/activation/completion session guards are AMD gated;
staged typed publication recovery is byte-tested. Default production flush and
ticketed PUT/storage fencing integration remain open.

**Original evidence (before the Oct 9 integration):** `inode_rpc.c:opid_seed_locked` creates a local random UUID at
fixed epoch 1. HOLD sends only its base request; FLOCK sends its range but
no session suffix. The server's `host_sess_gate` accepts an absent suffix via
the legacy stand-in path. Append has a fixed-epoch owner suffix, which does
not establish the mount-wide session/revocation lifecycle. `efs-mgmt
raft-session` can create/register/establish/fence, and D25 typed publication
checks shard-local session state: those are implemented primitives, not proof
that all mounted production mutations participate. See the D25 routing page
for staged I23 admission and remaining abandoned-stream cleanup.

**Oct 9 dependency follow-up:** bounded revoked lease/lock and append
OPEN/DONE/receipt cleanup now have AMD direct/TCP cold gates. Known local
rejection floors reject legacy HOLD and FLOCK grants; rejected lock apply
verdicts are audible and storage failures retain replay. Actual client deferred
lease OPEN/CLOSE/probe transport has exact cold replay proof, and FUSE now retains these identities through unknown replies and cleanup.
Only authoritative completed global revocation permits terminal abandonment. See the
[dependency checkpoint](../status/2026-10/dependency-package-20261009.md).

**Original identity mismatch (fixed by the Oct 9 full-UUID bridge):** `efs_client_append_begin` copies
`flock_token` into UUID bytes in native order, whereas `host_hold_uuid` encodes
legacy HOLD/FLOCK owners in big-endian order. On the tested little-endian hosts,
these are different UUIDs. Fencing an explicitly registered append identity
therefore does not establish revocation of the whole mount. Versioned production
integration must carry one full mount UUID/epoch consistently through namespace,
CREATE lease adoption, HOLD/FLOCK, append and publication; the OFD/process lock
owner remains a separate identifier. Do not silently reinterpret historical rows
or claim that the narrow legacy floor gate proves full mount fencing.

**Oct 9 namespace follow-up:** CREATE/mkdir/link/rename/unlink/rmdir now admit
the served receipt shard before effects and check local floors before cached
replies or single-log mutations. Shared transaction guards block revocation until
all prepared receipt work resolves. AMD wire, cold WAL, core212/212, peer64/64,
append800 and physical GC/restart pass. REPORT identity and retention of other
ambiguous namespace requests remain open. See the dependency checkpoint above.

**Change/gate:** complete registration of every touched authority
and connect the relevant production requests to that authority. Exercise a
partitioned old client, coordinator restart and leader changes; old mutations
must be rejected after the completed barrier, and lease/lock/append cleanup
must not precede it. Record public-path results, not only metadata unit passes.

**Forbidden:** treating opid epoch fields, connection timeouts or manually
fencing an unrelated UUID as mount fencing; duplicating the existing D25
publication primitives or reclaiming state before revocation completes.

<a id="w73"></a>

## W73 · Synchronous application-write publication and acceptance (queue row spec3)

**Class:** synchronous-write integration. **Status:** implemented in `8bf38bfa`;
supported software direct/buffered × TCP/RXE and mount-sync gates accepted;
hardware power-loss acceptance remains separate under W71.

**Oct 13 branch regression:** expiry memory work exposed a retained-window
certificate base error; `e85b1b9c` uses `log_base`, preserving the unsynced append
fence after snapshot/rotation. Native and sanitizer store regressions PASS on
`devel-expiry`; this is not new RXE or hardware power-loss acceptance.
[Evidence](../status/2026-10/expiry-rss-cleanup-20261013.md).

Both production FUSE write callbacks now flush/publish positive O_SYNC/O_DSYNC
writes before replying, after admission credits and append locks are released
and within the inherited call budget. Publication failure returns an error and
retains ownership. O_DSYNC conservatively uses the full publication fence.
Ordinary buffered writes retain their existing publication contract.

**Oct 8 acceptance:** 31-byte and 2 MiB writes, append and non-append, pass for
both flags. The test requires the entire syscall byte count and verifies bytes
from a peer before allowing close, requires the actual callback trace, then
crashes/restarts the private daemons and verifies exact hashes. The same run
passes 216 POSIX/64 peer tests, replay/leader death, dirty-stop recovery,
graceful shutdown and 800 exact cold append records during GC. Full AMD units
and failure/deadline helper checks pass. [Evidence](../status/2026-10/replay-readiness-20261008.md).

**Historical failure:** the initial 2 MiB O_SYNC+O_APPEND candidate exposed
W64's cross-group redirect cycle and was removed. It was reapplied only after
authoritative coordinated append fixed that gate; the rejected patch and
failure trace remain in the readiness evidence.

**Oct 9 UTC NUC acceptance:** mount-wide `-o sync` passes ordinary/append,
small/large peer-before-close and cold crash verification in direct/TCP and
buffered/TCP. Initial broad runs hit the 30-second `concurrent_appends`
budget; clean baseline peer append then exposed a required-close apply deadlock
and two append/truncate/handoff defects. NUC is reachable again. The repaired
final direct/TCP run passes POSIX 213/0/4, peer 64/64, sync-write fault recovery,
append replay/leader death and exact 800-record cold append/GC. Final buffered/TCP also passes POSIX 213/0/4 and peer 64/64 with the same
recovery and cold append/GC gates. The runner restores service successfully.
RXE remains unavailable on NUC, so W73 is not closed. See the [NUC gate report](../status/2026-10/nuc-gate-closure-20261009.md).

**Oct 8 New York / Oct 9 UTC RXE completion:** integrated source `f6233987`
passes both AMD RXE modes: core POSIX 212/212, peer 64/64, mount-sync, actual
O_SYNC/O_DSYNC failure retention/recovery, cold exact bytes and mixed append/GC.
The accepted exact binaries are installed direct/RXE, verified with verbs
handles on four daemons and two clients. The optional suite has 1 pass / 4
explicit capability skips. See the [AMD RXE report](../status/2026-10/amd-rxe-gate-closure-20261009.md).

**Remaining boundary:** the supported software TCP/RXE matrix is complete. Physical multi-host/hardware RDMA evidence is separate. Live O_SYNC/O_DSYNC EIO retention, fsync recovery and subsequent cold
crash now pass for partial bodies; W71 retains
hardware power-loss acceptance. Software RXE on one AMD host is not physical
multi-host or hardware RDMA proof.

**Forbidden:** claiming support from flag retention or engine --sync; requiring
ordinary buffered writes to publish; treating clean process-crash recovery as
hardware power-loss proof.

<a id="w74"></a>

## W74 · Configurable protection profiles, debt and automatic repair remain absent (queue row spec4)

**Removed from devel October 16, 2026:** the manual repair experiment (coordinator, worker, debt guards, `EFS_REPAIR_EXPERIMENT`/`EFS_REPAIR_INIT_STORE`). Daemons refuse roots that carry its markers, its Raft tags 55–57, KV kinds 40–41 and wire messages 145–150 stay reserved. No repair path exists in devel; the W74 gap is open again. The code is preserved at tag `archive/experimental-group-a-20261016`; the text below is the record up to that point.

**October 15 review:** The inactive-only October 12 checkpoint and “both repair GAPs stay open” below are superseded by the ordinary-fragment standalone repair qualification, whose implementation is now in devel ancestry. Automatic/unplanned recovery and D36 profile protection remain deferred/open, not accepted. See [reconciliation](../status/2026-10/open-item-reconciliation-20261015.md).

**Class:** protection/recovery feature gap. **Status:** accepted design, absent
public control-plane/data-plane integration. **D36 (Oct 9) supersedes the
former protection ladder:** three nodes minimum/2+1, four nodes maximum
two-loss safety/2+2, more nodes for scale with the same protection target.
Authoritative metadata must meet the same loss envelope; coordinate its
unresolved four-node protocol with W66. See [binding decision](../status/2026-10/node-count-protection-20261009.md).

**Evidence:** `EFS_NUM_FRAGMENTS` is 3 and `erasure.h` specifies fixed 2+1.
`efs_publication_from_rec` stamps K2F1; `meta_apply.c:evidence_ok` rejects other
profiles. HEAL_STATUS returns a zero-filled structure. No production owner
that reconstructs missing live fragments, effective_f/target_f transition or
profile-cutover controller was found. Namespace/metadata recovery and reading
from two survivors are not data repair. W42 separately records the two-ACK
legacy PUT success/protection-debt concern; staged evidence validation is not
a repair implementation. Four or more nodes alone do not activate the required
2+2 protection or solve the metadata protocol gap.

**Change/gate:** implement the accepted profile/debt/repair control plane in
stages; advertise only supported and validated guarantees. Demonstrate missing
fragment reconstruction onto a healthy target, protection restored before a
subsequent loss, durable debt across restart and authority changes, and safe
profile cutover while writers remain active. Retain actual configured RF/EC
and permanent-loss evidence. Coordinate with W66 metadata topology.

**October 12 implementation checkpoint:** corrected inactive durable job/floor journal, separate repair storage certificate domain, GC-scheduled admission refusal and fresh readonly job authority are integrated on the release branch. Full normal/fault native suites pass exact `b2593687` on AMD; focused journal cold/WAL EIO/bounds and storage-fence tests also pass. No receiver, worker or live GC hook is enabled, and no physically restored protection is claimed. The named-temp intermediate remains excluded; its corrected anonymous missing-role writer passes AMD build, functional and sanitizer checks but has no receiver/worker callers. Initial physical scope is ordinary missing fragments on one files storage root. Multiple roots, corrupt replacement, spare placement and profile cutover remain unsupported. Both original repair GAPs stay open. See [current repair investigation](../status/2026-10/nuc-repair-gap-design-20261012.md) and [source-specific execution ledger](../status/2026-10/amd-all-suites-20261011.md).

**Forbidden:** counting returning/empty nodes as restored fragments, calling
GC or metadata snapshot recovery repair, advertising D36 as implemented, or
replacing the accepted four-node target with a five-node minimum/f=3 ladder.

<a id="w75"></a>

## W75 · Integrity evidence is payload-only and missing evidence is accepted (queue row spec5)

**October 15 review:** The title retains the original defect. Missing/corrupt evidence now fails closed; identity-bound format and broader integrity requirements remain separate. See [reconciliation](../status/2026-10/open-item-reconciliation-20261015.md).

**K16 (Oct 22, branch `devel-k16`): identity-bound fragment record implemented.**
Every chunk and packed-segment fragment file now ends in a 128-byte fragment
record (format 2): kind, export/group, inode/segment id, candidate/segment
generation, chunk index, fragment index, payload length, coding profile,
payload digest and a bound digest over all of them. PUT writes it; GET, the
checksum-conditional GC delete, segment reads and the restart scan verify it.
Unknown format and wrong identity are refused with distinct codes
(`EFS_ERR_FRAG_FORMAT`, `EFS_ERR_FRAG_IDENTITY`), GET status `INTEGRITY` and a
logged line; GC neither deletes nor acknowledges. No old format is read:
root format 0 refuses startup. Inode generation and export salt are not in
the record because GET/GC do not carry them; FileID separation rests on the
unique candidate generation (follow-up). Format in
[data.md](../how-it-works/protocols/data.md#fragment-record-format-3-implemented-w75-8-byte-sums-k363);
evidence in [K16 summary](../status/2026-10/k16-w75-identity-format-20261022.md).
Not merged; RDMA and hardware gates NOTRUN.

**Class:** integrity correctness. **Status:** open, inspected source gap to I25;
no corruption experiment was run in this documentation review.

**Evidence:** `write.c` hashes each fragment payload using `efs_hash` without
its immutable identity. PUT passes the supplied digest to the store without
an independent nonzero-payload rehash. GET verifies a stored checksum when
`sum_ok` is true, but when it is false computes a new checksum from the bytes
and serves them. Optional client verification compares against returned
checksum; it does not restore a lost independent trust anchor. A readable
object with corrupted bytes and missing integrity evidence can therefore be
returned with a freshly matching digest. The ordinary two-fragment path
`get_one_reply` also discards the returned digest and does not consult
EFS_READ_VERIFY; the switch only affects `efs_client_get_fragment`, so it is
not comprehensive client read verification. I25 specifies identity plus
payload; automatic repair is separately absent under W74.

**Continuation repair (Oct 7):** data GET now treats missing/truncated digest
evidence as an unavailable fragment; it never substitutes a newly computed hash
as proof. Recorded-digest mismatch rejection remains. NUC real-RPC corruption
tests pass for payload flips, missing/truncated digests and digest flips in
buffered/direct mode with one/two roots, preserving valid-object reads. The
baseline serves missing-digest data successfully and fails this same gate.
The existing metadata-table root-integrity path is separate and unchanged.
The client verification option now checks ordinary parallel GET replies as well
as fallback GETs, hashes zero payloads rather than trusting a zero digest, and
initializes its shared option with pthread_once. NUC production-code reply tests
reject corrupted zero/nonzero replies and accept valid ones. Identity-bound on-disk hashing remains below. Data PUT also rehashes the received payload before storage
or quota mutation; NUC tests reject wrong caller digests without damaging an
existing valid object. Metadata-table integrity remains on its separate protocol.
Mapped base and span reads now compare returned digests with the captured
metadata checksums on preferred and fallback paths, even when optional payload
rehashing is disabled. NUC FUSE object-swap tests recover one bad fragment using
parity, reject two bad fragments with EIO and verify restored bytes on cold reads.

**Change/gate:** define a compatible, trusted identity-bound integrity format
and fail-closed behavior for missing/corrupt integrity evidence; preserve
explicit legacy-format handling rather than silently reclassifying bytes as
verified. Exercise payload flips, digest removal/truncation, object swaps,
incorrect caller digests, and valid legacy/new objects on TCP/RDMA. A verified
alternate fragment or explicit error is acceptable; silent corrupted bytes
are not. Check metadata-page integrity separately.

**Forbidden:** using freshly computed checksums as evidence that existing
bytes are correct; assuming client rehash proves immutable identity; making
an unreviewed on-disk format change or claiming repair from a decode fallback.


<a id="w76"></a>

## W76 · Namespace opid capacity exhaustion silently removes retry identity (queue row spec6)

**Oct9 integration follow-up:** the FUSE sequenced ownership gate found that
later known replies could fill all16 receipt slots and block the oldest unknown
CLOSE. Admission now bounds unacknowledged sequence positions to16 while keeping
the512-slot physical tracker. A free non-oldest slot does not bypass this bound.
The updated threaded admission test and AMD212/212 + peer64/64 pass.
[Evidence](../../results/measure/20261009-fuse-retained-create/README.md).


**Closed on targeted acceptance (Oct 7):** 512 concurrent production
identity owners have distinct slots/sequences. All four mutation callers send
nothing at saturation and recover after release. These are extracted production
allocator/caller tests with a send spy, not a claim that the default 32-worker
FUSE mount reaches 512. Real CREATE/LINK/RENAME/UNLINK lost replies replay with
identical identities and a single namespace effect across leader death and
full-server restart. LINK leaves exactly one link after the original name is
removed. Full POSIX and physical GC/restart pass.
See [next-five ledger](../status/2026-10/next-five-gates-20261007.md).

**Gate follow-up (Oct 7):** NUC byte-identical CREATE/RENAME/UNLINK operation-identity replay passes across full owned-server crash/restart after committed reply loss. Maximum concurrency and failover acceptance remain. See [gate ledger](../status/2026-10/gate-30-rounds-20261007.md).

**Class:** conditional retry/idempotency correctness. **Status:** closed after targeted acceptance; historical source
finding below; reaching this limit on an ordinary mounted workload is not established.

**Evidence:** `EFS_OPID_INFLIGHT` is 512 in `client_internal.h`.
`inode_rpc.c:opid_begin` leaves its request identity zero and returns -1 when
all slots are occupied. `opid_suffix` then omits the suffix, and CREATE,
UNLINK, RENAME_AT and LINK callers still send/retry the mutation. Normal
identified retries preserve their bytes, but the exhaustion fallback does
not satisfy I16's stable identity. Healthy POSIX acceptance does not exercise
an ambiguous reply at that limit. Session lifecycle is separately W72.

**Continuation repair (Oct 7):** all four namespace mutation callers return
BUSY before RPC submission when opid slots are full. The allocator refuses
sequence exhaustion rather than wrapping to an invalid zero identity. NUC
production-code saturation tests occupy all 512 slots, verify zero network sends
from CREATE/UNLINK/RENAME/LINK, release one slot and check valid identity plus a
watermark below the oldest outstanding operation. Full live acceptance and lost-
reply concurrency at maximum admission remain separate gates.

**Change/gate:** bounded admission/backpressure or a visible error when no
identity slot is available, preserving the caller's whole-call deadline;
never issue an unprotected mutation as success admission. Occupy every slot,
exercise all affected callers, inject a lost successful reply and retry,
then release slots. Verify single namespace effect, bounded timing and no
watermark advancement past outstanding requests. Check actual FUSE concurrency
limits before claiming this is reachable in the default mount.

**Forbidden:** dropping identity to avoid waiting, treating an arbitrarily
larger finite table as a correctness fix, or closing from unrelated POSIX tests.


<a id="w77"></a>

## W77 · Multi-chunk public publication/observation lacks an established I24 gate (queue row spec7)

**Class:** atomic-publication/observation integration gap. **Status:** open,
source inspection; no torn-read reproduction or current I24 acceptance found
in this review.

**Evidence:** the accepted atomicity unit is one FUSE write request, not an
arbitrarily larger kernel syscall. Legacy REPORT accumulates publications in
separate `host_pub_batch` buffers per Raft group and may split each buffer into
several proposals. It does not encode one original FUSE request's cross-lane
transaction identity. The staged PUBLICATION endpoint is per chunk; namespace
and resize transaction primitives do not activate whole-write publication.
`efs_client_read_refs` pulls a range and then pins cache entries one chunk at
a time without a final cross-lane version collect/revalidation. This is a
public-path gap to the specified contract, not proof that every multi-chunk
operation tears. Other read paths and actual request boundaries must be
included in the gate.

**Change/gate:** preserve the supported request's mutation identity/range,
connect all participating lanes to one atomic visibility decision, and validate
a whole read's collected mapping versions. Deterministically pause between
cross-lane proposals and between chunk fetches; a peer must observe all-old
or all-new for one accepted atomic request, never a splice. Cover partial
chunks, both FUSE write callbacks, read/ref paths, restart and leader change.
Keep the above-max_write kernel-interface limitation explicit. Coordinate
with D25 integration, W66 topology and W71 persistence rather than claiming
those primitive gates already establish I24.

**Forbidden:** equating a REPORT batch or successful per-chunk CAS with one
request-wide transaction; extending the atomicity claim beyond observable
FUSE request boundaries; closing from healthy non-racing POSIX tests.


<a id="w78"></a>

## W78 · Server wrapper trusts stale PID-file ownership (queue row op2)

**Class/state:** conditional operator correctness; closed Oct 11 on the
supported Linux identity-safe wrapper gate. Current-code NUC fixtures cover
absent/dead/invalid/unrelated/wrong-storage/stale-start records, matching daemon
and recorder retirement, and actual starts with stale records. Unrelated owned
fixture processes survive both start and stop. Timeouts retain processes;
daemon-internal shutdown remains W65.
[Closure evidence](../status/2026-10/devel-nuc-closure-20261010.md).
**Historical Oct 7 evidence:** `scripts/server.sh:kill_from_pidfile` reads the stored PID and
passes it to `kill_pid_graceful`. That helper checks only `kill -0`, sends
SIGTERM, then SIGKILL after about three seconds. Startup and path-based stop
both use this cleanup. No executable, start-time or storage/port identity is
checked before signaling. A stale PID reused by another process can therefore
cause an unrelated process to be terminated. This is conditional source
reachability, not a reproduced incident; no processes were signaled in review.

**Continuation repair (Oct 7):** `scripts/server_processes.py` validates numeric
PIDs, the actual executable, requested storage/port, process start identity and
boot identity. New PID files retain a sidecar identity record. Linux pidfd
signaling plus a recheck prevents a PID-reuse race around retirement. Legacy
numeric records require matching executable/storage. Graceful stop waits up to
60 seconds and fails with the process retained rather than escalating to SIGKILL.
NUC private wrapper fixtures prove invalid/unrelated/wrong-storage/stale-start
records cannot kill another process and a matching daemon receives SIGTERM.
Daemon-internal shutdown timing remains W65; no power-loss guarantee is inferred.

Recorder cleanup also validates the perf executable, recorded output path and
start/boot identity before pidfd SIGINT. NUC owned fixtures prove an unrelated
PID and a recorder for a different output survive; the matching recorder exits
via SIGINT. A timeout fails without escalation or racing report generation.

Rejected PUT traffic no longer teaches export fragment size: bounded body shape
and digest validation precede learning, with the same digest result reused for
admission. Baseline invalid 128 KiB payload with a wrong digest changed the
learned size and made a subsequent valid 64 KiB PUT fail. NUC wrong-digest and
truncated-body probes now leave valid subsequent PUT/GET working across buffered/
direct and one/two-root configurations; the corruption matrix still passes.

NUC owned TCP relay now deliberately drops committed CREATE, RENAME and UNLINK
replies before delivering bytes to the client. Exact request/identity retry
recovers the same inode/verdict; authoritative names reflect the completed
rename/unlink, and the subsequent GC/restart gate passes. This covers actual
lost replies. Max-concurrency, process restart and leadership-change replay
remain owed; no production session activation is inferred.

**Gate:** isolated wrapper fixtures for absent/dead/nonnumeric/reused PID,
matching daemon and unrelated live process; unrelated processes survive start
and stop. Verify identity again around escalation to address PID reuse races.
No cleanup test may operate on an operator's real storage/processes.

<a id="w79"></a>

## W79 · mkfs CLI advertises a name it silently ignores (queue row op3)

**Class/state:** operator observability bug; closed Oct 11. Both aliases'
current help, missing/malformed/excess arguments, ignored labels and repeated
initialization pass on NUC direct/buffered private clusters. A relay consumes
each alias's actual successful reply without delivering it; the CLI reports
failure, and an explicit retry preserves the authoritative namespace and salt.
This is single-export idempotency, not named-export creation or a reset.
[Closure evidence](../status/2026-10/devel-nuc-closure-20261010.md).
**Historical Oct 7 evidence:** `src/mgmt/efs_mgmt.c` general help advertises
`mkfs <node:port> <export-name>`, but `cmd_raft_mkfs` only parses `argv[0]`
and ignores extra arguments. Both mkfs aliases use that handler. Metadata
`efs_meta_apply_mkfs` returns OK for an existing root; the host reads back the
committed placement salt before distributing it. The command does not create
a second named export or fail because a supplied name exists. FUSE still
accepts a name token and builds a local shell with it; this is not named-export
creation. No cluster initialization was run in review.

**Continuation repair (Oct 7):** both aliases advertise the single-export
contract and optional ignored legacy label, explicitly explain the label on
invocation, and reject more than one extra argument before contacting a server.
NUC real-daemon tests repeatedly initialize through both aliases, preserve the
committed salt and an existing dentry, and verify excess arguments are refused.
Uncertain-reply initialization was additional coverage at that checkpoint;
the Oct 11 gate above completes it. Retired FUSE hints are addressed below.

FUSE now reports non-default legacy labels as ignored and uses the canonical
single-export name. Mount failure guidance refers to Raft status/root health and
raft-mkfs, replacing retired named-export/meta-table instructions. NUC private
mount with a compatibility label emits the notice and passes physical GC/restart,
quota and valid delayed-PUT fencing on all members.

**Gate:** both aliases' help and invocation tests; extra/malformed arguments
have an explicit outcome. Repeated initialization against the same intended
cluster preserves root, data and committed salt, including uncertain-reply
retry. This work does not authorize multi-export design or destructive reset.


<a id="w80"></a>

## W80 · efs-query presents retired placeholder statistics as real totals (queue row op4)

**Class/state:** operator observability bug; closed Oct 11 for the explicitly
retired QUERY_STATS endpoint. NUC nonempty authoritative namespaces and stored
fragment fixtures reject false totals in normal/raw output; help names the
retirement, and unsupported/legacy/malformed reply fixtures pass. Mounted
server-owned snapshot features and their remaining scale acceptance stay W92;
this closure does not claim implementation of legacy per-user totals.
[Closure evidence](../status/2026-10/devel-nuc-closure-20261010.md).
**Historical Oct 7 review:** `src/server/handler.c:EFS_MSG_QUERY_STATS` explicitly
notes that the whole-table query was retired, zeroes a reply and sends it.
`src/query/efs_query.c` accepts that reply and prints total files/bytes and
users as an ordinary successful result (also under `--raw`). The command
therefore has no current source path to report real filesystem totals. This
was source inspection, not execution against a live nonempty cluster.

**Continuation repair (Oct 7):** QUERY_STATS now sends an explicit one-byte
unsupported status; old clients safely reject its length. New efs-query returns
exit 2 with an unavailable explanation and no totals for that status or a legacy
placeholder reply. Malformed statuses fail with exit 1. NUC nonempty private
exports pass both normal/raw CLI checks in buffered/direct mode across one/two
roots; protocol tests cover unsupported, legacy and malformed replies. Actual
metadata-backed logical/per-user query integration remains unimplemented.

**Gate:** a nonempty isolated export must not produce a successful empty-store
claim in either output mode. If implemented, test create/write/unlink,
open-unlinked files, users, directory rollups, restart and query races against
an independent oracle. If retired, gate an explicit unsupported outcome and
update command help. Placeholder zero is not a GC completion signal and does
not diagnose the current reclamation incident.


<a id="w81"></a>


**October 21, 2026: binary removed.** `efs-query` and its help entry were
deleted, as the [dead-code audit](../reviews/dead-code-review-20261021.md)
recommended (P6, baseline R10). The server's `QUERY_STATS` handler still
answers UNSUPPORTED and never returns totals. `tests/live/raft_read_freshness.py`
and `tests/live/fragment_integrity.py` now check that refusal over the wire.
`tests/test_query_unavailable.py`, which tested only the CLI against a fake
server, was removed with the binary.

## W81 · Automatic directory spread responds to size, not pressure

**Policy accepted Oct 8 (D35):** sustained directory-local serialization wait and queue pressure plus activity; retain size trigger, use hysteresis/cooldowns and bounded fair migration. Exclude global overload signals; select explicit configurable thresholds from AMD measurements before activation. [Contract](../status/2026-10/accepted-namespace-scratch-20261008.md#d35--w81-sustained-contention-directory-spreading).

**Class/state:** accepted scalability requirement / feature gap; source-reviewed
Oct 7, awaiting triage. The directory protocol requires size OR sustained
serialization pressure to start spread, with the numeric pressure bound still
unspecified. `src/meta/dir_layout.c:efs_meta_dir_note_entry` starts SPLITTING
only when an added entry makes nents exceed `efs_dir_spread_min`.
`host_dir_spread_pass` drains directories already marked SPLITTING; it is not
a queue/latency/rate-based admission trigger. No automatic pressure trigger
was found in reviewed metadata/server paths. Explicit DIR commands and
size-triggered migration exist. No new hotspot measurement was performed.

**Next:** define and review the bounded pressure signal/admission policy,
coordinate it with W66 metadata scaling, and use the existing committed layout
transition/migration machinery. Do not invent a numeric trigger as documentation
or mistake old same-directory rate improvements for this feature's completion.

**Gate:** a hot directory kept below the size threshold can admit spread under
the agreed sustained-pressure policy, while cold/small directories do not
churn. Validate bounded migration, lookup/create/unlink/readdir consistency,
restart/leader change and fair progress alongside unrelated directories;
report offered load, achieved rates, tails and memory on a named build.


<a id="w82"></a>

## W82 · Completed read authority is reused by an isolated former leader

**Closed on targeted authority acceptance (Oct 7):** the NUC partition gate
now covers stored typed-publication receipts, cross-parent namespace transaction
source/destination/inode views, sessions and voter shrink/restore. An isolated
former leader remains reachable but refuses stale authority; the majority
commits the move and serves the current receipt. The extracted production
coordinator callback separately proves failed fresh authority returns IO before
any decision-table lookup, never absence. There is no standalone public
transaction-decision query RPC; the live gate exercises the namespace transaction
path and the unit covers its internal decision callback. Existing Raft units
cover delayed contexts/current-term completion. This closes stale-read reuse,
not D25 activation or W72 session integration.
See [next-five ledger](../status/2026-10/next-five-gates-20261007.md).

**Gate follow-up (Oct 7):** NUC configuration partition gate found and fixed a synchronous solo-proposal replication send-limit omission (`0960bf5b`). The deterministic regression failed before the fix; after the fix, the isolated old leader refuses reads across a voter change and restoring three voters catches up and serves current metadata. Transaction/publication partition gates remain. See [gate ledger](../status/2026-10/gate-30-rounds-20261007.md).

**Class/state:** linearizable-read correctness; core-model reproduction Oct 7.
`host_read_index` captures the local commit index and returns immediately when
`host_view_covers` sees a completed read index covering it. `try_commit` can
populate that coverage from a prior write quorum. `efs_raft_read_covers` has no
request freshness criterion; leader ticks send heartbeats but do not revoke
completed coverage merely because the leader has lost contact with a majority.
A higher-term message steps it down, but an isolated node cannot receive one.

**Reproduction:** an isolated copy of the existing in-memory Raft test elects
node 0 in term 1, commits A, and partitions it bidirectionally from nodes 1/2.
The majority elects node 1 in term 2 and commits B. After further old-leader
ticks, node 0 retains A and `read_covers(local_commit)` returns 1. The assertion
that later reads must not reuse that authority fails (exit 1). Retained
[patch](../archive/round5-stale-read-repro.patch) and
output (historical capture: `git show 2a36b7ac91e8737aaff99cb014f7a81db49c881f:docs/archive/round5-stale-read-output.txt`) establish this core path;
no live FUSE/server stale-read experiment was run. The host's covering-view
fast path is source inspection, not a model of its full networking stack.

This violates the purpose of quorum-backed authoritative reads if the cached
result is used for a later request. The
[Raft paper, §8](https://raft.github.io/raft.pdf) requires a majority leadership
check for read-only requests; previously committed writes are not perpetual
read authority. The architecture forbids clock-based leader leases.

**Implementation (Oct 7, follow-up round 1):** each new host request requires
`read_round+1`, so neither a completed round nor probes sent before admission
can cover it. AppendEntries echoes the round context in its existing fixed wire
slot; only successful matching-context voter replies count. Write commits no
longer create read authority. Completion requires a committed current-term entry,
application and unchanged configuration. Published host predicates use a coherent
sequence-checked snapshot. The pump credits election no-ops only through the
already-fsynced disk watermark, avoiding a fresh-read/first-write deadlock when
only the new leader and one follower survive.

NUC unit regressions reject delayed replies from completed rounds and revoke
read authority on higher terms. The private real-daemon
`tests/live/raft_read_freshness.py` cuts peer traffic in both directions while
keeping client RPC reachable: majority changes root mode, eight concurrent old
leader GETATTRs fail, then healed reads return the new mode. The continuation also tests majority-side
rename followed by stale old-leader LOOKUP, verifies explicit BUSY/NOT_PRIMARY
replies and that the old daemon remains alive and believes it is leader, then
checks the renamed lookup after healing. Session coverage creates epoch 1,
fences it to epoch 2 on the majority, verifies the isolated leader refuses GET
with BUSY/NOT_PRIMARY, and verifies epoch 2 after healing. Transaction/publication
views and configuration-change partition scenarios remain owed.

**Gate:** old leader serves A, majority commits B after isolation, then a new
read at the old leader must fail/retry, never return A as authoritative.
Cover delayed heartbeat replies, multiple concurrent readers, leadership and
configuration changes, current-term no-op and follower-forwarded reads. Repeat
through actual LOOKUP/GETATTR, transaction-decision and session/publication-view
RPC paths. No healthy POSIX result closes this partition gate.

<a id="w83"></a>

## W83 · Transaction decisions have no inspected retirement protocol

**Implemented Oct 22 on branch `devel-k07` (cluster gate NOTRUN):** the
retirement rule is in
[transactions.md "GC"](../how-it-works/protocols/transactions.md). The proof is
every participant RESOLVE verdict observed OK; retirement is the replicated
`EFS_MD_CMD_TXN_RETIRE` (verdict tombstone, then bounded cursor reclaim after a
60 s logged-clock retention); a reclaimed decision is an explicit unknown
(`EFS_ERR_STALE`, reader BUSY, DECIDE refused) via a replicated per-shard floor.
DECIDE now carries the participant set so recovery re-drives RESOLVE and RETIRE
for decisions whose proposer died. Unit gate: `tests/test_txn_retire` (bounded
count over 3000 transactions, late participant after reclaim, LSM crash/restart
replay byte-identical). Store format changed (DECIDE wire, decision value, two
new key kinds): fresh format only. Remaining gate: the cluster checks below.

**Class/state:** metadata lifecycle / bounded-state feature gap; source-reviewed
Oct 7. `efs_txn_decide` stores a decision keyed by coordinator shard and txid.
`efs_txn_resolve` and `efs_txn_drop` scan/delete INTENT, GUARD and REDUCE kinds;
the coordinator decision is outside those scans. Reviewed decision-key callers
only write/read it. No durable participant-acknowledgement or safe decision-GC
path was found. Transaction recovery resolves pending intents, not old decisions.
Thus the documented bound by active/recovering transactions is not established;
retained decision keys can grow with completed transaction history. No growth
benchmark or measured disk-cost claim was made.

**Next:** design the accepted safe retirement condition: every relevant
participant has durably acknowledged resolution and no eligible recovery/retry
can still require the decision. Track that proof explicitly. Do not delete
decisions by wall age, lack of locally visible intents, or an in-memory ACK.
A missing decision must not reinterpret a committed effect as undecided.

**Gate:** sustained completed transactions reach a defined retained-state bound;
crash between decision, resolve and acknowledgement; lagging/offline participant,
lost replies, old retry and coordinator restart all recover the same verdict.
Demonstrate safe crash-restart reclamation without depending on GC thread timing.

<a id="w84"></a>

## W84 · Namespace guard bounds reject supported deep/spread-directory work

**Closed Oct 9 for accepted D32 scope:** capacity returns explicit EOVERFLOW
rather than retryable BUSY; diagnostics distinguish ancestry/participant/lane
capacity from contention and missing entries. The144 envelope and all guards
remain. Exact/mixed boundaries, atomic authoritative refusal, cycle/progress,
full64-lane removal/replacement, exact144 PREPARE/COMMIT cold recovery and AMD
normal/fault full POSIX/peer/GC gates pass. Larger namespace protocol is deferred.
[Closure, retained initial cache-view discrepancy and evidence](../status/2026-10/w84-closure-20261009.md).

**Historical implementation and acceptance narrative follows; later closure
supersedes its old open-limit/gate statements.**

**Policy accepted Oct 8 (D32):** retain the current 144-participant product limit, with no fixed depth promise; require prompt atomic refusal and clear diagnostics. Larger-operation protocol is deferred. Earlier finite-limit asks below are superseded; remaining diagnostics/refusal and recovery gates govern closure. [Contract](../status/2026-10/accepted-namespace-scratch-20261008.md#d32--w84-bounded-namespace-transactions).

**Oct 8 AMD follow-up:** AMD direct-I/O/TCP now passes exact 144-participant coordinator death at both PREPARE and COMMIT, including cold atomic recovery. The existing depth 143 acceptance/depth 144 bounded refusal also passes. Full-ancestry versus a supported finite transaction envelope remains a product decision; no universal 143-depth promise follows from this fixture.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**TCP recovery follow-up (Oct 7):** ancestry guards now use the144-record envelope; depth143 succeeds and depth144 refuses safely within the8-second budget. Full64-lane removal/replacement and prepared/committed coordinator death (66 participants) pass cold. The fault gate found and repaired FUSE error-to-ENOENT mapping and split dentry/inode LOOKUP absence. Exact144-participant crash acceptance and an approved finite full-ancestry limit remain open. See [ledger](../status/2026-10/tcp-five-gates-20261007.md).

**Envelope follow-up (Oct 7):** the shared transaction capacity is now 144:
64 used-directory lanes plus 64 ancestry shards and fixed namespace participants.
PREPARE command buffers derive from participant/key/payload bounds rather than
512 bytes; lengths are validated before encoding. The previous post-encoding
size check could detect overflow only after the stack buffer was overwritten.
The one-byte count encoding is unchanged, and existing <=64-participant records
remain readable. All participating servers must be upgraded together before
larger transactions are admitted; downgrade while larger intents exist is unsafe.
See [acceptance ledger](../status/2026-10/w84-envelope-20261007.md). W84 remains open:
the independent 64-hop ancestry limit and leader-failure acceptance remain.


**Acceptance update (Oct 7, three-package round):** cycle/error distinction
and one shared eight-second rename retry budget are repaired. Exact guard and
participant helper boundaries pass; NUC direct maximum-envelope refusal and
restart recovery pass. Fully spread-directory support and boundary leader
failure remain open. See the [round ledger](../status/2026-10/three-package-gates-20261007.md).

**Gate follow-up (Oct 7):** NUC direct/buffered captured-inode opposite directory-move races pass: 16 races per mode preserve acyclic ancestry and retry progress. Maximum participant/hop-bound acceptance remains. See [gate ledger](../status/2026-10/gate-30-rounds-20261007.md).

**Class/state:** namespace completeness / admission gap; source-reviewed Oct 7.
`EFS_TXN_MAX_PART` is 64 for general transaction envelopes, but
`EFS_TXN_NAMESPACE_MAX_PART` remains 8. `host_pver_guard_chain` refuses once it
has eight ancestry guard records, even if another ancestor shares a shard;
its separate 64-hop walk bound is not the effective supported depth. Namespace
`host_parts_add` can hit its eight-distinct-participant limit earlier.

`host_rmdir` also returns BUSY after eight used-lane dseq guards on a HASHED
child. An empty directory whose historical used-lane set exceeds eight can
therefore be refused even after all children are removed. Equivalent hashed
replacement checks exist in the directory rename path. Repeating without a
layout/input change does not remove these static bounds. No live deep-rename
or emptied-spread-directory reproduction was run.

**Continuation repair (Oct 7):** namespace guards now use the existing 64-participant
transaction envelope; rmdir's pending-index array is sized for that envelope plus
its fixed overhead. No guards are discarded. NUC owned FUSE tests rename through
twenty ancestors, reject an ancestry cycle, and remove/replace empty HASHED
directories after sixteen distinct historical lanes were used. The fixture also
exposed a cross-group HASHED unlink: single-entry apply inferred placement from
an unordered parent-row copy. Parent/dentry group mismatch now uses captured-key
transaction preparation, including HASHED layout. Direct namespace plus physical
GC/restart gates pass. The 64-participant/64-hop ceiling remains; full-depth and
maximum-lane behavior, concurrent cycles and failover gates are still owed.

Admission failure now bypasses transaction cleanup before PREPARE in mkdir,
rmdir, unlink and link. Previously the shared cleanup used an uninitialized
transaction ID; NUC over-envelope empty-directory rmdir returned BUSY while
adding 64 DROP entries (commit sum 1661 → 1725). The fixed live gate preserves
the directory and refuses without those log mutations, then passes physical GC,
restart, quota and valid late-PUT fences. This fixes rejection safety; the fully
spread directory's permanent envelope limit remains explicitly open.

**Next:** reconcile bounded work with the accepted full-ancestry and all-used-
lane predicates. Document any approved product limit explicitly; otherwise
support the required predicate set without dropping guards. A bounded memory
allocation is necessary, but BUSY on permanently supported work is not a
complete overload policy. Coordinate envelope/buffer sizing and recovery gates.

**Gate:** rename below/above eight ancestry records (including same-shard
ancestors), concurrent cycle attempts, and empty HASHED directories with more
than eight used lanes; rmdir and directory replacement must preserve phantom
protection and make progress. Validate restart/leader changes, wire bounds,
status/errno and finite retry behavior. Do not weaken guards to pass the tests.


<a id="w85"></a>

## W85 · Path-hint eviction can relabel an ambiguous PUT retry as first-send

**Closed after an additional repair (Oct 7):** real lost-ACK/collision gates
exposed same-generation rerouting to a different node, leaving the accepted
original fragment outside the published mapping. `389a8baf` keeps an attempted
object's placement stable; only before its first send may unavailable nodes
be replaced. Untracked relocation is not safe ownership. Direct and buffered
fault-client gates with two roots per node now retain the generation, retry with
probe hints, have no duplicate fragment identities and quota charge equals the
physical inventory. Cold bytes, client/server restart and final deletion pass;
normal binaries exclude fault controls. First-send NEW optimization remains.
See [next-five ledger](../status/2026-10/next-five-gates-20261007.md).

**Round-6 current source:** a concurrent repair, now committed as `6d6056c3`, owns first-send
state in the PUT attempt and locks the root cache; cache misses on retry probe.
`tests/test_put_hint.py` is present. The GC checkpoint now reports
helper/concurrency and two-root accounting tests; this review did not rerun
them or independently establish release/restart acceptance. The
reproduction below retains the round-5 defect-bearing baseline.

**Class/state:** conditional storage/accounting correctness; hint-helper
reproduction Oct 7. D7 permits NEW only for a generation never PUT before;
an ambiguous/lost-reply retry must use a real root hint or probe (0).
`write.c:path_hint_get` remembers tried/valid in a 4096-entry direct-mapped
cache. A collision overwrites the tried record. Retrying the earlier PUT then
returns NEW again. The source comment says a collision only costs an access,
but this case suppresses the server's probe instead.

An extracted helper fixture uses node 1, chunk/fragment 0, inodes 1 and 4097,
which both map to slot 1959. First A, colliding B, then lost-reply retry A all
return 0xffffffff. Retained [fixture](../archive/round5-path-hint-repro.c) and
output (historical capture: `git show 2a36b7ac91e8737aaff99cb014f7a81db49c881f:docs/archive/round5-path-hint-output.txt`) reproduce the hint violation;
no end-to-end multi-root/store/quota experiment was performed. The helper's
existing lack of synchronization also requires a concurrency audit; the
sequential collision already suffices for this finding.

Server source treats NEW as skip-search, selects a writer root, and treats
that write as newly chargeable when quota accounting is enabled. An earlier
successful PUT with a lost ACK can therefore be charged again on the same
root or recreated on another root. These are downstream source concerns,
not measured quota drift or a diagnosis of the 40 GiB reclamation incident.

**Next:** own first-send versus retry state with the actual PUT generation/
request lifetime, or use a safe probe when history is unavailable. An evictable
performance hint must not assert nonexistence after an ambiguous outcome.
Preserve bounded state and audit races; do not recover certainty by guessing.

**Gate:** lost ACK, colliding cache entry, retry of the same object generation,
same-root and multi-root routing, concurrent PUTs and restarted clients.
One logical fragment has correct node usage, no stray duplicate roots and
readable identical bytes; retirement removes every legitimate object. Verify
first-send optimization still respects D7 and retries never falsely assert NEW.


<a id="w86"></a>

## W86 · Durable PUT tickets — staged ownership and revocation integration

**Class/state:** feature / safe reclamation; metadata implementation plus fixed-endian replicated admission/authoritative status transport committed (`b3a11877`, `0aaf7d32`), staged for production data-plane integration. The [GC checkpoint](../status/2026-10/gc-implementation-20261007.md#approved-unpublished-body-policy) records user approval of the narrow abandoned-upload policy; [D31](../status/decisions.md#d31--recorded-abandoned-upload-policy) indexes that record. This review creates no new approval and does not resolve D28's broader salvage question.

**Evidence:** `include/efs/put_ticket.h`, `src/meta/put_ticket.c`, metadata publication hooks and `tests/test_put_ticket.c` exist. Admission is bounded at 128 tickets per lane-shard/session; PUBLISHED joins the mapping batch; reclamation requires authoritative global and shard revocation state, and retirement preserves a sequence floor. The helper explicitly requires colocated authoritative session/shard views. Host/client admission and pure status transport now have AMD exact/discarded reply, collision, completed revocation and cold restart gates. Production mount/data-plane coordination still does not carry the complete lifecycle. [Transport evidence](../../results/measure/20261009-put-ticket-transport/README.md).

**Next/gate:** connect W72 mount sessions, versioned admission before every PUT, immutable object/digest validation, shard-local rejection floors, authoritative completed global revocation, durable storage fences, stable membership identities for captured member masks and all-configured-member deletion ACKs. Retain the ledger when any member is offline. Exercise lost admission/publication/deletion replies, coordinator/lane leader change, restart, late PUT and body revival; no live mapping can be collected. Gate integration with W43, W71 and W82 before activation.

**Forbidden:** deletion from age, disconnect, missing receipt, a local fence or another group's asynchronously applied cached state; treating staged metadata tests as production activation; promising salvage of all write-returned bytes.


<a id="w87"></a>

**Oct 10 UTC progress:** `22c8c1f9` retains budgeted immutable admission manifests
and captured client membership across ambiguity/revocation. `70daa5a4` binds
tickets through the actual durable publication/status/retirement endpoint and
cache consumption; mapping/PUBLISHED ownership is atomic. PUT identities are
mount-wide, separate from cache snapshot counters and namespace ACKs. AMD
direct/TCP same/cross-group lost-reply, actual leader-death and cold replay gates
pass, alongside core212/212 and peer64/64. These uploads still use legacy PUT
transport after admission: default FUSE flush/PUT, durable storage rejection
fences, stable server membership capture and abandoned all-member ACKs remain
open. [Current checkpoint](../status/2026-10/dependency-package-20261009.md#retained-put-ownership-and-ticketed-publications--oct-10-utc).

**Oct 10 merged storage-barrier progress:** durable full-UUID storage-session
certificates and every-current-member seal/check are implemented. FINISH now
logs the verified epoch and preserves incomplete-barrier BUSY/STALE instead of
reporting success. AMD injected certificate-sync EIO and four-member cold-floor
gates cover these primitives. This does not close production PUT validation,
default flush, durable per-ticket membership or abandoned-member deletion ACKs.
See the [merged checkpoint](../status/2026-10/dependency-package-20261009.md#merged-baseline-and-durable-storage-session-barrier--oct-10-utc).

**Oct 10 ticketed receiver progress:** actual typed publication helpers now
upload via a fixed-endian ticketed receiver. It checks fresh ADMITTED/FileID
views, exact fragment digest/destination/configured geometry and guards storage
with the durable session floor. Three real unpublished fragments survive cold
restart; completed revocation rejects actual late uploads on every destination.
Default FUSE flush, durable per-ticket membership capture and all-member abandoned
collection remain open. [Checkpoint](../status/2026-10/dependency-package-20261009.md#exact-finish-apply-and-ticketed-put-receiver--oct-10-0600-utc).

## W87 · Buffered concurrent append loses records under broader load

**Oct 22 efs2 reproduction attempt (K9):** a new exact append oracle
(`tests/live/append_oracle.py`, classification unit test in `make test`) ran 23
rounds, 19,597 acknowledged records, on a private 3-daemon TCP buffered cluster
under churn/GC, a 4 MiB client cache and concurrent POSIX load. No record was
lost, duplicated, torn or reordered warm or cold. Not reproduced on devel
`7c510c60f`; INCOMPLETE, no root cause or fix; keep W87 open. Bounded rerun NOTRUN.
[Summary and commands](../status/2026-10/w87-append-oracle-efs2-20261022.md).

**Oct 11 NUC integration acceptance:** merged fixed core passes full POSIX
216/216 and peer 67/67 in both direct and buffered modes. An additional focused
round per mode combines four two-mount persistent/per-record-close APPEND
writers with GC of 128 files: 800 exact warm/peer/cold records per round and
zero physical/quota state after cleanup. These green results do not isolate
the original missing-record cause or replace repeated original-load acceptance;
keep W87 open. [Retained failures and new gates](../status/2026-10/devel-nuc-integration-20261011.md).

**Oct 8 AMD follow-up:** Retrieved the original NUC failure TSV/manifest: missing W1S0002 and W0S0004 records, beyond first-record loss. AMD broad buffered POSIX 216/0/1 skip and peer 64/64 pass, plus mixed-close append during GC and 800 exact cold records. The separate identical-RPC reservation race is fixed, but is not established as this incident's sole cause.
See [the package evidence](../status/2026-10/amd-functional-gates-20261008.md).

**Class/state:** correctness investigation; failure recorded in the Oct 7 [GC checkpoint](../status/2026-10/gc-implementation-20261007.md#tests-and-limits). Fixture `/data1/efs/evidence/gc-buffered-3ohdte4d` reportedly passed focused GC checks but failed both broad POSIX concurrent-append cases with missing records. Ten isolated repeats subsequently passed; they do not erase the original failure. Raw remote fixture logs were not inspected in this round.

**Next:** retain failing results, process/source hashes and reservation/publication traces; record the traced full buffered rerun's outcome. Distinguish append admission offsets, identity replay, byte ownership and publication before assigning a cause. W64 concerns durable failover replay; it is related coverage, not a proven explanation of this loaded buffered failure.

**Gate:** full buffered single/peer POSIX plus repeated concurrent append under the original broader load, exact expected records/offsets/bytes, no missing/duplicate records, and a focused regression for the isolated cause. Retain a failing run even if focused repeats pass; record fixed-build identity and cold verification. Do not label buffered production acceptance complete from isolated repeats.


<a id="w88"></a>

## W88 · Legacy span replay loses idempotency after folded-history eviction

**Oct 9 staged recovery update:** immutable budgeted client requests now resolve
authoritative per-publication results before releasing cache ownership, preserve
only writes newer than a committed snapshot, and retain retirement identities
through lost ACKs independently of cache bodies. AMD actual cache/host gates
preserve peer bytes, return the original committed locator after supersession,
and reject retired replay after cold restart. Fresh typed overlays require
complete matching fences; legacy truncate interop updates authority/history
with the stamp atomically.
[Checkpoint and evidence](../status/2026-10/dependency-package-20261009.md#retained-typed-publication-writeback--staged-amd-gated).
This driver is staged. Default FUSE REPORT/PUT still uses the legacy flow, so the
original W88 span-history-eviction bug remains open until production integration
and its full eviction/re-PUT/session/leader-change gates pass.

**Class/state:** publication/retry correctness; isolated metadata reproduction Oct 7, round 6. D1 requires a folded span retry to be a no-op; I16 requires byte-identical retries not to repeat effects. This finding concerns the active legacy path, not the staged durable-result receipt/floor design.

**Evidence:** `meta_apply.c:publish_inner` suppresses a legacy span replay while its generation/range or a folded len-zero tombstone remains in the eight-entry trailer. New spans evict oldest tombstones to make room. After eviction, the old same-epoch span can append again to the current base. `raft_host.c:host_pub_pack` checks `chunk_holds`, but a first span with `base_gen == 0` has no later base-generation check; `pack_publish_cmd` carries neither a durable publication receipt identity nor a retirement floor for this legacy path.

The [retained fixture](../archive/round6-span-replay-repro.c) uses the actual metadata apply code over in-memory KV: publish eight one-byte spans, fold them, publish a later full image, append a disjoint new span (evicting the oldest folded identity), then retry the original span byte-for-byte. Result: OK and one live delta naming the old object over the later base. Output (historical capture: `git show 2a36b7ac91e8737aaff99cb014f7a81db49c881f:docs/archive/round6-span-replay-output.txt`) fails the no-reintroduction assertion. This is a metadata-state failure, not a byte-level/FUSE/network reproduction; physical object availability and host packet acceptance require the next gate.

**Next/gate:** use the staged durable identity/verdict/retirement primitives where appropriate, and carry their authority through production REPORT before claiming D1 replay safety. Distinguish a genuinely new write from an ambiguous retry after later writes. Test lost original ACK, history eviction, later overlapping full/span writes, old objects retained and GC/re-PUT, restart/leader change and exact bytes through the actual host/FUSE path. Retired identities must fail closed rather than resurrect effects; bounds must apply to admission and retained identity state.

**Forbidden:** treating an evictable eight-entry trailer as durable replay authority; raising its size as a safety proof; introducing a chunk lock or silently weakening D1/I16. No new design approval or execution priority is created here.


<a id="w89"></a>

## W89 · W23 TSV field merging corrupts derived acceptance metrics

**Acceptance update (Oct 7, three-package round):** the unchanged production
1 GiB L0 cap is reached in a NUC engine experiment. Deferred memtable idle
drain and concurrent unapplied-WAL truncation defects are repaired with
old-binary reproductions and crash/recovery tests. This does not establish
a stalled Raft follower memory/lag bound. See the
[round ledger](../status/2026-10/three-package-gates-20261007.md).

**Class/state:** closed verification defect (Oct 10 AMD round); raw-evidence/source confirmation Oct 7, round 6. `tests/measure/w23_stalled_compactor.sh:sampler` inserts `${ko}` as one tab field even though it contains four space-separated KV values. Rows have nine fields under a twelve-field header; the peak reducer assumes twelve, shifting L0/RSS/lag/pump/error columns. The retained Oct 5 SUMMARY falsely reports n_l0 zero and assigns RSS values to l0_bytes. Its “stall never bit” interpretation is withdrawn.

**Evidence:** original samples (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261005-040810-w23-stalled-compactor/samples.tsv`), node3 log (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261005-040810-w23-stalled-compactor/s3.log`), corrected expansion (archived raw evidence: `archive/raw-evidence-20261021:docs/archive/round6-w23-samples-corrected.tsv`) and [recomputed peaks](../archive/round6-w23-peaks-corrected.txt). Node3 logs L0=22 / 3,367,253 bytes during the 04:08:29–04:08:56 park; corrected samples confirm these peaks. Node1 peaks at 4 / 105,281, node2 at 13 / 1,366,435. Recorded RSS peaks are 30,316 / 25,936 / 25,624 KiB. These are samples, not guaranteed continuous maxima. All sample lag peaks are zero; the 27-second RSS-threshold run does not prove a follower pressure bound.

**Implementation (Oct 7 continuation):** the sampler serializes twelve explicit
fields through `tests/measure/w23_samples.py`. The reducer validates the header,
field counts and numeric types, fails on malformed rows and preserves unavailable
observations as `NA`. Counter peaks survive resets. NUC synthetic tests cover
all distinct fields, the historical nine-field shape, bad values, missing values
and counter resets; driver shell syntax passes.

**Oct 8 decision:** D30 now approves bounded pre-proposal admission and replica-aware pacing, with bounded client queues and recovery/cleanup reserves. Committed work must remain durable; a slow follower must not indefinitely stop a healthy quorum. [Contract and gates](decision-contracts.md#d30--bounded-admission-and-replica-pacing).

**Closure (Oct 10 EDT / Oct 11 UTC):** the fresh AMD fault-enabled TCP
fixture reaches the unchanged 1 GiB follower cap after 2240 acknowledged 1 MiB
writes, preserves healthy-quorum progress, recovers with InstallSnapshot and
checks exact cold values on three replicas plus the FUSE payload oracle.
All 276 TSV observations match every raw JSON field. The driver now requires
this comparison before PASS; focused regressions reject shifted values, lost
rows and fabricated availability. [Current evidence](../status/2026-10/amd-non-rdma-20261010.md#w89).
The Oct 8 policy implementation and this fresh pressure gate satisfy W89's
measurement-correctness acceptance. D30/W23 production activation, universal
memory/lag bounds and sustained permanent-stall throughput remain open.
The original record and withdrawn interpretation remain retained.

**Forbidden:** accepting shifted/missing fields as zero, claiming no effect or a bound from the old summary, or silently replacing original evidence.

<a id="w92"></a>

## W92 · .efs/find and .efs/stats server snapshots and large namespace acceptance

Oct 10 closure work remains active at the user's request. Aggregate retained-cache
admission, durable partition checkpoints/catch-up and bounded incremental discovery
pass focused/full native and private live/fault gates. Ten-million-entry pilots
pass complete streaming, guest kernel-cold recovery and concurrent retained/new
exports with all rollup fields and sampled inode attributes checked; builder
scratch remains 3.69 MiB, separately from authoritative KV memory.
The actual 2^32-entry process has populated all 4294967296 entries and is building
its disk catalog; full export/mutation/recovery verdicts remain outstanding.
Normal Xorinox files/direct-I/O/TCP runs `cf4e365a`, including fixed-budget
external-merge and raw-record/slot batching. Its full native, Mac NFS, Linux
NFSv4.0 and native FUSE command/payload oracles pass. The previous cdc13b88
checkpoint also passed 96 fresh Mac queries and all 423 prior fixture payloads
after cold restart. The active `w92-2p32-raw-batched-v6` run reuses the complete
source population; previous build-only runs were intentionally superseded
with evidence preserved. Its corrected kernel-cold watcher remains queued. Separate index/stats/final persistence phase diagnostics pass native/live/NFS
gates; the newest ten-million-entry complete recovery passes with 3864520
builder bytes. Normal mounts are restored with commands disabled; acceptance-only mounts are retired.
The persistent policy passes live/cold/quorum/lost-reply/ceiling/fault gates.
The real 400 GiB writer's initial CREATE PROTO failure and acknowledged 124983
files are preserved. The unrouted BUSY retry fix passes focused/full native;
the fixed client rehashed all acknowledged prefixes and continues, with its
complete cold/hash/export verifier queued. Neither large gate is complete.
[Closure ledger](../status/2026-10/query-cache-closure-20261010.md).

Oct 10 incremental checkpoint: fixed 1024-item change/ancestor sets reuse immutable
derived partitions and recompute exact affected rollups, with full-build fallback.
Three Xorinox profiles pass 6000-file oracles each (124 / 165 / 159 files/s); cache
refresh coalescing reduces sampled cost. Full sequential discovery, aggregate
cache capacity and scale/fault acceptance remain open.
[Implementation, profiles and gates](../status/2026-10/query-cache-incremental-20261010.md).

**Oct 9 disk backend progress:** [implementation checkpoint](../status/2026-10/query-disk-backend-20261009.md)
records the persistent partition backend, bounded scratch, immutable generation
leases and validated cold restore. Functional differential and private live
gates pass, including clean Xorinox mutation queries after an explicitly authorized
wipe. Per-generation logical disk budgeting is implemented in `47e7b886`.
At that checkpoint derived-stat refresh still performed a full disk pass. The
Oct 10 incremental checkpoint above supersedes this limitation; aggregate
cache-space budgets and the scale gates below remain open.

**Oct 9 tiny-file profiling:** fixed read windows and immutable-file persistence
reuse deployed as `6e841662`; identical 25425-file metadata copies show median
unchanged refresh 1.977 → 0.955 seconds. Unit preads fall 50.2%. Live creation
225 → 85 files/s remains a confounded follow-up, not a cache-only verdict.
See [indexed checkpoint](../status/2026-10/query-cache-tiny-profile-20261009.md).
Incremental stats were still open at this checkpoint and are now implemented
by the Oct 10 work above; aggregate disk control remains open.

**Oct 9 additional three rounds:** exact inode matches stop early, raw key/value
bytes use one bounded write and new raw/index files retain one checked writing-
handle fsync rather than a duplicate final barrier. See [indexed evidence](../archive/status-20261011/query-cache-three-rounds-20261009.md).
Controlled traces reduce preads and pwrites; no namespace-growing live speedup
is claimed. Persistence failures retain the old checkpoint.


**Oct 9 merged-source further rounds:** exact raw-key slot reuse, eight-row
candidate writes and four fixed LRU windows reduce controlled preads 78.0% and
pwrites 23.6%, preserving fsync counts. Three alternating trials show 29.1% lower
median process CPU; live growing-namespace creation rate is not a speedup claim.
Fixed candidate scratch is 2897032 bytes, below the tested 4 MiB budget.
Merged-source native, POSIX core/concurrent/extras and cold persistence evidence
is [indexed here](../archive/status-20261011/query-cache-merged-three-rounds-20261009.md).
Full derived passes and aggregate cache-space admission remain open.

**Oct 10 integration and three further profiles:** all captured branch tips are
included; parent rollups coalesce in canonical dentry order and cached descriptor
hits use a bounded 16 KiB index. Actual-source fault, differential and quota gates
pass. [Indexed checkpoint](../archive/status-20261011/query-cache-next-three-rounds-20261010.md)
records controlled measurements, all-node profiles and restart validation.
Frozen preads fall 39.1%, pwrites 34.9% and median process CPU 15.0%; fsync
counts stay unchanged, with 2914016 accounted candidate bytes below 4 MiB.
Full derived passes and aggregate cache capacity remain open.

**Oct 9 user requirement — billions of files:** W92 remains open until the persistent,
partitioned disk-backed index demonstrates bounded memory and correct operation
at the required scale. Target namespace cardinality is **2^32 files**;
this is a design/validation target, not a demonstrated EFS capacity. The RAM reference
backend retains the complete query catalog in RAM; the default disk backend has
bounded builder scratch but has not demonstrated that scale. In the RAM reference
backend, partition reuse and bounded result paging reduce work/output without
bounding resident memory as the namespace grows. The earlier NUC RAM-backend run
reached its 1024 MiB catalog cap near 1.25 million files and left stale snapshots. The earlier recovery
below applied to a smaller namespace and does not resolve this scale issue.
Raising the cap is not acceptance of the requested architecture.

**Required implementation:** persist shard/partition indexes; use bounded caches,
builders, queues and query/export buffers; incrementally apply metadata changes
with durable watermarks and bounded catch-up/recovery; maintain incremental
per-partition statistics. Preserve permission checks, immutable per-open output,
truthful age/completeness/error reporting and retained-snapshot lifetime without
pinning a complete namespace in RAM. Indexed lookup, bounded display and full
streaming export must not require a full in-memory catalog or rebuild on command
access. Define supported predicates and access plans honestly: substring searches
may require bounded disk scans rather than claiming every predicate is an index seek.

**Scale gates before closure:** document per-node/shard memory and disk budgets,
64-bit count/offset arithmetic and every protocol/storage cardinality limit;
prove bounded RSS/queues/build scratch at increasing cardinality, cold caches,
concurrent mutations and exports; test restart, disable/re-enable catch-up,
publisher loss and interrupted recovery against an independent oracle. Add a
partitioned synthetic-index gate exercising at least 2^32 entries, plus staged
real-filesystem gates within measured space/inode limits. Record synthetic and
real evidence separately; synthetic index acceptance does not certify end-to-end
EFS capacity. Measure foreground latency, query latency and freshness under load.
Full implementation acceptance and these scale gates remain pending. See
[architecture requirement](../status/archive/virtual-find-stats.md#billions-of-files--disk-backed-bounded-memory-catalog)
and [five-minute evidence](../status/2026-10/tiny-file-five-minute-profile-20261009.md).

Oct 9 CPU/memory follow-up: deployed `a62cbd5f6ca2` on NUC. Immutable decoded
inode/stat blocks are retained per partition with lane dependency invalidation;
mutable rollups are allocated only for directories. Publication recovers beyond
the former 1 GiB cap failure without raising the cap. Differential/lifetime,
full native, POSIX 212/212, peer 64/64 and restart/command/export gates pass;
loaded pinned export returns 1,187,139 unique paths. Global lookup-index and
pointer-vector work remain. See [measured results](../status/2026-10/find-stats-refresh-cpu-20261009.md).
This performance result does not close unrelated scale/fault/NFS acceptance.

Activated Oct 8, 2026 by user. Branch `devel-find-stats`, baseline `e86b85ac`.
Current user scope replaces synthetic `.find`/`.stats` with `.efs/find` and
`.efs/stats`; W91 supplies Python commands and versioned query paths. Real
legacy-named user entries are preserved. The [command implementation checkpoint](../status/2026-10/efs-commands-20261008.md)
records opt-in FUSE integration, wire v2 JSON, immediate ls, permissions, immutable
results and private POSIX/peer/restart/resource gates. W91/W92 remain open for
loaded/scale/fault/export-policy/NFS acceptance; W90 expiry is separate.

Oct 8 follow-up: transaction-specific refresh fence, tombstone scan/deadline bounds,
retained allocation compaction and sampled lag diagnostics implemented. Clean
`ecabac6ff587-commands-d2573704` passes POSIX 216/0/1, peer 64/64, sustained-write
publication/payload oracle, publisher loss/rejoin, noexec, cold opt-out and restart
oracle. [Evidence and remaining acceptance](../status/2026-10/efs-command-followups-20261008.md).
This does not close 400 GiB, persistent remote export-policy or NFS/macOS gates.

Server startup disablement now uses `EFS_COMMANDS_SERVER=0` on every daemon:
no query worker/catalog, no dirty tracking, zero advertised query features and
both query versions refused. Re-enable rebuilds all partitions from current
persisted metadata, without an accumulated query-index queue. See
[policy and catch-up gates](../status/2026-10/efs-command-policy-20261008.md).
This is distinct from future live replicated per-export policy transitions.

Nine successive NUC command profiling rounds target immutable KV searches, Python
import lookups, redundant root reads, scoped-search ancestry, compact inode lookup,
native path validation, repeated parent reads and serialized query consumption.
Rounds 8–9 add CPU/storage/concurrency measurements: the hardware-ceiling claim
is not supported; bounded mount admission and repeated lookup/open snapshots
remain software costs. Raw perf
callgraphs, strace, timing samples and correctness evidence are retained in the
[command performance report](../status/2026-10/efs-command-performance-20261008.md).
The measurements do not close the separate scale/platform acceptance.

Oct 8 command options add long metadata display, date/size/name ordering and
server-side type, size and modification-time predicates. [Usage and acceptance](../status/2026-10/efs-command-options-20261008.md).
Expiry coverage is explicitly limited to unavailable/refusal behavior; W90
lifecycle implementation and gates remain open.

**Oct 8 New York publisher CPU investigation:** node 2's background query
publisher consumes about 90% of sampled cycles. Despite reusing all but 8–13
partitions, each 1.3–1.5 s build refolds the global million-inode catalog and
rebuilds its edges/rollups. Catalog accounting is 897 MiB against a 1 GiB cap.
Incremental folded metadata/rollups, explicit CPU/freshness budgeting and
memory-per-entry acceptance remain W92 work. Follow-up commit `5084f8c2d557`
reuses dependency-valid folded stats and namespace contributions, deployed on
NUC: warm median 508 ms versus about 1.4 s. Global reconstruction remains.
Loaded broad command gates also hit the separate million-entry scan cap and
retry EFS_ERR_BUSY; scoped traversal/paging and explicit limit errors remain open.
[Perf/strace evidence](../status/2026-10/find-stats-refresh-cpu-20261009.md).

**Oct 9 bounded commands and export:** `30634dd1` + `abcd9b7b` implement a
100-result display default, `--limit`/`--size` up to 10,000, truthful additional
result notices, and `--file PATH` streaming from a retained immutable catalog.
NUC both mounts pass 100/10,000 result caps; full export returns 1,068,326 unique
paths (78,196,854 bytes) in 22.0 s. Per-page scan budgets and continuations remove
the old global million-entry ceiling for the new command protocol; legacy
protocol limits remain. Global ordering/top-N is not supplied: display sorting
is within the selected subset, and export uses index order. W92 stays open for
remaining payload-scale/platform/CPU/memory acceptance, not the old all-results
response requirement. [Contract and evidence](../status/2026-10/efs-command-pages-20261009.md).


**Oct 8 New York loaded-namespace investigation:** devel merged into
`devel-find-stats` at `ab050595`. NUC root `.efs/find .txt` exceeds the 16 MiB
JSON response cap at roughly 992k files; it returns EOVERFLOW with zero partial
bytes, while exact and directory-scoped queries pass. Add limit-specific
command diagnostics and bounded immutable-snapshot paging with complete/sorted
output semantics before claiming large-result acceptance. This is not fixed
by the investigation. [Evidence and code path](../status/2026-10/find-output-overflow-20261009.md).

Scope and mandatory acceptance: [virtual interfaces](../status/archive/virtual-find-stats.md).
NUC target: staged population toward 400 GiB real logical payload, with a large
small-file namespace, two cold mounts, shard-distributed queries and measured
node/RPC work. NUC existing data is preserved. No silent limit truncation,
client-local authoritative stats or rebuild-on-cat acceptance.

Commands execute on supported clients with Python 3, operate on their containing
directory independently of working directory, and use bounded versioned server
queries. Reading command source must not execute a query. Reuse the implemented
server catalogs, partitioned name indexes and rollups; do not download a client
tree or rebuild on command invocation. Background refresh uses change/time N/T
with source watermarks, truthful age and failure diagnostics, including rename-only
workloads. Enforce current caller permissions and authorization-safe caching;
pin immutable per-open results without promising a whole-tree atomic snapshot.
Expose completeness, accurate errors and explicit resource limits; support safe
human output, JSON and NUL-safe output for unusual names.

**Acceptance:** real `.efs/find` and `.efs/stats` invocation from two cold mounts,
different working directories, symlink/noexec cases and unprivileged users;
mutation/rename/hardlink/size freshness, permissions and revocation, immutable
multi-read/seek, invalid arguments, output/visit/deadline/memory pressure and
restart/leader/outage/import recovery. Update virtual-interface and POSIX/peer
tests to the replacement commands. Verify removal of legacy synthetic interfaces
without deleting or hiding real user entries. NFS/gateway support requires its
own credential/path/invocation gates. Expiry filters depend on W90 implementation.

NUC target remains toward 400 GiB real logical payload and a large small-file
namespace, preserving existing data. Measure node/RPC work, loaded latency and
RSS; retain checksums and exact builds. No silent truncation or unmeasured
performance acceptance.

**Historical implementation evidence:** activated on `devel-find-stats` from
`e86b85ac`; server catalog/RPC/FUSE integration passed private virtual gates,
POSIX 216/0/1, peer 64/64 and restart-oracle tests. Merged code `c22754236b38`
was deployed to NUC Oct 8; both mounts passed stats and write/fsync/peer-read/find
smoke checks using the legacy interfaces. This is reusable engine evidence,
not acceptance of `.efs/find` or `.efs/stats`. Replacement command implementation,
large-tree/load/checksum and remaining fault/gateway gates stay open.


<a id="w90"></a>

## W90 · Scratch-file expiry metadata and safe lifecycle

**Oct 12 user scope:** deferred for now. `devel-efs` focuses on non-expiry
`.efs` commands; retain truthful unavailable/refusal behavior for expiry options.
The accepted design below is retained, with no implementation or activation
authorization inferred from this work profile.

**Policy accepted Oct 8 (D33):** opt-in fixed expiry, no universal TTL, owner renewal within operator limits, singly linked regular files and safe conditional namespace deletion. This supersedes the initial open-policy discussion below; initial implementation closed Oct 12 after both NUC matrices passed. [Contract](../status/2026-10/accepted-namespace-scratch-20261008.md#d33--w90-opt-in-fixed-scratch-expiry).

**Class/state:** feature; closed for accepted D33 initial scope, Oct 12, 2026. Recorded Oct 8, 2026 at the user's request.
No universal default retention period is selected. The proposal below is historical; the accepted D33 contract governs.
[Design and open decisions](../status/archive/scratch-expiry-interface.md#proposed-expiry-metadata-and-policy).

**Scope:** explicit replicated file deadlines, directory-default TTL for new files,
inspection and authorized renewal/clearing, a durable shard-local deadline index,
and bounded conditional namespace deletion followed by ordinary GC. Preserve
POSIX timestamps and open-unlinked lifetime; distinguish due, removed and physically
reclaimed. Bind expiry to FileID and policy revision so renewal, rename and path
reuse cannot turn stale work into deletion of a different file. Expose effective
expiry to W91 and optionally through a defined extended attribute.

**Implementation branch (Oct 12):** `devel-expiry`, based on
`release-v0.3.2-pre-alpha` at `3a41493591dcede820700db7d934da9dc10f07ee`.
Implement accepted D33 policy; hard links to expiring files and enabling expiry
on multiply linked files are refused. Symlink and recursive directory expiry
remain outside initial scope. Audit namespace/open-reference/GC integration,
including W72/W86 and the [GC checkpoint](../status/2026-10/gc-implementation-20261007.md).
Age alone never authorizes deletion of unpublished fragments. Test on NUC with
TCP, direct I/O, FILES storage, `.efs` disabled.
Normal and clock-fault matrices at `0e975936` PASS: expiry/recovery/physical GC,
216/216 core and 67/67 peer tests in each. [Evidence and reproduction](../status/2026-10/expiry-implementation-20261012.md#final-qualification--pass).

**Oct 12 follow-up complete:** readable management path inspection and worker
status; expiry-specific confirmed namespace file/observed logical-byte counters,
separate from all-cause physical GC totals. Normal 24/24 and fault 25/25 gates,
30-minute two-mount soak (1,644 expirations, six restarts), and both core/peer
matrices PASS. [Evidence, limitations and commands](../status/2026-10/expiry-inspection-soak-20261012.md).

**Oct 12–13 follow-up PASS:** `--expire-after`/`--renewal-limit` plus duration/help
regressions; three 10,000-file queues including mid-drain restart and global
disable/re-enable, physical/cold checks, core 216/216 and peer 67/67. Default
single-group cleanup took 22–23 minutes per 10,000 due files (eight attempts/pass,
normal 1s yield); this is asynchronous eligibility, not immediate disappearance.
Peak sampled RSS rose 185→263→392 MiB across phases, within the 512 MiB fixture guard
but not proof of a memory plateau. Worker cadence and retained-metadata/memory
investigation remain performance follow-ups, without attributing an expiry leak
or claiming a hardware ceiling. [Exact-source evidence and reproduction](../status/2026-10/expiry-backlog-20261012.md).

**Oct 13 performance follow-up:** `afbce294` bounds command-cache retention,
uses Linux file-backed derived indices with cold residency eviction, and shortens
progressing expiry backlog yields. All 30,000 files pass restart/off-on, physical
and cold checks; drains 212–218s versus 22–23min, sampled peak node RSS 60–72 MiB
versus 185–392 MiB. Foreground p95 is higher; no universal memory/hardware ceiling
claim. Normal 24/24 and clock-fault 25/25 lifecycle gates, core 216/216 and peer
67/67 in both builds, plus cold physical/queue/quota/fencing gates PASS.
[Exact measurements and regression evidence](../status/2026-10/expiry-rss-cleanup-20261013.md).

**Oct 13 foreground fairness follow-up:** `99f6ef0c` retains fast physical GC,
spreads expiry into two-file bursts, and schedules broader housekeeping at its
ordinary cadence using monotonic deadlines. Matched 30,000-file restart/off-on
run PASS: p95 29.2/32.9/33.0 → 23.3/19.7/21.2ms, physical drain
216/212/219 → 153/159/165s; normal 24/24, POSIX 216/216 and peer 67/67 PASS.
Clock-fault 25/25, core 216/216, peer 67/67 and cold physical/queue/quota/fencing
gates also PASS. Peak RSS 76.1 MiB; isolated maximum-latency outliers remain. Fully separating
physical GC was tested and rejected because reclamation lagged.
[Measurements, rejected experiment and reproduction](../status/2026-10/expiry-foreground-latency-20261013.md).

**Gate:** focused renewal/deletion, path-reuse, rename, hard-link, open-file and
concurrent-publication tests; clock jumps, leader change, restart, retries and
offline storage-member fault gates. Bound worker/index resource use, verify
namespace coherence and physical reclamation independently, and run existing
POSIX/peer suites. Record build identity and retained evidence before closure.


<a id="w91"></a>

## W91 · Directory-local virtual .efs command interface

**Oct 11 NUC merged integration:** focused two-mount `efs_commands.py` and
`efs_command_options.py` gates pass in direct and buffered private fixtures:
truthful stats/peer convergence, permissions/hidden descendants, immutable
output, raw/NUL names, query identity exhaustion/recovery, sorting/filtering,
formatting and zero physical/quota state after cleanup. Expiry arguments remain
unavailable/refused; this is not expiry deletion, NFS or large-scale acceptance.
[Integration evidence](../status/2026-10/devel-nuc-integration-20261011.md).

**Policy accepted Oct 8 (D34):** opt-in `.efs/` commands, initially readable Python 3 scripts with bounded versioned query paths and immutable results. Real entries take precedence; NFS support requires separate gates. This supersedes the initial open-policy discussion below; implementation remains open. [Contract](../status/2026-10/accepted-namespace-scratch-20261008.md#d34--w91-directory-local-efs-commands).

**Class/state:** usability feature; accepted D34 policy. The Oct 8 proposal below is historical; W92 and its newer evidence govern implemented find/stats commands. Remaining expiry/help/list and compatibility gates retain their separate scope.
[Interface design](../status/archive/scratch-expiry-interface.md#preferred-user-experience).

```sh
/scratch/.efs/help
/scratch/.efs/ls
/scratch/.efs/find --expires-within 2d
/scratch/.efs/stats
```

**Scope:** a synthetic read-only `.efs/` directory containing executable command
bytes, with commands scoped to the containing directory regardless of current
working directory. Provide discoverable help, expiry-aware listings, bounded
find queries and readable statistics. Human output distinguishes never, due,
pending deletion and unavailable; offer exact timestamps and safe machine output.
The client OS executes scripts; reading their source must not execute queries.
Keep structured data/query interfaces separate. `.efs/find` and `.efs/stats`
replace the legacy synthetic interfaces under W92; compatibility is not required.

**Next:** specify interpreter/platform support, argument/query transport without
an installed EFS utility, reserved-name collisions, noexec behavior, symlink and
NFS path resolution, versioning and feature disable semantics. Reuse the
[virtual-find/stats correctness requirements](../status/archive/virtual-find-stats.md),
including server-owned indexes/rollups, permission-safe caching, immutable per-open
snapshots, freshness and explicit limits. W90 supplies expiry metadata; help and
non-expiry listing/statistics can be designed independently. Do not filter a full
client-downloaded tree as the implementation of a bounded server query.

**Gate:** real command invocation from different working directories, filenames
with whitespace/newlines/control characters, argument safety, interpreter/noexec
and supported gateway clients. Verify unprivileged access, permission changes,
snapshot coherence/freshness, explicit partial/error outcomes and bounded memory,
RPC work and runtime. Cover namespace collisions and feature transitions; run
existing virtual-interface and POSIX/peer checks with exact build evidence.

<a id="w93"></a>

## W93 · Broader durable Raft group commit for tiny-file metadata

**Closed Oct 10 — frozen NUC acceptance:** All captured branch tips are integrated
into `devel-persistence-pressure` (final merged engine `37ad6a8790c8`). APPEND
receipt-window admission, late-receipt replay and atomic KV-effects /
applied-cursor recovery repairs pass actual-source negative/sanitizer controls,
full native regression, three POSIX 212/212 + peer 64/64 release-build gates,
sync/append/dirty-stop/shutdown/WAL and maximum-cadence KV/marker-EIO crash gates,
plus partition/publication/session/voter-change acceptance. Four balanced
900-second ABBA runs give 60.67 / 83.18 / 75.06 / 60.54 files/s: **+30.54%** across
candidate/control means, with improved operation percentiles and reported mixed-read
tails/outliers. A larger 6,000-read-per-group default/cadence/bundle/default
check shows no idle-tail
regression. Repeated actual-core SATA/NVMe one/two-group cases retain group-specific
ACK ordering, 1,280 → 80 barriers per group for eligible 16-entry cohorts and exact
cold records. Queue/apply bounds, RSS/lag/refusals and 512 cold service payloads
are retained. NUC is restored on the repaired build, both mounts up, default
10 ms, `.efs`/diagnostics and optional experiments off. The tested bundle remains
opt-in; W53/W94/W97 and hardware power-loss/distributed-RDMA obligations are separate.
[Final evidence, limits and repairs](../status/2026-10/w93-atomic-apply-20261010.md).

**Oct 10 checkpoint investigation:** All 16 frozen local branch tips are merged
into `devel-persistence-pressure`. `4bb7b169` fixes failed applied-marker writes
advancing their retry timestamp and adds an opt-in 10–1,000 ms checkpoint cadence
(default remains 10 ms), with a 1,024-entry trigger and unchanged KV-before-marker,
Raft ACK and publication barriers. Diagnostic sync/throttle/error counters and
actual-source/sanitizer/negative retry controls are added. Merged Linux full
regression passes. Initial NUC full core is 211/212 (append timeout); isolated
append 2/2, unchanged full repeat 212/212 and peer 64/64 pass. Keep the intermittent
first failure open. Private retained-marker EIO/SIGKILL replay passes exact
rename/link/mode/truncate/delete/payload checks at 1,000 ms. 600-second 10/100 ms
rates are 66.26/77.05 files/s, common-180 10/100/10 are 94.89/104.06/92.69.
However the required ACK-bearing append replay gate fails (31/32 wrong offsets);
longer cadence remains disabled. Remaining fault gates are not run after failure.
Both default mounts restore and 384 exact cold payload checks pass. Details are in
[the Oct 10 checkpoint report](../archive/status-20261011/w93-checkpoint-cadence-20261010.md).
This is an experiment, not W93/W97 closure or a new runtime default.


**Oct 9 late-hour read/credit investigation:** Fixed-file warmed native
idle off/on/off probes do not reproduce the earlier large group 0 gap:
p50 6.43/6.62/6.64 ms, p99 approximately 13 ms, over 6,000 samples per group
per case. Mixed-load tails remain substantial. Default-off early credit return
`ea23775b` moves completed transport admission before the marker tail, after
KV release, without changing ACKs. Matched common 180-second late/early/late
rates are 163.65/157.22/168.15 files/s; no adoption gain or read-tail benefit.
Keep the experiment off. Functional testing exposes a stale chunk-map recovery
EIO on peer append/truncate; `437b7890` honors confirmed server absence while
propagating RPC/published-data errors. Corrected POSIX 212/212, peer 64/64,
twenty repeated append/truncate and actual-source/sanitizer/negative controls
pass. All 384 sampled exact cold-payload checks and private sync/append/dirty-stop/
shutdown/WAL-tail/GC fault gates pass. W93 remains open; prioritize the
serial KV/marker tail with an explicit recovery contract, not earlier ACKs.
[Detailed evidence](../status/2026-10/w93-read-pressure-20261009.md).

**Oct 9 verified-overlap experiment:** `devel-persistence-pressure` adds guarded,
default-off `EFS_RAFT_BATCH_OVERLAP=1`. Stable follower requests with a verified
matching prefix and new suffix can start/extend bounded durable cohorts;
admission and byte accounting cover only new entries. Conflicts, read boundaries,
term changes and storage failures retain their safety barriers. Actual-core
ASan/UBSan, Linux core/store/wire, NUC POSIX 212/212, peer 64/64 and private
read/session/publication/membership partition gates pass. A frozen same-binary
pair of balanced-group 900-second runs measures 120.30 → 129.66 files/s
(+7.78%) and total operation p99 363.14 → 342.12 ms. n3/n4 entries per sync
rise 9.66/1.20 → 11.14/1.33; the serial KV/applied-marker tail persists.
However group 0 idle/mixed read samples worsen, and baseline GC/reap traffic
is absent in the enabled interval. This is not causal or repeated acceptance.
Both loaders drain, replicas cover the leader cut, and 256 first/last exact
cold payload checks and private sync/append/shutdown/WAL-tail/GC fault gates
pass; experiments and diagnostics are disabled after restoration. Evidence is in
[overlap results](../archive/status-20261011/w93-overlap-suffix-20261009.md).
Broader NUC sustained-performance acceptance remains open: settle background
queues, reverse/repeat the pair, and isolate group 0 read tails before default
enablement. Earlier AMD acceptance does not prove this extension or a device ceiling.

**Oct 9 further persistence-efficiency work:** Experimental no-op cohort
continuation and bounded noncommitting-prefix group scheduling are implemented
on `devel-persistence-pressure`, opt-in via `EFS_RAFT_BATCH_NOOP=1` and
`EFS_RAFT_GROUP_DRAIN=1` (default off). Fresh read/control/commit/apply boundaries
preserve order. Full Linux/core/async and NUC POSIX 212/212, peer 64/64 pass.
Review also fixes a correctness prerequisite: pump and shutdown cannot advance
applied markers after failed KV WAL release. A private injected-EIO/cold-replay
gate passes on the fix and fails on the old binary (saved index 4 → 5 after EIO).
Four 240-second same-binary exploratory trials complete: baseline/no-op/both/
group-only means 73.69/93.92/75.01/75.50 files/s. Few eligible continuations,
different background GC and sequential placement/state prevent attributing a
repeatable gain. Both experiments remain default off. All leader-cut catch-up,
256 exact cold-payload checks and applicable live sync/append/shutdown/WAL-tail/
GC fault gates pass; no physical power-loss or hardware-ceiling claim.
Measured serial KV/marker tail remains; safe bounded checkpoint overlap is
designed but unimplemented. About four foreground metadata commands per tiny
file confirm W94's guarded CREATE/lease adoption as an outstanding reduction.
[Detailed scope, recovery contract and evidence](../status/2026-10/w93-persistence-efficiency-20261009.md).

**Oct 9 .efs-disabled control:** rate still declines 118.4 → 81.7 → 42.4
files/s. n3 drops 112,982 inbox frames; all measured tail mismatches are
behind the local log. Exact active-batch endings are behind-tail or empty
requests. n3/n4 sync latency rises across windows; receiver pressure and
persistence remain linked, without proving a device ceiling. Investigate
group-specific in-flight/retry handling and sync-blocking feedback before
policy changes. The cluster is left with .efs and diagnostics disabled.
[Control evidence](../status/2026-10/batch-no-efs-profile-20261009.md).

**Oct 9 internal measurement:** opt-in counters on NUC capture actual durable
cohorts, hold/waiter/proposer depths and host/follower boundaries. n3 inbox
averages 29.7 messages, but 81.9% of host segments end on group switches and
eligible cross-request batches contain one request. Ineligibility ends 70.3%
of n3's eligible batches; empty/tail-mismatched requests dominate rejection
checks. n3 logs at least ten inbox-full frame drops at workload startup (total
unknown). Investigate receiver pressure and retry/overlapping traffic, with
boundary-specific reject and behind/ahead classification, before larger caps.
No yield-cap, byte-budget or admission failures are observed. Preserve ACK/read
ordering and cold/fault gates for any policy A/B; this measurement is not a fix
or a hardware-ceiling proof. Instrumentation is disabled after the run.
[Evidence and follow-up scope](../status/2026-10/batch-internals-profile-20261009.md).

**Oct 9 tracepoint rerun:** newly enabled kernel access allows tracing the running
NUC daemons without restart. Continuous five-minute capture (1.7 million events,
zero loss reported) yields n3/n4 1.60/1.47 entries per sync, median one,
78%/69% single-entry syncs and mean 7.8/7.4 ms. Rare n3 cohorts reach 92 entries;
the shorter prior traces missed some burst batching. Background GC/reap is
about 14.5% of n2/n3 WAL traffic. This confirms persistence cost without proving
a hardware ceiling; internal hold/queue/eligibility instrumentation and controlled
policy A/B remain the next gate. The earlier generator stop claim is corrected:
inherited ignored SIGINT prevented stopping; the same bounded loader was reused.
[Tracepoint evidence and limitations](../status/2026-10/durability-tracepoints-profile-20261009.md).

**Oct 9 production measurement:** unchanged NUC build `800122c5e86d` was traced
in three windows per daemon during a five-minute eight-worker tiny-file run.
n3/n4 average 1.34/1.39 entries per WAL sync, with 76%/73% single-entry barriers
and mean sync elapsed 7.3/8.0 ms. Existing batching reduces WAL calls modestly;
larger limits are not shown to help. Next measure internal durable-watermark
cohorts, hold/waiter depth and follower flush reasons before a controlled policy
A/B with idle/mixed p99 and durability fault gates. This is observational,
syscall-boundary evidence with ptrace overhead, not hardware-ceiling proof or
new end-to-end batching acceptance. See
[measurement and limitations](../status/2026-10/durability-batching-profile-20261009.md).

**Implementation update (Oct 8):** Bounded follower durability batching, durable ACK ordering, storage-failure fencing and committed-prefix protection are implemented. Fault/full Linux/live AMD direct/TCP gates pass. Six balanced 4,096-file same-code mixed-load fixtures pass cold verification and physical reclamation, with overlapping close tails; separate pump/barrier diagnostics are retained.
[Current evidence and remaining gates](../status/2026-10/w93-w96-implementation-20261008.md).

**Class/status:** Performance; **closed Oct 10** for bounded follower batching and the recorded AMD/NUC acceptance. Durable ACK ordering, persistence fencing, committed-prefix protection and atomic apply recovery pass fault/cold/POSIX/peer gates. Repeated NUC gains and the larger matched idle-read matrix complete the remaining acceptance. Optional experiments remain off by default; rejected group scheduling/early retirement are not adopted.

**Historical pre-merge devel review (`cde67dca`, Oct 8):** leader proposal holds and disk sync
coalescing already exist, as do multi-entry follower batches and KV apply holds.
The remaining target is serial processing across follower requests. Deferring
sync around `drain_inbox` alone is unsafe because each receive can apply state
and emit messages before returning; gate visibility/replies and hard-state
persistence as well as data ACKs. Devel still uses `fsync` and has no Raft
preallocation; round-7 `fdatasync`/allocation numbers describe an unmerged
candidate. [Reviewed baseline and order](../status/2026-10/tiny-file-performance-plan-20261008.md#review-against-devel-oct-8).


**Evidence:** NUC round 7, `c22754236b38-tiny-r7`, buffered/TCP. In an eight-second
instrumented window, n3 pump thread 1746498 completed 1,024 Raft `fdatasync`
calls totaling 7.394 s (mean 7.22 ms). This is one thread's measured syscall
elapsed time, not a cluster-wide CPU percentage or a per-created-file ratio.
The trace includes replication/catch-up/background work. See the
raw trace (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261008-nuc-tiny-create/round-7/after/follower-sync.txt`)
and separate profiles (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261008-nuc-tiny-create/round-7/after`).

**Disposition:** The remaining sustained NUC/per-group/read-tail/cold/fault gates are completed in the linked final report. Retain batching, cursor and ACK regressions. W53 end-to-end close tails, W94 CREATE/lease adoption and W97 pressure handling remain separate; process-crash acceptance does not establish hardware power-loss or distributed-RDMA guarantees.

**Governing contracts/related work:** preserve Raft durability, W82 read
authority, W23/W89 and D30 pressure bounds. W19's older CPU-copy measurement
remains closed; this item concerns persistence waits. W53 remains the separate
create/close tail regression under large writers; reuse its mixed-load gate.

**Gate:** controlled per-group and mixed-group A/B workloads must show fewer
barriers per durable entry and a repeatable sustained rate improvement, with
reported p50/p95/p99 latency, bounded RSS/queues/lag, and no idle-latency
regression hidden by averages. Run full POSIX/peer and restart/cold-read gates,
plus faults around append, sync, ACK, term change, conflict/truncation and
shutdown. An ACK whose records are not durable is a failure. Separate process
crash coverage from physical power-loss acceptance.

**Forbidden:** acknowledge before durability, combine votes or commit authority
across groups, discard pending writes, unbounded batching, or claim that the
existing preallocation experiment closes this item.

<a id="w94"></a>

## W94 · Atomic CREATE and open-lease acquisition

**Historical implementation update (Oct 8):** Atomic server CREATE/lease and rejected-reply cleanup pass full Linux/live gates. Staged one-key pending ownership, atomic pending CREATE, replay-pressure/retirement refusal and cold ownership edges are tested; production adoption and guarded HOLD/runtime-session integration remain open.
[Current evidence and remaining gates](../status/2026-10/w93-w96-implementation-20261008.md).

**Class/status:** Client/server metadata performance; **closed Oct 11 for atomic
CREATE/adoption**, by the user's explicit scope decision. Broader production
flush/PUT-ticket integration stays open under W72/W86/W88; it is not silently
activated or claimed complete by this closure.

**Closure evidence:** The earlier CRC/applied-bound lease proof eliminates one
independent lease consensus round (three→two entries per created/closed file);
four-repeat finite TCP A/B records +18.7% direct/+23.3% buffered median paired
gain. Unpaced admission, all-worker progress, acknowledged cold bytes, physical
drain and post-pressure cold writes pass in both modes. Current corrected
feedback binaries pass full normal/fault native, direct/buffered 216/216 POSIX
and 67/67 peer suites, guarded lease/REPORT/session fences, real combined reply
loss/negative cleanup, CREATE retry/name reuse, certificate-persistence refusal,
APPEND/sync recovery and physical GC. Actual-helper ENOMEM and deterministic
CREATE-adoption/competing-OPEN barriers prove no token handoff on allocation
failure, one lease for two descriptors, and exact last-close release.
[Closure and preserved limits](../status/2026-10/amd-feedback-integration-20261011.md#w94--createadoption-closed-by-user-scoped-decision).

**Oct 10/11 AMD candidate:** the first retained FUSE CREATE adopts its pending
ownership with one existing guarded OPEN|CLEAR_PENDING edge. Existing normal
descriptors still use CLEAR_PENDING alone; ambiguous combined requests remain
retained before compensating CLOSE. Full native and both TCP POSIX/peer, sync,
replay and cold-GC matrices pass. CRC-validated applied Raft logs for 64 files
per build prove three versus two creation/close lease entries per file. The
four-repeat finite TCP A/B passes (+18.7% direct/+23.3% buffered median paired
gain), with exact cold bytes and empty physical inventories in all 16 cases.
Targeted direct/TCP combined reply-loss, negative verdict and LOCAL/HASHED
crash gates pass. The legacy guarded-lease PREPARE fixture was repaired; final
captured `90a47313` full normal/fault native and both TCP matrices pass, including
cold first-mutation namespace and APPEND/sync recovery. Sustained-service and
full integration remain open, so this is not full W94 closure.
[Integration follow-up](../status/2026-10/amd-integration-20261011.md).
[Evidence and limits](../status/2026-10/amd-non-rdma-20261010.md#w94--combined-first-descriptor-adoption-candidate).

**Historical pre-merge devel review (`cde67dca`, Oct 8):** the flags-0/separate-HOLD observation
still applies. CREATE reply reuse is also absent from devel. The existing
hold flag is atomic only on the ordinary CREATE-command path: first-use
cross-group HASHED/SPLITTING lanes use a namespace transaction followed by a
separate lease proposal, while early opid replay bypasses that second step.
Add interruption/replay at that boundary, both directory paths, and post-create
GETATTR/FUSE-reply cleanup to the gates. Existing per-inode edge locks do not
alone prove safe CREATE lease adoption. [Review](../status/2026-10/tiny-file-performance-plan-20261008.md#review-against-devel-oct-8).


**Original evidence (before the Oct 9 client integration):** `efs_fuse_create_at` passes flags 0 to CREATE, then
`efs_open_acquire` sends a separate HOLD for the first local open. The protocol
and server already recognize `EFS_CREATE_F_HOLD`. Round 7 generator `openat`
averaged 90.6 ms; that number includes the entire open path and does not
attribute all latency to HOLD. The client profile contains
`efs_client_rpc_hold`. Historical Aug 24 piggybacking is not evidence that the
current open-description lifecycle safely supports it.

**Oct 9 update:** Retained FUSE CREATE/adoption, sequenced OPEN/CLOSE, reply rejection cleanup and authoritative terminal revocation recovery are implemented; AMD direct/TCP cold replay, exact lease edges and POSIX/GC gates pass. [Current checkpoint](../status/2026-10/dependency-package-20261009.md).

**Earlier Oct 11 AMD continuation (superseded by closure above):** An actual FUSE bookkeeping ENOMEM regression
confirms no OPEN/adoption edge or pending-token handoff on failed owner
allocation. Current feedback-enabled two-mode lifecycle and real combined
reply-loss/negative/certificate-fsync gates are in progress; this is not full
W94 closure. [Current ledger](../status/2026-10/amd-feedback-integration-20261011.md).

**Remaining related work:** W72 owns complete production session integration,
W86 the default durable PUT-ticket lifecycle and W88 typed publication/replay
adoption. Retain the CREATE/adoption/last-close/unlink and throughput gates below
as regressions. The completed W94 scope does not enable D25 or close those items.

**Governing contracts/related work:** W72 session/fencing, W58/W76 namespace retry identity and W69 coherence. CREATE reply reuse is merged (`e6926d85`); it removes a redundant read but does not implement safe lease adoption. Preserve synchronous close semantics.

**Gate:** demonstrate one fewer independent HOLD consensus round on successful
new-file CREATE, with measured open latency and sustained creation throughput.
Deterministically interleave CREATE reply/adoption with opens, last-close,
unlink and peer access. Inject lost replies, leader restart and local allocation
failure; require one create effect, no leaked or prematurely dropped lease,
and valid reads from open-unlinked descriptors. Full POSIX/peer and applicable
session/fencing regression gates must pass before production acceptance.

**Forbidden:** skip the lease, enable the flag without proving adoption races,
weaken close durability or permission/coherence checks, or report the entire
open latency as a measured saving.

<a id="w96"></a>

## W96 · Bounded preallocation for the KV write-ahead log

**Closed Oct 11 — isolated NUC acceptance:** sixteen production-WAL 90-second
ABBA cells on SATA/NVMe, with one/sixteen-item records, all pass exact ordered
CRC/key/payload replay and bounded reservation/reset checks. Reserved throughput
improves 17.7–184.0% across the four shapes; SATA single-record p99 increases
225/226→277/274 µs, so this is a conditional allocation improvement, not an
unconditional latency win. Full Linux/native and direct/buffered TCP live gates
pass: each POSIX214/214 and peer66/66, sync-write failure retention, append
replay/leader death, dirty-stop/shutdown recovery, physical GC and repeated
cold WAL-tail repair. Actual follower KV fsync failure refuses periodic/shutdown
checkpoint publication and cold replays the durable Raft tail with exact bytes.
WAL ASan/UBSan and normal-binary Valgrind pass. Hardware power loss and W97's
sustained drive slowdown remain separate.
[Acceptance and limits](../status/2026-10/devel-nuc-closure-20261010.md).

**Historical implementation update (Oct 8):** EOF-tail repair, detectable interior-damage refusal, sticky failures and bounded reservation are tested. The final guard passes full Linux/live cold/POSIX/peer/GC gates. Quiet NUC two-device performance acceptance remains open while an unrelated million-file generator runs.
[Current evidence and remaining gates](../status/2026-10/w93-w96-implementation-20261008.md).

**Pre-merge devel review (`cde67dca`, Oct 8): recovery correctness comes first.** Neither
Raft nor KV preallocation from the experimental build is in devel. WAL replay
stops at an invalid tail but does not repair it or return the valid EOF; the
next open appends behind it. A production-WAL reproduction recovered A,
accepted/synced B after the bad tail, then recovered only A on the next replay.
Fix or reject the tail before new appends and add repeated-restart gates before
preallocation. This is proven at the WAL layer; cluster-level recovery/data-loss
consequences still need testing. Existing WAL group commit/holds must be
preserved. [Reproducer](../../results/measure/20261008-w93-w96-review/README.md)
and [review](../status/2026-10/tiny-file-performance-plan-20261008.md#review-against-devel-oct-8).

**Class/status:** Metadata storage performance; closed Oct11 after isolated two-device and full software recovery acceptance. Historical implementation and acceptance notes below describe the earlier outstanding gates.

**Evidence:** the loaded n3 KV WAL sync mean was 12.1 ms before round 7 and
14.6 ms afterward; the latter contains only 13 calls and different queue
conditions, so it proves neither a regression nor an expected saving. A
separate NVMe microbenchmark measured durable 1 KiB appends at 7.1–7.8 ms
versus 3.9 ms with preallocation. That motivates a KV-specific experiment,
not a KV throughput claim. See the
probe (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261008-nuc-tiny-create/round-7/log-space-probe-r7.json`).

**Disposition:** The isolated repeated two-device gate is now complete. Retain bounded reservations, fallback, logical EOF, covered durability and compaction/reset regressions. The conditional benefit and SATA tail tradeoff are recorded above; earlier QD8 samples are not the closure evidence.

**Governing contracts/related work:** W23/W89 compaction/pressure and D30
resource bounds; the round-7 Raft candidate is supporting evidence only. This
item neither changes the applied-marker interval nor substitutes for W93.

**Gate:** identical KV batch distributions and sync policies on the two NUC
devices, repeated A/B throughput and p50/p95/p99 barrier latency, allocated
bytes and bounded reservations. Cross allocation/reset/rotation boundaries;
inject short writes, ENOSPC, sync failure and crash/reopen. Acknowledge only
recoverable records, preserve valid records before a torn tail, and verify
compaction plus applied-index recovery. Full KV/Raft, POSIX/peer and cold
restart acceptance is required for a production port.

**Forbidden:** count reserved zeros as records or durable data, keep O_APPEND
behind a reserved EOF, zero-fill over valid records, remove durability barriers,
or present the Raft improvement as measured KV acceptance.
<a id="w97"></a>

## W97 · Replication inbox pressure and sustained service admission

**Removed from devel October 16, 2026:** receiver feedback (`EFS_RAFT_FLOW`), early checkpoint retire, group drain (`EFS_RAFT_GROUP_DRAIN`), Raft admission pressure (`EFS_ADMISSION_PRESSURE`) and data-GC admission (`EFS_DATA_GC_ADMISSION`). Inbox frames are acknowledged with an empty reply; W97 has no candidate in devel. The code is preserved at tag `archive/experimental-group-a-20261016`; the text below is the record up to that point.

**Scope split (Oct 11):** The AMD bounded unpaced overload/admission gate is
**closed**, with deployed and independently audited exact artifacts. NUC
filesystem/device persistence-latency attribution now belongs to [W111](#w111),
not an additional AMD acceptance condition. W97 remains open only for the
independent receiver-feedback/queue-pressure acceptance below; W94 production
data-plane integration and W99 capacity-domain policy are separate. Historical
observations below retain their original dates and failures.

**Oct 11 sender fairness repair:** A slow one-slot pressured sender can select
due data forever ahead of critical replies/votes and fresh-read probes. Actual
helper regression fails on the original source; `4ff779d0` rotates bounded turns
across critical, both group probes and data, preserving lane FIFO and consensus
ACK authority. Local scheduler and Linux normal/fault async gates pass; live
two-mode/fault/pressure comparisons are in progress. No default feedback
promotion or W97 closure is claimed.
[Acceptance ledger](../status/2026-10/amd-feedback-integration-20261011.md).

**Oct 11 AMD mixed-load follow-up:** eight rotating tiny workers plus four
unpaced 16-MiB overwrite-ring writers reach the explicit 4-GiB-per-node quota
within about one minute. The host has 389 GiB free. A separate cold/no-writer
60-second run reclaims about 1.2 GiB payload per node with successful GC ACKs;
the failed load has not passed a cold-byte oracle. This is a retained GC/admission
pressure finding, not proof of the historical NUC incident's cause. A separately
paced 2-MiB/s-per-writer gate cannot close the unpaced failure. Require bounded
reclamation/admission, fairness and exact cold-byte recovery before claiming a
fix. [AMD evidence](../status/2026-10/amd-sustained-20261011.md#unpaced-mixed-load-failure--retained-not-closed).

**Oct 11 controlled data placement:** with the same accepted engine and SATA
metadata, the first SATA-data cell passes 212,648 files and 64 cold samples;
throughput falls 567 → 283 files/s and SATA write-request elapsed rises
0.211 → 0.489 ms. The NVMe-data cell passes 71,248 files and 64 cold samples;
throughput falls 250 → 102 files/s, while SATA Raft sync falls slightly and
NVMe write/flush elapsed rises. The SATA repeat passes 169,387 files and 64
cold samples, declining 538 → 271 files/s. A retained quota-only cold retry
uses 60 GiB instead of the now-unsafe 80 GiB; all timed data is unchanged.
The full matrix and preserved-service restoration pass.
The files-engine root-barrier candidate `19cbb11f` plus caller fix `766814c8` reuses the existing startup
ancestry seal, retaining file, descendant-directory and root syncs and full
fallback for uninitialized roots. The actual production Linux regression
passes and the old scope fails its new assertion. Full native/live acceptance
and measured benefit remain pending; it is not part of the frozen append-timer candidate.
[Current placement and source ledger](../status/2026-10/nuc-w52-w97-resume-20261011.md).

**Oct 11 deployed continuation:** the validated merged engine is installed on
preserved NUC stores. A five-minute measured create/write/close run again
declines ~172 → 57 files/s; NVMe host request/flush elapsed means rise roughly
1.3 → 3.7 ms while SATA write-request means stay near 0.13–0.16 ms. A frozen-code
NVMe-data matrix varying only Raft/KV placement completed all three timed/cold
cells: NVMe 9,763 files, SATA 74,183 files, repeated NVMe 9,971 files in ten minutes.
SATA metadata keeps Raft sync near 0.1 ms, but throughput still declines as NVMe
data-write latency rises. Regular-service restoration and previous-payload checks passed.
No production placement change or hardware ceiling is claimed.
[Continuation ledger](../status/2026-10/nuc-w52-w97-resume-20261011.md).

**Oct 11 repeated physical-trace follow-up:** all four 240-second written-ring
controls pass 49,152 exact reopened blocks. NVMe repeats decline about
1382/1388 → 441/449 durable writes/s with mean sync 2.1 → 6.6–6.7 ms; SATA
repeats remain about 7100/s and 0.41 ms. Qualified physical issued-WS means
rise about 0.75 → 2.95–2.99 ms on NVMe while SATA stays near 0.40 ms; NVMe
issued-FF means also rise. All eight windows report no observed error/lost
records, but only about half of NVMe issues have unambiguous paired completions.
This confirms a device-path contribution outside EFS, not a NAND/cache diagnosis
or hardware ceiling. Software append fanout and the separate EFS SATA decline
remain open. [Current raw-evidence ledger](../status/2026-10/devel-nuc-integration-20261011.md).

**Oct 11 AMD continuation:** fragment-budget scheduling passes buffered short
sustained acceptance but direct drain still fails. All-member inode-fence fanout
passes full normal/fault native, direct functional and both 180-second paced
cold-byte/physical gates; drain takes 87.69/92.57 seconds. Both 100-ms ten-minute cold-byte checks pass but physical drain fails.
A 20-ms follow-up passes native/direct functional and both ten-minute cold/physical gates (79.23/77.94-s drains). Canonical normal service restoration passes.
Default idle stays 1 second; these are explicit private experiments.
Independent cells do not prove a general throughput improvement, and this
does not resolve the unpaced quota/admission finding or historical NUC cause.
[Verdicts and raw summary](../status/2026-10/amd-sustained-20261011.md#fanout-build-e9ea8ca1--short-gates-accepted).

**Oct 11 AMD unpaced admission:** current 20-ms unpaced baseline still hits
ENOSPC. An opt-in data-quota/actual-GC-progress BUSY candidate passes full
normal/fault native and both 180-second unpaced cold/physical gates without
refusals. The admission-off control reproduces ENOSPC but now passes an
acknowledged-byte cold recovery oracle. Both ten-minute unpaced fairness/recovery
gates pass without refusals, with 58.09/53.98-s physical drain and post-pressure
cold writes; full admission-enabled 216/67 functional compatibility and
exact-artifact retained-service deployment/two-client audit pass. The bounded AMD
unpaced admission gate is closed. AMD-only admission/20-ms idle defaults are
explicit, with commands disabled and all normal stores retained. W94
CREATE/adoption is closed; broader W72/W86/W88 integration, W97
receiver-feedback and W99 capacity-domain policy remain open independently;
NUC persistence attribution is [W111](#w111).
[Indexed follow-up](../status/2026-10/amd-overload-admission-20261011.md).

**Oct 11 Intel resume follow-up:** A large-directory inventory could cycle indefinitely because READDIR discarded a source-only continuation when its name was empty. The actual callback now preserves that source; old-source regressions fail and both native Intel regressions pass. The deployed wire probe reaches EOF with 92,557 entries in 1.580 seconds, and full FUSE enumeration returns the same count in 1.183 seconds. This repairs enumeration termination, not sustained write latency; W97 remains open. [Cursor repair and limits](../archive/status-20261011/intel-readdir-source-cursor-20261011.md).

**Oct 9 completed-credit admission candidate:** `ea23775b` adds default-off
retirement after KV release and before the marker tail, preserving queue caps,
hysteresis and newly arriving credits. Actual-source arrival/EIO regressions
pass. Common 180-second late/early/late rates are 163.65/157.22/168.15 files/s;
no sustained acceptance or read-tail benefit, so keep it disabled. Initial peer
testing exposes stale-map append/truncate EIO; `437b7890` fixes confirmed-absence
recovery, passing corrected full and twenty repeated peer gates. All 384 sampled exact cold payloads and private
sync/append/shutdown/WAL-tail/GC fault gates pass. Retained-store n3 startup takes 33.5 seconds against the
devops 30-second readiness window; bounded idempotent measurement retries retain
processes/data. A configurable readiness budget remains a devops follow-up.
[Evidence and limits](../status/2026-10/w93-read-pressure-20261009.md).

**Implemented experimental candidate (Oct 9):** Commits 9728d07b,
eb110217 and ec5b53b3 on `devel-persistence-pressure` implement opt-in
`EFS_RAFT_FLOW=1` receiver feedback, pacing and construction deferral. Linux
actual-host async regressions and Raft/store/wire tests pass. The initial
9728d07b live build passes POSIX 212/212 and peer 64/64; its five-minute
100-second rates are 134.2 → 75.9 → 80.2 files/s, with 8,233 n3 refused
frames and 52.95 ms mean queue residence. This is an unmatched smoke run,
not sustained acceptance. Corrected-build repeated comparisons and applicable
fault gates remain open; W97 is not resolved.

**Design:** Return versioned transport
admission status instead of hiding inbox BUSY; apply bounded per-peer sender
backoff with gradual recovery; reserve bounded receiver/sender progress for
Raft replies, elections and liveness/read probes. Include detached pump work
in pressure accounting, so clearing the shared inbox cannot falsely report
recovery. Keep durable consensus ACKs authoritative. Preserve legacy empty
reply handling and test TCP/RDMA channel ordering. First trial: 5–50 ms retry
backoff, with queue/byte bounds and watermarks explicitly tested. No durability
or partial-reply tracking change belongs in this candidate.
[Detailed proposal, compatibility, limits and acceptance gates](../status/2026-10/w97-solution-investigation-20261009.md#proposed-fix-bounded-receiver-pressure-feedback).
Fewer drops alone does not close W97: require repeated sustained throughput
and tail improvement, bounded catch-up, async host regressions, full POSIX/peer
and applicable W64/W73 gates. If persistence remains dominant, investigate W93
batching separately.

**Further reproduction (Oct 9):** Diagnostic build 2cca7cfc-pressure measures
113.4 → 50.6 → 55.8 files/s and 94,175 refused n3 replication frames. Queue
residence grows 153 → 360 → 468 ms; serial drain/KV release/applied persistence
occupy about 98.6% of n3's measured interval. Host mutex acquisition is negligible.
Receiver BUSY is ignored by the network handler, which still sends its normal
transport reply; investigate bounded pressure feedback with real async queues.
These drops are frames, not lost files or durability tickets. Exact per-frame
retry/recovery and a sustained fix remain unproven.

**Oct 9 solution trials:** Cross-group priority coalescing could overwrite an
independent group's queued ACK/heartbeat. Fix a770290a isolates same-type
replacement by group; actual-helper regression, Raft/store, 212/212 core
POSIX, 64/64 peer and 128 sampled cold payload checks pass. A partial-reply
tracking candidate was rejected and reverted after an append timeout and
worse late throughput. Group isolation measures 139.6 → 43.7 → 70.1 files/s,
versus baseline 112.2 → 60.5 → 48.4; n3 drops increase to 129,365. The defect
is fixed, but pressure and inconsistent sustained performance remain open.
[Trials, exact evidence and remaining solution gates](../status/2026-10/w97-solution-investigation-20261009.md).

**Class/status:** Replication/admission performance investigation; open for
receiver feedback and bounded queue/catch-up acceptance. AMD data-GC admission
is closed. Physical persistence attribution is owned by W111; correlations
below do not establish that replication pressure causes the drive slowdown.

**Finding (Oct 9, NUC):** Eight tiny-file workers decline from **118.4 → 81.7 → 42.4 files/s** across
three consecutive 100-second windows. n3 drops **112,982 replication frames**
because its inbox fills. Every measured nonempty-request tail mismatch is
behind the local log; none is ahead or an equal-index term mismatch.
n3/n4 WAL sync sections rise from roughly 3 ms to 7–8 ms in the middle window.
Device-wide NVMe write/flush completion times rise as well. These observations
implicate persistence and replication pressure together; they do not establish
which starts the feedback, why SSD latency rises, or a hardware ceiling.

**Evidence:** Source diagnostic commit c227bcbd, build c227bcbd-batchobs,
TCP/direct I/O; five-minute run 13:04:59–13:09:59 UTC, preserved existing data,
fresh output tree and cooperative stop. Exact boundary reasons, cumulative
histograms, device counters and final cluster settings are retained in the
[measurement report](../status/2026-10/batch-no-efs-profile-20261009.md) and
[raw evidence](../../results/measure/20261009-batch-no-efs/README.md).
Behind-tail counts include eligibility rechecks, not unique operations.
Device counters include all users and queue time; enabled observer overhead
is uncalibrated. Restart and random workload placement prevent a matched
performance gain claim against earlier runs.

**Action:** Correlate per-group offered/accepted replication traffic,
in-flight requests, retry/overlap causes, queue residence/depth, sync blocking
and dropped-frame recovery over time. Attribute persistence latency between
filesystem/device completion, scheduler waits and competing I/O in cooperation
with W111; device temperature/cache attribution belongs to that item. Reproduce the decline with fixed workload seeds and comparable
initial namespace/device state; test one scheduling, flow-control or batching
change at a time. Keep memory, queues and diagnostic volume bounded.

**Acceptance gate:** Repeat sustained baseline/candidate runs long enough to
capture the decline, with exact build/configuration IDs, interval files/s,
operation and sync p50/p95/p99, inbox depth/drops, retries, durable cohort size,
device counters and error totals. Demonstrate improved sustained completion
and tail latency without starving other groups or idle/mixed workloads.
Any production fix must pass Raft/store fault and recovery tests, cold verified
payloads, full POSIX/peer suites and applicable W64/W73 durability gates.
Report residual drops and late-run regression honestly; higher startup
throughput alone does not close this item.

**Related work:** W93 owns durable group-commit improvements; W97 owns
receiver feedback and queue-pressure acceptance; W111 owns the NUC
time-dependent persistence decline and filesystem/device attribution.
W96 covers KV WAL preallocation and W53
mixed large-writer/tiny-close tails.

**Forbidden:** Discard behind-tail traffic without Raft matching/ACK semantics,
remove required persistence, grow queues without bounds, wipe existing stores,
or declare the system hardware-bound from busy percentages or sync timings.

<a id="w98"></a>

## W98 · Move from fixed metadata placement to locality-aware distribution

**Class/state:** architecture discussion / scaling enhancement; open, registered
Oct 9, 2026. This records the requested direction and implementation gates;
it does not activate a new placement or consensus policy.

**Goal:** adding nodes must contribute ordinary POSIX metadata capacity and
query capacity, alongside data storage. Cover lookup/stat, create/unlink,
permissions/timestamps, readdir, rename, chunk mappings, append, leases and
locks, as well as `.efs/find`, `.efs/stats` and related queries. Any-node query
entry points alone do not establish scaling of execution or storage capacity.

**Current baseline:** 4096 logical KV shards map by parity to two fixed Raft
groups, 0 and 2. `group_voters()` places both groups on every node for clusters
of up to three nodes. With four nodes, group 0 uses nodes 1/2/3 and group 2
uses nodes 2/3/4. Only nodes 2 and 3 host both groups and can publish the current
complete local query catalog. Node 4 contributes group-2 metadata authority
and data storage, but cannot independently publish a complete catalog. Cluster
membership currently has a four-node limit (`EFS_MAX_NODES`); an eight-node
layout is a target, not an existing supported configuration. Extending the
current voter rule unchanged would give nodes 5–8 no metadata groups.

**Target concept:** locality-aware metadata sharding with bounded replication,
using partitioned consensus (Multi-Raft). Map logical shards to a configurable
set of metadata groups through a versioned routing/placement map. Distribute
replicas and leaders across nodes and failure domains. Adding nodes places or
moves selected groups and their indexes so those nodes perform useful metadata
and query work. Keep replication independent of cluster size: ordinarily three
voters per group, subject to the selected durability policy. An ordinary update
commits through its owning group's quorum, not through every cluster node.

**Locality and coordination:** place related namespace records together where
practical, including directory entries and inode authority, so common operations
use few groups. Locality is a placement objective, not a promise that every create
or lookup is single-group. Cross-group rename and other multi-authority mutations
use the existing transaction principles, with only the affected participants;
specify and measure their fanout. Directory partitioning and file lanes address
hotspots when size/load warrants splitting ownership. Avoid independently hashing
all related records in a way that makes routine operations require many groups.
More groups improve parallelism for independent work; they do not automatically
remove contention on one directory, inode, append cursor or lock owner.

**Transition:** first measure present ownership, leaders, latency and participant
counts. Remove the four-node and fixed-two-group assumptions under W66, introducing
versioned discovery/routing and a compatible migration protocol. Move existing
state with an explicit ownership handoff that preserves committed data, FileID,
receipts, leases, locks, transaction decisions and recovery/GC ownership; changing
the shard hash alone is unsafe. Expand groups and rebalance leaders in measured
stages. Share reactors, connections and WAL batching rather than allocating an
independent thread/connection/fsync stream per logical shard. Bound migration,
catch-up, snapshot and query work so they cannot starve authoritative operations.

**Distributed queries:** W98 builds on those authoritative partitions. Maintain
partition-local derived indexes, execute bounded queries at eligible replicas,
and combine results at the receiving node. Route subtree queries only to the
partitions required for that subtree when the ownership map permits; whole-tree
queries can require all partitions. Forwarding to today's complete publishers is
a transition option, not the scaling endpoint. Additional derived-index replicas
may offload reads without changing voter sets. Compare their mutation/recovery
cost against federation before selecting a query-replica policy.

**Consistency and availability:** define a transaction-consistent snapshot cut
across participants; independently picking each group's latest index is not a
sufficient specification. Preserve fresh authorization, directory spreading and
cross-group rename semantics, report index age/lag, and refuse incomplete results
as successful complete answers. Pagination must pin a generation: publisher loss
must either resume that exact retained cut elsewhere or explicitly expire the
cursor and require restart, never silently substitute a newer catalog. Distinguish
query-service availability from authoritative quorum availability; specify whether
any stale-query mode is permitted rather than inferring it from a cached index.

**Acceptance before implementation:** record topology and ownership for 1/3/4/8
nodes and expansion beyond eight. Define numerical gates from the baseline for
supported namespace size, ordinary metadata throughput, query throughput and
p95/p99 latency, including create/stat/readdir/rename/append and mixed query loads.
Measure replica count and participant-group fanout per operation: adding nodes
must not make ordinary updates contact a growing fraction of the cluster. Include
hot-directory/shared-file cases, partition movement, leader/publisher loss,
quorum loss, permission changes between pages and transaction recovery. Account
for network traffic, RSS, queues, retained catalogs/cursors, index storage and
recovery cost; define resource caps and overload behavior. Endpoint reachability
or an idle-node count is not evidence of capacity scaling.

**Relation:** W66 owns membership, authoritative metadata consensus, placement,
routing, transactions and migration. W98 records the end-to-end scaling goal and
owns distributed query design and its integration with that foundation. W92 owns
the local disk-backed query cache and should continue independently. Implementation
requires the design/compatibility review above; this note does not change voters.

**Discussion handoff:** [status note](../status/2026-10/all-node-metadata-queries-20261009.md).

<a id="w99"></a>

## W99 · Proactive capacity protection across all disk writers

**Class/state:** user-requested storage admission policy; open, Oct 9, 2026.
Before storage exhaustion, protect data, metadata/Raft/KV and derived cache
writers. Support separate disks, cache+metadata sharing, data+metadata sharing
and all-shared layouts, including multiple data targets per node. Track actual
shared capacity domains, bytes/inodes/quotas and concurrent consumption.

Authoritative metadata must never be discarded to recover from storage pressure.
Current four-node defaults do not guarantee survival of any two node losses;
see the policy note for the data/metadata distinction and required failure audit.

Node and cluster read-only admission must preserve accepted durable work,
recovery and cleanup, and reflect writable placement and metadata quorum.
Numeric thresholds, hysteresis and cache-only escalation remain to be selected;
no runtime policy is implemented by this documentation. W92 cache budgeting
remains separate implementation work.

**Gate:** constrained-capacity tests for every topology, shared writers, byte/
inode/quota pressure, cold restart, acknowledged-data integrity and recovery.
See [policy and pending details](../status/2026-10/storage-pressure-read-only-20261009.md).


## Intel follow-ups indexed Oct 11, 2026

These IDs track the previously unnumbered Intel follow-ups. They do not duplicate W97, W74/W66, W71/W73 or W99, and do not approve new feature scope or settle pending policy choices. Evidence baseline: [Intel deployment acceptance](../status/2026-10/intel-deployment-acceptance-20261011.md).

<a id="w100"></a>

## W100 · Intel concurrent POSIX timeouts and mixed-workload EIO

**Class/state:** Correctness investigation; CLOSED by human acceptance, 2026-10-14.

**Closure decision:** The user accepts W100 as closed on the final private Intel
TCP/direct qualification. Future stalls encountered through another workload
or path will be tracked as a new issue with fresh reproduction evidence. This
closure does not assert that the historical ORCD REPORT BUSY/EIO was reproduced
and resolved by these Intel fixes, or that untested profiles passed. Historical
failures and qualification limits below remain evidence; earlier open states,
remaining actions and gates are superseded for W100 by this decision.

**Oct14 newer-snapshot ownership correction:** [Private Intel follow-up](../status/2026-10/intel-report-newer-snapshot-20261014.md).
Fresh qualification reproduces ftruncate EIO on both hosts. An older REPORT can
free a newer snapshot while its PUT is in flight; the guard retains bytes,
ranges and eviction pin until the matching newer ACK. Full native, sanitizer
and2500 mounted cases pass; old native assertion fails. Final28df9c7eb matrix
passes6048/6048 concurrent, physical cross-host67/67, both full recovery/GC
fixtures (core216/216/local peer67/67 each), two-fsync and daemon pause gates.
Final cold14k earlier tiny files,2500 new truncate files and sparse/pause bytes
pass from each host. Production unchanged; no window/deadline/quota tuning.
Qualification limit: original ORCD REPORT BUSY/EIO and broader sustained/profile
acceptance were not resolved by this Intel matrix. They do not block the human
closure decision above; a future observed stall receives a new issue.

**Oct14 admission/REPORT correction:** [Private Intel checkpoint](../status/2026-10/intel-opid-report-correctness-20261014.md).
Production-code regressions reproduce lease admission's lock dependency and a
retained partial PUT borrowing a newer dirty UNCOND base. Both corrections pass
full native and targeted ASan/UBSan/leaks on both Intel hosts; old-source controls
fail. Corrected seven-client4431/4536 retains83timeouts/22EBUSY but zero invalid
REPORTs; all121,319 traced IDs complete. Unchanged clients on the same aged
stores/running daemons retain37 failures and14 invalid REPORTs. No window,
deadline, quota or format tuning. Subsequent14k/EOF/pause qualification passes,
but exposes ftruncate EIO; the newer-snapshot follow-up above records its fix
and final passing Intel matrix. The earlier open W100 verdict is superseded
by the closure decision above; no original ORCD root-cause repair is claimed.

**Oct14 default queue guard:** [Intel queue qualification](../status/2026-10/intel-queue-guard-20261014.md).
Guard1ac603128 is committed/deployed; full native and targeted sanitizer pass
both hosts. Seven-client rounds1506/1512 and1507/1512 retain only depth60timeouts;
read-only sample confirms at most one pending ordered frame/group/peer with
experimental flow off. Paused-daemon writes and exact peer/cold bytes pass; full failure qualification
passes; final cross-host peer66/67 hits shared-pwrite15s timeout. Three focused
unchanged repeats pass; original failure is retained. Queue bounding alone is not a demonstrated directory-latency correction.

**Earlier Oct14 qualification:** [Merged devel private Intel](../status/2026-10/intel-devel-merged-qualification-20261013.md).
Server EOF refusal/client retry repairs are qualified separately. Completed-batch
host-mutex handoff382d537d6 passes a clean seven-client1512/1512 round, cold
persistence and peer checks; both the heavier EOF1000/fsync4096 round and
a final clean repeat retain five depth-60 30s timeouts. The EOF/fsync payload
oracles pass. Full final native and isolated GC/recovery gates pass on both hosts. Aggregate stays OPEN; historical records below are not
current reproductions or instructions to redeploy devel-intel.
A later O_EXCL diagnostic reproduced accepted EOF loss: Intel2 old client
778/1000 quiet cases pass. Fix61e5c939d preserves EOF while a pending body
owns bytes, using a coherent dirty-mark/body-pin probe. Targeted native,
ASan/UBSan and1000 mounted cases per host pass; exact committed-source broad
qualification now passes full native/core and2000 loaded O_EXCL cases,
but seven-client1510/1512 retains two directory deadlines. Full recovery/GC rerun passes both hosts; directory deadlines remain a
separate OPEN gate.

**Evidence/current state:** Original Intel2 private `mtime_monotonic_many_writes` exceeds its unchanged 30-second limit; a bounded diagnostic preserves exact bytes and monotonic timestamps but takes 33.828 seconds. Later production runs on both hosts also retain deep-directory, many-entry and concurrent-append timeout verdicts. Mixed tiny/large private runs intermittently report fsync EIO or exceed the 180-second tiny-worker limit. Successful repeats do not establish a universal repair.

**Remaining action:** Correlate per-operation and quorum/queue timings on current `devel-intel`, repeat both TCP storage modes with the existing tiny writer, and repair demonstrated causes. Bounded REPORT session admission and empty close-marker retirement are implemented with fencing regressions. A partial-host trace demonstrates a foreign transaction coordinator being queried on an unhosted group; routing is repaired and 128 peer mkdir races plus both deep-path cases pass per host/mode in targeted trials. Fresh-quorum BUSY propagation and same-request quorum reuse retain their authority proofs. Contended multi-shard REPORT admission now returns BUSY before side effects instead of spending the request deadline on serial fallback; targeted worker/tiny/cold-byte/fencing/reclamation gates pass on both hosts in both modes. REPORT prepares its durable owner once per batch, retaining all per-shard admission/fencing checks; the exact committed MKDIR attributes avoid a second post-success GETATTR. Both hosts pass full native and 78 standalone checks; Intel1 direct sequential cold bytes and reclamation pass. Deep-path fixture setup now uses directory handles, while final full absolute-path depth-100 operations and the 30-second limit remain. Targeted direct cases pass on both hosts; original quadratic-walk timing failures remain evidence and full corrected direct/buffered acceptance is pending. W52/W53/W97 are related investigations, not established diagnoses.

**Oct 11 current acceptance:** Candidate 5f5fb14d (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261011-intel-devel-intel/cleanup-and-concurrency-failures-5f5fb14d.json`) and candidate b7b8170f (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261011-intel-devel-intel/cleanup-busy-and-concurrency-failures-b7b8170f.json`) retain Intel1 concurrent-create and process-append 30-second failures. Cold cleanup NP/BUSY admission failures are addressed by bounded exact-request retries and an explicit pre-proposal refusal certificate in `3db4acf6`; normal and sanitizer checks pass on both hosts, with full fresh acceptance in progress. This is not a concurrency-throughput repair claim. The original tiny jobs have completed; W101 now requires preservation/verification. The 1,000 ms checkpoint/overlap/no-op trial (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261011-intel-devel-intel/bundle1000-main-checkpoint-3db4acf6.json`) now passes both hosts' 110 main checks and all four unchanged 214/214 concurrent cores. All 30 canonical rounds also pass on both hosts, but supplemental CREATE injection fails because its hook only covers historical framing. `ae26ab6b` covers retained CREATE and passes native/sanitizer checks and all four unchanged 214/214 cores, but supplemental Intel2 APPEND cleanup failed. `3d69edb4` certifies only readonly pre-submission APPEND BUSY refusals; native/sanitizer checks and four actual live direct/buffered APPEND gates pass. Subsequent `3d69edb4` fault reviews exposed salted namespace participant collisions on both hosts and Intel1 premature compactor-drain readiness from stale zero samples. `5abf8e7b` constructs the exact participant envelope and checks owned physical reclamation under unchanged deadlines, with native positives and preceding negative controls on both hosts. Corrected live reviews, fresh complete qualification and production acceptance remain pending; failed verdicts and unrun remainders remain retained. No sustained-throughput improvement is claimed. Intel script defaults and explicit four-way job dispatch are retained on DevOps `devel-intel` with passing Linux and actual-driver regressions.

**Gate:** Repeat private and production core, extras and peer suites under concurrent workload, retaining all original limits, exact payload checks and original failure evidence. Record the depth-fixture setup change separately from any ordinary full-path latency claim.

<a id="w101"></a>

## W101 · Complete and verify the Intel two-million-file workload

**Class/state:** Operational acceptance; in progress.

**Evidence/current state:** Both original jobs reached exactly 1,000,000 total files and exited 0 by 14:36 UTC Oct 11. Terminal counts and identities (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261011-intel-devel-intel/original-tiny-jobs-complete.json`) retain the original trees and jobs. After both host reboots, production recovery (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261011-intel-devel-intel/host-reboot-production-recovery.json`) verifies exact immutable size/SHA256 for 256 samples per host. Earlier inventory EIO, partial counts, EEXIST and resume observations remain in the archived candidate history.

**Remaining action:** Preserve both completed trees through candidate rollout and verify full strict inventories plus immutable payload samples. Do not restart either million-file job or create replacement trees. Creation is complete; the remaining work is preservation and verification.

**Gate:** Both jobs terminate successfully at 1,000,000 total files per host; strict inventories and immutable sample size/SHA256 checks pass. Counts alone do not establish payload integrity.

<a id="w102"></a>

## W102 · Complete Intel2 private peer and GC acceptance

**October 15 review:** W100 is closed by human acceptance. Its October 14 final Intel report includes both-host recovery/GC and cross-host peer PASS. Reconcile those exact fixtures and modes with this item before closing; do not keep “after W100 is repaired” as a current dependency. See [reconciliation](../status/2026-10/open-item-reconciliation-20261015.md).

**Class/state:** Validation follow-up; in progress, aggregate acceptance remains open.

**Evidence/current state:** Initial Intel2 private attempts stopped after the 213/214 core verdict, leaving later gates NOTRUN. Independent rounds now preserve per-round verdicts while continuing, and the current combined harness continues after core failure without changing its failed aggregate. The offline inspector now scopes markers/reservations to every owned fixture inode; unrelated production-style markers remain diagnostic. Earlier global-marker false failures remain recorded. Production wired peer passed 66/66 direct, with a later buffered append timeout retained; neither substitutes for full private acceptance.

**Current private gate:** The full combined harness passes both modes on both hosts on `3db4acf6` with the 1,000 ms trial; each core is 214/214 and each aggregate exits zero. Independent/fault and production acceptance remain in progress. See the immutable main checkpoint (archived raw evidence: `archive/raw-evidence-20261021:results/measure/20261011-intel-devel-intel/bundle1000-main-checkpoint-3db4acf6.json`).

**Remaining action:** Exercise independent remaining gates while preserving the failing aggregate verdict if needed; after W100 is repaired, repeat the entire unchanged private harness. Retain code/build identity and individual verdicts.

**Gate:** Full Intel2 private core, peer, reclamation, quota, cold restart and fencing gates pass without skipping or masking the W100 failure.

<a id="w103"></a>

## W103 · Investigate intermittent Intel persistence and stats timeouts

**Class/state:** Liveness/performance investigation; open.

**Evidence/current state:** Intel1 initially timed out at the 60-second many-files persistence preparation limit and the 30-second virt_stats_readable limit. Unchanged repeats passed. The stats repeat used an available older snapshot with a BUSY refresh warning. Four later production cold-persistence checks pass. A subsequent cold startup exceeds the 180-second readiness bound while making about 27 million small reads from a roughly 2 GB Raft log. Bounded replay batching and nondestructive read-error refusal pass real durable-store/fault tests; Fresh e66 startup passes in 105.25 seconds and the final 823 aggregate startup/mount checks pass in 181.86 seconds at unchanged per-node limits; all four peers and both opposite-host mounts are verified. The final direct pre-backpressure persistence checks pass on both hosts, with final-mode persistence reruns pending. A separate demonstrated feature-discovery defect converted unavailable authoritative policy into successful disabled commands; the repair preserves unavailable status and existing advisory feature state, and named policy/load/query gates pass both storage modes on both hosts. Final 823 query acceptance passes Intel2 direct and Intel1 buffered; Intel1 direct retains a 12-second stats timeout. Intel2 buffered passes loaded publication and exact 601-file/153,856-byte convergence, then exceeds the 150-second harness budget during sequential payload verification. Commit 12e65920 uses four bounded readers while retaining exact length/SHA checks for every file; local and both-host corruption/short/missing/concurrency regressions pass, with all six real query gates passing on both hosts and modes in the 7bde5f43 matrix. Original failures remain recorded; no universal freshness or timeout repair is established.

**Current private gate:** Both seven-flag query matrices, enabled `.efs` stats/find contracts and both real Valgrind modes pass on each host in the current trial. Production cold persistence and preservation checks remain required. This narrows the present acceptance scope without overwriting the earlier timeouts.

**Remaining action:** Correlate storage, queue and query refresh timings; obtain bounded reproducible evidence and fix any demonstrated cause. Persistence relates to W53/W97; command snapshot semantics remain W91/W92.

**Gate:** Repeated unchanged-limit cold persistence and command tests under representative load, retaining original failures and reporting snapshot age/refresh errors honestly.

<a id="w104"></a>

## W104 · Decide and gate writable shared mmap support

**Class/state:** Feature scope/design follow-up; deferred, currently unsupported by specification.

**Evidence/current state:** The POSIX extras suite intentionally skips writable shared mmap. This is not a newly established regression, and assigning this number does not authorize changing the current support contract.

**Remaining action:** Record whether writable shared mmap is required. If selected, specify dirty-page publication, synchronization, peer coherence, error propagation and durability before implementation; otherwise document the explicit deferred support boundary.

**Gate:** For implemented support, real shared mappings pass publication, concurrent peer, synchronization and cold-byte tests. Until then retain the explicit unsupported skip.

<a id="w105"></a>

## W105 · Stable NFS file handles across EFS client restarts

**Class/state:** Gateway acceptance/correctness investigation; open.

**Evidence/current state:** The product-gap record retains an Oct 5 macOS NFS cached-entry rename EIO after gateway restart while other operations remained usable. The mechanism is unproved; broader NFS evidence does not close restart/file-handle acceptance.

**Remaining action:** Trace kernel export/decode, inode generation and gateway lifetime; reproduce and repair the demonstrated restart behavior. Preserve existing payloads and separate native FUSE from NFS verdicts.

**Gate:** Named macOS and Linux NFS clients retain cached handles across a cold EFS gateway restart, with stat/read/readdir/create/rename and exact preserved-byte checks.

<a id="w106"></a>

## W106 · RDMA acceptance on AMD software RDMA and orcd-test hardware IB/RDMA

**Class/state:** Transport validation; open. Test placement decided by the user Oct 11, 2026.

**Governing test policy:** All RDMA work is tested on the AMD cluster using software RDMA, or on `orcd-test` using hardware InfiniBand/RDMA. Select the environment appropriate to the claim; software acceptance does not establish hardware acceptance. This policy applies to RDMA gates throughout the backlog, not just W106.

**Evidence/current state:** AMD software-RXE functional evidence already exists; current-code distributed and hardware acceptance must retain their own named gates. Intel remains the TCP acceptance deployment. Its 5 Gb/s links and absence of exposed RDMA devices/software modules do not block RDMA testing on the designated environments.

**Oct 14 merged devel acceptance:** frozen `a40428d9d` combines RDMA fixes,
cached EOF ownership and default Raft queued-entry guard. AMD full native,
four32MiB paused reads/digests, three quiet cores4536/4536, peer/cold/EOF and
three targeted sanitizers PASS. Quiet/loaded O_EXCL1000 each plus additional
loaded core1512/1512 PASS; stock deadlines, optional features OFF. Source-specific
Intel failures and broader/hardware gates remain open. See
[merged-source evidence/reproduction](../status/2026-10/devel-rdma-merge-qualification-20261014.md).

**Later Oct 14 AMD read update:** `ade336daf` bounded advisory peer ordering
passes four full32MiB paused-follower reads/digests at the unchanged180s outer
and30s read/5s pair budgets. Fresh quiet core4536/4536, peer/cold/EOF, clean full
native and targeted ASan/UBSan PASS. .efs/expiry disabled;
no TCP comparison. Earlier degraded failures retained. W106 broader/hardware
scope remains OPEN; see [current source/config/reproduction ledger](../status/2026-10/rdma-paused-follower-read-20261014.md).

**Oct 14 AMD update:** `a7e2b6b7d` early namespace leader routing qualified
on files/direct/strict Soft-RoCE with .efs/expiry disabled:
full native and three unchanged seven-client/jobs16 cores4536/4536 PASS,
no unlink/link EBUSY or admission refusals. Peer/cold/EOF PASS. Paused-follower
32MiB read gate FAIL (first8MiB verified, next read-length assertion).
W106 remains open; hardware acceptance and broader gates are not borrowed.
See [source/config/reproduction ledger](../status/2026-10/rdma-namespace-admission-20261014.md).

**Remaining action:** Run relevant current-code software RDMA gates on AMD and hardware IB/RDMA gates on `orcd-test`, retaining actual transport/device, code/build, topology and per-suite verdict evidence. Intel RDMA enablement or NIC/package changes are not part of this task.

**Gate:** Actual cross-host RDMA connection/device evidence plus unchanged POSIX, peer, direct-I/O, persistence and fault gates on the designated environment. Report AMD software and `orcd-test` hardware verdicts separately; neither TCP nor software-only results close hardware-specific obligations.

<a id="w108"></a>

**Oct 13 ORCD platform gate, now tracked separately as W118:** forced FUSE
direct reads and concurrent application `fork()` reproduce stale partial
private-buffer pages on that historical ORCD deployment.
No-fork native controls pass 80,000 files; adding forks fails after seven.
The W92 oracle's mount validation now uses exact in-process mount IDs so it
can qualify all bytes without causing that separate platform race. This is
not a general fork-safety fix or W106 closure. See the
[400 GiB source/control ledger](../status/2026-10/orcd-efs-400g-20261012.md).

## W108 · Resolve owner names in directory-local long listings

**October 15 review:** Recorded scoped acceptance supersedes the numeric-only implementation description below; that description is retained as the historical trigger. See [reconciliation](../status/2026-10/open-item-reconciliation-20261015.md).

**Class/state:** Command usability; closed (rebuilt ORCD rollout PASS Oct 12).

**Oct 12 acceptance:** `devel-efs` source `0dd2a7c7` passes all seven rebuilt
ORCD clients, warm/cold shared ls/find names, numeric mode and JSON, plus29
native regressions. RDMA/direct/files, commands enabled. [Exact-source qualification](../status/2026-10/devel-efs-query-20261012.md).

**Historical Oct 11 checkpoint:** names/fallback, bounded NSS cache, numeric `-n` mode and
safe output are implemented; 29 local regressions and the live candidate using
ORCD's actual snapshot pass. The running clients still embed the old formatter;
keep the rebuilt-client/shared find/ls deployment gate open.

`.efs/ls -l` and shared find rendering currently hard-code numeric UID:GID
formatting, so ORCD UID 246111 appears as a number rather than `erbmi1`.
Resolve human-readable names on the executing client, retain numeric fallback
and explicit numeric mode, and keep stored/JSON IDs unchanged. Gate known and
unknown mappings, safe output, repeated NSS lookup caching, and the rebuilt
ORCD virtual command. Now owned by `devel-orcd` under the user's ORCD assignment. See the [cause and plan](../status/2026-10/w108-owner-name-display-20261011.md).

<a id="w109"></a>

## W109 · ORCD metadata/query contention under load

**Class/state:** liveness/performance investigation; open.
**Assigned cluster:** `orcd-test` — native IB/RDMA, direct I/O.

**Oct 12 scoped acceptance:** `devel-efs` `0dd2a7c7` fixes fresh coherent
capture collisions without weakening transaction fences or test deadlines.
Three quiet seven-client ordinary-file rounds pass4,536 core/63 query cases,
peer67 and enabled cold exact-payload/path checks. The a54 baseline retains14
query failures. Broader original namespace/pressure/scale investigations stay
open; expiry and unplanned recovery are outside this profile.
[Fix and reproduction](../status/2026-10/devel-efs-query-20261012.md).

C profiles show substantial query rebuild work (42.96% inclusive on fcstor005);
fcstor004 logs 15 apply waits of 21.668–50.117 ms. Earlier full-load gates retain
namespace EBUSY and deep-directory/virtual-query timeouts. A causal connection
is not yet established. Correlate lookup/writeback timing, Raft authority/apply
queues, storage durability and query refresh before selecting a repair.

**Gate:** repeat unchanged-limit full native and peer gates under representative
load with no FAIL/NOTRUN, complete/correct query results and cold preserved
bytes. Related W66/W92/W23/D30 remain independently open. See
[evidence and closure plan](../status/2026-10/orcd-communication-20261011.md).

**Investigation update (Oct 11):** sustained deltas exceed the 1,024-change
incremental budget while each publication refolds over a million rows. Full
fallback is the strongest repair hypothesis; compaction overlap and GC BUSY
semantics need separate attribution. See the
[findings, hypotheses and discriminating tests](../status/2026-10/orcd-communication-hypotheses-20261011.md).

**Mac confirmation (Oct 11, devel-mac):** production-builder oracle tests
reproduce the 1,024 changed-inode cliff. Commits `7c3b48d2`, `dadbb2ef`, `ff5f1c87`, `408043b6` and `c09ef7f8`
journal larger deltas with bounded RAM, merge inode streams, validate exact
stat dependencies and batch alias lookups by shard. Mac buffered/TCP gates
and deployment are recorded separately from other clusters.
Dirty-directory fallback, representative performance and original liveness
gates remain open. The retained Mac namespace also rejects an old unlinked
directory during initial query build. See
[Mac evidence and gate checkpoint](../status/2026-10/mac-query-delta-20261011.md).


<a id="w110"></a>

## W110 · ORCD communication-loss diagnosis across EFS, IB and TCP

**October 15 review:** The oversized-frame TCP fallback statement below describes the old deployed source. Current devel uses segmented RDMA for application traffic on upgraded connections regardless of frame size (39d93093a). TCP setup and hardware loss/stall attribution remain separate; this is not W106 hardware closure. See [reconciliation](../status/2026-10/open-item-reconciliation-20261015.md).

**Class/state:** transport observability/validation investigation; open.
**Assigned cluster:** `orcd-test` — native hardware IB/RDMA and TCP side-channel.

Observed two EFS TCP retransmissions without resets/hard network errors, and
zero growth in selected IB error counters across eleven hosts. These samples
cannot provide an exact lost-RPC rate or exclude intermittent stalls; historical
IB totals and host-wide retransmissions are not EFS failure attribution.
Large frames intentionally use TCP even when RDMA is enabled.

**Remaining action/gate:** correlate request identity/outcome and retry timing
with endpoint/QP, TCP and IB evidence during a reproduced stall; validate
ambiguous-request recovery and acknowledged cold bytes with existing fault/
persistence gates. Use a private TCP comparison if needed; retain W106 broader
acceptance. Do not confuse EAGAIN, empty polls or retransmission with permanent
message loss. See [capture and plan](../status/2026-10/orcd-communication-20261011.md).

**Investigation update (Oct 11):** loss-probe/DSACK counter deltas support a
duplicate-probe hypothesis rather than demonstrated permanent RPC loss. The
five-second software send guard qualifies the hardware RNR retry concern.
Per-flow causality and deadline/recovery gates remain open; see the
[evidence and test hypotheses](../status/2026-10/orcd-communication-hypotheses-20261011.md).


<a id="w111"></a>

## W111 · NUC sustained durable-write slowdown: filesystem, device and queue attribution

**Class/state:** performance investigation; open. **Assigned cluster:** NUC.
Split from W97 by user request on Oct 11, 2026. This is not an AMD admission
acceptance gate. The bounded AMD unpaced overload/admission work is closed;
W97's independent replication-feedback acceptance remains separate.

**Finding:** Durable tiny-file throughput falls over sustained NUC runs while
server sync and device completion latency rise. EFS-stopped controls also show
a NVMe decline on fully written extents, so allocation alone does not explain
it. XFS journal work, block scheduling/queueing and device/cache behaviour
still need discrimination. No hardware ceiling or cache/firmware cause has
been established, and stable raw SATA controls do not repair the earlier EFS
SATA slowdown.

**Evidence transferred from W97 (historical observations unchanged):**

**Oct11 NUC isolated follow-up:** two eight-minute growing-file repeats outside
EFS reproduce aggregate430/428→188/186 durable64KiB writes/s, per-writer mean
sync~6.9→~16ms. Preallocated-ring repeats finish near438ops/s, with materially
different initial windows and tails. Allocation/overwrite behaviour matters,
but XFS versus drive/cache attribution is not yet isolated. All eight allocation cells, four separate XFS/perf/strace profiles and four
fully written-ring cells finish with exact reopen checks. Written NVMe repeats
also decline1373/1356→450/439ops/s, while block write/flush elapsed averages
increase~3×; written SATA stays near7100ops/s. This excludes allocation as the
whole cause but does not isolate drive firmware from the block queue.
W111 remains open; no drive settings or production defaults change.
[Evidence and limitations](../status/2026-10/devel-nuc-closure-20261010.md).

**XFS mechanism observed:** separate writer-TID counts show roughly two log-force
calls per fdatasync on growing files on both devices; warmed rings show zero.
Host-wide counters closely match growth and remain small for rings. This is
metadata-journal work, not a count of drive flushes. Stable raw SATA controls
do not repair the earlier sustained EFS SATA slowdown; NVMe cache/firmware
attribution remains unproven. A production layout port needs safe reuse
semantics first. Current durability barriers are retained.

**Oct 10 matched three-node drive test:** same frozen `6b8f05acb484` engine,
20 minutes per drive, true three-voter groups, preserved regular cluster stopped.
NVMe first/final rates 31.83/10.80 files/s and pooled server Raft sync
2.465/6.993 ms; SATA 562.73/299.40 files/s and 0.150/0.319 ms. Both drives slow;
SATA late rates fluctuate. NVMe root telemetry during slow phase has no reported
thermal events/warnings (composite <=45.85°C, sensor2 <=61.85°C). SATA health is
unavailable. Large inbox refusals are not necessary: NVMe records only 35,
SATA 124, with zero loader errors, replica catch-up and 64 exact cold payload
checks per drive. Normal four-node service/both mounts restore and verify.
**W111 remains open:** isolate growing-file/XFS versus drive service latency;
NAND cache cause and hardware ceiling remain unproved. This compares these two
models/storage paths, one run each, not protocols in general.
[Report](../status/2026-10/w97-three-drive-20261010.md).

**Oct 10 latest merged-code observation:** all 16 newly captured branch tips
integrate at `6b8f05acb484` and deploy to preserved NUC stores. A continuous
20-minute write / 10-minute drained pause / 20-minute same-worker resume creates
138,881 files with zero loader errors. First-minute rates 152.47 and 159.35
files/s fall to final-minute 52.85 and 48.05; corresponding NVMe flush means
rise from 1.33/1.34 to 3.65/3.66 ms. Rest restores the burst without restart,
but the decline repeats. n3 retains 75,109 sampled inbox refusals; all replicas
catch up. No root SSD health data arrives; cache occupancy/thermal cause and
hardware ceiling remain unproved. Native and unchanged-repeat full/fault gates
pass (POSIX 212/212, peer 64/64), but retain the earlier concurrent-append
30-second timeout. Defaults/diagnostics off are restored; 128 sampled exact
cold payload checks and live executable hashes pass. **Keep W111 open.**
Next isolate sustained durable-write latency with root NVMe health and matched
EFS-stopped/loaded growing-WAL versus preallocated-overwrite probes.
[Report](../status/2026-10/w97-latest-nvme-20261010.md).

**Oct 10 NUC:** return control reproduces fast-then-slow rates at 10 ms.
NVMe host flush mean rises 2.38 to 3.70 ms while rates fall; an independent
low-load XFS overwrite+fdatasync probe with EFS stopped measures NVMe 1.12 ms
versus SATA 85.9 microseconds at QD1. This localizes persistence costs but does
not identify the drive/filesystem mechanism or prove a software/hardware ceiling.
Checkpoint-tail experiment gains throughput but fails append replay acceptance;
keep the default; this persistence investigation remains open as W111. [Report](../archive/status-20261011/w93-checkpoint-cadence-20261010.md).


**Action:** Repeat growing-file, preallocated and fully written-ring controls
with comparable initial device state, workload/build IDs and durable payloads.
Correlate writer sync distributions, XFS journal activity, block dispatch/
completion latency, queue depth and scheduler waits; record device health,
temperature and power/cache telemetry where available. Separate EFS-stopped
controls from loaded EFS tests and NVMe from SATA verdicts. Keep existing
durability barriers and normal service/data intact.

**Done when:** Repeated controls identify the dominant cause with evidence
that distinguishes filesystem, block-queue and device effects. Any proposed
repair must improve sustained rates/tails in repeated comparable NUC runs,
retain bounded queues and peer progress, and pass exact cold-byte, native,
POSIX/peer and applicable persistence/fault gates. If the cause is a hardware
limit, document the measured boundary and mitigation without calling the
software repaired. No drive setting change is authorized by this split.

**Related:** W97 replication feedback, W93 group commit, W96 KV WAL allocation, W53 mixed-write tails and W99 capacity policy.
See the [current status and evidence index](../status/2026-10/w111-nuc-persistence-investigation-20261011.md).


### W112 — ordinary full overwrite loses acknowledged bytes on STALE replay

**October 15 review:** The closure at 02b9918b is the recorded scoped verdict. The older “close only after” sentence below preserves its original gate, not a reopened implementation task. See [reconciliation](../status/2026-10/open-item-reconciliation-20261015.md).

**Status:** closed at `02b9918b` for the reproduced canonical full-overwrite replay defect. **Cluster:** AMD/TCP, direct and buffered.
**Owner:** release integration; coordinate with NUC/writeback owner.

At d9d39acc a fsynced512-byte file overwritten with262,160 bytes reports
successful fsync/close, but the old first chunk survives on primary, peers and
cold restart. Actual-code regression fails; bounded full-ownership replay fix
passes complete normal/fault native, eleven sanitizer gates and both-mode exact
primary/peer/cold bytes plus physical cleanup; input and binary identities are retained. Keep partial-write ownership and fresh
publication/fence observations. Close only after full merged normal/fault,
sanitisers and both-mode exact immediate/cold/live gates pass.
[Evidence and closure scope](../status/2026-10/w112-full-overwrite-replay-20261012.md).


<a id="w113"></a>

## W113 · Aggregate application workload telemetry across FUSE clients

**Status:** proposed feature; implementation and live acceptance NOTRUN.
**Requested:** October 13, 2026. Initial target: ORCD, four storage nodes and
seven test clients. Documented on devel; no deployment or C changes authorized
by this note.

The portal should show the aggregate workload clients produce onto EFS,
separately from server storage activity, replication, erasure-coded fragments,
retries, background writeback and GC. Existing portal peaks select the largest
single-node sample; they are not simultaneous cluster or client totals.

**Recommended design:** inspect existing FUSE telemetry first. If it does not
expose application-boundary counters, add cumulative completed read/write
request counts and actual successful bytes returned/accepted at the FUSE
request/reply boundary. Record failures separately; optionally add metadata
operation counts. Do not count internal RPCs, retries or background flushes as
new application requests. Label writes as accepted application bytes, not
necessarily durably committed bytes. FUSE caching means these represent
requests reaching FUSE, not every userspace syscall or cached mmap access;
application benchmarking remains a separate measurement.

Expose per-mount identity, process/boot identity, monotonic sample time and
cumulative counters through a lightweight bounded interface. The portal polls
all configured test clients, derives rates from counter deltas and elapsed time,
and sums contemporaneous client samples by operation class. Handle restarts,
counter resets, multiple mounts, missing/stale samples and clock alignment
explicitly. Inspect existing interfaces before choosing a file or management
endpoint; the portal should not need to parse verbose logs.

**Display:** a minimal Client workload section with current aggregate read/write
ops/s and throughput, simultaneous peaks since portal start, peak timestamps
and coverage such as 7/7 clients reporting. Format bytes/s automatically as
B/s, KiB/s, MiB/s or GiB/s, with consistent IEC units. Keep Server storage I/O
and internal traffic separate. Sum the same interval's rates before recording a
peak; never add independently recorded per-client maxima. Mark incomplete
samples partial (for example 6/7) and exclude them from complete aggregate peaks.

**Acceptance:** deterministic counter/rate/format tests plus an ORCD seven-client
known-byte workload. Check exact successful/short/failed read/write accounting,
client restarts/resets, duplicate mount discovery, missing clients and peaks
occurring at different times. Demonstrate retries and replication do not inflate
client totals. Validate direct/TCP first; extend transport/mode coverage only if
the implementation touches those paths. No implementation or performance claim
is made by this discussion note.


## W115 · Storage-location availability and failure-domain inventory

**Status:** proposed feature; implementation/acceptance NOTRUN. Requested
October 13, 2026; initial ORCD topology: four nodes, six storage locations/node.
Documentation only; no failure injection, automatic repair or rollout.

Report stable storage identities, owning node, capacity, availability and last
observation for each location. Distinguish available, failed/unavailable,
read-only/unhealthy and unknown/stale; an up daemon does not prove all its paths
are working. Identify shared physical devices: 24 paths need not be 24 independent
failure domains. Keep location-count and capacity-weighted availability separate.

24/24 online is 100% location availability; 23/24 is 95.8%; losing one six-drive
node leaves 18/24 (75%). None of these is parity coverage or a safe-loss budget.
An unavailable drive/node is not necessarily permanently destroyed.

**Gates:** individual-drive failure with the node alive, whole-node outage,
missing/stale probes, duplicate device/path identities, unequal capacities and
recovery. Start with read-only reporting; fencing/re-placement policy remains
separate. Supplies observations to W116/W117; W99 still owns capacity protection.

## W116 · Verified byte-weighted data redundancy coverage

**Status:** proposed feature; implementation, physical inventory and live gates
NOTRUN. Node/capacity status and healing progress currently do not supply this
verified global percentage. Experimental repair prerequisites are not that metric.

Ordinary EFS 2+1 uses three fragment roles on three distinct nodes; any two valid
roles reconstruct a chunk. A fourth node adds placement capacity, not a second
parity role. Classify authoritative live logical payload bytes into:

- Fully protected: three accessible checksum-valid roles; one further role loss tolerable.
- Readable, degraded: two valid roles; no remaining fragment-loss margin.
- Unavailable: at most one valid role; not proof of permanent loss.
- Unknown/unverified: incomplete, stale or inconsistent authority/inventory.

Weight by logical payload bytes, not drives, file counts, physical fragment bytes
or nominal capacity. Define sparse-hole treatment and the denominator explicitly;
report verified versus total materialized live bytes. Include all required base,
delta and fold dependencies; a healthy base cannot hide a missing published delta.
Unused capacity is separate. Unknown bytes must not silently count as healthy.

Use bounded authoritative enumeration with a coherent generation/cut, physical
placement and integrity verification, durable store identities, scan progress and
observation age. Placement/liveness alone can supply only an explicitly labeled
estimate. Extra copies do not create extra independent roles. Revalidate after
concurrent publication/deletion/repair or root reincarnation; avoid unbounded RAM
and a full scrub on every portal poll. Do not imply automatic repair activation.

Keep data coverage separate from Raft quorum, service/read/write availability,
write admission, hardware health and repair progress. Metadata may be unavailable
while fragments remain reconstructable. No arbitrary percentage of drives is
safe to lose: two missing roles of the same chunk exceed its redundancy.

**Gates:** known-size fixtures with 3/2/1/0 roles, corrupt/missing roles, failed or
short probes, version races, duplicate copies, unequal root usage, sparse/overlay
content, restarts, partial scans and stale results. Byte categories must partition
the measured data correctly; restore protection only after verified durable
rebuild. Preserve W71/W75 and read-authority/repair contracts; none close here.

## W117 · Portal protection breakdown and failure-scenario comparison

**Status:** proposed feature/mockup; implementation/measured ORCD health NOTRUN.
Depends on W115/W116. Show separate storage availability and a compact pie/donut
of protected, readable-degraded, unavailable and unknown logical bytes. Include
percentages, human-friendly bytes, verified age and inventory coverage. Label
estimates versus verified measurements; keep metadata quorum and repair progress
separate. Do not present one overall health score or a safe-drive-loss allowance.

Illustrative pre-repair model only: four nodes, six equal independent drives/node,
uniform equal-byte groups on all three-of-four node placements and six drive
choices/node, all three roles initially valid. Not observed ORCD values:

| Failure | Drives online | Fully protected | Readable, degraded | Unavailable |
| --- | ---: | ---: | ---: | ---: |
| None | 24/24 (100%) | 100% | 0% | 0% |
| One drive | 23/24 (95.8%) | 87.5% | 12.5% | 0% |
| Three drives on one node | 21/24 (87.5%) | 62.5% | 37.5% | 0% |
| One drive on each of three nodes | 21/24 (87.5%) | 66.55% | 29.51% | 3.94% |
| One node | 18/24 (75%) | 25% | 75% | 0% |
| Two nodes | 12/24 (50%) | 0% | 50% | 50% |

Reproduce by enumerating four three-node subsets and 6^3 root assignments each
(864 equal-weight groups). Fail drive indices below f[n], with vectors
[0,0,0,0], [1,0,0,0], [3,0,0,0], [1,1,1,0], [6,0,0,0], [6,6,0,0]; classify by
0/1/2-or-more missing roles. Actual placement, uneven usage, corruption,
incomplete third writes and rebuilds change the results. These are data-byte
coverage charts, not whole-file recovery or metadata/client availability.

**Gates:** deterministic model/chart calculations, byte/percentage formatting,
accessible labels, unknown/partial/stale inventories, identical drive counts with
different failure domains, and verified rebuild transitions. Measured ORCD
protection claims require W116 evidence first.


<a id="w118"></a>

## W118 · Direct-read/fork application-buffer correctness

**Class/state:** Transport-independent platform correctness; historical ORCD
failure open, not reproduced on private Intel (Oct 14, 2026). Separate from
closed W100 and broader RDMA acceptance W106.

**Evidence:** Historical ORCD reads return stale application-buffer bytes when
another thread forks, despite correct bytes captured before FUSE replies.
Current private Intel uses matching devel production inputs with TCP/direct I/O,
`.efs` client/server and expiry disabled. The original
fork/no-fork controls pass. Intel's loaded FUSE module matches the inspected
on-disk build and uses direct-I/O page pin/unpin APIs. No kernel version-only
claim about ORCD vendor backports is justified.

**Implemented:** Oracle/self-test `8adc30ec9` repairs a reproduced false PASS
when every fork fails, requires measured successful fork/read activity, checks
exact EOF and adds a child-held disjoint-prefix COW stress control. Native and
ASan/UBSan/leak self-tests pass on both Intel hosts, including corruption/length
negative controls; the native fork-failure interposer is correctly rejected.
Final qualification passes 281600 exact-byte/EOF cycles, mounted core 216/216
per host and fresh-client 4096-file/1 GiB verification per host. Production/private
main identities are unchanged; no extra client/test controller remains. This is
a test correction, not an EFS data-path repair.

**Remaining:** Inspect the loaded FUSE implementation on an actually failing
host and reproduce there with the strengthened oracle. If page pinning is
missing, qualify an appropriate vendor kernel fix/equivalent upstream
`738adade96b2` backport. Do not change cache-coherence behavior or label Intel's
non-reproduction as a universal fix. ORCD was not changed or requalified here.

**Qualification/reproduction:** [Private Intel fork/read ledger](../status/2026-10/intel-direct-read-fork-20261014.md).
The ledger separates source-specific controls, final qualification, historical
failures and interrupted runs. W100 stays closed by human acceptance.


<a id="w119"></a>

## W119 · ORCD normal-operation RDMA failures and blocked clean stop

**Same-day TCP/direct, commands-disabled rerun:** same product source
`b3e93177c138`, verified TCP with no uverbs and no `.efs` on all seven mounts.
895 PASS /120 FAIL /12 SKIP /520 NOTRUN; cross-host peer61/67. Persistence
preparation23/27; cold verification25/27 after authorized forced restart,
including all23 successfully prepared cases. Clean stop refuses unresolved
writes/leases on008. Fresh private TCP core216/216, peer67/67, physical GC/cold
cleanup,23 standalone fault checks and selected Valgrind gates PASS. Thus the
retained multi-host failures are not confined to RDMA or enabled queries; the
fresh/private and retained/multi-host differences still need isolation. No new
product fix is implied. [Full TCP configuration, commands, limits and verdicts](../status/2026-10/orcd-tcp-direct-disabled-20261015.md).

**Class/state:** correctness/liveness investigation; OPEN, October15,2026.
Source `b3e93177c138` on physical orcd-test, files/direct/native RDMA,
`.efs` enabled, expiry disabled. Original seven-client run:
550 PASS,150 FAIL,1 SKIP,846 NOTRUN. Cross-host peer59/67. EIO on ordinary
append/CREATE/attributes, EBUSY in enabled query paths, and timed-out workers
remain. Clean stop refuses unresolved writes/leases on fcstor007; post-restart
persistence verification is NOTRUN. Private GC also retains physical files
after a failed POSIX cleanup; its causal interpretation is unestablished.

**Next/gate:** isolate each reproduced cause on current source, preserving
request outcomes, fixture ownership, exact bytes and existing deadlines. Pass
full concurrent/peer/query gates and orderly drain/restart/payload verification;
prove owned physical cleanup independently of a zero queue estimate. Keep
W106 hardware, W109/W92 query and W118 platform scopes distinct. This new
observed failure does not reopen human-closed W100 or attribute its root cause.
[Configuration, commands and evidence](../status/2026-10/orcd-devel-qualification-20261015.md).

<a id="w120"></a>

## W120 · Qualification fixtures drifted from production source and unique names

**Class/state:** verification correctness; OPEN, October15,2026.
At `b3e93177c138`, `test_lookup_replacement.py`'s extracted host stub lacks
production `h->s`, so the test cannot compile. The enabled-command GC harness
also rejects the options script's new `efs-options-gates-<suffix>` name after
its command assertions pass. Later physical cleanup is NOTRUN. The same native
run records stale generated architecture outputs after status restructuring;
those outputs are regenerated in the subsequent documentation commit, without
changing that historical FAIL or repairing the two fixture defects.

**Next/gate:** update the stub with faithful required production context and
safe ownership validation for the uniquely named options fixture. Require the
existing semantic positives/negative controls, complete command cleanup,
`make test` and docs-check to pass on the repaired integrated source. Do not
replace asserted behavior with a skip or merely suppress the failing command.
[Original failures and reproduction](../status/2026-10/orcd-devel-qualification-20261015.md).


**October 15 AMD follow-up (isolated branch):** `f6235bb73` repairs the LOOKUP
stub and tests both null and present reader identity. `85a9ad6b5` regenerates
architecture outputs and passes full native testing on AMD. Subsequent Raft
changes have separate acceptance in the [AMD RDMA/direct ledger](../status/2026-10/amd-rdma-posix-20261015.md).
Enabled-command cleanup ownership remains NOTRUN in this commands-disabled
profile; W120 is not closed and the earlier frozen-source FAIL is retained.

**October 22 (`devel-k25`, alpha K25): both fixture defects are fixed on
devel; the cluster acceptance is NOTRUN.**
- The LOOKUP stub: repaired at `f6235bb73` (reads `h->s`, checks null and
  present reader identity); `tests/test_lookup_replacement.py` is in
  `make test`, so the slice is compiled against production on every run.
- The ownership assertion: `d0761644e` made `gc_reclamation.py` accept
  the suffixed `efs-(command|options)-gates-[0-9]+` trees, and it removes
  only the trees that appeared under the mount during the gate.
- New `tests/test_live_fixture_names.py` (in `make test`) keeps the three
  files in step without a cluster: it reads the harness's ownership
  pattern and the two fixtures' name expressions, requires the pattern to
  accept both generated names and to reject the old fixed name, a
  non-numeric suffix, a nested path and foreign trees, and requires the
  cleanup to act on the created set only. Either drift fails the unit gate
  before a cluster run.
- Still owed, cluster only: the enabled-command gate itself
  (`gc_reclamation.py --efs-commands-only` with physical cleanup) on the
  alpha profile, so the recorded frozen-source FAIL stays until that run.


<a id="w121"></a>

## W121 · Immediate read after successful fsync returns the previous file's payload

**Class/state:** normal-operation data correctness; OPEN, October16,2026.
On `fa29f9277` ORCD native RDMA/direct, `.efs` enabled,
expiry disabled: seven clients, eight writers and two query
threads each. Unique512-byte file: create/write/fsync/close, exact readback,
unlink. Four90s rounds reproduced255 mismatches in123,932 cycles, although
all write/fsync/close and unlink operations returned success. Both unmodified
devel and the restored queued-read-vote candidate fail; this is not isolated
to that scheduling change. Examples return the prior file's512-byte value.

**Diagnosis/gate, October 16:** correct bytes reach the FUSE reply, but
concurrent fork causes stale application buffers on ORCD's unpinned FUSE
kernel read path. Fixed-file reproduction: 86,629/433,368 failures with fork,
0/486,164 with posix_spawn. The installed module uses iov_iter_get_pages2;
upstream fix 738adade96b2 pins these pages. Kernel remediation is deferred
by the user; W121 remains OPEN. Isolate query subprocesses from reader
address spaces for performance experiments, without treating that workaround
as application correctness acceptance. Require a fixed-kernel fork/read
rerun plus original mixed load, peer and clean-restart checks.
[Diagnosis and regression](../status/2026-10/orcd-w121-fork-read-20261016.md).
Unplanned recovery remains deferred.
[Reproduction, source identities and results](../status/2026-10/orcd-queued-read-vote-20261016.md).


<a id="w122"></a>

## W122 · Discoverable effective settings for efsd, efs-fuse and the portal

**Class/state:** product observability feature; the alpha 1.0 part (D46 item 3)
is DONE Oct 30, 2026: `efs-mgmt settings` ([evidence](../status/2026-10/s4-effective-settings-20261030.md)).
The JSON interface and the portal Settings section below remain beta backlog,
PROPOSED October 16, 2026; the rest of this item records that feature and
its acceptance is NOTRUN. It does not restore
archived experimental features or enable expiry.

**Problem:** binary help lists command-line options and efs-mgmt offers
individual status/policy commands, but there is no complete machine-readable
catalog of supported startup settings and runtime controls, or their effective
values. The portal's process argument/environment probe can show explicit
launch overrides only. An unset variable is not proof of a disabled feature;
version defaults, normalization and later policy changes remain invisible.
The current portal Settings draft is partial observability, not completion.

**Proposed behavior:**

- Maintain role-specific catalogs for `efsd` and `efs-fuse`, shared by help,
  validation and introspection where practical. Include CLI options, supported
  environment settings and existing mutable runtime policies. Do not expose
  fault-injection controls as supported beta configuration.
- Provide a versioned JSON interface, provisionally `efs-mgmt settings --json`,
  identifying the target process/role and build. Daemon lookup and FUSE-client
  lookup need distinct explicit targets: the daemon cannot infer client state.
  Define an authenticated/authorized read-only client introspection mechanism
  independent of whether `.efs` commands are enabled.
- For every supported setting report name, description, type, unit, valid
  range/choices, build-specific default, effective value, value source and
  applicability. Sources distinguish CLI, environment, default and runtime
  policy. Report restart/remount-required versus live-changeable, and identify
  any existing supported setter without adding a universal mutation endpoint.
- Read normalized active state rather than presenting environment text as
  effective configuration. Mark unavailable, unsupported, redacted and unset
  states distinctly. Never disclose credentials or arbitrary environment data.
- Near the bottom of the portal, show a read-only Settings section with a
  process selector, daemon/client scope, build identity and observation time.
  Distinguish stale/disconnected data and mixed builds. Keep a clearly labelled
  partial fallback for older binaries; never invent defaults for them.

**Acceptance gates:** catalog coverage of supported startup/runtime controls;
CLI/environment precedence and validation; defaults versus explicit overrides;
normalized/effective values; live policy updates; restart/remount semantics;
separate daemon and client targets; disabled `.efs`; access denial/redaction;
mixed/older builds; stale portal observations. Run focused integration on AMD
or Intel with a small cluster and two clients; ORCD scale is not required.
No live configuration editor or automatic rollout is included in this item.


<a id="w123"></a>
## W123 — Automatic crash recovery through per-file durable versions

**New feature; proposed 2026-10-16.** Design/ordering review first; implementation and acceptance NOTRUN. Recover committed state without node format/rebuild while retaining immediate visibility, grouped barriers and fsync guarantees. Related W71 stays open. [Canonical feature plan and gates](crash-safe-durable-versions.md).

<a id="w124"></a>
## W124 — Fast delete: quota at delete, batched reclaim and fragment slot reuse

**Performance/capacity; proposed 2026-10-18.** Design review first; implementation, private A/B and orcd-mini acceptance NOTRUN. POSIX delete stays metadata-only. Revised after design review: logical quota is credited exactly once when removal is final, with reclaim-pending bytes and physical availability (atomic per-filesystem reservations) reported separately. Reclaim moves from inode-at-a-time processing (2–3 proposals and ~8 fsyncs per inode) to bounded batches per owning group, with a journal-first node protocol (accepted for reclaim before the acknowledgement, physically reclaimed later). Rate targets are hypotheses for the A/B. Then small-file packing (W125). Slot reuse (needs reader retirement) and subtree delete are deferred. Motivated by 0.18–0.21 GiB/min reclaim and a 398 GiB-per-node backlog on orcd-mini. [Canonical proposal and gates](fast-delete-reclaim.md).

<a id="w125"></a>
## W125 — Small-file packing by default (background packer)

**Capacity/performance; proposed 2026-10-18; revised to background packing after close.** Packing at close failed the early P1 measurement (close 5.4× slower, throughput −71 to −78%), so files are written exactly as today and an always-on background packer moves closed files below the threshold (initially 16 KiB) into shared segments of ordinary fragments (no data in metadata rows), lifetime-grouped by publication group, directory subtree and creation epoch, then retires their per-file fragments through W124's batched journal. Larger files keep per-file fragments. The same copy-forward engine compacts survivors of mostly-dead segments (bounded overhead ≤1/t). One write path and no switch that disables the packer: tag the last devel commit without it (`archive/unpacked-small-files-<date>`); comparisons build the tag. Existing small files are backfilled. Pieces ported from `archive/packing-containers-20261016` (D37) without the client writer, cohorts, `EFS_PACKED_WRITES` or the container engine. Motivated by ~800× raw amplification for sub-KiB files on orcd-mini. [Canonical proposal and gates](small-file-packing-default.md) · [implementation plan](small-file-packing-plan.md).

<a id="w126"></a>
## W126 — KV readers convoy behind exclusive LSM phases on a busy leader

**Performance; opened 2026-10-21. Steps 1 and 3 deployed on orcd-mini (`8fb4247ad`, 2026-10-21 23:14Z). Lock-wait gate PASS; create-rate gate FAIL (no measurable gain; throughput is bounded elsewhere). Step 4 deferred.** [A/B evidence](../status/2026-10/orcd-mini-w126-ab-8fb4247ad-20261022.md).
Found under the user's 32M-file `tiny_files.py` run on orcd-mini `47ba6b590`
([profile](../status/2026-10/orcd-mini-profile-47ba6b590-20261021.md)). From ~1.0 to
~2.6 M files, creates fell from 2,564 to 1,130 files/s. Over the same span,
leader n1's LSM lock waits rose from 3.3% to 16–18% of its context switches.
- About 93% of the read waits were LOOKUP → `efs_meta_apply_getattr` gets.
- Apply's own blocked switches sat in `pthread_rwlock_wrlock`: 1,051 in a
  3 s DWARF capture.
- `apply-sleep` (>20 ms) occurred 1,400–2,600 times per ~90 s window, up to
  400 ms.

**Mechanism.** Every KV read (point get or scan) shares one `view_rw` per
node. The lock is writer-preferring so Raft apply cannot starve. Each
exclusive acquisition (`lsm_lock`) therefore waits for every in-flight
reader, including long scans, and new readers queue behind it. Both Raft
groups share the node's KV, so W66's leader distribution alone does not
remove this ([`h->mu` plan](../status/2026-10/raft-host-mu-plan-20261016.md)).

**Step 1 (implemented).** Writer-owned flags and counters change only under
`mu`, and readers only read them. A new `lsm_peek_lock` takes `mu` without
`view_rw` for read-only peeks:
- the failure-flag check before every batch's WAL append, which halves the
  exclusive phases per applied batch;
- REPORT's `efs_kv_lsm_l0_hot`;
- `efs_kv_lsm_stats` and `seg_count`;
- the query-refresh revision reads (`metadata_revisions`,
  `transaction_revision`/`activity`, `cleanup_deferred`).

Peeks kept `lsm_lock`'s fail-fast abort inside a read section (removed
by the October 24 peek-ordering fix below).
`tests/test_kv_lsm.c` `test_peek_beside_reader` parks a reader inside a scan
callback and requires every peek to return. It FAILs on `47ba6b590` and
PASSes with the change. On node9901, the patched tree passes `test_kv_lsm`,
`test_kv_lsm_concurrent 4`, `test_kv`, `test_meta_apply`, `test_raft_store`,
`test_query_disk`, `test_txn`, `test_kv_snapshot_tail`, `test_kv_reader_gate`
and `test_query_catalog`.

**Step 2 (folded into step 3).** A flush of 100 ms or more logs
`kv-flush: files= io_ms= manifest_ms= view_yielded=`. On orcd-mini, flushes
wrote 26–37 L0 files with 117–160 ms of I/O each. Before step 3, all of that
ran under the exclusive view.

**Step 3 (`8fb4247ad`, implemented and deployed).** After the pending merge
the memtable is frozen, because every writer waits on `mu`. At the outermost
writer level, `kv_flush_locked` therefore yields the exclusive view and keeps
`mu` while it writes and fsyncs the L0 files, the MANIFEST and the WAL
reset. It retakes the view only to publish the L0 slots and to clear the
memtable. Between those two steps, readers find identical rows in both. The
memtable still clears only after the MANIFEST write succeeds.
`test_kv_lsm` and three runs of `test_kv_lsm_concurrent 8` PASS.

**Verification.**
- `make test` (`scripts/make_test_summary.sh`): 813/813 commands, 1
  environmental failure (docs check without `results/`).
- orcd-mini deploy and POSIX smoke: 216/216 PASS.
- A/B (A 8fb, B 47ba, A' 8fb) with the user's exact `tiny_files.py` shape,
  at matched new-file counts:
  - leader LSM lock waits 1.6–6.0% vs 13.6% at 0.9 M, and 5.4% vs 20.9% at
    1.7 M;
  - creates/s 736 / 598 / 551 at 0.9 M, which follows the run order, not
    the build.

The remaining leader waits are `h->mu` in `host_pump`, proposals and REPORT
([`h->mu` plan](../status/2026-10/raft-host-mu-plan-20261016.md)), plus XFS log
fsync waits.

**Peek ordering (October 24, `680a7d0dd` on
`claude/devel-w126-peek-8a1155`, not merged).** K30 pinned a remaining
defect: peeks took `mu`, and a writer holds `mu` while it waits on
`view_rw` for readers, so every peek waited for the longest reader. Peeks
now take a separate `peek_mu`, which a writer holds exactly while it owns
`view_rw` exclusively (order `mu`, `view_rw`, `peek_mu`). Yield, reclaim
and cond waits release and retake it with the view, so peeks also run
during flush I/O. A peek inside a read section is now allowed.
`test_peek_beside_reader` is a liveness test in four modes, and there are
new peek storms beside flushes and compactions. `make leak-check` no
longer skips the case. [Evidence](../status/2026-10/w126-peek-order-20261024.md);
the orcd-mini A/B rerun is NOTRUN.

**Remaining.** Step 4 (bound how long `merge_scan` holds the shared view) is
deferred until LSM waits rise again. Create throughput on orcd-mini is not
a W126 matter.

<a id="w127-w131-fix"></a>
## W127–W131 apply hardening — implementation (October 22)

**Implemented on `claude/dead-code-cleanup-5f7087`; not merged.** One package,
as the scope review asked:
- `EFS_ERR_UNSUPPORTED` (-24) is the "unsupported or malformed encoding"
  class. Dispatch returns it for unknown tags and for reserved or retired
  tags; the DIR, SESSION and TXN decoders for unknown sub-tags and short
  frames; the other decoders for length and count errors. No normalization
  list in `host_apply` turns it into success. Business refusals (SALT
  mismatch, QUERY_POLICY CAS, the other ring verdicts) are unchanged, and
  group-routing mismatches still answer INVAL/PROTO.
- On that result `host_apply` aborts the KV scope (no cursor), returns the
  error so the Raft core does not advance `applied`, and marks the group
  `incompatible` (sticky, separate from `kv_incomplete`): one diagnostic
  line with group, index, term, tag, sub-tag and length; step-down; no
  campaign; proposals and ReadIndex refused with `EFS_ERR_UNSUPPORTED`.
  A retried apply returns at once without dispatching.
- W130: DIR returns IO/NOMEM so the per-index retry applies.
- W131: no KV engine returns IO (logged once) instead of OK; the empty
  no-op entry still applies.

**Evidence (node9901, gcc 11.5.0):**
- `tests/test_apply_unsupported.py` (wired): the production `host_apply`
  over a real KV LSM. An unsupported verdict on a normally-normalized tag
  leaves no row and no cursor, also after reopening the KV; the state is
  sticky; another group on the same KV still applies; a missing engine is
  refused; DIR storage errors retry; unknown or short DIR/TXN frames are
  unsupported. `test_gc_verdict.py` checks that no verdict list absorbs it.
- `scripts/evidence/w127/w127_incompatible_entry.sh`: a private 3-node TCP efsd set
  (ports 17631–17633). An entry with unknown tag 200 is committed to
  group 0; all replicas log the diagnostic and keep `applied` below it;
  group 0 has no leader and refuses a new MKFS; group 2 keeps its leader
  and stays applied; after restarting all nodes the same holds. PASS.

**Remaining:** RDMA and multi-host runs; the one-replica DIR fault
injection (W130); cross-group and cached read refusal and a status-reply
field (W66 B4); prevalidating batch members before the first side effect
(they are rejected inside the aborted scope today). **New finding:** the
proposal RPC accepts a tag this build does not know, so any connection can
commit such an entry and halt a group. Submit-side refusal of unknown tags
belongs with the W133 connection-state matrix.

<a id="w127"></a>
## W127 — Metadata apply accepts unknown command tags as applied

**Correctness; opened 2026-10-21 from the [dead-code audit](../reviews/dead-code-review-20261021.md) M1; FIXED on `claude/dead-code-cleanup-5f7087` (not merged); unit and private 3-node gates PASS, RDMA/multi-host NOTRUN.**
`host_apply_dispatch` ends in `return EFS_OK;` (`src/server/raft_host.c:3507`).
Only the reserved ranges 45–51 and 55–57 are refused (`:3410–3416`). Any other
tag this build does not know is consumed: the KV cursor advances
(`:3005–3010`), and `applied` moves past the entry on every replica, with no
effect and no error. Evidence is a code reading at `0bdf55256`, confirmed by an
independent review. It has not been triggered on a cluster.

**Fix and gate:** this is the concrete defect behind [W66](../status/archive/metadata-scaling.md#w66-acceptance-checklist-consolidated-oct-21)
B1–B4.
- Add a distinct fatal "unsupported encoding" outcome, decided before any
  mutation.
- On that outcome: abort the KV scope, leave the cursor and `applied`
  unchanged, and withdraw readiness.
- Test at the real apply boundary with a synthetic unknown tag: check the
  verdict, the cursor, and the state after restart.
- No old-binary or old-log matrix.

<a id="w128"></a>
## W128 — Metadata apply accepts unknown sub-tags and short frames as applied

**Correctness; opened 2026-10-21 from the audit M2; FIXED on `claude/dead-code-cleanup-5f7087` (not merged); unit gates PASS.**
These decoders return `EFS_OK` without any effect (`raft_host.c`):
- `apply_dir_cmd`: short frame (`:2226–2227`) and unknown kind (`:2239–2240`).
- `apply_session_cmd`: short header (`:2381–2382`), per-kind short frames
  (`:2387`, `:2393`, `:2404`, `:2430`, `:2454`, `:2474`, `:2482`, `:2511`)
  and `default:` (`:2515–2516`).
- `apply_txn_cmd`: `default:` (`:2834–2835`).

Evidence: code reading at `0bdf55256`; not triggered on a cluster.

**Fix and gate:** route these cases to the W127 outcome. W66 B1 names "every
sub-tag". Validate every member of a batch before any side effect. Test with
synthetic malformed frames for each decoder.

<a id="w129"></a>
## W129 — `host_apply` turns decoder errors into success and commits the cursor

**Correctness; opened 2026-10-21 from the audit M3; FIXED on `claude/dead-code-cleanup-5f7087` (not merged); unit gates PASS.**
- For about 45 command tags (`raft_host.c:2941–2962`), `host_apply` forces
  the result to `EFS_OK` whatever the apply returned. Only IO/NOMEM are
  restored (`:2984–3000`).
- So a decoder `EFS_ERR_PROTO` (for example a wrong-length CREATE) commits
  the cursor and is skipped on every replica.
- QUERY_POLICY (`:2966`), CREATE_REFUSAL/EXPIRY (`:2967–2970`) and nine
  SESSION sub-tags (`:2975–2982`) do the same.
- `tests/test_gc_verdict.py:75` asserts
  `core_result(EFS_MD_CMD_APPEND_RES,EFS_ERR_PROTO,37)==EFS_OK`, so the test
  suite currently protects this behaviour.

**Not every PROTO is a decode failure.** SALT answers PROTO for an anchor
mismatch (`:2933–2935`), and QUERY_POLICY treats PROTO as a logical CAS
verdict (`:2963–2966`). Both are legitimate business refusals.

**Fix and gate:**
- Decoders return the W127 malformed/unsupported outcome. Business refusals,
  PROTO included where it means a refusal, stay ring verdicts.
- Removing PROTO from one allow-list is not the fix.
- Replace the expression-level check in `test_gc_verdict.py` with tests at
  the apply boundary: verdict, cursor and restart.

<a id="w130"></a>
## W130 — DIR apply swallows storage errors; replicas can diverge

**Correctness; opened 2026-10-21 from the audit M4; FIXED on `claude/dead-code-cleanup-5f7087` (not merged); decoder unit gate PASS, one-replica fault-injection gate NOTRUN.**
- `apply_dir_cmd` maps NOT_FOUND/INVAL/BUSY to OK, then logs every other rc
  (IO and NOMEM included) and returns `EFS_OK` (`raft_host.c:2242–2249`).
- DIR is also missing from the IO-retry list (`:2984–3000`).
- A failed directory split or migrate step therefore advances the cursor on
  that replica only. The size-triggered split is live
  (`src/meta/dir_layout.c:23–37`).

Evidence: code reading at `0bdf55256`; not triggered on a cluster.

**Fix and gate:**
- Return IO/NOMEM so the existing per-index retry applies.
- Route malformed DIR entries to W127.
- Test: inject a DIR storage failure on one replica, then show recovery and
  equal state on all replicas.
- If the spread-policy decision removes this path (audit X1), close W130
  with that removal.

<a id="w131"></a>
## W131 — Missing KV engine counts as applied

**Correctness; opened 2026-10-21 from the audit M5; FIXED on `claude/dead-code-cleanup-5f7087` (not merged); unit gate PASS, reachability still unproven.**
`host_apply` stamps the apply ring `EFS_OK` and returns OK when
`!h || !h->kv || !cmd || clen==0` (`raft_host.c:2891–2896`). `clen==0` (a
Raft no-op) is legitimate. A missing `h->kv` is not: the entry would be
consumed without effect. No path that reaches it with the pump running is
known yet, so confidence is Medium.

**Fix and gate:** separate the no-op case from the missing-engine case, and
make a missing engine fatal. A unit test of `host_apply` with no KV engine
must leave the cursor unchanged.

<a id="w132"></a>
## W132 — `NODE_LEFT` lets any connection drop a node from membership

**Correctness / safety; opened 2026-10-21 from the audit P3; FIXED on
branch `devel-k03` (`8727e3afe`, 2026-10-22), unit gate PASS, cluster
NOTRUN.**
- Fix: ID 24 is retired and listed in `EFS_MSG_IS_RETIRED`, so a frame
  carrying it is refused before dispatch by `retired_refuse` (no reply,
  connection closed). The `NODE_LEFT` case in `handler.c`, `struct
  efs_msg_node_left` and `server_remove_node_from_cluster` (no other
  caller) are deleted. No ID moves; no replacement message.
- Gate: `tests/test_node_left_refused.py` (in `make test`) embeds the real
  receive-and-refusal prefix of `server_handle_conn`, sends a `NODE_LEFT`
  frame over a socketpair and checks no reply, closed connection, nothing
  dispatched, membership unchanged; a `HEARTBEAT` control frame proves the
  embedded loop dispatches live frames. `tests/test_retired_messages.py`
  lists 24. Build PASS on efs2 (Fedora 42, aarch64, gcc); every `make test`
  line PASS there except `./tests/test_reclaim`, which fails the same way
  on a pristine devel build of the same host (hardcoded `/tmp` roots on a
  972 MB tmpfs) and is unrelated; the live wrapper test needs `TMPDIR` on
  a real disk for the same reason. Not exercised against a running cluster.
- `src/server/handler.c:902–911` calls `server_remove_node_from_cluster`
  (`src/server/cluster.c:402`) for any connection that sends
  `EFS_MSG_NODE_LEFT`. It needs no declaration and no peer identity.
- Nothing in the tree sends this message (`git grep -w EFS_MSG_NODE_LEFT`).
- Evidence is a code reading, confirmed by review. It was not exercised
  against a server.

**Fix and gate:**
- Delete the handler and refuse the message ID explicitly. Membership
  changes go through Raft.
- Test: a synthetic `NODE_LEFT` gets a refusal and leaves membership
  unchanged.
- This is a narrow fix. It does not authenticate other requests (W133).

<a id="w133"></a>
## W133 — Client protocol declaration gate is fail-open

**Correctness; opened 2026-10-21 from the audit P1; OPEN, fix NOTRUN.**
- Only `INODE_GETCHUNKS`, `GET_SEGMENT` and `PUT_SEGMENT` require
  `CLIENT_HELLO` (`handler.c:186–190`).
- Every other request (`PUT_CHUNK`, namespace mutations, REPORT, …) is served
  on an undeclared connection.
- The version check is `>= EFS_PROTOCOL_MIN_VERSION` (`handler.c:196`,
  `src/common/protocol.c:697`), so newer versions are accepted too.
- `scripts/evidence/w125/w125_p3_compat.sh` case 2 expects an old client's writes to keep
  working, which contradicts the no-backward-compatibility rule.

**Fix and gate:**
- Require one exact supported declaration, defined as a connection-state and
  message matrix: client, peer (HELLO) and management connections have
  different valid operations, and the declaration messages themselves must be
  accepted.
- Cover TCP and RDMA, reconnects and forwarding connections.
- Test with synthetic unsupported and missing declarations.
- Turn `w125_p3_compat.sh` into a refusal test or delete it.
- A declaration is not authentication, and this item does not claim it.

<a id="w133-fix"></a>
**Implementation (October 22, branch `devel-k04`, not merged):**
- `EFS_PROTOCOL_VERSION` is 3, and `EFS_PROTOCOL_MIN_VERSION` is removed.
  Both sides require an exact match. A client also refuses a server that
  accepts it with another version.
- `efs_decl_gate_frame` (`src/common/protocol.c`) runs on every frame in
  `server_handle_conn` before dispatch, on TCP and RDMA alike. Before an
  accepted CLIENT_HELLO only HEARTBEAT is served. Any other request is
  refused with no reply, the connection is closed, and one rate-limited
  `handler: refused ...` line is logged.
- A mismatched declaration gets `{EFS_ERR_PROTO, 3}` and the connection is
  closed. This also applies on an already-declared connection.
- Every efsd connection opener declares first:
  - **efs-fuse:** the pool declares before the RDMA upgrade. Discovery
    (LIST_NODES) and the mount bootstrap (RAFT_STATUS) declare too.
  - **Daemon peer pool:** declares before the RDMA upgrade and before the
    HELLO/build-id join gate. Joins, Raft and forwards all use this pool.
  - **efs-mgmt:** every command uses `efs_connect_declared`. The status
    probe declares under its own 2 s bound.
  - **Tests:** the live and measure C programs, the raw-socket Python live
    tests and `scripts/evidence/w127/w127_incompatible_entry.sh` all declare.
- These openers are exempt:
  - Reachability probes in `node_cache.c` connect and close without
    sending anything.
  - `tests/perf/tcp_rdma/xprt_bench` and the self-hosted unit tests
    (`test_rdma_xprt`, `test_rdma_segmented`, `test_data`) are their own
    server, not efsd.
- `scripts/evidence/w125/w125_p3_compat.sh` now expects old clients to be refused and
  exits nonzero otherwise.
- **Gates:**
  - `tests/test_declaration_gate.c` PASS on efs3 (TCP frame path). It
    covers undeclared requests refused without a reply, HEARTBEAT, wrong,
    short and bad-magic declarations, an accepted declaration followed by
    a served request, and client-side refusal.
  - `tests/test_declaration_gate_handler.py` PASS. It checks the handler
    ordering and that every opener declares.
  - The RDMA frame path of the same test is NOTRUN on efs3 (no IB device).
  - `make test` on efs3 (Fedora 42, aarch64, TMPDIR on disk), every
    command run independently: 874 of 875 PASS. The one failure,
    `tests/test_reclaim` (`t_basic` put assertion), fails identically on
    devel `19555889f` on efs3, so this branch did not cause it.
  - Fake-server and handler-slice tests now answer or stub the declaration
    (`test_gc_status_expiry.py`, `test_expiry_cli.py`,
    `test_node_left_refused.py`).
  - The cluster refusal run (`w125_p3_compat.sh`) is NOTRUN.

<a id="w134"></a>
## W134 — Unregistered session identities bypass session fencing

**Correctness (fail-open); opened 2026-10-21 from the audit S1; OPEN, sequenced with W72.**
- `efs_session_accept_legacy` (`src/meta/session.c:443–453`) returns OK
  when the shard has no local session row.
- `efs_session_prepare_namespace` does the same (`session.c:463`).
- Callers include `meta_apply.c:1111`, `:1132`, `:7542`, `:7702`,
  `session.c:593` and `raft_host.c:6080`.
- `raft_host.c:11809`: "Legacy unregistered append identities remain
  compatible".
- W72 records that mount sessions do not yet cover every mutation, so this
  is a live fail-open path, not just replay support.

**Fix and gate:**
- Complete registration and establishment for every current mutation path
  (W72).
- Remove the bypass in the same change, never before.
- Test reconnects and delayed requests from a fenced session.
- Fresh formatting removes old records; it does not register current clients.

<a id="w135"></a>
## W135 — A plain `make test` stops at the docs gate before the code tests

**Test reporting; opened 2026-10-21 from the audit T1; FIXED on `devel-k25` (October 22), gate run on efs3 below.**
- `python3 docs/check-architecture.py` was a command in the middle of the
  `test` recipe (`Makefile:455` at `0bdf55256`).
- On `0bdf55256` it failed `regen-diff` (a status README edit without
  regeneration), so 162 of the 276 recipe commands never ran, including every
  `./tests/test_*` unit binary.
- With the docs regenerated in a private copy, `make test` passed on node9901
  (rc=0, 2 min 29 s).
- The current devel docs are regenerated (gate 5/5), but the structure still
  lets any docs lag stop a plain `make test` before the code tests.
- Scope correction (October 21): the node9901 verdict runner
  `scripts/make_test_summary.sh` (`0e9df00a8`) already runs every `make test`
  command independently and continues past failures. Code results are lost
  only when `make test` is run directly, as the audit did, so this is a
  reporting gap, not a hidden verdict.

**Fix and gate:**
- Split `test` into independent docs and code targets that both always run,
  or document `make_test_summary.sh` as the only qualifying runner.
- `test` reports a nonzero aggregate if either fails.
- Moving the line, or making it a prerequisite, does not help: a failing
  prerequisite also stops the recipe.

**Fix (October 22, `devel-k25`, alpha K25):**
- The docs gate is out of the `test` recipe. It stays `make docs-check`;
  the new `make check` runs `test` and `docs-check` each to completion and
  exits nonzero if either failed. The gate itself is unchanged.
- A second reason, found while fixing: the link check resolves into
  `results/`, which release trees and archived copies omit, so the gate
  failed every `make test` on a node tree (see the orcd-mini deploy and
  tiny-profile pages). The code gate no longer depends on `results/`.
- Regression check: `tests/test_make_test_recipe.py` (in `make test`)
  parses `make -n test` and fails if any command names the docs gate.
- `scripts/make_test_summary.sh` is unchanged: it runs the `test` recipe's
  commands, which are now the code tests only. Run `make docs-check` where
  the docs and `results/` exist (the Mac checkout).
- Gate: `make test` on efs3 and `make docs-check` on the Mac, recorded in
  the K25 report.

<a id="w136"></a>
## W136 — `test_pressure_cohort.py` broken since the packing removal

**Verification correctness; opened 2026-10-21 from the audit T3; FIXED on `devel-k25` (October 22).**
- The test was not wired into `make test`.
- Its source slice defined a stub `efs_client_pack_flush` that production
  stopped calling with the D37 packing removal (`5ded11179`).
- The generated C fails `-Werror=unused-function` (node9901, gcc 11.5.0),
  so this test supplies no pressure-cohort coverage.

**Fix and gate:** update the slice to the current production context, or
delete the test if the cohort path no longer exists. Then wire it into
`make test`. Do not suppress the warning.

**Fix (October 22, `devel-k25`, alpha K25):** the cohort path still exists
(`fuse_pressure_flush` → `efs_dcache_flush_pressure_ino` →
`dcache_flush_ino_pass`), so the slice was brought to the current
production context: the `efs_client_pack_flush` stub, its `pack_rc` knob
and the one case that drove it are gone; the remaining six cases (bounded
snapshot, exhaustive explicit pass, steal failure, lock budget, deadline,
no write-back error consumption) are unchanged. `-Werror` stays. The test
is now in `make test` (PASS on the Mac with clang; efs3 in the K25
report), so a stub that production stops calling fails the gate instead
of going unnoticed.

<a id="w137"></a>
## W137 — `test_live_ticket_retry.py` fakes a reply length the protocol no longer has

**Verification correctness; opened 2026-10-21 from the audit T3; OPEN.**
- The test is not wired into `make test`.
- Its fake server replies with 5 bytes, but `EFS_PUT_UPLOAD_REPLY_LEN` has
  been 13 since `c186a07cb`.
- The probe aborts on `type==EFS_MSG_PUT_TICKETED_REPLY&&bytes==EFS_PUT_UPLOAD_REPLY_LEN`
  (node9901).

**Fix and gate:** decide together with the staged PUT-ticket stack (audit
W1, W86). If it is kept, update the fake reply and wire the test. If it is
archived, delete the test with it.

<a id="w138"></a>
## W138 — `test_apply_ring.py` succeeds while its TSan check is NOTRUN on gcc 11

**Verification correctness; opened 2026-10-21 from the audit T5; FIXED on `devel-k25` (October 22).**
- On gcc 11.5.0 (node9901) the TSan build failed:
  `'atomic_thread_fence' is not supported with '-fsanitize=thread' [-Werror=tsan]`
  (`src/server/apply_ring.h:38`, `:61`).
- The test prints `SKIP` and passes (`tests/test_apply_ring.py:229–231`), so
  the race check and its negative control never run on the build node.

**Fix and gate:** fix the test, not the synchronization.
- The ring payload already uses atomics, and the fences carry the seqlock
  ordering.
- `-Wno-error=tsan` can enable a diagnostic run, but TSan does not model the
  fences, so a clean run is not proof.
- Keep the torn-record stress check and the negative control, record the
  sanitizer's limits, and report SKIP as NOTRUN.
- Any change to the memory ordering needs its own correctness review.

**Fix (October 22, `devel-k25`, alpha K25), test only, no change to
`apply_ring.h`:**
- The TSan half runs or the test fails with the reason; there is no SKIP
  path left. A build failure (including a missing `libtsan`) and a binary
  that does not run both exit nonzero with the compiler or runtime output.
- gcc's `'atomic_thread_fence' is not supported with '-fsanitize=thread'`
  is allowed with `-Wno-error=tsan` for the sanitizer build only, and only
  after the plain build reported it (clang does not); the fences stay.
- The limit is in the PASS line: TSan does not model the fences, so a
  clean run covers the atomic payload accesses, not the ordering; the
  torn-record stress check (4 M native writes, 3 readers, 0 torn) is the
  ordering gate. The TSan builds use 400 k writes. The plain-field negative
  control still runs and must be reported as a data race.
- Verified: Mac/clang PASS; efs3 gcc 15.0.1 aarch64 PASS after
  `libtsan` was installed there (the gcc build without the retry does
  fail `-Werror=tsan`, so the retry path is exercised). node9901 gcc 11:
  NOTRUN here, expected to take the same path.

<a id="w139"></a>
## W139 — Unit binaries and tests that are built or present but never run

**Verification liveness; opened 2026-10-21 from the audit T2–T4; FIXED on `devel-k25` (October 22).**
- `tests/test_rdma_segmented`, `tests/test_expiry` and
  `tests/test_rdma_xprt` were built by `all`, but no recipe ran them. All
  three PASS on node9901.
- Sixteen of the twenty Python tests not named in the Makefile PASS; W136
  and W137 cover the two stale ones. `test_rdma_memcheck.py` (needs valgrind
  headers) and `test_cluster_stop.py` (needs `~/git/cluster`) depend on the
  environment.
- `test-client-memory` is never invoked by `test`, so `test_fuse_workers.py`
  and `test_fuse_worker_options.py` do not run through the default test target. The latter exits 0 when fuse3
  is unavailable.

**Fix and gate:**
- Wire the platform-independent tests.
- Report environment-dependent tests as NOTRUN, never as a silent pass.
- Do this before deleting any code they could protect.
- The full list is in the [audit](../reviews/dead-code-review-20261021.md#t3--python-tests-not-wired-into-make-test--liveness--high--wire-fix-or-delete).

**Fix (October 22, `devel-k25`, alpha K25):**
- `make test` now runs `test_expiry`, `test_rdma_xprt` and every
  `test_rdma_segmented` mode (normal, interrupt, tcp-violation, deadline,
  burst, burst-asym, churn), and the seventeen Python tests that were not
  named in the Makefile: the sixteen the audit found passing (W136's
  `test_pressure_cohort.py` is wired by its own fix; W137's
  `test_live_ticket_retry.py` stays out until K13) plus `test_fuse_workers.py`,
  `test_fuse_worker_options.py`, `test_cluster_stop.py` and
  `test_rdma_memcheck.py`.
- Environment-dependent tests print one `NOTRUN: <reason>` line and exit 0
  instead of a bare SKIP or a silent pass: the RDMA binaries without a
  verbs device, the FUSE parser test without fuse3, the Memcheck test
  without valgrind or its header, the cluster-stop test without
  `~/git/cluster` (`EFS_CLUSTER_SCRIPTS`), and the two Linux-only tests
  elsewhere. `scripts/make_test_summary.sh` lists every passing command
  that printed a `NOTRUN` or `SKIP` token under a `NOTRUN` count in
  `summary.txt`, so a qualification summary shows what did not run.
- Regression check: `tests/test_make_test_recipe.py` fails if any
  `TEST_BINS` binary or any `tests/test_*.py` is absent from `make -n test`
  unless listed in the test with its reason (only W137 is).
- Gate: `make test` on efs3 (no RDMA device, no valgrind: those rows are
  NOTRUN by design) in the K25 report; the hardware modes themselves need a
  node with a verbs device (node9901), NOTRUN here.
- Wiring exposed one stale test. `test_query_node_warmup.py` passed on
  October 21, but its fake server still answered success with `{}` after
  the helper started requiring a page. Its fake now returns a complete
  page, and a new case requires a malformed success to be refused.

<a id="w140"></a>
## W140 — The proposal RPC accepts metadata tags this build cannot apply

**Correctness / safety; opened 2026-10-22 from the W127 gate; fix on
`devel-k02` (`8b8048a5b`), unit gates PASS on efs1; cluster gate NOTRUN.**
- `EFS_MSG_RAFT_MKFS` with a payload (`server_raft_host_submit`) refuses
  only reserved and retired tags (`EFS_MD_CMD_IS_RESERVED`). Any other byte
  is proposed and committed.
- Since W127, every replica refuses such an entry at apply and the group
  stops serving until it is reformatted. So one request from any connection
  can halt a metadata group.
- Shown by `scripts/evidence/w127/w127_incompatible_entry.sh` on node9901 (tag 200 to
  group 0, October 22).

**Fix (`8b8048a5b`, October 22):**
- `include/efs/meta_cmd.h` carries `EFS_MD_CMD_APPLIED`, the table of log
  commands this build applies, and `efs_md_cmd_applicable()`. It is the one
  source of truth: `host_apply_dispatch` checks it before any handler (the
  final `EFS_ERR_UNSUPPORTED` halt stays for anything a handler cannot
  decode), and `host_tag_refused()` refuses every other tag with
  `EFS_ERR_PROTO` at the top of `host_propose_impl`, the only function that
  appends to a Raft log. The submit RPC, the inode RPC handlers, background
  reclaim, the packer (`server_raft_host_pack_propose`) and forwarded
  commands all end there. One log line per second, with the count of
  refusals suppressed in between.
- `tests/test_submit_unknown_tag.py` (in `make test`): the dispatcher
  compares against exactly the table's 48 tags, every log append is behind
  the gate, the predicate over all 256 values, and the production gate in
  front of a real single-voter Raft log: tag 200 (and reserved, retired,
  RPC-only and CFG tags) answer PROTO with the log and applied count
  unchanged, the next CREATE commits at the next index, the log line is
  rate-limited. `tests/test_meta_cmd_namespace.py` checks the table names
  every `EFS_MD_CMD_*` but host-only CFG and no `EFS_MD_REQ_*`.

**Remaining gate:**
- Cluster: tag 200 to group 0 through the proposal RPC answers PROTO, the
  group's log and applied index do not move, and the group keeps serving.
  `scripts/evidence/w127/w127_incompatible_entry.sh` can no longer plant an incompatible
  entry through the RPC; the W127 B1-B4 gate needs another vehicle (a log
  entry written below the gate) before it is rerun.
- Who may submit at all is W133 (connection-state matrix); this item only
  closes the encoding hole.

<a id="w141"></a>
## W141 — `test_reclaim` "fail closed, recover, re-admit" fails under suite load

**Verification flake; opened 2026-10-22; FIXED on `devel-k25` (October 22), 20-run gate NOTRUN.**
- `t_fail_closed` waited at most 5 s (200 × 25 ms) for background journal
  recovery to clear `reclaim_fail_closed`.
- Under the full `make_test_summary.sh` run on node9901 it failed once in
  `dcclean-b4a` (October 21). Ten direct reruns in the same tree passed, and
  the other summary runs on the branch passed it.

**Fix and gate:** make the wait follow recovery progress (or a documented
larger bound), not a fixed 5 s; then 20 summary runs without a failure.

**Fix (October 22, `devel-k25`, alpha K25):** `wait_readmitted` in
`tests/test_reclaim.c` polls every 10 ms and follows the recovery
counters (`recovering`, `recovered` from `server_reclaim_status`): it
gives up only after 30 s without a change in them, or at a 300 s cap,
and prints the status when it does. A loaded host slows the export walk
without failing the test; a stalled recovery still fails with its
counters. Gate: 20 `make_test_summary.sh` runs on node9901 NOTRUN here.
- The test also put its storage roots under a fixed `/tmp`, ignoring
  `TMPDIR`. On efs3 `/tmp` is a tmpfs of about 1 GB, smaller than the
  physical guard's floor (max(5%, 1 GiB) + 256 MiB). So every PUT was
  refused (QUOTA) and the binary aborted in its first case, before the
  W141 case ran (devel fails the same way there). The roots now follow
  `TMPDIR`, which `make_test_summary.sh` sets to a disk path.
- efs3 result (October 22): the W141 case passed in 9 of 9 runs. The full
  binary passed 3 times, then the later "PUT racing acceptance" case got
  QUOTA as the 10 GB VM disk filled (its writer runs until stopped). That
  is a capacity limit of the VM, not this item; node9901 has the disk.

<a id="w142"></a>
## W142 — Dead leftovers after the dead-code cleanup

**Maintenance; opened 2026-10-22 from the cleanup (audit P2, R3); OPEN.**
- The store `del_if_sum` operation (`include/efs/store.h`, `store_mem.c`,
  `store_nvme.c`) has no caller since the GC_FRAGMENT handler was removed.
- The RDMA zero-copy region table (`efs_rdma_zc_region_add`, `g_zc`) only
  records regions: the lookup was removed with `zc_lkey`, and direct fill
  is disabled.

**Fix and gate:** delete `del_if_sum`; for the region table, delete it with
the disabled direct-fill path or restore a reader, decided together with
`efs_rdma_send_quiesce` (audit R3).

<a id="w127-w139-review"></a>
## Review of W127–W139 scope and priority — October 21

**All 13 items are worth tracking; they are not 13 demonstrated product bugs.**
Review of the items introduced by `e681ff97e`; documentation only, no fixes or
new runtime qualification. Existing OPEN/NOTRUN verdicts remain unchanged.

| Items | Assessment |
| --- | --- |
| W127–W130 | Confirmed unsafe apply behavior by code inspection. Preserve legitimate business refusals while fixing malformed-command and storage-error handling; cluster reproduction gates remain NOTRUN. |
| W131 | Defensive hardening with runtime reachability unproven, not a demonstrated running-cluster failure. |
| W132–W133 | Confirmed unsafe endpoint and protocol-enforcement gaps; declaration is not authentication. |
| W134 | Valid session-fencing gap, to be fixed together with registration of current mutation paths under W72. |
| W135 | Test-reporting improvement. Fail-fast is normal behavior; incomplete execution must not be presented as full qualification. Independent suite results should preserve an aggregate failure. |
| W136–W137 | Broken test fixtures, not evidence that the corresponding product behavior is wrong. Fix or remove with their associated functionality. |
| W138–W139 | Qualification gaps scoped to the audited environment/default suite. Absence from that suite does not mean a test cannot run manually or through a dedicated target. |

Keep the separate W numbers for traceability, but implement W127–W131 as one
coherent apply-hardening package with shared error classification and real
apply-boundary tests. W132 can proceed independently. W133 requires the
connection-state matrix; W134 requires the W72 integration, not an isolated
removal of its bypass.

Do not assign identical release-blocker status to all 13. Prioritize live
correctness/enforcement issues and trustworthy qualification of enabled paths.
Staged-feature tests may be removed when that feature is archived coherently;
this must not remove coverage of a still-exposed server endpoint. Qualification
must distinguish PASS, FAIL and NOTRUN, including environment-dependent checks.
Any release decision still needs the named acceptance results; this review does
not waive gates, close items, or authorize a release. No additional conceptual
review is needed before implementation against these requirements.

**Response (October 21).** Accepted. Two corrections on my side:
- W135 overstated its effect. `scripts/make_test_summary.sh`, the node9901
  verdict runner, continues past failures. Only a direct `make test` stops
  at the docs gate. W135 is renamed and its class narrowed to test
  reporting.
- The work-queue rows now show W131 as defensive hardening, and W127–W131
  as one apply-hardening package.

This review was a subsection of W139, which made it read as part of W139. It
is now its own section, with its text unchanged. No item is closed, and no
gate changes.

<a id="w143"></a>
## W143 — efs-fuse reads diagnostic environment switches on per-op paths

**Performance; opened and closed 2026-10-22 (both gates recorded); deployed in `46496416e`. Verified: `getenv` is gone from both clients' on-CPU profiles under the same load. `make test` 816/816 with one environmental failure (docs check without `results/`).**
Found by passively profiling orcd-mini on `08cc16af4` under two
`tiny_files.py` writers ([profile](../status/2026-10/orcd-mini-profile-08cc16af4-20261022.md)).
On the node9901 client, `getenv` was 2.9% self and 3.7% with children of
efs-fuse on-CPU time. `__strncmp_evex` and `__strlen_evex`, used by
`getenv`'s environment scan, added another 1.8% and 1.1%. On node9900 it
was 1.3% on 2026-10-21. `getenv` walks the whole process environment on
every call. These checks read diagnostic switches that never change after
start:
- `EFS_RPC_PROF` in `dir_lock_take`: every directory lock, and 64 times
  per `efs_client_lock_all_dirs` (once per stripe) on the eviction path;
- `EFS_RPC_PROF` in `lookup_memo_observe` (every lookup) and
  `efs_append_flush_report_run` (every flush);
- `EFS_OPID_TRACE_VERBOSE` and `EFS_OPID_TRACE` in `inode_rpc.c`: several
  per create, lease and append;
- `EFS_STAGE_DBG` per eviction pass.

**Fix.** Each of the 20 affected functions reads its switch once into a
function-local `static int` (`-1` until read), as `write.c` already does
for `EFS_REPORT_DBG`. The cache stays inside the function: source-slice
tests compile these functions alone, and an earlier version that used a
shared header helper and file-scope caches broke 14 of them. Unchanged:
startup-only reads, error-path `EFS_RDMA_FIRST` logging and
`EFS_FAULTS`-only checks. Behaviour is unchanged, because no test or tool
sets these variables at runtime.

**Gates.**
- `make test` on node9901 (`scripts/make_test_summary.sh`). Many tests
  compile slices of the changed files.
- A client on-CPU profile under the same tiny-file load shows `getenv`
  below 0.1%.

The client is not the throughput limit here: both mounts used only
0.16–0.18 cores. The gain is efs-fuse CPU, not create rate.

<a id="w144"></a>
## W144 — LOOKUP/GETATTR on a group follower takes `h->mu` for the leader hint

**Performance; opened and closed 2026-10-22 (both gates recorded); deployed in `784bcc6ee`. Verified with split leadership (n3 led group 0, n2 led group 2): `host_namespace_leader_hint` no longer appears in the leaders' lock waits. `make test` 816/816 with one environmental failure.**
Found in the orcd-mini profile on `46496416e`
([profile, p2](../status/2026-10/orcd-mini-profile-08cc16af4-20261022.md)). There,
leadership was split: n2 led group 0 and n1 led group 2. On n1,
`host_namespace_leader_hint` ← `host_read_leader_hint` ←
`server_raft_host_lookup` was the largest lock-wait site: 22.1% of n1's
lock-wait switches, ahead of proposals.

The function routes LOOKUP, GETATTR and namespace mutations to a dual-group
leader. When this node is not the group's leader, it took `h->mu` to read
both groups' committed voters. The 2026-10-18 profile saw nothing, because
then one node led both groups and the leader returns before locking.

**Fix.** Read the voters with `host_route_voters`, the lock-free published
view also used by `host_leader_cover_pick`: the raft voters for a hosted
group, else the slot's atomically stored set. A group without a local slot
still yields no hint, as before. The hint can be one pump cycle old, which
was already true, and the recipient rechecks authority.
`tests/test_namespace_leader_route.py` gets the matching stub; all its
assertions are unchanged and PASS. `test_host_cover_route` and
`test_query_target_route` PASS.

**Gates.**
- `make test` on node9901.
- After deploy, with split leadership, `host_namespace_leader_hint` is gone
  from the leader-node lock waits. One node leading both groups does not
  exercise the path.

<a id="w145"></a>
## W145 — A follower commits its own unproven log tail after an InstallSnapshot

**Raft safety; opened 2026-10-22. Root cause fixed and deployed (`76614e8e8`); orcd-mini n2 repaired 16:20Z with `efs-mgmt raft-resync`. The four remaining parts are fixed or answered on branch `devel-k01` (no client was acknowledged for 30,929,219@62); orcd-mini deploy gate NOTRUN.** Seen on orcd-mini (`784bcc6ee`, two
`tiny_files.py` writers, ~16 M files) after a 3 s `perf --call-graph dwarf`
capture stalled the group-2 leader n2 at 12:54:41–44Z
([profile, p4](../status/2026-10/orcd-mini-profile-08cc16af4-20261022.md)).

**What happened.** The sequence is reconstructed from the three nodes'
`raft.log` files: a read-only record scan of each group's ENTRY, TRUNC,
HARD, SNAP and CFG records.
1. n2, as term-62 leader, appended entries 30,929,219–30,929,230 in term 62.
   They reached neither n1 nor n3.
2. n1 and n3 ended term 62 at 30,929,218. n1 won term 63 and wrote its
   no-op at 30,929,219 in term 63; n3 holds the same.
3. n2 stepped down to term 63. n1 then sent it an InstallSnapshot of n1's
   12:41 snapshot (index 30,676,477; n2 logged `CFG` and
   `SNAP last=30676477/54`).
4. n2 had already applied past that index, so it took the
   "already applied" branch, `snap_installed(…, take_cfg=0)`. That branch
   ends with `commit_index = min(leader_commit, last_i)`, where `last_i` is
   the **follower's own** log tail. n2's tail still held its unreplicated
   term-62 entries. n2 committed and applied 30,929,219@62 at 12:54:49Z,
   three seconds after n1 and n3 had committed 30,929,219@63.
5. The leader walked n2's tail back one truncation per round trip
   (`TRUNC from=30929230` … `30929220`). At 30,929,219 the conflict sat
   at n2's commit index. `on_ae_req` returns `EFS_ERR_PROTO` with no reply
   there, and the pump discards that result, so the walk-back stopped.

   From then on n1 resent the same window every heartbeat. With W145's
   diagnostics deployed, n2 showed `proto_drops` rising by about 20/s
   (`AE conflict at index=30929219 <= commit=30929219 … refused without
   reply`), and n1 showed `next=30929220`, `match=0` and
   `reject_hint=30929219` for peer 1.

**Consequences.**
- n2's group-2 state machine applied an entry the cluster never committed.
- Reads routed to n2 wait (`read-sleep`/`apply-sleep` at 400 ms).
- Open check: the entry (command tag 1) was proposed at n2. If n2's waiting
  proposer saw it applied with a matching term, a client may have been told
  that an operation succeeded which the cluster never committed.

**Fix (source).**
- `snap_installed` may advance `commit_index` only to
  `min(leader_commit, incl)`. The snapshot proves its own last index and
  nothing after it, and a matching AppendEntries proves the tail.
- `tests/test_raft.c` `test_snapshot_commit_stops_at_snapshot` replays
  n2's case. It FAILs on the old code: the stale tail commits and applies,
  and the leader's replacement cannot land. It PASSes with the fix.

**Diagnostics added** (`22a2207cd`, plus election and step-down lines):
- `raft-status` shows each group's last log index and term, snapshot index,
  rejects sent and protocol drops. On the leader it shows each peer's
  next/match index, in-flight batch and age, ACK age, batches
  sent/refused/blocked/failed, and rejects with their hint.
- Follower refusals log every 10 s; silent `PROTO` refusals always log;
  oversize inbox frames are counted.
- Elections, votes, step-downs (with the commit quorum and match table)
  and any commit by a non-leader are logged.
- `scripts/evidence/w145/w145_deposed_leader.sh` reproduces deposition on a private
  cluster; its SIGSTOP and perf modes passed without reproducing.

**Deployed** `76614e8e8` on orcd-mini (2026-10-22 14:22Z):
- `make test` 816/816 with one environmental failure; POSIX smoke 216/216;
  3/3 identical versions.
- The first swap left n3 on the old build: `stop.sh` did not stop it, and
  `start.sh` then refused n2. The cluster was down about 14:20–14:22Z until
  a second clean stop and start. The swap script now refuses to switch
  until every efsd has exited.
- Startup elections moved group 2 from term 149 to 291. The cause is not
  yet examined.
- As expected, n2 is still wedged: its committed 30,929,219@62 is on disk,
  and `proto_drops` keeps rising. The fix prevents new cases; it does not
  repair n2.

**n2 repair (2026-10-22, with the user's go-ahead).**
- No existing path could make a leader send n2 a snapshot, so
  `613bb2c78` added the operator-only `efs-mgmt raft-resync`.
- The first attempts exposed two more bugs:
  - [W146](#w146): images over 4 GiB could not be imported;
  - [W147](#w147): a transfer restarted on every send while the leader
    committed.

  Both were fixed (`e75391268`, `a569de971`).
- On `a569de971`, `raft-resync 10.1.99.1:17433 2` (16:15:59Z) led n3 to send
  its 5.2 GB image. n2 imported it as a full diff (3,769,881 keys) and
  installed it at index 33,953,093 (16:20:33Z), replacing its stray
  30,929,219@62.
- Afterwards all three nodes were at group-2 commit and applied 33,967,666,
  the request had cleared, n2 logged no `read-sleep`/`apply-sleep`, and
  POSIX smoke was 216/216.
- Each deploy restart took about 3 minutes, because n2's shutdown waited for
  a handler stuck in a group-2 read and `stop.sh` gave up on the remaining
  daemon. The guarded swap script retried.

**Remaining.**
1. Find why the new leader sent a 4.7 GB snapshot to a follower that was
   only a few entries behind, instead of walking its tail back.
   - Likely cause: any rejection with `match_index` 0 (for example a
     stale-term reply) resets the leader's `next_index` to 1, below its
     log floor.
2. Check whether a client was acknowledged for index 30,929,219@62.
3. Every restart today ran hundreds of elections: group 2 went from term
   511 to 721 to 923 to 1121.
4. A daemon blocked in a group read delays its shutdown past `stop.sh`'s
   wait. `stop.sh` then leaves the remaining daemons running.

**K1 follow-up (branch `devel-k01`,
[status note](../status/2026-10/k01-w145-remaining-20261022.md)).**
1. Snapshot to a near follower: fixed in `48d14a37d`. The new leader's
   first commit/read probe went out with `prev_index` 0; its success reply
   (match 0) set `next_index` to 1, below the log floor. A success now never
   lowers `next_index`, and a prev-term conflict hints below the whole
   uncommitted run of the conflicting term. Unit tests FAIL on the old code
   and PASS with the fix.
2. Acknowledged write: **not acknowledged.** All 26 n2 waits on
   30,929,219–30,929,230 ended at the 400 ms deadline with
   `applied=30929217/30929218` (12:54:45.943–46.986Z), so their handlers
   returned BUSY. n2 applied the stray 30,929,219@62 at 12:54:49Z, over two
   seconds later. A verdict needs `applied >= idx` inside one bounded wait
   and a matching term; no caller re-waits on the same (index, term). The
   clients logged only successful retries. n2's raft.log no longer holds
   the record (replaced by the 16:20Z resync); the efsd and fuse logs still
   cover the window.
3. Restart election storms: fixed in `dd876e069` with pre-vote. A node
   campaigned alone from the moment its groups started until its peers
   listened (n3: term 923 -> 1120 in 33 s, then deposed the leader). The
   vote/election/step-down lines are rate limited per group. Unit tests
   FAIL on the old code and PASS; on a private efs1 cluster a staggered
   restart moved terms 1 -> 20/18 before and 1 -> 2 after.
4. Blocked handler at stop: fixed in `781df5750`. A pooled RDMA client
   kept one handler serving retried group reads (no quorum while peers
   stopped); TCP `SHUT_RD` does not reach the RDMA channel. Handlers now
   close before the next request once a stop begins, and the drain is
   bounded at 40 s (refuse, log, exit rc 3 without teardown). Unit test
   PASS; the RDMA case was not reproduced on a cluster.

**Gates.**
- `make test` PASS (done).
- orcd-mini deploy, with n2 back in sync after its repair (done, 16:20Z).
- A private reproduction of deposed leader + snapshot under load, with the
  deposed leader catching up and no stale commit.

<a id="w146"></a>
## W146 — A snapshot image over 4 GiB can never be installed

**Correctness/liveness; opened and closed 2026-10-22.** Deployed in `e75391268`. Gate PASS: n2 installed the 5.2 GB group-2 image on orcd-mini (16:20Z; import diff of 3,769,881 keys).
Found while repairing W145 on orcd-mini. The group-2 snapshot image is 5.2 GB
(group 0's is 5.4 GB). A follower installing it reads both the incoming and
its local image whole through `read_whole`, which refused any file over
`0xffffffff` bytes with `EFS_ERR_NOMEM`. Every install failed after the
transfer (`raft-snap: import diff group=2 rc=-2 n=0`), and the leader
re-exported and re-sent the 5.2 GB image about every 45 s. Any follower
that falls below a leader's log floor at this scale could never catch up.

**Fix.** `read_whole`, `parse_image` and `efs_kv_group_import_prepare` use
64-bit image lengths and offsets. The image format is unchanged: a 32-bit
entry count and 32-bit key and value lengths. The import still holds both
images in memory, about 10 GB for group 2 on orcd-mini.
`test_kv_lsm`, `test_kv_snapshot_tail`, `test_raft_store` and `test_raft`
PASS. `make test` 816/816 with one environmental failure. A unit test with
an image over 4 GiB is too heavy for the suite; the gate is a live install.

**Gate.** An InstallSnapshot of an image over 4 GiB completes on orcd-mini
(the W145 n2 repair).

<a id="w147"></a>
## W147 — A snapshot transfer restarts on every send while the leader commits

**Liveness; opened and closed 2026-10-22.** Deployed in `a569de971`. Gate PASS: n2's group-2 transfer completed on orcd-mini while the group committed, with no re-export. Found while
repairing W145 on orcd-mini.
- The group-2 leader's stored snapshot point (30,676,475) had no file. Its
  `snap-2-*.kvx` had been rotated away; a restart keeps only the index.
- In that case `send_snap` re-exported at the **current** applied index on
  every call. The group kept committing, so each export got a new index, the
  peer's transfer offset reset to 0, and a new 5.2 GB image was exported
  about every 45 s.
- n2's partial file stalled at 46 MB. Any follower needing a snapshot at
  this scale would see the same, as long as the group commits during a
  transfer.

**Fix.** When the stored snapshot point has no file and a newer image is
already open whose index is still in the log, `send_snap` keeps sending that
image. It re-exports only when no usable image is open.

While a W145 resync is requested, the follower's "prev beyond log" rejection
also carries `match_index` 0. Its untrusted tail must not pull the leader
out of the transfer and back into the conflicting AppendEntries.

`tests/test_raft.c` `test_snap_transfer_survives_commits`: a restarted leader
whose snapshot file is gone transfers a multi-chunk image while committing
between chunks.
- On the old code: FAIL (the transfer never completes; one export per send).
- With the fix: PASS (the transfer completes with at most two exports).

**Gate.** n2's group-2 InstallSnapshot completes on orcd-mini (the W145
repair, together with W146).

<a id="w150"></a>
## W150 — No test for the abandon scan's work-budget stop and resume

**Test coverage; opened 2026-10-22 from the [packing validate-once review](../status/2026-10/review-pack-validate-once-20261022.md); FIXED on `devel-k25` (October 22).**
- `efs_pack_abandon_scan` (`src/meta/pack_mapping.c`) is bounded by
  `efs_kv_lsm_scan_work`, which counts tombstones. A stop by that budget
  resumes after the work cursor, not the callback's last live key.
- `tests/test_pack_validate_once.c` drove only callback stops on the memory
  store, so the work-cursor path, a tombstone-only window and the term
  restart had no test.

**Fix (test only, no change to the scan).** `abandon_sweep_work_bound` runs
on an LSM store with 48 objects of four owner/state kinds, interleaved with
0–16 flushed-then-deleted generations each, before the first object and
after the last. Each bounded call checks that the budget counts tombstones
and that the cursor strictly advances or wraps. The test also covers:
- one pass finds every actionable object exactly once; the first window
  holds tombstones only, and the budget stops most windows;
- wraparound: the next pass finds the same set again;
- mutation mid-pass: an object ahead is cancelled and a new one admitted,
  and the pass reports exactly the current set;
- term change: continuing the old cursor misses this node's earlier
  admissions, and the packer's restart finds them all in one pass;
- budget edges: a budget equal to the measured key count wraps in one call;
  one key short stops just before an actionable last key, and the next
  window reports it and wraps.

**Check that it catches defects (efs3, then reverted).** A scan that drops
the work cursor fails the new case at the cursor-advance check. That
mutation passes the old memory-store cases. An inclusive resume fails
both. Gate: `make test` on efs3, in the K25 report.

**Raw evidence note (2026-10-23):** the bulk data in `gc-buffered-3ohdte4d` (copied stores, generated payloads and build trees) was deleted. Text logs, results and profiler captures remain under `/data1/efs/evidence/`, each with a `PRUNED.txt` listing what was removed. Reproduce the bulk with the method on this page.

<a id="w165"></a>
## W165 — Serve-path decode of a damaged stored row does not fail closed

**Current: FIXED, intel1 TCP loopback, on `agent/devel-task-f` (not merged).**
Ten strict combined serve/apply fault runs pass; both eight-job gates at
`525cf3816` have 509 commands, 0 FAIL and 14 unchanged NOTRUNs (803/771 s).
Node9901 TCP/RDMA and multi-host gates remain NOTRUN. Original failures and
synthetic stores are retained on intel1; private cleanup was blocked by approval review.
[Implementation, preserved failures and acceptance](../status/2026-10/w165-serve-path-damaged-row-20261026.md).


**Correctness; opened 2026-10-25 from the W130 one-replica gate (tests/test_w130_dir_fault.py on `agent/devel-taskb`).**
- The W127/W130 fail-closed halt covers only the raft *apply* path. When a
  replica's stored directory row is damaged and a *serve*-path read meets it
  first — a create into the splitting directory whose lane's leader holds
  the damage — client opens fail EIO persistently and no halt fires, so the
  replica neither serves nor steps aside.
- Reproduced on xorinox loopback in gate runs 11/13/14/21 (kept forensics
  under the test work dirs there); the deterministic apply-path case halts
  and recovers as designed. Worse under load: in the full-gate run
  (case-444) a create racing the halt never answered and the FUSE worker
  pool pinned every later op in D-state until the 900 s command timeout —
  the serve path must answer (an error), never hold the request forever.
- Fix direction: route decode failures on the serve path (lane pick and
  pre-propose row reads) through the same halt, or make the client
  re-resolve and ride out the halted leader; decide which.
- Gate: extend the W130 test to arm the fault between the split's commit
  and the next DIR apply so the serve path meets it first.

<a id="w166"></a>
## W166 — close(2) EIO under member stalls and apply pressure

**Correctness / availability; opened 2026-10-25 from the K22 loopback gates on `agent/devel-taskb`.**

Oct27 Task J: the compressed-KV L0-pressure subcase is fixed on
`agent/devel-task-j` (4c4446e02, integrated through49e5ffd71/0f72c1665):
publication, admission and leader pressure share the same predicate. Strict
K22 repetitions report zero client errors; three full gates and a separate
post-refit gate have zero failures, with14 NOTRUN host/self-test markers each.
No deadline was relaxed. This does not close the stalled-follower fault-
window errors or supply production-scale/RDMA evidence; W166 remains OPEN
for that residual scope. [Task J evidence](../status/2026-10/gate-budgets-refit-20261026.md).

- A stalled follower (SIGSTOP; log present, sockets open) makes client
  closes fail EIO at the 30 s flush deadline during the first ~2.5 min of
  the stall — before fencing settles — reproduced with the production 512
  MiB snapshot window (snap-prodwin.log on xorinox: t=71/77/112/152 s).
  The B6 member-fault contract allows explicit failure, but a *stalled*
  member is not fenced yet when the errors start.
- The same close-EIO signature appears throughout a pressured leader's
  fill when the KV budget is compressed to test scale (apply churn; K22
  leader-admission gate, t=41..228 s every ~30 s, all writers in
  lockstep). At production budgets the window is the multi-host drivers'
  subject.
- Fix direction: decide between faster fencing of a stalled member, a
  flush deadline that rides out member-change windows, or earlier
  admission shielding of closes; the 30 s deadline is fail-fast by design
  and the question is which side owns the stall.
- Gate: the K22 tests print these as findings with timestamps; a dedicated
  reproducer is `tests/test_k22_snapshot_import.py` at
  `K22_SNAP_BYTES=0 K22_STOP_DEADLINE=240` (drive-phase failure message
  lists the write errors).

### Task G decision and implementation — October 26–27

**DECIDED; responsive-pressure paths qualified on `agent/devel-task-g`, not a
global closure of the original SIGSTOP/production-window acceptance.**
User: “yes, implement option B in your branch, keep the 30 second deadline,
fix both failure paths and finish the qualification on xorinox.”

On original devel `394f2b791`, the lagging member was already a follower when
PUT consumed 30 s; a separate REPORT path exhausted 8+8 s. The implementation
(`878c00e96`, `a72adf70a`) forwards complete ticket/session authority, keeps
forwarding one hop, and removes premature REPORT refusal on full L0 while
bounded memory remains. All existing admission, session, quota and protection
checks remain; no deadline extension or behavior selector.

Final tested source `4bcd52ca0`: both base-failing regressions pass, 300 s
pressure has zero syscall errors, K22 5/5, and all 46,014 acknowledged payloads
are exact through fresh clients after orderly process restarts. Full gate:
510 commands, **1 FAIL** (shared-chunk pressure also failing on untouched base),
13 NOTRUN; no unconditional suite PASS or K38/K40 closure. Harness setup and
long-TMPDIR cleanup failures were fixed without weakening their assertions.

[Evidence, exact commands and retention](../status/2026-10/w166-close-eio-flush-deadline-20261026.md)
record every original failure, the declared quota change, both full-gate
failures and checked/pruned private fixtures. Original full-process SIGSTOP /
production-window acceptance plus live RDMA/multi-host gates remain NOTRUN.


<a id="w170"></a>

## W170 — publish remote benchmark writes through the supported client

Task U found `efs-bench --store` refused and `--meta --size` lacking normal
client lifecycle/checked publication. The tool cannot serve as a valid remote
write baseline. Task AA owns the correction: normal session and ticketed
write/REPORT, removal of raw synthetic modes, cold FUSE byte/EOF/count regression
in `make test-long`, full gate and matched direct-client comparison. This is a
developer measurement defect; it does not itself close K32/D4 or alpha gates.

Status: **FIXED (scoped) on `agent/devel-task-aa`, not merged**, tested
`fe785536e`, budget `5a971fb14`. Normal published client data and metadata writes,
strict completion, fresh FUSE byte/EOF/count regression and timed-worker readiness
are qualified on intel2. Full gate 529/0 FAIL/10 NOTRUN; twelve matched GiB rows
read exact. Four of six timing pairs agree within 10%; uniform performance
calibration is not established. Earlier non-quiet timing observations remain
qualified. [Evidence, failures, method and cleanup](../status/2026-10/w170-efs-bench-20261028.md).

## W172 — Aborted metadata retirements undercount retained rows

Class: correctness / process-state ownership. Scoped fix on `devel-split`,
not merged. DEGRADED_CLEAR and GC_ACK lower shared hints before the LSM
scope commits; final commit IO retains rows with zero hints. The host now
invalidates both counters after abort/failure and rejects an in-flight derive.
Gate: real-operation failure, concurrent row/hint visibility and stale-derive
cancellation, normalized refusal versus abort, KV/metadata regression suites.
Live cluster scheduling remains NOTRUN; next action is review and release
qualification, not a claim of global acceptance. See
[W172 evidence](../status/2026-11/apply-abort-ownership-20261112.md).

## W173 — Client write path: five cleanups without a change of behaviour

Class: maintainability. From Mike's inventory review of Dec 24, 2026 (notes outside this repository); recorded for
1.2, nothing built, no system call affected. Lines are of `src/client/write.c` unless said.

1. Two REPORT call sites fill a record by hand and `report_fill_owned()` then overwrites it: about 20 lines without effect.
2. The cached-bytes label of `struct dcache_ent` (`have_base`, `lazy`, `body_gen`, `body_base`, `base_gen`) is set by hand in five
   blocks (`dcache_patch_full`, `dcache_apply_init` twice, `dcache_merge_owned`, `dcache_install_image`); one setter.
3. `data`, `len` and `have_base` are dropped in three places; one function that lets go of the body.
4. Sixteen `object_*` fields and `stored_end` are written in one block in `dcache_put_now_budgeted`; a nested struct makes it one assignment.
5. The REPORT record is built by repeated code; one builder.

The wrong figure found by the same review is [K551](../status/k/K551.md). Gate when built: every `tests/*.py` that slices a touched
function, the sanitizer entries by name, `make -i test` against the base.
