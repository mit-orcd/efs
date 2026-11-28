# K185: a read that races another client's truncate (reproduction, cause, fix; Nov 27 2026)

## In POSIX terms

Two clients on two mounts. A shrinks a file (`ftruncate()` to a smaller size, or `ftruncate(0)` and a rewrite) and
closes it. B calls `read()` or `pread()` around that moment, or on a descriptor it opened before. Without the fix B
can get the **old length**: bytes of the new version to its end, then **zeros up to the old end** (while A is still
rewriting, all zeros). A descriptor B holds keeps doing it until B calls `fstat()` or opens the file again: measured
for 30 s after A's `close()`. A local file system returns the old content or the new one, never zeros nobody wrote.
Nothing on disk is affected.

With the fix, on a healthy cluster, no read run here returned zeros past the new end. After a **shrink**, B gets the
old bytes or the new, shorter file. During a **rewrite** it can also get 0 bytes or part of the new file. While A is
still writing, `read()` on B can also return the **new length with zeros where A's bytes belong** (K017 saved 4 such
reads in 12 runs with the fix; no error, a later read is right). A local file system returns 0 bytes, a prefix or the
whole file, never that. Builds without the fix return it too: it is [not introduced by it](#new-length-with-zeros-inside-not-introduced-by-the-fix).
One answer stays wrong: a descriptor on B that read while the file was
empty **keeps returning 0 bytes (end of file) after A has written and closed**, for at least the 30 s measured, until
B calls `fstat()` or opens the file again; a local file system returns the new bytes. That is row K187 (a held
descriptor does not see another client's write), not changed by this fix; a rewrite now ends there instead of in
zeros.

**One case changes data on disk, with and without this fix** (found after the review, [below](#another-clients-truncate-under-an-unflushed-write-the-truncate-is-undone-on-disk)):
B `write()`s 4 KiB into a 1 MiB file and does not `fsync`; A then `ftruncate(0)`s it, writes 100 KiB and closes. A local
file system leaves A's 100 KiB. EFS ends with a 1 MiB file: B's 4 KiB over A's first 4 KiB, A's bytes to 100 KiB, zeros
to 1 MiB, for every client, B's `fsync` reporting success. Live test: [K188](k188-live-test-20261127.md).

Also different ([What is left](#what-is-left)): one `read()` the kernel splits (K186, parked), `EBUSY` after four rounds
that each met a new truncate, or for a reused inode number while B still caches or holds open the old one.

Verdict: **PASS for the base fix on nuc (gate, race, reproducer, `make test`); the row's invariant is not met for a
reader with unpublished data, nor, if it counts, for the held descriptor after a rewrite.** Row [K185](../k/K185.md) (blocks alpha: yes), decision [D65](../decisions.md). Fix:
[Built](#built); its one code review said merge with fixes, done in [After the review](#after-the-review). The sections from here to the build are the reproduction and the design as
written before it: source `04793a68d605b06ee77fd02554fd928f1625e541` plus the client trace of
[`trace.py`](../../../scripts/evidence/k185/trace.py) (stderr lines only, applied to a host copy); their source line
numbers are that commit's.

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

**A1. A mapping that is up to 200 ms old points at an object a member already removed. By code here; run in the build
([Built](#built), part `gone`).**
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
| LOOKUP (`efs_fuse_lookup_at` 372/395, `lookup_walk` 1373) | 0 | from the collect (LOOKUP_PATH is adopted for ancestor directories only: unchanged) |
| SETATTR incl. truncate (whole-row upserts, ops.c ~1599, ~1742) | second row read | from the collect; without a size the local size and epoch are kept |
| create/mkdir and replayed op replies (`host_stat_from_row`; ops.c 1427) | 0 | 0: one GETATTR on a truncated file |
| rename, link (upsert only when the local row is missing, ops.c ~1852, ~2013) | 0 | 0 costs one GETATTR on a truncated file, never a wrong read |

### Cost

- No extra RPC unless a round is stale; then at most one GETATTR and the request is read again.
- Per read request: one leaf lock for the seen epoch and a row lookup per chunk used. Per noted reply: a list walk under
  a lock already taken. Not measured at design time; the build's timing (not ior) is under
  [Built](#results-recheck-on-the-finished-branch).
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
- Race part: 0 BAD, and for a file read by one request (`read()` of at most 512 KiB into one buffer) no read mixes
  old-only bytes with another length.
- The row's harness, `scripts/evidence/s6/k17_ab.sh` with `k17_ab_report.py`: class `truncate-in-flight` must read 0.
  By reading, not run. It opens the file for each read, so a held descriptor is covered by the gate only. Old data
  ending at a request step (case 1, K186) can still be saved, as class `rest` or `rewrite-in-flight`.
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
- A fence or lease on truncate, for K185: new protocol; the writer waits for readers. Weighed again for
  [K186](#k186-one-read-across-several-requests), where nothing smaller meets the ruling.

## What a read may still show after this (D65)

The row's invariant is "the file as it was before or as it is after". Rulings by the coordinator on review.

1. **A `read()` the kernel splits** (over 512 KiB, or smaller into many small buffers) is several requests, each
   judged alone: old data ending at a request step, or on a rewrite old bytes followed by new ones. No zeros past the
   new end. **A defect** (D66, row K186; the user's ruling). This fix does not mend it and does not wait for it:
   [K186](#k186-one-read-across-several-requests).
2. **Held descriptor and another client's growth: stale today** (grow run: 30 s, until `fstat`). Not K185; a separate
   row, the coordinator opens it. The design makes the rewrite sequence reach it: B can read EMPTY until its next stat
   or open, where today it reads new bytes and zeros.
3. A read inside the 200 ms map freshness returns the complete old version (A1).
4. **A reader with unpublished data on the file is not checked.**
   (i) Its data ends past the new end: after its publication the file ends there, and zeros between the cut and its own
   write are the hole the file will have. Correct.
   (ii) Its data ends below the old size it kept: zeros past both ends. **Defect, inside D65, not met.** After the review: a run shows it also
   changes data on disk ([below](#another-clients-truncate-under-an-unflushed-write-the-truncate-is-undone-on-disk));
   which row tracks it and whether it blocks is the coordinator's call. Not fixable in ops.c alone: it has only the yes/no of `efs_client_ino_has_unpublished_data` (write.c
   1198). Own writes raise the one row size (write.c 6411, 9634) and a refused shrink leaves it (ops.c 1033), so an own
   end below the old size cannot be recovered. It needs an accessor over the unpublished ranges in write.c (reserved):
   Owed.
5. Same-length in-place rewrite, left open by D65: Owed. By reading: nothing shrinks, so the check never fires.
6. `EBUSY` after four stale rounds: accepted; existing behaviour, new cause (table above).

## Built

Commits `38d454042` (fix) and `f1de3c3e7` (gate) on `claude/r5-k185-read-truncate`, devel `e712d5127` merged. As
designed above. Server: the GETATTR, LOOKUP and SETATTR replies carry the epoch their size collect validated. Client:
a table of the newest epoch seen per inode (never evicted as first built; bounded
[after the review](#after-the-review)); the map fenced before a changed size or epoch is published;
every read exit judged (old size, old server mapping), four rounds, then `EBUSY`; on a truncated file a failed layout
pull fails the read instead of serving cached mappings; the writer's image no longer takes a server-installed row's
read-cache key. No row, wire or stored format changed. Added for the A1 test only: `EFS_FAULT_MAP_TTL_MS` in the fault
build of `ops.c` (`tests/faults/mapttl-client`).

### Run

- Host nuc (8 cores, 30 GB, kernel 6.12.0-211.67.1.el10_2.x86_64), 3 members on loopback over TCP, mounts on two of
  them, FUSE direct I/O, ports 18900-18999 ([`gate_ports.py`](../../../scripts/evidence/k185/gate_ports.py)). Fault
  build of `efsd`; the gate switches member GC off (`EFS_FAULT_GC_DISABLE=1`), the K017 runs switch no fault on.
- Fix, `f1de3c3e7` (`src/` unchanged since; `include/` differs only in the regenerated count of `15d068fa9`), sha256: `efsd` `e4202c8a…`, `efs-fuse`
  `3baf497a…`, `mapttl-client` `bf80b745…`, `efs-mgmt` `5092564d…`. Before, devel `e712d5127`: `efsd` `0849399f…`,
  `efs-fuse` `13381337…`, `efs-mgmt` `4ee46ea3…`. Full sums in `build/identity.txt` of the evidence.
- Evidence (logs, K017 outputs with every saved read): nuc `~/efs-artifacts/k185-build-20261127/`, Mac
  `/Users/mike/efs-artifacts/k185-build-20261127/`, sha256 of `SHA256SUMS`
  `a9c8231288fcf75cd101fff288df11a98e0166fb753bb067402518cdbb600243`. Run stores deleted.

```bash
git archive f1de3c3e7 | ssh nuc 'mkdir -p ~/efs-k185/new && tar -x -C ~/efs-k185/new'
```

```bash
git archive e712d5127 | ssh nuc 'mkdir -p ~/efs-k185/base && tar -x -C ~/efs-k185/base'
```

On nuc, in `~/efs-k185/new` (about 40 s; the gate ends by itself):

```bash
make -j8 tests/faults/efsd efs-fuse efs-mgmt tests/faults/mapttl-client && timeout 120 python3 scripts/evidence/k185/gate_ports.py tests/test_k185_read_truncate.py
```

Before: copy `tests/test_k185_read_truncate.py` and `gate_ports.py` into `base`, build the first three targets there,
stand in for the fourth with `cp efs-fuse tests/faults/mapttl-client`, and run with `EFS_K185_PARTS=steps`, then
`race`.

K017, one run (about 3 min), alternately in `base` and `new`, six each; `W` is an empty directory
`~/efs-k185/k17/new-1` (then `old-1`, ...):

```bash
timeout 270 python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k17/c1_one_host.py --seconds 150 --work W > W.log 2>&1; timeout 20 python3 scripts/evidence/s6/k17_ab_report.py W W.log fixed new 1 $PWD/scripts/evidence/w125/w125_concurrent.py > W.report
```

```bash
python3 scripts/evidence/k185/k17_past_end.py ~/efs-k185/k17 $PWD/scripts/evidence/w125/w125_concurrent.py
```

Cleanup: remove `~/efs-k185`.

### Results: the gate

| Part of `tests/test_k185_read_truncate.py` | devel `e712d5127` | with the fix |
| --- | --- | --- |
| steps: held descriptor (after open or `fstat`, three sizes), chunk past the cut, split, aligned, rewrite (three sizes), shrink then grow; new open after each | fails at the first: old length, 163,490 zeros past the new end, 0.19 s after the truncate | 13 of 13 pass |
| race, 20 s, 4 reader threads | 19 forbidden answers of 11,742 reads | 0 of 8,109 to 11,610 reads (5 runs) |
| gone: A1, chunk objects removed under a mapping B keeps fresh | not run (needs the new fault client) | 4 of 4: objects removed, B pulls again and returns the new version (empty after a truncate); objects kept, the old bytes |

A1 is thereby run: a removed object under a fresh mapping is pulled again, never answered with invented bytes.

### Results: K017 class counts, before and after

`c1_one_host.py`, 150 s, B's final check after A exited, six runs per source, alternating, Nov 27 16:20 to 16:55 UTC.
All 12 passed the harness; `verified_bad`, `mismatch`, `BAD-STAYS`: 0.

| Saved mismatching reads of mount B | before (`e712d5127`) | after (`f1de3c3e7`) |
| --- | ---: | ---: |
| total | 62 | 52 |
| class `truncate-in-flight` | 0 | 0 |
| class `rest` / `OTHER` | 0 / 0 | 0 / 0 |
| class `rewrite-in-flight` | 62 | 52 |
| of them: empty | 62 | 48 |
| of them: zeros past the new end (D65, K185) | 0 | 0 |
| of them: old bytes past the new end (a read cut at a request step, K186) | 0 | 1 |
| of them: new length, zeros inside it while A was still writing | 0 | 3 |

**These counts do not show the fix: on nuc this harness produced no forbidden K185 answer on either build** (on
node9900 it did, 3 `truncate-in-flight` in 20 runs of a build without the fix). The gate is what shows it. The harness
opens the file for each read, so it never exercises the held descriptor.

The three reads with zeros inside the new length (`w2/d015/f000115` twice, `w0/d048/f000048`) are
[not introduced by this fix](#new-length-with-zeros-inside-not-introduced-by-the-fix); a local file system could not return
them.

### Results: unit and source tests

- On nuc, merged head `8ca01281b` (devel `42923e467` merged; `src/` and `include/` as in `f1de3c3e7`): the gate
  passes (race 0 of 8,429; `efsd` `38209527…`, `efs-fuse` `1962feef…`); `test_meta_apply` passes, with new checks that
  a reply's epoch and size come from one row state, before a shrink, after it, and with the shrink committing between
  the collect's two reads; 111 Python tests that compile or read the changed sources, with the recipe and settings
  inventory, pass. Logs in `merged/` of the evidence.
- New or extended: `tests/test_k185_read.py` (seen table, each read exit, retry outcomes, pull failure, refused owned
  put; nine one-line mutations of the checks each made it fail, tried once with a script not committed),
  `test_read_refs_window.py` (zero-copy path), `test_inode_pending_eof.py` (epoch and fence when a reply is adopted),
  `test_truncate_prefix.py` (own truncate fences). Five other tests got stubs for the new functions and signature.
- `make test` and the harnesses missed here ran afterwards (next section).

### Results: recheck on the finished branch

Nuc, Nov 27 17:10 to 17:50 UTC. Source `e8e18dc6a` (`src/` as `f1de3c3e7`) plus the files of `15d068fa9`, copied over
as each was changed; base devel `42923e467`. `efsd`,
`efs-fuse`: fix `ba9033b4…`, `31eceb2a…` (reproducer parts, harnesses); base `b7f77ad8…`, `e086eb2f…`. The first
`make test` found `include/efs/settings.h` stale (fault hook count 102, now 103); it was regenerated and the later runs
(runner, gate, read cost) use the rebuilt fix, `746bd174…`, `00f58928…`. The count is only printed, in the header of
the settings listing (`settings.c`), so the earlier runs, K017 included, were not repeated.

The row's reproducer, `read_truncate.py` (`held` is new):

| Part | With the fix | Base |
| --- | --- | --- |
| window, gap | `VERDICT K185 PASS`; 64 window looks. A held descriptor after a shrink: old file or new. After a rewrite that it read during: 0 bytes at close + 0.3 s | not rerun (table above) |
| race, 150 s, 616 truncates | 39,976 reads, 0 BAD: old 6,397, new 29,258, empty during a rewrite 4,005, 316 of old bytes cut at 512 KiB (a split `read()`, K186) | not rerun |
| held: B holds a descriptor across A's rewrite, four sizes; B read, or did not, while A had the file open | 0 BAD. Did not read: new file at 0.3, 1, 4, 10, 30 s. Read while empty (three sizes): **0 bytes at all five times**; at 100,000 bytes that read returned the old file and the new one came by 0.3 s; a second open reads the new file, and so does the held descriptor after it | 43 BAD: the old length at every time to 30 s, all zeros while A had it open (three sizes), then new bytes and zeros; a second open or `fstat` corrects it |
| grow (K187): A appends, B holds a descriptor | old end at 0, 1, 4, 10, 30 s; complete after `fstat` | the same |

Other runs, with the fix:

- Gate with a one-chunk case added to the held steps: pass twice (race 0 of 8,714 and 11,535). On base it fails at
  that step (64,886 zeros past the new end after 0.19 s) and its race reads 23 forbidden answers of 11,684.
- `make test` through `scripts/make_test_summary.sh` (8 jobs) in a private user, network and process namespace: 705 commands;
  4 mount tests failed there with `PermissionError` on the FUSE mount and pass outside it
  (`test_k38_swept_hint_live`, `test_k90_unmount_enospc`, `test_k102_removed_inode_flush`, `test_b6_room_claimant`);
  12 NOTRUN (no RDMA device, no valgrind, no `~/git/cluster`); over budget: `test_pack_select`,
  `test_pack_compact_progress`, `test_txn_stack_frames`, `test_crc32`, none of them edited here.
- Eight further source harnesses over the changed code, `test_open_interface`, `test_k88_chunk_hints_live.py` and the
  two-client matrix `tests/live/bb_overlay_authority.py`: pass. `tests/live/get_pair_deadline.py` (in no make target)
  does not compile: it does not extract `get_pair_start`, which devel's `read.c` calls; untouched here.
- Read cost, [`read_cost.py`](../../../scripts/evidence/k185/read_cost.py) (`O_DIRECT` on mount B, 128 MiB file
  overwritten through `O_TRUNC`, 15 rounds a run, four alternating runs each, powersave governor): sequential 1 MiB,
  run medians 4,565 to 4,816 MiB/s on base and 4,547 to 5,035 with the fix: no sequential difference. Random 4 KiB,
  7.3 to 7.6 µs against 7.4 to 8.0 µs: the fix's median was higher in all four pairs, by 0.1 to 0.4 µs (its best round
  was lower in two pairs, higher in one, equal in one). By the numbers (about 7 µs per 4 KiB) the timed reads were
  answered from the client's cache; a read that fetches from members was not timed. Not ior. A first series with three rounds a run is kept in the evidence and not used:
  rounds differed two to four times (the fix's 4 KiB medians read 7.2 to 11.7 µs against 7.1 to 7.7).

Evidence: nuc `~/efs-artifacts/k185-build-20261127/recheck/`, Mac
`/Users/mike/efs-artifacts/k185-build-20261127/recheck/`, sha256 of its `SHA256SUMS`
`553da390814534c14b8ef34dc4a298c4ad808c9165842707f1fc92250cc9845d`. To repeat, in the built tree of each source
(`tests/faults/efsd efs-fuse efs-mgmt`; each command ends within 300 s; `W` an empty directory; `make test` ran inside
`unshare --user --map-current-user --net --pid --fork --mount-proc --keep-caps` with loopback up, so that no test port
reached the host):

```bash
timeout 290 python3 scripts/evidence/k185/read_truncate.py --work W --parts held
```

```bash
timeout 290 python3 scripts/evidence/k185/read_truncate.py --work W --parts race --race-seconds 150
```

```bash
EFS_TEST_TARGET=test EFS_TEST_JOBS=8 timeout 290 bash scripts/make_test_summary.sh
```

```bash
timeout 90 python3 scripts/evidence/k185/read_cost.py ~/efs-k185/base
```

(`read_cost.py` takes the tree whose binaries it runs; copy the script and `read_truncate.py` into the base tree.)


## After the review

One static review of `38d454042`, `f1de3c3e7`, `58d51cb72`: merge with fixes. Its points, each in POSIX terms first.

Source: code `b32e31302`, scripts as committed with this text; base devel `42923e467`. Host nuc, as in [Run](#run-1), Nov 27 18:00 UTC
on. sha256: fix `efsd` `f3546af0…`, `efs-fuse` `459dc454…`, `efs-mgmt` `8a53cf75…`, `mapttl-client` `6723c6c0…`; base
`efsd` `9477829a…`, `efs-fuse` `163b9de6…`, `efs-mgmt` `d351269d…`. The two host copies named below (instrumented,
lowered floors) were built from these trees and are not the branch.

### Another client's truncate under an unflushed write: the truncate is undone on disk

File of 1 MiB. B reads it, `pwrite()`s 4 KiB at offset 0, no `fsync`. A at once opens it, `ftruncate(0)`, writes
100 KiB at 0, `close()`s. `read_truncate.py --parts own`; base and fix, 3 runs each, the same in all six.

| When | Observed | A local file system |
| --- | --- | --- |
| right after A's `close()` | A reads 102,400 bytes; a member query just after answers size 1,048,576 | 102,400 |
| 2 s later, B made no call | A reads 1,048,576 bytes: B's 4 KiB, A's bytes to 102,400, zeros to the end | A's 102,400 bytes |
| B at close + 0.3, 1, 4, 10 s; B after its `fsync` (success); new opens on A and B | the same 1,048,576 bytes | A's 102,400 bytes |

An earlier version of the part queried the member between B's `pwrite` and A's `ftruncate` (one run per build): B's
4 KiB had been published first and the file ended as A's 102,400 bytes. So the defect needs A's truncate to land while
B's 4 KiB is unpublished; how long that lasts was not measured.

In every order of the three calls a local file system ends with 102,400 bytes (a write by B after A's truncate lands
inside them); 1,048,576 bytes occurs in none. B's `pwrite` had returned before A's `ftruncate` was called.

By reading: while B holds unpublished data its cached row refuses a shrink (`adopt_rpc_inode`), and its report sends the
size it caches (`irecs[].size = inode.size`, [write.c](../../../src/client/write.c) 2449, 2482), so the publication of
4 KiB restores the old length. The review's read-side case (B's `read()` returns 1 MiB with zeros past 100 KiB before
anything is published) rests on the same cached size and the skipped check; these runs did not catch a B read before
the publication. **Not built:** the end of B's own unpublished data is not available outside `write.c` (reserved), and
the size claim is made there. The K185 change does not alter this case.

Nearest known row: K174 (a rename left a mark that made a mount with **no** unpublished data keep an old size; its
invariant covers only such a mount). `docs/status/k/` and `known-errors.md` on devel `42923e467`, searched for
unflushed, unpublished, dirty or flush with truncate, old length and size claim, showed no row for a mount that does
hold unpublished data; K185's own row names the reader's zeros.

### The seen-epoch table is bounded

As first built, client memory grew with each file ever seen truncated, until unmount, unlinked files included. Now the
staging evictor's thread (1 s) walks the table when it has doubled since the last walk (from 4,096 entries) and drops
every entry whose inode has no cached row and no open descriptor. Bound: about the larger of 4,096 and twice the entries
kept at the last walk, plus what arrives within one pass; kept entries are at most the cached rows
(`EFS_CLIENT_META_MB`) plus the open files. In numbers, from structure sizes and not measured: an entry is a 24-byte
allocation (32 with the allocator); a cached row is at least 200 bytes plus its name and indexes, so the default 256 MiB
holds at most about 900,000 rows whose chunk rows are gone (a chunk row alone is 1,504 bytes: about 150,000 rows that
keep one). Worst case, then, about 1.8 million entries, under 60 MiB, chains of about 27 in 65,536 buckets; the limit
is the cache's, no longer the mount's age.

- Not on FUSE `FORGET`: it does not drop the client's row (a later lookup would not start fresh), `ll_forget` counts
  lookups for virtual inodes only, and a library client has none.
- A later lookup of a dropped inode starts from a new row. Adopting a new row fences every cached mapping before the row
  is visible, so the next read pulls; the reply notes the epoch again (also an empty reply) before the read is judged.
  Row eviction need not remove all of the inode's chunk rows (a dropped shard table takes only its own); one that
  survives is judged by its own view epoch against the new size's, as before.
- A row published without an epoch (rename or link of an uncached file) is judged the same way: the pull after its fence
  notes the epoch, and an open also sends a `GETATTR` (`efs_client_stat_refresh`) before it returns. By reading.
- A reused inode number: the old entry goes once the number is neither cached nor open, so the `EBUSY` of A3 lasts only
  that long.
- Limit: a library client registers no open table, so only the row keeps an entry; by reading, a row evicted during one
  of its reads would leave that read unjudged.

Evidence: unit test (`test_k185_read.py`; six one-line mutations of the sweep each made it fail, tried once with a script
not committed). Live,
[`epoch_bound.py`](../../../scripts/evidence/k185/epoch_bound.py): unmodified build, 16 MiB cache,
6,000 files: one walk at 4,244 entries (read from B's log, which was not kept), nothing dropped (all rows still cached), 0 wrong in the first
read pass; the run was cut by its 260 s limit afterwards, and the committed script no longer runs unmodified. To reach
eviction, a host copy with floor 64 and a 1 MiB cache
([`sweep_floors.py`](../../../scripts/evidence/k185/sweep_floors.py)), 1,500 files, the committed script: four walks,
1,027 entries dropped (704 before A's shrinks), then every one of 1,500 reads old or new and, 0.5 s later, new. PASS.
A drop racing a read of the same inode under load was not run.

### `stat` beside an `O_APPEND` writer

A `GETATTR` could read the append frontier after its validated collect, and so pair a size from after another client's
truncate with the epoch from before it (three commits in one window). The frontier is now read before the second row
read, inside what the epoch comparison covers. A source check in `test_k185_read.py` holds the order; the race itself
was not run.

### Reading back what the client just wrote

The writer's image no longer enters the read cache when the chunk's row came from a member meanwhile.
[`read_back.py`](../../../scripts/evidence/k185/read_back.py): 384 MiB in 1 MiB calls on one mount (every open is direct
I/O), base and fix alternately; `hot` is 64 files of 4 MiB each read right after its `fsync`. Three runs each (`hot`:
two); `GETs` are fragment reads the three members served during the read (counted in batches, rough to a few hundred).

| Case | base write s | fix write s | base read s | fix read s | base GETs | fix GETs |
| --- | --- | --- | --- | --- | --- | --- |
| new file | 7.87, 8.80, 9.26 | 7.45, 7.97, 9.18 | 0.80, 0.68, 0.68 | 0.76, 0.69, 0.70 | 6835, 6792, 6741 | 7025, 6783, 6893 |
| `O_TRUNC` overwrite | 6.78, 7.54, 7.65 | 6.55, 7.24, 7.82 | 0.70, 0.76, 0.77 | 0.68, 0.76, 0.66 | 6850, 6695, 6799 | 6742, 6720, 6811 |
| write, `fsync`, read, one descriptor | 7.03, 7.62, 7.66 | 6.84, 7.53, 7.65 | 0.61, 0.68, 0.62 | 0.61, 0.62, 0.61 | 6633, 6782, 6839 | 6601, 6646, 6769 |
| read first, overwrite in place | 20.50, 25.20, 21.99 | 18.34, 22.13, 23.18 | 1.32, 1.44, 1.15 | 1.33, 0.87, 0.89 | 7100, 7234, 7058 | 7145, 7232, 7178 |
| `hot`, 256 MiB | | | 2.09, 2.12 | 2.25, 2.13 | 6273, 6431 | 6319, 6236 |

The writer's own install clears the row's server view, so a refusal needs a `GETCHUNKS` reply to land between the
object's `PUT` and its publication verdict.

Read-back is not slower beyond the spread between runs, and fetches the same number of fragments: **keeping the image
(the review's fallback) was not built.** Counted once with a host copy that logs each call
([`count_puts.py`](../../../scripts/evidence/k185/count_puts.py)): 1,929 puts of a writer's image
on the fix, none refused (base 1,692, all accepted). Both builds fetched the chunks from the members again on read-back
(at least two fragments per chunk read), so the retained image saved nothing in these cases on either. The refusal never
fired, so its cost when it does was not measured; by reading it is one more fetch of that chunk. One host, loopback.

### An unlinked file held open

B holds a descriptor; A shrinks or rewrites the file and removes its only name (either order), two sizes:
`read_truncate.py --parts unlinked`, fix only. 6 cases, reads at 0, 0.3, 1, 4, 30 s: the old content once at +0 (the
200 ms mapping freshness), then the new, **no error**; `fstat` shows the new size and 0 links. B's open lease keeps
`GETATTR` answering until the last close, so the `EBUSY` of the retry table needs `GETATTR` to answer `NOT_FOUND` while B
still holds the descriptor, that is, B's lease gone (session expired or fenced). By reading, not run; kept as fail closed.

### One failed allocation

If one 24-byte table entry cannot be allocated, every later `read()` on that mount fails with `ENOMEM` until unmount (a
local file system would fail at most that call). Accepted by the review.

### Gate, K017 and `make test` on this head

- Gate `tests/test_k185_read_truncate.py`, code `b32e31302`: PASS (every step; race 0 forbidden of 8,221 reads; `gone`
  4 of 4).
- `make test`: 705 commands through `scripts/make_test_summary.sh` (8 jobs, private namespaces as before), same code,
  `test_meta_apply` and `test_k185_read.py` among the passes. 5 failed in that run: the four FUSE mount tests that cannot
  mount inside the namespace (all pass outside it) and `test_soak_roundtrip_phase_only.py` (95 of 98 UDP datagrams
  received; passes alone, on this build and on base). 12 NOTRUN (no RDMA device, no valgrind, no `~/git/cluster`); over
  budget: `test_pack_select`, `test_pack_compact_progress`, `test_pub_stage` (5.6 s of 5),
  `test_txn_stack_frames`, `test_crc32`. `test_stage_evict_lru.py`, not in `make test`, passes.
- K017, six runs of `b32e31302`, same command as [above](#results-k017-class-counts-before-and-after). All passed the
  harness, `verified_bad`, `mismatch`, `BAD-STAYS`: 0. These six ran one after another, later the same day; they were
  **not alternated** with a base, and the "before" column is the earlier series.

| Saved mismatching reads of mount B | before (`e712d5127`) | `f1de3c3e7` | `b32e31302` |
| --- | ---: | ---: | ---: |
| total | 62 | 52 | 41 |
| class `truncate-in-flight` | 0 | 0 | 0 |
| class `rest` / `OTHER` | 0 / 0 | 0 / 0 | 0 / 0 |
| class `rewrite-in-flight` | 62 | 52 | 41 |
| of them: empty | 62 | 48 | 40 |
| of them: zeros past the new end (D65, K185) | 0 | 0 | 0 |
| of them: old bytes past the new end (K186) | 0 | 1 | 0 |
| of them: new length, zeros inside it while A was still writing | 0 | 3 | 1 |

As before, nuc produced no forbidden K185 answer on any build: the gate shows the fix, this harness does not.

### New length with zeros inside: not introduced by the fix

**In system calls.** A: `open`, `ftruncate(0)`, `write()` of 1 MiB at a time from offset 0, `close`. B, meanwhile:
`open`, `read()` to end of file. B got the new version's full length, with whole 1 MiB blocks of zeros where A's bytes
belong, and no error. A `read()` begun about 2 s later returned the new version, so no wrong content stayed. A local
file system returns 0 bytes, a prefix of the new file, or the whole new file. It cannot return this, so it is **not
legitimate** in POSIX terms, although the K185 design table listed it as allowed (rewrite, step 2).

The four saved reads (`k17_past_end.py`, `INSIDE` lines; times from A's `open`):

| Build, file | Length | Zero bytes | B's read began | A's `close` returned |
| --- | ---: | --- | ---: | ---: |
| `f1de3c3e7`, `w2/d015/f000115` | 3,837,660 | 1 MiB to end | +2.257 s | +3.982 s |
| `f1de3c3e7`, the same file | 3,837,660 | 1 to 2 MiB, data after | +3.472 s | +3.982 s |
| `f1de3c3e7`, `w0/d048/f000048` | 2,196,930 | 0 to 1 MiB, data after | +1.308 s | +1.805 s |
| `b32e31302`, `w2/d014/f000164` | 2,108,952 | 1 MiB to end | +1.548 s | +1.837 s |

In two of them a later block is present and an earlier one is zero. A writes front to back, so those zeros are not
bytes A had yet to write. Every zero run begins and ends on a 1 MiB step or at end of file (A's `write()` size, and one B's
read requests can have too, so this does not tell the two sides apart). The gate accepts this shape during a rewrite, as
the design table does, so it does not look for it.

**Not introduced by the fix.**

- Two devel builds without it, `19bdc27db` and `6ede10a1e`, returned this shape 30 and 18 times on node9900
  ([driver page](candidate-run-driver-20261124.md)).
- Run, `midwrite`, fault builds on nuc: A writes 4 MiB and calls `fsync` while its client leaves the record of chunk 8
  out of the report (the stand-in for a held record; that `fsync` returns `EIO`, an effect of the fault). Devel
  `c7c9c25e2` (two runs) and the fix (one run), three files each, all the same: members at 4,194,304 bytes with rows
  0-7 and 9-31; B read 4,194,304 bytes with zeros at 1,048,576 to 1,179,647 and A's bytes elsewhere. Once the record
  was let through (same size, no new truncate), B's next open and read returned the new file, before and after A's
  `close`.
- On B, what the fix changes about cached mappings is that it discards more of them, before B shows a changed size or
  truncate count.

**Cause in unforced runs: open.** One candidate, by reading (`write.c`, unchanged by this branch): a client's report
carries the size of every write it has accepted and holds back the chunk records of a `write()` whose chunks have not
all landed (`report_units_shape`), so the members would hold the new size with rows missing. On B's side, by reading
`ops.c` and `read.c`: a mapping reply applied late adds or replaces rows and removes none installed after its request, and the main
read path takes the size before it asks for the mapping, so neither gives these zeros with the fix; the prefetch and
cache paths were not traced.

Nuc, loopback TCP, 3 members, Nov 27; fix `b6fdddaf4` (`src/` as `b32e31302`), fault builds: `efsd` `b1f5454a…`,
`efs-fuse` `b6b6a4ab…`; devel `7ad97cf8…`, `b05d42ef…`.

**Limits.** The state in that run was forced: it shows that such a state gives this read on both builds, not that it is
what happened in K017. Five earlier runs on devel without a client fault did not reach it and
show nothing either way: with one file, and with four at once (with and without unrelated small writes), the members
were never seen with the final size and rows missing; in two runs with the members refusing chunk `PUT`s the harness
stalled until its time limit. No saved K017 read has the members' state at that moment. How **often** B meets the state with the fix against
devel is not settled (nuc, reads of this shape among the saved ones: devel 0 of 62, `f1de3c3e7` 3 of 52, `b32e31302` 1 of
41): a read that the fix retries asks for the size again and can land in the middle of A's publication.

**What would close the candidate** (not built; `write.c`, reserved): a report sends no size beyond the first byte whose
chunk record has not been sent. B would then see 0 bytes, a prefix or the whole of a file written front to back. By
reading.

Reproduction, on nuc in `~/efs-k185`, trees from `git archive` of this branch (`fb/src`) and of `c7c9c25e2`
(`fb/base`, with `scripts/evidence/k185/read_truncate.py` copied from this branch); `W` an empty directory:

```bash
for t in fb/src fb/base; do make -C $t EFS_FAULTS=1 -j8 tests/faults/efsd efs-fuse efs-mgmt; done
```

```bash
timeout 90 python3 scripts/evidence/k185/read_truncate.py --work W --parts midwrite
```

The table: `k17_past_end.py DIR W125` for each of the two K017 evidence directories, with every `RUN-out.tar.gz`
unpacked into `DIR/RUN/` beside `DIR/RUN.report`.
Evidence: nuc `~/efs-artifacts/k185-zeros-20261127/`, Mac `/Users/mike/efs-artifacts/k185-zeros-20261127/`, sha256 of
`SHA256SUMS` `e6f63f850fdbe047ab5c59d66d4b2cf077c2c0612759db7f5c2087fdbe094d63`.

### Reproduction and evidence

Evidence: nuc `~/efs-artifacts/k185-review-20261127/`, Mac `/Users/mike/efs-artifacts/k185-review-20261127/`, sha256 of
`SHA256SUMS` `a789ff8ed4b3750e96297291b012173bec8dc4dbde71ff38a221baf7c9e7ed0b`. Run stores and trees deleted.

From this branch on the Mac, then on nuc in `~/efs-k185` with `TMPDIR=$HOME/efs-k185/tmp`; each command ends within
300 s; `W` is an empty directory. Cleanup: remove `~/efs-k185`.

```bash
git archive HEAD | ssh nuc 'mkdir -p ~/efs-k185/src ~/efs-k185/tmp && tar -x -C ~/efs-k185/src'
```

```bash
git archive 42923e467 | ssh nuc 'mkdir -p ~/efs-k185/base && tar -x -C ~/efs-k185/base'
```

```bash
cp -r src/scripts/evidence/k185 base/scripts/evidence/ && for t in src base; do make -C $t -j8 tests/faults/efsd efs-fuse efs-mgmt; done && make -C src -j8 tests/faults/mapttl-client
```

The unflushed writer (in `src`, then in `base`), and the unlinked file:

```bash
timeout 60 python3 scripts/evidence/k185/read_truncate.py --work W --parts own
```

```bash
timeout 280 python3 scripts/evidence/k185/read_truncate.py --work W --parts unlinked
```

Read-back, `base` and `src` alternately; then the counted copies (`po-base`, `po-src`, whose log is `po-po-base.log`
and `po-po-src.log`):

```bash
timeout 130 python3 src/scripts/evidence/k185/read_back.py $PWD/base
```

```bash
cp -a src po-src && python3 src/scripts/evidence/k185/count_puts.py po-src && make -C po-src -j8 tests/faults/efsd efs-fuse efs-mgmt && timeout 130 python3 src/scripts/evidence/k185/read_back.py $PWD/po-src
```

Table bound, in a copy with lowered floors:

```bash
cp -a src sweep && python3 src/scripts/evidence/k185/sweep_floors.py sweep && make -C sweep -j8 tests/faults/efsd efs-fuse efs-mgmt && timeout 170 python3 sweep/scripts/evidence/k185/epoch_bound.py
```

## What is left

| Case (B's view) | State |
| --- | --- |
| B holds unpublished data below the old size it kept, A cuts below it: B's reads keep the old length (zeros past both ends), and B's publication restores that length **on disk** for everyone | **Not built; data on disk affected.** [Run](#another-clients-truncate-under-an-unflushed-write-the-truncate-is-undone-on-disk), base and fix alike. Needs `write.c` (reserved): the size claim, and an accessor for B's unpublished end |
| B reads while A is still writing: new length, zeros where a `write()` of A's is not yet published | Today too, [not introduced by this fix](#new-length-with-zeros-inside-not-introduced-by-the-fix). Cause in unforced runs open; the candidate, by reading, needs `write.c` (reserved). The reads saved here were right when repeated |
| B's own append reservation: the size is set from the server's reserved end without a fence (`efs_fuse/append.c` 598) | Owed, by reading; could show a new length with old or masked bytes |
| An older mapping reply applied after a newer one at the same epoch; an unlinked file held open serving a cached mapping on `NOT_FOUND` that predates a grow | Owed, by reading; today too |
| Same-length rewrite in place | Owed (D65 left it open) |
| An inode number reused while B still remembers a higher epoch for it (A3) | Every read of the new file fails `EBUSY` while B caches or holds open the number (until remount before the table was bounded); never wrong bytes. Accepted as fail closed (coordinator). Reuse is not excluded by proof |
| Four rounds that each meet a new truncate; or an old size whose refresh finds no inode while B holds the file open (its lease gone) | `EBUSY`. A file cut and unlinked under a live lease reads correctly ([run](#an-unlinked-file-held-open)) |
| One 24-byte allocation of the seen-epoch table fails | Every read on the mount: `ENOMEM` until unmount. Accepted by the review |
| B holds a descriptor and A appends: end of file at the old size until `fstat` or open | Row K187. **Not changed by this fix** (run, `grow`): the check fires on a newer truncate epoch, an append moves none |
| B holds a descriptor, reads while A's rewrite has the file empty: 0 bytes after A's `close()`, 30 s measured, until `fstat` or open | Same cause as K187; before the fix, the old length with zeros. Run, `held`. Whether K185's "before or after" counts it is the coordinator's call |
| One `read()` split into several requests | K186, parked (D67), below |

Not covered: RDMA; a degraded cluster or a member restart under the test; ior, multi-client or member-fetch read
throughput (only the single-mount timing above; a row whose epoch a reply did not carry costs one `GETATTR` and each adopted size change a
new mapping pull, neither measured); `make test-all` and the rest of `test-long`; unit tests of the fences before the
`SETATTR`, rename and link upserts; `tests/test_k168_hint_down.py` (live, not run).

## K186: one read across several requests

**Parked as a known error by the user's decision D67 ([known errors](../known-errors.md)); it blocks nothing. This
section was written before that decision reached its session and is kept as the record; no choice is asked for any
more.** Design only, nothing built. Reproduced (nuc, `04793a68d` plus test hooks). D66, as the coordinator
records the user's ruling: one `read()` that overlaps another client's truncate or shrink returns the file as it was
before or as it is after, also when the kernel splits it into several requests; old data ending at a request step, or
old bytes followed by new ones, is a defect. Row K186. The K185 base fix above is unchanged and not held up by this.

### What the application gets (run, part `overlap`)

Mount B calls `pread(fd, buf, 1 MiB, 0)` on a 1 MiB file. Its second request is kept waiting in the client while mount A
acts and closes and B calls `fstat`; then it goes on. The `fstat` stands in for the size refresh that the K185 fix does
by itself, so these rows are also what that fix leaves (without it today's shrink case returns K185's zeros).

| A, during B's `pread` | B's `pread` returns | D66 allows |
| --- | --- | --- |
| `ftruncate(100000)`, `close` | 524288: the old bytes, no error | the old 1 MiB, or the new 100000 bytes |
| `ftruncate(0)`, writes 1 MiB, `close` | 1048576: first 512 KiB old, the rest new | all old, or all new |

POSIX (XSH 2.9.7, "Thread Interactions with Regular File Operations") lists `read`, `readv`, `pread`, `ftruncate`,
`truncate` and `open` among calls where each sees all of another's effects or none; it speaks of two threads and says
nothing about two hosts. Nothing wrong reaches disk; the wrong bytes are in the reader's buffer. The hold places A's step between the two
requests; how often that happens without it was not measured.

### Run

- Host nuc (8 cores, 30 GB, kernel 6.12.0-211.67.1.el10_2.x86_64). 3 members on loopback TCP, 1 GiB store quota each,
  ports from 18900 (the script refuses one outside 18900-18999), mounts on nodes 1 and 2. FUSE direct I/O (every
  regular open). Fault build of `efsd`, no fault switched on.
- Source `04793a68d` plus [`patch.py`](../../../scripts/evidence/k186/patch.py) (client test hooks on a host copy:
  request log, held, failed or shortened replies, `max_read`, mapping freshness, read cache off).
  Cases: [`read_split.py`](../../../scripts/evidence/k186/read_split.py). Its `VERDICT K186-facts PASS` line says the
  run measured; it is **not** a K186 verdict.
- sha256: `efsd` `ad394e82f627b05d5df667a80c3feaa45a670892aa8a2975c080591f57c0446b`, `efs-fuse`
  `f1eb0e7639749f56d480e782e6b00417738407bb826043d4c47db1c8a8439389`, `efs-mgmt`
  `f233307b29a5195dedc05a14b7ffcb5fe4528696e4c4b9d2237bed4e97831186`.
- Evidence: nuc `~/efs-artifacts/k186-20261127/`, Mac `/Users/mike/efs-artifacts/k186-20261127/`, sha256 of
  `SHA256SUMS`: `69f58b7b11ad3372a5169b154cd9f767d26c1d86b6bfc6905da240ec42688f6e`. Run stores and trees deleted.

From this branch on the Mac, then on nuc; cleanup: remove `~/efs-k186`.

```bash
git archive 04793a68d | ssh nuc 'mkdir -p ~/efs-k186/src && tar -x -C ~/efs-k186/src'
```

```bash
scp -r scripts/evidence/k186 nuc:efs-k186/src/scripts/evidence/
```

```bash
cd ~/efs-k186/src && python3 scripts/evidence/k186/patch.py . && EFS_GIT_ID=04793a68d EFS_GIT_DESCRIBE=04793a68d-k186 EFS_GIT_BRANCH=k186 make -j8 tests/faults/efsd efs-fuse efs-mgmt
```

```bash
timeout 240 python3 scripts/evidence/k186/read_split.py --work ~/efs-k186/split --parts split,maxread,overlap > ~/efs-k186/split.out 2>&1
```

```bash
timeout 200 python3 scripts/evidence/k186/read_split.py --work ~/efs-k186/life --parts life > ~/efs-k186/life.out 2>&1
```

"Upstream" below is Linux v6.12 `fs/fuse` (`file.c`, `inode.c`, `fuse_i.h`) as fetched from the public tree;
nuc's distribution kernel source was not read.

### (a) Where the step comes from

- The mount asks for `max_read=524288` ([main.c:896-903](../../../src/client/efs_fuse/main.c),
  [plock_init.c:338](../../../src/client/efs_fuse/plock_init.c)). The kernel cuts one `read()` into consecutive
  requests, each at most `max_read` and at most `max_pages` page slots of the caller's buffers (upstream
  `fuse_direct_io`). EFS sets no `max_pages`; libfuse negotiates it from `max_write` (the `open.c` comment at 1303,
  written for libfuse 3.10.2; not checked for nuc's 3.16.2).
- Why 512 KiB (`main.c` comment): with 256 pages, a buffer not page-aligned splits a 1 MiB request unevenly.
- Run: `pread` of 2 MiB, buffer aligned or at offset 16: four requests of 524288. `preadv` into 1024 buffers of
  1 KiB: four of **262144**, since each buffer takes a slot. So the step is not one number; smaller buffers give a
  smaller one (by that rule; not run).
- It can be raised to 1 MiB on this kernel and no further: with `max_read=4194304` the mount shows it and requests stay
  1048576 (256 pages, upstream `FUSE_MAX_MAX_PAGES`); at buffer offset 16 they are 1048560, 1048576, 1048576, 16.
  A newer kernel's `fs.fuse.max_pages_limit` is from memory; nuc has no such file. **Raising it only moves the step.**

### (b) A later request cannot fail the call

- Run, `pread` of 2 MiB: the request at 524288 answered `EIO`: returns **524288**, no error. The request at 1048576
  answered `EIO`: returns 1048576. The first answered `EIO`: errno 5. The request at 524288 answered with 100 bytes:
  returns 524388 and no further request is sent.
- Upstream agrees: after progress `fuse_direct_io` returns the count, not the error, and a short reply ends the loop.
- So "fail closed" on any request but the first reaches the application as D66's defect.
- Only synchronous reads were run. For asynchronous direct I/O (libaio, io_uring; the mount asks `ASYNC_DIO`) upstream
  sends the requests in parallel and keeps the longest leading part; not run.

### (c) The client cannot tell a continuation

- A request carries pid, file handle, offset, size, flags and lock owner (`ll_read`, ll_run.c:272); upstream
  `fuse_read_args_fill` fills nothing that groups the requests of one call.
- Run: one `pread` of 1 MiB and two `pread`s of 512 KiB by one thread produced **identical request lines** (offsets 0
  and 524288, same pid, handle, flags, lock owner).
- "Starts where the previous full one ended, same handle and thread" is a guess, and "full" varies (262144 above). A
  request answered short ends a synchronous `read()`; a `read()` of an exact multiple of the step ends on a full one,
  and nothing tells the client.

| Answer to a guessed continuation after a cut | The application gets | |
| --- | --- | --- |
| error, or 0 bytes | a short count at the step | the defect |
| the current version | old then new, or a short count | the defect |
| old bytes kept for it | the complete old version, if the guess is right and the chunks are still held; if it is a new `read()` begun after A's `ftruncate` returned, pre-truncate bytes | a stale read after a completed truncate: worse |

### (d) How long the old bytes stay

By code:

- Once the truncate is applied every view a member serves is masked by the inode's fence history
  ([chunk.c](../../../src/meta/meta_apply/chunk.c) 192-268, 361); no request asks for an older epoch. The masked
  record still names the base object (the record is filled from `view.base`, raft_host.c 28505-28550), a wholly cut
  chunk's until the sweep, any chunk's until a rewrite.
- A chunk wholly past the cut is swept no sooner than 2 s after the group leader first sees the truncate
  (raft_host.c 11954-11979, leader memory; the GC loop is 1 s, 9754); the sweep queues the object
  ([tsweep.c](../../../src/meta/meta_apply/tsweep.c) 155-171).
- The chunk the cut falls in keeps its object, clipped (tsweep.c 173), until the chunk is rewritten. The packer leaves
  a file that any session holds open alone (packer.c 1673, pack.c 148).
- A rewrite supersedes objects, and they are deleted within about a second, with no grace (read.c 747-752).
- A read request maps its own chunks and, when sequential, up to 64 ahead
  ([read.c](../../../src/client/read.c) 2242-2253, 2547; `EFS_GETCHUNKS_MAX`).

Run: a 600000-byte file (128 KiB chunks), B holding it open. A either truncates it to 100000 ("shrink") or to 0 and
writes 600000 new bytes ("rewrite"). B probes 4 KiB at offset 397312 (chunk 3) and at 110000 (chunk 0, where the shrink
cuts), keeps each mapping 600 s with the read cache off, and reads about every 100 ms; 3 runs each, idle cluster. Times
from the start of A's `ftruncate`.

| Case | Old bytes still returned until | Then B gets |
| --- | --- | --- |
| shrink, chunk wholly past the cut | 2.70, 3.62, 3.49 s | zeros (B still holds the old size, K185) |
| shrink, the cut chunk, past the cut | all 3 still old at 14.9 s (probe ends) | |
| `ftruncate(0)` and rewrite, chunk 3 | 0.45, 0.45, 0.45 s | the new bytes |
| `ftruncate(0)` and rewrite, chunk 0 | 0.67, 0.77, 0.78 s | the new bytes |

**Could a reader that began at epoch E keep reading the old version from pinned mappings for a bounded time?** Only for
chunks it mapped before the cut, and with no guaranteed time: after a rewrite nothing holds the objects. "Fail closed
when a chunk is gone" is, past the first request, a short count (b). Today the client does not fail there at all: it
pulls the mapping again and returns new bytes or zeros.

### Options

**No option found meets D66 with neither a wire change nor a new cluster rule.** None below uses a sleep or a longer
timeout. A client that cannot get or keep what an option needs must fail the request, which after the first is a short
count (b).

| # | Option | Needs | Meets D66 | Cost and bound |
| --- | --- | --- | --- | --- |
| 1 | `max_read` 1 MiB | mount setting | no | a page-aligned `read()` up to 1 MiB is one request; larger, unaligned or many-buffer reads still split; brings back the uneven splits. Speed not measured |
| 2 | client alone keeps old mappings for a guessed continuation | nothing | no | stale read after a returned truncate; only chunks already mapped; objects can go within a second |
| 3 | members keep superseded and trimmed objects while another session holds the file open; client pins mappings | new rule (sweep, reaper) | no | store growth with no bound while a descriptor is open; chunks not mapped before a rewrite are unreachable without a view-at-epoch request (wire change); end of `read()` unknown, so the stale read of option 2 |
| 4 | truncate and shrink wait until **no other session holds the file open**, using the existing open lease | new rule and a client change in `open.c` (below); no wire format change found by reading | yes, with both, for readers on other mounts | `ftruncate`/`O_TRUNC` wait with no bound, or are refused, while another host has the file open (a log it tails) |
| 5 | truncate waits only for `read()`s in progress: a read lease or a recall | new messages and lease state | yes for synchronous reads, only with no expiry | see below |
| 6 | the kernel marks continuations, or fails the whole call | kernel change | yes, together with 3 and a view-at-epoch request; truncate need not wait | outside this repository |

Option 4. Every open already commits one lease per file and session on the file's metadata group
([sessions.md](../../how-it-works/protocols/sessions.md), `open.c` 1410); unlink, rename and the packer consult it,
truncate does not. The new rule would check for other sessions' leases when the truncate is applied. A reader on the
truncating mount itself shares its session and is not covered. **The lease alone is not enough:** the first open takes
the size (`open.c` 1377), chunk 0's mapping (756) and starts the prefetch (762) **before** its lease commits (778); the
mapping fence is set earlier still (`ll_open`, main.c 223). A truncate applied in that gap sees no lease, and that
mapping stays fresh for 200 ms. So after the lease commits and before `open` returns, the client must fence the map and
take the size again; today it does neither (by reading). Two forms:
**refuse** (`ftruncate` fails with `EBUSY`, which POSIX does not give it for this; nothing waits), or **wait** (new opens
queue behind the waiting truncate; two clients that hold the file open and each truncate it wait for each other for
ever; today's request deadline would end the wait, and how to wait was not designed). A session the cluster fences must
fail its further requests, which cuts a `read()` of that one client short.

Option 5. A reader would hold the lease from any request it answers in full, because that request may not be the last
((a), (c)). Proof that the `read()` ended: a short reply (end of file), a different request from the same thread, or
close. A thread that reads an exact multiple and then does nothing keeps the truncate waiting until close; a reader that
waits for the truncating process before its next call deadlocks with it. Better than option 4 for a reader that reaches
end of file. It costs a lease on the read path (a metadata round trip unless it is held per open and recalled; no recall
path was looked for in detail) and its rule for asynchronous reads is not worked out. **Any expiry brings the defect
back** for a reader slower than it. The size and mappings it answers from must likewise be taken after the lease is
held.

**Summary of the options:** of those weighed, the ones inside this repository that meet D66 (4, 5) make a truncate on
one host wait for, or be refused because of, a reader on another, with no time limit. The row is parked (D67). Raising
`max_read` is not a substitute.

### K186 limits

- One host, loopback TCP, one kernel; synchronous `pread`/`preadv` only. No RDMA, load or latency run, no `make test`:
  no `src/` file changed.
- Lifetimes: 3 runs each on an idle cluster; they are observations, not guarantees. The packer was not run.
- Options 3 to 6 are read from code and upstream source, not prototyped; "no wire format change" for option 4 is not
  proven by a design of its waiting.
