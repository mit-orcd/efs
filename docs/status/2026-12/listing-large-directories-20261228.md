# Listing a large directory: cost and repair (2026-12-28)

**Verdict: design. No run yet.** Release 1.0.2, item C1 of the client review (row K602, being written);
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

**K522 (`rewinddir()`).** With (b) a READDIR at offset 0 on a handle that holds entries only has to drop the
list, name set, position and `done` flag. It is taken, as its own commit.

## Proof

Red first, as counts: list entries visited per listing at 1,000, 10,000 and 100,000 names, and metadata
requests before the first entry is returned. Then the unit and slicer tests of the listing code, ASan and
TSan, and mounted runs over TCP and RDMA with 100,000 names (layout recorded), also with a second mount
adding and removing names.
