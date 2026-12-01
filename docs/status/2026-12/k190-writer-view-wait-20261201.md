# The 3.15 s `fsync()` after another mount shrinks the file: which wait it is and what ends it (Dec 1)

**Verdict: PASS for the trace. The wait is the writing mount's own retry schedule for one question it asks the member
(eight asks, pauses 50, 100, 200, 400, 800, 800, 800 ms = 3,150 ms). In 36 of 38 slow calls over two series only the
eighth refusal ended it; in the other 2 the shrinking had stopped, the member's sweep moved the lane and the eighth ask
was answered. Every refusal was for one reason: the asked metadata lane had not yet taken the file's content epoch. It
is the same wait when the shrink is `open(O_TRUNC)` ([second series](#openo_trunc-the-same-wait)).
No product change.** Row: [K190](../k/K190.md). [K208](../k/K208.md) owes rounds of the same length after a
finisher abort under load (that case was not traced here). First seen for K190 on the [piece 1 page](../2026-11/k190-piece1-cut-20261130.md#a-315-s-fsync-in-the-forced-runs).

## What an application sees

Two mounts rewrite one file and `fsync()` it; a third mount shrinks it with `ftruncate()` and extends it again, about
three times a second. Now and then one `fsync()` of a writer returns **0 after about 3.2 s** instead of about 0.1 s;
both writers at the same moment. No errno, the bytes are stored, the read-back is exact. POSIX expects 0; it puts no
bound on the time.

**Condition, as logged in all 12 slow calls:** a publication of one chunk was packed before a shrink and refused when
it applied after it (here a test pause forces that order); the leader also logged a cut at or below that chunk; and
**both** writers asked about that same chunk, so neither was publishing into its lane.

## Method

Devel `b781e3508` plus log lines only, applied to a throwaway tree by
[`epoch_refusal_log.py`](../../../scripts/evidence/k190/epoch_refusal_log.py),
[`view_path_patch.py`](../../../scripts/evidence/k208/view_path_patch.py) and
[`view_trace.py`](../../../scripts/evidence/k190/view_trace.py): every writer-view ask of a mount with the answer, the
member's reason for each refusal, every change of a lane's content epoch with its cause, every shrink and sweep step.
Load: [`truncate_series.py`](../../../scripts/evidence/k190/truncate_series.py)` 60 OUT --forced` (16 chunks of
128 KiB; each shrink pauses the writers' publication that lost a record until the `ftruncate()` returned), one run at a
time, 20 runs. Counted by [`view_trace_sum.py`](../../../scripts/evidence/k190/view_trace_sum.py): a
slow call is a mount's flush round with `pull_ms` of 3,000 or more; calls of one run ending within 0.1 s are one
episode.

This first series shrinks with `ftruncate()`. `open(O_TRUNC)` was forced and traced in the
[second series](#openo_trunc-the-same-wait). The one unforced 3.22 s call under `--otrunc` on the piece 1 page was
**not** caught with these log lines.

## Results

20 runs of 60 s: 3,491 shrinks, 220,753 reads, 61,921 `fsync()` calls, all 0; no thread hung, every end state read back
exact; `stale`, `lost`, `own_zeros_synced`, `wrong_place` none (`own_zeros`, the transient state before `fsync()`
returns, 2,999 blocks, as on the piece 1 page). 6 episodes in 5 runs, both writers each time: 12 slow flush rounds
(`pull_ms` 3,151 to 3,157). The longest `fsync()` was 3.22 to 3.26 s in the 5 runs with an episode, at most 0.21 s in
the other 15.

| Run, episode | Chunk asked | Asks, answers (both writers) | Refusal reason | File epoch ahead of the lane, first to last refusal | Shrinks during the wait |
|---|---|---|---|---|---|
| 4 | 8 | 8, all `BUSY` | lane epoch | 1 to 10 | 9 |
| 5 | 14 | 8, all `BUSY` | lane epoch | 1 to 10 | 9 |
| 8 | 14 | 8, all `BUSY` | lane epoch | 1 to 9 | 8 |
| 11 | 10 | 8, all `BUSY` | lane epoch | 1 to 8 | 7 |
| 20, first | 8 | 8, all `BUSY` | lane epoch | 1 to 10 | 9 |
| 20, second | 10 | 8, all `BUSY` | lane epoch | 1 to 10 | 9 to 10 |

- In all 12 calls the members logged no change of the asked lane between the first ask and the eighth. The next
  change came 6 to 24 ms after the call's eighth ask, always a publication (only the two writers publish).
- The sweep, which would also move the lane, proposed nothing during any slow call: the target it saw was never
  older than 27 ms. All 320 lane changes it made in the 20 runs (16 a run) came after the run's last shrink.
- **Before each slow call** (between the last shrink, 15 to 31 ms earlier, and the first ask), 12 of 12: the asked
  chunk had a publication refused at apply for the file's epoch (`why=1`), no refusal at pack, and the leader had
  logged a cut at or below it.
- **The other 244 view calls of the runs:** 94 were answered at the first ask; 149 were refused once and answered at
  the second (50 ms); 1 at the third. Only the 12 slow calls ended `BUSY`. In all 150 refused-then-answered calls a
  publication had moved the lane, the asking mount had sent no report between its asks, and the other writer was not in
  a view call at that moment: the other writer moved it. Of those 150, 147 also had a cut at or below the asked chunk
  since the shrink and 26 had both marks of the slow calls, so those marks alone do not stall: the stall needs the
  second writer asking too.
- 103,968 report sends: 0 answered `BUSY`, no publication id sent twice. The runs had 344 `pub-cut` log lines
  against 6 episodes.

## `open(O_TRUNC)`: the same wait

Devel `09c8e12f6` with the same three log patches; `truncate_series.py 60 OUT --forced --otrunc` (the script now takes
both flags: the shrink is `open(O_WRONLY|O_TRUNC)` and `close()` by the third mount, the writers' publication that lost
a record paused until both returned). 10 runs, one at a time: 1,758 shrinks, 148,426 reads, 31,105 `fsync()` calls, all
0; no thread hung, every end state exact; `stale`, `lost`, `own_zeros_synced`, `wrong_place` none (`own_zeros` 2,768
blocks). 13 episodes in 6 runs, both writers each: 26 slow flush rounds, `pull_ms` 3,151 to 3,154; the longest
`fsync()` 3.23 to 3.27 s in those runs, at most 0.15 s in the other 4. A smoke run of the same build before the series
had 3 more episodes of the same shape (archived, not counted).

- **All 26:** every refusal "lane epoch"; both writers asked the same chunk (2, 6, 10, 12 or 14); since the last shrink
  (11 to 29 ms before) that chunk had a publication refused at apply (`why=1`), none at pack, and a cut at or below it.
- **24 of them (12 episodes):** 8 asks, all `BUSY`; no change of the lane between the first and the eighth; no sweep
  proposal; the file's epoch ahead of the lane by 1 at the first ask and up to 12 later; the next change a publication
  6 to 32 ms after the eighth ask.
- **The other 2 (one episode, run 5)** began 0.65 s before the run's last `open()`. With no further shrink the sweep
  saw one target for 2 s, moved the lane 3.09 s after the first ask, and the **eighth** ask was answered `OK`. So the
  wait can also end by the sweep, when the shrinking stops; it took 3.15 s all the same.
- The other 168 view calls: 34 answered at the first ask, 134 at the second after a publication of the other writer
  moved the lane (134 of them with a cut at or below the chunk, 38 with both marks). 51,200 report sends, none `BUSY`,
  no publication id twice; 231 `pub-cut` lines.

Binaries (`efs-fuse` / `efs-mgmt` / `tests/faults/efsd`): `6c8a617e16b7f2bc` / `52adb608c7377da5` /
`7520f8422065502a`; same host, compiler and topology as under Limits; 5,254 source files compared with the commit, 0
differ, before the overlay of this branch's evidence scripts and the log patches. Archive:
`~/efs-artifacts/k190-20261130/otrunc-forced/` in the ORCD home, `SHA256SUMS` sha256
`54be14a044e734fe30c1466ebc2d1e45b2cacc944e4e6004d62ea0f2a8ab7171` (setup and run scripts, every log, summary output,
source diff against `6ede10a1e`, manifest). The run tree was deleted.

## The tie to piece 1's cut

Consistent with it, not proven record by record. Since the shrink the only refusal logged for the asked chunk is that
apply refusal of the publication packed before it, and the lane did not move: no newer record of the chunk was refused
or applied, while a cut at or below it was logged. No log line names the records a cut drops, so "the cut held the
newer record back" is by reading. No run without the cut was made on this head. The
[piece 1 page](../2026-11/k190-piece1-cut-20261130.md#a-315-s-fsync-in-the-forced-runs) has the comparison: devel
before piece 1 under the same pause, 0 slow calls in 10 runs; and its unforced `--otrunc` call shows apply refusals of
chunks 0, 2, 4 and 6, then two `pub-cut` lines, then both writers' 3.15 s rounds.

## Which wait, and what ends it

- **The wait.** `stale_retry_owned` asks the member for the current view of a chunk (`efs_client_rpc_writer_view`).
  On `BUSY` it pauses and asks again, eight times in all. In the slow calls the asks went out at 0, 50, 150, 350, 750,
  1,550, 2,350 and 3,151 ms and each was answered `BUSY`.
- **The refusal.** `efs_meta_get_writer_chunk_view_tx`: the lane's content epoch differs from the file's. Each shrink
  moves the file's epoch on; a lane takes it when something is written to that lane (here: a publication applying),
  or when the member's sweep or a fence reaches it. During a slow call the gap grew from 1 to as much as 10.
- **Why nothing changes it meanwhile.** In every episode both writers asked about the same chunk, and the next
  change of its lane was a publication a few milliseconds after the waiting ended: their own, held back while they
  asked. A `BUSY` answer carries no epoch (`epoch=0`), and at the start of each slow call the newest epoch any reply
  had shown equalled the record's, so [K208](../k/K208.md)'s rule (skip the question when a reply showed a newer epoch)
  had nothing to act on. The sweep waits until it has seen one target for 2 s (`TRUNC_SWEEP_MIN_AGE_NS`) and each
  shrink is a new target; the shrinks went on during the wait.
- **What ends it.** In the first series, the eighth refusal (the second series has one episode the sweep ended, after
  the shrinking stopped). The mount then replays and the writers publish again; the lane takes the
  file's epoch with that publication, 6 to 24 ms after the eighth ask.
- **The event to wait on.** The only event that changes the answer is the asked lane taking the file's epoch, and in
  this state no one else delivers it. So the pace is waiting for something only the waiter would do. Two directions,
  **not designed, not built**: the member brings a lagging lane up to the file's epoch before answering, or it says
  "lane behind" and the mount replays at once. Both touch the member. Whether either is safe against a concurrent
  shrink was not checked.

## Limits

fcstor009 (kernel 5.14.0-687.39.1.el9_8, 24 CPUs, gcc 11.5.0, Python 3.9.25, `/tmp` on XFS, private libfuse), three
members on one host, TCP, default member I/O. Binaries (sha256, first 16): `efs-fuse` `c4911d05f93c8479`, `efs-mgmt`
`918e9cf52501a090`, `tests/faults/efsd` `6aa91cbaba93bfce`; sources compared with the commit by blob hash (5,230 files,
0 differ) before the log patches; build 3 compiler warnings, none in the added lines. The logging itself may change how
often the state occurs (6 episodes in 20 runs here; the piece 1 runs without this logging: 12 in 14 forced runs). Forced by a pause that only the
test build has; how often a user meets it is not measured. NOTRUN: an unforced `--otrunc` run with these lines, RDMA,
separate hosts, six members.

## Reproduce

Linux with FUSE, `~/bin/edelete`, `EFS_FUSE_PREFIX` where libfuse is older than 3.12, ports in
`EFS_EVIDENCE_PORTS`. In a copy of `b781e3508`: run the three patch scripts on it, in the order named under Method
(each takes the tree), then
`make efs-fuse efs-mgmt tests/faults/efsd`, then with `EFS_REPORT_DBG=1 EFS_EVIDENCE_REUSE=1` repeat
`python3 scripts/evidence/k190/truncate_series.py 60 DIR/run-N.json --forced` (the traced copy keeps every run's logs
beside the result) and read them with `python3 scripts/evidence/k190/view_trace_sum.py DIR`
(`--self-check` runs without a cluster). Remove the tree with `edelete --force --delete`. Host scripts
(`setup11-`, `run11-fcstor009.sh`), every log, the summary output, the source diff against `6ede10a1e` and the
manifest: `~/efs-artifacts/k190-20261130/writer-view/` in the ORCD home, `SHA256SUMS` sha256
`667aa7c2b131c69afbfb0b85335f5d71ddbcda87237a0d8f4d41c5fbeecafbcb`. The summary output in that archive predates the
committed `view_trace_sum.py`, which also prints the figures about the shrink, the asks and the sweep; run it on the
archived logs. The run tree on fcstor009 was deleted.
