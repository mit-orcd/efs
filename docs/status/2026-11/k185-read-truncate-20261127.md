# K185: a read that races another client's truncate (reproduction, cause, design; Nov 27 2026)

Verdict: **FAIL: reproduced, the first cases without any timing. Design below for review; no fix is built and no `src/`
file is changed.** Row [K185](../k/K185.md) (OPEN, blocks alpha: yes), decision [D65](../decisions.md): a read racing a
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

## Design: the size carries its epoch; a read that saw a newer one asks again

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

- Row `content_epoch` (exists, unused by client logic today) = the epoch of the size the row holds. In
  `adopt_rpc_inode`: size taken → the reply's epoch (even 0); equal size and a newer epoch → the newer one, **upsert
  also when nothing else changed** (today equal size and mtime upserts nothing) and re-pull the layout; shrink refused
  because of unpublished data → unchanged. New rows and whole-row upserts take the reply's.
- New client-only row field `seen_epoch` (`efs_inode_mem`, zeroed for a new row): the maximum epoch any reply showed.
  `efs_client_epoch_note` raises it under `idx_mu` when the row exists. The 4096-slot hashed table is not usable here (a
  collision reads 0); it stays for the write tags.
- Check, after the fetch: `client_read_run` captures (size, E = row `content_epoch`) at its start. After the fetch,
  if `seen_epoch > E` and the client holds no unpublished data for the inode, the round is stale: `efs_client_stat_refresh`
  and run again, inside the existing 4 rounds (`READ_SNAPSHOT_ROUNDS`). `efs_client_read_refs` does the same test after
  pinning, unpins and returns 0, so the copy path handles it. A row that vanished during the read is also stale.

**Why this catches the zeros.** A zero past a new end needs a mapping (masked or absent) from a GETCHUNKS answered at
the truncate's epoch E1 or later. GETCHUNKS replies are parsed by `efs_client_rpc_getchunks_fileid`, which notes the
reply's epoch before returning the records (inode_rpc.c 3389); a search of the chunk-row install calls in `src/client`
found no other source of server mappings. So at the check `seen_epoch >= E1`. If
`E >= E1` the size was computed after the cut and already ends there. Otherwise the round is repeated. The check must be
after the fetch: another thread's pull can change a mapping between this read's mapping step and its fetch.

**Why the retry ends.**

| Case after a stale round | Outcome |
| --- | --- |
| refresh answers epoch E' | GETATTR is read after the note, so E' >= `seen_epoch`; the row's E becomes E' (size taken, or equal and newer); the next round passes unless another shrink landed |
| reply epoch below `seen_epoch` | fail closed: another stale round, `EBUSY` after four. Not expected: the GETATTR is later than the note, and the allocator skips a number that still has transaction history (init.c, `alloc_inode_unused`). Before build: show that history is never dropped; if it can be, the row needs the generation and the note is reset when the reply's `generation` differs |
| unpublished local data (before or after the refresh) | adopt keeps the local end; the check is skipped; the read is today's |
| refresh finds no inode | return the bytes as read (today's behaviour; nothing to compare with) |
| refresh fails otherwise | the read returns that error, as a failed GETCHUNKS does today. That includes `BUSY` from a stat that lost all `EFS_META_STAT_TRIES` collects on a file under continuous writes |
| a stale or epoch-less reply lowers E again | one more round; the refresh GETATTR carries the epoch |
| four rounds each hit a new shrink | `EFS_ERR_BUSY` → `EBUSY`. A read that succeeds today (possibly with wrong bytes) can fail under a tight truncate loop |

### Replies that give the client a file size

| Reply (client path) | Epoch today | After |
| --- | --- | --- |
| GETATTR (`efs_client_stat_open`, `stat_ino`, `stat_refresh`) | second row read | from the collect |
| LOOKUP (`efs_fuse_lookup_at` 372/395, `lookup_walk` 1373) | 0 | from the collect (LOOKUP_PATH's route to it: check at build) |
| SETATTR incl. truncate (whole-row upserts, ops.c ~1599, ~1742) | second row read | from the collect |
| create/mkdir and replayed op replies (`host_stat_from_row`; ops.c 1427) | 0 | 0: one GETATTR on a truncated file |
| rename, link (upsert only when the local row is missing, ops.c ~1852, ~2013) | check at build | 0 costs one GETATTR on a truncated file, never a wrong read |

### Cost

- No extra RPC unless the epoch moved past the size's. Then one GETATTR and the request is read again. A never-truncated
  file compares 0 with 0.
- Per read request: one more `idx_mu` acquisition and row lookup. Per GETCHUNKS reply: one for the note. **Not measured**;
  measure ior read before and after at build.
- Server: one row read less per GETATTR and SETATTR reply.

### Locks: check before build

`efs_client_epoch_note` takes only its own leaf locks today; the design makes it take `idx_mu`. It runs inside RPC
calls in `inode_rpc.c` (1978, 3389, 3596), and every GETCHUNKS caller reaches it: ops.c 558, `efs_fuse/open.c` 756 and
`put_ticket_owner.c` 79. The K171 session's paths therefore change behaviour although their files do not change. Show
that no caller holds `idx_mu`, or a lock ordered after it, across any of these calls.

### Files

`include/efs/meta_apply.h`, `include/efs/metadata.h`, `src/meta/meta_apply/attr.c`, `src/meta/metadata.c`,
`src/server/raft_host.c`, `src/client/ops.c`, `src/client/read.c`, `src/client/client_internal.h`. None of the files
reserved to the K171 session is edited. `inode_rpc.c` is relied on. `struct efs_inode_mem` appears only in
`metadata.h` and `metadata.c` (allocated and copied in memory, never stored or sent), so `seen_epoch` changes no format;
it adds 8 bytes to each cached row.

### Tests

- Server unit test above (and the `getattr_rev` stubs in `test_lookup_replacement.py`, `test_truncate_read_reuse.py`,
  `test_k121_recapture.py`); a client harness for the adopt rules and the retry table.
- Two mounts: `read_truncate.py --parts gap` with 0 BAD (fails today without timing), then `--parts race`. The gap
  rewrite cases will need their expected values written for the answer to question 2.
- The row's harness, `scripts/evidence/s6/k17_ab.sh` with `k17_ab_report.py`: class `truncate-in-flight` (the shrunk
  version, then zeros to the old length) must read 0. By reading, not run: the design alone removes it, because such a
  read has zeros past the new end and client B only reads. Old data ending at a request step (case 1) would still
  be saved, as class `rest` after a shrink or `rewrite-in-flight` after a rewrite. The harness opens the file for each
  read (`read_file`, `w125_concurrent.py`), so case 2, which needs a held descriptor, is covered by the gap part only.
- Sliced-source tests that cover `ops.c`, `read.c`, `raft_host.c`, `attr.c`.

## Rejected

- Size in the GETCHUNKS reply: the cleanest single view, but a wire change through `inode_rpc.c` (reserved, so it would
  stop here) and a lane collect on every GETCHUNKS.
- GETATTR after every read: one RPC per direct-I/O read.
- A fence or lease on truncate: new protocol; the writer waits for readers.

## What a read may still show after this (needs a D65 answer)

The row's invariant is "the file as it was before or as it is after". Cases 1, 2 and 4 below are neither.

1. **A `read()` over 512 KiB** is several requests, each judged alone: old data ending at a 512 KiB step (a length of
   neither version; 2 in this race), or on a rewrite old bytes followed by new ones. No zeros past the new end. Removing
   it needs one snapshot across requests: not proposed.
2. **Held descriptor, rewrite.** A refresh between `ftruncate(0)` and the write gives size 0; the extend moves no epoch,
   so B reads empty until its next stat or open. Today it reads new data plus zeros. The same staleness exists today
   after any growth by another client. Closing it means a GETATTR per read on a held descriptor.
3. A read inside the 200 ms map freshness returns the complete old version.
4. **D65 is not fully met here.** A client with unpublished data on the file is not checked: it can still read the old
   length with zeros past another client's cut until its own publication resolves. (Cases 1 to 3 have no zero tail.)
5. Same-length in-place rewrite, left open by D65. Not run. By reading: nothing shrinks, so no epoch moves, the check
   never fires, and new and old blocks can mix while the writer writes.
6. `EBUSY` after four shrinks in a row (table above).

## Limits and remaining gates

- One host, loopback, TCP, 3 members. No RDMA run, no load or latency run, no `make test` run: no source changed.
- `match.py` ties a race read to its trace by time and inode for the reads the run printed (12 of 328 BAD), not all;
  the thread id ties request and mapping lines, not pool-thread `H` lines.
- A row evicted and re-created during one read forgets `seen_epoch`; the new row's size and epoch then come from one
  reply, but a mapping noted before the eviction is not counted. Not reproduced.
- Remaining: review of the design; the D65 answers above; the two pre-build checks (locks, number reuse); the fix, its
  tests and a gate.
