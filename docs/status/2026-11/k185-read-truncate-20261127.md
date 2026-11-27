# K185: a read that races another client's truncate (reproduction, cause, design; Nov 27 2026)

Verdict: **FAIL: reproduced, the first cases without any timing. Design below revised after its review (89fcfc7d3:
proceed with changes); no fix is built and no `src/` file is changed.** Row [K185](../k/K185.md) (OPEN, blocks alpha: yes), decision [D65](../decisions.md): a read racing a
truncate must not return the old length with zeros past the new end. Source `04793a68d605b06ee77fd02554fd928f1625e541`
plus the client trace of [`trace.py`](../../../scripts/evidence/k185/trace.py) (stderr lines only, applied to a host
copy). Source line numbers below are that commit.

## Run

- Host nuc (8 cores, 30 GB, kernel 6.12.0-211.67.1.el10_2.x86_64). 3 members on loopback over TCP, 1 GiB store quota
  each, private ports picked by `tests/k33_daemons.py`; mount A on node 1, mount B on node 2 with `EFS_K185=1`. FUSE
  direct I/O (every regular open). Fault build of `efsd` (`tests/faults/efsd`), no fault switched on.
- sha256: `efsd` `70c9641eef41377d5371404dcef6263bf807acdf34b3869560af35a55e1c0f4b`, `efs-fuse`
  `3fe7f1fe20fed6e64e85e65ef63288efcf8c6bdeafa19d3beef335fd40eaf609`, `efs-mgmt`
  `dafdc9af5e1371e73822062b98776bca0d0b9c94db084ff500f0e34c885c7d14`; scripts as committed with this page.
- Ports: these runs, and a first grow run, listened on ports the kernel picked (for example 41749, 52169), outside the
  18900-18999 range set for this work; none was 17xxx. `read_truncate.py` now picks 18900-18999 only. The gap and race
  runs used the script as of 89fcfc7d3, which has no port rule and no `grow` part.
- Evidence: nuc `~/efs-artifacts/k185-20261127-r5/`, Mac `/Users/mike/efs-artifacts/k185-20261127-r5/`; sha256 of
  `SHA256SUMS`: `506e9cb7bc1fe3c71fc082437b219a18e1ad6e6e17bd6680f3fb72a34636ce5a`. Run stores deleted.

Prerequisites: FUSE, the build packages of the repository, `ssh nuc`. From this branch on the Mac, then on nuc (each
run ends by itself: about 80 s and 3.5 min, `timeout 290`):

```bash
git archive 04793a68d | ssh nuc 'mkdir -p ~/efs-k185/src && tar -x -C ~/efs-k185/src'
```

```bash
scp -r scripts/evidence/k185 nuc:efs-k185/src/scripts/evidence/
```

```bash
cd ~/efs-k185/src && python3 scripts/evidence/k185/trace.py . && EFS_GIT_ID=04793a68d EFS_GIT_DESCRIBE=04793a68d-k185trace EFS_GIT_BRANCH=k185 make -j8 tests/faults/efsd efs-fuse efs-mgmt
```

```bash
timeout 290 python3 scripts/evidence/k185/read_truncate.py --work ~/efs-k185/gap --parts window,gap > ~/efs-k185/gap.out 2>&1
```

```bash
timeout 290 python3 scripts/evidence/k185/read_truncate.py --work ~/efs-k185/race --parts race --race-seconds 150 > ~/efs-k185/race.out 2>&1
```

```bash
python3 scripts/evidence/k185/match.py ~/efs-k185/race.out ~/efs-k185/race/k185/b.log
```

Held-descriptor growth (review, case 2): the same tree without `trace.py`, binaries `efsd`
`7aa70d8874ef679d1d315ae57effe2ada99183eff6b1a24c556bba48610b4839`, `efs-fuse`
`6379c387ff8274b0499b5aab02b8131405d620e6dae71f02eaa4de95b1a3589b`, `efs-mgmt`
`fb281ef5bd820aaa6c6bf317097e8d483150e0f4d2df30ef6762105571235bd0`; members on ports 18900-18902. Evidence nuc
`~/efs-artifacts/k185-grow-20261127-ports/`, Mac `/Users/mike/efs-artifacts/k185-grow-20261127-ports/`, sha256 of
`SHA256SUMS` `6e25f363c08427bce44eca3bde9b60961c7e36f81d437a618a4ddeaff0f35f4b`. About 70 s. The script's `VERDICT`
line of a grow-only run judges zeros only and is not a K185 verdict.

```bash
cd ~/efs-k185/src && EFS_GIT_ID=04793a68d EFS_GIT_DESCRIBE=04793a68d EFS_GIT_BRANCH=k185 make -j8 tests/faults/efsd efs-fuse efs-mgmt
```

```bash
timeout 200 python3 scripts/evidence/k185/read_truncate.py --work ~/efs-k185/grow --parts grow > ~/efs-k185/grow.out 2>&1
```

Cleanup: remove `~/efs-k185`. File content is random non-zero bytes, so a zero in a read is not file content. BAD =
longer than the new version, with zeros at or past the new end; the script prints `VERDICT K185 FAIL` (exit 1) if any
read was BAD. Sizes old→new: 100000→35114, 198604→35114, 600000→250000, 1300000→290000.

## Results

| Part | What it does | Result |
| --- | --- | --- |
| window | A holds the file open 0, 0.1, 2 s after the truncate; B stats and opens afresh | 64 looks, 0 BAD: B and the member show the new size at once |
| gap, held descriptor | B opened before; A truncates and closes; B reads at +0, +1, +4 s | 22 BAD: old length, new prefix, zeros. `fstat` or a new open reads correctly |
| gap, split | B reads 512 KiB before the truncate, the rest after | 2 BAD: old data to 512 KiB, then zeros to the old length |
| gap, chunk aligned 512 KiB | read before and after | 2 BAD at +1 s; +0 s returned the complete old data |
| gap, rewrite | held descriptor across `ftruncate(0)`, write, close | 11 BAD: all zeros, then new data plus zeros after close |
| race, 150 s, 4 reader threads | 599 truncates | 40,532 reads, 328 BAD (rewrite 179, shrink 149), 0 errors, 13 reads of old data only with a length of neither version (the 4 printed end at 512 KiB) |
| grow, held descriptor | B holds the file open; A appends and closes (100,000→200,000 and 198,604→397,208 bytes) | B's reads end at the old size at +0, 1, 4, 10 and 30 s while the member has the new one; after `fstat`, complete |

So the failure needs no timing: a descriptor keeps the old length until something refreshes the size (4 s measured).

The same scripts on `0b2c6c583` (devel before wave 131; `src/client` identical): the same 37 gap results, and
race 52,837 reads with 88 BAD (evidence `/Users/mike/efs-artifacts/k185-20261127/`, `SHA256SUMS` sha256
`3d2d1f2c4af9852b261213afd362bb9d4a5fcaceedfcaf0758baac2ac9476adf`). Race counts vary between runs; no cause for the
difference was looked for.

## Cause, log against code

B's read takes its **length** from the cached row and its **mappings** from a later GETCHUNKS, and never compares them.

1. Length: `client_read_run` clips to the local row's `inode.size` (read.c ~2390); no RPC per read. The row is written
   by open, lookup and getattr through `adopt_rpc_inode`. All regular opens are direct I/O, so the kernel does not clip.
2. Mappings: GETCHUNKS, fresh for 200 ms. After a shrink it answers with a masked view (`read_view`), later with no row.
   The reply carries the inode's content epoch (`authority_epoch`) and no size.
3. Zeros, two client sources:
   - masked view: `fetch_published_once` zero-fills past `read_view.parts[0].len` (read.c 890-906), **no log line**;
   - no row: the hole path in `chunk_get_worker` (read.c ~1696-1718), one `efs: read hole` line a second at most.
     `efs_client_fetch_published_chunk_obs` zero-fills the same way on its retry.

Trace of `g-s6-fstat` (inode 118785, thread in column 1):

```
+0 s  R row_size=198604            (size adopted at epoch 0)
      C ci=0 visible=35114 view_epoch=1,  C ci=1 visible=0 view_epoch=1     same thread -> mask, zeros
+4 s  R row_size=198604  ->  D ci=1  ->  C ci=1 row=0  ->  H ci=1 (pool thread)   row gone -> hole, zeros
then  A rpc_size=35114 rpc_epoch=1                                           fstat; reads correct
```

- Race: the 12 BAD reads the run printed are all masked views on the reader's own thread (`match.py`); the race log has
  0 `read hole` lines. This explains B's silent log in S6.
- Old data to 512 KiB or 1 MiB then zeros (S6) is one `read()` split into FUSE requests of at most 512 KiB, an earlier
  one served from the old mappings and a later one from the masked ones (`g-split` shows it without timing).
- The aligned read at +0 s came from the zero-copy path (`Z`) with old data; at +1 s it took the copy path and was
  masked. No zeros were seen from `efs_client_read_refs` itself.
- No short member reply padded by the client appears in the traced cases.

**Server side.** GETATTR and SETATTR fill the reply's `content_epoch` with a second row read after the stat
(`reply_note_epoch`, raft_host.c 7617, used at 17910 and 24524), so a reply can pair an old size with a new epoch.
Seen in this race run, 1 of 121,918 adopted replies: for inode 442369 a GETATTR answered size 198604 (old) with epoch
1, 0.2 ms before a reply with size 0 and epoch 1 (the noting caller resolves to `efs_client_rpc_getattr`). LOOKUP
replies carry epoch 0.

## Pre-build checks asked by the review

**A1. A mapping that is up to 200 ms old points at an object a member already removed. By code; not run.**
Neither side shortens or pads a fragment.

- A member changes a fragment file only by PUT: `finish_shard_write` (store.c 1462) sets the length just written. The
  other `ftruncate` calls are reclaim journals (reclaim.c 446, 948) and a test fault (raft_host.c 22768). GET returns
  the whole fragment, `INTEGRITY` or `NOT_FOUND` (handler.c 508).
- The client accepts only the exact frame (protocol.c `efs_recv_msg_into` 252; RDMA 534-537) with a verified hash
  (read.c `get_one_reply` 130, `get_fragment_run` 912).
- So a removed object is an error: `NOT_FOUND` or `DECODE`, or `EIO` for a packed record (read.c `packed_short` 426).
  `efs_client_fetch_published_chunk_obs` (read.c 767) then pulls the chunk again, which notes the reply's epoch, and
  zero-fills only if the row is absent; otherwise it fetches against the new (masked) row. A second failure is an error.
- So a truncate's zeros come only after a GETCHUNKS at the new epoch, and the check fires. An object still present
  gives the complete old bytes (case 3 below holds).

**Variant: neither of the two reviewed. The seen epoch lives in a new leaf table, not in the row.**
The per-chunk epoch (`read_view.fence_epoch`) cannot carry the old-size direction: it is not on every chunk.

- Local installs zero the view: a new entry (metadata.c 3498), `efs_export_set_chunk_gen` (3587),
  `efs_export_add_chunk_delta` (3687), reached from write.c 5255-5290 and 8602.
- An absent chunk has no entry: `map_drop_absent` (ops.c 389) drops it, and both zero paths for it (read.c 793-803 and
  the hole path 1686-1722) leave nothing to compare. A read of only absent chunks has no signal.

**A2. Locks.** `efs_client_epoch_note` takes no new lock. `g_epoch_mu` (ops.c 344) is taken only by the note and get
functions (346-366) and the new `efs_client_epoch_seen`; none takes a lock while holding it (the new one allocates).
So it closes no cycle whatever its callers hold (inode_rpc.c 1978, 3389, 3596, which includes the paths of
`put_ticket_owner.c`, and those already take it today). A row field written under `idx_mu` would need every caller
proved; that proof was **not** done and is owed only if the row field is chosen instead.

**A3. Reuse of an inode number: not excluded by proof; the design fails closed on it.**

- Transaction version keys are only written (txn.c 2077-2087, 2229-2241); no delete was found. A file whose inode key
  never went through a transaction has none.
- Every allocation-watermark writer found moves it forward from the stored value: `alloc_next_free` (init.c 56), a hint
  only at or above it (init.c 119), `efs_meta_apply_alloc_prepare` (init.c 520, compare-and-set), the create applies
  (create.c 234, 647) and the value-guarded prepare (raft_host.c 22341). But init.c 49-52 names a rewind as a case the
  occupied-row check defends against, and I did not prove it cannot happen.
- A reused number starts at generation 1 again (create.c 200, 610), so the generation cannot reset what a mount
  remembers (the first version of this page was wrong there). A mount that remembers a higher epoch for the number would
  fail every read of the new file with `EBUSY` until remount: never wrong bytes. Write tags keep the old table.

## Design: the size carries its epoch, and is published after the mappings are fenced

### Server (no wire or stored format change)

`efs_meta_apply_getattr_rev` gains an out parameter: the `row.content_epoch` it validated the lanes against (it already
retries when that moves). The GETATTR, LOOKUP and SETATTR/truncate replies put it in `inode.content_epoch`, a field the
reply already has; `reply_note_epoch` and its row read go. Replies built without a collect (`host_stat_from_row`:
create, mkdir, replayed operations) keep 0, because their size is not computed from the lanes: 0 is "unknown" and costs
one GETATTR on a truncated file.
**Precondition of the client check:** an old size paired with a new epoch defeats it. Test (`tests/test_meta_apply.c`):
epoch and size come from one row state, before a shrink, after it, and with the shrink committing between the collect's
two row reads.
Not a field in `struct efs_meta_stat`: that struct is inside the disk query index's record (`struct disk_node`,
query_disk.c 61, written whole and its size checked in the header), so adding to it changes a stored format.

### Client

1. **Row epoch = the epoch of the size the row holds** (`content_epoch`, exists). `adopt_rpc_inode`: size taken → the
   reply's epoch (even 0); equal size and a newer epoch → the newer one, upsert even when nothing else changed; shrink
   refused because of unpublished data → unchanged. A SETATTR without a size keeps the local size (ops.c 1576-1579), so
   it keeps the local epoch with it.
2. **Seen epoch**: a table in ops.c with the maximum epoch per inode, entries only above 0, never evicted before
   unmount (about 32 bytes for each shrunk file the mount saw), chained under the existing `g_epoch_mu` stripes.
   `efs_client_epoch_note` raises it; the 4096-slot lossy table stays as it is for write tags. A note that cannot be
   stored (allocation failure) makes later reads fail with `ENOMEM`.
3. **Fence before publish** (the other direction: a new size with old mappings). A grow after a shrink moves no epoch, so
   a masked boundary row pulled between the two carries the same epoch as the grown size and no comparison sees it.
   Every upsert that changes a row's size or epoch calls `efs_client_map_opened` (ops.c 512, an atomic store) first,
   under the same `idx_mu` hold. A read snapshots size (read.c 2353) before it tests freshness (2434, 2515; refs 2271
   before their test), so a read that has the new size pulls again.
4. **Check** after the fetch, before anything is returned, skipped when the client holds unpublished data (case 4). With
   (size, E) from the read's own row snapshot, the round is stale when `seen(ino) > E` (old size), or a chunk it used
   has a server-installed row (`read_view.count`) with `fence_epoch < E` (old mapping). A stale round fences the map,
   refreshes the row (`efs_client_stat_refresh`) in the first case, and runs again inside the 4 rounds.
5. **Pull failure**: the batch path serves cached mappings when the layout pull fails (read.c 2550-2578), for an unlinked
   file held open. It keeps that only for `NOT_FOUND` or E = 0; any other failure on a truncated file fails the read.

Row publishers and the fence (item 3):

| Site | What | Fence |
| --- | --- | --- |
| ops.c 995 | adopt, row not cached | yes |
| ops.c 1053 | adopt, merge | when size or epoch changes (today only after the unlock, 1084) |
| ops.c 1075, 1178 | directory; nlink merge | no: no file size changes |
| ops.c 1427, 1431 | create | no: a new file |
| ops.c 1599 | SETATTR, whole row | when size or epoch differs |
| ops.c 1742 | own truncate | yes: chunks below the cut may predate a peer's rewrite |
| ops.c 1852, 2013 | rename, link, row not cached | yes |
| ops.c 1126 | `overlay_local_size` | no: changes the returned copy only |
| write.c 6411, 9634 | own writes grow the size | no: own data |
| efs_fuse/append.c 598 | the server's reserved EOF | not fenced (reserved file); see Limits |

**Every exit that returns data or end of file gets the check:**

| Exit (read.c) | Check |
| --- | --- |
| no cached row: own unpublished bytes or 0 (2360-2390) | none: no size to compare |
| offset at or past the size (2393-2409) | yes |
| sub-chunk write-cache copy (2438) | yes |
| sub-chunk read-cache copy (2451) | yes |
| end of the run (2621-2625) | yes |
| zero-copy refs (2314-2329) | before returning refs: unpin and return 0, so the copy path judges it |

**Can the read cache serve an image the current map no longer names?** Not through its serve sites: each compares the
way's key with the current row's key and refuses key 0 (read.c 1373/1379, 1397/1403, 1553/1559, 2063; the worker's span
path 1672), and the key hashes the view (`efs_chunk_read_key`, metadata.h). A masked prefetch image is served only
while the map names that mask, which is the defect the check above covers. Invalidation clears the way (1583).
**One exception, by reading, not reproduced:** `efs_rdcache_put_owned` (read.c 1539, labels at 1422-1427; caller
write.c 7013-7017 after a committed report, 8517) labels the writer's image with the map current at put time. A pull that
lands between the verdict and the put labels pre-pull bytes with the newer key: old bytes, not zeros, and the epoch
check passes them. Fix inside read.c, part of this design: refuse an owned put when the current row is server-installed,
under the same `idx_mu` hold that takes the key (cost: one re-fetch). The write cache serves a whole image only when the
row names its object and has no span or shortened view (write.c 5533-5583).

**Why this catches the zeros.** A zero past a new end under an old length needs a mapping (masked or absent) from a
GETCHUNKS answered at the truncate's epoch E1 or later (A1). GETCHUNKS replies are parsed by
`efs_client_rpc_getchunks_fileid`, which notes the reply's epoch before returning the records (inode_rpc.c 3389); a
search of the chunk-row install calls in `src/client` found no other source of server mappings. So at the check
`seen(ino) >= E1`. If `E >= E1` the size was computed after the cut: it ends there, or the file grew afterwards, which
item 3 covers. Otherwise the round is repeated. The check must be after the fetch: another thread's pull can change a
mapping between this read's mapping step and its fetch.

**Why the retry ends.**

| Case after a stale round | Outcome |
| --- | --- |
| old size: refresh answers epoch E' | GETATTR is read after the note, so E' >= seen; the next round passes unless another shrink landed |
| old mapping | the fence forces a pull; its records carry an epoch >= E |
| reply epoch below seen | stale again, `EBUSY` after four. Needs a reused number or a lowered watermark (A3) |
| unpublished local data | the check is skipped; the read is today's (case 4) |
| refresh finds no inode (shrunk by a peer, then unlinked, held open) | stale, `EBUSY`; today it can return the old length with zeros |
| refresh fails otherwise | the read returns that error, including `BUSY` from a stat that lost all `EFS_META_STAT_TRIES` collects |
| a stale or epoch-less reply lowers E again | one more round |
| four rounds each hit a new shrink | `EFS_ERR_BUSY` → `EBUSY`: today's exhaustion behaviour (read.c 2629-2642) reached by a new cause |

### Replies that give the client a file size

| Reply (client path) | Epoch today | After |
| --- | --- | --- |
| GETATTR (`efs_client_stat_open`, `stat_ino`, `stat_refresh`) | second row read | from the collect |
| LOOKUP (`efs_fuse_lookup_at` 372/395, `lookup_walk` 1373) | 0 | from the collect (LOOKUP_PATH's route to it: check at build) |
| SETATTR incl. truncate (whole-row upserts, ops.c ~1599, ~1742) | second row read | from the collect; without a size the local size and epoch are kept |
| create/mkdir and replayed op replies (`host_stat_from_row`; ops.c 1427) | 0 | 0: one GETATTR on a truncated file |
| rename, link (upsert only when the local row is missing, ops.c ~1852, ~2013) | check at build | 0 costs one GETATTR on a truncated file, never a wrong read |

### Cost

- No extra RPC unless a round is stale; then at most one GETATTR and the request is read again.
- Per read request: one leaf lock for the seen epoch and a row lookup per chunk used. Per noted reply: a list walk under
  a lock already taken. **Not measured**; measure ior read before and after at build.
- Server: one row read less per GETATTR and SETATTR reply.

### Files

`include/efs/meta_apply.h`, `src/meta/meta_apply/attr.c`, `src/server/raft_host.c`, `src/client/ops.c`,
`src/client/read.c`, `src/client/client_internal.h`. No row, wire or stored format changes; `metadata.c` is not edited.
None of the files reserved to other sessions is edited. `inode_rpc.c` is relied on.

### Tests

- Server unit test above (and the `getattr_rev` stubs in `test_lookup_replacement.py`, `test_truncate_read_reuse.py`,
  `test_k121_recapture.py`).
- Client harness: seen table (colliding inodes, maximum), fence before each upsert, each exit's check, the retry table,
  pull failure, the refused owned put.
- Gate `tests/test_k185_read_truncate.py` (new, two mounts). No fixed sleep: after each step of A it waits until the
  member's size (`raft-getattr`) is the expected one; where B's 200 ms freshness decides, it repeats B's read up to a
  deadline, each answer in the allowed set, until the "must reach" value.
- Race part: 0 BAD, and for files of one request (at most 512 KiB) no read mixes old-only bytes with another length.
- The row's harness, `scripts/evidence/s6/k17_ab.sh` with `k17_ab_report.py`: class `truncate-in-flight` must read 0.
  By reading, not run. It opens the file for each read, so a held descriptor is covered by the gate only. Old data
  ending at a request step (case 1) can still be saved, as class `rest` or `rewrite-in-flight`.
- Sliced-source tests that cover `ops.c`, `read.c`, `raft_host.c`, `attr.c`.

**Expected values.** OLD = the old version, NEW = the new one, EMPTY = 0 bytes. In every step: no zero at or past the
new end unless the whole answer is OLD (which has none), and nothing longer than the new version except OLD.

| Case (B opened before A's step) | A's step, then the awaited member size | B may read | Must reach |
| --- | --- | --- | --- |
| held, after open or fstat | shrink, close; new size | OLD, NEW | NEW |
| split: B has read old [0, 512 KiB) | shrink below 512 KiB, close; new size | from 512 KiB: old rest, EMPTY | EMPTY |
| aligned 512 KiB | shrink, close; new size | old [0, 512 KiB), NEW | NEW |
| rewrite 1 | `ftruncate(0)`; 0 | OLD, EMPTY | none |
| rewrite 2 | write the new version, still open; not awaited | OLD, EMPTY, at most new-size bytes each equal to NEW's or zero | none |
| rewrite 3 | close; new size | OLD, EMPTY, a shorter read as in step 2, NEW (B's size may be stale: case 2) | none |
| rewrite 4 | B calls `fstat` | NEW | NEW at once |
| shrink then grow: B reads between the two | grow, close; grown size; B `fstat` | the grown version only | at once |
| new open after any of these | | the version at that point | at once |

Today the held and rewrite cases fail (zeros to the old length).

## Rejected

- Size in the GETCHUNKS reply: the cleanest single view, but a wire change through `inode_rpc.c` (reserved) and a lane
  collect on every GETCHUNKS.
- Per-chunk epochs alone: no signal on absent or locally installed chunks, and none for a same-epoch grow.
- A seen epoch in the cached row: needs the `idx_mu` proof (A2) and is lost when the row is evicted.
- GETATTR after every read: one RPC per direct-I/O read.
- A fence or lease on truncate: new protocol; the writer waits for readers.

## What a read may still show after this (D65)

The row's invariant is "the file as it was before or as it is after". Rulings by the coordinator on review.

1. **A `read()` over 512 KiB** is several requests, each judged alone: old data ending at a 512 KiB step, or on a
   rewrite old bytes followed by new ones. No zeros past the new end. **Accepted for alpha by the coordinator** as what
   a local file system also shows; the user can overrule. Not built.
2. **Held descriptor and another client's growth: stale today** (grow run: 30 s, until `fstat`). Not K185; a separate
   row, the coordinator opens it. The design makes the rewrite sequence reach it: B can read EMPTY until its next stat
   or open, where today it reads new bytes and zeros.
3. A read inside the 200 ms map freshness returns the complete old version (A1).
4. **A reader with unpublished data on the file is not checked.**
   (i) Its data ends past the new end: after its publication the file ends there, and zeros between the cut and its own
   write are the hole the file will have. Correct.
   (ii) Its data ends below the old size it kept: zeros past both ends. **Defect, inside D65, not met; K185 stays
   blocking.** Not fixable in ops.c alone: it has only the yes/no of `efs_client_ino_has_unpublished_data` (write.c
   1198). Own writes raise the one row size (write.c 6411, 9634) and a refused shrink leaves it (ops.c 1033), so an own
   end below the old size cannot be recovered. It needs an accessor over the unpublished ranges in write.c (reserved):
   Owed.
5. Same-length in-place rewrite, left open by D65: Owed. By reading: nothing shrinks, so the check never fires.
6. `EBUSY` after four stale rounds: accepted; existing behaviour, new cause (table above).

## Limits and remaining gates

- One host, loopback, TCP, 3 members. No RDMA run, no load or latency run, no `make test` run: no source changed.
- `match.py` ties a race read to its trace by time and inode for the reads the run printed (12 of 328 BAD), not all;
  the thread id ties request and mapping lines, not pool-thread `H` lines.
- A1, A2, A3, the publisher table and the cache rule are from reading code; only case 2 was run for this revision.
- Left open by the design, by reading: the append path sets the server's reserved EOF without a fence (append.c 598,
  reserved file); an older GETCHUNKS reply applied after a newer one can put a same-epoch older mapping back
  (`apply_chunk_recs` has no order test, today too); an unlinked file held open serves cached mappings on `NOT_FOUND`
  even if one predates a grow. Each could show a new length with old or masked bytes: Owed.
- Remaining: review of this revision; case 4 (ii); the fix, its tests and a gate.
