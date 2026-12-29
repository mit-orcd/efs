# Repeated work in the client: Grok's ten points, checked in the source

Dec 29, 2026. Grok read the FUSE client for requests, copies and waits it could save and named ten points. Fable had each
point read in the source at devel `21d19c70ef` (three readers, each told to refute it) and checked five again by hand
(`efs_fuse/lookup.c` 21-22, `efs_fuse/open.c` 1647-1652, `data_commit.c` 583-594, `efs_fuse/main.c` 507,
`efs_fuse/ll_run.c` 708-750). **Nothing was built, run or measured.** Every count is a count of calls in the code, none
is a time. Paths are under `src/client/`. A chunk is 128 KiB, a group is 64 chunks (8 MiB).

Two words used below: a file is in **shared** mode on a mount that holds no exclusive right on it, and in **exclusive**
mode once the mount holds that right (a delegation).

## Verdicts and rows

| # | Point | Verdict | Goes to |
|---|---|---|---|
| 1 | the kernel caches nothing: timeouts 0, no cached "no such file", direct I/O on every file | holds | new row [K639](../k/K639.md) |
| 2 | a shared write refreshes, pulls mappings and publishes before it returns; one write per file at a time; small writes stay shared at first | holds, two parts corrected | new row [K640](../k/K640.md); [K400](../k/K400.md) one line |
| 3 | a shared read that finds its data cached still makes three requests; mappings are read again across groups | holds, one part corrected | new row [K641](../k/K641.md) |
| 4 | lookup and getattr of a regular file ask the server twice | holds, and also for the exclusive owner | new row [K642](../k/K642.md) |
| 5 | a first open makes four requests; create asks for the parent again | partly | new row [K643](../k/K643.md) |
| 6 | a cached partial read copies the whole chunk; the head is fetched before the rest | partly | [K266](../k/K266.md), new lines |
| 7 | readdir collects everything first, has no READDIRPLUS, rescans on each continuation | partly | [K602](../k/K602.md), new lines; [K522](../k/K522.md) for what was seen beside it |
| 8 | each fsync() starts one thread per member and shares no COMMIT | holds | new row [K644](../k/K644.md) |
| 9 | a mapping pull across groups starts up to 15 threads per call | holds | row [K644](../k/K644.md) |
| 10a | truncate asks for attributes before and after | holds, more than claimed | row [K642](../k/K642.md) |
| 10b | a partial write is copied twice | holds for the patch path | [K366](../k/K366.md), one line |
| 10c | every delegated read and write takes one mutex | partly: held only for field updates, never across I/O | no row |

## What the source shows

**1, kernel caching ([K639](../k/K639.md)).** `fill_entry` sets `attr_timeout` and `entry_timeout` to 0.0 (`efs_fuse/lookup.c`
21-22); GETATTR and SETATTR reply with 0.0 (`efs_fuse/ll_run.c` 117, 144). A name that does not exist is answered with
`fuse_reply_err` (about 66), so the kernel keeps no negative entry. `fuse_fi_direct_io` sets `direct_io = 1` and
`keep_cache = 0` for every open and create (`efs_fuse/open.c` 1647-1652, `efs_fuse/namespace.c` 254). No option, lease
or delegation changes any of it (`efs_fuse/main.c` 1225). So every `stat()`, every path component of every `open()` and
every `read()` reaches the mount process, also on a file this mount holds exclusively. This is how the client keeps two
mounts in agreement today, not an oversight; a repair needs a right the servers can take back, with the kernel's cache
dropped at that moment.

**2, shared write ([K640](../k/K640.md)).** `shared_write_refresh` (`efs_fuse/write.c` 689-721) drops clean cached chunks and pulls
the mappings, one GETCHUNKS per group touched; `shared_write_finish` (723-757) uploads and reports before `write()`
returns. `O_APPEND` skips the drop and the pull. `efs_delegation_write_begin` admits one shared write per file per mount,
whatever the chunk. Corrected: a file this mount created can be exclusive from its open (`efs_fuse/open.c` 834, 885); a
write of 128 KiB or more asks for the exclusive right in the same call; only smaller writes wait until the third data
operation on the file, reads counted, and after a loss or refusal that threshold doubles. In exclusive mode writes skip
both steps, but still do not run side by side: asynchronous direct I/O is switched off (`efs_fuse/plock_init.c` 869-871),
which is [K400](../k/K400.md).

**3, shared read ([K641](../k/K641.md)).** `shared_read_round` (`read.c` about 3477-3630): GETATTR, GETCHUNKS, closing GETATTR, three
requests when the data is cached and the read stays in one group; the closing one runs beside the last fetch. Across G
groups: G mapping requests, then G-1 of them again, one after another. Corrected: only mappings are read again, not data,
and the boundary is the 8 MiB group, not the chunk. Exclusive reads take another path.

**4 and 10a, repeated attribute requests ([K642](../k/K642.md)).** For a regular file, LOOKUP calls `lookup_parent` a second time
(`efs_fuse/lookup.c` 377, then 283) and GETATTR asks a second time (`efs_fuse/getattr.c` 125, then 138-139) unless the
server marked the row as not cached and this mount holds no exclusive right (`efs_fuse/delegation.c` 1853). The exclusive
owner is never in that case, so it asks twice as well (`ops.c` 1592). `ftruncate()` makes about 3 to 4 GETATTR requests
and `truncate(path)` 4 to 5 (`efs_fuse/namespace.c` about 815 and 884, `ops.c` about 2215, then the reply's own
getattr), although SETATTR already returned the row.

**5, open ([K643](../k/K643.md)).** A first open of an existing regular file has four request sites: GETATTR (`efs_fuse/open.c` 1725),
file id (797), lease (819), delegation view (1767); the kernel's LOOKUP comes before them. Corrected: the striped lock
covers only the second and third. Create asks for the parent's attributes again (`efs_fuse/namespace.c` 118) although the
LOOKUP just before returned them.

**6, partial reads (K266).** In shared mode a cached partial read copies the whole chunk into a pool buffer and then the
range out; a miss fetches into the pool buffer, copies 128 KiB into the cache (`read.c` 1623) and then the range. In
exclusive mode a read inside one chunk copies only its range. Not as claimed: the first partial chunk is fetched together
with the whole chunks after it; it is the second partial chunk, the tail, that waits for the next batch, so a read of two
partial chunks runs head, then tail.

**7, readdir (K602 and [K522](../k/K522.md)).** The first READDIR fills the whole listing before it replies (`efs_fuse/getattr.c`
348-352), which is K602. There is no `readdirplus` handler (`efs_fuse/main.c` 507), so `ls -l` makes one LOOKUP per
entry, and with point 4 two requests per regular file. Not as claimed: a continuation does not ask the servers again; it
skips in memory from entry 0, which K602 already names. Seen beside it ([K522](../k/K522.md)): `dh->listed` is set once
(`efs_fuse/getattr.c` 209) and tested at `efs_fuse/ll_run.c` 708 and 713, and nothing clears it when a READDIR arrives
with offset 0. So after `rewinddir()` the same descriptor would return the listing of its first read. POSIX: after
`rewinddir()` the stream refers to the current state of the directory, as `opendir()` would. This is [K522](../k/K522.md), already shown on a mount (release 1.0.3).

**8 and 9, threads per call ([K644](../k/K644.md)).** `stripe_prove` calls `pthread_create` once per member with a pending fragment
and joins them (`data_commit.c` 585-593, 604, 627), also for one member; each sends its own DATA_COMMIT (328), which
has no payload, and fsync() calls running at the same time do not share one. `pull_groups_parallel` (`ops.c` about
1188-1223) creates and joins 1 to 15 threads for a pull over more than one group, although the lasting read pool
(`read.c` about 2082) already runs mapping jobs.

**10b and 10c.** A partial write is copied into a bounce buffer (`efs_fuse/write.c` 955) and again into the chunk cache
when the patch succeeds; whole chunks are copied once. The delegation mutex (`efs_fuse/delegation.c` 44) is taken about
3 times per read and 5 per write, for field updates only, and released around requests and waits (1032-1176).

## The six rows

All: State OPEN, Blocks alpha no, Track client, release not decided (Mike's). Kind performance by
reading, not measured; each owes a count of requests per call on a physical host before a repair. The rewind point has no
new row: it is [K522](../k/K522.md).

| Row | Title | Invariant |
|---|---|---|
| [K639](../k/K639.md) | the kernel caches no attributes, names or file data of a mount: every stat(), path lookup and read() reaches the mount process | what this mount holds a recallable right on is answered from the kernel's cache until the right is recalled |
| [K640](../k/K640.md) | a write() in shared mode drops cached chunks, pulls the mappings and publishes before it returns, one write per file at a time; a small write gets the exclusive right only at the file's third data operation | an uncontended file is written in exclusive mode from its first write |
| [K641](../k/K641.md) | a read() in shared mode makes three metadata requests although its data is cached, and reads mappings again for every group it crosses | a cached read of an unchanged file costs at most one request |
| [K642](../k/K642.md) | lookup and stat() of a regular file ask the servers twice, also on the mount that holds the file exclusively; truncate asks for attributes 3 to 5 times | one attribute request per call, none where the mount holds the exclusive right |
| [K643](../k/K643.md) | the first open() of a file makes four requests after the lookup, and a create asks for its parent again | one request per open of an uncontended file |
| [K644](../k/K644.md) | fsync() starts one thread per member on every call and shares no COMMIT between calls; a mapping pull over several groups starts up to 15 threads per call | no thread is created per call on the write, sync or read path |

[K639](../k/K639.md) is the largest: NFS answers repeated stat() and open() calls from the kernel, EFS answers none, which bears on the goal
of being faster than NFS with three servers. It is a design step with a recall protocol, not a small repair, and [K640](../k/K640.md) to
[K643](../k/K643.md) become smaller or vanish where it applies. [K634](../k/K634.md) is the server's side of [K642](../k/K642.md).
