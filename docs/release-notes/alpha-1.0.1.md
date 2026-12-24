# EFS alpha 1.0.1: release notes (DRAFT, not released)

**Draft of Dec 23, 2026. Nothing here is published.** Mike decides the wording and the publication. A mark
**[NOT LANDED: K…]** means that the sentence depends on a fix that is not on devel yet (checked at devel `d7f8c0c70`);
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

## The rest of the notes: headings only

- **Wrong or old bytes, fixed:** [K474](../status/k/K474.md), [K500](../status/k/K500.md), [K501](../status/k/K501.md),
  [K485](../status/k/K485.md), [K482](../status/k/K482.md), [K511](../status/k/K511.md).
- **Calls that failed though they should not, fixed:** [K514](../status/k/K514.md), [K465](../status/k/K465.md), [K518](../status/k/K518.md),
  [K497](../status/k/K497.md), [K470](../status/k/K470.md), [K491](../status/k/K491.md); also **[NOT LANDED: K473]**.
- **Slow or hung members:** [K475](../status/k/K475.md), [K488](../status/k/K488.md), [K399](../status/k/K399.md): a hung
  drive is reported, `stat()` waits less with a frozen member, a cut-off leader steps down.
- **Servers on empty storage:** [K494](../status/k/K494.md), [K498](../status/k/K498.md): a server with an empty or
  unmounted store refuses to start as a member. A new server waits, and says for whom, while a listed member does not
  answer; `--join-with-member-down` joins without waiting.
- **Metadata images:** [K503](../status/k/K503.md): writing one no longer takes memory that grows with the store.
- **Connection limit** ([K387](../status/k/K387.md), [K484](../status/k/K484.md)): mounts that work keep working when members are at their limit. A mount may need some time to
  connect again to a member that restarted at its limit, up to about 16 s seen ([K502](../status/k/K502.md)); no call failed.
- **Inode numbers** ([K398](../status/k/K398.md)): an old number is not mistaken for a new file.
- **Limit: connections:** 4,096 per server, compiled in; about 64 busy mounts reach it
  ([K480](../status/k/K480.md)). What an operator sees then: to be written.
- **Limit: two computers writing the same place in a file** ([K527](../status/k/K527.md), D200): 1.0.1 closes the common way in which one computer's
  older bytes replace the newer saved bytes of another. A narrow way stays: one computer has two uploads of the
  same 128 KiB part under way, another saves bytes that were in the first upload, and the second upload is then sent again. No call reports an
  error. It was found by reading the code, not seen in use; 1.0 has it too, and wider.
- **Limit: rewinddir()** gives the old listing again ([K522](../status/k/K522.md)).
- **Limit: a server restart can store two of three**, with K387 ([K524](../status/k/K524.md)).
- **Limit: read() can fail once with `EIO`** as a silent member answers again ([K525](../status/k/K525.md)).
- **Limit: uploads that stay blocked** ([K529](../status/k/K529.md)): if one upload request is delayed for a long time under very heavy writing, `write()`
  and `fsync()` in a part of the mount can return `EIO` until the mount is restarted. Shown by a small test, not seen in use; 1.0 has it too.
- **Limit: after an I/O error, lost bytes are not marked in one rare case** ([K512](../status/k/K512.md)): when the retry of an upload fails and an older upload of the same
  128 KiB part is given up, `fsync()` or `close()` returns `EIO` once, and later reads may return older bytes without an error. After an `EIO`, write the data again.
  Shown by a small test, not seen in use; 1.0 has it too.
- **Limit: a store that refuses to write** ([K489](../status/k/K489.md), D202): `fsync()` and `close()` return `EIO` only after 3.5 to 6 minutes, not after 30 s.
  No wrong data was seen.
- **Limit: a program that rewrites the same megabyte without a pause** ([K531](../status/k/K531.md)): this can leave a mount unable to store that part of the file;
  `close()` or `fsync()` returns `EIO`, what was written since the last successful `fsync()` may be lost, and another mount cannot open the file until the first one is unmounted.
  **[NOT LANDED: K531]** 1.0.1 closes the way that was seen; a second, rarer one stays.
- **Limit: two starts on one mount point within a second** ([K535](../status/k/K535.md)) can leave a dead mount: `stat()` gives `ENOTCONN` and a new start fails until
  `fusermount3 -u` on it.
- **Limit: a slow drive** on one server can fill its connections with 12 mounts ([K516](../status/k/K516.md)).
- **Limit: SQLite in WAL mode** ([L11](alpha-1.0.md)): the first `CREATE TABLE` fails with "disk I/O error", because the `-shm` file needs a shared
  mapping, which EFS refuses with `ENODEV`. The default journal mode works. WAL works if `PRAGMA locking_mode=EXCLUSIVE` is set first, for one
  connection at a time.
- **Limit: an unlock can be refused** and leave the lock held for 3 to 4 minutes ([K520](../status/k/K520.md)); a fix enters 1.0.1 if it is small (D199)
  **[NOT LANDED: K520]**.
- **Limit: a full server** is listed `DOWN`, and a new mount calls it an older daemon or down
  ([K519](../status/k/K519.md)).
- **Not in 1.0.1:** [K480](../status/k/K480.md), [K395](../status/k/K395.md), [K478](../status/k/K478.md),
  [K507](../status/k/K507.md), [K509](../status/k/K509.md), [K510](../status/k/K510.md), [K517](../status/k/K517.md),
  [K520](../status/k/K520.md) part 2.
- **Limits of 1.0:** they stay as in [alpha 1.0](alpha-1.0.md) unless listed here as fixed.
- **What was tested:** the release gate. **[NOT RUN]**
