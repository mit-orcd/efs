# EFS alpha 1.0.1: release notes (DRAFT, not released)

**Draft of Dec 23, 2026. Nothing here is published.** Mike decides the wording and the publication. A mark
**[NOT LANDED: K…]** means that the sentence depends on a fix that is not on devel yet (checked at devel `bfb5b46d40`);
**[NOT RUN]** means that the final 1.0.1 build has not been run for it. The printed lines below were recorded on devel
`5b909410181d` and the crash take-over was run on devel `a3cb44c19`, neither on the final build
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

**[NOT RUN]** on the final build, on separate hosts or over RDMA. On devel, over TCP on one host, a stopped 1.0 cluster
opened with every old entry equal.

### If a mount crashed or its host was lost

Files that mount was writing can answer `EIO` (after about 30 s) until you fence its session. This is so in 1.0 too.
After step 5:

1. Make sure the old mount is dead: the host is off or isolated, or its `efs-fuse` process is gone.
2. Find the line `session uuid=UUID epoch=N` in that mount's log. If the log is lost with the host, find the owner from
   a file that answers `EIO`: `raft-lookup-path`, then `raft-rights-holder`
   ([steps](../how-it-works/failure-routes.md#raft-rights-holder)).
3. Run `efs-mgmt raft-session SERVER:PORT fence UUID` with the 1.0.1 `efs-mgmt`. It prints `status=0` and exits 0.

What the dead mount had not stored is lost; in the crash test no write whose `fsync()` had returned 0 was lost.

### Never run both builds in one cluster

Every mix is refused. If one server is still on 1.0, **new mounts fail at start**. A mount that asks an upgraded server
first prints this; the address is the server to upgrade (here a test host):

**[NOT RUN]** since K398 and K387 changed the code that prints these two lines; read them again on the final build.

```
node 10.1.223.58:23603 refused protocol 27 (rc=-7)
Cluster does not support client protocol 27: upgrade the daemons before this client
```

A mount that is given the old server's own address can be expected to print only the "Could not discover" line below
(read from the source, not run).

`efs-mgmt status` shows that server `DOWN` and the cluster `DEGRADED`, and does not say that its version is old:

```
10.1.223.58:23603 refused or did not answer the protocol 27 declaration (rc=-7)
```

The forgotten server itself prints `efsd started` and exits 0 from `server.sh`; its log repeats `Failed to rejoin via
...`. A mount made before it was started went on writing, `fsync()`ing and reading, on two servers. Stop the old server,
install 1.0.1 there, start it again.

### A 1.0 mount on a 1.0.1 cluster

The mount fails, exit 1, nothing is mounted and nothing is written. The only error line is:

```
Could not discover cluster from any bootstrap node
```

The reason is in the log of the server it asked (`STORAGE/log/efsd.log`), for the first ten refusals and then every
1000th (with K398 it also names the peer's address):

```
handler: refused declaration of protocol 26; this daemon serves only after a protocol 27 declaration; closing (1 so far)
```

A 1.0.1 mount on 1.0 servers prints the same "Could not discover" line. With K398 it also says
why: `declaration: refused the server at ADDR: it speaks protocol 26, this binary 27: upgrade the servers` (read from
the source, not run). This missing reason is [K523](../status/k/K523.md).

### Also know

- **Free space can differ** from 1.0 on the same data: `df` no longer counts the reserve that a store keeps back and
  would refuse to write into ([K443](../status/k/K443.md)).
- **Going back to 1.0 is not promised.** Do not plan on it.
- **Not tested:** power loss and host failure. The crash tests killed processes only.

## Fixed since 1.0

How each defect was shown before it was fixed:

- **(mount test)** a test on a mounted cluster showed it, often with a forced fault, a slowed server or a lowered limit.
- **(small test)** only a test of the code by itself showed it; no mounted run reached it.
- **(by reading)** it was found by reading the code.

These say how it was found, not how often it happens in use.

### Wrong or old bytes

- **Small separate writes into an existing file** ([K474](../status/k/K474.md), mount test). After 33 or more small writes into one 128 KiB
  part, every `write()` and `fsync()` returned success but the bytes between them could read as zeros on every mount. Now only the
  bytes you write change.
- **Zeros after a write that failed** ([K508](../status/k/K508.md), mount test). After a `write()` was given up and `fsync()` had returned
  `EIO`, a later 128 KiB write of the same part could succeed and then read as zeros from the first lost byte on, also over another
  mount's saved data. This is limit L101 of 1.0. Now each byte is the old or the new one. **[NOT RUN]** the check on the final build.
- **Another mount's bytes missing after its `close()`** ([K500](../status/k/K500.md), mount test). `read()` could return the old contents of a
  part after the other mount's `close()` had returned 0. Now it returns the new bytes.
- **Older bytes stored again over newer ones** ([K501](../status/k/K501.md), small test). After a lost server answer a mount could store bytes it
  had already saved a second time, over another mount's newer write, with every call returning 0. Now it does not, except in the
  narrow case listed under the limits ([K527](../status/k/K527.md)).
- **`read()` returning the previous version** ([K485](../status/k/K485.md), mount test). A `read()` on the same mount, after a `write()` had
  returned, could give the bytes of the write before. Now it gives the written bytes.
- **Zeros after `ftruncate()` and rewrite** ([K482](../status/k/K482.md), mount test). For up to about 100 ms `read()` of a part just written again
  could return zeros. Now it returns the written bytes.
- **A lost write reported only once and then forgotten** ([K511](../status/k/K511.md), small test). After `fsync()` had returned `EIO`, the mount could
  forget which bytes were lost, so older bytes stayed without a sign. Now they stay marked as lost until written again. One rarer case
  stays ([K512](../status/k/K512.md), below).

### Calls that failed although they should not

- **`fsync()` `EIO` when two mounts write the same part** ([K514](../status/k/K514.md), by reading, then small test). The first mount's bytes were
  dropped although another try would have stored both. Now it tries again.
- **`open()` `EIO` from a busy server** ([K465](../status/k/K465.md), mount test). `open()` gave up after 16 tries, 16 to 18 s, although all servers
  answered. Now it keeps trying while there is progress; it gives up after 30 s without any.
- **`truncate()`, `utimensat()`, `setxattr()` failing after 1 s with one server hung** ([K518](../status/k/K518.md), mount test). They returned `EBUSY`
  although two servers served. Now they wait for room, up to 30 s without progress.
- **One server with an empty data directory** ([K497](../status/k/K497.md), mount test). `fsync()` and `close()` returned `EIO` after 30 s and `mkdir()`
  `EBUSY` after 38 s, although two servers were healthy. Now they succeed.
- **`open(O_CREAT|O_EXCL)` returning `EBUSY`** ([K470](../status/k/K470.md), mount test). The file had been created, and nothing was logged. Now such a
  failure is `EIO` with one log line. `truncate()` can still return `EBUSY` after 8 s ([K510](../status/k/K510.md)).
- **A new write dropped after a failed one** ([K491](../status/k/K491.md), small test). A `write()` made just as the mount cleared away failed bytes
  could be lost while the next `fsync()` returned 0. Now it is not dropped silently: the call reports `EIO`.

**[NOT LANDED: K473]** (mount test)

- **`read()` `EIO` while the same bytes are being rewritten** ([K473](../status/k/K473.md)). With a writer overwriting a part without pause, a `read()`
  of it could return `EIO` although the file was whole. Now it returns the bytes before or after a write.

**[NOT LANDED: K520]** (mount test)

- **An unlock refused** ([K520](../status/k/K520.md)). With 16 lock calls of one mount already waiting, an unlock could be refused and the lock
  stayed held for 3 to 4 minutes. Now an unlock is never refused for that reason. The 17th waiting lock call is still refused (below).

### Slow, hung or failing servers

- **A server whose drive hangs** ([K475](../status/k/K475.md), mount test). The cluster went on with two and the status said all was
  well. Now `efs-mgmt status` shows that server as "Not storing".
- **`stat()` taking 14 to 15 s with one server frozen** ([K488](../status/k/K488.md), mount test). `close()` could also end in `EIO` there. The wait on the
  frozen server is now cut and another one is asked. No time is promised.
- **A server started on empty storage** ([K494](../status/k/K494.md), mount test). If its data drive was missing after a boot, it started as the same
  server with nothing on it. Now it refuses to start.
- **The first server started on an empty data directory** ([K498](../status/k/K498.md), by reading; no wrong result was seen). It could vote in the old
  cluster. Now such a server takes no part. A new server waits while a listed server does not answer, and says for which;
  `--join-with-member-down` joins without waiting. **Do not use `--init-cluster` on an existing cluster.**
- **Memory while saving metadata** ([K503](../status/k/K503.md), by reading; measured on a kept test store). A server's memory use grew with the size of the store while it
  wrote a metadata snapshot. It no longer does.

### Connections and inode numbers

- **Working mounts getting `EIO` when servers are at their connection limit** ([K387](../status/k/K387.md), mount test with a lowered
  limit). `fsync()` could return `EIO` on a healthy cluster, and much data was stored on two of three servers. In the test with a
  server restarted at its limit no call fails now. Some data can still be stored on two of three until it is rebuilt, far less
  than before.
- **A new mount failing at once and advising an upgrade** ([K484](../status/k/K484.md), mount test). At the limit, a mount of a healthy cluster failed
  at once. Now it waits, and at the end says that a server is at its connection limit or restarting.
- **Old inode numbers** ([K398](../status/k/K398.md), by reading, then small test; nothing was seen). After a cluster is formed anew, an old mount is
  refused, so it cannot reach a different file through an old number.

## Known limits

Each limit: when, what the program sees, what to do. The limits of [alpha 1.0](alpha-1.0.md) stay unless listed above as fixed.

- **Connection limit: 4,096 per server, fixed** ([K480](../status/k/K480.md), [K502](../status/k/K502.md)). *When:* about 64 busy mounts (L86).
  *You see:* new mounts fail while busy mounts hold all connections; after a server at its limit restarts, a mount can need up to
  about 16 s to reconnect, with no failed call. *Do:* keep the number of busy mounts well below 64.
- **A full server is called `DOWN`** ([K519](../status/k/K519.md)). *When:* it has no free connection. *You see:* `efs-mgmt status` shows it `DOWN`,
  and a new mount calls it an older server or down. *Do:* check the server is running before you replace it.
- **A slow drive fills connections** ([K516](../status/k/K516.md)). *When:* one server's drive is slow and many mounts write (12 in the test).
  *You see:* calls succeed, but that server reaches its limit and new mounts are refused there for a while. *Do:* no setting helps; replacing
  the slow drive removes the cause (not tested).
- **17 or more waiting locks** ([K520](../status/k/K520.md)). *When:* 16 `flock()` calls of one mount already wait. *You see:* the next blocking
  `flock()` returns `EAGAIN` at once. *Do:* treat `EAGAIN` as "try again"; keep fewer waiters.
  **[NOT LANDED: K520]** *Add this sentence if the unlock fix does not enter:* in the same state an unlock can be refused too, and
  the lock then stays held for 3 to 4 minutes.
- **Two computers writing the same place** ([K527](../status/k/K527.md), small test; not seen on a mount). *When:* one mount has two uploads of the
  same 128 KiB part under way, another saves bytes that were in the first, and the second is then sent again. *You see:* no error;
  the other computer's saved bytes are replaced by older ones. 1.0 has it too, and wider. *Do:* no tested way around it is known.
- **Listing after `rewinddir()`** ([K522](../status/k/K522.md), mount test). *When:* a directory is read again on the same open stream. *You see:* the
  old list, also names since removed. *Do:* `closedir()` and `opendir()` again.
- **A server restart can leave two copies of three** ([K524](../status/k/K524.md), test run under a thread checker). *When:* a server resets connections while
  it restarts. *You see:* calls succeed; the data is on two servers until it is rebuilt. *Do:* nothing; look at the status before
  you stop another server.
- **One `read()` `EIO` as a silent server returns** ([K525](../status/k/K525.md), small test). *When:* one copy is reachable and a second server has
  just answered again. *You see:* `read()` returns `EIO` once. *Do:* read again.
- **Uploads that stay blocked** ([K529](../status/k/K529.md), small test; not seen on a mount). *When:* one upload request is delayed for long while
  very many others pass it. *You see:* `write()`, `fsync()` and `close()` on part of the mount return `EIO`. *Do:* mount again.
  1.0 has it too.
- **Lost bytes not marked after `EIO`** ([K512](../status/k/K512.md), small test; not seen on a mount). *When:* a retried upload fails and an older
  one of the same part is given up. *You see:* `EIO` once from `fsync()` or `close()`, later reads may give older bytes.
  *Do:* after any `EIO`, write the data again. 1.0 has it too.
- **A store that refuses to write** ([K489](../status/k/K489.md), mount test). *When:* every server refuses new data for minutes. *You see:*
  `fsync()` and `close()` return `EIO` only after 3.5 to 6 minutes, not 30 s; no wrong data was seen. *Do:* wait for the call to
  return; repair the servers that refuse.
- **Rewriting the same place without pause** ([K531](../status/k/K531.md), mount test; L104). Use one of the two entries.

  **[NOT LANDED: K531]** *A, if the fix does not enter:* *When:* a program writes the same part again and again with no pause.
  *You see:* from some point `fsync()` or `close()` returns `EIO`; what was written since the last successful `fsync()` can be
  lost, and calls on other files of that mount can fail too. *Do:* check `fsync()` and `close()`, and call `fsync()` where the
  data must survive.

  **[NOT LANDED: K531]** *B, if the fix enters:* 1.0.1 closes the way that was seen on 1.0. A rarer one stays. *When:* a program
  rewrites the same part with no pause. *You see:* `fsync()` or `close()` returns `EIO`, and what was written since the last
  successful `fsync()` can be lost. *Do:* check `fsync()` and `close()`, and call `fsync()` where the data must survive.
- **Two mount starts at once** ([K535](../status/k/K535.md), mount test). *When:* two `efs-fuse` starts on one mount point within a second. *You see:*
  `stat()` gives `ENOTCONN` and a new start fails. *Do:* `fusermount3 -u` the mount point, then start once.
- **SQLite in WAL mode** (L11). *When:* the first `CREATE TABLE` of a WAL database. *You see:* "disk I/O error", because shared
  mappings are refused with `ENODEV`. *Do:* use the default journal mode, or set `PRAGMA locking_mode=EXCLUSIVE` first and use
  one connection at a time.

### Not in 1.0.1

[K480](../status/k/K480.md), [K395](../status/k/K395.md), [K478](../status/k/K478.md), [K507](../status/k/K507.md), [K509](../status/k/K509.md),
[K510](../status/k/K510.md), [K517](../status/k/K517.md), and the second part of [K520](../status/k/K520.md).

## What was tested

The release gate. **[NOT RUN]**
