# Does devel open a cluster made by 1.0? (2026-12-23)

Purpose: the early 1.0.1. Test only, no product code. Branch `claude/compat-101`, from devel `a3cb44c19`.

Old: `d6c2a095ec2a` (tag v1.0.0-alpha). New: `a3cb44c19` in the second round (kill -9, cut image, clean-up), `5d9f52c40` in
the first; between the two only the client's `delegation.c` and `inode_rpc.c` differ. **All of it is TCP, with all three members and the mount on
one host.** The path meant for 1.0.1 is the full stop: unmount every mount, stop every server, change every binary, start the servers, mount;
the stores stay.

| Cell | What | Result |
|---|---|---|
| **kill -9** | all three 1.0 servers killed under twelve writers, then all on devel (`a3cb44c19`), two runs | **PASS**: 4,559 and 4,930 calls whose `fsync()` had returned 0, none lost; 8,051 old entries, 0 differences |
| **clean stop, 3 roots per member** | take-over at `a3cb44c19`, two runs | **PASS**: 8,051 entries, 0 differences |
| **clean-up** | 1.0's files overwritten or deleted under devel | **PASS**: no unused fragment of 1.0 left on any of the nine roots; an emptied file system leaves none at all |
| **cut image** | 1.0 follower killed while it installs a 1.0 image, then all on devel | **PASS**, 3 of 3 with rows already changed, 1 of 1 before the first: devel starts, takes a new image, same digests |
| control | 1.0 stopped and started again on a copy of its own stores | PASS: no difference |
| (a) | all servers and the client changed to devel, cluster stopped in between; one run | **PASS** |
| (b) | one server after another changed to devel while a 1.0 mount writes | no failed call, no wrong content; **not a supported path** (group image, below) |
| (c) | 1.0 client on devel servers; devel client on 1.0 servers | PASS, both |
| (d) | back from devel to 1.0 on the stores of (a) | opened, all contents equal; no promise |
| image, 1.0 to devel | devel follower asks a 1.0 leader for the group image | **FAIL: refused, asked again without end** |
| image, devel to 1.0 | 1.0 follower asks a devel leader for the group image | **FAIL: refused, asked again without end** |
| finish | all three members on devel after either failed image | PASS, both: the stuck member caught up within 1 s; same `kvdigest` of both groups on all three members; old files show no difference |

Do not run the two builds in one cluster.

## Take-over after kill -9

Twelve writers each repeated `pwrite()` of a new file, overwrite of one file at the same size, `rename()` and `unlink()`, every step followed by
`fsync()` of the file and of the directory. After 12 s all three 1.0 servers got SIGKILL within 9 ms (run 1) and 2 ms (run 2), then the 1.0 mount.

Entries in each member's raft log beyond its durable applied index at the kill, read by starting each member alone with 1.0 on a copy of the stores
(alone it has no majority and commits nothing). Devel's s1, started first, showed the same numbers on the real stores:

| | s1, group 0 / 2 | s2 | s3 |
|---|---|---|---|
| run 1 | 27 / 4 | 6 / 0 | 5 / 0 |
| run 2 | 16 / 1 | 22 / 0 | 15 / 0 |

- Devel started 3 of 3, status OK within 0.3 s, and all members applied the same index of both groups.
- Every name whose last call had returned from `fsync()` was compared: 2,481 and 2,673 names, 0 wrong, 0 unreadable. The twelve calls cut by the
  kill (run 2): eleven new files, three with the full new content and eight with 0 bytes; one `rename()` not done, content right.
- **Files the killed mount was writing answer `EIO` until the operator fences its session.** `stat()` of 5 of 2,493 files (run 1) and 8 of 2,685 (run 2)
  returned -1 `EIO` after 30 s, `unlink()` likewise. This is limit P25 and not the take-over: on copies of run 1's stores 1.0 and devel failed
  on the same five files, in each of four passes over 2 minutes. After `efs-mgmt raft-session NODE:PORT fence UUID` (the
  [documented step](../../how-it-works/failure-routes.md#raft-rights-holder)) all 2,685 `stat()` calls returned 0 within 0.2 s and every file could be deleted.
  The full stop unmounts every mount first and does not meet it; after a crash the 1.0.1 notes should name the step.
- SIGKILL is not a power loss: what the servers had written stayed in the kernel's page cache. A host failure was not run.

## Can a 1.0 group image lie on disk when devel starts?

Yes, in both places, and neither stops the start (`src/server/raft_host.c` at `a3cb44c19`):

- **Leader:** a finished `mdraft/snap-<group>-<index>.kvx` stays. Devel never opens an existing one: it makes a new export in its own format, and
  removes the old file after that group's next finished export.
- **Follower:** a half-received `.part` file is deleted at start (`host_snap_drop_parts`). If the import had begun to change rows, a durable mark is in
  the store, the same key in both builds; devel then logs "an import was cut off", neither applies nor campaigns in that group, and asks for a new image.

Run: s3 was stopped (SIGSTOP) while 16,000 symlinks were made, then took a 1.0 image of group 2 (88,569 rows against its own 40,567) and got SIGKILL 6, 10 and 14 ms
after "import open"; then the full stop and devel on all three. On disk at devel's start: a finished 1.0 image on s1 and a `.part` on s3. All three times s3 logged the
cut import with 9,000 to 33,000 of the 48,000 changed rows already in its store, and had devel's image installed 0.2 s later; same `kvdigest` of both groups on all three
members, all 8,051 old entries and all 16,000 symlinks right. One further kill came before the first changed row: no mark, same good end. Four kills came too late
(image already installed; the import takes 20 to 70 ms) and count only as clean stops; all four ended well.

## 1.0's fragments after overwriting and deleting

Three roots per member. After the take-over 3,963 files were overwritten under devel (half in place, half by `truncate()` and write) and 3,987 deleted.
1.0 had written 642 segments and 58,626 fragments on nine roots. Within 100 s all segments and all but 21 fragments were gone. Those 21, of 7 files
overwritten in place, are in use: the chunk's live row still names them as the base under newer spans (at most 8 per chunk). In all, 201 fragment positions had
two generations on one member; `efs-mgmt raft-getchunks` named every one of them, and none was on two roots. After deleting everything: no file left under
`data/` on any root. The mirror showed no difference. **1.0 on its own stores leaves the same 21 and the same 201**, so neither comes from devel or from K462.

The logs of the first devel run and of the 1.0 control say FAIL for the 21 (and that of the first devel run for 15 more; those are probably files deleted under one name while a hard link remained, which the repeat left out): the
check first counted every old fragment. It now leaves out those the live row names; the kill -9 run passed with it.

## The two things a mixed cluster meets

1. **The build id in HELLO.** The protocol number is 26 in both trees, but `efs_peer_hello_decode`
   (`src/common/record_decode.c`) also compares the build id, in both trees. 1.0 members refuse the HELLO of a changed
   member about every 2 s: "HELLO rejected: node (...) runs build '5d9f52c40' ...; this node is build 'd6c2a095ec2a' ...
   refusing join". Members already in the committed membership went on all the same: raft, uploads and reads between
   them do not depend on it. Clients of the other build were not refused either. So L23 of the 1.0 release notes ("a peer or
   client of another build: the connection is refused") does not describe what happens. A new or replaced member of the other build cannot join (by source;
   not run).
2. **The metadata group image** (raft InstallSnapshot) changed its format without a new number (K352, `e59a5b986`): devel
   writes a 24-byte header `EFSKVX02`, 1.0 a 4-byte count. Each build refuses the other's image before a row is applied
   (`EFS_ERR_PROTO`). Devel logs "kv-snap: image header is not EFSKVX02 (old or foreign format); refusing", rc=-7. 1.0
   logs only "raft-snap: import open group=0 rc=-7 n_in=0" (by source, `rd_head` in its `kv_snap.c` reads "EFSK" as a row count too
   large for the file).

   What follows in a mixed cluster: the follower stays at its old applied index and the leader sends the image again at
   once, for as long as the two builds stay. In 20 s the devel follower stood at 161931 while the leader went to 162851;
   the 1.0 follower stood at 161880 while the leader went to 162803. A restart of the devel follower did not help.
   Cost: 84 exports of 9.7 MB by the leader and 439 refusals by the follower in about 45 s, on this small key space; 148 refusals in the other
   direction in about 25 s.
   `efs-mgmt status` said "Cluster state: OK" and "Protection: full" all the time. Calls on the mount still succeeded, since
   the other two members are a majority; the metadata then has no spare member, and with one more lost, calls would wait
   (by source; not run).

   When a member needs an image: when it is further behind than the leader's kept log, 512 MiB of commands per group
   (`EFS_RAFT_SNAP_BYTES`), or when it is new. Restarts of a few seconds as in (b) never got there, which is why (b) passes.
   The image cells force it with `efs-mgmt raft-resync`; the control, 1.0 to 1.0, installed it within 1 s.

## Source review, `git diff d6c2a095ec2a a3cb44c19 -- src include`

57 files, 1902 lines added, 614 removed. **No changed encoding of an existing raft command or stored row, and no new raft command.**
No diff at all in `src/raft`, `src/meta`, `src/wire`, `include/efs/protocol.h`, `include/efs/wire.h`, `handler.c`, `record_decode.c`, `member_store.c`.
Names of fragment and segment files and the LSM segment format are unchanged.

| Files | Read | Touches stored bytes or messages |
|---|---|---|
| `src/server/`: `raft_host`, `store`, `writer`, `recovery`, `reclaim`, `packer`, `cluster`, `peer_pool`, `read_proof` (`.c`); `server_internal.h`, `status_batch.h`, `pack_band.h` | in full | the three rows below |
| `src/kv/`: `kv_snap.c`, `kv_lsm.c`, `kv_lsm_internal.h`, `kv_seg.c`; `include/efs/kv_snap.h` | in full | group image only |
| `src/common/`: `rdma.c`, `request_receipt.c`, `telemetry.c` | in full | no |
| `src/common/fragment_layout.c`, `include/efs/fragment_layout.h` | in full | a new file name form; called by nothing |
| `include/efs/`: `condclock`, `settings`, `storage_capacity`, `telemetry`, `wb_recovery` (`.h`) | in full | no |
| `src/client/`: `write.c`, `inode_rpc.c`, `node_cache.c`, `client_internal.h`, `ops.c`, `read.c`, `rw_span.c`, `rw_span.h`, `stage_evict.c`, `stop_control.h` | in full | no; same requests, resent at other times |
| `src/client/efs_fuse/`: all 15 changed `.c` and `.h` files | in full | no |
| `src/client/bufpool.c`, two `README.md` | in full | no |
| `src/bench/`: `bench_local.c`, `kv_bulk.c` | in full | no; `kv_bulk` reads the new image header |

Unread: nothing. Read by one person, once; no second reader.

| Change without a new number | Place | Effect | Exercised here |
|---|---|---|---|
| Group image header `EFSKVX02` (K352) | `src/kv/kv_lsm_internal.h` (KV_IMG_*), `src/kv/kv_snap.c` (img_hdr_get, export) | above. The files `snap-*.kvx` are made for sending and are not read back as stored state | yes |
| Root chosen for a new fragment: `path_spread_hash` mixes the inode differently (K462) | `src/server/server_internal.h`, used in `store.c`, `writer.c` | another root on a member with several; lookups walk all roots, so both builds should find both placements | yes: three roots per member, reads, overwrites and clean-up |
| HELLO sent again when `used` crosses a band (K423) | `src/server/cluster.c`, `pack_band.h` | an existing message at new times; refused by build id like any other | no (0.3% used) |

Behaviour only, same bytes: the rebuild reply's code is handed on instead of `EIO`; inbox coalescing (K427); an unformed seed takes
no raft message (K498); kept barrier history (K299); `statvfs()` free space now without the physical reserve (K443), so
`f_bfree` and `f_bavail` can differ between the builds on the same data. `fragment_layout.c` is new and called by nothing.

`a3cb44c19` to devel `287991959`: `efsd.c` only (accept loop and its log lines). The cells were not repeated on that head.

## Details of the first round

- **Data** (written by 1.0): 20,100 files, 2.59 GB in 50 directories; 4 KiB `pwrite()` in place followed by `fsync()`, before and after
  packing; 50 hard links, 50 symlinks, 50 renames across directories, 50 xattrs; `chmod()`, `utimensat()`; files shrunk, extended and sparse; 200
  `unlink()`. The packer ran until no candidate was left: 633 segments, about 12,000 files. Clean unmount, orderly stop.
- **Checks**: contents against a local mirror that received the same calls; stat fields (type, mode, nlink, uid, gid, size, mtime, ctime,
  inode, blocks, symlink target, xattrs; not size and blocks of directories) against what 1.0 itself said after a remount.
- **(a)**: 3 of 3 servers start; status OK and protection full at the first look; 20,052 entries, 0 read errors, 0 differences. After
  new files, append, changes to old files, `unlink()`, `rename()`, unmount, stop and restart: 20,302 entries equal to the mirror.
- **(b)**: s3, s2, s1 changed in turn under four writers: no call returned an error and 4,437 of 4,437 files whose `fsync()` returned 0 read back right.
- **(c)**: each client read all old entries without a difference, wrote, and the servers' own build read the result equal.
- **(d)**: 1.0 opened the stores after devel's writes: status OK, 20,553 entries equal to the mirror.

## Environment and how to repeat

- fcstor003 (tracker hold, activity cluster), RHEL 9.8, EPYC 7402P, xfs on NVMe, gcc 11.5, libfuse 3.18.3. Three servers, 2+1, on one
  host, TCP, one root of 500 GiB quota each (second round: three), two metadata groups. Default build, buffered I/O.
- Builds: `git archive` of each commit, then [build.sh](../../../scripts/evidence/compat101/build.sh): `make -j12 EFS_GIT_ID=<commit> EFS_GIT_DESCRIBE=<commit> EFS_GIT_BRANCH=compat101 efsd efs-fuse efs-mgmt`. The
  id must be given: without `.git` both trees would report the same id and the HELLO gate would be open. sha256 of `efsd`:
  1.0 `afff985335c4`, `5d9f52c40` `8dce5d9c52fc`, `a3cb44c19` `bc61260c2f44`.
- Trees in `~/orcd/scratch/efs/<commit>-compat101`, the script and its logs in `~/orcd/scratch/efs/compat101`. Paths, address and ports are at the
  top of [cell.py](../../../scripts/evidence/compat101/cell.py). In a screen, one step after another (they share the ports):

  ```
  python3 cell.py populate
  for c in control a c2 b; do python3 cell.py copy $c; python3 cell.py $c; done
  python3 cell.py copy d a; python3 cell.py d
  for c in snap rev; do python3 cell.py copy $c; python3 cell.py $c; python3 cell.py finish $c; done
  ```

  Second round (`a3cb44c19` is the script's default; the first round needs `CELL_NEW=5d9f52c40`):

  ```
  python3 cell.py mpopulate
  python3 cell.py copy mkill mbase; python3 cell.py mkill
  for v in d6c2a095ec2a a3cb44c19; do python3 cell.py copy ms$v mkillp; python3 cell.py mstat ms$v $v; done
  python3 cell.py copy mclean mbase; python3 cell.py mclean
  python3 cell.py copy mctl mbase; python3 cell.py mclean mctl d6c2a095ec2a
  python3 cell.py copy mid mbase; CELL_KILL_AFTER=0.01 python3 cell.py mid
  ```

  The first `mkill` run is the one that stopped in FAIL: its `unlink()` met the `EIO` above, before the script had the fence step. `mstat` reads
  its writers' logs, `live-NN.log`; later runs name them by cell.

  Each check prints PASS or FAIL with the build, and each step a last line `STEP <name>`. The image results are the lines
  `installed` or `NOT installed`, not the step's verdict. The `snap` step as run also ended in FAIL on "group 0 led by s3":
  the stuck follower could not take the lead, as expected; that arm was moved to `rev`.
- Kept for the tech lead to remove: `/data1/13/compat101`, `/tmp/efs/mounts/compat101`, `~/orcd/scratch/efs/compat101` and the three trees.

## Limits

One host, TCP, no RDMA; no host failure or power loss; (a), (c), (d) and the 1.0 control of the clean-up ran once. The key space is small (about 130,000 keys). No member was
added or replaced in a mixed cluster. Devel's head itself was not run. **Not run now, owed once K398 is on devel** (it takes a new protocol number): a 1.0 mount against a
1.0.1 server and the reverse, each to be refused at the declaration with both numbers in the message and nothing written.
