# fsync(): what DATA_COMMIT costs and what concurrent calls already share

**Purpose.** Alpha 1.1 write optimizations, candidate priority 2 of
[the performance page](../archive/current-design-performance.md) ("improve use of existing durability
batching; remove proven duplicate work"); context in
[the consolidation page](../alpha-1.1-consolidation.md). Investigation only, no product change.

**Verdict.** PASS for the measurement. No optimization is qualified (NOTRUN). Decisions:
(i) join an in-flight COMMIT: **no-go**. (ii) server group commit: **no-go, it exists**.
(iii) skip a COMMIT already answered by an earlier one: **no-go** (decided Dec 8 by the "fable
questions" session, to which the user delegated this decision; reasons under (iii)).

## Short answers

- One DATA_COMMIT step costs 630 us p50, 816 us mean, 1.38 ms p95 (one thread, 4 KiB). It is 25%
  of the `fsync()` time. Flush is 58% and REPORT 16%.
- On a member it is one barrier: `syncfs()` (p50 247 us) then `fdatasync()` of the durability
  record (p50 228 us). The device alone takes 258 us per 4 KiB `pwrite()` + `fdatasync()`. Wire
  adds about 33 us, the client about 70 us (snapshot, one thread per member, join).
- The client sends one COMMIT per member per `fsync()` call, never one per stripe (3.00 per call,
  also with 8,192 stripes). It never shares a COMMIT between callers.
- The member already shares: one syncer per root. A COMMIT that arrives during a running barrier
  waits for that one, or for the next if fragments were acknowledged since it began
  (`put_sync_commit_ask()`, `put_sync_thread()`).
- `history_covers()` answered nothing (0 of all calls). That is by design: the reply's history
  lists earlier incarnations only, and the client reads it only when the verifier differs.
- On ONE file, calls never overlap in efs-fuse (0 of 1,200), so there is nothing to coalesce.
  Waiting happens before the handler: 9.6 ms p50 from syscall entry to handler entry.
- During a streaming write 99.4% of a member's `fdatasync()` calls are the Raft log and the
  KV WAL. The fragment write path makes none.

## Fixture

- Source: `alpha-1.1` at `7dc5270e1`, built from `git archive` (build id "unknown").
- sha256, unprobed: efsd `9bd91a595a26281c87298ac52a0f77ce0f91f182cbb9f5c16efc4cc13e4bddcf`,
  efs-fuse `52a443e727006a07be66dff65b4badbb1763dbb6373c0b9237227c0ad9bbb496`. Probed: efsd
  `6800502605dc8facbb43f85b97a9e8e8550ad91c19100d0b404c97bd80b90737`, efs-fuse
  `f3867c852d0bc251ce09afa58e99d25aa16d9bb745d5b3c3a455e493b28b1490`.
- Hosts fcstor012 and fcstor013 (24 CPUs, kernel 5.14.0-687.39.1.el9_8), libfuse 3.18.3, RDMA on
  mlx5_0, 2+1, three members, 7 roots each, quota 100 GiB each. Member 1 and the client on
  fcstor012 (drives 01-07); members 2 and 3 on fcstor013 (drives 01-07 and 08-14). Each root is a
  directory on its own XFS NVMe drive (KCD6XLUL7T68, 7 TB, write-back cache).
- Metadata leaders in the runs below: group 0 on member 1, group 2 on member 2.
- Workload: buffered `pwrite()` + `fsync()`, sequential offsets in a preallocated 4 MiB region per
  thread (overwrite, no size change). `strace -f --seccomp-bpf -ttt -T -e trace=fsync`.
- Device floor (same drive model, host idle), p50/p95/p99: 4 KiB `pwrite()` + `fdatasync()`
  258/261/262 us; 64 KiB 251/254/262 us; 64 KiB + `syncfs()` on an overwrite 30/247/253 us.

**Two runs.** Run 1 (08:33, host otherwise idle) measured the split. Run 2 (08:41-08:43, fresh
stores, finer probe) is the source of every table below unless it says run 1. During run 2 another
session's three-member loopback cluster (K269) shared fcstor012, on other drives; load reached 9.7.
Rows a, b, c8 and d8 agree between the runs within 7%; c32 does not (p50 10.4 ms in run 1, 12.7 ms
in run 2).

## Census

Rows: a = 1 thread 4 KiB; b = 1 thread 16 KiB; c8, c32 = 8 or 32 threads, own file each, 4 KiB;
d8 = 8 threads, one file, 4 KiB. All calls returned 0. Every call joined to its handler line by
caller thread and time. Times in us.

| Row | calls | strace p50 / p95 / p99 | flush mean | REPORT mean | COMMIT mean | COMMIT share | run 1 strace p50 / p95 / p99 | run 1 share |
| --- | ---: | --- | ---: | ---: | ---: | ---: | --- | ---: |
| a | 1,000 | 2921 / 5456 / 6228 | 1868 | 531 | 816 | 25.1% | 3001 / 5427 / 6104 | 25.7% |
| b | 1,000 | 2917 / 5378 / 6684 | 1889 | 536 | 812 | 24.9% | 2951 / 5417 / 6586 | 25.1% |
| c8 | 1,200 | 5577 / 10672 / 13787 | 3603 | 1553 | 1027 | 16.5% | 5426 / 10335 / 14085 | 18.7% |
| c32 | 1,280 | 12703 / 21991 / 61888 | 8874 | 2378 | 2140 | 15.8% | 10383 / 20614 / 24747 | 21.5% |
| d8 | 1,200 | 11927 / 32779 / 39397 | 1600 | 406 | 615 | 4.1% | 11624 / 30797 / 38060 | 4.4% |

COMMIT shares are of `strace` time. d8's remaining 83% is spent before `efs_fuse_fsync_ino()`.
It is most likely the kernel: Linux `fuse_fsync()` holds the inode lock across the request (kernel
source as known, not re-read for this kernel or traced). On the efs-fuse side `ll_fsync()` and
`ll_fsync_run()` take only global gates, and the same gates cost 30 us p50 in c32.

Per member (min-max of the three members' percentiles):

| Row | round trip p50 / p95 | time in root syncs p50 / p95 | round trip minus server p50 | roots waited per COMMIT (mean) |
| --- | --- | --- | --- | ---: |
| a | 538-542 / 1008-1296 | 501-508 / 976-1259 | 33-35 | 1.00 |
| b | 537-549 / 1042-1312 | 500-510 / 1008-1274 | 35-36 | 1.00 |
| c8 | 523-544 / 1317-1592 | 480-508 / 1262-1549 | 38-40 | 1.60-1.73 |
| c32 | 556-652 / 2319-2452 | 506-585 / 2211-2354 | 45-50 | 2.21-2.27 |
| d8 | 543-556 / 1138-1248 | 505-517 / 1092-1210 | 35-37 | 1.32-1.39 |

A COMMIT has no body, so the member syncs **every** root with unsynced fragments, not only the
caller's. A single stripe puts one fragment on one root per member; at 32 files each COMMIT waits
for 2.2 roots. The server p95 of about 1 ms with a single caller is not attributed.

Per `pwrite()` + `fsync()` pair in row a, each member did about 3.07 Raft log and 3.07 KV WAL
`fdatasync()` calls besides the one `syncfs()` and one record `fdatasync()` of DATA_COMMIT.

## Sharing today

Per member, run 2:

| Row | COMMIT messages | barriers | COMMITs per barrier | COMMITs per data sync call (`syncfs` + record) | root-waits per barrier | root-waits on a barrier already asked or running | COMMITs that found nothing to sync |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c8 | 1,200 | 951-999 | 1.20-1.26 | 0.60-0.63 | 2.02-2.11 | 50-53% | 1,076 of 3,600 |
| c32 | 1,280 | 984-1,054 | 1.21-1.30 | 0.61-0.65 | 2.75-2.88 | 64-65% | 538 of 3,840 |
| d8 | 833 | 1,103-1,162 | 0.72-0.76 | 0.36-0.38 | 1.00 | 0% | 0 of 2,499 |

Over every sync call of the member, metadata included, c8 receives about 0.23 COMMITs per call.

Answered from another caller's proof:

- c8 and c32: none on the client. Every call sent its three COMMITs. 30% and 14% of them returned
  at once (p50 0 us in the member) because an earlier barrier had covered everything.
- d8: 367 of 1,200 calls sent no COMMIT at all. Another thread's `fsync()` had already published
  and proven their bytes; the other 833 calls proved 1.44 stripes each. This sharing exists today.

Of the messages sent, an earlier successful COMMIT to the same member had been **sent after every
PUT acknowledgement the caller needed** in 1,514 of 3,600 (c8) and 2,780 of 3,840 (c32). The
client knew those fragments durable and asked again.

## Streaming write: who calls fdatasync()

`dd bs=1M count=1024 conv=fsync` (1 GiB, one final `fsync()` of 267 ms: flush 178, REPORT 86,
COMMIT 3.0), run 2, window 2.16 s, per member:

| Call site | member 1 | member 2 | member 3 |
| --- | ---: | ---: | ---: |
| `fdatasync` `log_sync_prefix_locked` (raft_log.c) | 2,404 | 2,497 | 2,489 |
| `fdatasync` `kv_wal_fsync_to_locked` (kv_wal.c) | 2,155 | 2,032 | 1,874 |
| `fdatasync` `put_sync_record_put` (store.c) | 25 | 26 | 26 |
| `syncfs` `put_sync_barrier_locked` (store.c) | 25 | 26 | 26 |
| `fsync` KV table flush (segment, manifest, checkpoint, directory, WAL reset) | 102 | 102 | 102 |
| fragment write path | 0 | 0 | 0 |

So 99.4% of the `fdatasync()` calls are metadata on each member. The 4,389-4,584 per GiB here are of the same
order as the 24,590-45,196 per 10 GiB in
[the ORCD profile](../../../results/stage3/orcd-read-write-profile-20261207.md); that cluster was
not traced by call site.

## Options

Gains are simulated from each COMMIT's logged send and reply time. They ignore second-order
effects (fewer messages also force fewer barriers). Share of all `fsync()` handler time:

| Row | skip answered ones (iii) | plus join in-flight ones (i + iii) |
| --- | --- | --- |
| a, b, d8, stream | 0% | 0% |
| c8 | 2.6% (160 us per call), 42% of messages not sent | 3.5% (219 us), 73% |
| c32 | 6.1% (823 us per call), 72% of messages not sent | 7.1% (956 us), 94% |

These come from run 2 only (disturbed host). Run 1, on the quiet host, measured the COMMIT time of
the calls whose every COMMIT was already answered: 2.8% of handler time at c8 and 8.7% at c32,
the same order.

The proof every option must keep: an acknowledged `fsync()` has every fragment of its stripes
durable on the required members under the verifier that acknowledged the PUT; a member restart
between PUT and COMMIT is detected.

### (iii) Remember what each member's last COMMIT proved: NO-GO

Does not exist today. `history_covers()` is a different thing (earlier incarnations).

Reasons, in this order:

1. The gain is simulated: 2.6% (8 files) and 6.1% (32 files) of `fsync()` time, zero for one file
   or one writer, from a run that shared its host.
2. It changes behaviour. `fsync()` would return 0 without contacting a member that has halted since
   its last COMMIT, so this call does not notice the halt and sets no degraded mark until a later
   PUT or COMMIT. The acknowledged bytes are no less durable; the timing of the K106 detection and
   of the K35 mark changes. That needs a ruling the gain does not justify.

Reopen only with a plain A/B on a many-file workload where DATA_COMMIT is above about a third of
`fsync()` time.

For whoever reopens it:

- The change would be about 15 lines in `src/client/data_commit.c`, no wire change: under
  `commit_mu` keep per node the `{target, verifier}` of the newest successful COMMIT, written in the
  fold loop of `stripe_prove()`; mark a pending fragment durable when `seq <= target` **and**
  `epoch == verifier`.
- The proof rule is sound per member. `seq` is the client's per-member acknowledgement counter, and
  `server_put_sync_commit()` returns OK only when every root with unsynced fragments has covered
  them. It is the rule the fold applies today.
- Conditions: drop the remembered proof on a new verifier at reconnect, a rebuilt or re-placed slot,
  a stripe closed for absence, and a fence.
- No wait is added. A cancelled proof (K171) returns before the fold. Keep the new state out of
  `commit_one()`, which `tests/test_k106_commit_cut.py` compiles alone.
- Failing-first test (`tests/test_data_commit.c`): record stripes of two files on members 1-3,
  `efs_client_data_commit(A)`, reset the counters, `efs_client_data_commit(B)`: expect 0 messages
  (today 3). Mutants to kill: drop the verifier comparison (a stripe with another epoch must still
  send and end lost); drop the sequence comparison (a stripe recorded after A's COMMIT must send).

### (i) Wait for a COMMIT already in flight: NO-GO

- Does not exist. Adds about 1 point over (iii)'s simulated gain, because the member already makes both COMMITs
  wait for the same barrier.
- Cost: about 70-100 lines in `src/client/data_commit.c`. Today's jobs live on the owner's stack, so a shared one needs its own
  lifetime; a follower needs its own deadline and cancel, and must send its own COMMIT when the
  leader's is cut (K106), cancelled (K171) or fails.
- Failing-first test if ever built: hold a member's reply, start `fsync` of a second file, expect
  one message, not two.

### (ii) Commits during a running sync wait for the next sync: NO-GO, exists

`put_sync_commit_ask()` / `put_sync_commit_wait()` with one `put_sync_thread()` per root; K241 made
the roots run in parallel. 50-65% of root-waits already ride another caller's barrier. No test can
fail on today's source for it.

### Not in the brief: name the roots in the COMMIT: NOTRUN

The client knows each fragment's root (`ack >> 56`). A COMMIT carrying a root mask would stop a
caller waiting for other files' roots (2.2 waited, 1 needed, at 32 files). Wire change, and the
fold rule would have to be per root. The latency gain cannot be derived from this census; no
decision until it is measured.

### Guards for any of these

`tests/test_data_commit.c`, `tests/test_data_commit_index.c`, `tests/test_k35_fsync_degraded.py`,
`tests/test_k35_placement.py`, `tests/test_k106_commit_cut.py`,
`tests/test_k106_halt_fsync_live.py`, `tests/test_k110_barrier_history.py`,
`tests/test_put_sync_commit_roots.py`. None was run here: no source changed.

## Next steps (none started)

In this order:

1. Split the flush part, 58% of a 4 KiB `fsync()`, per call: ticket admission and its ReadIndex,
   the three fragment PUTs, each member's write, and the ticket STATUS wait. The compact-span
   (A11-G) and K238 publication-round sessions bound it from the sides; do not repeat their work.
2. Of the about 6 Raft log and KV WAL `fdatasync()` calls per `pwrite()` + `fsync()` per member, say
   per call site which ones the caller waits for and whether they are serial. One shared sync for
   appends that arrive together would change no proof and would help a single writer.
3. Only then measure a COMMIT that names its roots (above).

## Reproduce

Scripts:

- `scripts/evidence/fsync-commit/probe.py`: timing probe for a scratch copy
- `scripts/evidence/fsync-commit/syncshim.c`: LD_PRELOAD sync-call log
- `scripts/evidence/fsync-commit/host.sh`: member, mount, rows, stop
- `scripts/evidence/fsync-commit/workload.py`: workload and device floor
- `scripts/evidence/fsync-commit/analyze.py`: the figures on this page

Needs hosts with idle NVMe drives, a shared directory
`~/efs-fsc` for both hosts, and `~/bin/edelete` for cleanup.

```bash
git archive 7dc5270e1 | gzip > efs.tar.gz
```

On a build host: unpack into `~/efs-fsc/src`, copy the five scripts to `~/efs-fsc/scripts`, then
`make libfuse && make -j32 all efsd` in `src`; copy `src` to `~/efs-fsc/probe`, run
`python3 ../scripts/probe.py .` there and `make -j32 all efsd`.

```bash
bash ~/efs-fsc/scripts/host.sh member n1 IP1:23101 /data1/0{1,2,3,4,5,6,7}
```

```bash
SEED=IP1:23101 bash ~/efs-fsc/scripts/host.sh member n2 IP2:23102 /data1/0{1,2,3,4,5,6,7}
```

```bash
SEED=IP1:23101 bash ~/efs-fsc/scripts/host.sh member n3 IP2:23103 /data1/{08,09,10,11,12,13,14}
```

On the client host: `host.sh mount IP1:23101`, then `host.sh row <name> <threads> <own|one> <KiB>
<fsyncs per thread>` for `a 1 own 4 1000`, `b 1 own 16 1000`, `c8 8 own 4 150`,
`c32 32 own 4 40`, `d8 8 one 4 150`, then `host.sh stream`. Copy the other members'
`/tmp/efs-fsc/n*.sync` beside the client's and run
`python3 analyze.py /tmp/efs-fsc ~/efs-fsc/probe/efsd`. Floor:
`python3 workload.py --floor <directory on a store drive>`. For the control, repeat the rows with
`BUILD=src` exported on fresh store directories, copy `fuse-src.log` to `fuse.log` and read the
`strace -T us` line of `analyze.py`. Clean up: `host.sh stop` on each host, then delete
`/data1/NN/efs-fsc`, `/tmp/efs-fsc` and `~/efs-fsc` by name.

Expected: every row ends with `errors=0`; `analyze.py` reports `joined` equal to the call count.

**Probe overhead** (control, unprobed against probed, one run each, `strace` p50 / mean us):
a 2873/3249 against 2921/3247; b 2906/3239 against 2917/3269; c8 5445/5906 against 5577/6234;
c32 13191/13508 against 12703/13510; d8 10285/13779 against 11927/14995. The differences are
within the spread of `strace` p50 over four runs per row (run 1; an unprobed run on the quiet host
with reused stores and group 0 on member 3; the control; run 2): a 2.84-3.00 ms, c8 5.38-5.58,
c32 10.4-13.2, d8 10.3-11.9.

Raw logs were deleted with the host directories; run 2's printed summary had sha256
`494210be534a6c112c223617c74d6e4f326eb8d9dff593184f7881f8e7c95882`.

## Not checked

- O_DIRECT (the MariaDB capture used it), MariaDB itself, appending or extending writes, TCP,
  more than one client mount, 14 roots per member, a member restart or a degraded stripe.
- Syncs the shim cannot see: `sync_file_range()`, O_DSYNC or O_SYNC writes, direct system calls.
- No option was prototyped; the gains are simulations.
- Run 2 shared fcstor012 with another cluster and was not repeated on a quiet host, so neither was
  the simulation.

## Seen on the way, not fixed

The `fsync-split` log line in `src/client/efs_fuse/write.c` (`fuse_fsync_run`) puts the whole call,
DATA_COMMIT included, in `flush_ms`; `report_ms` is always about 0.
