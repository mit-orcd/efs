# EFS alpha 1.0.1: release notes

**Alpha 1.0.1, tag `v1.0.1-alpha`.** Use disposable data on a trusted network, as with
[alpha 1.0](alpha-1.0.md). The release tests ran on commit `e94194048dd9`; the tagged commit differs from it in documents
only (`git diff --name-only e94194048dd9 v1.0.1-alpha` lists files under `docs/`). A build from the tag reports the tagged
commit. Printed lines quoted below come from development builds before the final one
([page](../status/2026-12/compat-1.0-to-1.0.1-20261223.md)).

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

Tested on the final build over TCP, with three servers on three hosts and the mount on a fourth: the stopped 1.0 cluster
opened with every old entry equal, also after new writes, removals and a restart. **Not tested over RDMA.**

### If a mount crashed or its host was lost

Files that mount was writing can answer `EIO` (after about 30 s) until you fence its session. This is so in 1.0 too.
After step 5:

1. Make sure the old mount is dead: the host is off or isolated, or its `efs-fuse` process is gone.
2. Find the line `session uuid=UUID epoch=N` in that mount's log. If the log is lost with the host, find the owner from
   a file that answers `EIO`: `raft-lookup-path`, then `raft-rights-holder`
   ([steps](../how-it-works/failure-routes.md#raft-rights-holder)).
3. Run `efs-mgmt raft-session SERVER:PORT fence UUID` with the 1.0.1 `efs-mgmt`. It prints `status=0` and exits 0.

What the dead mount had not yet stored on the servers is lost. In that test (all servers and the mount killed at once) no
write whose `fsync()` had returned 0 was lost (run on the final build over TCP, three servers on three hosts).

### Never run both builds in one cluster

Every mix is refused. If one server is still on 1.0, **new mounts fail at start**. A mount that asks an upgraded server
first prints this; the address is the server to upgrade (here a test host):

```
declaration: refused the server at 10.1.223.66:23603: it speaks protocol 26, this binary 27: upgrade the servers
node 10.1.223.66:23603 refused protocol 27 (rc=-7)
Cluster does not support client protocol 27: upgrade the daemons before this client
```

A mount that is given the old server's own address prints the first of these lines, one or more times, and then `Could not
discover cluster from any bootstrap node`.

`efs-mgmt status` shows that server `DOWN` and the cluster `DEGRADED`. Before the table it prints the reason line above, one
or more times, and then:

```
efs: 10.1.223.66:23603 refused or did not answer the protocol 27 declaration (rc=-7)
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
"Could not discover" line, and before it says why: `declaration: refused … upgrade the servers`.

### Also know

- **Free space can differ** from 1.0 on the same data: `df` no longer counts the reserve that a store keeps back and
  would refuse to write into ([K443](../status/k/K443.md)).
- **Going back to 1.0 is not supported and not tested:** the release tests go from 1.0 to 1.0.1 only. 1.0 may still
  start on such a store; that does not mean it works. Keep a copy of data you cannot lose before you upgrade.
- **Not tested:** power loss and host failure. The crash tests killed processes only. See the first known limit.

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
  stopped-mount case was run on a mounted cluster with the fix, also on the final build; the other case only by a small test.
- **Another mount's saved bytes lost** ([K500](../status/k/K500.md), mount test with test hooks). Two mounts write the same 128 KiB
  part: after the second mount's `fsync()` had returned 0, its bytes could read back as zeros. A small test also showed `read()`
  on the first mount giving the old contents after the other's `close()`. Now the bytes are kept.
- **Older bytes stored again over newer ones** ([K501](../status/k/K501.md), small test; the test on a mounted cluster did
  not reach the state in 20 tries). A mount could store bytes it had already
  saved a second time, over another mount's newer write, with every call returning 0. One way is now fixed: the server's answer
  arrives while the mount has more to write in the same part, before it has sent that part again. Other ways stay, shown by a
  small test; see the limits ([K527](../status/k/K527.md)).
- **An append lost after a failed write** ([page](../status/2026-12/k574-taken-back-20261226.md), test on a mounted cluster in which a
  test thread started a second upload; 1.0 has it too, by reading). Two mounts have the file open. A `write()` to the file's last
  128 KiB part returned `EIO` after 30 s while a second upload of that part by the same mount was still running; an `O_APPEND`
  `write()` right after it returned its count and `fsync()` returned 0, but the appended bytes were gone for every client. The
  mount's background upload can be that second one, for a part that was written and saved before, such as a rewritten header or
  a file that was cut, once the mount holds more than 128 MiB of unsaved data (shown in a test build with that limit lowered and
  the timing held; not measured under a real load). Now that append waits for the upload and is kept,
  or returns `EIO` after 30 s and nothing of it is stored (same test). The same loss was possible, also with one mount, for a `write()` right after an `fsync()` that returned
  `EIO` because the servers refused the data for good; that `write()` now returns `EIO` until the old upload has ended (loss and repair:
  small test only, not run on a mount). Not changed: a `write()` of another thread that runs at the same time as such a failing `fsync()`
  can still return its count and be discarded with the file's other unsaved bytes; the `fsync()` returns the `EIO`.
- **Saved data unreadable after a server was refused memory** ([K580](../status/2026-12/k580-applied-twice-20261226.md); 1.0 has it too). When Linux refused a server a small amount
  of memory at one moment, that server could apply one metadata change twice. Its metadata then differed from the other servers'
  without any message. *Seen on a mount*, with the refusal forced by a debugger, after another server took over: `read()` of a
  range that was cut off with `ftruncate()` and then extended again returned `EIO`, also after new mounts and restarts; `open()`
  of a file that was emptied and rewritten returned `EIO`. No wrong bytes were seen there. *Seen in small tests only:* a saved
  write missing on some servers, and a removed name still found. *Not known:* how often Linux refuses such a request in use; no
  run of ours met it without forcing it. Now the change is applied once. Restart a server whose log says
  `kv-compact: thread start failed`: it runs without its background merge thread. By reading, no failed or wrong call is known
  from that.
- **Confirmed changes could be lost after a failed drive write or a kill, a restart and a power loss** (K584: [metadata store](../status/2026-12/k584-replay-durable-20261227.md),
  [log between the servers](../status/2026-12/k584-raft-log-20261227.md); 1.0 has it too). *When:* `efsd` was started again without a reboot of the machine,
  and the machine later lost power: at any later time if the metadata drive had failed a write before that start, within about half a minute if `efsd` had only
  been killed in the middle of a write. The restarted server treated changes as stored that were only in the machine's memory. *What could happen:* after the
  power loss that server could refuse to start, or start without some changes and not report it (small tests with a modelled drive,
  not run on a server). It could also forget a change it had confirmed to the other servers, or a vote it had given; if its answer was
  needed for the majority, a change already confirmed to a program could be lost for the whole cluster (derived from the code, not run).
  Now a server writes its logs to the drive once more at every start, before it uses them; if that fails, it does not start and
  its log names the file.
  *What it costs:* a start takes longer with a large log. Reading back a log of 5.8 GB, the largest we have seen in use, took 6.6 s
  instead of 4.3 s; at 7.0 GB, about the largest a log can get, 7.2 s instead of 5.2 s (one NVMe drive, the log's part of the start only).
  *What stays:* on a drive that can return wrong data after a power loss during a write, a second power loss during a start can cost that
  server entries; the other servers have them. On a file system that writes changed data to a new place (copy-on-write or
  thin volumes), a full drive refuses the start; the stores we test are on XFS.
- **Removed files coming back after a read error on a server's drive** ([K543](../status/k/K543.md), small test; 1.0 has the defect).
  If a server could not read one place of its metadata, files removed with `unlink()` could be listed and opened again when that
  server answered, and no call reported it. Now that server leaves the unreadable part alone and takes no more metadata changes.
  A server whose metadata may have been damaged this way under 1.0 says so when it starts. *Do:* look in the server's log for
  `do not let it supply its metadata to another (K543)`; stop that server, and do not let it supply its metadata to another one.
  No tested repair of such a server is known. Stop it for a second reason too: if it leads, all changes wait for it (K545, under Known limits).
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
- **`fsync()` `EIO` after a few seconds while leadership moves** ([K558](../status/k/K558.md), seen once on a mount; repair by
  small test). One "busy" answer ended the call after 3 s although two of three servers were up. Now the mount asks again until
  the call's own time is over.
- **`read()` returning old bytes after another client rewrote them** ([K560](../status/k/K560.md), small test; not seen on a
  mount; 1.0 has it too). *When it could happen:* a client rewrote part of a file without truncating it and closed it, while an
  older answer about that file was still on its way to the reader. Now an answer older than the one in use is refused.
- **`open()` `EIO` from a busy server** ([K465](../status/k/K465.md), mount test). With the connection limit lowered, `open()` gave up
  after 16 tries, 16 to 18.5 s, although all servers answered. In tests it now keeps trying while there is progress and gives up
  after 30 s without any; some calls ended only after 60 s.
- **`truncate()`, `utimensat()`, `setxattr()` failing after 1 s with one server hung** ([K518](../status/k/K518.md), mount test). They
  returned `EBUSY` although two servers served. Now `utimensat()` and `setxattr()` wait for room, up to 30 s without progress;
  `truncate()` waits up to 8 s.
- **The first server with an empty data directory** ([K497](../status/k/K497.md), mount test). `fsync()` and `close()` returned `EIO`
  after 30 s and `mkdir()` `EBUSY` after 38 s, although two servers were healthy. Now they succeed.
- **`open(O_CREAT|O_EXCL)` returning `EBUSY`** ([K470](../status/k/K470.md), mount test). The file had been created, and nothing was
  logged. Now such a failure is `EIO` with one log line. `truncate()` and `open()` with `O_TRUNC` can still return `EIO` or `EBUSY` after 8 s
  ([K510](../status/k/K510.md)).
- **A new write dropped after a failed one** ([K491](../status/k/K491.md), small test). In a test of the code, a `write()` made just
  as the mount cleared away failed bytes could be lost while the next `fsync()` returned 0. In the test the new bytes are now
  kept.

- **`read()` `EIO` while the same bytes are being rewritten** ([K473](../status/k/K473.md), mount test). With a writer overwriting a part without
  pause, a `read()` of it on the same mount could return `EIO` after 8 seconds although the file was whole. In our test with such a
  writer the code before this change had 28 failed reads a minute; now none of about 780,000 reads failed.

- **An unlock refused** ([K520](../status/k/K520.md), mount test). With 16 `flock()` calls of one mount waiting for a lock held on that same
  mount, the holder's unlock could be refused, and the lock stayed held for 3 to 4 minutes. Now an unlock is never refused for
  that reason. The 17th waiting `flock()` is still refused (below).

### Slow, hung or failing servers

- **A server whose drive hangs** ([K475](../status/k/K475.md), mount test with the server's log write held). The cluster went on with
  two and the status said all was well. Now `efs-mgmt status` shows the cluster `DEGRADED` and that server as "Not storing" (or
  "Silent"). One case stops the other mounts too: see "A client session ended while a drive hangs" in the limits.
- **`stat()` taking 14 to 15 s with one server frozen** ([K488](../status/k/K488.md), mount test). `close()` could also end in `EIO` there. The wait on the
  frozen server is now cut and another one is asked. No time is promised.
- **A server started on empty data directories while its metadata survived** ([K494](../status/k/K494.md), mount test). If the
  metadata is on another disk (`--meta-storage`) that survived, and all the server's data directories were empty after a boot, it
  started as the same server with nothing on them. Now it refuses to start and names the directories. (Tested by moving a
  directory aside, not by a reboot.)
- **The first server started on an empty data directory** ([K498](../status/k/K498.md), small test and one logged run; no lost file
  was seen). It could vote in the old cluster. Now such a server takes no part. A new server waits while a listed server does not
  answer, and says once for which; `--join-with-member-down` joins without waiting. **Do not use `--init-cluster` on an existing
  cluster.**
- **Memory while saving metadata** ([K503](../status/k/K503.md), mount test). A server's memory use grew with the size of the store
  while it wrote a metadata snapshot. In the test it no longer does (parts of the store that overlap are still all open at once).

- **An `efs-fuse` process that never ended after an unmount** ([K566](../status/k/K566.md), mount test; 1.0 has it too). When a mount
  was taken away with files open (`umount -l`), its process could stay for ever, in our runs about twice in 700 times. `open()` of
  those files on another mount then returned `EIO` until the old session was fenced. Now the process ends.

### Connections and inode numbers

- **Working mounts getting `EIO` when servers are at their connection limit** ([K387](../status/k/K387.md), mount test with a lowered
  limit). `fsync()` could return `EIO` on a healthy cluster, and much data was stored on two of three servers. In three runs with
  a server restarted at its limit (limit lowered to 128, 12 mounts), no writer call failed; without the change 249, 271 and 250
  failed. In 20 later runs with the change, two runs had two failed calls each: `open()` with `O_TRUNC` after 8 s
  ([K510](../status/k/K510.md)), and `fsync()` after 31 and 32 s ([K395](../status/k/K395.md), below). Some data was still stored on only two of three servers until rebuilt: 85, 373 and 167 parts of 128 KiB for each GiB
  written, against 3,412, 4,532 and 3,906 before (the old build also wrote only about a tenth as much). If every server stays at
  its limit, a call still ends with `EIO` after about 30 s. While a server restarts and the others are at their limit, `read()`
  can return `EIO` after about 11 s although the data is stored ([K559](../status/k/K559.md); 4 of 157,662 reads in the same test).
  Repeat the call: the second `read()` returned the right bytes each time.
- **A new mount failing after a few seconds** ([K484](../status/k/K484.md), mount test). A mount failed after about 4 s when the
  server that had to answer it was at its connection limit. Now it waits and asks again within its start time of 35 s; if that
  server is still full or restarting, the mount command exits with an error after about 34 s and names it. If a server accepts
  the connection and closes it without answering, the mount waits the same way; the mount command exits with an error after 30 to
  34 s and prints the servers that took a connection (tested with a stand-in that does this, not a real server). With only one
  of three servers up, a mount still fails after about 8 s with `resource busy`.
- **Old inode numbers** ([K398](../status/k/K398.md), mount test). A mount left up after a cluster was formed anew could read a
  different file's bytes. Now an old mount is refused. An old server that is still running is refused too, so it can no longer
  delete the new cluster's files.

## Known limits

Each limit: when, what the program sees, what to do. The limits of [alpha 1.0](alpha-1.0.md) stay unless listed above as fixed.

- **A server can lack metadata after a power loss** ([K562](../status/k/K562.md), [K563](../status/k/K563.md), small tests; no power was cut;
  1.0 has it too, in more cases). *When:* a server loses power, or its operating system crashes, just after it has shortened its metadata
  log. *You see:* no error. That server can lack its latest metadata changes, such as a created file or a new size, although the calls had
  returned 0, and it does not notice at its start. The other servers normally still have them. If that
  server then leads, a file created shortly before the power loss can be missing (`ENOENT`) or show an older size, for every
  client, with no error. The regular case is repaired in 1.0.1, checked
  by reading the code and by a small test. A rarer case stays: the server had caught up, and another server still sent it a full copy.
  *Do:* there is no tested way to find or repair such a server.
- **A server can refuse to start after a power loss** ([K567](../status/k/K567.md), test that puts the files back as a power loss would
  leave them; 1.0 has it too). *When:* a server loses power, or its operating system crashes. *You see:*
  `raft-host: attach failed`. With three servers, the other two keep serving. With four or more, two can refuse at once, and the
  cluster can then stop serving; how likely that is has not been measured. *Do:* do not delete or move files in the server's store to make
  it start: it can then report existing files as missing. If only one server refuses, leave it stopped; the others do not need it.
  A way to bring it back is planned for 1.0.2.
- **`fsync()` can return 0 for data that is already lost** ([K490](../status/k/K490.md), forced in a mount test on this release, over TCP and
  RDMA; 1.0 has it too, by reading). *When:* two things go wrong together: one server is down when data is written, so that two servers hold
  it, and one of these two loses its copy before the program calls `fsync()`. *You see:* `fsync()` returns 0, although a `read()` on another
  mount had already failed with `EIO`; every later `read()` of that part fails with `EIO`. *Do:* no tested way to notice it other than
  reading the data back from another mount; write lost data again (not tested on this release). Repair planned for 1.0.2.
- **The leading server cannot read its own metadata** ([K545](../status/k/K545.md), forced in a mount test on this release; 1.0 has it too, measured).
  *When:* the server that leads the metadata cannot read one place of its metadata drive. *You see:* it goes on leading, and `write()` with `fsync()`, `creat()`,
  `unlink()` and `read()` return `EIO` after 30 s, sometimes after 60 s; a new mount fails after 7 s with "resource busy". This went on for as long as the
  tests ran, 2 minutes on this release. *Do:* stop the server whose log says `this server takes no more metadata changes`, and leave it stopped. In the test all
  calls then worked again within a second, and every change that had returned 0 was there. A restart does not repair it: on the
  development build where that was tried, the cluster stalled again. Repair planned for 1.0.2.
- **A client session ended while a drive hangs** ([K582](../status/2026-12/k582-hung-store-fence-20261226.md), mount test in which a test hook held one
  server's data directory for 90 s; 1.0 has it too, by reading). *When:* a data drive hangs on the server that leads the metadata, and a
  client session with an unfinished write there is ended, by the operator's fence or, by reading, by an unmount. *You see:* on
  another mount `write()`, `fsync()`, `close()`, `stat()` and `unlink()` returned `EIO`, mostly after 30 to 61 s; `open()` returned
  only after 30 to 90 s, sometimes with `EIO`. Where that server led only one of the two metadata groups, only `fsync()` and `close()`
  failed. *Do:* stop that server. In 6 of 6 runs the calls still waiting then returned 0 after about 1 s. Calls that had returned `EIO`
  have failed: write the data again. A drive that really hangs may keep the process from ending; that was not tested.
- **Two servers behind on each other's metadata** ([K583](../status/2026-12/found-with-101-20261228.md#k583), mount test in which a test hook held both servers back; not seen in a
  running cluster; 1.0 has it too, by reading). *When:* the metadata has two groups, led by two different servers, and each of
  these servers stays behind in the other's group for about 30 s. *You see:* `stat()` and other lookups by name can fail with
  `EIO` after about 31 s, or take that long, on both mounts tested, one of them on the up-to-date server. In the test, with
  files of 8 MiB, 5 of 8 `stat()` calls failed and 3 answered after 17 to 30 s. Creating files worked there; in a small test of the code `open(O_CREAT)` failed the same way after 30 s. These calls change
  nothing, so no data is lost (by reading). *Do:* call it again once the servers have caught up (not tested).
- **Two servers stopped in a cluster of four or more** ([K585](../status/2026-12/found-with-101-20261228.md#k585), mount test on one host, over TCP and RDMA; 1.0 has it too, by
  reading). *When:* two servers stop at about the same time, and both are among the three chosen for a new part of a file.
  *You see:* `write()` can return -1 with `EIO` after about 0.8 s, although enough servers are up to store the data. In the
  test, which wrote only such parts, one `write()` of 64 KiB failed in 15 of 56 runs with five servers and in 16 of 16 with
  four. A `write()` of 128 KiB and the `fsync()` after it returned 0 in all 28 runs. *Do:* write the same data again. In the
  test the second `write()` succeeded at once all 24 times it was tried, and the data read back was right. A program that
  goes on without writing again does not get the failed data into the file, and a later `fsync()` and `close()` both returned
  0 (16 of 16 runs), since `write()` had already reported the error. If an earlier `write()` to the same 128 KiB part had
  succeeded, `fsync()` returned `EIO`, and that data could be read, unchanged, once the servers were back (24 of 24 runs).
- **A server with a full or failed metadata drive is sent the metadata again and again** ([K576](../status/2026-12/k576-image-resend-20261226.md), by reading, not run on 1.0.1).
  *When:* a server's metadata drive is full, fails or is damaged while the server takes a full copy of the metadata from another
  one. *You see:* no call fails for this; the copy is sent again without pause, which uses network and processor on both servers.
  How much, and how much slower calls become, was not measured. *Do:* stop that server until the drive has space or is repaired.
  Its log may repeat `raft-snap: import failed`; on a full drive it may say nothing.
- **Very large metadata stores are slow and can pause** (L44 and L51 of [alpha 1.0](alpha-1.0.md)). Measured on the store
  alone, without a cluster: 47,800 files a second at the start, 17,600 at 134 million files; for the files after that, 9,600
  to 13,000 a second, with a longest pause of 7 to 14 seconds per run. Why the pauses differ so much is not known yet. Larger
  sizes were not measured. From reading the code, not tested in a cluster: while all servers are that full, other operations
  such as `stat()` can wait too. During such a pause, `rename()` can fail with `EBUSY` after 8 seconds; `mkdir()`, `unlink()`
  and `rmdir()` fail with `EBUSY` after 30 seconds, and `fsync()` with `EIO`. Creating a file that is held up for more than 30
  seconds fails with `EIO`; the file may still appear later.
- **Connection limit: 4,096 per server; it cannot be changed** ([K480](../status/k/K480.md), [K502](../status/k/K502.md)). *When:*
  about 64 busy mounts could reach it (calculated, not run). *You see:* a new mount waits, then fails while busy mounts hold all
  connections. With all three servers at the limit (filled by a script with plain connections, 10 rounds), calls of a mount that was already
  there suffered too: in 4 rounds one `fsync()` returned `EIO` after 30.8 s and one `rename()` `EBUSY` after 8.0 s, in the other 6 `fsync()` took
  12 to 13 s. In the 3 failed rounds that were looked at, neither change had been made
  ([K586](../status/2026-12/found-with-101-20261228.md#k586)). In a test before the last connection change, new mounts got in less often with this release's change (2 of 9)
  than without it (9 of 9); not measured since. After a server at its limit restarted, the longest wait of a mount to reconnect
  was 4.7, 16.1 and 3.6 s in three runs (limit 128), with no failed call. *Do:* keep the number of busy mounts well below 64.
- **A restarted server filled by the mounts** ([K395](../status/k/K395.md), mount test with the limit lowered to 128, 12 mounts).
  *When:* a server restarts and the mounts take all its connections before the other servers reach it. A server at its limit
  keeps no place for the others. *You see:* calls wait, and `fsync()` can return `EIO` after about 30 s; seen in 1 of 20 runs
  (two calls; the restarted server was out of reach for 29 s). In 3 of 46 later rounds of the same test it was out of reach for 22 to 32 s, and one `fsync()`
  returned `EIO` after 30.0 s. In 16 further rounds one had seven `fsync()` calls that returned `EIO` after 30 s. The next calls returned 0. No lost data was
  seen, but this test cannot prove it. 1.0 has the same limit; whether it waits the same way was not tested. At
  the default limit of 4,096 it was not seen in 20 runs with 12 mounts. A mount holds up to 64 connections to a server, so
  about 64 busy mounts could reach that limit (calculated, not run). *Do:* write the data again and call `fsync()` (not tested).
- **Emptying a file when every server is at its limit** ([K510](../status/k/K510.md), the same mount test; 1.0 has it too). *When:* a
  server restarts and the others are at their connection limit. *You see:* `open()` with `O_TRUNC` or `truncate()` can return
  `EBUSY` or `EIO` after 8 s: five `open()` calls in the final test run, two in 20 earlier runs. The call failed, but the file can be empty all the same
  (POSIX says that a failed `open()` changes nothing): in a test where the server's answer came late it was emptied in 30 of 30
  runs, after the five errors of the final run in none. It is whole or empty, never mixed; data written after the error was kept in 30 of
  30 runs. *Do:* do not rely on the old content after this error; repeat the call (not tested). A repair is in preparation.
  The same holds for any `truncate()` or `open()` with `O_TRUNC` that ends with `EBUSY` or `EIO` after 8 s, whatever held the server up.
- **`fsync()` `EIO` after 0.1 to 2 s while a server is being stopped** ([K589](../status/2026-12/found-with-101-20261228.md#k589), forced in a mount
  test over TCP and RDMA, 3 of 3 each; seen once without forcing it, on a test build with a further change; 1.0 has the same code). *When:* a server is stopped for a
  restart and the server that leads does not answer it at that moment, because it hangs or is at its connection limit. *You see:* one
  `fsync()` can return `EIO` after 0.1 to 2 s instead of waiting; calls that change names can end the same way
  although the change was made: forced over TCP, `mkdir()` and `rename()` returned `EIO` 3 of 3 each, and the directory was there, the file renamed. *Do:* write the data
  again and call `fsync()` (not tested); after a failed change of a name, look whether it was made before you repeat it. Repairs are in preparation.
- **`EIO` for one of several writers of the same place** ([K386](../status/k/K386.md); L102 of [alpha 1.0](alpha-1.0.md) says that no
  call fails; on 1.0.1 one did, and by reading, 1.0's code can end such a wait with `EIO` too). *When:* programs on two mounts write the same part of a file again
  and again, each write followed by `fsync()`. *You see:* one of them waits much longer than the others, and after 30 s without getting its turn its
  `write()` returns `EIO`. Seen once in three runs of one release test at this version, with two writers on each of two mounts for 60 s (the
  failed run was over RDMA, on a host where other tests ran); no other call failed, and that write's bytes were not saved. The same load, repeated on that
  host alone and with four clusters at a time, failed in none of 30 rounds with 1.0.1 and none of 30 with 1.0. *Do:* write again (not tested). Let only one mount at a
  time write to the same 128 KiB part.
- **A new file that cannot be saved** ([K587](../status/2026-12/found-with-101-20261228.md#k587), forced in a mount test on 1.0 and 1.0.1; without forcing it, seen once in 17 runs of one gate
  test and in none of 177,000 files). *When:* one mount creates a file, and in the same moment (a window of about 16 millionths of a second, at
  most about a thousandth) another mount looks the name up, for example with `stat()` or `ls -l`. *You see:* `write()` succeeds, `fsync()` or `close()` returns
  `EIO`, and the other mount shows the file empty. Opening it again or `O_TRUNC` does not help. Other files are not
  affected. An unmount then takes about 30 s, gives this file's bytes up and ends with exit 1 and `UNMOUNT DATA LOSS` in its log. *Do:* check `close()`. Remove the file, on any mount, and write it again, or write it under another name and
  `rename()` it over; both worked in the test. A repair is prepared.
- **Reading while a save is undecided** (seen only in a test that holds the save back; 1.0 has it too). *When:* the servers have not decided a
  save for longer than 16 s, `fsync()` has failed or still waits, and a program on another mount opens the file. *You see:*
  until the save is decided, `read()` (after about 16 s) and `fstat()` (after about 30 s) return `EIO` in the writing program
  too. No wrong bytes were seen in any order tried. *Do:* read again later. While no other mount asks for the file, the
  writer reads its own bytes at once.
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
- **Two mounts writing the same place** ([K527](../status/k/K527.md), small test; not seen on a mount). *When:* a mount
  has stored a 128 KiB part, but the server's answer has not reached it yet or is lost; another mount then changes bytes of
  that part and saves them; the first mount then sends the part again. *You see:* no error; the other mount's saved bytes are replaced by
  older ones. By reading the code, 1.0 has it too, in more cases. *Do:* no tested way around it is known.
- **A save ends in `EIO` when the servers accept no new connection** ([K538](../status/k/K538.md), mount test; 1.0 has it too).
  *When:* the servers answer on the connections a mount already holds but accept no new one (the test forces this).
  *You see:* `fsync()` can return `EIO`, usually after 30 to 40 s and sometimes sooner (from 8 s in our
  tests, [K541](../status/k/K541.md)), though the servers still answer. The same can happen
  between two servers: one that cannot reach a new leader because that one accepts no new connection answers "busy", and `open()` and `fsync()` return
  `EIO` after 30 to 38 s ([K586](../status/2026-12/found-with-101-20261228.md#k586), test hook). One call can also wait several times in a
  row: up to 103 s was measured with a server that refused to store ([K536](../status/k/K536.md)). *Do:* check why the
  servers accept no new connection, then write the data again and call `fsync()` (not tested).
- **A missed wake-up over RDMA** ([K588](../status/2026-12/found-with-101-20261228.md#k588), small test and a stress run of the code alone, 3 times in 34.7 million; not seen on a
  mount; 1.0 has it too). *When:* a message arrives just as the receiver goes to sleep. *You see:* that call can wait until its own limit and
  return `EIO` or `EBUSY`. *Do:* repeat the call (not tested).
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
- **Data of a failed `write()` can still appear** ([K389](../status/k/K389.md), by reading; 1.0 has it too). *When:* a `write()`
  returned an error because the servers did not answer for 30 s, and they answer again. *You see:* its bytes can appear in the
  file within moments of the servers having a leader. The error stays the call's result. *Do:* after an error, write the data
  again and call `fsync()`.
- **Unmounting without a majority of servers** ([K581](../status/2026-12/k581-unmount-no-majority-20261226.md), mount test; 1.0 has it too, by reading). What `fsync()` returned 0 for is
  stored. *When:* a mount holds unsaved data and fewer than a majority of the servers run. *You see:* `umount` returns, but
  `efs-fuse` stays about 30 s for each 128 KiB not yet saved, without a log line. *Do:* bring the servers back rather than ending
  it: it then stores what it has not given up yet and exits 0. After an exit 1 or a kill, fence the old session
  ([steps](#if-a-mount-crashed-or-its-host-was-lost)), or other mounts get `EIO`.
- **`efs-bench` with more than 256 MiB of unsaved data** ([K578](../status/2026-12/k578-efs-bench-limit-20261226.md); 1.0 has it too). *When:* for example `--size 1G --workers 8`.
  *You see:* it ends with an I/O error on a healthy cluster. Mounts are not affected. *Do:* use `--size` up to `256M`, or set
  `EFS_DCACHE_HARD_BYTES` higher.
- **Rewriting the same place without pause** ([K531](../status/k/K531.md), mount test; L104). *When:* a program writes the
  same part again and again with no pause. *You see:* from some point `fsync()` or `close()` returns `EIO`; what was written
  since the last successful `fsync()` can be lost, and writes to some other files of that mount can fail too (seen on a
  development build). *Do:* check `fsync()` and `close()`, call `fsync()` where the data must survive, and after unmounting
  wait until `efs-fuse` has ended and check its exit code.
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
returns `EIO` instead of `EFBIG`), and the second part of [K520](../status/k/K520.md). Also [K546](../status/k/K546.md),
[K547](../status/k/K547.md), [K548](../status/k/K548.md), [K549](../status/k/K549.md) and [K550](../status/k/K550.md): found by reading
or in small tests, see the rows.

- P25 is wider than 1.0's notes said: on the mount where a call on the dead file waits, creates, removals and renames of other names in that directory wait up to 30 s and then succeed ([P25](../using/alpha-1.0-posix.md); [K556](../status/k/K556.md)).

- A lock request that was waiting when its client was killed is granted when the holder unlocks, and holds the lock against other clients until the operator fences that client ([P53](../using/alpha-1.0-posix.md), [K557](../status/k/K557.md)).

## What was tested

The release gate ran on commit `e94194048dd9` on December 27 and 28, 2026. Every part ran; two ended with failed calls that this
release keeps as known limits, one with a failed check of its own, and the others passed ([results, run by run](../status/2026-12/gate101-final-run-20261225.md)):

- part 4: one `close()` returned `EIO` (K587, above);
- part 7c, a server restarted while all are at their connection limit: five `open()` calls with `O_TRUNC` returned `EBUSY`, where
  the test allows four failed calls ([K510](../status/k/K510.md), above);
- part 5: all 29 groups passed, but the part's network card check failed: one group had run on the host's other RDMA card. That
  group ran again on the named card and passed.

Three phases of one test, reads while a file is being overwritten, ran outside the parts, on a build with test hooks, over TCP and RDMA, and
passed. The [results page](../status/2026-12/gate101-final-run-20261225.md) names every cell that was not run.

What ran:

- the unit and mounted tests on two hosts, the fault tests, and the sanitizer runs;
- the POSIX suites over TCP and over RDMA (3 servers on one host each time);
- frozen, killed and refusing servers, and a server that catches up from a full copy of the metadata;
- the upgrade from 1.0 over TCP on separate hosts, also after killing all servers and the mount at once;
- a server whose drive hangs, on separate hosts.

Part 1b ran with the script of commit `99b14b1145ca`; the tagged tree's copy differs in the
name of a test directory only.
Inside the parts one test is a known failure ([K388](../status/k/K388.md)); one timing check read 1.04 s against its 1.00 s
bound on one of the two hosts and is not judged ([K122](../status/k/K122.md)); one sanitizer case cannot run with our
toolchain; and one mounted test did not reach the state it is meant to test ([K501](../status/k/K501.md); its small tests
passed). The suites ran with three servers and some single
tests with more; the suites with six and nine servers were left out ([D210](../status/decisions.md)). Not tested:
power loss, host failure, and the upgrade over RDMA.
