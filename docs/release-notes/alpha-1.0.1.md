# EFS alpha 1.0.1: release notes (DRAFT, not released)

**Draft of Dec 23, 2026. Nothing here is published.** Mike decides the wording and the publication. A mark
**[NOT LANDED: K…]** means that the sentence depends on a fix that is not on devel yet (checked at devel `5c0c41feb`);
**[NOT RUN]** means that the final 1.0.1 build has not been run for it. Every printed line below was recorded on devel
`5b909410181d`, not on the final build ([page](../status/2026-12/compat-1.0-to-1.0.1-20261223.md)).

## Upgrading from 1.0

Your stores stay. The whole cluster and every mount change together; there is no rolling upgrade.

### Steps

1. Unmount every mount, on every client host: `./scripts/client.sh stop /mnt/efs`.
2. Stop every server, on every server host: `./scripts/server.sh stop /data/efs`.
3. Install the 1.0.1 build on every server host and every client host.
4. Start the servers with the commands you used before, the first node with its address, the others as before:
   `./scripts/server.sh ADDR:PORT STORAGE` (and `... SEED:PORT` for a joiner). **Do not use `server.sh init` or
   `--init-cluster` on an existing cluster.** That is for the first start of a new cluster only.
5. Mount again: `./scripts/client.sh SERVER:PORT /mnt/efs`.

**[NOT RUN]** on the final build, on separate hosts or over RDMA. On devel, over TCP on one host, a stopped 1.0 cluster
opened with every old entry equal.

### If a mount crashed or its host was lost

Files that mount was writing can answer `EIO` (after about 30 s) until you fence its session. This is so in 1.0 too.
After step 4:

1. Make sure the old mount is dead: the host is off or isolated, or its `efs-fuse` process is gone.
2. Find the line `session uuid=UUID epoch=N` in that mount's log.
3. Run `efs-mgmt raft-session SERVER:PORT fence UUID` with the 1.0.1 `efs-mgmt`. If it does not print `status=0`, ask
   the next server.

What the dead mount had not stored is lost; calls whose `fsync()` had returned 0 are kept.

### Never run both builds in one cluster

Every mix is refused. If one server is still on 1.0, **every new mount fails at start**:

```
node 10.1.223.58:23603 refused protocol 27 (rc=-7)
Cluster does not support client protocol 27: upgrade the daemons before this client
```

`efs-mgmt status` shows that server `DOWN` and the cluster `DEGRADED`, and does not say that its version is old:

```
10.1.223.58:23603 refused or did not answer the protocol 27 declaration (rc=-7)
```

The forgotten server itself prints `efsd started` and exits 0 from `server.sh`; its log repeats `Failed to rejoin via
...`. Mounts made before it was started keep working. Stop it, install 1.0.1 there, start it again.

**[NOT LANDED: K398]** K398 changes the messages at this first exchange; take the lines again from the final build.

### A 1.0 mount on a 1.0.1 cluster

The mount fails, exit 1, nothing is mounted and nothing is written. The only error line is:

```
Could not discover cluster from any bootstrap node
```

The reason is in the log of the server it asked (`STORAGE/log/efsd.log`), for the first ten refusals and then every
1000th:

```
handler: refused declaration of protocol 26; this daemon serves only after a protocol 27 declaration; closing (1 so far)
```

A 1.0.1 mount on 1.0 servers prints the same "Could not discover" line. **[NOT LANDED: K398]** With K398 it also says
why: `declaration: refused the server at ADDR: it speaks protocol 26, this binary 27: upgrade the servers` (read from
the source, not run).

### Also know

- **Free space can differ** from 1.0 on the same data: near a full disk `df` now shows less, because 1.0 counted room
  that a store refuses ([K443](../status/k/K443.md)).
- **Going back to 1.0 is not promised.** Do not plan on it.
- **Not tested:** power loss and host failure. The crash tests killed processes only.

## The rest of the notes: headings only

- **Wrong or old bytes, fixed:** [K474](../status/k/K474.md), [K500](../status/k/K500.md); also
  **[NOT LANDED: K508, K501, K485, K482, K511]**.
- **Calls that failed though they should not, fixed:** [K514](../status/k/K514.md); also
  **[NOT LANDED: K465, K518, K497, K470, K473, K489 (else 1.2)]**.
- **Slow or hung members:** [K475](../status/k/K475.md), [K488](../status/k/K488.md), [K399](../status/k/K399.md): a hung
  drive is reported, `stat()` waits less with a frozen member, a cut-off leader steps down.
- **Servers on empty storage:** [K494](../status/k/K494.md), [K498](../status/k/K498.md): a server with an empty or
  unmounted store refuses to start as a member.
- **Metadata images:** [K503](../status/k/K503.md): writing one no longer takes memory that grows with the store.
- **Connection limit:** **[NOT LANDED: K387, K484, K502]** mounts that work keep working when members are at their limit.
- **Inode numbers:** **[NOT LANDED: K398]** an old number is not mistaken for a new file.
- **Limit: connections:** 4,096 per server, compiled in; about 64 busy mounts reach it
  ([K480](../status/k/K480.md)). What an operator sees then **[NOT LANDED: K387]**.
- **Limit: rewinddir()** gives the old listing again ([K522](../status/k/K522.md)).
- **Limit: a server restart can store two of three**, with K387 ([K524](../status/k/K524.md)) **[NOT LANDED: K387]**.
- **Limit: read() can fail once with `EIO`** as a silent member answers again ([K525](../status/k/K525.md)).
- **Limit: a slow drive** on one server can fill its connections with 12 mounts ([K516](../status/k/K516.md)).
- **Limit: an unlock can be refused** and leave the lock held ([K520](../status/k/K520.md)); open question whether a fix
  enters 1.0.1.
- **Limits of 1.0:** they stay as in [alpha 1.0](alpha-1.0.md) unless listed here as fixed.
- **What was tested:** the release gate. **[NOT RUN]**
