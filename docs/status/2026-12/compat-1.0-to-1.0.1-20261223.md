# Does devel open a cluster made by 1.0? (2026-12-23)

Purpose: the early 1.0.1. Test only, no product code. Branch `claude/compat-101`, from devel `a3cb44c19`.

Old: `d6c2a095ec2a` (tag v1.0.0-alpha). New: `a3cb44c19` in the second round (kill -9, cut image, clean-up), `5d9f52c40` in
the first; between the two only the client's `delegation.c` and `inode_rpc.c` differ. **All of it is TCP, with all three members and the mount on
one host.** The path meant for 1.0.1 is the full stop: unmount every mount, stop every server, change every binary, start the servers, mount;
the stores stay.

| Cell | What | Result |
|---|---|---|
| **kill -9** | all three 1.0 servers killed under twelve writers, then all on devel (`a3cb44c19`), two runs | **PASS, after the operator's fence step**: 4,559 and 4,930 calls whose `fsync()` had returned 0, none lost; 8,051 old entries, 0 differences. Run 1 had no fence step and ended in FAIL: `unlink()` returned -1 `EIO` (limit P25); run 2 has the step and passes |
| **clean stop, 3 roots per member** | take-over at `a3cb44c19`, three runs | **PASS**: 8,051 entries, 0 differences |
| **clean-up** | 1.0's files overwritten or deleted under devel, nine roots | **21 of 58,626 fragments of 1.0 stay**, of 7 files overwritten in place; the live rows still name them, and 1.0 itself leaves the same 21. An emptied file system leaves none |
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

Three roots per member. After the take-over 3,963 files were overwritten whole under devel (half in place, half by `truncate()` and write) and 3,987 deleted.
1.0 had written 642 segments and 58,626 fragments on nine roots. 60 s later all segments and all but 21 fragments were gone.

**Those 21 stay as long as their 7 files do** (looked at for up to 150 s). The chunk's live row still names each as the base under newer spans (at most 8 per chunk);
that the row names it is what was checked, not that a `read()` still needs its bytes. In all, 201 fragment positions had two generations on one member;
`efs-mgmt raft-getchunks` named every one of them, and none was on two roots. After deleting everything no file was left under `data/` on any root. The mirror showed
no difference. **1.0 on its own stores leaves the same 21 and the same 201**, so neither comes from devel or from K462.

Runs: devel three times after a clean stop and once after kill -9, 1.0 twice. The check first counted every old fragment, so the logs of `mclean`, `mclean2` and `mctl2`
end in FAIL on the 21; it now leaves out those a live row names, and `mclean3`, `mctl3` (1.0) and `mkill2` end in PASS. The very first run, `mclean`, had 15 more:
files deleted under one name while a hard link remained (three of the five looked up, each with a second name under `links/`); later runs leave linked files alone.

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

Unread: nothing. Read once, by one session; no second reader.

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
  for v in d6c2a095ec2a a3cb44c19; do python3 cell.py copy ms$v mkillp; python3 cell.py mstat ms$v $v mkill; done
  python3 cell.py copy mclean mbase; python3 cell.py mclean
  python3 cell.py copy mctl mbase; python3 cell.py mclean mctl d6c2a095ec2a
  python3 cell.py copy mid mbase; CELL_KILL_AFTER=0.01 python3 cell.py mid
  ```

  The first `mkill` run is the one that stopped in FAIL: its `unlink()` met the `EIO` above, before the script had the fence step. `mstat` needs
  the logs of the `mkill` cell its stores were copied from (last argument).

  Each check prints PASS or FAIL with the build, and each step a last line `STEP <name>`. The image results are the lines
  `installed` or `NOT installed`, not the step's verdict. The `snap` step as run also ended in FAIL on "group 0 led by s3":
  the stuck follower could not take the lead, as expected; that arm was moved to `rev`.
- Kept for the tech lead to remove: `/data1/13/compat101`, `/tmp/efs/mounts/compat101`, `~/orcd/scratch/efs/compat101` and the three trees.

## Limits

- **No power loss and no host failure was run.** kill -9 ends the processes only; what they had written stayed in the page cache.
- One host, TCP, no RDMA. (a), (c) and (d) ran once. The key space is small (about 130,000 keys).
- No member was added or replaced in a mixed cluster. Devel's head itself was not run.

## To run on the head that becomes 1.0.1

NOTRUN on that head, all four (2 to 4 were rehearsed on devel over TCP on one host, [below](#rehearsal-of-the-refusals-and-of-the-take-over-devel-5b909410181d-dec-23)); wanted once that head exists with its new protocol number (K398; 27 on `claude/k398-fence-3`, 1.0 has 26).

1. **Take-over on distinct hosts with hardware RDMA.** Three servers on three hosts and the mount on RDMA, stores made by 1.0 over RDMA; full stop, every binary changed,
   start, mount. Once after a clean stop and once after kill -9 with the fence step. Pass: as in the table above (no call lost whose `fsync()` had
   returned 0, 0 differences in the old entries, same `kvdigest` on all members), and the logs show RDMA in use on every link, not a fall back to TCP.
2. **1.0 mount on 1.0.1 servers.** Pass: the mount command fails and nothing is mounted.
3. **1.0.1 mount on 1.0 servers.** Pass: the same.
4. **A 1.0 server among 1.0.1 members** (full stop, two members changed, the third started with 1.0). Pass: each side refuses the other; the two
   1.0.1 members go on serving `write()` and `fsync()`; the third, then started with 1.0.1, catches up to the same `kvdigest`.

For 2 to 4 each refusal is at the declaration, the first message of a connection. **The texts first written here (wave
1780, from the source) were wrong for the mounts**; the printed ones are under
[What an operator sees](#what-an-operator-sees-word-for-word).

"Nothing written" for 2 and 3: the commit index and `kvdigest` of both groups on every member, and the list of files under `data/`, are the same before and
after ten refused mounts on an idle cluster. For 4: the 1.0 member's applied index does not move and its `data/` gets no file. Its raft term or vote may
change by its own campaigns; report that, it is no message accepted from another build.

`cell.py` now has the steps for 2 to 4; it still has one address for all members and sets `EFS_TRANSPORT=tcp`, so 1
needs more.

## Rehearsal of the refusals and of the take-over, devel `5b909410181d` (Dec 23)

Branch `claude/compat101-rehearsal`; no product change. 1.0 is `d6c2a095ec2a` (protocol 26), new is devel `5b909410181d`
(protocol 27). **A rehearsal: it is owed again on the head that becomes 1.0.1.** **TCP, all members and the mount on
one host**; the take-over on distinct hosts and hardware RDMA is still NOTRUN.

**Every mix is refused at the declaration, and no refused connection changes a store or a raft log (the server's text
log gains refusal lines). Two things an operator will meet:**

1. **A mount refused because every member is of the other version does not say so** (cases (a) and (b)).
2. **One 1.0 server left up makes every new mount fail at start** (case (c)); `efs-mgmt status` shows that member `DOWN`
   without naming its version. A mount made before it was started goes on working.

| Case | Result | Exit code |
|---|---|---|
| (a) 1.0 mount, three new servers | refused, 10 of 10 and once by `client.sh`; nothing mounted | `efs-fuse` 1, `client.sh` 1 |
| (b) new mount, three 1.0 servers | refused, the same | 1, 1 |
| (c) 1.0 server started beside two new members | both sides refuse the other; the 1.0 `efsd` stays running and retries | `server.sh` 0 (it starts) |
| (c) a new mount started meanwhile | refused at start | `efs-fuse` 1 |
| (d) 1.0-made cluster, stopped whole, opened by the new build with plain starts (no `--init-cluster`) | **PASS**: 20,052 entries equal, new writes, `unlink()`, `rename()` held across a restart (20,302 entries equal) | 0 |

### The text a user sees

**(a) and (b), the mount, the only error line** (after the start and `transport tcp` lines):

```
Could not discover cluster from any bootstrap node
```

`client.sh` adds `ERROR: efs-fuse failed rc=1 (see <log>)`. The first server's log, for each of the first ten refusals
(then every 1000th, so later mounts leave no line):

```
handler: refused declaration of protocol 26; this daemon serves only after a protocol 27 declaration; closing (1 so far)
```

(in (b) with 27 and 26 exchanged). After eleven attempts the log held ten such lines. The other two servers log
nothing. By source, the same on devel and on `d6c2a095ec2a`: `efs_client_discover_nodes()` (`src/client/node_cache.c`)
drops the result of `efs_fd_declare()`, so the "refused protocol" lines of `main.c` are reached only when discovery
succeeds.

**For (b) a fix is waiting:** by source, not run, `claude/k398-landing` (`4b5722542`, not on devel) prints inside
`efs_fd_declare()`, which discovery calls: `declaration: refused the server at ADDR: it speaks protocol 26, this binary
27: upgrade the servers`. **(a) cannot be fixed**, the 1.0 binary is released: the 1.0.1 notes have to quote the
discovery line and the server's log line.

**(c), a mount started while the 1.0 member is up** (discovery answered by a new member), exit 1:

```
node 10.1.223.58:23603 refused protocol 27 (rc=-7)
Cluster does not support client protocol 27: upgrade the daemons before this client
```

**(c), `efs-mgmt status` of the new build**: `10.1.223.58:23603 refused or did not answer the protocol 27 declaration
(rc=-7)`, node 3 `DOWN`, `Cluster state: DEGRADED (2 up, 1 down)`, `Protection: DEGRADED: node 3 is not up, ...`.
It does not say the member is of another version. **(c), server logs**: new members log `refused declaration of protocol
26; ... protocol 27`, the 1.0 member logs the reverse; for their own dialling the new members log only `voter node 3 is
silent` and `unresponsive — marked down for 30s`.

**(c), what the person starting the 1.0 server sees:** `efsd started (PID ...)` and exit 0. Its log never names a version
for its own dialling; about once a second it repeats, and does not exit:

```
Trying to rejoin via persisted peer 10.1.223.58:23601 (node 1)...
Failed to rejoin via 10.1.223.58:23601
Could not rejoin any of the 2 persisted peer(s)
Cannot connect to peer 10.1.223.58:23602
```

### What an operator sees, word for word

These replace the wave-1780 texts (this page's earlier version and the 1.0.1 entry in `decisions.md`). Ruled (tech lead
and fable, Dec 23): the refusal meets the gate (exit 1, nothing written); the missing reason at the mount is a 1.2 row
(K523); the 1.0.1 notes quote the mount's line and say that the server's log has the reason. Timestamps, paths and pid
differ from run to run; `build=` and the build date are the rehearsal's.

**A released 1.0 mount on 1.0.1 servers**, `scripts/client.sh`, exit 1:

```
Stop with: ./scripts/client.sh stop /tmp/efs/mounts/compat-a5dcbd9c/sh
Logging efs-fuse to /home/erbmi1/orcd/scratch/efs/compat-a5dcbd9c/fuse-ra-sh.log
ERROR: efs-fuse failed rc=1 (see /home/erbmi1/orcd/scratch/efs/compat-a5dcbd9c/fuse-ra-sh.log)
2026-12-23T21:21:55.247Z efs-fuse d6c2a095ec2a (branch compat101, built 2026-12-23T21:14:59Z on fcstor004), build=d6c2a095ec2a: starting export=default mount=/tmp/efs/mounts/compat-a5dcbd9c/sh
2026-12-23T21:21:55.248Z efs-fuse daemon pid=394512
2026-12-23T21:21:55.248Z efs-fuse: transport tcp (EFS_TRANSPORT=tcp)
2026-12-23T21:21:55.248Z Could not discover cluster from any bootstrap node
```

**A 1.0.1 mount (devel `5b909410181d`) on 1.0 servers**, `scripts/client.sh`, exit 1:

```
Stop with: ./scripts/client.sh stop /tmp/efs/mounts/compat-a5dcbd9c/sh
Logging efs-fuse to /home/erbmi1/orcd/scratch/efs/compat-a5dcbd9c/fuse-rb-sh.log
ERROR: efs-fuse failed rc=1 (see /home/erbmi1/orcd/scratch/efs/compat-a5dcbd9c/fuse-rb-sh.log)
2026-12-23T21:23:03.117Z efs-fuse 5b909410181d (branch compat101, built 2026-12-23T21:14:59Z on fcstor004), build=5b909410181d: starting export=default mount=/tmp/efs/mounts/compat-a5dcbd9c/sh
2026-12-23T21:23:03.117Z efs-fuse daemon pid=395493
2026-12-23T21:23:03.117Z efs-fuse: transport tcp (EFS_TRANSPORT=tcp)
2026-12-23T21:23:03.117Z Could not discover cluster from any bootstrap node
```

**The reason, in the first server's log** (`<storage>/log/efsd.log`), for the first ten refusals and then every 1000th:

```
handler: refused declaration of protocol 26; this daemon serves only after a protocol 27 declaration; closing (1 so far)
```

On 1.0 servers the same line has 27 and 26 exchanged. It does not name the peer's address.

By source, not run: a released 1.0 mount prints `refused protocol 26` only when the member that answers its discovery is
still 1.0 (a mixed cluster); and no dialling side on devel logs `declaration: refused a member of protocol N`.

### Nothing written

Every file of every store by size and modification time, outside `log/`:

- **(a), (b):** 30,026 files per member, **0 changed** during the ten attempts and in the 20 s control before them.
  Commit and applied index of both groups identical before and after, and so were the first 200 characters of each
  member's `kvdigest` (the key count and the first kinds; the script cuts it there). Under `log/` only `efsd.log` grew.
- **(c):** the two new members: 0 changed with the 1.0 member up for 30 s. The 1.0 member: applied index unchanged
  (162155 and 163061 while the others reached 162167 and 163067), no file under `data/` new or changed; **5 files of its
  own changed** on start (`.efs-durable-epoch`, `mdraft/boot.bin`, `mdraft/kv/wal.13`, `mdraft/log/raft.log` shrunk from
  54,525,952 to 53,964,650 bytes, `meta/usage.bin`). Control: the same member started alone on a copy of the same store
  changes the same five files to the same sizes. A mount made before it started went on with `write()`, `fsync()` and
  `read()` of 20 new files. Then all three on the new build: same applied index after 1 s, 20,051 old entries equal,
  same `kvdigest` of both groups.

### Method

fcstor004 (tracker hold, activity cluster, released), RHEL 9.8, `5.14.0-687.39.1.el9_8`, private libfuse 3.18.3 for both
builds, stores `/data1/02/compat-a5dcbd9c`, mounts `/tmp/efs/mounts/compat-a5dcbd9c`, address 10.1.223.58, ports
23601-23603. sha256 (`efsd`, `efs-fuse`, `efs-mgmt`): 1.0 `1f5d86486f23`, `457cc753ff41`, `8a8b814e4951`; new
`104c69a754a1`, `4cd9d6d64eff`, `b9acd00f89e7`. Trees `~/orcd/scratch/efs/<commit>-a5dcbd9c`
(`git archive <commit> Makefile include src deps scripts`; the new tree's 2,475 files have the commit's sizes). Devel had
no change under `src/`, `include/` or in `Makefile` after `5b909410181d` up to the time of writing.

[cell.py](../../../scripts/evidence/compat101/cell.py) has the new steps `refuse`, `joiner`, `alone` and `dnew`, and
takes its paths from the environment. In `~/orcd/scratch/efs/compat-a5dcbd9c`, in a screen, after `. ./env.sh`
(`CELL_W`, `CELL_SUF=a5dcbd9c`, `CELL_NEW=5b909410181d`, `CELL_RUN`, `CELL_MNT`, `CELL_ADDR`):

```
bash build.sh
python3 cell.py populate
python3 cell.py copy dn; python3 cell.py dnew dn
python3 cell.py copy ra; python3 cell.py refuse ra new old     # (a): new servers, 1.0 mount
python3 cell.py copy rb; python3 cell.py refuse rb old new     # (b)
python3 cell.py copy rc; python3 cell.py joiner rc             # (c)
python3 cell.py copy rd; python3 cell.py alone rd              # control of (c), and status
```

All 11 steps ended `STEP ... PASS`; a step's PASS says the refusals happened and files read back, not that the texts are
right. The 1.0 `server.sh` printed `efsd.log: No such file or directory` on a copied store, which `copy` leaves without
`log/`. `status` of a copy shows the source cell's storage path for the member that is down.

Kept for the tech lead to remove: `/data1/02/compat-a5dcbd9c`, `/tmp/efs/mounts/compat-a5dcbd9c`,
`~/orcd/scratch/efs/compat-a5dcbd9c`, `.../d6c2a095ec2a-a5dcbd9c`, `.../5b909410181d-a5dcbd9c`.

## Servers on three hosts, the mount on a fourth (Dec 23)

Gate parts 8 and 9, proved over TCP: servers on fcstor008, 009 and 010 (10.1.223.62 to .64, ports 23601 to 23603, stores
under `/data1/13`), mount on fcstor006. 1.0 binaries of `d6c2a095ec2a`, built on fcstor004; the other build made by the run.

```bash
scripts/evidence/compat101/gate.sh 9 COMMIT    # the take-over: clean stop, and kill -9 with the fence step
scripts/evidence/compat101/gate.sh 8 COMMIT    # the refusals, and a 1.0 server among new ones
```

It takes the four holds, starts and returns; the result is one `RESULT p8|p9 COMMIT passed|failed` line in the `result.txt`
it names. The nodes cannot ssh to each other, so one `cell.py agent` per server host takes a fixed set of requests through a
directory on the shared disk.

| Run | Devel commit (efsd, efs-fuse sha256) | Script | Result |
|---|---|---|---|
| part 9, clean stop | `69e6149b0895` (`d3f958442c98`, `f10c25f1d559`) | `9baae5113e` | **PASS**: 20,052 entries equal (all stat fields), new writes held across a restart (20,302) |
| part 9, kill -9 | the same | `9baae5113e` | **PASS**: three servers killed within 2 ms (hosts' clocks) and the mount; 20,051 old entries equal; 9 of 8,056 files the dead mount wrote `EIO` until the fence; after it all 8,056 readable and deletable, and of 14,907 operations with `fsync()` returned, 0 wrong (12 cut) |
| part 8 | `b9af23d8fa1a` (`d38578055589`, `705c9f0d483e`) | `f7a9b81d5` | **PASS**: 10 of 10 mounts refused each way with 10 refusal lines on the server asked, no file outside `log/` changed, raft indices and `kvdigest` equal; the 1.0 server refused and refusing on all sides, its applied index and `data/` unmoved; a new mount started beside it fails and names it |
| part 8 with the opening (`dnew`), K501 and K485 in | `355ecfd277cd` (`0f88e04dec69`, `1068899d0c74`) | `522c2829ba` | **PASS**: the refusals as above; a copy of the 1.0 stores opens under it, 20,052 entries equal (all stat fields), new writes held across a restart (20,302). Mount on fcstor004 (`CELL_MOUNT`) |

Earlier runs that failed, all on the script's own checks:

- **Part 8 (`f86db27ba9b6`):** the copied stores still had files waiting for the packer (minimum age 60 s; inferred from
  the new segment files), which ran after the 20 s control window. The cells now wait until stores and raft indices stand still.
- **Part 9 (`69e6149b0895`):** 2 of 8,823 names whose `fsync()` had returned 0 answered `EIO` when read **before** the fence
  (the known limit: the dead mount's session still holds them). The step now fences first, as the upgrade steps do. Those two
  files' contents were never read; the same run deleted them.
- An early part 8 run passed without asserting any refusal (the lines were only printed); it is not counted.

**Checks in every step.** Each server's and mount's log names its build; another one stops the step (seen by forcing a wrong
id). Each log says which transport came up: for TCP, `transport tcp` in all of them and no `RDMA transport up`; for RDMA,
`rdma on DEV`, and at least two connections up per server and three per mount. The RDMA rule **fails** on the TCP logs
(seen), and its passing side has never seen a run.

**Limits.**
- **RDMA not run**: it needs Mike's word (`CELL_TRANSPORT=rdma CELL_RDMA_OK=1`). No standing cluster was used.
- "Every link" is not checked by peer: the RDMA line names none. It rests on `EFS_TRANSPORT=rdma` having no TCP fall back
  (`peer_pool.c`, `node_cache.c`). `efs-mgmt` and the client's first contact are TCP by design.
- The kill -9 step on separate hosts does not count the unapplied raft entries at the kill or the fragments left over, as
  `mkill` on one host does.
- Each passing run ran once. Power loss and a host failure were not run. No file under `src/`, `include/` or in `Makefile`
  differs between the three commits tested.
- The script assumes the fcstor layout (slots `/data1/NN`, mounts under `/tmp/efs/mounts`, `ens10f0np0`, `ibs1f0`); it
  does not take these from the tracker, so fstor007 and node990x need changes.
- Kept, nothing deleted: run directories `/data1/13/g101p*` on fcstor006, 008, 009 and 010; built trees and
  `gate101/` under `~/orcd/scratch/efs`; `a5dcbd9c-ping` there (a 1 s latency screen on fcstor008 ran before the hold). The
  1.0 tree `d6c2a095ec2a-a5dcbd9c` is the script's default: **keep it**.

Limit of `cell.py`: `lead()` (used by `cell_snap()` alone, which the gate parts 8 and 8b do not run) takes server N for node
N. Where the members joined in another order it fails; it cannot pass falsely.
