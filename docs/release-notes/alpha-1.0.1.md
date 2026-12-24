# EFS alpha 1.0.1: release notes (DRAFT, not released)

**Draft of Dec 24, 2026. Nothing here is published.** Mike decides the wording and the publication. A mark
**[NOT LANDED: K…]** means that the sentence depends on a fix that is not on devel yet (checked at devel `196b13c64f`);
**[NOT RUN]** means that the final 1.0.1 build has not been run for it. The printed lines below were recorded on devel
`5b909410181d`; the crash take-over was run on devel `a3cb44c19` on one host and on `69e6149b0895` on separate hosts. None
of these is the final build ([page](../status/2026-12/compat-1.0-to-1.0.1-20261223.md)).

## Upgrading from 1.0

Your stores stay. The whole cluster and every mount change together; there is no rolling upgrade.

### Steps

1. Unmount every mount, on every client host: `./scripts/client.sh stop /mnt/efs`.
2. Stop every server, on every server host: `./scripts/server.sh stop /data/efs`.
3. Install the 1.0.1 build on every server host and every client host.
4. Start every server with `./scripts/server.sh ADDR:PORT STORAGE`, as before. A server that has joined already needs
   no seed address. **Do not use `server.sh init` or
   `--init-cluster` on an existing cluster.** That is for the first start of a new cluster only.
5. Mount again: `./scripts/client.sh SERVER:PORT /mnt/efs`.

**[NOT RUN]** on the final build or over RDMA. On earlier builds, over TCP, a stopped 1.0 cluster opened with every old
entry equal: on one host, and with three servers on three hosts and the mount on a fourth.

### If a mount crashed or its host was lost

Files that mount was writing can answer `EIO` (after about 30 s) until you fence its session. This is so in 1.0 too.
After step 5:

1. Make sure the old mount is dead: the host is off or isolated, or its `efs-fuse` process is gone.
2. Find the line `session uuid=UUID epoch=N` in that mount's log. If the log is lost with the host, find the owner from
   a file that answers `EIO`: `raft-lookup-path`, then `raft-rights-holder`
   ([steps](../how-it-works/failure-routes.md#raft-rights-holder)).
3. Run `efs-mgmt raft-session SERVER:PORT fence UUID` with the 1.0.1 `efs-mgmt`. It prints `status=0` and exits 0.

What the dead mount had not yet stored on the servers is lost. In that test (all servers and the mount killed at once) no
write whose `fsync()` had returned 0 was lost.

### Never run both builds in one cluster

Every mix is refused. If one server is still on 1.0, **new mounts fail at start**. A mount that asks an upgraded server
first prints this; the address is the server to upgrade (here a test host):

**[NOT RUN]** since K398 and K387 changed the code that prints these two lines; read them again on the final build.

```
node 10.1.223.58:23603 refused protocol 27 (rc=-7)
Cluster does not support client protocol 27: upgrade the daemons before this client
```

By reading the code, 1.0.1 also prints `declaration: refused the server at ADDR: it speaks protocol 26, this binary 27:
upgrade the servers` (not run). A mount that is given the old server's own address can be expected to print that line and
then the "Could not discover" line (read from the source, not run).

`efs-mgmt status` shows that server `DOWN` and the cluster `DEGRADED`. An earlier build did not say that the version is old;
by reading the code, 1.0.1 also prints the reason line above (not run).

```
efs: 10.1.223.58:23603 refused or did not answer the protocol 27 declaration (rc=-7)
```

The forgotten server itself prints `efsd started` and exits 0 from `server.sh`; its log repeats `Failed to rejoin via
...`. A mount made before it was started went on writing, `fsync()`ing and reading, on two servers. Stop the old server,
install 1.0.1 there, start it again.

### A 1.0 mount on a 1.0.1 cluster

The mount fails, exit 1, nothing is mounted and nothing is written. The only error line in the mount's log is below
(`client.sh` adds `ERROR: efs-fuse failed rc=1`):

```
Could not discover cluster from any bootstrap node
```

The reason is in the log of the server it asked (`STORAGE/log/efsd.log`), for the first ten refusals and then every
1000th. It names the mount's address:

```
handler: refused declaration of protocol 26 from ADDR; this daemon serves only after a protocol 27 declaration; closing (1 so far)
```

A released 1.0 mount cannot be changed to say why ([K523](../status/k/K523.md)). A 1.0.1 mount on 1.0 servers prints the same
"Could not discover" line, and also says why: `declaration: refused … upgrade the servers` (read from the source, not run).

### Also know

- **Free space can differ** from 1.0 on the same data: `df` no longer counts the reserve that a store keeps back and
  would refuse to write into ([K443](../status/k/K443.md)).
- **Going back to 1.0 is not promised.** Do not plan on it. **[OPEN QUESTION for Mike: what to say about going back]**
- **Not tested:** power loss and host failure. The crash tests killed processes only.

## Fixed since 1.0

How each defect was shown before it was fixed:

- **(mount test)** a test on a mounted cluster showed it, often with a forced fault, a slowed server or a lowered limit.
- **(small test)** only a test of the code by itself showed it; no mounted run showed it.
- **(by reading)** it was found by reading the code.

These say how it was shown, not how often it happens in use.

### Wrong or old bytes

- **Small separate writes into an existing file** ([K474](../status/k/K474.md), mount test). After small writes to 33 or more separate
  places in one 128 KiB part, every `write()` and `fsync()` returned success but the bytes between them could read as zeros on
  every mount. Now the bytes between them keep what they held.
- **Zeros over saved data after lost writes** ([K508](../status/k/K508.md), mount test). A part of a file could be stored with zeros
  from the first lost byte on, also over another mount's saved data. A mounted cluster showed it when a mount was stopped while
  one server's disk was full, with the timing arranged by the test, and, with two forced faults, after a `write()` was given up
  and the read of the old contents failed too. This is limit L101 of 1.0. Now each byte is the old or the new one. The
  stopped-mount case was run on a mounted cluster with the fix; the other case only by a small test. **[NOT RUN]** the check on
  the final build.
- **Another mount's saved bytes lost** ([K500](../status/k/K500.md), mount test with test hooks). Two mounts write the same 128 KiB
  part: after the second mount's `fsync()` had returned 0, its bytes could read back as zeros. A small test also showed `read()`
  on the first mount giving the old contents after the other's `close()`. Now the bytes are kept.
- **Older bytes stored again over newer ones** ([K501](../status/k/K501.md), small test; the test on a mounted cluster did
  not reach the state in 20 tries). A mount could store bytes it had already
  saved a second time, over another mount's newer write, with every call returning 0. One way is now fixed: the server's answer
  arrives while the mount has more to write in the same part, before it has sent that part again. Other ways stay, shown by a
  small test; see the limits ([K527](../status/k/K527.md)).
- **`read()` returning the previous version** ([K485](../status/k/K485.md), mount test). A `read()` on the same mount, after a `write()` had
  returned, could give the bytes of the write before. Now it gives the written bytes.
- **Zeros after `ftruncate()` and rewrite** ([K482](../status/k/K482.md), mount test). For up to about 100 ms `read()` of a part just written again
  could return zeros. Now it returns the written bytes.
- **A lost write reported only once and then forgotten** ([K511](../status/k/K511.md), small test). When an upload and its retry
  both failed and an older upload of the same part was given up, `fsync()` returned `EIO`, but the mount did not note which
  bytes were lost. By reading the code, another mount could then read older bytes or zeros there. Now they stay marked as lost
  until written again (checked by small tests only). One more case stays ([K512](../status/k/K512.md), below).

### Calls that failed although they should not

- **`fsync()` `EIO` when two mounts write the same part** ([K514](../status/k/K514.md), by reading, then small test). The first
  mount's bytes could be dropped although another try would have stored both. In the test it now tries again; no mounted run.
  **[NOT RUN]** until the gate for the long tests.
- **`open()` `EIO` from a busy server** ([K465](../status/k/K465.md), mount test). With the connection limit lowered, `open()` gave up
  after 16 tries, 16 to 18.5 s, although all servers answered. In tests it now keeps trying while there is progress and gives up
  after 30 s without any; some calls ended only after 60 s.
- **`truncate()`, `utimensat()`, `setxattr()` failing after 1 s with one server hung** ([K518](../status/k/K518.md), mount test). They
  returned `EBUSY` although two servers served. Now `utimensat()` and `setxattr()` wait for room, up to 30 s without progress;
  `truncate()` waits up to 8 s.
- **The first server with an empty data directory** ([K497](../status/k/K497.md), mount test). `fsync()` and `close()` returned `EIO`
  after 30 s and `mkdir()` `EBUSY` after 38 s, although two servers were healthy. Now they succeed.
- **`open(O_CREAT|O_EXCL)` returning `EBUSY`** ([K470](../status/k/K470.md), mount test). The file had been created, and nothing was
  logged. Now such a failure is `EIO` with one log line. `truncate()` and `open()` with `O_TRUNC` can still return `EIO` after 8 s
  ([K510](../status/k/K510.md)).
- **A new write dropped after a failed one** ([K491](../status/k/K491.md), small test). In a test of the code, a `write()` made just
  as the mount cleared away failed bytes could be lost while the next `fsync()` returned 0. In the test the new bytes are now
  kept.

- **`read()` `EIO` while the same bytes are being rewritten** ([K473](../status/k/K473.md), mount test). With a writer overwriting a part without
  pause, a `read()` of it on the same mount could return `EIO` after 8 seconds although the file was whole. In our test with such a
  writer the code before this change had 28 failed reads a minute; now none of about 780,000 reads failed.

- **An unlock refused** ([K520](../status/k/K520.md), mount test). With 16 `flock()` calls of one mount waiting for a lock held on that same
  mount, the holder's unlock could be refused, and the lock stayed held for 3 to 4 minutes. Now an unlock is never refused for
  that reason (**[NOT RUN]** on the final build). The 17th waiting `flock()` is still refused (below).

### Slow, hung or failing servers

- **A server whose drive hangs** ([K475](../status/k/K475.md), mount test with the server's log write held). The cluster went on with
  two and the status said all was well. Now `efs-mgmt status` shows the cluster `DEGRADED` and that server as "Not storing" (or
  "Silent"). **[NOT RUN]** on the final build.
- **`stat()` taking 14 to 15 s with one server frozen** ([K488](../status/k/K488.md), mount test). `close()` could also end in `EIO` there. The wait on the
  frozen server is now cut and another one is asked. No time is promised.
- **A server started on empty data directories while its metadata survived** ([K494](../status/k/K494.md), mount test). If the
  metadata is on another disk (`--meta-storage`) that survived, and all the server's data directories were empty after a boot, it
  started as the same server with nothing on them. Now it refuses to start and names the directories. (Tested by moving a
  directory aside, not by a reboot.)
- **The first server started on an empty data directory** ([K498](../status/k/K498.md), small test and one logged run; no lost file
  was seen). It could vote in the old cluster. Now such a server takes no part. A new server waits while a listed server does not
  answer, and says once for which; `--join-with-member-down` joins without waiting. **Do not use `--init-cluster` on an existing
  cluster.** **[NOT RUN]** until the gate for the long tests.
- **Memory while saving metadata** ([K503](../status/k/K503.md), mount test). A server's memory use grew with the size of the store
  while it wrote a metadata snapshot. In the test it no longer does (parts of the store that overlap are still all open at once).
  **[NOT RUN]** the mounted snapshot test on the final build.

### Connections and inode numbers

- **Working mounts getting `EIO` when servers are at their connection limit** ([K387](../status/k/K387.md), mount test with a lowered
  limit). `fsync()` could return `EIO` on a healthy cluster, and much data was stored on two of three servers. In three runs with
  a server restarted at its limit (limit lowered to 128, 12 mounts), no writer call failed; without the change 249, 271 and 250
  failed. Some data was still stored on only two of three servers until rebuilt: 85, 373 and 167 parts of 128 KiB for each GiB
  written, against 3,412, 4,532 and 3,906 before (the old build also wrote only about a tenth as much). If every server stays at
  its limit, a call still ends with `EIO` after about 30 s.
- **A new mount failing at once** ([K484](../status/k/K484.md), mount test). At the limit, a mount of a healthy cluster failed at
  once. Now it keeps trying for about half a minute; if the server is still full it fails and says that the server is at its
  connection limit or restarting.
- **Old inode numbers** ([K398](../status/k/K398.md), mount test). A mount left up after a cluster was formed anew could read a
  different file's bytes. Now an old mount is refused. An old server that is still running is refused too, so it can no longer
  delete the new cluster's files. **[NOT RUN]** on the final build.

## Known limits

Each limit: when, what the program sees, what to do. The limits of [alpha 1.0](alpha-1.0.md) stay unless listed above as fixed.

- **Connection limit: 4,096 per server; it cannot be changed** ([K480](../status/k/K480.md), [K502](../status/k/K502.md)). *When:*
  about 64 busy mounts could reach it (calculated, not run). *You see:* a new mount waits, then fails while busy mounts hold all
  connections. In a test before the last connection change, new mounts got in less often with this release's change (2 of 9)
  than without it (9 of 9); not measured since. After a server at its limit restarted, the longest wait of a mount to reconnect
  was 4.7, 16.1 and 3.6 s in three runs (limit 128), with no failed call. *Do:* keep the number of busy mounts well below 64.
- **A full server is called `DOWN`** ([K519](../status/k/K519.md)). *When:* it has no free connection. *You see:* `efs-mgmt status` shows it `DOWN`,
  A new mount says it is at its connection limit or restarting. *Do:* check the server is running before you replace it.
- **A slow drive fills connections** ([K516](../status/k/K516.md)). *When:* one server's drive is slow and many mounts write (12 in the test).
  *You see:* calls succeed, but that server reaches its limit and new mounts are refused there for a while. *Do:* there is no setting for this. Replacing
  the slow drive should remove the cause (not tested).
- **`efs-fuse --stop` under a second mount** ([K537](../status/k/K537.md), mount test; 1.0 has it too). *When:* another file system is
  mounted over an EFS mount point. *You see:* `efs-fuse --stop` on that path returns 0 but stops the EFS mount underneath, and
  `write()` to it then returns `EBUSY`. With `--force-discard` that mount ends and gives up what is not saved yet. *Do:* unmount the
  upper one before `--stop`. After a plain stop, `efs-fuse --resume` allows writes again.
- **17 or more waiting locks** ([K520](../status/k/K520.md)). *When:* 16 lock calls (`flock()` or `fcntl(F_SETLKW)`) of one mount already wait. *You see:* the next blocking
  `flock()` returns `EAGAIN` at once. A blocking `fcntl()` lock on another, free file also did not return within 30 s while 16
  others waited. *Do:* treat `EAGAIN` as "try again"; keep fewer waiters.
- **Two mounts writing the same place** ([K527](../status/k/K527.md), small test; not seen on a mount). *When:* a mount sends a
  128 KiB part a second time before the first send is settled; the first is stored; another mount then changes bytes of the first
  and saves them; the second is refused and stored again. *You see:* no error; the other mount's saved bytes are replaced by
  older ones. By reading the code, 1.0 has it too, in more cases. *Do:* no tested way around it is known. Keep at most one of the
  two entries below, or neither.

  **[NOT LANDED: K531]** *A, if the fix for rewriting without pause (K531) enters without K527's first step:* with that fix, a
  program that rewrites the same place without a pause gives this more chances to happen (read from the code, not measured).

  **[NOT LANDED: K527]** *B, if K527's first step enters too:* 1.0.1 also closes the case where the server's answer arrives after
  the mount has sent the part again (small test). It stays when that answer is lost or has not arrived when the part is sent
  again, and when uploads of one part keep overlapping, as they can under a program that rewrites without a pause (small tests;
  not seen on a mount).
- **A save ends in `EIO` when the servers accept no new connection** ([K538](../status/k/K538.md), mount test; 1.0 has it too).
  *When:* the servers answer on the connections a mount already holds but accept no new one (the test forces this).
  *You see:* `fsync()` can return `EIO`, usually after 30 to 40 s and sometimes sooner (from 8 s in our
  tests, [K541](../status/k/K541.md)), though the servers still answer. *Do:* check why the
  servers accept no new connection, then write the data again and call `fsync()` (not tested).
- **Listing after `rewinddir()`** ([K522](../status/k/K522.md), mount test). *When:* a directory is read again on the same open stream. *You see:* the
  old list, also names since removed. *Do:* `closedir()` and `opendir()` again.
- **A server restart can leave two copies of three** ([K524](../status/k/K524.md), test run under a thread checker). *When:* a server resets connections while
  it restarts. *You see:* calls succeed; the data is on two servers until it is rebuilt. *Do:* nothing; look at the status before
  you stop another server.
- **One `read()` `EIO` as a silent server returns** ([K525](../status/k/K525.md), small test; not seen on a mount). *When:* only one stored piece can be reached and
  a second server has just answered again. *You see:* `read()` returns `EIO` once. *Do:* read again.
- **Uploads that stay blocked** ([K529](../status/k/K529.md), small test; not seen on a mount). *When:* one upload request is delayed for long while
  very many others pass it. *You see:* `write()`, `fsync()` and `close()` on part of the mount return `EIO`. *Do:* mount again.
  1.0 has it too.
- **Lost bytes not marked after `EIO`** ([K512](../status/k/K512.md), small test; not seen on a mount). *When:* while the mount
  retries an upload of a part, another upload of that part succeeds; then the retry fails and an older upload is given up.
  *You see:* `EIO` once from `fsync()` or `close()`, later reads may give older bytes. *Do:* after any `EIO`, write the data
  again (not tested). By reading the code, 1.0 has it too.
- **A store that refuses to write** ([K489](../status/k/K489.md), mount test). *When:* every server refuses new data for minutes. *You see:*
  `write()`, `fsync()` and `close()` can return `EIO` only after 81 seconds to 6 minutes, not 30 s; no wrong data was seen. *Do:* wait for the call to
  return; repair the servers that refuse.
- **Rewriting the same place without pause** ([K531](../status/k/K531.md), mount test; L104). Use one of the two entries.

  **[NOT LANDED: K531]** *A, if the fix does not enter:* *When:* a program writes the same part again and again with no pause.
  *You see:* from some point `fsync()` or `close()` returns `EIO`; what was written since the last successful `fsync()` can be
  lost, and writes to some other files of that mount can fail too (seen on a development build). *Do:* check `fsync()` and
  `close()`, call `fsync()` where the data must survive, and after unmounting wait until `efs-fuse` has ended and check its exit
  code.

  **[NOT LANDED: K531]** *B, if the fix enters:* 1.0.1 has a fix for the way we saw this happen in tests **[NOT RUN]**. One more
  way into the same state is known and is not fixed. With the fix, such a program sends about four times as many fragments to the
  servers (about 14,200 against 3,400 a second in a 20 s test on builds with extra prints). *When:* a program rewrites the same
  part with no pause. *You see:* `fsync()` or `close()` returns `EIO`, and what was written since the last successful `fsync()`
  can be lost. *Do:* check `fsync()` and `close()`, call `fsync()` where the data must survive, and after unmounting wait until
  `efs-fuse` has ended and check its exit code.
- **Written data waits on the client** (L16 of 1.0, which says less; [K531](../status/k/K531.md), [K477](../status/k/K477.md),
  mount test). *When:* a program writes and neither calls `fsync()` nor closes the file. *You see:* the bytes can stay on the
  client, however long ago `write()` returned. This holds also for finished parts of a large `write()` and for existing files,
  not only for the last part of a new file. They are lost if the client dies. In a test, a second mount that read after 5 s got
  the new bytes in 6 of 6 tries. *Do:* call `fsync()` where the data must survive.
- **Two mount starts at once** ([K535](../status/k/K535.md), mount test). *When:* two `efs-fuse` starts on one mount point at the same moment. *You see:*
  `stat()` gives `ENOTCONN` and a new start fails. *Do:* `fusermount3 -u` the mount point, then start once.
- **SQLite in WAL mode** (L11). *When:* the first `CREATE TABLE` of a WAL database. *You see:* "disk I/O error", because shared
  mappings are refused with `ENODEV`. *Do:* use the default journal mode, or set `PRAGMA locking_mode=EXCLUSIVE` first and use
  one connection at a time.

### Not in 1.0.1

[K480](../status/k/K480.md), [K395](../status/k/K395.md), [K478](../status/k/K478.md), [K507](../status/k/K507.md), [K509](../status/k/K509.md),
[K510](../status/k/K510.md), [K517](../status/k/K517.md), [K526](../status/k/K526.md) (`truncate()` beyond the largest file size
returns `EIO` instead of `EFBIG`), and the second part of [K520](../status/k/K520.md).

## What was tested

The release gate. **[NOT RUN]**
