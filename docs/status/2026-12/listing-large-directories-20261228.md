# Listing a large directory: cost and repair (2026-12-28)

**Verdict: PASS (TCP and RDMA mounted cells, ASan and TSan unit entries).** Release 1.0.2, item C1 of the client review (row K602);
neighbour [K522](../k/K522.md). Read at `83e7c58bc2` (`claude/102-trial-with-new`).

## The defect

- The first READDIR of a handle fetches the whole directory before it returns any entry
  (`dirh_fill()`, `src/client/efs_fuse/getattr.c`): one metadata request per 256 entries.
- Every later reply walks the held list again from entry 0 (`ll_readdir()`, `src/client/efs_fuse/ll_run.c`).
  A reply holds a fixed number of entries, so the walking grows with the square of the entry count.

## What POSIX asks

- `readdir()`: a name present from `opendir()` or `rewinddir()` to the end of the stream is returned once.
  For a name added or removed meanwhile it is unspecified whether it is returned.
- `telldir()` / `seekdir()`: a position returned by `telldir()` on a stream leads back to the same place on it.
  `rewinddir()` ends the life of earlier positions.
- `rewinddir()`: the stream refers to the current state of the directory, as after a new `opendir()`.

## The cookie today

The FUSE offset is the index in the handle's list: 1 is `.`, 2 is `..`, entry `i` has `i+3`. The list is only
appended to and lives until RELEASEDIR, so an earlier position stays good.

## What the server can continue from

`EFS_MSG_INODE_READDIR` continues from a position made of a source number and the last name scanned
(`after_src`, `after_name`), strictly after that name. It keeps nothing between requests.

- Names added or removed between two requests: the scan is in name order in each source, so a name that
  stays is not skipped, also when the name in the position was removed.
- Change of the metadata leader or of the answering member: every page is served after its own ReadIndex and
  the position is a name, so any member can continue it. A failed request is repeated from the same position.
- Directory layout change (more than 65,536 entries, LOCAL to SPLITTING to HASHED): no name is skipped, but a
  name already returned from source 0 can be returned again by its new lane
  ([split frontier](../2026-10/readdir-split-frontier-20261021.md)). The client drops repeats by name
  (`readdir_collect_page()`).

So the request keeps "exactly once" only together with the client's set of names already seen.
A FUSE offset (64 bits) cannot carry a source and a name, and `seekdir()` can go back to any earlier place.

## Repair

**(a) A reply starts at its offset.** The first entry of a reply is index `off - 2` (0 for `off <= 2`).
No change in what is returned.

**(b) Entries are fetched as they are read.** The handle keeps its list and name set, plus the server
position and the `done` flag. A READDIR fetches pages only while it has no entry to give at its offset and
the server is not done. Offsets stay the list index, repeats are still dropped, so "exactly once" holds with
today's request. Details:

- An empty reply (end of directory) is sent only when the server said `done`.
- A failed page leaves the list and position as they were; the next call continues there.
- The permission check and the directory's and parent's mode stay once per handle.
- A directory of up to 256 names needs the same requests as today.
- Virtual directories are filled at once, as today.

What (b) does not change: a listing read to the end still holds every entry until the handle closes. Holding
less needs a way to go back without the list; that is not part of 1.0.2.

What (b) does change for a caller: the listing is read over the whole time of the reading, not at the first
call. A name added or removed meanwhile may or may not appear (unspecified by POSIX). If the directory is
removed meanwhile, the next page returns `ENOENT`, which the C library reports as end of directory; a local
Linux file system does the same.

**K522 (`rewinddir()`)** is not part of 1.0.2 (user, Dec 28). The repair on top of (b) is kept on
`claude/k522-rewind`.

**Who touches a handle.** Upstream Linux `fuse_readdir()` (`fs/fuse/readdir.c`) holds the open file's
`ff->readdir.lock` around the whole READDIR (the host's kernel source was not read), and `getdents64()` also takes
the file position lock. So two threads that share a descriptor do not reach one handle at once.

## Results

The 100,000-name figures below ran at `4fab74ef19` on the older base `claude/102-trial-with-new`; the base arm is
`83e7c58bc2`, the same tree with the three client files reverted. The rerun on `claude/102d-k602` is in the next
section. fcstor004, a shared host with other sessions' runs on it (load 2 to 66), private three-member loopback
cluster with fault-hook daemons (`tests/faults/efsd`), stores on `/data1/01`, two mounts, buffered I/O, empty files.
One run per cell: the times show size, not precision. The mounts were under the run directory on `/data1/01`, not
under `/tmp/efs/mounts/<run>` as `AGENTS.md` asks.

Counts of the unit test (`tests/test_readdir_large.py`, fake server, 4 KiB replies):

| Names | List steps, base -> head | Requests before the first entry, base -> head | Requests in all |
|---|---|---|---|
| 1,000 | 4,578 -> 1,009 | 4 -> 1 | 4 |
| 10,000 | 404,291 -> 10,080 | 40 -> 1 | 40 |
| 100,000 | 39,186,708 -> 100,783 | 391 -> 1 | 391 |

Mounted, 100,000 names. The directory was being split: one TCP listing received 100,005 names for 100,000, and the
client dropped the five repeats.

| | base, TCP | head, TCP | head, RDMA |
|---|---|---|---|
| requests before the first entry | 391 | 1 | 1 |
| first entry | 0.206 s | 0.001 s | 0.001 s |
| last entry | 0.364 s | 0.331 s | 0.351 s |
| `ls -f \| head -1` | 0.212 s | 0.013 s | 0.014 s |
| `rm -r` | 661.7 s | 611.9 s | 663.8 s |
| 32 open handles on 10,000 names, one reply each: efs-fuse resident memory | +125,520 kB | +2,848 kB | +2,872 kB |

Head cells, all PASS on TCP and on RDMA: every name exactly once by `ls -f` and `find`; `seekdir()` back and
forward; three listings while the other mount added and removed names; names created, removed and renamed between
pages with the name the next page continues after removed 77 times (19,987 names, none missing or twice); two leader
changes between pages; the member that served the last page stopped, later pages from another; two members stopped
in the middle, `readdir()` failed with `EBUSY` (now `EIO` after 30 s, below) and the same descriptor then returned the rest exactly once
(compared with the base below); two threads on one descriptor; `rm -r`; POSIX suite
`--filter dir` 71 of 71 and `--filter readdir` 4 of 4. A member resumed after missing 3,000 creates, asked
directly, did not end a listing early: on TCP it refused (`EFS_INODE_RPC_NOT_PRIMARY`), on RDMA it served all
3,000. Through the mount this is NOTRUN: all 12 pages of that directory came from member 2. In the RDMA run every
connection of both mounts and all three members used RDMA, no TCP after setup.

Linux (fcstor004): `asan-check` entries `opendir_authority_errno`, `readdir_large`, and `tsan-check` entry
`readdir_large`, each `VERDICT: PASS`; `test_k465_long_listing` (ASan and TSan flags),
`test_readdir_permission_authority` and `test_readdir_collection` (ASan) rc 0; `test_sanitizer_gate` PASS.
Mounted on the same tree, TCP, all rc 0: `test_ao_readdir_live`, `test_k48_readdir`, `test_k171_exit_overwrite`,
`test_k226_lock_release_mounted`.

Not run: a sanitizer build of `efs-fuse` on a mount (so no TSan run of the two threads on one descriptor); the whole `make test` / `test-long` / `test-slow` lists.

## Rerun on `claude/102d-k602` (base `claude/102-decided` `f6cfa91a19`)

Source `6422c92461` for build, tests and sanitizers; the outage cells and the TSan entries again at `d1c63f9bc3`
(script change only). fcstor004, shared, at most 6 jobs; stores on `/data1/01`, mounts under
`/tmp/efs/mounts/k602-6422`. All PASS:

- The 22 tests and slicers of the changed files and functions (`test_readdir_large` among them).
- `asan-check`: `opendir_authority_errno`, `k226_record_lock_release`, `readdir_large`, `k518_lock_window`,
  `k410_setattr_busy`, `k510_open_trunc`, `k510_truncate_caller`, VERDICT PASS (7 run). `tsan-check`: the same without
  `opendir_authority_errno` (not a TSan entry), VERDICT PASS (6 run). `test_k465_long_listing` with both flag sets,
  `test_readdir_permission_authority` and `test_readdir_collection` with ASan.
- Mounted, TCP: `test_k171_exit_overwrite`, `test_k226_lock_release_mounted`, `test_ao_readdir_live`,
  `test_k48_readdir` (now mounts under the host's mount root).
- `listing_live.py --names 10000` on TCP and on RDMA: every cell above; no TCP after setup on RDMA. The churn
  listings took 0.02 s each, so only 2 or 3 changes fell inside one; the 100,000 run is the stronger churn proof.

**A directory that changes from local to spread between two pages** (`listing_cells.py spread`, fault build with
`EFS_FAULT_DIR_SPREAD_MIN=4000`, TCP and RDMA): 3,000 names, one reply read (next page from source 0), then the other
mount creates 3,000 more. Later pages reached source 64. Both when the creates had ended before reading went on and
while they ran: every one of the 3,000 first names exactly once, no name twice. The unit tests do not keep a client
position across a real layout change; this cell is the proof.

**What changes for a program when members stop.** For the release notes: a started listing can fail part way after
30 s if two of three servers are away; 1.0.1 served it from memory.

A later page waits as the first one does: `dirh_page()` asks again until the request's end (30 s without progress,
D64; each page a member serves renews it) and then `readdir()` returns `EIO`, never `EBUSY`; a killed caller leaves
within a second. The request itself still stops at 16 attempts, which is why the earlier build (`4b60b87a91`)
failed with `EBUSY` after 16 to 22 s. `test_k465_long_listing` covers it on a fake clock: busy for 25 s, then listed
(before the repair `EBUSY` after 17.5 s); busy throughout, `EIO` at 30 s; a killed caller leaves.

Measured with `listing_cells.py outage` (members 2 and 3 stopped, 10,000 names), repaired at `37cdde7e46` on TCP and
on RDMA with the same figures, base on TCP:

| Members stopped | base | repaired |
|---|---|---|
| before the first `readdir()` | `EIO` after 30.0 s | `EIO` after 30.0 s |
| after the first `readdir()` | no error: all 10,000 names from the client's copy | `EIO` after 30.0 s, 256 names in; the same descriptor then returns the rest, each once |
| after it, for 25 s | (not run) | no error: all 10,000 names, 25.0 s |

At `37cdde7e46` the tests, slicers, ASan (7 run) and TSan (6 run) entries, the four mounted tests, `listing_live` on
TCP and RDMA and both `spread` cells passed again. `test_env_inventory` passes on the Mac; on the host it is NOTRUN
(the tree there has no `docs`).

**What else waits while a listing does.** For the release notes: while a listing waits for members, `creat()` in that
directory from the same mount waits behind it (30 s, then its own 30 s), and lookups behind that `creat()`. A listing
waiting for its first page did the same in 1.0.1; new is only that it can now happen part way through.

By source (upstream Linux 5.14; the host's kernel source was not read): `iterate_dir()` holds the directory's
`i_rwsem` shared over the whole FUSE READDIR; `open(O_CREAT)`, `mkdir()`, `unlink()` and `rename()` take it
exclusive; a lookup that is not cached takes it shared and so queues behind a waiting writer. The mount asks for
`FUSE_CAP_PARALLEL_DIROPS` (`plock_init.c`), so lookups run beside a listing when no writer waits. `FOPEN_CACHE_DIR`
is not set and would not change these locks.

Measured (`listing_cells.py locked`, TCP, members 2 and 3 stopped, all calls ending `EIO`), with the same figures on
this branch mid-listing (`7c45746dc5`) and on `156e831bb7bd` during its first page:

| Started while the listing waits | listed directory | neighbouring directory |
|---|---|---|
| `creat()` | 59.0 s | 30.0 s |
| `stat()` of an uncached name, after that `creat()` | 87.0 s | 58.0 s |
| `stat()` of an uncached name, no `creat()` | 30.0 s | 30.0 s |

The neighbour's `stat()` also waits behind the neighbour's own `creat()`; that is every FUSE directory with a call
outstanding. `mkdir()`, `unlink()` and `rename()` were not measured.

**Two other changes a program can see.**

- `rewinddir()` on a half-read directory (by the code, not measured): the handle keeps the names it holds, so
  those are the old ones and the rest is read now. The base gave one old listing. Neither refreshes on
  `rewinddir()`; that is [K522](../k/K522.md), still open and not repaired here.
- The other mount empties and removes a directory in the middle of a listing (`listing_cells.py removed`, TCP,
  10,000 names, at `8897658009`): the base serves all 10,000 held names. Repaired, the next page gets `ENOENT`:
  `getdents64()` returns it after 256 names, and `readdir()` reports the end of the directory with `errno` 0, as
  on a local Linux file system.

## Memory

An entry is `struct readdir_ent`, 400 bytes on x86_64 (256 of name, 144 of `struct stat`). A listing read to the
end holds all entries until the handle closes, before and after: about 40 MB for 100,000 names, in an array grown
by doubling (52 MB reserved). Partly read handles now hold only what was read (table above). The set of names
seen is now held until the listing is done, not only during the first call.

## Reproduce

On a mount host with the pinned libfuse, in a built tree (`make all tests/faults/efsd`):

```
EFS_STORE_ROOT=<run dir on a data slot> EFS_MOUNT_ROOT=/tmp/efs/mounts TMPDIR=<local> \
  python3 scripts/evidence/k602/listing_live.py --work <new dir under the run dir>
EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 ... --bind <the card's address>
... --base          # an unrepaired build: counts and times only
EFS_STORE_ROOT=... python3 scripts/evidence/k602/listing_cells.py spread --work <new dir>
EFS_STORE_ROOT=... python3 scripts/evidence/k602/listing_cells.py outage --work <new dir> [--base]
EFS_STORE_ROOT=... python3 scripts/evidence/k602/listing_cells.py removed --work <new dir> [--base]
EFS_STORE_ROOT=... python3 scripts/evidence/k602/listing_cells.py locked --work <new dir> [--base]
```

Run directories, kept: `fcstor004:/data1/01/k602-4fab` and `/data1/01/k602-6422`.
