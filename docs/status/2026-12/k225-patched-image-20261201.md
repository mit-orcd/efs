# K225: a whole-chunk write() that was patched before fsync() is stored whole (Dec 1)

Purpose: [K225](../k/K225.md), blocks alpha: yes. Verdict: PASS for the cases, harnesses and `make test` below, with a
measured rate cost on chunks that carried a span (0.82 of devel in that cell); full gate NOTRUN. Client only: no protocol, store or
`REPORT` format change, no new wait or constant, no new fault setting (`EFS_FAULT_U1_HOLD` gains the phases `reply` and
`take`).

## Behaviour, in POSIX terms

One mount, healthy cluster. A 128 KiB chunk holds a small write that is stored and not yet folded; then `pwrite()` of the
whole chunk `C`, `pwrite()` of 4 KiB `D` at 8192, `fsync()` 0, `close()` 0. `read()` on both mounts:

| shape | before (devel) | with this change (POSIX) |
|---|---|---|
| over a stored chunk `A`, after a 4 KiB `B` | `B`x4096 `A`x4096 `D`x4096 `A`x118784 | `C`x8192 `D`x4096 `C`x118784 |
| the same on a new file | `B` NULx4096 `D` NULx118784 | the same as above |
| `B` written by a second mount | as the first row | the same as above |
| controls: no patch; `fsync()` before the patch; no `B` | correct | correct |

## Cases and the serial order each stored result corresponds to

`E` is mount B's `pwrite()`, `fsync()` 0, `close()` 0: 4 KiB at 65536 (`small`) or the whole chunk. Mount A's `PUT`s,
one flush before its copy and one `REPORT` answer are held (`tests/faults/fullwait-client`, `EFS_FAULT_U1_HOLD`). Every
`fsync()` and `close()` returns 0 in every case, and every byte is read back on both mounts. "Order" lists the calls so
that each byte holds the last of them that covers it.

| case | what happens | before (devel `2a36b7ac9` plus the two hold phases) | order |
|---|---|---|---|
| `after-small` | A's `C` stored and read by B, B writes, A stores `D` | right | `C`, `D`, `E` |
| `after-full` | the same, whole chunk | `C` with `D` over all of `E` | `C`, `E`, `D` |
| `unlearned` | as `after-full`, `D`'s image copied before A acts on the answer for `C` | `C` with `D` over all of `E` | `C`, `E`, `D` |
| `before-small` | B writes before `C` is stored | `A` back, `C` lost | `E`, `C`, `D` |
| `before-full` | the same, whole chunk | right | `E`, `C`, `D` |
| `unreported` | A's 4 KiB `B` in its `PUT`, B writes `E`, A writes `C`, not yet copied by a flush; `B`'s record is refused | `C`x4096 `E`x126976 | `B`, `E`, `C` |
| `span`, `newfile`, `peer` | the table above | wrong, above | call order |
| `whole`, `synced`, `nospan` | controls | right | call order |

- `before-*`: A's `write()` is stored after `E`, so its bytes win although B's call came after A's `pwrite()` had
  returned. B had read nothing of `C`. One local file system would order them the other way; unflushed writes are ordered
  at the flush here ([K200](../k/K200.md)).
- `after-full`, `unlearned`: `D` is stored after `E` for the same reason. `E` alone would be legal too. Not legal, and
  what happened before: `C` with `D` over the whole chunk, 126,976 bytes of B's acknowledged `write()` gone.

## The rule: a chain of compare-and-swaps

Only the first object of a whole `write()` is stored unconditionally. Every later image of the cached chunk goes whole,
on condition that the chunk still holds an object of this client (the first one; once an answer names a newer one, that
one), and claims no span. It cannot overwrite another mount's bytes: the store accepts it only when nothing else was
stored in between. When it refuses, the client lays the ranges it has written over the published chunk, or the whole
image while no accepted `REPORT` covers the whole `write()`, and stores that result on condition that the chunk is still
the one it fetched (before this change the store of such a merge was unconditional).

| previous object when the next image is sent | what the store answers | what the chunk ends with | unit case | mounted |
|---|---|---|---|---|
| committed, and the client knows | accepted if the chunk holds that object and has no span record; else `STALE` | accepted: the image. `STALE`: the ranges over the published chunk | `test_client_memory` "committed and known"; `test_k38_stale_span_replay` steps 3, 4 | `after-small`, `after-full`, `synced` |
| committed, the client has not acted on the answer when it copies | the same: the `REPORT`s of one file are sent one at a time, so at the next send the answer has been handled | the same | `test_client_memory` "no verdict for 22" | `unlearned` |
| given up, refused or never stored | `STALE`: the chunk does not hold it | the whole image over the published chunk while the whole `write()` is not covered; later, the ranges | `test_client_memory` "given up"; `test_k38_stale_span_replay` steps 0 to 2 | not forced |

## The ranges

A refused image is merged from the entry's ranges, so they must hold every byte written since the published object of
this client. By reading `write.c`, they are emptied only: when a whole `write()` is installed or the body of a failed
full `PUT` is put back (the whole chunk is then owned, `whole_seq`); when a new partial body replaces the old one (its
range is added at once); when an accepted `REPORT` covers the newest copy and nothing is waiting; when a clean body
moves to the read cache, or a typed-writer entry's published or clipped body is dropped. Not at the send, not at the `PUT`. Mutants
"clear ranges at send" and "clear ranges at commit" (clear although a later patch waits) are each caught by
`test_k38_stale_span_replay`.

## Another mount's ftruncate()

A `pwrite()`s 128 KiB `C` over a stored `A`, B `ftruncate(N)` and `fsync()`s, A `fsync()`s; every call returns 0, two
rounds each ([truncate.py](../../../scripts/evidence/k225/truncate.py)). "patched": A then writes `D` (4 KiB at 8192),
and B truncates while `C` is in its `PUT`. "stored": B truncates after `C` is stored and read by B, `D` not yet stored.

| N | unpatched, both builds | patched, before | patched, after | stored, both builds |
|---|---|---|---|---|
| 0 | `C`x131072 | NULx8192 `D` NULx118784 | `C`x8192 `D` `C`x118784 | NULx8192 `D` NULx118784 |
| 4096 | `C`x131072 | `A`x4096 NULx4096 `D` NULx118784 | `C`x8192 `D` `C`x118784 | `C`x4096 NULx4096 `D` NULx118784 |
| 262144 | `C`x131072 NULx131072 | `C`x8192 `D` `C`x118784 NULx131072 | the same | the same as patched |

A patched image now ends as an unpatched one, plus `D`. For N = 0 and 4096 the file is 131,072 bytes afterwards in
every column: a `write()` not yet stored is ordered at its flush, after the `ftruncate()` ([K200](../k/K200.md)); one
local file system would end at N bytes. Unchanged by this work. "Before" is devel `14e68cbd0`.

## Change (internals)

`struct dcache_ent` gains two fields, both in `write.c`.

- `whole_seq`: nonzero while the body holds a whole `write()` that no accepted `REPORT` covers; the first snapshot
  sequence that includes it. While set, `dcache_replay_stale_ex_budgeted` stores the whole body, whatever ranges or span
  the entry lists. A given-up object does not clear it. This replaces the
  [K217 tail page](../2026-11/k217-tail-20261201.md)'s "a partial one overlays its ranges" for a patched whole image.
- `sent_whole`: the object the next unconditional image of the entry rests on. `dcache_cycle_sent` notes the first object
  of a whole `write()` and a replay's object, and rewrites every other image made unconditionally to that base with an
  empty span list. `dcache_note_committed` moves it to the newest object an answer named while ranges still wait, and
  clears it when nothing waits. The decision is made at send time: two `PUT`s of one chunk can be in flight, so a copy
  does not know the generation before it. The entry itself stays unconditional.
- A replay's object of such an entry was already built on a fetched base (`object_span_base_gen`), but its record carried
  the entry's unconditional base. It now carries the base and the span list it was built on. The first version of the
  chain did not do this: the replayed record was rewritten to the refused base again and `fsync()` returned `EIO` (host
  run, `span` shape, 5 of 5), found by the mounted test before the hand-over.

| `REPORT` record of an entry that holds a whole image | base | claims over spans |
|---|---|---|
| first image of a whole `write()` (unchanged) | unconditional | the client's table |
| a later image: before | unconditional | the client's table |
| a later image: after | this client's earlier object | none |
| a replayed image: before | unconditional | the spans the replay read |
| a replayed image: after | the object the replay fetched (0: no row) | the spans the replay read |

In every row the object is the whole chunk.

The size and written-length claims are unchanged. An object that was never sent is never published, so the next one is
still sent as the first and no refused round is added. K130's one refused round for a rewrite over a span is unchanged.

## Rate

[rate.py](../../../scripts/evidence/k225/rate.py), release daemons, one mount, six runs of each build, order
alternating. `rewrite`: 256 MiB, four passes of 1 MiB `pwrite()`s, one `fsync()`. `patch`: 64 MiB, four passes of a
whole 128 KiB `pwrite()` plus a 4 KiB one in it, `fsync()` per pass. `synced`: the same with an `fsync()` between the
two. `tomb`: as `patch`, on chunks that each carried a span before. MiB/s as median (lowest to highest); "refused" is
`report-stale` log lines per run, "replayed" records per run; the pairs are the two runs made side by side.

| cell | devel `14e68cbd0` | this change | ratio of medians; pairs | refused, before / after | replayed, before / after |
|---|---|---|---|---|---|
| `rewrite` | 130.8 (118.4 to 165.2) | 124.0 (112.8 to 169.9) | 0.95; 0.93 to 1.07, 3 of 6 below 1 | 0 / 0 | 0 / 0 |
| `patch` | 111.3 (101.9 to 136.1) | 106.5 (97.1 to 132.4) | 0.96; 0.89 to 1.01, 5 of 6 below 1 | 0 / 0 | 0 / 0 |
| `synced` | 28.6 (26.1 to 32.5) | 29.5 (25.2 to 30.9) | 1.03; 0.94 to 1.06, 2 of 6 below 1 | 17 to 22 / 17 to 25 | 1285 to 1462 / 1068 to 1455 |
| `tomb` | 111.3 (99.5 to 137.9) | 91.4 (80.7 to 108.6) | 0.82; 0.76 to 0.87, 6 of 6 below 1 | 0 / 15 to 18 | 0 / 219 to 337 |

- `patch` and `rewrite` refuse no round on either build. `patch` is 4 percent lower by median with 5 of 6 pairs below 1;
  the lowest-to-highest spans of the two builds overlap, and an earlier six-run series of a scratch form of the chain against devel
  `2a36b7ac9` went the other way (119.0 against 104.8). No cost is established there, and none is excluded below about that
  size.
- `tomb` is the price of the conditional store on chunks with span history, accepted by the lead for this change: stored
  bytes come first, and [K130](../k/K130.md) already costs a refused round on such chunks.
- `synced` refuses rounds on devel as well.

### Why the store refuses the swap on a chunk that ever had a span

By reading `publish.c` (the full-image arm), no run. A span does not change the chunk's base generation, so for a
conditional image "base still current" does not show that nothing was stored since: another mount may have appended a
span. The store therefore requires the record to list the chunk's span records exactly (count and newest sequence). A
full image keeps the folded ones as empty records, so the count stays above zero for good and an empty list never
matches. The refusal is needed against a live span. It does not seem needed where the base is exact and every record is
empty: a span appended after that base was stored stays live until another full image replaces the base, and a truncate
sweep leaves base 0. Removing it means either the store comparing live spans only when the record lists none, or the
client keeping the list of the object it rests on (its own full `PUT` empties the list in its table, so the list sent
with the previous object is empty too). Either is a separate piece with its own review.

## Evidence

Product code `e5bdb42f0` (devel merged at `230166f89`; `src` and `include` there equal `14e68cbd0` but for this change).
fcstor004: 24 cpus, 250 GB, gcc 11, Python 3.9.25, FUSE 3 built from source, three members and two mounts on one host,
TCP loopback, stores on local disk, release daemons plus the fault builds. SHA-256 prefixes of `efsd`, `efs-fuse`,
`tests/faults/efsd`, `tests/faults/fullwait-client` for the head's mounted, rate and `ftruncate()` runs: `26b2f8a6913a`
`9a7dc7370d41` `c16687c9e683` `f2eeaa5b1e1b` (`make test` had rebuilt them from the same source without `EFS_GIT_ID`,
so with build id `unknown`; the build logs show the same compiler flags for them and for the "before" build). Red runs: devel `2a36b7ac9` plus the two hold phases
(`d63902729fda` `4bfe05432cb5` `d367ff4c0589` `fa0cf4295703`); the `ftruncate()` and rate "before": devel `14e68cbd0`
(`541f6998c17d` `e92849c6fa09` `61465ac96b74` `0ec3af223bd9`).

```
make -j16 all tests/faults/efsd tests/faults/fullwait-client
python3 scripts/evidence/k185/gate_ports.py tests/test_k225_patched_image.py
python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k225/truncate.py
python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k225/rate.py rewrite patch synced tomb
make test
```

- Mounted test on the head: 12 of 12 cases in 5 of 5 runs, 4.5 to 5.1 s wall. New `test-long` row 8.25 s (1.5 times the
  slowest of ten runs, 5.34 s; five of the ten are on this code, five before its devel merge and last guard).
- `ftruncate()` table: run again on the head, 18 result lines identical to the run before the last guard (a span's
  answer does not move the chain).
- `make test`: exit 0, 735 s. `py_compile` under Python 3.9 of the changed Python files: ok.
- TSan and ASan with UBSan, no report: `test_k38_stale_span_replay`, `test_client_memory` (ASan by `--sanitize`, TSan
  by a `CC` wrapper), `test_wb_runtime`, `test_fold_observation`, `test_load_merge_race`, `test_partial_uncond`,
  `test_u1_owned_write`; gate entries `put_window_callers_*` and `k170_replay_refusal`. TSan only:
  `test_writer_fence_merge`, which does not link under ASan on devel either.
- Mutants of the changed lines: 37 of 37 caught (Mac). The new unit cases fail against the first form of this branch
  (`39f2704ca`); against devel they do not compile (new fields), so devel is shown red by the mounted runs.
- [rewrite_patch.py](../../../scripts/evidence/k225/rewrite_patch.py) is the first reproducer.
- Raw logs, outside Git: `/Users/mike/efs-artifacts/k176-20261128/k225/` on the Mac; `fcstor004-k225-logs.tar.gz`
  SHA-256 `bfb1b8a92ef8facc64c52648485148de40a6e46fdddd928130c2fb40bc152b6a`, `mac-k225-scratch.tar.gz`
  `566c6d30635c1f316ef9a8e1e900a18ed3210c37f2f29c1ca4089c9c3855bf46`.

## Since which wave

One run each of [rewrite_patch.py](../../../scripts/evidence/k225/rewrite_patch.py) (six cases, three rounds, 18 file
images) on wave 89 (`8e639ae86`, which merged the [K130](../k/K130.md) fix, a K106 round and a devel branch) and on the
head before it (`48edba31a`), fcstor004, through
[old_tree_ports.py](../../../scripts/evidence/k225/old_tree_ports.py). SHA-256 prefixes of `efsd`, `efs-fuse`,
`tests/faults/efsd`, `efs-mgmt`: before `1158e0fae7ca` `a454547ccc93` `4ec8215e0ce7` `a527b84436a0`; wave 89
`63688993d006` `3123cebc5e93` `7870e90e2ca8` `468476e82601`.

| build | wrong images of 18 | what the calls returned |
|---|---|---|
| `48edba31a` | 15 | 14: `fsync()` and `close()` -1 `EIO`, `read()` on the writer's mount -1 `EIO`, the other mount reads only what earlier calls stored. 1 (`peer-span`, round 1): every call 0 and `B`x4096 `A`x4096 `D`x4096 `A`x118784 on both mounts |
| `8e639ae86` | 9 | every call 0: `span-whole-patch`, `newfile`, `peer-span`, 3 of 3 rounds each; the three controls right |

For the writer's own small write before the whole `write()` (`span-whole-patch`, `newfile`) the loss became silent with
wave 89: before it the application was told (`EIO`). With a second mount's small write the silent form was already seen
once in three rounds before wave 89. Which of the three merges of wave 89 changes it was not separated, and the silent
round on the older head was not traced. The first run on `48edba31a` stopped at the script's first failing `read()`; the
script now reports it, and the table is from the second run. Raw logs: `fcstor004-wave89.tar.gz` beside the others,
SHA-256 `0c53de750d8b957c8b80d3387589d76e50eff28a71c0b46ae14e50520faa6419`.

## Not closed

By reading unless a run is named.

- A's `REPORT` is accepted and the answer is lost for good (its `fsync()` already failed at the deadline), B then writes
  the chunk, A patches it and calls `fsync()`: the image is refused and the replay stores A's whole image over B's
  `write()`, as on devel. A resend of the same `REPORT` normally brings the answer.
- A chunk that ever carried a span keeps a record of it, and the store refuses a conditional image that does not list
  it. A later image of a whole `write()` on such a chunk costs one refused round and is then stored. Rate above.
- Another mount that stores the chunk between a replay's fetch and its `REPORT` now costs a further refused round;
  repeated for the 16 rounds of one call it ends as it does for a partly written chunk. Before, the replay overwrote it.
- Ranges stay listed until nothing waits, so a later replay can lay bytes this client had already stored over another
  mount's newer `write()` of those bytes. A partly written chunk does the same; before this change the whole chunk was
  overwritten.
- A ninth disjoint range turns a partly written chunk into one unconditional image; unchanged.
- Not run: two hosts, RDMA, a replay after a K170 pressure `REPORT` mounted.
