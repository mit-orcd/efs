# K201: after a forced unmount, accepted bytes that were lost give a shorter file, not zeros (Nov 28 and 29 2026)

Verdict: **not accepted yet; a2 goes forward** (coordinator's ruling, Nov 29: the options A and B are not built, C is
a later answer to held bodies), and it is not mergeable until the findings below are closed. With one chunk's `PUT` attempt held to
its caller's deadline (a client fault), `write()` on a file that never touched that chunk returns `EIO` on a2 and not
on devel (section 6); `fsync()` and `close()` of such a file return `EIO` on both builds when they wait behind the held
attempt (section 14). With a stopped or slow member and an unmodified client, both builds return `EAGAIN` from
`write()` in some runs, a2 in 9 of 25 and devel in 13 of 25, a2 in no cell more often (section 13).
`close()` returned `EIO`
beside a second writer without K171's gate (section 12); with the gate called, 0 of 44 runs (section 16). A reader on a
second mount following a writer still reads zeros on the merged head in some runs (section 16). **PASS** on one host for the shapes in sections 2
to 4: where devel returned zeros below the file size, the branch's files end before the first lost byte; one shape still
reads zeros (a lost write below a size already stored, `farfirst` in section 4). [K190](../k/K190.md): zero-block reads
seen on `dd8dd2716`, none in the rerun after wave 158 (section 8). Multi-host cluster: **NOTRUN**. Rule:
[D70](../decisions.md), built as "hold the records past the cut" (a2 of the design). Item: [K201](../k/K201.md), blocks
alpha; the rows stay the coordinator's.

Tested source, branch `claude/k201-ordered-size`: the forced unmount in section 2, the stalls past the deadline in
section 6 and sections 11 to 14 on `62034dc10` against devel `510e9a496`; the rerun at the end of section 8 on
`580272043` against devel `08e7fd97e`; the first table of section 10 on
`26c048a73`; the rest of sections 2, 8 and 9, the second table of section 4 and the 8 s stall of section 6 on
`dd8dd2716` against devel `a1898c463`; sections 3, 5 and 7 and the first tables of sections 4 and 6 at `fa2d08e6d`
(devel `4e872f068` merged) or the commit named there; section 15 and the trial merge of section 12 on the builds named
there; the fixes after the second review on `8069709ff`, devel `5ec369398` merged (section 15, last part). No protocol
change, no sleep, no bound or existing budget raised.
Section 16: head `54238799f`, devel `21e63d19a`. Section 13, last part: `4883aa186` against devel `3244243f0`.

## 1. The defect and the change, in POSIX terms

| Call | Condition | devel returns | Local file system | Branch returns | Stored data |
|---|---|---|---|---|---|
| `stat()`, `read()` after remount | sequential writer on a full store, forced unmount, a later chunk was stored | a size that covers the lost ranges; `read()` there: full count of zeros, no errno | the written bytes (space is reserved at `write()`) | a size that ends at or before the first lost byte; `read()` there returns 0 bytes | lost chunks never stored; chunks stored past the cut are not published and are deleted |
| `stat()`, `read()` on a second mount | writer still mounted, a lower chunk not stored yet | a size past that chunk, zeros inside | the bytes, or a shorter file | the size stops before that chunk (not when the server takes a `REPORT` in part, section 8) | none |
| `write()` | one chunk's store stalls while later chunks are stored | goes on | goes on | waits once about 250 MiB more is accepted, until that chunk is stored; no errno in an 8 s stall (section 6) | none |
| `read()` after remount | a lost overwrite of stored data | old bytes | new bytes | old bytes (unchanged) | old chunk kept |
| `read()` after remount | a lost `write()` below a size already stored | zeros | the written bytes | zeros (unchanged) | never stored |

| Piece | Rule | Where |
|---|---|---|
| the cut | the lowest byte of a file, at or past its **published size**, that this mount accepted and this `REPORT` does not publish. The `REPORT` claims no size past it, and holds the records of chunks that start at or past it (write units whole) | `src/client/write.c` `report_claim_sizes`, `dcache_unpublished_from` |
| published size | raised after a fully applied `REPORT`; set from a fresh server inode reply, replaced on a newer content epoch; lowered by this mount's truncate. Unknown or no memory: 0, which only holds more | `src/client/ops.c`, `inode_rpc.c` |
| discard | the forced unmount records each file's lowest lost byte; the report after it claims nothing past that byte | `efs_dcache_discard_dirty` |
| the wait | an `fsync()` or `close()` that waits behind held records ends `ENOSPC` on a full store, not `EBUSY`/`EIO` | `report_dirty_ino_complete` |

## 2. Mounted test (`tests/test_k201_mounted.py`; fcstor004, RDMA `mlx5_0`)

One chunk's flush is held (fault build); a second mount reads while the writer is still mounted.

| Case | devel `a1898c463`, 3 runs each | Branch `dd8dd2716` |
|---|---|---|
| `new`: new file, chunk 0 held | FAIL 3/3: size 1,048,576 with zeros | all five cases in one run: 28 of 28 started PASS, 6 runs at once (5.8 to 8.0 s); 3/3 alone (6.9 to 7.2 s) |
| `killed`: the writer is then killed | FAIL 3/3: a fresh mount sees size 1,048,576 | (as above) |
| `rewrite` (K190's shape): `O_TRUNC`, chunk 3 held | FAIL 3/3: size 1,048,576, zeros at chunk 3 | (as above); size seen while held 262,144 or 393,216 |
| `overwrite`, `hole` | PASS 3/3 (unchanged behaviour) | (as above) |

- 2 of the 30 parallel runs did not start: the runner found none of the 16 ports of one slot free (a harness limit).
- The test is new in `make test-long`. The unit case `tests/test_k201_ordered_size.py` covers the cut of a partly
  stored chunk and the forced unmount's discard.
- The test had one failure in 16 earlier runs (Nov 28): the background flusher can lose the request to store a full
  chunk (devel does too, section 11), and the test then waited for it. It now writes that chunk again. Checked on a throwaway
  build that loses the first such request for chunks 3 and 7 in every mount
  ([`dropkick.py`](../../../scripts/evidence/k201/dropkick.py)): the test of `3669ba7f9` FAIL 3/3 invocations; this
  test PASS 3/3, PASS 29/29 started 6 at once (10.2 to 12.9 s, one did not start) and 3/3 alone. The budget row (10 s)
  is for a normal build.

**Forced unmount** ([`test_k201_forced_unmount.py`](../../../tests/test_k201_forced_unmount.py), new in
`make test-long`; `62034dc10` against devel `510e9a496`, `mlx5_0`). A mount writes 1 MiB and `fsync()`s it, one
later chunk's flush is held, `write()`s go forward until `ENOSPC`, then `close()` (`ENOSPC`), `fusermount -u`, and a
fresh mount reads everything below the size.

| Build | Runs | Result |
|---|---|---|
| devel | 5 alone | FAIL 5/5: size 67 to 102 MB, `read()` below it differs from what was written, from the first byte past the `fsync()`ed MiB (329 to 636 chunks), no errno |
| branch | 5 alone, 18 with 6 at once | PASS 23/23: size 1,048,576, the `fsync()`ed bytes read back; 1,504 to 1,728 chunks of accepted, unpublished data gone with the unmount (devel loses them too) |

- Time 33.9 to 37.0 s, nearly all of it `write()`'s wait before it reports a full store; budget row 50 s (budgeted
  gate 1686 of 1750 s). A plain full-store run (`repro.py full4`) does not make a test: its devel result varies from
  0 to 24 zero blocks between runs, so the test holds one chunk to force the shape.
- An earlier form without the `fsync()`ed MiB passed 23/23 on the branch with a size of 0: nothing was read back.

## 3. `ior` shape: 6 members, 1 GiB quota, 4 mounts, forced unmount (fcstor004, TCP, 3 runs each)

After the unmounts, every discarded 128 KiB range below the file's size is read on a fresh mount.

| Run | devel: zero blocks below the size, per file (ior0 to ior3) | Branch `fa2d08e6d` |
|---|---|---|
| 1 | 782, 530, 522, 622 | 0, 0, 0, 0 |
| 2 | 1171, 878, 794, 1181 | 0, 0, 0, 0 |
| 3 | 983, 593, 1305, 877 | 0, 0, 0, 0 |

- Branch: no discarded range lies below any file's size, so the check had nothing to read: each size stops before the
  first discarded chunk. Full-content reads are section 4.
- `write()` errno seen by ior: `ENOSPC` only, both builds. No `report-pressure` and no `report-admission timeout` line.
- The unmount's own whole-mount reports log `report-sync-fail`. Branch: `rc=-11` (quota), except one mount in run 1
  whose report after the discard and shutdown report ended `rc=-13` (busy). Devel: `rc=-13` on those two in every
  mount seen. `efs_fuse_destroy` ignores the first and no system call receives either.

## 4. One writer and several writers on a full store (fcstor004, RDMA)

Branch at `42cb83e9d` (before the search fix `31e45dab6` and the devel merge), devel `fea6134da`, both with the
recording script at `d932f4b6d` (sha256 `eb17505abacc…`). Counts are 128 KiB blocks below the final size, read on a
fresh mount. One run per case and build: devel's counts vary from run to run.

| Case | devel | Branch |
|---|---|---|
| `full3`, `full4`, `full6`, `seqfar` (its far write was refused), `multi6-w1-nocap` | 0 zeros | 0 zeros |
| `multi6-w2` (2 files) | 48, 0 zeros | 0, 0 |
| `multi6-w4` (4 files) | one file 40 zeros | 0 in 4 |
| `multi6-w4-nocap` | two files 80 and 16 zeros | 0 in 4 |
| `multi6-w4-nocap-q256` | three files 636, 449, 203 zeros | 0 in 4 |
| `farfirst`: a far block stored first, then sequential writes below it | 168 zeros | **168 zeros** |
| `overwrite` | 48 old blocks; `close()` `EIO` | 48 old blocks; `close()` `ENOSPC` |
| `slow`, `down` (nothing lost) | all bytes | all bytes |

Devel on fstor007 (RDMA, same day) also showed zeros: in `farfirst` (168), several `multi` cases (up to 1,033 blocks
in a file) and three of four ior files (621 to 1,012); `full4` showed 24 in one run and none in two later ones,
`seqfar` 8, 88 and 0 in three.

Again on `dd8dd2716` and devel `a1898c463` (fcstor004, RDMA, one run each):

| Case | devel | Branch |
|---|---|---|
| `full4` | 8 zeros | 0 |
| `seqfar` | 0 zeros (its far write was accepted) | 0 (its far write was refused: the shape was not reached) |
| `multi6-w2` (2 files) | 0, 0 | 0, 0 |
| `farfirst` | 176 zeros | **184 zeros** |
| `overwrite` | 48 old blocks; `close()` `ENOSPC` | 48 old blocks; `close()` `ENOSPC` |

## 5. Space taken by chunks stored past the cut

Fragment files on all stores, counted before the forced unmount and for 90 s after, members up, before any new mount
(`K201_RECLAIM=90`, branch `42cb83e9d`):

| Case | Before | Published afterwards | Count reached the published number after |
|---|---|---|---|
| `full4` | 1536 | 1296 | 1 s (80 chunks past the cut deleted) |
| `seqfar` | 1152 | 1032 | 1 s (40 chunks) |

Nothing is kept for them: the unmount revokes the mount's session and the collector deletes the unpublished bodies.
Devel does the same for its unpublished fragments (fstor007: within 2 s).

## 6. Held records and what holding costs a live writer (a2 or a1)

Nothing failing, 4 GiB quota, 5 runs per case and build, alternating (fcstor004, RDMA, script `68a6e1537f7a…`, one run at
a time). All 40 runs: every `write()`, `fsync()`, `close()` and `create` returned success;
no `report-pressure`, `report-admission timeout` or `report-sync-fail` line.

| Case | Median MiB/s devel / branch | Longest `write()` s, devel / branch | `st_size` still to appear just before `close()`, MiB, devel / branch |
|---|---|---|---|
| `seq` (control) | 157 / 157 | 0.16–0.37 / 0.25–0.58 | 151–182 / 193–230 |
| `header` (100 bytes at 0, then from 1 MiB) | 152 / 151 | 0.22–2.52 / 0.24–1.69 | 134–188 / 198–217 |
| `twoends` (two writers, `fsync()` every 0.5 s) | 131 / 130 | 1.26–2.53 / 1.17–1.54 | 39–91 / 14–55 |
| `backwards` (`fsync()` every 0.5 s) | 142 / 139 | 1.42–1.92 / 1.38–1.54 | 0 / 0 |

- `fsync()`: all succeeded on both builds; longest 2.52 s devel, 1.55 s branch.
- A second mount sees a sequentially written file's size about 50 MiB further behind (`seq`, `header`).
- `header`: the partly filled block at offset 0 is stored and published first (traced run: its `PUT` record, then the
  first size claim above 0, which is 100), so it does not hold the file back.
- Nothing failing, no pile-up was seen: the chunks held past the cut at the two forced unmounts of section 5 were 80
  and 40.

**A chunk that stays unstored while later ones are stored** (`dd8dd2716` and devel `a1898c463`, fcstor004;
`repro.py stall`: one writer, 2 GiB in 1 MiB `write()`s, chunk 3's store held until the fault ends it after 8 s):

| | devel | Branch |
|---|---|---|
| longest `write()`, 3 untraced runs | 2.17, 0.30, 0.31 s | **6.38, 6.67, 6.69 s** |
| longest `write()`, 1 traced run | 1.43 s | 6.75 s |
| errno, `report-pressure` or `report-admission timeout` lines | none | none |
| during the hold (traced run, [`stall_timeline.py`](../../../scripts/evidence/k201/stall_timeline.py)) | after a pause of about 1 s, chunks go on being stored and published | 2005 chunks (251 MiB) stored in the first 1.5 s, none published; then no store and no `REPORT` until the release at 8.0 s |

- The writer's log shows `dcache-pressure ... failed=body` on both builds, at about 252 MiB live of a 256 to 288 MiB
  body budget (limit 384 MiB); the 2005 stored, unpublished chunks of the traced run are about those bytes. By
  reading, not traced in the run: a stored chunk's body leaves the cache only when the `REPORT` that publishes it is
  accepted (the commit path around `dcache_body_to_rdcache`, whose comment says why), so held chunks fill the budget
  and `write()` waits. The report room (8192 records, about 4095 chunks) was not reached. The budget is per mount, so
  by reading, not run, other files' `write()`s wait too.
- Two other ways did not keep a chunk unstored, so they say nothing about a pile-up: losing the first flush request
  of chunks 3 and 7 (`dropkick.py`, 3 runs of 2 GiB, untraced: the second mount's size passed both before `close()`;
  how long they waited is not known), and a flusher that never picks chunk 3
  ([`skip_chunk3.py`](../../../scripts/evidence/k201/skip_chunk3.py): in 3 traced runs another path stored it as the
  99th to 129th chunk; 3 untraced runs besides). In all these and in 5 plain runs per build (`repro.py strand`) every
  `write()` succeeded, longest 0.19 to 2.47 s (devel 0.25 to 2.41 s), with no `report-pressure` line; just before
  `close()` the second mount's size was 204 to 238 MB short on the branch and 63 to 119 MB on devel.

**A stall past `write()`'s 30 s limit** (`62034dc10` against devel `510e9a496`, `mlx5_0`, 32 GiB quota, one mount,
two writers `f` and `g`, 1 MiB `write()`s, 40 s stall; [`stall_long.py`](../../../scripts/evidence/k201/stall_long.py)).
After every stall all `fsync()`s and `close()`s returned 0 and a fresh mount read no wrong MiB (first 64 MiB and every
16th). These runs called neither `fsync()` nor `close()` during a stall (section 14 does).

One chunk of `f` never stored, `g` starting at 64 MiB so that it never touches it
([`stick_chunk3.py`](../../../scripts/evidence/k201/stick_chunk3.py); `long`: the held attempt ends only at its
caller's deadline; short: after 8 s). 3 runs per row:

| Case | errno | Longest `write()` | Accepted per file |
|---|---|---|---|
| long, branch | **3 of 3**: `g` `EIO` at 30.0 s in two runs, `f` and `g` in the third | 30.0 s | 1.3 to 1.4 GiB (about 80 MiB during the stall) |
| long, devel | none | 1.75 to 1.78 s | 3.8 to 4.0 GiB |
| short, branch | none | 22.6 to 24.1 s | 1.5 to 1.6 GiB |
| short, devel | none | 1.5, 8.4, 8.5 s | 3.4 to 3.7 GiB |

Branch lines of a failing run: `report-sync-fail stage=report rc=-6`, then
`write-admission-fail stage=buffer rc=-5` 1 ms past the deadline. A local file system returns the count.

One of 3 members stopped (`SIGSTOP`) for 40 s, both writers from offset 0 (the script before `g` was moved):

| Build | Runs | Result |
|---|---|---|
| branch | 3 | no errno, longest pause 7.0 to 7.4 s |
| devel | 3 | **2 of 3 with an errno**: run 1 `g` `EIO` at 30.04 s and `f` a short count (1,048,528 of 1,048,576) at 30.11 s; run 3 both `EAGAIN` at 30.21 s; run 2 none, 7.4 s |

- Devel run 1: the `REPORT` to a running member got no answer for 29,974 ms (`inode-rpc: retry type=67 why=recv
  cut=deadline nid=1`, `report-resolve outcome=unknown -> EIO`, `report-sync-fail stage=report`). Devel run 3: 21 s
  with no mount log line but counters, then `put-ticket: lost exchange nid=3 -> NET` (the stopped member),
  `write-pressure-exhausted live=291897344`, `write-admission-fail stage=buffer rc=-11`. Nothing this item changes
  lies on these paths; the branch's 3 clean runs are not evidence of a fix.
- **Why a held chunk keeps its body, and why releasing it is not enough** (by reading, not run): a body leaves the
  cache only at commit; releasing it at landing needs new code for the mount's own `read()` of that chunk, a later
  partial `write()` and a stale replay, and held chunks would then fill the per-mount `REPORT` record budget (8192
  records, 2 per chunk) at about 511 MiB, after which every `write()` of the mount waits and fails (`EBUSY`).
- The replacement (a1, D70's fallback, or a variant) is a design question open with the coordinator; a1 publishes
  chunks above the claimed size, which a later `ftruncate()` upward would expose (by reading).

## 7. A writer that stops calling

A writer writes 8 chunks, chunk 0's `PUT` is held about 6 s, then the writer makes no further call (`late`,
`late-timeout`).

| Build | A second mount sees, for 48 s |
|---|---|
| devel `fea6134da` (fstor007) | a size of 393,216 or 1,048,576 with zeros at chunk 0 |
| branch `fa2d08e6d` (fcstor004) | size 0; after the writer's `close()` all 1,048,576 bytes |

A landed `PUT` asks for no `REPORT` on either build, so the held records wait for the writer's next `write()`,
`fsync()`, `close()` or unmount. Open decision: whether a landed `PUT` below the cut should ask for one (a report-loop
change, K171's code).

## 8. K190: not gone

`read()` by client B while client A has truncated a file and is rewriting it can still return the full new length with
zero blocks inside and no errno. A local file system returns the new bytes or a shorter file. Baseline devel
`a1898c463`, branch `dd8dd2716`, fcstor004:

| Reproducer | devel | Branch |
|---|---|---|
| Mounted `rewrite` case, one chunk's flush held (section 2, RDMA) | FAIL 3/3 | PASS |
| Forced: one chunk record dropped from the `REPORT` (`read_truncate.py --parts midwrite`), 3 runs | zeros at chunk 8 in 9/9 files | zeros at chunk 8 in 9/9 files. **Not exercised by the rule**: the fault drops the record after the size is chosen |
| K017, 150 s, TCP, 6 runs each, alternating, with the send trace: reads of the new length with a zero block | 9 reads of 8 files, in 4 runs | 9 reads of 6 files, in 3 runs |

Cause of each of those 18 reads (`k017_inside.py` on the writer's log; every `REPORT` send is logged with its size
claim, its chunk records and its answer by `round_trace.py`). In 17 a range of zeros was first published more than
50 ms after the read that already saw the size past it; the 18th (devel, below) was claimed by a send that did not
carry the range. No read showed the sign of a read-path cause (all its rows published well before it).

| How the size passed the unpublished range | devel | Branch |
|---|---|---|
| the server took a `REPORT` in part: the only sends that had claimed that length were answered stale (`-14`) and carried the chunks it refused | 8 | 9 |
| a send claimed past unpublished chunks **without their records** (what the rule forbids) | 1 | 0 |

| Run, file | Zero chunks | Read, after the rewrite began | Last zero chunk applied, after the read |
|---|---|---|---|
| devel 2, `f001075` | 0-7 | 2.94 s | 0.38 s |
| devel 2, `f001547` | 0-7 | 0.57 s | 2.74 s |
| devel 4, `f001686` | 0-23 | 1.66 s | 1.71 s |
| devel 4, `f001789` (two reads) | 0-7 | 1.15, 2.58 s | 2.08, 0.65 s |
| devel 5, `f001458` | 0-7 | 0.17 s | 3.09 s |
| devel 5, `f001931` | 0-15 | 1.47 s | 1.83 s |
| devel 6, `f000706` (**no record sent**) | 0-3 | 0.05 s | 0.02 s |
| devel 6, `f001075` | 0-7 | 0.50 s | 2.75 s |
| branch 1, `f001075` (two reads) | 0-7 | 0.58, 2.37 s | 2.65, 0.86 s |
| branch 1, `f001458` (two reads) | 0-7 | 0.79, 2.52 s | 2.45, 0.71 s |
| branch 1, `f002306` | 0-7 | 2.46 s | 0.80 s |
| branch 3, `f002190` | 0-7 | 0.48 s | 2.77 s |
| branch 4, `f002073` (two reads) | 0-7 | 0.61, 1.32 s | 2.63, 1.92 s |
| branch 4, `f001840` | 0-7 | 2.45 s | 0.79 s |

- devel 6, `f000706`: a send answered 6 ms before the read claimed 3,304,629 bytes and carried chunks 24 and 25 only;
  chunks 0 to 23 were in another send, answered 19 ms after the read. One case in 6 runs. The analyzer first called it
  undecided because of that 19 ms; it now tests the claims before the timing.
- The other saved mismatches of the 12 runs (33 devel, 25 branch) are shorter than the version being written and hold
  no all-zero 128 KiB block. They were not examined further.

How the size gets out of a `REPORT` taken in part: the server packs each chunk record on its own and puts that
`REPORT`'s size claim on each (`host_pub_pack_inner`, `src/server/raft_host.c`); applying a record raises the size to
the claim (`publish_inner_as`, `src/meta/meta_apply/publish.c`); a record whose base no longer matches is refused
alone and the others commit (`host_report_once`). A learns `-14`, fetches and sends the refused chunks again. A
`REPORT` with a size and no chunk record changes nothing (`host_report_once`, `count == 0`), so the client cannot send
the size by itself afterwards, and it cannot lower a claim for a refusal it does not know of yet. A fix belongs in the
server; K190 has its own row (it blocks alpha) and nothing for it was built here. **A server that only raises no size
past a refused record would leave these files short for good** (by reading and these traces, not run): in the 13 files
traced on the runs above, A's one resend claims only the end of the records it resends (1, 2 or 3 MiB of a 2.2 MB or
longer file), so the length is right today only because the refused `REPORT` had raised it. The member logs of the 12
runs hold 41 `pub-stale why=image-base` refusals; 35 were matched to a file operation, all an `ftruncate()` to 0 and
rewrite of chunks the file had before an earlier truncate below them (not sufficient: files with that history also
rewrite cleanly). Why the client sends the old base was not examined.

Earlier baselines, superseded: devel `9265e5116` and branch `757c2d8dd`, 6 runs each: 4 and 4 reads, all from a
`REPORT` taken in part. Before that (devel `fea6134da`), untraced and then partly traced runs showed such reads on both
builds.

**Rerun on the merged tree** (branch `580272043`, devel `08e7fd97e`; both have `c48dfcaf7`, wave 158: the mount
forgets a chunk's stale base after a pull finds no row). Same method and host, TCP, 150 s, 6 runs each, alternating,
send trace: all 12 K017 verdicts PASS, and **no saved read of the new length held a zero block, on either build**
(before: 9 reads per build). No member log holds a `pub-stale why=image-base` refusal (41 across the 12 runs before);
0 to 3 `why=authority` refusals and 0 to 4 sends answered stale per run. Saved reads without a zero block, not counted
by the analyzer: branch 36 shorter than the version being compared, 3 longer, 1 with no modification before it; devel
32 shorter, 1 with none. The 3 longer reads (branch) hold the previous version's bytes, end at 512 KiB or 3 MiB and
were taken within 11 ms of the change's start, which a read that overlaps the change can return; 12 runs do not say
whether devel does this less often. The forced case is unchanged: zeros at chunk 8 in 9 of 9 files on both builds. Section 8 above
this paragraph describes the tree without `c48dfcaf7`. The runs do not show that no other cause of a refused record
remains.

## 9. Other checks

- fcstor004, `dd8dd2716`, gcc 11.5, Python 3.9.25: build with no compiler warning that devel `a1898c463` does not also
  give; 15 report-path unit tests PASS (`k188_written_end`, `k201_ordered_size`, `k122_report_loop`,
  `report_retry_eof`, `report_units_fast`, `k171_unit_gate`, `k171_held_unit_deadline`, `k38_report_bound`,
  `pub_units`, `append_prepared`, `pressure_cohort`, `report_pressure`, `report_resolved_retry`, `report_span_base`,
  `k38_stale_span_replay`); `py_compile` of the changed tests and scripts; `k171_unit_gate` and `k122_report_loop`
  with `EFS_TEST_TSAN=1`: PASS, no ThreadSanitizer warning.
- Mac: the tests that compile parts of `write.c` PASS, except `test_meta_flush_batch`, which fails to compile on devel
  `a1898c463` too (`pthread_condattr_setclock` under `-std=c99`), and `test_u1_flush_direct_mounted`, which needs
  arguments and a built tree (not run). `make docs-check` and `tests/test_make_test_recipe.py` (budgeted gate 1674 s of 1750 s): PASS.
- `make test`: not run on `dd8dd2716`. Run at `42cb83e9d`: 731 commands, 0 failures, 3 not run for host limits;
  that run had no socket filter, so its test daemons may have listened on ephemeral loopback ports outside the host's
  range (not checked).
- `make test` at `a123c9478` (fcstor004, gcc 11, Python 3.9.25, no-IP-socket seccomp filter, 8 jobs): 734 commands, 18
  failed and 4 not run for host limits, all 18 on refused sockets; `test_k201_ordered_size` PASS; the same 10 compiler
  warnings as devel `510e9a496`. Reruns of the 18: 13 PASS in a private network namespace, 4 mounted PASS with
  listeners 18200 to 18209; `test_declaration_gate` fails in the namespace at `server_accept` of its RDMA path 3 of 3
  on the branch and on devel, **NOTRUN** outside it.
- Merged tree `580272043` (devel `08e7fd97e`), fcstor004, Nov 29: build with 10 compiler warnings, as many as the
  devel tree's traced build; the 15 report-path unit tests above PASS; `test_k201_mounted` (5 s),
  `test_k201_forced_unmount` (35 s) and `test_k190_swept_base_live` (17 s) PASS. `make test`: **NOTRUN** on this tree.

## 10. After merging devel `510e9a496`, and the review fixes (Nov 29)

Merged head `26c048a73` against devel `510e9a496` (fcstor004, `mlx5_0`): both build with the same 7 compiler
warnings; 16 report-path unit tests and `k171_unit_gate`, `k122_report_loop` under ThreadSanitizer PASS.
`tests/test_k201_mounted.py`: branch 18 of 18 started 6 at once (5.5 to 7.8 s) and 3 of 3 alone (6.2 to 7.0 s); devel
FAIL 3 of 3 in `new`, `killed` and `rewrite`, PASS in `overwrite` and `hole`.

Nothing failing, 5 runs per case and build, alternating, one at a time. No `write()`, `fsync()` or `close()` error and
no `report-pressure`, `report-admission timeout` or `report-sync-fail` line in the 46 runs of this table and the next:

| Case | Median MiB/s devel / branch | Longest `write()` s | `st_size` still to appear before `close()`, MiB | Longest `fsync()` s |
|---|---|---|---|---|
| `seq` | 173 / 167 | 0.16–1.29 / 0.25–2.40 | 153–176 / 198–229 | - |
| `header` | 159 / 163 | 0.26–1.52 / 0.26–2.50 | 160–166 / 210–227 | - |
| `twoends` | 147 / 137 | 0.81–1.44 / 0.86–2.33 | 1–80 / 9–75 | 1.37 / 2.34 |
| `backwards` | 146 / 144 | 1.38–1.53 / 1.29–1.46 | 0 / 0 | 2.23 / 1.48 |
| `stall` (chunk 3 held until the fault's 8 s end, 3 runs) | 145 / 105 | 0.29–2.42 / **6.66–6.73** | 83–99 / 213–229 | - |

| Full store, one run: zero 128 KiB blocks below the size | devel | Branch |
|---|---|---|
| `full4` | 0 | 0 |
| `seqfar` | 0 (far write accepted) | 0 (far write refused) |
| `farfirst` | 160 | 176 |
| `multi6-w2` | 0, 0 | 0, 0 |
| `overwrite` | 48 old blocks, `close()` `EIO` | 48 old blocks, `close()` `ENOSPC` |

An independent reading of `0586cc53b` found five things, fixed or answered as follows (`d63d917d2`, unit cases
`62034dc10`; each new unit case fails on the code without the fix). `B1` is section 12.

| Finding | Call and condition | What a caller got | Now |
|---|---|---|---|
| a granted `O_APPEND` end still owed was sent past the cut | `stat()` on a second mount, after a `REPORT` taken in part | a size over unstored bytes | the owed end passes the cut no more than the claim does, and stays owed |
| a reply that arrived after this mount's truncate raised the published size again | later `REPORT`s of that file | the rule switched off below the old size | raised only if no truncate or new content epoch followed the send |
| two per-chunk "stored up to" marks survived a rewrite of the cache slot | `REPORT` of a rewritten chunk | by reading, a claim over bytes not stored | reset with the slot |
| a landed store below the cut asks for no `REPORT` | `stat()` on a second mount, writer idle | the shorter size until the writer's next `write()`, `fsync()`, `close()` or unmount; devel leaves its own unpublished records the same way (section 7) | **not changed** (needs a new kick in the report loop) |
| a record dropped after a writeback error is not noted as lost | `stat()` on a second mount after the error | later bytes may publish past it; the writer gets `EIO` | changed after this table: noted, and what lies past it discarded (section 15) |

## 11. Chunks a plain sequential write leaves unstored until a later call

[`lost_kick.py`](../../../scripts/evidence/k201/lost_kick.py), nothing faulted: 64 chunks per new file in 1 MiB
`write()`s; counted are the chunks with no `PUT` record 2 s after the last `write()`, before `close()` (all are stored
by `close()`; no error).

| Build | Writers | Buffer | Chunks unstored | Files with one |
|---|---|---|---|---|
| devel `510e9a496` | 1 | page-aligned | 23 and 61 of 19,200 (two runs) | 21 and 25 of 300 |
| devel | 4 | page-aligned | 0 of 25,600 | 0 of 400 |
| branch `62034dc10` | 1 | page-aligned | 41 of 19,200 | 30 of 300 |
| devel | 1 | not page-aligned | 309 of 2,560, 304 of them the last chunk of a `write()` (320 such) | 38 of 40 |
| devel, same script before the buffer option | 1 and 4 | not page-aligned | 2,291 and 2,281 of 19,200; 800 of 25,600 | 288, 286 of 300; 101 of 400 |

- Two causes, the first the common one. By reading, a buffer that does not start on a page reaches the client as two
  requests per 1 MiB `write()`; the chunk split between them has, in a new file, no base, no request to flush it is
  made, and the background flusher skips such chunks. It waits for `fsync()`, `close()` or another path that stores
  dirty chunks (16 of the 320 had been stored within the 2 s; by which path was not traced). The second is rare (the
  aligned rows): by reading, the flusher's sweep clears its count of pending requests when it finds nothing, and
  drops one that arrived meanwhile.
- POSIX: before that later call another client has not got those bytes. On devel a size published past such a chunk
  reads as zeros there (the K201 defect; not read back in these runs); on the branch the file is shorter, because the
  size stops before the first such chunk.

## 12. `close()` returns `EIO` beside a writer at lower offsets (without K171's gate; with it, section 16)

Healthy cluster, one new file, two threads of one mount: one writes 64 KiB `write()`s forward from offset 0, the other
from 1.5 GiB; meanwhile the second thread's `fsync()` or `close()` (on a duplicate descriptor) every 0.5 s
(`repro.py twoends64`, `twoends64-close`; fcstor004, `mlx5_0`).

| Case | devel `510e9a496` | Branch `62034dc10` |
|---|---|---|
| `fsync()` | 3 runs, every call returned 0 | `26c048a73`: 3 runs, every call 0; `62034dc10`: 3 runs, every call 0 |
| `close()` | 3 runs, 28 calls, all 0 | 3 runs: **1 `EIO` in 27 calls**; traced copy, 10 runs: **1 in 90** |

- `write()` returned inside the `fsync()` periods about 10 times per run and inside the `close()` periods over 30,000
  times: Linux holds writes of the file off during `fsync()`, not during `close()`. So only `close()` met the case.
- The failed call, traced ([`held_rounds.py`](../../../scripts/evidence/k201/held_rounds.py)): the report loop ran its
  **16 rounds**, each ending with the caller's records still held behind a byte the other thread had written and not
  yet stored, and gave up after 1.4 s (`report-sync-fail stage=report-retry rc=-13`). A local file system returns 0.
  All bytes were stored by the end of the run (final size complete); the application is told otherwise.
- Not fixed here: the fix is a gate on new writes of the file while a round holds records (K171's code, not on devel
  at this head).

**The gate test** [`tests/test_k201_twoends.py`](../../../tests/test_k201_twoends.py) (`test-long`): the same shape,
768 MiB per writer, `close()` calls of a duplicate descriptor one after the other until the first writer ends, then a
second mount reads every byte. It fails on this branch only in some runs, so **a pass is not proof**. Runs that failed,
each with one `close()` returning `EIO` after 3.5 to 5.3 s; one at a time, fcstor004, auto transport, `a123c9478`
against devel `510e9a496`:

| Shape | Branch | devel |
|---|---|---|
| one writer from 0, no pause between `close()` calls (the test's default; 7 or 8 calls per run) | 2 of 5 | 0 of 5 |
| the same, 0.05 s pause (3 to 7 calls) | 0 of 5 | 0 of 5 |
| the same, 0.5 s pause (4 to 6 calls) | 2 of 5 | 0 of 5 |
| 2, 4 or 8 writers below 1 GiB (256, 192, 96 MiB each, no pause; 2 to 5 calls per run) | 0 of 15 | 0 of 15 |

The environment variables `K201_TWOENDS_MB`, `K201_TWOENDS_LOW` and `K201_TWOENDS_PERIOD` select the shapes.

On the merged tree (`580272043`), default shape: alone 1 of 5 runs failed (`close()` `EIO` after 5.1 s; 17.3 to
21.3 s per run, 6 to 8 calls); 6 copies at once, 3 rounds, 1 of 18 failed (`EIO` after 23.8 s; 72.2 to 90.6 s per run).
Both failed runs' mount logs end the call `report-sync-fail stage=report-retry rc=-13` (after 5.1 and 23.8 s).
Devel `08e7fd97e`, the same test, 6 copies at once, 3 rounds: 18 of 18 passed, 66.0 to 92.0 s per run.
Budget row 115 s, 2 slots (1.25 times 90.6 s); the budgeted gate becomes 1715 of 1750 s. **With this test the branch's
`make test-long` fails in some runs until the gate on new writes is called.**

**`ftruncate()` beside a lower writer** ([`ftruncate_beside.py`](../../../scripts/evidence/k201/ftruncate_beside.py)):
the same two writers, 64 MiB each, one `ftruncate()` after the other in place of `close()`; `580272043` against devel
`08e7fd97e`, fcstor004, TCP, 3 runs per mode and build, one at a time. `ahead` sets the size 1 MiB past the lower
writer's end, `behind` half way back into it, `zero` 0.

| Mode | Calls per run, a2 / devel | Longest call s, a2 / devel | Result, both builds |
|---|---|---|---|
| `ahead` | 918–1,025 / 1,023–1,024 | 3.83–3.90 / 3.83–3.88 | every call 0, no `write()` error, `close()` 0; the 1,024 blocks per run that had to survive read back |
| `behind` | 999–1,025 / 1,022–1,026 | 3.85–3.92 / 3.90–4.88 | every call 0, no error; almost no block had to survive (each call cuts the writer's range) |
| `zero` | 1,016–1,024 / 1,008–1,025 | 0.01–0.35 / 0.01–1.56 | as `behind` |

- 18 runs, no `EBUSY`. Runs this few do not show it cannot happen. Calls whose trace shows a one-file `REPORT`
  claiming less than 1 GiB occur on devel too, so they do not show how often a2 held records during a call.
- 768 MiB per writer was tried first and stopped: the lower writer was at about 280 MiB after 440 s on a2.

**With K171's gate on new writes** (trial merge, not committed to this branch: `c721b52a2` with
`claude/k171-close-deadline-75ee53` at `2ee514e14`, and the call `unit_gate_cut` in `report_cut_files` for a round that
holds records of the file past a cut below its lost byte; local branch head `492f94578`, before section 15's discard of
a whole `write()`; fcstor004, `mlx5_0`, against devel `08e7fd97e`):

| Test | Trial merge | devel |
|---|---|---|
| `test_k201_mounted.py`, its rewrite of the unkicked chunk removed (K171 kicks an idle writer's chunk) | 20 of 20 alone, 5.2 to 8.2 s; 12 of 12 six at once, 6.7 to 8.6 s | - |
| the same test on `580272043`, which has no such kick (control) | 0 of 5: size 0 after the release, writer idle, 13.2 to 14.8 s | - |
| `test_k201_twoends.py` alone | 20 of 20, 16.9 to 26.1 s | 20 of 20, 18.0 to 23.8 s |
| the same, 4 rounds of 6 copies at once | 24 of 24, 85.3 to 99.7 s | 24 of 24, 85.6 to 98.5 s |

`ftruncate_beside.py` on the trial merge, TCP, 64 MiB, 3 runs per mode: 9 of 9 runs, every call 0, no `write()` error,
`close()` 0, 0 wrong blocks; `ahead` 1,005 to 1,024 calls, longest 3.96 to 4.23 s; `behind` 1,001 to 1,029, 3.85 to
4.07 s; `zero` 998 to 1,025, 0.01 to 0.76 s. `efs-fuse` `816371d69887`, `efsd` `e82d1f6b5ae7`, faults `52b819268c58`.
These runs are to be repeated on a devel that holds K171; the slowest run is 15 s under the test's 115 s budget.

## 13. A real silent or slow member: what `write()` returns, a2 and devel (Nov 29)

No fault in the client: the unmodified `efs-fuse` of `62034dc10` (a2) and of devel `510e9a496`, three members on one
host, one mount, writers `f` (from offset 0) and `g` (from 64 MiB), 1 MiB `write()`s, a 40 s window opening 3 s after
the writers start. `member`: member 3 is stopped (`SIGSTOP`). `slowput`: member 3 sleeps 40 s before it serves any
fragment `PUT` received in the window (`EFS_FAULT_DEST_FILE`, fault `efsd`; each run logged the delayed requests).
`stall_long.py`; RDMA is `mlx5_0` over 127.0.0.1; transport confirmed in the mount and member logs. 3 runs per cell,
then more in the `slowput` cells (TCP 10 per build, RDMA 9), builds alternating. In all 50 runs the later `fsync()` and
`close()` of both files returned 0 and a fresh mount read no wrong MiB (first 64 MiB and every 16th) and no short
size. (One devel TCP run, its 5th, lost its exit status when its driver was stopped; its result line is complete.)

| Cell | Build | Runs with an errno | Calls that failed (file, errno, seconds) | Longest `write()` of each run, s |
|---|---|---|---|---|
| TCP `member` | a2 | 0 of 3 | none | 6.7, 7.7, 8.1 |
| TCP `member` | devel | 0 of 3 | none | 6.8, 7.4, 7.8 |
| RDMA `member` | a2 | 1 of 3 | run 3: `f` and `g` `EAGAIN` 30.3, 30.2 | 7.2, 7.1, 30.3 |
| RDMA `member` | devel | **3 of 3** | run 1: `g` `EAGAIN` 30.0; runs 2 and 3: `f` and `g` `EAGAIN` 30.0 to 30.2 | 30.1, 30.1, 30.2 |
| TCP `slowput` | a2 | 4 of 10 | runs 1, 2, 7: `g` `EAGAIN` 30.0 to 30.5; run 9: `f` 30.0, `g` 40.2 | 40.3, 30.0, 40.7, 24.0, 38.7, 40.4, 40.7, 30.7, 40.2, 41.1 |
| TCP `slowput` | devel | 4 of 10 | run 4: `f` `EAGAIN` 30.0; run 5: `g` 30.0; runs 6, 9: `f` and `g` 30.0 to 30.6 | 29.0, 29.1, 36.4, 37.9, 40.1, 30.6, 40.8, 30.5, 30.2, 32.3 |
| RDMA `slowput` | a2 | 4 of 9 | run 1: `f` `EAGAIN` 30.0; run 3: `f` 30.0, `g` 38.4; run 6: `f` and `g` 32.7; run 9: `g` 34.5 | 38.2, 38.3, 38.4, 20.7, 34.9, 32.7, 30.6, 30.1, 34.5 |
| RDMA `slowput` | devel | 6 of 9 | run 1: `f` `EAGAIN` 30.1; runs 2 to 4: `g` 30.0 to 30.1; run 8: `f` and `g` 30.0 to 30.1; run 9: `f` 40.3, `g` 30.0 | 30.1, 42.2, 30.0, 40.4, 30.7, 40.4, 34.6, 30.1, 40.3 |

- POSIX: a blocking `write()` on a regular file does not return `EAGAIN`; a local file system returns the count. The
  failed call stored nothing that was read back wrong.
- Some `write()`s lasted longer than 30 s (up to 42.2 s) and returned the full count, on both builds.
- Over all three-member runs, 25 per build: a2 had an errno in 9, devel in 13. **In no cell did a2 fail more often than
  devel.** After 3 runs TCP `slowput` read 2 of 3 against 0 of 3; with 10 runs it is 4 against 4. Runs this few give no
  rate.
- The mount logs of the failing runs among the first 3 per cell show `dcache-pressure ... failed=body`,
  `write-pressure-exhausted` and `write-admission-fail stage=buffer rc=-11`: the cache's body budget, on both builds.
- With one member's `PUT`s 40 s late, the writers usually made almost no progress during the window on either build,
  although two of three members answered: 0 to 2 MiB per file accepted during it (about 120 MiB in a few runs, seen on
  both builds). With a stopped member on TCP, 3.0 to 3.4 GiB per file were accepted during the window.

**Six members, two of them 40 s late** (`slowput2`: members 5 and 6 both logged delayed `PUT`s), TCP and RDMA, same
builds, 3 runs per transport and build, 12 runs: **no errno on either build**, longest `write()` of a run 8.9 to 9.5 s,
1.0 to 1.5 GiB per file accepted during the window, later `fsync()` and `close()` 0, read-back correct. No chunk took
longer than 9.3 s to be stored (below), so these runs show no chunk held by two late members; how the writes got
past them (placement or retry) was not traced.

**How long a chunk stayed unstored in these runs** ([`stall_chunktime.py`](../../../scripts/evidence/k201/stall_chunktime.py):
from the first snapshot of a chunk to its stored record, in the mount's trace; longest per run, s). It includes every
`PUT` attempt and the waits between them, so **how long one attempt lasted is not measured**.

| Cell | a2 | devel |
|---|---|---|
| TCP `member` | 6.4, 7.3, 7.6 | 6.4, 7.4, 7.3 |
| RDMA `member` | 7.1, 7.0, 30.2 | 30.4, 30.3, 30.2 |
| TCP `slowput` | 40.3, 30.0, 40.2, 16.0, 40.2, 40.4, 40.3, 30.0, 40.4, 36.1 | 24.1, 20.1, 37.7, 30.0, 40.4, 40.2, 40.1, 41.8, 40.3, 20.2 |
| RDMA `slowput` | 41.0, 40.6, 40.5, 20.3, 36.4, 28.5, 40.7, 40.8, 40.6 | 40.5, 37.9, 40.5, 40.6, 42.1, 41.0, 34.0, 41.1, 40.6 |
| six members, both transports | 8.5 to 9.3 | 8.4 to 8.9 |

With an unmodified client a chunk can so stay unstored for the whole 40 s window, on TCP too.

### The same cells on `4883aa186`, with the discard of section 15

`4883aa186` (devel `3244243f0` merged) against that devel, fcstor004, `mlx5_0`, K205's
[`run_stall.sh`](../../../scripts/evidence/k205b/run_stall.sh), builds alternating, one cluster at a time. The host was
not idle (another workstream's runs, load about 9).

| Mode | Runs per build | Runs with `EAGAIN` from a `write()`, branch / devel | Short count only, branch / devel | Neither, branch / devel |
|---|---|---|---|---|
| `member` (stopped) | 12 | 0 / 0 | 0 / 0 | 12 / 12 |
| `slowput` | 9 | 6 / 3 | 2 / 6 | 1 / 0 |
| `slowput2` (six members) | 3 | 0 / 0 | 0 / 0 | 3 / 3 |

A short count was 1,048,528 of 1,048,576 bytes after about 30 s. In all 48 runs each later `fsync()` and `close()`
returned 0, the read-back had no wrong block and the size was right. A local file system returns the full count. A run
has errno or short on 8 of 9 against 9 of 9; `EAGAIN` came in more branch runs (6 against 3), which 9 runs do not
separate from chance. K205b's acceptance covers the stopped member, not the slow one. Binaries `efs-fuse` /
faults `efsd`: branch `a3f3db89d52a` / `92424d6ebc15`, devel `1f5bd2a7f6f0` / `306408469fb9`.

## 14. `fsync()` and `close()` during a one-chunk stall, a2 and devel (Nov 29)

The two writers of section 6 each write 128 MiB (`f` from offset 0, `g` from 64 MiB, so `g` never touches the held
chunk) and then make no further `write()`. One second after the first attempt to store `f`'s chunk 400 is held, two
threads call the same operation at once, one on `f` and one on `g`; the hold ends 10 s or 40 s after it began.
`short`: the held attempt ends after 8 s and is retried; `long`: it ends only at its caller's deadline (whether an
unmodified client holds one attempt that long is not measured, section 13). `stall_sync.py`, a2 `62034dc10` against
devel `510e9a496`, `mlx5_0`, 3 runs per cell, 48 runs. In all of them every `write()` returned the full count (longest 2.6 s), every `fsync()` and
`close()` made after the release returned 0, and a fresh mount read every MiB and the full size.

| Attempt, release | Call | `f`: a2 / devel | `g`: a2 / devel |
|---|---|---|---|
| short, 10 s | `fsync()` | 0 (8.8 to 8.9 s) / 0 (8.2 to 9.0 s) | 0 (0.4 to 6.9 s) / 0 (0.4 to 7.0 s) |
| short, 10 s | `close()` | 0 (8.0 to 9.0 s) / 0 (8.8 to 9.0 s) | 0 (0.4 to 6.8 s) / 0 (6.8 to 7.0 s) |
| short, 40 s | `fsync()` | **`EIO` 3 of 3** (14.2 to 14.9 s) / **`EIO` 3 of 3** (13.3 to 14.9 s) | 0 (0.3 to 6.9 s) / 0 (0.2 to 6.9 s) |
| short, 40 s | `close()` | **`EIO` 3 of 3** (14.8 to 15.0 s) / **`EIO` 3 of 3** (13.3 to 14.9 s) | 0 (0.3 to 6.9 s) / 0 (5.3 to 6.9 s) |
| long, 10 s | `fsync()` | 0 (8.1 to 8.8 s) / 0 (7.3 to 7.5 s) | 0 (0.3 to 8.8 s) / 0 (7.3 to 7.5 s) |
| long, 10 s | `close()` | 0 (7.4 to 8.9 s) / 0 (7.5 to 9.0 s) | 0 (0.2 to 0.3 s) / 0 (7.5 to 9.0 s) |
| long, 40 s | `fsync()` | **`EIO` 3 of 3** (30.0 s) / **`EIO` 3 of 3** (30.0 s) | **`EIO` 3 of 3** (30.0 s) / 0 (0.2 to 0.4 s) |
| long, 40 s | `close()` | **`EIO` 3 of 3** (30.0 s) / **`EIO` 3 of 3** (30.0 s) | **`EIO` 1 of 3** / **`EIO` 2 of 3** (30.0 s) |

- `f`: a file with a chunk that cannot be stored fails `fsync()` and `close()` with `EIO` on both builds once the stall
  outlasts the call. A local file system has no such wait; the data was stored after the release.
- `g`'s call either returns within 0.5 s or waits behind the held attempt, on both builds: it waited in 12 of 24 runs
  on a2 and 17 of 24 on devel (long: 6 of 12 and 8 of 12). With short attempts every one of them returned 0. With the
  long attempt and the 40 s release **every one that waited returned `EIO` at 30 s, on both builds** (a2 4 of 6 calls,
  all three `fsync()`s and one `close()`; devel 2 of 6, both `close()`s). So the `fsync()` 3-against-0 and `close()`
  1-against-2 in the table are which calls happened to wait; these runs show no difference between the builds for `g`.
  In the two a2 runs whose mount logs were read, `g`'s own flush ended `dcache-flush-fail stage=put-window rc=-13`.
  Why a call waits was not traced.

## 15. A chunk given up: its `write()` and the bytes past it are discarded (S4b)

The mount **gives a chunk up** when it stops trying to store bytes it accepted: `report-stuck` (the servers refuse the
record again and again), `report-span-lost` (no stored object the record can be rebuilt from), or the forced unmount's
discard on a full store. Before this change `report-stuck` and `report-span-lost` recorded nothing, so a later chunk
could be published past the lost one (section 10, last finding). Two earlier forms were not committed: holding what lies
past the lost byte left cached bytes nothing could publish; discarding only those bytes published the lower part of a
`write()` over several chunks whose rest never arrives. The coordinator ruled for neither.

Rule: **a `write()` that holds a given-up chunk is discarded whole**, in every position. The **lost byte** is the start
of the first chunk of that `write()` (a single-chunk `write()`: the given-up chunk's start; at the forced unmount, the
end of that chunk's already stored part), but not below the published size; accepted bytes past it are discarded too. In POSIX terms: after a failed writeback the writer
is told `EIO`; the failed `write()` and what it wrote past it and had not synced are discarded; `read()` on that mount
then returns what the servers hold. A local file system may do that after a writeback error. "A `write()`" is one request
to the mount: at most the `max_write` agreed at mount time; a longer system call arrives as several requests, each on its
own. `write()`s that share a chunk and are not yet published count as one.

| The given-up `write()` lies | What every mount reads | Size | `write()`, `fsync()`, `close()` afterwards |
|---|---|---|---|
| wholly past the published size | none of it | ends at or before its first byte | -1 `EIO` until a truncate to or below that byte |
| across the published size | none of it: chunks below keep their old bytes, chunks past are absent | unchanged | -1 `EIO` until a truncate to or below the published size |
| wholly at or below the published size | none of it: the old bytes | unchanged | -1 `EIO` **until unmount**, as devel; a truncate succeeds and does not end it |

The last row holds for the writer's mount only since [K217](k217-dropped-read-20261130.md) (Nov 30): before it that
mount kept returning the given-up bytes, since the chunk kept its cached body. With an earlier `PUT` of the chunk
still in flight at the give-up it holds from the end of that `PUT`.

| Call | Condition | devel (by reading) | This build | Stored data |
|---|---|---|---|---|
| `write()` | any offset of the file, any descriptor, after the give-up | -1 `EIO` until unmount | -1 `EIO`, until the truncate above where there is one | nothing accepted |
| `fsync()`, `close()` | every descriptor open at the give-up | `EIO` | `EIO`; none returns 0 while the error stands. After the truncate, a descriptor that was not yet told gets `EIO` once, one that was gets 0 | nothing of the discarded bytes |
| `fsync()`, `close()` | of a `write()` that shares the dead `write()`'s unit, or that stored into one of its chunks before the discard | - | `EIO`; its `write()` had returned the count | discarded with the chunk |
| `write()` that raced the give-up | accepted past the lost byte | published later | discarded by the next `REPORT`; the following `fsync()`/`close()` returns `EIO` | not stored |
| `stat()`, `read()` | this mount and any other | size past the lost byte once later chunks are published: zeros at the lost chunk | as the first table | chunks of the dead `write()` and past the byte are not published |
| `ftruncate()`, `truncate()`, `open(O_TRUNC)` | this mount, new size at or below the lost byte | 0; `write()` stays `EIO` | 0, and the error ends: `write()`, `fsync()`, `close()` work, another mount reads the new bytes | as truncated |
| `ftruncate()` as above | while a chunk of the dead `write()` still has its `PUT` in flight | - | 0; the chunk is discarded when it lands, and one more `fsync()`/`close()` returns `EIO` (unit only) | never published |
| `write()` into such a chunk's range, one chunk or several | after that truncate, before it landed | - | the mount publishes the file first and then accepts it; by reading `EBUSY` after 8 such rounds, or the errno of that publication (unit only) | as written |

- **Nothing else clears the lost byte.** A rewrite of the lost chunk cannot happen (`write()` is refused). By reading:
  a truncate to a larger size and a truncate by another mount do not clear it. Without one, the size and what `read()`
  returns stay as above until unmount.
- **devel's writeback error lasts until unmount** (by reading: it is resolved only when a stalled chunk later
  publishes), on `write()` and on `fsync()`/`close()` of every descriptor, later ones included. A loss wholly at or
  below the published size keeps exactly that; it also stays if a later loss in the same file is truncated away.
- **Which cached chunks go:** every chunk of the dead `write()`'s unit, the ones the `REPORT` carried, and every other
  cached chunk of the file that starts at or past the lost byte with accepted bytes (written but never put). One whose
  `PUT` is in flight goes with the `REPORT` its landing asks for. The mount's record of each discarded chunk's place is
  forgotten and asked for again, so its own `read()` returns the servers' bytes.
- **Not discarded:** (a) a record given up while newer accepted bytes of the same chunk are still to be stored: no lost
  byte is recorded and its `write()` stays whole; (b) no memory for the per-file note: nothing past it is discarded and
  no file's size grows until unmount (as before, by reading, not run); (c) an entry owned by an append writer state (the
  mounted client creates none, by reading).
- **Case (a) in POSIX terms.** `write()` of bytes A to a chunk; while A's record is being refused, `write()` of bytes B
  to the same chunk; A is given up. Every `fsync()`, `close()` and later `write()` of the file returns `EIO` until
  unmount; no truncate ends it. Another mount sees a size that stops before B until B is stored and a `REPORT` of the
  file follows (a landed store does not ask for one by itself, section 10); then it reads the chunk (by reading, B's `PUT` carries
  the entry's written ranges, A's among them; not run on a mount). If B is given up too, the chunk is the given-up one.
  Unit cases `abandoned-newer`, `abandoned-newer-flying`, `abandoned-newer-too`.
- **Log:** one line per file and `REPORT` that discards:
  `report-drop ino=… lost=… chunks=… bytes=… kept=…: of a given-up write, discarded; writeback error`; `lost=-1` when no
  byte is recorded. A discarded chunk keeps no cached copy; `kept` counts entries still cached.

**Mounted** (`tests/test_k201_mounted.py dropped`, new `test-long` row): one `write()` with one chunk given up by
`EFS_FAULT_GIVE_UP` in `tests/faults/fullwait-client` (the same three calls as `report-stuck`; the servers' refusal
itself is not forced). Four rounds write chunks 1 to 6 of a file stored up to chunk 1 and give up chunk 2 (the
`write()` lies across the published size), ending in `ftruncate()`, `O_TRUNC`, `unlink()` and `rename()` over the file.
The fifth, `below`, overwrites chunks 1 and 2 of a file stored up to chunk 3 and gives up chunk 1.

| Call, in order | Returns |
|---|---|
| the first call after the `write()`, which runs the `REPORT` that gives up and discards: `fsync()`; in the `O_TRUNC` round `close()` | -1 `EIO` |
| `fsync()` on the writing and on a second descriptor, `write()`, `close()`, `fsync()` and `close()` on a descriptor opened afterwards | -1 `EIO`, all six |
| `fstat()` on a descriptor whose `close()` returned `EIO` | -1 `EBADF`: released |
| `read()` on a second mount and, except in the `ftruncate()` round, on the writer's open descriptor | the bytes stored before the `write()`, old chunk 1 included; the old size; one `report-drop` line (6 chunks; `below`: 2), `kept=0` |
| `ftruncate()` or `O_TRUNC`; then a half chunk `write()` and `fsync()` | 0; both mounts read it. A descriptor open at the drop that never asked gets `EIO` once |
| `ftruncate()` round, before that: 1,000 bytes, then all 128 KiB, into discarded chunk 1, whose row the writer has not asked for since the drop; `fsync()` after each | 0 each; both mounts read the new bytes over the old chunk |
| `unlink()` of the file; `rename()` of another file over it | 0; the second mount sees `ENOENT`, or the other file's bytes. The three old descriptors' `close()` returns `EIO` and releases them |
| `below`: `ftruncate()` to one chunk; then `write()`, `fsync()` | 0, the second mount sees one old chunk; both -1 `EIO`; every `close()` `EIO` and releases |

A `REPORT` that only discarded returns success to the report loop; the caller's `EIO` comes from the writeback error.

**Unit** (`tests/test_k201_ordered_size.py`, plain, ThreadSanitizer and AddressSanitizer): the `write()` wholly past,
across and wholly below the published size; two units merged by a later `write()` beside a separate one; one still being
copied; one no record of the `REPORT` names; one given up after the `REPORT` was framed; a `PUT` in flight across a
truncate; the forced unmount's discard of a unit; and the discard cases of single chunks (in flight, never put, no cached
entry, newer bytes, below the published size). `tests/test_pub_units.py`: no `REPORT` carries or retires a dead unit, a
`write()` of one chunk or several does not join one while a chunk of it is unpublished. Mutants
([`drop_mutants.py`](../../../scripts/evidence/k201/drop_mutants.py), changes in `write.c`, `ops.c` and
`wb_recovery.h`): 41 of 41 caught at `abfbc4757`.

**The forced unmount inside a `write()` over several chunks** is the forced-unmount test (section 2: 1 MiB `write()`s).
All 23 runs on each of the builds of `f3737a89b`, `abfbc4757` and `99705f4c5` (the `REPORT` change below) pass. The drop
line of the mount log reads `lost=1048576`, the first byte of the `write()` that holds the held chunk, in all but one run:

| Call of the application, the one odd run (`abfbc4757`) | Returned |
|---|---|
| 1 MiB `write()`s forward | the count for 221,249,536 bytes in all, then -1 `ENOSPC` |
| `close()` | -1 `ENOSPC` |
| `fusermount3 -u` | 0 |
| fresh mount: `stat()`, then `read()` of everything below the size | size 1,048,576; every byte as written |

There the drop line reads `lost=5242880`: the discard takes only chunks with no `PUT` in flight (chunk 11's was in
flight), so the held `write()` was not given up. Its cached chunks held the claim below it until the process ended.

**A discard beside a `REPORT`** (found by reading while looking at that run; not reproduced on a mount). A `REPORT`
read the lost byte before it walked the cache. A chunk discarded between the two was in neither: the walk found nothing
to hold there, so the claim could pass it, and after a remount `read()` there would return zeros, which no local file
system does. The order dates from a2's first form (`62034dc10`). Now the byte is read again after the walk and the
claim is at or below both readings (`report_cut_files`), so no claim is higher than before. No lock is added or held
longer: a discard records its byte while it holds the entry's slot lock and before that lock lets the walk see the
entry as clean, and the walk reads each entry under the same lock, so a walk that finds the entry gone is followed by a
reading that has the byte. The first reading stays for a byte that this mount's `ftruncate()` clears during the walk.
Unit cases `discard-beside-walk` and `noted-after-walk` (both fail on the earlier order) and `cleared-beside-walk`;
two more mutants, 43 of 43 caught.

On `abfbc4757`, fcstor004: `dropped` 20 of 20 alone (4.5 to 6.1 s) and 24 of 24 six at once (4.9 to 7.7 s);
`test_k201_mounted.py` 5 of 5 (5.6 to 6.5 s); the forced-unmount test 5 alone and 18 six at once (34.2 to 37.0 s). The
budget row of `dropped` is 10 s (budgeted gate 1716 of 1750 s). `close()` beside a writer (section 12) failed in 3 of 5
runs on the build of `f3737a89b`, each `report-sync-fail stage=report-retry rc=-13`, no drop line.
`make test` on `abfbc4757` under a filter that refuses IP sockets: 735 run, 20 failed, 4 NOTRUN: 19 open IP sockets;
`test_env_inventory.py` was a real failure (this section's fault hook had no entry in `settings.md`; added).
`sanitizer_check.sh` ThreadSanitizer and AddressSanitizer entries `k122_report_loop` and `k171_unit_gate` PASS.
Unit tests on the source of `99705f4c5` (fcstor004, gcc 11.5, Python 3.9.25): `k201_ordered_size`, `pub_units`,
`k122_report_loop`, `k188_written_end`, `report_retry_eof`, `k171_unit_gate`, `report_units_fast` PASS;
`k201_ordered_size` and `pub_units` also PASS under ThreadSanitizer and AddressSanitizer. `test_pub_units.py` does not
read the sanitizer variables, so the flags were added to its compile line in a host copy (an earlier line here that it
reported nothing under either was a plain run). Not covered by `make test` on this head.
On `99705f4c5`, fcstor004: the forced-unmount test 5 alone and 18 six at once, 23 of 23, size 1,048,576 after the
fresh mount in each, drop lines all `lost=1048576` (34.3 to 37.6 s); `test_k201_mounted.py` 3 of 3 (5.5 to 7.7 s) and
`dropped` 3 of 3 (5.0 to 5.9 s). No listener outside ports 18200 to 18299.
**Not covered mounted:** the discard beside a `REPORT`, merged units, chunks no `REPORT` carried, a `PUT` in flight at the discard other than in that
run, the newer-bytes case.

### After the second review (`c280e5bd9`, `9c2e508b5`; unit only, found by reading)

An independent review by reading of `0586cc53b..24dabfb45` found no path on which `fsync()` or `close()` returns 0 for
discarded bytes. Its four findings are fixed, and one path of this change's own cut that the K190 reading found. `L` is
the lost byte; none of these was seen on a mount.

| Call | Condition | Before | Now | Stored data |
|---|---|---|---|---|
| `ftruncate(T)`, then `fsync()` | a `write()` formed after the give-up covers `L`'s chunk and starts below it at `U`; `U < T <= L` | 0, the error ends, `fsync()` 0 although `[U, T)` of that `write()` was never stored: `read()` gives zeros or older bytes | `L` becomes the larger of `U` and the published size when the `write()` is discarded. `U` at or above the published size: that truncate returns 0 and the error stands until one at or below `U`. `U` below it: closed only down to the published size, a `T` in `(U, published size]` still ends the error although `[U, T)` of that `write()` was never stored (every descriptor open then is told `EIO` once, by reading) | the claim is at or below the new `L` |
| `fsync()` | a chunk below `L` whose discard was ordered still has newer bytes or a `PUT` in flight | it lost its request to be published: a stored object nobody reported or discarded | asked for again; a sync may run one more `REPORT` round (by reading it ends) | published or discarded by a later round |
| same | no memory while a dead `write()`'s chunks are collected (by reading) | its held chunks were forgotten | the held ones are kept and asked for again. Its members that were not held yet have already left the `REPORT` and are neither sent nor asked for again. The error stands; the `write()` stays discarded | those members stay cached, unpublished |
| `ftruncate(T <= L)` | it runs between the recording of a lost byte and the counting of its error | `EIO` until unmount, no truncate ends it | the error ends at the count | none |
| `read()` after a later `ftruncate()` upward or far `pwrite()`, writer dead | two stores of one chunk in flight and the older one lands last but one: small sequential `write()`s or appends with background flushing | a `REPORT` published a stored chunk reaching past the size it claimed: those bytes appear where D71 wants zeros | the claim covers the stored end of the chunk object the `REPORT` carries, never past it | the stored size may be higher than before, only up to that end |

- The last row raises a claim. Each stored copy now carries its own written end to the landing, so the recorded stored
  end always belongs to the recorded object. The forced unmount reads the same field: its lost byte is that end (unit
  case `stored-end`: 4096, before 100), so it discards less.
- A dead `write()` none of whose chunks records accepted bytes is discarded without lowering `L` (by reading).
- New lock order: the writeback-error lock may take the epoch lock (`write-path-map.md`, items 5 and 9).
- Unit cases `stored-end`, `unit-formed-after`, `unit-no-memory`, `held-below-byte` (and `discard-short`, whose expected
  count changed); `tests/test_wb_runtime.py`: truncate before the count, and a byte noted after it.

**A `PUT` that lands after the truncate** (the review's open question; by reading, not run, same on devel). This mount's
`ftruncate()` flushes and reports first: it waits for the `PUT`s in flight (up to 8 s), its `REPORT` discards the
chunks of a dead `write()` and those at or past `L`, and if either step fails the truncate returns the errno and the file
is not cut. Two ways stay open: a store that the background flusher starts again after the flush's one wait, and, from
kernel behaviour not checked here, a `write()` beside `open(O_TRUNC)`. Such a record landing after the truncate cleared
`L` is an ordinary record. The server answers `STALE` only for a record that carries the content epoch it was built on;
a partly written chunk merged over a place with no stored row carries none, and after `STALE` the client builds its own
bytes onto the new base and publishes them again. So a stored chunk can hold bytes past the new size; the claim stops at
this mount's cached size, and a later `ftruncate()` upward or far `pwrite()` would show them where D71 wants zeros. A
chunk of a dead `write()` is discarded in either case.

**Unit runs on `8069709ff`** (the head after devel `5ec369398` was merged; source sum `088b1591bfa53d76`; fcstor004,
gcc 11.5, Python 3.9.25): `build.log` ends 0 with 10 compiler warnings, none in a file this branch changes. The 19
harnesses this branch changes or that read the changed functions (`k201_ordered_size`, `pub_units`, `wb_runtime`,
`k122_report_loop`, `k188_written_end`, `report_retry_eof`, `k171_unit_gate`, `report_units_fast`, `client_memory`,
`fold_observation`, `k122_flush_direct`, `k170_open_flush`, `k176_flush_park`, `k38_stale_span_replay`,
`pressure_cohort`, `put_window_callers`, `u1_owned_write`, `u1_refusal_error`, `writer_fence_merge`) PASS plain, under
ThreadSanitizer and under AddressSanitizer with UndefinedBehaviorSanitizer, no report; the sanitizer flags were added
by a compiler shim, so every harness binary was instrumented. `drop_mutants.py`: 49 of 49 caught (also on the Mac).

**Mounted on the same build** (RDMA `mlx5_0`, no listener outside ports 18200 to 18299): the forced-unmount test 5
alone and 18 six at once, 23 of 23, 33.6 to 38.1 s, size 1,048,576 after the fresh mount in each;
`test_k201_mounted.py` 3 of 3 (5.8 to 7.0 s) and `dropped` 3 of 3 (4.5 to 5.9 s). The drop line reads `lost=1048576` in
22 forced-unmount runs. In the other, the shape of the odd run in the table above again: the discard took no chunk
below 79 (chunk 11's trace shows its `PUT` in flight), so the drop line reads `lost=9437184`, the first byte of chunk
79's `write()`; the `force-discard` lines for chunks 8 to 71 are the pending listing printed after the discard, and
those cached chunks held the claim below them until the process ended. `close()` returned `ENOSPC`; size and bytes after
the fresh mount were as in the other runs.

**`make test` on the same build** under a filter that refuses IP sockets (`socket(AF_INET)` and `AF_INET6` answer
`EACCES`): 739 run, 20 failed, 4 NOTRUN, 3 of them host limits (8 jobs, 91 s wall with the 30 s build). 19 failures
carry the same names as the 19 socket failures of the filtered run on `abfbc4757` (one of them,
`test_candidate_run.py`, shows only a failed script here; it passes 54 of 54 on the Mac). One was real: `scripts/gen_settings.py --check`, because the count of fault hooks in `include/efs/settings.h` had
not followed this section's new hook; fixed in `4a2aca99e` (one number printed by the settings listing). After it,
`gen_settings.py --check` passes and `test_settings_listing.py` passes on ports 18200 to 18202. `make test` was not run
again whole after it.

**Mounted client tests the filter refused**, on `c0670824d` (source sum `324dfdd7d6941d3e`), ports 18200 to 18299, one
at a time, 3 of 3 PASS each: `test_k90_unmount_enospc.py` (the gate's unmount after `ENOSPC`; 6.7 to 7.2 s),
`test_k102_removed_inode_flush.py` (4.7 to 5.4 s), `test_b6_room_claimant.py` (7.2 to 7.7 s),
`test_k38_swept_hint_live.py` (11.2 to 12.7 s), `test_k190_swept_base_live.py` (15.1 to 16.1 s) and
`test_k88_chunk_hints_live.py` (about 4 s; its driver binary built first). No listener outside the range. The other 13
filtered tests did not run on this head.

### After the third review (`5050de19c`)

A second review by reading, of the commits after `24dabfb45` (read at `c0670824d`), found one blocking item, made by the re-mark of the second
table's second row. A lost byte lies **inside** a chunk when the published size is not a multiple of 128 KiB. The given-up
chunk there keeps its cached body, so it stayed counted as unpublished and was asked for again instead of discarded.

Run: 100 bytes stored and synced; one `write()` of 200 bytes at offset 50; its record given up (the fault hook).

| Call | `f36583894` source, mounted, 3 runs | `5050de19c`, mounted, 45 runs |
|---|---|---|
| `fsync()`, `fsync()`, `close()` | -1 `EIO`, all three | -1 `EIO`, all three |
| `read()` on a second mount | size 100; bytes 50 to 99 are the failed `write()`'s (printed in the third run; the first two printed only "not the old bytes") | size 100, the stored bytes |
| `ftruncate(100)`; then `write()` at 100, `fsync()`, `close()` | 0 each; size 101 | 0 each; size 101 |
| the log | after the give-up the same `fsync()` sent the given-up object again and the servers accepted it; then one `report-drop` line | one `report-drop` line, no second send |

- On a local file system a failed writeback may leave bytes of the failed `write()`. This build's rule is that no mount
  sees any of it; the old source broke the rule and kept those bytes after the truncate ended the error.
- The review also read an endless re-mark ending in `EBUSY` or `ENOSPC`. It did not occur in the mounted run, because
  the servers accept the hook's record. A record the servers go on refusing was not run mounted; the unit case
  `pinned-byte` shows the old source asking for the chunk again and the fix discarding it in the first `REPORT`.
- The change (`report_drop_chunk`): an entry with nothing newer, whose object is committed or given up, is discarded
  although it is pinned or stalled, unless a writer or a `PUT` still holds it. No size claim changes. A chunk below the
  lost byte with an uncommitted object is asked for again as before (unit case `held-below-byte`).
- **Not closed (unit only, by reading):** with an older `PUT` of that chunk still in flight (case
  `pinned-byte-held`) it is asked for again in every round until that `PUT` ends, as a chunk past the byte already is.
  A `REPORT` in that window can name the given-up object again; the servers refused it in `report-stuck`, and would by
  reading refuse it again. Whether a sync call can spend its 16 rounds there and return `EBUSY` was not established.
- Tests the review found weak: the stored-end slice now includes the guard that stops an older `PUT` landing over a
  newer one (`stored-end`; mutant `older-put-lands`); the harness callers of the `PUT` pass a real written end and
  check it. The unit cases from `pinned-byte` on note the published size at epoch 2: `discard-beside-walk`,
  `noted-after-walk` and `cleared-beside-walk` had it ignored behind an earlier case's epoch and ran with size 0. After
  the runs below, the replay of a cached body got the same check (`fold_observation`, test only; mutant
  `body-replay-end-lost`): 58 of 58 on the Mac.
- `make docs-check` failed from `c280e5bd9` on (`wb_loss_settle` in no concern of the write path map); fixed in
  `aab44ac31`.

**Runs on `5050de19c`** (source sum `deceb1c7714d6903`; fcstor004, gcc 11.5, Python 3.9.25): build ends 0 with 10
compiler warnings, none in a file this branch changes. The 19 harnesses above and `report_span_base` PASS plain, under
ThreadSanitizer and under AddressSanitizer with UndefinedBehaviorSanitizer, no report (compiler shim, as above);
`meta_flush_batch` PASS (it fails on the Mac, also on `f36583894`). `drop_mutants.py`: 57 of 57, host and Mac.
Mounted (RDMA `mlx5_0`, no listener outside ports 18200 to 18299): forced unmount 5 alone and 18 six at once, 23 of 23,
34.3 to 36.7 s, size 1,048,576 after the fresh mount in each, every drop line `lost=1048576`;
`test_k201_mounted.py` 3 of 3 (5.9 to 6.8 s); `dropped` 10 of 10 alone (4.8 to 6.9 s) and, six at once, 35 of 35 runs
that started (4.8 to 7.8 s; budget row 10 s). One more six-at-once process did not start a cluster: no free port in its
16-port range directly after the single runs. `make test` under the socket filter: 739 run, 19 failed, 4 NOTRUN; the 19
names are those of `8069709ff` without `gen_settings.py --check`, which passes. The six mounted client tests of the
paragraph above: 3 of 3 each. `test_candidate_run.py` 54 of 54 on the Mac.

### The held window (after the third review; `8268056ed`)

The case the third subsection left open. A `write()` is given up while an older `PUT` of the same chunk is still in
flight. The cached entry stays pinned by that `PUT`, so the next `REPORT` named the given-up object again. If the
servers accept it (they accepted such a record in the mounted run above), a second mount reads part of a `write()` whose
caller got `EIO`, and its bytes past the size are stored above it, against [D71](../decisions.md).

Mounted run (`test_k201_mounted.py window`): 100 bytes stored and synced; a `write()` of all of chunk 0 whose `PUT` the
fault hook holds; 200 bytes written at 50 and stored by a `close()` of a second descriptor, which then waits for the held
`PUT`; their record given up by the fault hook (`report-stuck` itself was not provoked). A sync call waits for the held
`PUT` before it reports, so the `REPORT` of the window is a background one of every file: here the one each 4096th
`close()` of an unchanged file asks for.

| While the `PUT` is held, and after | `b8bee811b`'s `write.c`, mounted, 4 of 4 runs | `8268056ed`, mounted, 3 of 3 runs |
|---|---|---|
| the next background `REPORT` | names the given-up object, claims 100; the servers accept it | names nothing, claims 0 |
| `read()` on a second mount, `PUT` held | size 100; bytes 50 to 99 are the failed `write()`'s | size 100, the stored bytes |
| `close()` of the second descriptor, `fsync()`, after the release | -1 `EIO`, both | -1 `EIO`, both |
| `read()` on a second mount, after the release | unchanged: the failed bytes | the stored bytes |
| `ftruncate(100)`, `write()` of 200 bytes at 100, `fsync()`, `close()`; then `read()` there | 0 each; size 300, the failed bytes still at 50 to 99 | 0 each; size 300, stored and new bytes |

The unit shows the same:

| While the older `PUT` is in flight | Before (`b8bee811b`, unit) | Now |
|---|---|---|
| the chunk's record in the `REPORT` | the given-up object | none |
| the size it claims for the file | the lost byte (here the published size) | 0, or the end of the other chunks it carries; the servers' size is the same either way |
| afterwards | asked for again | asked for again; the first `REPORT` after the `PUT` ended discards the chunk and marks nothing |

- **The lower claim cannot shorten the file** (by reading). A `REPORT` raises a size and never lowers it: a lane's end
  is the larger of the stored and the claimed one (`src/meta/meta_apply/publish.c` 473), the inode row's base size is
  only raised (575), and `stat()` takes the largest (`attr.c` 125). A `REPORT` that carries no chunk record applies no
  size at all (`src/server/raft_host.c` 27837, `count == 0`).
- **Nothing stays short.** The mount remembers no lower claim: every `REPORT` computes its claims from the records it
  carries, and its record of the published size is only raised by an applied one. After this give-up `write()` is
  refused on every descriptor and every descriptor open at the give-up gets `EIO` from `fsync()` and `close()` until a
  truncate to or below the published size, so no such call reports the file complete in between. Where an object is
  published and newer bytes of the chunk are on their way (unit case `committed-flying`), the first `REPORT` after
  they landed names them and claims their written end.
- `fsync()`, `close()` and `ftruncate()` wait for the file's `PUT`s before they report again, so the window costs them
  one more of their 16 rounds (by reading `efs_dcache_flush_ino`; the loop was not run). A `PUT` slower than that
  flush's 8 s wait fails them as it did before. The flush of a whole-mount sync, which only the unmount uses, does not
  wait for another flusher's `PUT`: by reading it can use up its rounds and return `EBUSY` to the unmount's drain, which
  tries again within its own limit. Not changed here.
- The change: a published or given-up object is neither named by the record builder (`dcache_object_of`) nor awaited by
  its publication unit (`unit_chunk_state`). This also holds for a published object with a newer snapshot in flight,
  which was sent again before, and for a chunk made dirty again (below, after the fifth review);
  `efs_client_putid_owns` then answers that this client no longer owns it, so a row the servers no longer have is
  dropped from the local table.
- `dcache_pending_of`: an entry pinned only by its cached body is no longer marked dirty for want of a record. Without
  that, an object given up wholly below the published size (by reading: `report-span-lost` on a rebuild) would keep its
  entry pinned and be marked again at every `REPORT`, with nothing to end it (unit case `pinned-below`). The assertion in
  `test_report_orphan` that such a pin keeps the mark is changed.
  **Reversed by [K217](k217-dropped-read-20261130.md) (Nov 30):** such an entry is now dropped at the give-up, with its
  cached image and row (with a `PUT` of the chunk in flight, when it ends); `pinned-below` asserts that.
- **Known limit, outside K201 (coordinator, Nov 29, after the fifth review; by reading, not run).**
  - *Calls and condition:* a `write()` returned its count and its stored object is then given up, so `fsync()` and
    `close()` return `EIO`, while the same chunk also holds newer bytes: a later `write()` into it returned success
    after that object's `PUT` and before the give-up (the rounds in which `report-stuck` decides leave that time), or a
    `write()` already past the refusal check stores into it before the discard. A `write()` called after the give-up is
    refused with `EIO`.
  - *Effect:* the next `PUT` of the chunk stores and publishes the given-up bytes together with the newer ones. The
    bytes of a `write()` whose `fsync()` returned `EIO` become readable later, on every mount, because a later write
    into the same chunk was published. POSIX leaves the data unspecified after a failed `fsync()`. The bytes are stored,
    the size covers only stored bytes and no chunk row lies above the size, so D70 and D71 of
    [the decisions](../decisions.md) hold.
    **Corrected Dec 1:** not so for D71 where the published size ends inside that chunk and the given-up bytes lie past
    it with a lost byte noted: the carried record stored them above the size, and a later extend showed them. Fixed the
    same day: every `PUT` of a cached body cuts it at the lost byte first, so the limit now covers only given-up bytes
    below the published size, and the cases with no lost byte noted ([K217 tail page](k217-tail-20261201.md)).
  - *Why no small change closes it:* counting the given-up bytes as lost while newer ones exist would discard
    `write()`s that returned success. Avoiding that needs the cached image of the chunk rolled back to what it held
    before the given-up `write()`, which the cache does not keep. A check of the recorded error before a running
    `write()` stores would close only the second way in.
  - Internals: with newer bytes cached or in flight the abandon notes no lost byte; a running `write()`'s store makes a
    discardable entry dirty again, and with the lost byte inside the chunk and no publication unit holding it the record
    is carried.
- Unit cases `window`, `committed-flying`, `committed-dirty`, `uncommitted`, `unit-published-pinned`,
  `pinned-no-object`, and the marked half of `pinned-below`; `window`, `committed-flying`, `unit-published-pinned` and
  `pinned-below` fail on `b8bee811b`'s `write.c`. Eight mutants added (66 in `drop_mutants.py`).

**Runs on `8268056ed`** (source sum `366f34304448a2f6`; fcstor004, gcc 11.5, Python 3.9.25): build ends 0 with 10
compiler warnings, none in a file this branch changes. The 19 harnesses above, `report_span_base`, `report_orphan` and
`append_prepared` PASS plain, under ThreadSanitizer and under AddressSanitizer with UndefinedBehaviorSanitizer, no
report; `meta_flush_batch` PASS. `drop_mutants.py`: 66 of 66. Mounted (RDMA `mlx5_0`, no listener outside ports 18200
to 18299): forced unmount 23 of 23 (18 six at once), 33.8 to 36.9 s, size 1,048,576 in each; `test_k201_mounted.py`
3 of 3 (5.8 to 7.7 s); `dropped` 10 of 10 alone (4.8 to 6.9 s) and, six at once, 17 of 18 in a first series (one
process found no free port in its range directly after the single runs) and 18 of 18 in a second (5.2 to 7.9 s;
budget row 10 s). `make test` under the socket filter: 739 run, 19 failed, 4 NOTRUN, the same names as on
`5050de19c`. The six mounted client tests: 3 of 3 each.

The held window (RDMA `mlx5_0`), with the test file as committed after these runs: PASS 3 of 3 (7.1 to 11.2 s; it has no budget row),
and on a client built from `b8bee811b`'s `write.c` FAIL 2 of 2 at the look inside the hold (the second column above; a
first series, before two faults of the case itself were fixed, showed the same two old-source results). In that first
series the case failed 3 of 3 on the new source for its own reasons: it waited for a `REPORT` that sends nothing
(2 runs), and its patterns for the log lines did not allow for the time stamp (1 run, which reached the end with the
results of the table). In the 3 new-source logs the `REPORT` of the `fsync()` after the truncate claims size 300
(`report-irec ... size=300 ... rc=0`). `test_k201_ordered_size.py` as committed in `af5a02f0d`: PASS on fcstor004
plain, under ThreadSanitizer, under AddressSanitizer with UndefinedBehaviorSanitizer and with `EFS_TEST_TSAN=1`, no
report; `drop_mutants.py` 66 of 66.

### After the fifth review: a chunk made dirty again

A `write()` whose stored object is given up while newer bytes of the chunk are on their way, and the `PUT` of those
newer bytes then fails once: the chunk is dirty again over the given-up object, and the next metadata update named
that object. Had the servers accepted it, other mounts would read bytes of a `write()` whose `fsync()` returned `EIO`
while the newer bytes were still unstored. Found by reading in the review, not run mounted. The naming rule now looks
only at whether the object was published or given up, dirty or not; newer bytes wait for their own `PUT`.

No consumer needs the object sent again (by reading). The first and the rebuilt `REPORT` take a record from
`report_fill_owned`; without one a dirty chunk is marked again (`dcache_pending_of`). A sync call stores dirty chunks
before it reports. A publication unit with a dirty member is not whole either way. `map_snap_keys` asks the cache for
the chunk before it asks who owns the row; `map_drop_absent` may drop a local row the servers no longer have, which the
chunk's own `PUT` brings back.

What changes in a size claim: such a chunk no longer puts its written end into it. For a published object the servers
took that size when they applied its record; for a given-up one the claim was wrong. If it was the only chunk record,
the servers apply no size from that update (`count == 0`). A claim comes only from the records an update carries, so
none reaches into a chunk that has no record. Once the chunk's own `PUT` landed, the next update carries it and claims
its written end, so the file does not stay short (unit).

Not examined: the owed end of an `O_APPEND` ([K171](../k/K171.md)'s note). By reading, this change can only lower it:
it is the largest size an earlier update of this mount claimed, cut like any claim, and the change only takes a record
out of an update. The cut does not depend on that record (an entry whose object is published or given up is judged the
same with or without it), and the written end claimed is the largest among the records carried.

Unit cases `committed-dirty` (reversed, with the landed `PUT`) and `given-up-redirtied` fail on `8268056ed`'s
`write.c`; mutant `dirty-reopens-published` puts the old term back.

## 16. Merged devel `21e63d19a` (K171's gate called): head `54238799f`

Devel holds K171's commit 4. In a round of a per-file sync `REPORT` that holds records past a cut below the file's lost
byte, this branch now calls `unit_gate_cut(published)`: a new `write()` ending past that point waits for the report, so
the held rounds do not chase it (by K171's contract it returns `EAGAIN`, or `ENOSPC` on a full store, if its own wait
ends first; not seen in these runs). By that contract no gate goes up for `ftruncate()`, a whole-mount sync or a caller
without a wait scope, and a one-chunk `write()` already running is not waited for. The mounted test no longer rewrites
a chunk to start its store: K171 does that for an idle writer.

fcstor004 (24 cpus, TCP unless the test picks otherwise), head against devel `21e63d19a`. Binaries `efs-fuse` / `efsd` /
faults `efsd` / `fullwait-client`: head `4b54228b1106` / `7150c8907f1e` / `91bb73c31b93` / `8af7975cd257`, devel
`1098498ab483` / `3226957322cd` / `fc541578daae` / `b702e58c21da`; 10 compiler warnings each.

**`close()` beside a lower writer** (`test_k201_twoends.py`, one build after the other; the devel tree gets this
branch's copy of the test):

| Shape | Build | Runs failed | `close()` calls, failed | Seconds per run |
|---|---|---|---|---|
| alone | head | 0 of 20 | 184, 0 | 16.7 to 19.1 |
| alone | devel | 0 of 20 | 160, 0 | 16.6 to 19.6 |
| 6 copies at once, 4 rounds | head | 0 of 24 | 250, 0 | 60.3 to 79.6 |
| 6 copies at once, 4 rounds | devel | 0 of 24 | 309, 0 | 57.3 to 77.3 |

No run logged a `report-sync-fail` line. Without the call (`4883aa186`, devel `3244243f0`, two batches) the same test
failed 15 of 45 runs on this branch and 11 of 44 on the older branch head `860cf423a`: `close()` `EIO`. That is another
devel, without K171's commit 4; `54238799f` was not run with the call taken out, so these runs do not separate the call
from the rest of that commit.

**`ftruncate()` beside a lower writer** (`ftruncate_beside.py`, TCP, 64 MiB per writer, 3 runs per mode and build,
one at a time, builds alternating; modes as in section 12):

| Mode | Calls per run, head / devel | Longest call s, head / devel |
|---|---|---|
| `ahead` | 1,013 to 1,025 / 1,017 to 1,023 | 3.83 to 3.89 / 3.83 to 3.89 |
| `behind` | 1,014 to 1,025 / 1,023 to 1,024 | 2.93 to 3.99 / 3.89 to 3.92 |
| `zero` | 1,023 to 1,025 / 1,007 to 1,025 | 0.01 to 1.56 / 0.02 to 0.75 |

18 of 18 runs: every `ftruncate()` returned 0 (no `EBUSY`), every `write()` returned its full count, `close()` 0, no
block that had to survive was wrong, no `report-sync-fail` line. Runs this few do not show `EBUSY` cannot happen.

**Mounted tests of this item, head build**, ports 18200 to 18299, all pass:

| Test | Alone | Six copies at once | Seconds per run |
|---|---|---|---|
| `test_k201_mounted.py` | 20 of 20 | 18 of 18 | 5.2 to 8.9 |
| the same, `dropped` | 10 of 10 | 18 of 18 | 5.0 to 7.3 |
| the same, `window` | 3 of 3 | - | 6.7 to 8.4 |
| `test_k201_forced_unmount.py` | 5 of 5 | 18 of 18 | 34.7 to 36.9 |

The six mounted client tests the socket filter refuses (`k90_unmount_enospc`, `k102_removed_inode_flush`,
`b6_room_claimant`, `k38_swept_hint_live`, `k190_swept_base_live`, `k88_chunk_hints_live`): 18 of 18, three runs each.

**A reader on a second mount beside the writer: not 0.** [K190](../k/K190.md)'s `extend_reader.py` (`42ec869ce` on the unmerged branch
`claude/k190-size-past-refused`, sha256 `e029d34c769e65ad…`; it can be fetched only while that commit is reachable),
`K190_CHUNKWISE=1`: client A `pwrite()`s a new file front to back in 128 KiB pieces with an `fsync()` each MiB, client B
`pread()`s what the size grew by. fcstor009, TCP, three members, 100 s per run, head and devel in turn. A local file
system returns the written bytes; here `pread()` returned zeros inside the size, no errno. Every file read back right at
the end.

| Run | head: reads with zeros / reads (zero bytes) | devel |
|---|---|---|
| 1 | 0 / 4,999 | 7 / 4,890 (2,228,224) |
| 2 | 5 / 5,481 (917,504) | 17 / 4,831 (3,407,872) |
| 3 | 0 / 4,967 | 3 / 4,959 (655,360) |

One zero read of the head was traced ([`trace_extend_reader.py`](../../../scripts/evidence/k201/trace_extend_reader.py),
a further run, 1 of 5,006 reads; the added logging changes timing): `pread(1048576, 4194304)` saw size 5,242,880 and
128 KiB of zeros at chunk 34; the same call 9 ms later was right. The writer had claimed at most 4,325,376 before, below
chunk 34. Chunk 34's `PUT` had landed, and its record went in the same sync per-file `REPORT` as the 5,242,880 claim,
which returned success without a stale round or a resend. So in this case the size did not pass an unstored or
unreported chunk, which is what D70's rule prevents; the zeros arise between the servers applying that `REPORT` and
client B. **That part is not traced and no mechanism is named** (chunks 36 and 38, in the same lane group, read
right). The lower head count is a count: it is not shown to be this branch's effect.

**Unit and sanitizer runs.** 28 report and write harnesses plain, under TSan and under ASan/UBSan through a compiler
shim, plus `meta_flush_batch`, `node_waiter_cut rdma`, the recipe check and the mutants: 87 of 88 runs pass, no sanitizer
report; `writer_fence_merge` under ASan fails to link
(``undefined reference to `g_client'``), on devel `21e63d19a` too. `tests/sanitizer_check.sh` on the entries that
compile the report code: TSan PASS (22), ASan PASS (25). `drop_mutants.py`: 70 of 70 caught. `make test` with IP
sockets refused (`scripts/evidence/k171/nonet.c`, fcstor009): 748 commands, 19 fail and 4 NOTRUN, the same 19 names as
on the earlier head `8268056ed`'s run, each in a test that needs a socket; the six that mount are run below with ports.
Recipe: 214 budget rows, budgeted gate 1,680 of 1,750 s.

Raw captures of this section, outside Git under `/Users/mike/efs-artifacts/k176-20261128/k201/` (sha256, first 16):
`k201-fcstor004-logs-54238799f-20261129.tar.gz` `5d573d02536fa783`, `k201-fcstor009-logs-54238799f-20261129.tar.gz`
`86a1e2077488bca3`, the traced read `k201-fcstor009-k190trace-54238799f-20261129.tar.gz` `3e2b90cc82b037e1`; the cells
of section 13 and the runs without the call, `k201-fcstor004-logs-4883aa186-20261129h.tar.gz` `48d8578fcf7ce651`. The
sanitizer build trees were not kept. Both hosts' run trees are deleted.

## 17. Not covered

| Call | Condition | What it can return |
|---|---|---|
| `read()` after a forced unmount | a lost `write()` below a size already stored: far block first; a second writer of the same mount further along once its bytes are published (N-to-1 shared file from one mount) | zeros, no errno |
| same | a lost write into a never-stored gap below the stored end inside one 128 KiB block | zeros |
| same, and on a second mount | a file written by several mounts at once: one mount's cut does not bound another's claim | zeros |
| `read()` by another client, and after a forced unmount | a `REPORT` the server takes in part: the size is applied, refused chunks are resent (section 8). Zeros until the resend is applied (seen, up to 3.1 s after a read); if the resend is lost on a full store, zeros that stay (by reading, not run) | zeros, no errno |
| `read()` by another client | a chunk the background flusher does not store before a later call (section 11, devel too); with this rule the size stays before it. Not part of this change | the shorter file |
| same | a cache entry owned by a writer state, which the cut search skips; the cases not discarded in section 15 | later bytes may publish past it |
| `fsync()`, `close()` | a held round that ends busy inside its wait or flush | `EIO`, as before |
| `ftruncate()`, a whole-mount sync | a writer at lower offsets that goes on writing: no gate goes up for them (K171's contract) | by reading, `EBUSY` after 16 held rounds; not seen (section 16, 18 of 18). `close()` and `fsync()` have the gate: no `close()` failure in 44 runs |
| `write()` | its file's per-file report holds records behind unstored bytes and the call ends past them: it waits for that report (section 16) | by K171's contract `EAGAIN`, or `ENOSPC` on a full store, if its wait ends first; not seen |
| `read()` by another client | beside a writer, after a `REPORT` that succeeded in full (section 16; cause not traced) | zeros inside the size, no errno; right on a later call |
| `write()` | a chunk's store stalls longer than the call's 30 s limit while held chunks fill the cache; any file of the mount (section 6) | `EIO` |
| `read()` after a later `ftruncate()` upward or far `pwrite()` | the claim ends inside a published chunk and the writer then dies. The path through this change's cut is closed (section 15, last part). By reading, not run: the cached size set below unpublished bytes, by an `O_APPEND` after another mount shrank the file; the late `PUT` of section 15 | the dead writer's bytes past the claim, where POSIX gives zeros |
| `read()` on any mount | a chunk holds newer bytes when a stored `write()` in it is given up, or a running `write()` adds them before the discard (section 15, held window, the known limit). By reading, not run | bytes of the `write()` reported lost, once the chunk is stored again |
| unmount | a whole-mount sync beside a discarded chunk whose older `PUT` is in flight (section 15, held window). By reading | `EBUSY` to the unmount's drain, which repeats |
| `stat()`, `read()` on every mount, after `fsync()` returned 0 | `link()` onto a name the mount's own table still holds, with unflushed bytes: [K206](../k/K206.md), run on devel (120 of 120). This branch does not change that path | the file without those bytes |

The metadata cost of the per-file table was not measured on its own.

## 18. Reproduce

Scripts: [`scripts/evidence/k201/repro.py`](../../../scripts/evidence/k201/repro.py),
[`scripts/evidence/k201/after_unmount.py`](../../../scripts/evidence/k201/after_unmount.py),
[`scripts/evidence/k201/ior.sh`](../../../scripts/evidence/k201/ior.sh),
[`scripts/evidence/k201/k017_inside.py`](../../../scripts/evidence/k201/k017_inside.py),
[`scripts/evidence/k201/round_trace.py`](../../../scripts/evidence/k201/round_trace.py),
[`scripts/evidence/k201/stall_timeline.py`](../../../scripts/evidence/k201/stall_timeline.py),
[`scripts/evidence/k201/dropkick.py`](../../../scripts/evidence/k201/dropkick.py),
[`scripts/evidence/k201/skip_chunk3.py`](../../../scripts/evidence/k201/skip_chunk3.py),
[`scripts/evidence/k201/lost_kick.py`](../../../scripts/evidence/k201/lost_kick.py),
[`scripts/evidence/k201/held_rounds.py`](../../../scripts/evidence/k201/held_rounds.py),
[`scripts/evidence/k201/stick_chunk3.py`](../../../scripts/evidence/k201/stick_chunk3.py),
[`scripts/evidence/k201/stall_long.py`](../../../scripts/evidence/k201/stall_long.py),
[`scripts/evidence/k201/stall_sync.py`](../../../scripts/evidence/k201/stall_sync.py),
[`scripts/evidence/k201/stall_chunktime.py`](../../../scripts/evidence/k201/stall_chunktime.py),
[`scripts/evidence/k201/trace_extend_reader.py`](../../../scripts/evidence/k201/trace_extend_reader.py).

From the repo root of the commit, Linux with libfuse 3 (`EFS_FUSE_PREFIX` names a private prefix). Members run on
127.0.0.1; `K201_PORTS` / `EFS_EVIDENCE_PORTS` bound the listeners. Output stays outside Git.

```
make -j16 all tests/faults/efsd tests/faults/fullwait-client
python3 tests/test_k201_ordered_size.py
EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_k201_mounted.py
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD full3 full4 full6 seqfar farfirst overwrite slow down
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD multi6-w1-nocap multi6-w2 multi6-w4 multi6-w4-nocap multi6-w4-nocap-q256
TMPDIR=<dir> K201_PORTS=18200-18299 K201_RECLAIM=90 EFS_GC_DBG=1 python3 scripts/evidence/k201/repro.py $PWD full4 seqfar
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD late late-timeout seq header twoends backwards
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD strand stall      # section 6
EFS_DCACHE_TRACE=1 TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD stall
python3 scripts/evidence/k201/stall_timeline.py <dir>/efs-k201-stall-*/stall/mnt-w.log
(cd <copy> && python3 <repo>/scripts/evidence/k201/dropkick.py && make -j16 all tests/faults/efsd tests/faults/fullwait-client)   # section 2
(cd <copy> && python3 <repo>/scripts/evidence/k201/skip_chunk3.py && make -j16 all tests/faults/efsd tests/faults/fullwait-client)
cp -a $PWD <copy> && (cd <copy> && python3 <repo>/scripts/evidence/k201/after_unmount.py)
K201_RDMA= bash scripts/evidence/k201/ior.sh <copy> <run dir>     # ior 4.0.0 and mpiexec under $HOME, see the script
make -j16 EFS_FAULTS=1 tests/faults/efsd efs-fuse efs-mgmt        # in a second copy, for the forced K190 case
python3 scripts/evidence/k185/read_truncate.py --work <empty dir> --parts midwrite
(cd <copy> && python3 <repo>/scripts/evidence/k201/round_trace.py && make -j16 all tests/faults/efsd)   # section 8: log every send
EFS_DCACHE_TRACE=1 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k17/c1_one_host.py --seconds 150 --work <empty dir>   # in that copy
python3 scripts/evidence/k201/k017_inside.py <dir> ... $PWD/scripts/evidence/w125/w125_concurrent.py
python3 scripts/evidence/s6/k17_ab_report.py <dir> <dir>.log fixed new 1 $PWD/scripts/evidence/w125/w125_concurrent.py > <dir>.report
python3 scripts/evidence/k185/k17_past_end.py <parent of SRC-N dirs> $PWD/scripts/evidence/w125/w125_concurrent.py
EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_k201_forced_unmount.py   # section 2
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/lost_kick.py $PWD 300 1 aligned     # section 11; also: 100 4 aligned, 40 1 unaligned
TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/repro.py $PWD twoends64 twoends64-close   # section 12
(cd <copy> && python3 <repo>/scripts/evidence/k201/held_rounds.py && make -j16 efs-fuse)             # section 12, round count
# section 12, the gate test; K201_TWOENDS_PERIOD=0.05 or 0.5, K201_TWOENDS_LOW=2 K201_TWOENDS_MB=256 for the other shapes
TMPDIR=<dir> EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_k201_twoends.py
(cd <copy> && python3 <repo>/scripts/evidence/k201/stick_chunk3.py long && make -j16 tests/faults/fullwait-client)   # section 6; without `long`: 8 s attempts
(cd <copy> && TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/stall_long.py $PWD chunk 40)          # and: member 40, on a plain build
# section 13, plain build with tests/faults/efsd; <tr>: tcp or rdma; modes member, slowput, slowput2 (six members)
EFS_TRANSPORT=<tr> TMPDIR=<dir> K201_PORTS=18200-18299 python3 scripts/evidence/k201/stall_long.py $PWD slowput 40
python3 scripts/evidence/k201/stall_chunktime.py <dir>/efs-k201s-slowput-*          # section 13, chunk store times
EFS_TRANSPORT=tcp K201_FT_MB=64 TMPDIR=<dir> EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k201/ftruncate_beside.py ahead   # section 12; behind, zero
EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_k201_mounted.py dropped        # section 15
# section 15, held window, mounted; for the old behaviour build tests/faults/fullwait-client with b8bee811b's src/client/write.c
EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_k201_mounted.py window
python3 scripts/evidence/k201/drop_mutants.py                                         # section 15, from the repo root
python3 tests/test_pub_units.py                                                       # section 15
# section 15, last part: the 19 harnesses named there as `python3 tests/test_<name>.py`; for the sanitizers put first on PATH,
# and name in CC, a cc/gcc script that runs `/usr/bin/gcc "$@" -g -fsanitize=thread` (TSAN_OPTIONS=detect_deadlocks=0), or
# `-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer`
EFS_TEST_TARGET=test EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh                # the same, whole unit list
EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_settings_listing.py
make -j16 tests/test_k88_chunk_hints; for t in k90_unmount_enospc k102_removed_inode_flush b6_room_claimant k38_swept_hint_live k190_swept_base_live k88_chunk_hints_live; do EFS_EVIDENCE_PORTS=18200-18299 python3 scripts/evidence/k185/gate_ports.py tests/test_$t.py; done
# section 15, third review, the old behaviour: build the `src/` of f36583894 and run its tree's `dropped` with
# tests/test_k201_mounted.py of 5050de19c copied in (the `K201 dropped: mid` line is printed before the checks)
# section 15, held window: the harnesses of the line above, `report_span_base`, `report_orphan` and `append_prepared`
# section 14, in the stick_chunk3.py copies (short and long); release after 10 or 40 s; also: close
(cd <copy> && TMPDIR=<dir> K201_PORTS=18200-18299 python3 <repo>/scripts/evidence/k201/stall_sync.py $PWD fsync 40)
# section 13, last part
K205B_PORTS=18200-18299 K205B_MODE=slowput sh scripts/evidence/k205b/run_stall.sh <dir> 9 rdma:<branch tree> rdma:<devel tree>
# section 16: close() series is the section 12 gate test line, repeated; the reader, with the script of 42ec869ce
git show 42ec869ce:scripts/evidence/k190/extend_reader.py > scripts/evidence/k190/extend_reader.py   # in a copy of the tree
K190_CHUNKWISE=1 EFS_EVIDENCE_PORTS=19600-19699 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k190/extend_reader.py 100
python3 scripts/evidence/k201/trace_extend_reader.py scripts/evidence/k190/extend_reader.py   # then as above with K190_OUT=<dir>
```

Host: fcstor004, Linux 5.14.0-687.39.1.el9_8, 24 CPUs, 250 GB, XFS `/tmp` (`/dev/md0`), `mlx5_0`. Members use the
harness's buffered file stores under the run's `TMPDIR`; each case sets its own quota. Cleanup: the harnesses unmount
and stop their members; delete the run directories.

| Binary (sha256, first 16) | `efs-fuse` | `efsd` or `tests/faults/efsd` |
|---|---|---|
| devel `fea6134da` | `650d84a038769475` | faults `eedadc36172408fc` |
| devel fault build | `388ebe595489dac4` | faults `7416104d56dcb44f` |
| branch `42cb83e9d` | `939ab3debdf731f5` | `6b8d9e28…`, faults `091003ac619dbe3a` |
| branch `fa2d08e6d` | `65d7308b2f7affcc` | `c837bd979430d5ef`, faults `f17102904640a695` |
| branch `fa2d08e6d` fault build | `f6ceab40020e0a7a` | - |
| devel `9265e5116` | `97532e43be19` | `1681ad670bba`, faults `52ba4f1ad2c5` |
| devel `9265e5116` with the send trace | `19abe16a143b` | `cff63d7a9508`, faults `8e5888c31342` |
| devel `9265e5116` fault build | `82228a31ae79` | faults `388a791908e6` |
| branch `757c2d8dd` | `125d9dccddea` | `21c8e329c85f`, faults `866386bf51c1` |
| branch `757c2d8dd` with the send trace | `d6ad92635158` | `70dcd48ac0fe`, faults `c4d3f391fd74` |
| branch `757c2d8dd` fault build | `9d402320f1f5` | faults `385f3a1afcc1` |
| devel `a1898c463` | `b9ad9caabf51` | `62d213d6dad1`, faults `ec68973fe5f9` |
| devel `a1898c463` with the send trace | `da30a8c28f85` | `4c133b62b776`, faults `a85af318bdc2` |
| devel `a1898c463` fault build | `f97c97afda86` | faults `3fab2854e0a1` |
| devel `a1898c463`, `dropkick.py` / `skip_chunk3.py` | `c5d2ffaafb91` / `6532c683d223` | - |
| branch `dd8dd2716` | `398b48f10902` | `838a7a449a16`, faults `85fe500575e6` |
| branch `dd8dd2716` with the send trace | `567840e42958` | `97856498ae96`, faults `71a8b0072879` |
| branch `dd8dd2716` fault build | `10d8e7a90089` | faults `a50da7d6f77a` |
| branch `dd8dd2716`, `dropkick.py` / `skip_chunk3.py` | `4bd1ab07b326` / `f208f36dce0c` | - |
| devel `510e9a496` | `6d2a6c3e9b97` | `3f5029d3a17e`, faults `6148f74448a2` |
| devel `510e9a496`, `stick_chunk3.py` short / long (`fullwait-client`) | `b3c62609b7b7` / `139f19317d33` | - |
| branch `26c048a73` | `4685f94ff52a` | `39f5e9713b78`, faults `7bd579afc113` |
| branch `62034dc10` | `8447ca29b705` | `6fefff76f4e2`, faults `c65423f9451f` |
| branch `62034dc10`, `stick_chunk3.py` short / long; `held_rounds.py` | `8c9015722725` / `1db9fd260a23`; `4ca35851d2e3` | - |
| branch `a123c9478` | `b8cb94281f78` | `85d11e6c0886`, faults `7976a2aa0cbe` |
| branch `580272043` | `2b8fb884e149` | `4f6e0ea8e36b`, faults `ef2abe7501a7` |
| `580272043` with the send trace / fault build | `e6d8e61140c5` / `e0b62a85e972` | `259866888c3e`, faults `72dfbce31dca` / faults `650f160acd9b` |
| section 15, `f3737a89b` with its mounted test | `b424ceea72d2` | `7f1faacbc651`, faults `1a9c42605532` |
| section 15, the source of the commit that adds its walls | `84431578b65e` | `fe5b2d281be8`, faults `0d501ad8dc48` |
| section 15, `99705f4c5` | `55a940134910` | `564a310b3fb5`, faults `4207f1fc8269` |
| section 15, `8069709ff` (`fullwait-client` `a1212751f8e1`) | `ccc82ef37719` | `3487bdb203d9`, faults `c73738319a93` |
| section 15, `c0670824d` (`fullwait-client` `560a467dc11b`) | `64732a88d13c` | `7f25dcbca6ef`, faults `580e168b0bfb` |
| section 15, `src/` of `f36583894`, the mid case (`fullwait-client` `45539333212c`) | `dbce609f3799` | `84f50a50f73a`, faults `a33b4bff9b05` |
| section 15, `5050de19c`, forced unmount and mounted (`fullwait-client` `e3a49f6cf9c3`) | `4e8c79cbb593` | `5814fdc2ebb7`, faults `9cdc6fec7147` |
| section 15, `5050de19c` rebuilt by `make test`: six client tests, 18 of the six-at-once runs (`fullwait-client` `12d545644aba`) | `aa86cd7a917a` | `e887b3d563e7`, faults `5668bef58255` |
| section 15, `8268056ed`, forced unmount and mounted (`fullwait-client` `9c604caadcb3`) | `944053cf2434` | `164ab1317f20`, faults `303edda3d4c6` |
| section 15, `8268056ed` rebuilt by `make test`: six client tests, the second six-at-once series, held window (`fullwait-client` `3c4a5699190d`; with `b8bee811b`'s `write.c`: `5b7da51b36ef`) | `15e9611198fa` | `22a925ab795e`, faults `85edaa263151` |
| devel `08e7fd97e` with the send trace / fault build | `0bcd62b5322e` / `9c8aa6e358ed` | `96aeb35aadc6`, faults `5d10e34ce4c9` / faults `bc9ba05ea43d` |

The devel trees take the branch's `scripts/evidence/k201/repro.py` and `tests/test_k201_mounted.py` (devel
`9265e5116` and `08e7fd97e` also `scripts/evidence/k185/{gate_ports,read_truncate}.py`, which bound the listeners; the
devel stall copies take the branch's `stall_long.py` and `stall_sync.py`, devel `510e9a496` its
`test_k201_twoends.py`). The runs of Nov 29 were one at a time except the parallel runs of the mounted test and of the
`close()` test; `repro.py`, the mounted test and `stall_sync.py` used RDMA (auto, `mlx5_0`), K017 TCP.

Raw logs, outside Git on the author's Mac, listed in `/Users/mike/efs-artifacts/k176-20261128/SHA256SUMS`:
`k201/round1-fea6134da.tar.gz` (`c438c2c2b622c68a…`), `k201/round2-fea6134da-and-branch-c0072acdd.tar.gz`
(`e32a78f8c1ce8ebf…`), `k201/k201-fcstor004-logs-20261129.tar.gz` (`76c8dd8ccccc1f88…`: the fcstor004 runs from
`fa2d08e6d` up to Nov 29 02:37), `k201/k201-stopped-member-20261129.tar.gz` (`cb3e47c2b75822af…`: section 13),
`k201/k201-fcstor004-logs-20261129b.tar.gz` (`99d4338617580214…`: logs, scripts and results of Nov 29, section 15's
series on `99705f4c5` included; the unit runs on it are not in it),
`k201/k201-fcstor004-logs-20261129c.tar.gz` (`2e2568934698aa07…`: the run scripts, build, unit, sanitizer, mutant,
mounted and `make test` outputs on `8069709ff`),
`k201/k201-fcstor004-logs-20261129d.tar.gz` (`429acaa40f9cd819…`: the six mounted client tests on `c0670824d`),
`k201/k201-fcstor004-logs-20261129e.tar.gz` (`323a4725bb2f3703…`: the old-source mid case, and all runs on
`5050de19c`), `k201/k201-fcstor004-logs-20261129f.tar.gz` (`9097992eb60613a4…`: all runs on `8268056ed`, both
series of the held window), `k201/k201-fcstor004-logs-af5a-20261129g.tar.gz` (`c35a3a2e73fffb74…`: the unit file of
`af5a02f0d`). Logs only, without member stores or built trees; the run tree on fcstor004 was deleted after archiving.
