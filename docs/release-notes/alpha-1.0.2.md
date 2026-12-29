# EFS alpha 1.0.2: release notes

**Alpha 1.0.2, tag `v1.0.2-alpha`.** Use disposable data on a trusted network, as with
[alpha 1.0](alpha-1.0.md). The release tests ran on commit `7c714eee8060` (product code identical to `940b8f4070da`); the
tagged commit differs from it in documents and two lines of the test plan (`git diff --name-only 7c714eee8060 v1.0.2-alpha`
lists files under `docs/`, `README.md` and `scripts/candidate_plan.tsv`). A build from the tag reports the tagged commit. What ran is under [What was tested](#what-was-tested). The
[1.0.1 notes](alpha-1.0.1.md) stay true unless this page says otherwise.

## Upgrading from 1.0.1

Your 1.0.1 stores are taken over. The whole cluster and every mount change together; there is no rolling upgrade.

> **Warning: before step 1, search the whole of every server's `STORAGE/log/efsd.log`, also older starts,** for either of these
> lines ([K549](../status/k/K549.md)). Both end in `(K543)` and each is an equal reason to stop:
>
> - `kv-lsm: DIR: level 1 segments seg-1-N.sst and seg-1-M.sst cover one key range: ...`
> - `kv-lsm: DIR: the last block of level 1 segment ... cannot be read ...: this server's metadata may be damaged; ...`
>
> No such line at the last start does not prove that the store is sound: 1.0.1 can merge the two files without saying so.
>
> **If two servers print either line, do NOT upgrade.** With two such pairs, 1.0.2 stops metadata on both and no working cluster is left (the mount is
> refused, or `write()` and `fsync()` return `EIO`), and 1.0.1 then no longer starts on those stores. Copy your data off under
> 1.0.1 first. A damaged server can already return older values under 1.0.1, so check what you copy. After the upgrade
> `--rebuild-kv` refuses on either of the two. Files may still be readable through a read-only mount only if the sound
> server's log is as new as the other two's; do not count on it.
>
> **If one server prints either line,** do steps 1 to 3, start the other servers, run `efsd --rebuild-kv STORAGE` on the affected one,
> then start it and go on with step 5.

1. Unmount every mount, on every client host: `./scripts/client.sh stop /mnt/efs`.
2. Stop every server, on every server host: `./scripts/server.sh stop /data/efs`.
3. Install the 1.0.2 build on every server host and every client host.
4. Start every server with `./scripts/server.sh ADDR:PORT STORAGE`. **Do not use `server.sh init` or `--init-cluster` on an
   existing cluster.**
5. Mount again.

- **Stop all, then start all.** Do not run 1.0.1 and 1.0.2 servers in one cluster.
- **A store can carry damage it got under 1.0** ([K543](../status/k/K543.md)). The take-over does not repair it.
- **There is no supported way back to 1.0.1.** A 1.0.1 server refuses a store that 1.0.2 has served: it ends with exit code 1
  and writes no reason to its log. Keep a copy of data you cannot lose.
- **Coming from 1.0:** upgrade to 1.0.1 first. A 1.0 store is let in by 1.0.2, but that path is not tested.
- **Tested** on `9dd05fa6d4`, three servers on one host: after the upgrade from 1.0.1 all 210 names had the same inode, mode,
  link count, size, times and checksum, over TCP and over RDMA, also where a server's log still held changes it had not applied
  ([upgrade page](../status/2026-12/k549-upgrade-20261228.md)). On `940b8f4070da` the typed steps passed over TCP and RDMA, and a killed and a
  clean stop on three server hosts passed over both (same page).
- Also tested so: a clean stop and a killed stop, on one host and on three server hosts, over TCP and RDMA (after the clean
  stop no server reported an unclean one); and, on one host, one damaged server, where the other two served, `--rebuild-kv`
  brought it back and 50 files read with the newer bytes. The three-host clean and killed stops also passed on `baf6b2dd319b`.
- Steps 1 to 5 were also typed with `server.sh` and `client.sh` on three server hosts after a clean stop, over TCP and RDMA:
  all 210 names unchanged, on `1029e4006e` and `baf6b2dd319b` over both. The test used its own directories and port, switched builds by a
  link, and started each server from a shell that stayed open.
- Not tested: the fence below typed by hand, `--rebuild-kv` with these scripts, a store that has one of the two `(K543)`
  lines with these steps, after a power loss, and two damaged servers on separate hosts.
- **A mount that was killed, not unmounted, before the upgrade:** the space of a file it held open and had removed comes back
  only after you fence its session. In the test it was still used after 240 s, and was freed within 7 s of the fence. Use the
  **1.0.2** `efs-mgmt` (`efs-mgmt raft-session SERVER:PORT fence UUID`), not the 1.0.1 tool that
  [the 1.0.1 steps](alpha-1.0.1.md#if-a-mount-crashed-or-its-host-was-lost) name. Those steps say how to find the `UUID`.

## Fixed since 1.0.1

How each defect was shown before it was repaired:

- **(mount test)** a test on a mounted cluster showed it, often with a forced fault or a lowered limit.
- **(small test)** only a test of the code by itself showed it.
- **(by reading)** it was found by reading the code.

### Wrong or old bytes, or data that could be lost

- **Bytes written after a failed `truncate()` could be lost** ([K121](../status/k/K121.md), mount test with forced delays).
  After `truncate()` returned an error, a later `write()` and `fsync()` could succeed and the bytes be gone. The later bytes
  are now kept. The `truncate()` that returned an error can still cut the file afterwards; see "Also know".
- **`stat()` or `read()` beside a `truncate()` on another mount could see a size smaller than both the old and the new one**
  ([K628](../status/k/K628.md), small test). A program that took its write position from that size could write over stored
  bytes.
- **A mount could store zeros over confirmed bytes, with `fsync()` returning 0** ([K631](../status/k/K631.md), small test;
  not seen on a mount). It needs a server that is behind and answers that a part of the file does not exist. The mount no
  longer stores such zeros. By the code, `fsync()` can then return `EIO` if the server stays behind; this was not measured.
  What `read()` can still return is under "Known problems".
- **`fsync()` returned 0 although one copy was already known lost** ([K490](../status/k/K490.md), mount test). With one server
  down and one of the two remaining copies lost, `fsync()` returned 0 while `read()` returned `EIO`. `fsync()` now counts the
  copy as lost. A 4 KiB `write()` into a part that is already lost then returns `EIO`; writing the whole 128 KiB
  part again in one `write()` clears it.
- **A server with a damaged metadata block could disagree with the others without saying so** ([K507](../status/k/K507.md),
  small test). No call failed at first; if that server led later, a file that `open(O_CREAT)` had made could be missing, or a
  file removed by `unlink()` could be back. Such a server now stops serving metadata and says so. A bit that changed but still
  reads as valid data is not detected ([K506](../status/k/K506.md), 1.1).
- **A server could take a row missing from its own store as proof that a file is dead** ([K546](../status/k/K546.md), by
  reading) and remove that file's data: `read()` could then return `EIO`. It now asks the other servers. One limit stays: if two
  of three have lost the same row, the data is still removed.
- **One request without a client session is now refused** ([K547](../status/k/K547.md), by reading). This is the smaller part of
  that row. The larger part, a server applying a write from a client that holds no right to the file, stays until a later release; it needs
  a damaged server first, and no call fails when it happens.

### Calls that failed or stopped

- **A server whose metadata store failed kept leading** ([K545](../status/k/K545.md), mount test). `write()`, `fsync()`,
  `open(O_CREAT)` and `unlink()` returned `EIO` after 30 s, `read()` after 30 to 60 s, until that server was stopped. It now
  gives up the lead and `efs-mgmt raft-status` says why. One limit, by design and not run: if all three servers hold the same broken record,
  the whole cluster stops.
- **A server that restarted while another was at its connection limit could not connect to it** ([K395](../status/k/K395.md),
  mount test). `open()` could return `EIO` after about 17 s and `fsync()` could take up to 29 s.
  With the member allowance ([K395](../status/k/K395.md), not FIXED) a member at its limit still takes other members'
  connections; the allowance protects members from client load, not from a hostile client, because a declaration is not
  authenticated.
- **A program that rewrote one part of a file without a pause** could leave the mount unable to store it ([K531](../status/k/K531.md),
  mount test with a lowered limit): `close()` returned `EIO` after 30 s. At the real limit the failure did not appear on the test
  set-up. One rarer way to the same `EIO` stays; the bytes are kept and a later `fsync()` stores them.
- **`truncate()` and `open()` with `O_TRUNC` failed after 8 s with `EIO`** although the servers were
  alive ([K510](../status/k/K510.md), mount test). See "Also know": these calls can now take much longer. `fsync()` can still
  fail after 30 s.

### A damaged server store

- **Two overlapping files in a server's metadata store** ([K549](../status/k/K549.md), small test) were merged without a word:
  no call failed, and newer values were lost. The server now stops serving metadata instead.
- **`efsd --rebuild-kv STORAGE`** ([K548](../status/k/K548.md), small test) replaces a damaged server's metadata from the other
  two. Run it with that server stopped; both other servers must be up and sound, or it refuses and changes nothing. The old store
  is kept as `kv.damaged` inside the server's metadata directory and the server never deletes it: **remove it by hand** when you
  no longer want it, and in any case before you rebuild that server again. Until then the drive holds both.
- **After a write error on the metadata drive** (for example a full drive), a restart on a working drive can be enough.
  `efsd --rebuild-kv STORAGE` is enough when both other servers are sound and caught up and the drive has room for both
  stores. If it stops half way, run it again; the server says so.
- The repair of 1.0.1 for unreadable blocks ([K543](../status/k/K543.md), small test) is extended: a damaged record can no
  longer make a merge drop entries silently, which would let removed files appear again.

## Faster

Speed repairs in this release. **A figure is given only where a measured series exists.**

- Reading ([K401](../status/k/K401.md), [K265](../status/k/K265.md)). Compared with **1.0.1**, on `dcea855047`: the mount on
  one host, three servers on three other hosts, a 16 GiB file, medians of 3 rounds.
  - One reader that reads every 12th 128 KiB piece: 1.89 times the rate of 1.0.1 over TCP (0.33 to 0.60 GiB/s), 1.61 times
    over RDMA (0.43 to 0.70 GiB/s).
  - Eight sequential readers with 1 MiB `read()` calls: no change (1.012 of 1.0.1 over TCP, 0.994 over RDMA).
  - Other read patterns were not measured on this code. A random 4 KiB `read()` still fetches the whole 128 KiB chunk
    ([K624](../status/k/K624.md)).
  Source: [rate step page](../status/2026-12/k401-rate-step-20261229.md), one run of `dcea855047`, whose `src/` and `include/` are those of
  the release commit.
- Small appends use less client CPU and are no faster ([K603](../status/k/K603.md)): the mount no longer prepares two whole
  128 KiB buffers before each `write()` with `O_APPEND` reserves its place.
- Large directories list sooner ([K602](../status/k/K602.md)): the first name is returned after the first request to a
  server, not after the whole directory has been fetched, and a partly read directory holds less memory in the mount.
  Reading to the end takes about as long as before.
  Source: [listing page](../status/2026-12/listing-large-directories-20261228.md).

## Small files and names

Against 1.0.1 at `940b8f4070da`, three servers and two mounts on one host: no slowdown above 3 % found in the judged cells; unlink and small files over TCP judged at
10 %, because the same build against itself differs by up to 5 %. 12 of 12 judged cells (9 TCP, 3 RDMA)
([guard page](../status/2026-12/guard-102-vs-101-20261228.md)).

- `truncate()` of a 1 MiB file to half and back, over TCP, took 0.93 of 1.0.1's time (median of ten pairs, same page).

## Writes: fewer copies, the same speed

- Over RDMA ([K594](../status/k/K594.md), on the mount; [K598](../status/k/K598.md), on the servers): fewer copies in memory; no
  measurable difference in write speed in our test.
- Over TCP ([K595](../status/k/K595.md)): one server with a full socket no longer delays the sends to the others; no
  measurable difference in write speed in our test, which had no such server.
  Source: the measurement at commit `128a40df6a12`, which is not part of this release's files: 16 processes, three servers on the
  real network, six rounds, `f6cfa91a19` plus each change, not the release build. Where the copies were:
  [copies page](../status/2026-12/k594-rdma-send-copies.md).

## Also know

- **`truncate()` can now take 30 s and more** while the servers answer: it gives up after 30 s without progress.
- **A refused `truncate()` or `open()` with `O_TRUNC` returns `EIO`**, where 1.0.1 could return `EBUSY`. After such an `EIO` the
  file can still be cut, also some seconds later ([K121](../status/k/K121.md), above); an unchanged size just after the
  error does not show that it will stay.
- With the change of [K598](../status/k/K598.md), 7,692 instead of 8,171 fragment PUTs of 64 KiB over RDMA fit into a server's
  512 MiB assembly budget.
- With the change of [K595](../status/k/K595.md): 1.0.1 waited up to 100 ms for each full TCP server, one after the other. In
  one case, when a full server becomes writable while another stays full, a `write()` can now return up to 200 ms later than
  in 1.0.1. The send step never passes 300 ms.
- With the change of [K602](../status/k/K602.md), a directory listing that has started can fail part way, with `EIO` after
  30 s, if two of three servers are away; 1.0.1 gave the rest from the mount's memory. If another mount removes the directory
  meanwhile, the listing ends early with no error, as on a local Linux file system.
  With two of three servers away, a `creat()` in a directory another program is listing can take up to about a minute before
  it returns `EIO`, as in 1.0.1 (59.0 s against 30.0 s in the neighbouring directory); `mkdir()`, `unlink()` and `rename()`
  were not measured.
- Merging metadata files costs about 6 % more and scanning them about 8 to 11 % more (measured with 4 million entries).

## Known problems

The limits of [1.0.1](alpha-1.0.1.md#known-limits) stay unless listed above as fixed.

- [K652](../status/k/K652.md) (by reading; also in 1.0.1; planned for a later release): a `rename()`, `link()` or `unlink()` that was
  done can return `ENOENT` if another process removed the parent directory before the mount sent the request again, or
  `EBUSY` if the answering server stays busy until the call gives up.

- [K653](../status/k/K653.md) (also in 1.0.1): server log lines only: the leader can log "answers again" for a server that is
  not running, or "is silent" for a server that answered, just after it took a full copy. No call is affected.
- [K461](../status/k/K461.md): a server that is catching up from a full copy of the metadata (after a rebuild, or after it
  fell far behind) can stay behind for as long as programs keep writing. No call fails; during that time the metadata is on
  two of the three servers. To let it catch up, pause writes until it has. It was seen once, in one of three mounted runs
  of that test on this release's code. 1.0.1 has the same code; it was not tested for this, but a small test of that code fails
  the same way on 1.0.1.
- [K388](../status/k/K388.md) (a stated limit since 1.0): a `write()` or `writev()` that the kernel sends as more than one
  request is not atomic against another mount's `write()` with `O_APPEND` or `write()` past the end: bytes can be lost or
  records torn, and every call returns success.
- [K386](../status/k/K386.md), [K122](../status/k/K122.md) (as in 1.0.1): with eight writers on one 128 KiB part, one
  `write()`, `fsync()` or `close()` took 10.9 to 13.4 s on a development build; after 30 s without its turn a `write()` can
  return `EIO` ([1.0.1 notes](alpha-1.0.1.md#known-limits)). The release run's same-chunk cell passed over RDMA; its longest
  call took 0.62 s ([run page](../status/2026-12/gate102-run-20261229.md), part 7k122).
- [K627](../status/k/K627.md) (also in 1.0.1): each 4 KiB `write()` with `O_APPEND` takes about 14 to 17 ms.
- [K633](../status/k/K633.md): creating files in one directory gets slower as it grows: 159 files/s for 10,000 entries, 119
  files/s for 100,000, on 1.0.1, one run each on shared hosts ([measurements of Dec 28](../status/2026-12/astra-measurements-20261228.md)).
- At its first start every server checks its drives before it confirms data. With three servers on one host, stopped by a
  kill, and 17,408 fragment files each, they were verified 6.6 to 7.2 s after their start with builds `6981ab7` and `7bb34f5`, not the release build
  ([take-over page](../status/2026-12/102-take-over-101-20261226.md)). A cold drive and larger stores were not measured.

**Repairs planned for a later release:**

- **Wrong reads while a server takes over metadata from another** ([K631](../status/k/K631.md), by reading and small tests;
  not seen on a mount; also in 1.0.1). After `efs-mgmt raft-resync`, during recovery, or after a take-over that failed or was
  cut off, `read()` can return zeros or earlier bytes for confirmed data, and `stat()` or a listing an earlier state. While a
  server only catches up, a call running beside another change can see a size in between, or miss a file that is being
  renamed.
- A growing `fallocate()` can fail after 8 s, with `EIO` or `EBUSY`, although the servers are alive
  ([K510](../status/k/K510.md)). 1.0.2 repairs `truncate()` and `open()` with `O_TRUNC`, not this call.
- [K625](../status/k/K625.md): on a full store an append can be refused at `close()` with `ENOSPC` and its bytes appear later; meanwhile another
  mount can see the new size and read zeros there.
- [K626](../status/k/K626.md): `open()` on one mount while another mount removes the file can succeed, and then `pwrite()`, `pread()` and `fstat()`
  fail with `ENOENT`: the file's content is gone. It happens with files moved to another directory with `rename()`.
- [K629](../status/k/K629.md): `efs-mgmt raft-mkfs` sent while a new cluster is still forming can answer "cluster not formed", although the cluster
  has formed and works. Run it again.
- [K522](../status/k/K522.md): after `rewinddir()`, names removed since are still listed.
- [K535](../status/k/K535.md): of two mounts started at once on one mount point, the refused one can unmount the other.
- [K536](../status/k/K536.md): with a server that keeps refusing, `write()` or `fsync()` can take up to 103 s.
- [K541](../status/k/K541.md): `fsync()` can return `EIO` well before 30 s without progress.
- [K578](../status/k/K578.md): `efs-bench` can end with an I/O error on a healthy cluster with more than 256 MiB unsaved.
- [K579](../status/k/K579.md): a starting server has an unguarded read; no effect seen.
- [K580](../status/k/K580.md): after a server was refused memory, the servers' metadata can differ (the effect on `read()` was
  repaired in 1.0.1).
- [K583](../status/k/K583.md): with two servers behind, `stat()` and `open()` can return `EIO` after about 30 s.
- [K585](../status/k/K585.md): on five servers with two just stopped, `write()` can return `EIO` after about 1 s.
- [K587](../status/k/K587.md): `fsync()` or `close()` of a new file can return `EIO`, the file empty, when another mount looks it up as it is made.
- [K588](../status/k/K588.md): over RDMA an idle connection can stall until a call returns `EIO` or `EBUSY`.
- [K589](../status/k/K589.md): during a server restart `fsync()` can return `EIO` after 0.1 s; other calls can return `EIO` though done.
- [K590](../status/k/K590.md): `unlink()` or `rename()` can return `EIO` although it was done.
- [K591](../status/k/K591.md): a name can stay `EBUSY`.
- [K567](../status/k/K567.md): after a power loss a server can refuse to start (as in the 1.0.1 notes).
- [K550](../status/k/K550.md): with one server's connection queue full, a call waits 30 s; what it then returns was not observed.
- [K593](../status/k/K593.md): a server does not keep its own drive from filling; what calls then return is not measured.
- [K584](../status/k/K584.md): the main case was repaired in 1.0.1. What remains: a server that cannot open or check one of its
  logs at start may not say why, or may take it for a new one.
- [K601](../status/k/K601.md): a power cut of two servers can lose a confirmed change.
- [K614](../status/k/K614.md): a second `SIGTERM` or `SIGHUP` to a mount that is stopping can leave other mounts with `EIO` until
  you fence its session.

**Starting a server** (also in 1.0.1; [K630](../status/k/K630.md)):

- Start a server from a shell that stays open, or over `ssh` without `-t`. If `server.sh` is the only command of a terminal
  (`screen -dm`, `ssh -t`), start it as `setsid -w ./scripts/server.sh ...`, or `efsd` ends with the terminal.
  Source: [upgrade page](../status/2026-12/k549-upgrade-20261228.md), `server.sh` and the end of its terminal; `script -qec` stood for
  `screen -dm` and `ssh -t`, which were not typed.

**Later:**

- [K563](../status/k/K563.md) (planned for a later release): after a power loss a server can lack its latest metadata changes and
  not notice at its start (the rarer case in the [1.0.1 notes](alpha-1.0.1.md#known-limits)).
- [K576](../status/k/K576.md) (planned for a later release): a server with a full or failed metadata drive is sent the metadata
  again and again.
- [K329](../status/k/K329.md): on a loaded host, `stat()` of a file another mount holds open can return `EIO` or `EBUSY`.
- [K569](../status/k/K569.md): `truncate()` can lose to a steady writer on another mount for as long as that writer runs.
- [K365](../status/k/K365.md) (1.1): `write()` in 64 or 100 KiB pieces runs at about a third of the rate of 128 KiB pieces.
- [K624](../status/k/K624.md): a 4 KiB random `read()` fetches the whole 128 KiB chunk.
- [K632](../status/k/K632.md) (1.1; also in 1.0.1): with many readers and writers on one mount a `write()` can wait seconds for write memory; up to
  6.8 s was seen on a 1.0.2 build (64 readers beside 32 writers, TCP). The final build was not measured.
  Source: [pool pair page](../status/2026-12/k387-pool-pair-20261228.md) ([K387](../status/k/K387.md)).
- [K106](../status/k/K106.md) (1.2, as in 1.0.1): a blocking `flock()` that gets a signal while another client holds the lock
  does not return `EINTR`: it keeps waiting and returned `EAGAIN` after 245 to 269 s. `fcntl(F_SETLKW)` returned `EINTR`, at
  once, or after 18 s with one server frozen (one run each, on `778327aa985f`;
  [member faults page](../status/2026-12/member-faults-102-20261228.md)). On `940b8f4070da` the test of this case
  (`test_k106_flock_guards` 3) failed the same way, over TCP and RDMA.

## What was tested

The release run of December 29 ran on `940b8f4070da`; `src/` and `include/` of the release commit `7c714eee8060` are identical
to it, and the commits between differ in three test files. Every result, with its host, transport and log, is in the
[run page](../status/2026-12/gate102-run-20261229.md).

Passed, on their own pages or in the run page's last table:

- `tests/test_k548_mounted.py`, arms `plain`, `down` and `resync`, on `7c714eee80`, one run
  ([page](../status/2026-12/k548-one-run-20261229.md));
- on three hosts, 18 of 18 cells over TCP and RDMA ([page](../status/2026-12/wire-102-three-hosts-20261228.md));
- the upgrade from 1.0.1, four cases, over TCP and RDMA ([upgrade page](../status/2026-12/k549-upgrade-20261228.md));
- the comparison with 1.0.1 above;
- the step for [K508](../status/k/K508.md) on a virtual machine, on `7c714eee80`, on its third start: of 40 tries 6 reached
  the state (3 of 30 with the stopped member, 3 of 10 with the space freed), with no wrong bytes. The first two starts
  tested nothing because the virtual machine's disk was too full;
- the other parts of the run, except those listed next.

Not passed, or not as planned:

- the member fault checks ([page](../status/2026-12/member-faults-102-20261228.md)): the gates passed over TCP and RDMA; the `flock()` case above
  failed; `test_k109_stalled_member_unmount` did not run over RDMA; `fragment-integrity`, `k13-tickets` and `d5-expiry` did
  not run over RDMA in that check (TCP only, or a harness that forces TCP), as in 1.0.1;
- the POSIX suite run over RDMA: one red line, the card line of the `a13-node-addition` gate (its mount log showed
  `mlx5_0`), ruled as in 1.0.1; the gate passed by itself on `dcea855047` over `mlx5_2`
  ([run page](../status/2026-12/gate102-run-20261229.md), part 5);
- the unit and mounted tests on the first host: two red lines, a fault of one test (repaired, passed) and `test_k211_turn_content.py`
  ([K388](../status/k/K388.md), expected);
- the same on the second host: red. The lines include the `resync` case of `test_k548_mounted.py`
  ([K461](../status/k/K461.md)) and its `down` case, where the test waited for a log line that one install path does not print;
- catching up after four snapshots: the first run took 7,919 s, over its time bar; a second run on another drive took 6,084 s and passed;
- the check that a restarted server is not called silent ([K475](../status/k/K475.md)): failed by a fault of the test, then passed 12 of 12 on `5ebf5b6b30`;
- a test of [K501](../status/k/K501.md) did not reach its state in 10 tries (no wrong bytes), and one thread sanitizer case did not run;
- the forced mounted test of [K461](../status/k/K461.md) did not reach its state;
- two parts have no result line because the test host's scratch space was full: one was written from the kept output, one judged from its log;
- the listing test at 100,000 names did not finish in its 30 minutes; with 10,000 names it passed.

Not tested: power loss, host failure, a rolling upgrade (not supported), two damaged servers on separate hosts.
