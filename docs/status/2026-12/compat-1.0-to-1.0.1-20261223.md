# Does devel open a cluster made by 1.0? (2026-12-23)

Purpose: the early 1.0.1. Test only, no product code. Branch `claude/compat-101`, from devel `a3cb44c19`.

Old: `d6c2a095ec2a` (tag v1.0.0-alpha). New: devel's src at `5d9f52c40`. One run of each cell.

| Cell | What | Result |
|---|---|---|
| control | 1.0 stopped and started again on a copy of its own stores | PASS: no difference |
| (a) | all servers and the client changed to devel, cluster stopped in between | **PASS** |
| (b) | one server after another changed to devel while a 1.0 mount writes | no call failed, no content wrong; but see the group image below: **not a safe path** |
| (c) | 1.0 client on devel servers; devel client on 1.0 servers | PASS, both |
| (d) | back from devel to 1.0 on the stores of (a) | opened, all contents equal; no promise |
| image, 1.0 to devel | devel follower asks a 1.0 leader for the group image | **FAIL: refused, asked again without end** |
| image, devel to 1.0 | 1.0 follower asks a devel leader for the group image | **FAIL: refused, asked again without end** |
| finish | all three members on devel after either failed image | PASS, both: the stuck member caught up within 1 s; same `kvdigest` of both groups on all three members; old files show no difference |

For 1.0.1: stop the clients and all servers, change every binary, start again. Do not run the two builds in one cluster.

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

## Source review, `git diff d6c2a095ec2a 5d9f52c40 -- src include`

No diff at all in `src/raft`, `src/meta`, `src/wire`, `include/efs/protocol.h`, `include/efs/wire.h`,
`handler.c`, `record_decode.c`, `member_store.c`: no changed raft command, metadata row, message layout or member record.
Names of fragment and segment files and the LSM segment format are unchanged. The server diff was read in full, the
client diff only for its requests.

| Change without a new number | Place (`5d9f52c40`) | Effect | Exercised here |
|---|---|---|---|
| Group image header `EFSKVX02` (K352) | `src/kv/kv_lsm_internal.h` (KV_IMG_*), `src/kv/kv_snap.c` (img_hdr_get, export) | above. The files `snap-*.kvx` are made for sending and are not read back as stored state | yes |
| Root chosen for a new fragment: `path_spread_hash` mixes the inode differently (K462) | `src/server/server_internal.h`, used in `store.c`, `writer.c` | another root on a member with several; lookups walk all roots, so both builds should find both placements | **no: one root per server here** |
| HELLO sent again when `used` crosses a band (K423) | `src/server/cluster.c`, `pack_band.h` | an existing message at new times; refused by build id like any other | no (0.3% used) |

Behaviour only, same bytes: the rebuild reply's code is handed on instead of `EIO`; inbox coalescing (K427); an unformed seed takes
no raft message (K498); kept barrier history (K299); `statvfs()` free space now without the physical reserve (K443), so
`f_bfree` and `f_bavail` can differ between the builds on the same data. `fragment_layout.c` is new and called by nothing.

`5d9f52c40` to devel `77130d966`: `delegation.c`, `inode_rpc.c`, `efsd.c` (accept loop and its log lines); no stored
row, file name or message layout. The cells were not repeated on that head.

## Details

- **Data** (written by 1.0): 20,100 files, 2.59 GB in 50 directories; 4 KiB `pwrite()` in place followed by `fsync()`, before and after
  packing; 50 hard links, 50 symlinks, 50 renames across directories, 50 xattrs; `chmod()`, `utimensat()`; files shrunk, extended and sparse; 200
  `unlink()`. The packer ran until no candidate was left: 633 segments, about 12,000 files. Clean unmount, orderly stop.
- **Checks**: contents against a local mirror that received the same calls; stat fields (type, mode, nlink, uid, gid, size, mtime, ctime,
  inode, blocks, symlink target, xattrs; not size and blocks of directories) against what 1.0 itself said after a remount.
- **(a)**: 3 of 3 servers start; status OK and protection full at the first look; 20,052 entries, 0 read errors, 0 differences. After
  new files, append, changes to old files, `unlink()`, `rename()`, unmount, stop and restart: 20,302 entries equal to the mirror.
- **(b)**: s3, s2, s1 changed in turn, each with 25 s of writes by four writers: 417 rounds before, then 1,409, 1,307 and 1,291; no call
  returned an error; the slowest round took 2.5 s (s1, leader of both groups, stopping). 4,437 of 4,437 files whose `fsync()`
  returned 0 read back right through the 1.0 mount; the old files show no difference. The leaders were on s1 to the end,
  so a devel leader over 1.0 followers was run only in the image cell. Status counted one failed rebuild after s2 was
  changed (`rebuilt=51 failures=1`; before that 30 and 0) and protection was full at that look: s1 sent a fragment to s2 while s2 was stopped (rc=-6,
  `EFS_ERR_NET`, "mark kept"), and rebuilt it 2 s later. No group image was asked for in (b).
- **(c)**: each client read all old entries without a difference, wrote, and the servers' own build read the result equal.
- **(d)**: 1.0 opened the stores after devel's writes: status OK, 20,553 entries equal to the mirror.

## Environment and how to repeat

- fcstor003 (tracker hold, activity cluster), RHEL 9.8, EPYC 7402P, xfs on NVMe, gcc 11.5, libfuse 3.18.3. Three servers, 2+1, on one
  host, TCP, one root of 500 GiB quota each, two metadata groups. Default build, buffered I/O.
- Builds: `git archive` of each commit, then [build.sh](../../../scripts/evidence/compat101/build.sh): `make -j12 EFS_GIT_ID=<commit> EFS_GIT_DESCRIBE=<commit> EFS_GIT_BRANCH=compat101 efsd efs-fuse efs-mgmt`. The
  id must be given: without `.git` both trees would report the same id and the HELLO gate would be open. sha256 of `efsd`:
  1.0 `afff985335c4`, devel `8dce5d9c52fc`.
- Trees in `~/orcd/scratch/efs/<commit>-compat101`, the script and its logs in `~/orcd/scratch/efs/compat101`. Paths, address and ports are at the
  top of [cell.py](../../../scripts/evidence/compat101/cell.py). In a screen, one step after another (they share the ports):

  ```
  python3 cell.py populate
  for c in control a c2 b; do python3 cell.py copy $c; python3 cell.py $c; done
  python3 cell.py copy d a; python3 cell.py d
  for c in snap rev; do python3 cell.py copy $c; python3 cell.py $c; python3 cell.py finish $c; done
  ```

  Each check prints PASS or FAIL with the build, and each step a last line `STEP <name>`. The image results are the lines
  `installed` or `NOT installed`, not the step's verdict. The `snap` step as run also ended in FAIL on "group 0 led by s3":
  the stuck follower could not take the lead, as expected; that arm was moved to `rev`.
- Kept for the tech lead to remove: `/data1/13/compat101`, `/tmp/efs/mounts/compat101`, `~/orcd/scratch/efs/compat101` and the two trees.

## Limits

(a) starts from an orderly stop: devel recovering the stores of a killed 1.0 server was not run. (b) ran in one order, the
leader last. One host, TCP, one run each, no RDMA, one storage root per server, no member failure during (b), no member added or replaced in a mixed
cluster, devel's head itself not run.
