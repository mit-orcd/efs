# Alpha 1.0.3 — install, configure and operate

This guide covers installing and operating EFS: a Linux filesystem with 2+1
erasure coding on 3 to 16 storage servers. For a first local demo, use the
[quick start](quickstart.md).

**Alpha 1.0.3** is the current release; this guide covers 1.0 with the releases 1.0.1, 1.0.2 and 1.0.3. Use disposable
data on a trusted network and read the limitations of [1.0](../release-notes/alpha-1.0.md),
[1.0.1](../release-notes/alpha-1.0.1.md), [1.0.2](../release-notes/alpha-1.0.2.md) and [1.0.3](../release-notes/alpha-1.0.3.md). The file keeps its 1.0 name.

[Supported surface](alpha-1.0-surface.md) · [POSIX subset](alpha-1.0-posix.md) ·
[Release notes of 1.0.3](../release-notes/alpha-1.0.3.md) ·
[1.0.2](../release-notes/alpha-1.0.2.md) ·
[1.0.1](../release-notes/alpha-1.0.1.md) ·
[1.0](../release-notes/alpha-1.0.md) ·
[Operations reference](../operations/operations.md) ·
[`.efs` commands](efs-commands.md)

## Supported topology

- **Nodes:** at least 3, at most 16 storage nodes (`EFS_MAX_NODES`). Alpha 1.0 was
  qualified at 3, 6 and 9 members ([D48](../status/decisions.md), [D60](../status/decisions.md) question 1;
  the 1.0.1 release suites ran with three, [D210](../status/decisions.md));
  a qualification run may place them on one host with private ports. A production
  cluster still wants one member per host: several daemons on one host are not
  independent failure domains.
- **Protection:** 2+1 only. Every chunk is two data fragments and one
  parity fragment on three distinct nodes; one node can be lost. Four or
  more nodes add capacity and spread work; they do **not** add protection
  against a second loss (no 2+2).
- **Data placement:** all nodes, including packed small files. Each stripe
  picks three of the N members.
- **Metadata:** two Raft groups, three voters each. At three nodes both groups
  are on nodes 1–3; from four nodes on, group 0 is on nodes 1–3 and group 2
  on nodes 2–4. Nodes 5 and up hold data only. The group count and this
  layout are fixed in alpha (D38).
- **One export** per cluster, mounted whole.

## Install

There is no package and no `make install`. Build on each host, or on a host
of the same machine class, because the build uses `-march=native`.

Requirements: Linux; a C compiler, `make`, `pkg-config`; the system
`fusermount3` and a usable `/dev/fuse`; the libibverbs
development library (needed even for TCP); Python 3.9 or newer (the
wrapper scripts and the `.efs` commands); Linux pidfd support.

```bash
git clone <efs repository> efs && cd efs
make            # efsd, efs-fuse, efs-mgmt, efs-bench and the tests
make test       # fast group; use make test-all before a merge/release gate
```

Contributor test gates and measurement requirements are in
[Testing](../how-it-works/testing.md).

The wrapper scripts run the binaries from the checkout (`./efsd`,
`./efs-fuse`); start them from any directory, they change to the checkout.
Servers and clients of a cluster must run the same build. A server with another
build identity is refused at connection. A mount's connection is checked for the
protocol number and the cluster identity, not the build, so a successful mount
does not show that it runs the same build: compare the version printed by
`./efs-fuse --version` and `./efsd --version`. Upgrades stop everything, replace all binaries and start again
([steps](../operations/operations.md#upgrade-steps)). A change of the store
format needs a fresh format; there is no migration. The one exception is
1.0.1 to 1.0.2: a 1.0.2 server takes over a 1.0.1 store, with no way back.
Follow [its steps](../release-notes/alpha-1.0.2.md#upgrading-from-101) before you start one. 1.0.3 uses the stores of 1.0.2
([its steps](../release-notes/alpha-1.0.3.md#upgrading-from-102)).

### The private libfuse (the default)

Every build, test and measurement uses one exact libfuse, **3.18.3** (the
version in `scripts/deps/libfuse.version`), a private build made once per host,
never the system fuse3. Run `scripts/deploy-libfuse.sh` once on the host; it
builds into `/data1/efs/libfuse/3.18.3` and does nothing when that is there.
`make` finds it by itself. `./efs-fuse --version` prints, on its second line, the
libfuse it loaded; the test gate and `scripts/candidate_run.py` record it and
refuse any other. The build needs git, internet access to github.com, and no
root (run on Rocky Linux 10; RHEL 9 with its Python 3.9 not yet). Where it is,
how to check it and how to change the version:
[the one libfuse](../how-it-works/libfuse.md).

```bash
scripts/deploy-libfuse.sh   # once per host: libfuse into /data1/efs/libfuse/3.18.3
make                        # then everything, against it
```

The source is tag `fuse-3.18.3` of github.com/libfuse/libfuse. Another release
(3.18.0 or newer) is built and used only when it is named on both commands,
`make libfuse LIBFUSE_VERSION=3.X.Y LIBFUSE_PREFIX=<dir>` and `make LIBFUSE_VERSION=3.X.Y EFS_FUSE_PREFIX=<dir>`; the gate
and `candidate_run.py` still refuse it. A second `make libfuse` does nothing
while the installed one is that version; to put the pinned version over another
install, add `LIBFUSE_FORCE=1`, which replaces only a prefix that
`make libfuse` itself installed. If Meson or Ninja
is missing, it installs both with pip into a private Python environment under
`deps/`. A host without internet uses a copied release tarball instead:
`LIBFUSE_TARBALL=/path/fuse-3.18.3.tar.gz scripts/deploy-libfuse.sh` (only a version
whose sha256 the script pins; 3.18.3 is);
that route still needs Meson and Ninja on the host, or
network access for pip. `efs-fuse` records the prefix path as its library
search path (rpath), so the prefix must exist at the same path on every host
where that binary runs; `ldd ./efs-fuse` shows which library it loads: the
private 3.18.3 build is `libfuse3.so.4`, the system 3.16.2 is
`libfuse3.so.3`. The private build has no `fusermount3`: the system one still
performs the mount and keeps its own version, so fixes to the setuid helper in
newer libfuse releases do not reach a host this way. `make` uses
the fixed directory by itself, also on a host whose system libfuse is newer or has
the io_uring transport; `EFS_FUSE_PREFIX=<dir>` takes another prefix, whose
`fuse3.pc` must name exactly the pinned version. An empty `EFS_FUSE_PREFIX=` is
refused. The private build has the
io_uring transport of libfuse 3.18 only if both the liburing and the libnuma
development files are on the host when `make libfuse` runs (Debian and Ubuntu:
`liburing-dev` and `libnuma-dev`; RHEL and Rocky: `liburing-devel` and
`numactl-devel`); on one test host they were not, so it was built without. Its last
lines say which. `./efs-fuse --version` then prints `io_uring=no`, and
`efs-fuse` refuses `-o io_uring` with that library (exit 1, naming the missing
packages). A libfuse that `make libfuse` did not install shows `io_uring=unknown`:
the option is then accepted and does not show that the library has the transport.

## Configuration

Configuration is the command line. There is no configuration file, node id,
member count or cluster file.

| Input | How | Default |
| --- | --- | --- |
| Node endpoint | `ADDR:PORT` (first node) or derived for a joiner; `--listen ADDR:PORT` overrides | The joiner's interface toward the cluster, the cluster's port |
| Storage roots | `STORAGE`: one to 24 directories, comma-separated | — |
| Quota | `--quota SIZE` (`K`, `M`, `G`, `T`) | Automatic safe quota: 20 % (at least 1 GiB) of each filesystem kept free, 7/8 of the rest for fragments |
| Metadata root | `--meta-storage PATH` | The first storage root |
| Fragment I/O | always `O_DIRECT`; a root that cannot do it is refused | — |
| Transport | `EFS_TRANSPORT=auto\|tcp\|rdma`, `EFS_RDMA_DEV`, `EFS_RDMA_GID_INDEX` on servers and clients | `auto` |
| Discovery | `--discovery-port N` (0 off), `--discover-on IFACE` | UDP 17430 on every interface |
| `.efs` commands | the cluster commands-policy, `efs-mgmt commands-policy` | On |
| Expiry | the cluster expiry policy, `efs-mgmt expiry-policy NODE:PORT cluster` | Off |

The endpoint must be a real local IPv4 address (not `0.0.0.0`); peers
connect back to it. Startup refuses a quota above the safe maximum and a
storage root without the headroom (`Storage quota: cannot establish safe
headroom; refusing startup`), for example a small tmpfs.

## Transport and direct I/O

- **TCP or RDMA.** `auto` uses RDMA when an active verbs device is present,
  otherwise TCP, and logs which (`transport auto: ...`); `rdma` refuses to
  start without a usable device and never falls back. Native InfiniBand needs an
  active port; RoCE needs an active Ethernet verbs device and a nonzero GID
  (`EFS_RDMA_GID_INDEX` pins one). Set the same transport variables on every
  daemon and client. Task K records a scoped cross-host RDMA client run
  (a client on one host, four daemons on another); Task M records single-host
  native RDMA. Full RDMA qualification with 3/4/>4 independent storage
  hosts remains NOTRUN; see the source-specific results in the
  [POSIX page](alpha-1.0-posix.md).
- **Direct fragment I/O.** efsd reads and writes fragments only with
  `O_DIRECT` (D42), independent of the transport and of the client, which
  always bypasses the kernel page cache. `O_DIRECT` alone does not make a
  write durable; the explicit barriers remain (W71 power loss deferred).

## A store's drive is for EFS alone

Give each store a file system that nothing else writes to. A member makes data durable with `syncfs()`, which also
writes back what other programs have in that file system: with one busy buffered writer on each member's drive, new
files fell from 1,477 to 21 per second and one `fsync()` in a hundred took 36 s or more. No call failed
([K571](../status/k/K571.md)).

## Striped XFS stores

Recommendation with a known issue ([K350](../status/k/K350.md)), not a requirement.
For a store on XFS over a striped volume (RAID or striped LVM), mount it without
stripe alignment: `mkfs.xfs -d noalign`, or the `noalign` mount option. `noalign`
takes effect at mount, not at remount, so unmount and mount again.

What is shown:

- With alignment on, a 68 KiB fragment file starts on a stripe-unit boundary and
  leaves a gap. On a test image with a 32 KiB stripe unit (kernel 6.19), 16,000
  such files sat 96 KiB apart and left 15,951 free gaps of 28 KiB; with `noalign`
  the same files were packed and the group held 17 free extents.
- On one host (RHEL 9, kernel 5.14, an aged store) creating and first writing a new
  fragment file cost about 6 ms of kernel CPU.

Not shown: that every striped store slows down (other striped hosts are fast, and
the slowdown did not reproduce on kernel 6.19), or that `noalign` cures a store that
has already aged.

`efsd` logs a warning at startup for each root on a striped XFS mount, and
`efs-mgmt status` marks that root's line `striped store`. It never refuses to start.

## Operator workflows

The examples use three hosts `10.0.0.11`–`10.0.0.13`, port 17432 and one
root `/data/efs` per host. `scripts/server.sh` and `scripts/client.sh` wrap
the binaries with logs, PID files and orderly-stop checks; the bare binary
commands are given too.

### Format and start a new cluster

After unmounting a client, wait for efs-fuse to exit and check its status: status 1 with `UNMOUNT DATA LOSS` in its log means bytes whose `fsync()` or `close()` had already failed were dropped ([L41](../release-notes/alpha-1.0.md)). Do not power off or re-format before it has exited.

Before re-formatting a cluster's stores, unmount every client of the old cluster. A client left mounted across a re-format can read another file's data through a descriptor it held open ([K398](../status/k/K398.md), until fixed).

A new cluster is created once, on the first node's empty store, with
`server.sh init` (`efsd --init-cluster ADDR:PORT STORAGE`). A plain start on a
store that was never initialized or joined ends with an error: an empty or
unmounted drive never becomes a new cluster. Formatting is automatic: once the first node and two
joiners are present, the cluster forms and starts serving. The first node is id 1;
the cluster allocates the joiners' ids, not the operator.

```bash
# host 10.0.0.11, once: create the cluster
./scripts/server.sh init 10.0.0.11:17432 /data/efs
# host 10.0.0.11: start the first node
./scripts/server.sh 10.0.0.11:17432 /data/efs
# hosts 10.0.0.12 and 10.0.0.13: join through the first node
./scripts/server.sh 10.0.0.12:17432 /data/efs 10.0.0.11:17432
./scripts/server.sh 10.0.0.13:17432 /data/efs 10.0.0.11:17432
```

The same with the binaries: `efsd --init-cluster 10.0.0.11:17432 /data/efs`
once, `efsd 10.0.0.11:17432 /data/efs`,
then `efsd --join 10.0.0.11:17432 /data/efs` on each joiner. A
quota goes after the roots in the wrapper (`/data/efs:2T`) or as
`--quota 2T`. With the word `join` instead of a seed address
(`efsd --join /data/efs`), the joiner finds the cluster by UDP broadcast on
its local subnet; with several clusters on the subnet, name a seed. When
nobody answers, the joiner says so in its log and waits; it never creates a
cluster.

Joiners may be started together: a joiner waits (`join waits:` in its log) for
a member that is listed and not serving yet. If one of many started together
never comes up, the later ones wait for it too; stop one and repeat its command
with `--join-with-member-down` to join without it.

Until the third member is there, the daemons serve no client metadata and
log what they wait for; formation logs `raft-host: formed: 3 members, …`.
`efs-mgmt mkfs 10.0.0.11:17432` is optional: before automatic formation it
asks the first node to form at once; afterwards it changes nothing. If it
answers `NOT_PRIMARY` right after the members join, repeat it.

### Status

```bash
./efs-mgmt status 10.0.0.11:17432
./efs-mgmt raft-status 10.0.0.11:17432
```

`status` prints, in this order:

- `Cluster nodes (N):` every member with reachability (`up`/`DOWN`), used
  bytes, quota and roots;
- `Usable (2+1 logical):` the usable capacity with every member up, or
  `degraded (2/3 nodes up)` while one is down;
- `Cluster state:`, the first that applies: `UNAVAILABLE` (fewer than two up),
  `DEGRADED` (a node down, a voter listed below, or degraded chunks or segments
  not yet rebuilt), `UNKNOWN` (a metadata group's voters cannot be judged now),
  `FULL` (two or more nodes full) or `OK`, with the up and down counts; when
  two or more nodes are full and a state above `FULL` applies, the line ends
  `, FULL`, which still means writes get `ENOSPC`;
- per voter that answers this probe, as its group's leader sees it:

  | Line | Meaning | State |
  |---|---|---|
  | `Silent member: node N, ...` | no answer to the leader for 2 s or more | `DEGRADED` |
  | `Not storing: node N, ...` | answers, lacks entries, has not advanced for 2 s or more (a drive whose `fsync()` does not return) | `DEGRADED` |
  | `Behind: node N group G: needs an image (match=M, log starts at F)` | the leader's log no longer holds what it lacks | `DEGRADED` |
  | `Receiving an image: node N, ...` | the image is being sent | `DEGRADED` |
  | `Image sent, being imported: node N, ...` | it has the piece and is importing, however long that takes (also while it finishes an earlier image) | `DEGRADED` |
  | `Receiving an image, stalled: node N, ...` | no piece acknowledged for 2 s or more | `DEGRADED` |
  | `Importing an image, stalled: node N, ...` | it answers, but its import has not progressed for 2 s or more | `DEGRADED` |
  | `Not yet known: node N, ...` | a leader younger than 2 s has not heard from it | `UNKNOWN` |
  | `Group G: its voters cannot be judged, ...` | no single member leads the highest term | `UNKNOWN` |

  Ordinary lag prints nothing, and an idle cluster never shows `Not storing`.
  A node that answers nobody is listed as `DOWN` only. The leader also logs
  `raft-host: group G: voter node N is silent` or `stores nothing`, and
  `answers again` or `stores again`, once per change;
- `Degraded chunks:` and `Degraded segments:` stripes and packed segments
  acknowledged with two of three fragments, per metadata group, with
  `rebuilt=`, `retired=`, `unrecoverable=` and audit counters;
- `Protection:` `full`, `DEGRADED: N chunks and M packed segments on two of
  three fragments, no fault tolerance until rebuilt`, or `LOST: U packed
  segments lost two or more fragments` (their files read `EIO`), or
  `unknown`. While any node is down, or a voter is silent, not storing,
  behind, receiving or importing, it is `DEGRADED`, names the node, and says that its
  copies are not checked and that one more failure may lose access, followed
  by the counted marks. `full` only when every node is up, answering and
  storing and both counts are 0; each group's leader counts its marks at the
  call, after a ReadIndex;
- `Abandoned uploads:` the collection counters of uploads whose client died;
- `Versions:` the build identity of every member (`3/3 identical`, or
  `MISMATCH` with one line per node);
- `Metadata leader placement (self-reported):` which node leads which group
  and how many distinct nodes hold leaders (elections place them; D42);
- `Node ADDR:PORT state: active` for the node asked.

`status` exits 1 with a member `DOWN`, a voter silent, not storing, behind,
receiving or importing an image, or a group whose voters cannot be judged, so a
script can use its exit status: 1 also means "a member is up but not answering
or not storing". `Not yet known` alone exits 0, with state `UNKNOWN`: it is
normal for a moment after a start or an election. A script that needs a healthy
cluster waits for `Cluster state: OK`, not for exit 0. `raft-status` shows each
metadata group's term, commit and applied index, voters and follower bound.
`efs-mgmt version`, `io-stats`, `gc-status` and `sync-status` (the
durability window of each root, and the state of a verified recovery) are
further read-only views. `efs-mgmt settings NODE:PORT` lists the node's
effective settings (value, default, provenance, kind; the two cluster
policies, the transport and the build); `efs-mgmt settings --mount MOUNTPOINT`
does the same for a client on the host that mounted it
([S4](alpha-1.0-surface.md#s4--effective-settings)); `pack-compact NODE:PORT 0` prints the packer and
segment summary without compacting.

### Mount and unmount a client

```bash
./scripts/client.sh 10.0.0.11:17432 /mnt/efs            # or: efs-fuse 10.0.0.11:17432 /mnt/efs
./scripts/client.sh stop /mnt/efs
```

One address is enough; the client discovers the members and follows later
membership changes without a remount. `client.sh` returns once the mount
serves (`stat` works) and prints where it logs
(`efs-fuse-<mountname>.log` next to the mount point). The `.efs` command
directory is there whenever the cluster commands-policy allows it (mask 3,
the default; `efs-mgmt commands-policy NODE:PORT get`); there is no mount
option or environment variable for it, and a policy change applies to
mounted clients at once.

`client.sh stop` refuses while a process still uses the mount
(`ERROR: /mnt/efs is in use by: dd(PID); stop refused`), then drains
pending writes; if they cannot be resolved within 60 s it keeps the mount
and says so. Resolve the cause and keep the servers up. After the unmount
the client flushes, settles and revokes its mount session; `client.sh stop`
follows the client's stop record (`/tmp/efs-control-<hash>.stop`, phases
`flushing`, `draining`, `settling`, `revoking`, then `done` or `failed`)
and waits while a phase or step changes at least every 30 s, 600 s in all.
A clean stop prints `Unmounting`, `Retiring drained efs-fuse PID N`,
`Client stop finished for /mnt/efs` and `Unmounted /mnt/efs`, and exits 0;
with 400 directories and files touched it took under 2 s on one host. A
stall, or a failed flush, settle or revoke, is reported with its reason
(`client stop stalled … no progress for 30 s in phase revoking`, or the
record's `failed` reason) and the client is not killed. K42 retries only
server-certified no-op cleanup waits within 20 s per shard, retaining the
same session identity; an uncertified or exhausted wait remains a failure
with `shard=N reason=...`. This does not bypass the storage fence
below. A failed revoke is resumed by `efs-mgmt raft-session fence`. `client.sh stop --force-discard
/mnt/efs` (or `efs-fuse --stop /mnt/efs --force-discard`) detaches and
**loses** the unresolved writes; use it only when that loss is accepted.
`efs-fuse --stop` finds the mount through a control socket under `$TMPDIR`, so run it with the same `TMPDIR` the mount was started with; otherwise it returns 3 ('stop control refused or unavailable') without reaching the mount.
Signals and a plain `umount` bypass the drain.

**`efs-fuse` does not end by itself while its file system is mounted**, except by crashing (an `abort()` on a broken
internal invariant, or a fatal signal). A fenced mount session and a mount whose cluster was replaced stay mounted and
answer `EIO`. After a crash or `SIGKILL` the mount point is dead: by Linux FUSE behaviour, not tested here, calls on it
and on open files fail `ENOTCONN` (a call in flight at that moment, `ECONNABORTED`) until `fusermount3 -u`, and writes
not yet published are lost. On `SIGTERM`, `SIGINT`, `SIGHUP` or a failed `/dev/fuse` loop the mount point is detached
lazily before the last drain, so it disappears while the process may still report `UNMOUNT DATA LOSS`: take
`fusermount3 -u` returning 0 with `efs-fuse` still running, then its exit code, as the sign of a clean unmount.

**With a member down or stalled, a clean stop still finishes (K54, K109).**
The session revoke seals the revoked epoch on a strict majority of the
configured storage members (2 of 3, 3 of 4 or 5); it does not need every
member. A member that cannot be reached, or that answers that it did not
seal (its apply is stalled, its disk fails), counts as not sealed and does
not fail the stop while a majority sealed. The stop does not wait for a
slow remote member once a majority sealed; it does wait for the member on
the node that runs the fence (asked inline), and for every remote member too
when that node cannot start a thread to ask them in parallel.
The epoch is committed in the session shard log, so a returning member
refuses the revoked epoch before it could seal: every storage admission on a
member first needs a fresh proof from the lane leader. One window remains
(K54): a live member that the leader cannot reach, with an upload that passed
its status check before the revoke began, can still store that fragment after
the revoke returned; the upload cannot be settled and stays an unsettled
ticket in the orphan ledger, whose collection of it stays blocked until that
member holds the sealed epoch. With fewer than a majority
sealed the stop fails closed at `phase=storage-fence`. The servers answer with
the code of the first member, in member order, that answered without sealing
(else BUSY `-13`: nobody answered). The client repeats the fence for 15 s only
on BUSY or NOT_PRIMARY (`-15`) and then reports the call its deadline cut
(`rc=-6`, seen with two members answering `-15`); any other code, such as IO or
NOT_FOUND, ends it at once and is reported as it is. The client logs `unmount not
clean: flush rc=0 settle rc=0 revoke rc=-6` (the code differs), `client.sh stop` exits 1, the
mount is gone and the mount session's leases and locks stay unrevoked until
enough members are back and `efs-mgmt raft-session fence` or the next session
cleanup retires them. A refusal (the session moved to another epoch) that
arrives before a majority sealed fails the stop.

### A dead client that held a file open for append (K129)

If a client is killed (`SIGKILL`, power-off) while it has a file open for
append, another client's append to that file fails with `EIO` after about
26 s. The failing client logs one line, `append-foreign-open ino=N ...
holder=<uuid> ...`. Nothing expires the dead session by itself in alpha 1.0
(the user decided on Nov 21: the operator fences it). The steps, in full in
the [failure route](../how-it-works/failure-routes.md#append-foreign-open):

1. Confirm that the owner is dead and that the session is that mount's
   ([how to prove it](../operations/operations.md#the-session-of-a-crashed-mount)); the line alone does not prove it. On the
   host that ran the mount, the dead-client test of the failure route passes (no `efs-fuse`
   process for that mount point, and `stat MOUNTPOINT` fails with `Transport
   endpoint is not connected`). A host you cannot reach is not proof.
2. Name the session from the cluster alone:
   `efs-mgmt raft-append-holders NODE:PORT INO` (read-only; any member's
   address works) prints one `holder uuid=... epoch=... shard=... rows=...`
   line per session with OPEN rows. Run it twice a few seconds apart: a live
   owner's `rows` fall to 0. `holder=none` in the client line means nobody
   holds the rows now: retry the write and fence nothing.
3. Fence: `efs-mgmt raft-session NODE:PORT fence UUID`. If it prints
   `session cleanup incomplete`, resume it with `cleanup-leases` and
   `cleanup-appends` as that message says, for the named shard and for every
   shard on its `session cleanup refused` and `session cleanup unfinished` lines.

With one member down the fence still completes (K163, K168): the command
keeps its 15 s deadline for BEGIN, the session reads and the final ACK, retries
BEGIN on `BUSY`, and a failed dial to a hinted member returns at once and the
call goes on to the next member by id. A member's NOT_PRIMARY hint names a
member it believes is up, or none (K168; a member dead for less than about
6 s can still be named). A fence that cannot finish still exits non-zero and
can be run again.

### `df`

`df /mnt/efs` reports logical 2+1 capacity from cached member figures:
each node's quota (or free capacity) through the 3-of-N placement bound,
about two thirds of the sum on equal nodes. It is not raw disk space. Space
freed by unlink and truncate returns after background cleanup, so `df`
lags. `efs-mgmt status` prints the same model (`Usable (2+1 logical)`) with
exact byte counts when all members answer. An unreachable member retains its
last known figures in `df`; node loss alone does not subtract its capacity.
Reachable members can still update usage. `df` is not an availability guarantee:
`status` reports `Usable (2+1 logical): degraded (2/3 nodes up)` for that
three-member example.

### Quotas

The quota is per node, across its roots. A full member triggers re-placement onto another
member with room. If no eligible placement remains, the application gets
`ENOSPC`, never a two-fragment acknowledgement because of quota refusal.
Degraded acknowledgement for an unavailable member is a separate case. `used` counts fragment payload, not
metadata, checksum tails or logs; compare with the physical `df` of each
root. To change a quota, restart the node with another `--quota`; that is the
supported way (`shrink-quota` is out of alpha: it is lost at restart).

### Add a node

Start a new host with a fresh store and `--join`:

```bash
./scripts/server.sh 10.0.0.14:17432 /data/efs 10.0.0.11:17432
```

The node is added online with the next id (`status` lists it as soon as
it joined; `Usable` and `df` grow). At the fourth member, metadata group 2
moves from nodes {1,2,3} to {2,3,4} by joint consensus (the first node logs
`membership revision 2: 4 members (was 3), g2 target voters 0xe`;
`raft-status` shows `joint=1` on group 2 while the change runs, and the
change needs a quorum of both the old and the new voters, so it waits while
one of nodes 1–4 is down); members five and up add storage only. New writes
use the new node at once; existing data stays where it is (no rebalancing).
Mounted clients learn the new member without a remount. Online removal is
not available in alpha. Loopback addition tests and the scoped four-member
orcd-mini RDMA run in [Task K](../status/2026-10/k44-retired-replica-routing-20261026.md)
pass. Task K has a cross-host client and management sweep, but all four
daemons share one host. Addition across distinct storage hosts, including
under client load, remains NOTRUN.

**Management after addition (K44/W167):** the first member retires its local
group-2 replica. `raft-status` can still show `retired=1` and frozen historical
indices there; these are not a failed current voter. Management requests now
route to live voters, and repeating `mkfs` through the seed or added member
keeps the formed cluster unchanged. Before the wave-18 fix, a seed `mkfs`
could return BUSY by waiting on its retired cursor; targeting a live member
was the workaround. It is historical, not required on this devel. Never wipe
or reformat an existing cluster to work around that response.

### Add storage

A node's storage roots are fixed when its store is created: give every
root in its first `STORAGE` list, and restart it with the same list in the
same order. A restart with a root added, missing or moved is refused
(`storage: ... a node's storage roots are fixed when its store is created`),
because packed segments are placed by position among the roots. To add
capacity, add a node (above). `efs-mgmt add-storage` was removed and is
refused (finding F11).

### Stop, restart and orderly shutdown

```bash
./scripts/client.sh stop /mnt/efs                 # every client first
./scripts/server.sh stop /data/efs                # on each host (or: stop 10.0.0.11:17432)
./scripts/server.sh 10.0.0.11:17432 /data/efs      # restart: the same command
```

Stop clients before servers, so pending writes can drain. A daemon stops on
`SIGTERM` within at most 55 s: it stops acknowledging new fragments (a
client writing through it resends them to another member, K34), drains
handlers, flushes fragment syncs, the reclaim journal and usage, and writes
`log/efsd.exit` with the outcome (`outcome=orderly rc=0`, the barriers
`put_sync`, `reclaim_journal`, `usage_flush` each `done`). `server.sh stop`
prints `efsd PID N stopped, orderly (rc 0; …)` and exits 0 only for an
orderly stop; 3 means a forced exit (stores preserved), 4 a failed
barrier or an unknown outcome and 1 a daemon that did not stop (it is kept). A stop during the node's own verified
recovery (below) ends with rc 4 (`put_sync failed`): the store is intact
and the next start verifies it again. When a start finds the previous
daemon still running it stops it first; if that stop is not orderly the
start is refused with the outcome (`did not stop orderly (rc 4); stores
preserved, nothing started; rerun to start on them`) and a rerun starts on
the preserved stores. On one host, `server.sh stop ADDR:PORT` also prints
`Stale daemon identity for PID N; process retained` for every other local
daemon connected to that port; those lines are about the peers it leaves
alone. Restart a node with the command it was started with (the first node
with its address, a joiner with `--join`; a joiner may also be restarted
without the seed, `efsd ADDR:PORT STORAGE`, because its membership is
persisted); the store keeps its cluster, node id and endpoint, and another
endpoint or another cluster's store is refused. A node that did not stop in
order (crash, `SIGKILL`, power loss) starts again at once and runs verified
recovery (K36, see failure behavior) before it proves fragments durable
again. A whole-cluster restart needs a quorum of each metadata group back
before clients are served.

### Expiry

Expiry removes files at a deadline fixed when they are created under a
folder with an enabled expiry policy (D33, D43). It is in every build and
has one control, the cluster expiry policy: versioned like the
commands-policy, stored in the cluster, off until an operator sets it, and
changed at runtime without a restart. No environment variable or flag turns
it on or off; efsd refuses a leftover `EFS_EXPIRY` and names the command.

```bash
efs-mgmt expiry-policy 10.0.0.11:17432 cluster get           # version=0 expiry=off ... folder_policies=0
efs-mgmt expiry-policy 10.0.0.11:17432 cluster set on 0      # version=1 expiry=on
efs-mgmt expiry-policy 10.0.0.11:17432 set ROOT_INO GENERATION EXPECTED_REV \
    --expire-after 24h --renewal-limit 7d --flags 3          # folder policy, uid 0
efs-mgmt expiry 10.0.0.11:17432 show /scratch/run1/out.dat   # deadline of a file
efs-mgmt expiry-status 10.0.0.11:17432                       # worker, backlog, removals
efs-mgmt expiry-policy 10.0.0.11:17432 cluster set off 1     # pause everywhere
```

- **Off** (the default): no file gets a deadline, no deadline acts, the
  worker only reads the policy, and the expiry commands are refused
  (`rc=-16`). A cluster that never turns expiry on stores no expiry rows.
- **On**: new regular files under a folder whose nearest policy is enabled
  get a fixed deadline (`--expire-after` from creation); `expiry renew`
  moves it within `--renewal-limit`; a file with a deadline cannot get a
  second hard link. Every node sees a change within about a second (one GC
  pass); the replicas of the policy group at once.
- **Create cost**: while no folder policy is enabled anywhere
  (`folder_policies=0` in `cluster get`), creates take the ordinary path
  even with expiry on. Once any folder policy is enabled, every
  regular-file create looks up its folders' policies in a cross-group
  transaction, about twice the time of an ordinary create on one disk.
  Disable a folder policy before removing its folder: the count only drops
  when a policy is disabled, and a removed folder's policy can no longer be
  changed.
- **A deadline acts only while it is covered**: the cluster policy on, and
  the folder policy it came from still enabled on a live folder. Turning
  either off keeps every file; turning it on again lets the overdue
  deadlines act. A renamed file keeps its deadline. Files created while the
  cluster policy was off never get one.
- Deletion waits for a healthy node clock (`expiry-clock`; an uncertain
  clock needs an operator reset) and for both metadata groups; the space is
  reclaimed like an unlink, after the last open descriptor closes.

### A metadata replica halts (W130/W165)

A refused stored-row encoding fences that replica's affected group: it stops
serving, applying and campaigning, and logs `apply halted, group not served`
with the group and entry. The apply cursor does not skip the entry. A
serve-path detection follows the same halt; requests route to healthy voters
instead of repeatedly reading the damaged local row. The healthy quorum is
still required. Save the logs, source/build identity and affected stores
before recovery; do not edit metadata or erase the store.

Inspect every member with `efs-mgmt raft-status NODE:PORT`, including the
voters, `retired=`, commit/applied indices and `resync=1`. On the affected
**non-retired follower** request a snapshot from its healthy leader:

```bash
./efs-mgmt raft-resync 10.0.0.13:17432 0  # affected member and group (0 or 2)
./efs-mgmt raft-status 10.0.0.13:17432
```

Exit 0 from `raft-resync` means **requested**, not healed. Wait for snapshot
installation, the `halt cleared, group served again` log, catch-up and exact
namespace/payload checks. A leader or retired replica refuses resync; do not
resync an unrelated group. A replica with resync pending cannot campaign
(K46). A snapshot the build cannot decode leaves the halt in place; no
migration or format fallback is attempted. The CLI's sentence about the
"next conflicting AppendEntries" is stale: the implemented resync explicitly
requests an image even when the logs agree.

## Failure behavior

**Required alpha behavior, not a blanket qualification claim:** ordinary I/O
must continue with a healthy quorum and enough fragments; healthy-cluster
writes must not fail with EIO. Merged K38–K47 fixes address specific failures.
Current defects and owed candidate gates are maintained in the
[K register](../status/alpha-1.0-2plus1-checklist.md#k-stage-1-known-defects-in-the-alpha-scope),
not as a second status list in this guide.
A later successful read or retry never changes an earlier failed operation
to PASS. See the [open defects](../release-notes/alpha-1.0.md#open-defects-and-known-errors).

| Event | What happens | What the user sees |
| --- | --- | --- |
| One node down | Reads reconstruct from the other two fragments; each metadata group keeps a quorum. On four or more nodes new writes place all three fragments on the available nodes; on three, writes go on with two fragments and are recorded as degraded. `fsync` and `fdatasync` commit only on the nodes holding the file's fragments (K35, D42): a stripe with two fragments proven durable succeeds after its degraded mark is durable. Small files are still packed: a segment written with two durable fragments carries a degraded mark (K37) | Reads, writes, `close`, `fsync` and `fdatasync` continue (run on the loopback cluster: 4 MiB written, `fsync` and `fdatasync` OK, every file read back exact). Stripes left on two fragments have no fault tolerance until rebuilt: the client logs `put_fragments ino=… degraded acknowledgement, fragment f for node N not acknowledged; published degraded for rebuild on return` for a write made while the node is down, or `fsync ino=… marked degraded for rebuild on return` for a write made before it went down; `status` exits 1 and shows the node `DOWN`, `Usable (2+1 logical): degraded`, `Cluster state: DEGRADED`, `Degraded chunks: N`, `Degraded segments: M` and `Protection: DEGRADED`. Requests to the lost node time out until the client marks it down: after four failures, or at once when the node accepts a new connection and leaves its hello unanswered for 5 s (a hung process). The mark lasts 30 s; while the node accepts connections and stays silent a background probe holds it |
| A node stops in order while writes are in flight | The stopping daemon acknowledges no fragment it still receives (`put-upload: stopping; fragment not acknowledged` in its log); the client resends that fragment to another member or records the stripe degraded, naming the member that left (K34, fixed Oct 24) | The write finishes; the file reads back exact with the node down and after its return (run: 200 MiB written through an orderly stop of a member, 3.5 s stop, file exact) |
| A node hangs without exiting | B6 slow mode covers injected 8 s replies and a 65 s COMMIT delay beyond the 60 s sweep budget; focused TCP/RDMA cases pass after the merged K55 fix. Arbitrary gray failures are not thereby qualified | Operations can wait for timeouts. Two proven durable fragments plus a durable degraded mark can satisfy fsync while the slow worker retains its deadline. The original slow-COMMIT fsync EIO remains historical failure evidence, not current expected behavior; see [qualification and limits](../status/2026-10/k55-slow-commit-20261028.md) |
| The node returns | Rebuild on return (W154): each group leader rebuilds the missing fragment of every degraded stripe, at most 256 per pass, and clears its mark; degraded packed segments are rebuilt and verified the same way (K37), and the leader audits the returned member's segment fragments once its stores are settled | `Degraded chunks` and `Degraded segments` fall to 0, `rebuilt=` rises, `Protection: full`, `Cluster state: OK` (run: 33 chunks in 12 s, 1,515 chunks in 84 s on one host). No other repair exists |
| A node lost for good | Degraded stripes stay degraded; there is no rebuild to another node and no removal. Do not join a new node in its place ([operations](../operations/operations.md#a-member-whose-store-is-lost)) | Data stays readable while every other node is up; a second loss then makes those stripes unreadable. `fsync` goes on, marking the stripes on that node degraded |
| A metadata decoder refuses a stored row | The affected replica/group halts; healthy voters serve; operator `raft-resync` can heal an eligible follower as above | Halt diagnostic and frozen local apply cursor; resync is asynchronous. K48's intermittent incomplete healthy-quorum listing remains OPEN, not an accepted limitation |
| A client is stopped while a node is down | K54 now seals a strict majority of configured storage members, with unchanged membership, before durable revocation; the earlier all-member failure is retained as baseline evidence | Clean unmount with one member down passed focused TCP/RDMA gates on two test hosts. The real-host orcd-mini stage remains NOTRUN. Insufficient sealing still fails closed at `phase=storage-fence`; a failed revoke is never a clean stop. See [K54 evidence and remaining gate](../status/2026-10/k54-member-down-unmount-20261030.md) |
| Two nodes down at once | Stripes with fragments on both are unreadable; a metadata group with two of its three voters down has no quorum | `EIO` or timeouts for the affected files; `fsync`/`fdatasync` of a file with such a stripe return `EIO` and the client log names the stripe (`1 of 3 durable; need 2`) until a node returns; with two of nodes 1–4 down in one group, metadata operations on that group stop until a node returns |
| Client process dies | Writes it had not yet published are lost (D28); its abandoned uploads are collected | `Abandoned uploads` counters in `status` |
| A client dies with a file open for append (K129) | Its OPEN append rows stay until an operator fences its session; no session expires by itself in alpha | Another client's append to that file gets `EIO` after about 26 s and logs `append-foreign-open`; see the section above |
| A daemon crashes, is killed, or stops forced (rc 3) before its PUT-sync barrier (`put_sync=not_reached` or `stuck` on its `shutdown: outcome=forced` line) | Its roots restart "recovery uncertain". Verified recovery (K36) proves the boot counter, the reclaim journal, the session certificates, every local fragment and every published reference, drops what it cannot prove, marks those stripes and packed segments for rebuild on return and then clears the fence | While the node is away, writes and reads go on as with one node down, and `fsync` succeeds with two durable fragments and a mark (run: `fsync` OK before, during and after the kill; files exact). After the restart and until recovery is verified the node refuses COMMIT: `fsync` marks every stripe with a fragment on that node degraded and returns `EIO` only for a stripe that needs that fragment. Afterwards the node COMMITs again and the marked stripes are rebuilt on it. A write acknowledged by the crashed run and not yet committed is not proven by recovery (K35 treats that fragment as lost). The log says `recovery: verified in N ms`; `sync-status` shows `recovery running phase=…`, then `recovery verified` with its counts (`segments checked= missing= marked= … rebuilt=`), or `recovery FAILED` and the reason (the node then stays fenced until a restart verifies it) |
| A packed segment loses two fragments | No rebuild source is left; the segment is reported, never healed | `Protection: LOST: U packed segments lost two or more fragments`, `Degraded segments: … unrecoverable=U`; the files in it read `EIO` until they are rewritten or removed, which retires the mark |
| Sudden power loss | Not qualified (W71, deferred); the restart is unclean as above | Unknown durability; then as above |

While the metadata members do not answer, `open()`, `stat()` and `unlink()` of a name the mount already knows return
`EIO` after about 60 s, and calls on a name it does not know after about 30 s (measured with all members stopped;
before K465: 19 s and 10 s). One system call can be two requests to the mount, each with its own wait.
`kill -9` ends the wait; a signal the program handles does not.

There is no automatic repair beyond rebuild on return, no indication of
degraded state on the mount itself (only in `status` and the client log), no
two-loss protection on any cluster size, and a stripe that `fsync` left on two
fragments survives no further loss until it is rebuilt.
Stop daemons only with `server.sh stop` (or `SIGTERM`) and check that it
exits 0. The release notes of [1.0](../release-notes/alpha-1.0.md),
[1.0.1](../release-notes/alpha-1.0.1.md), [1.0.2](../release-notes/alpha-1.0.2.md) and [1.0.3](../release-notes/alpha-1.0.3.md) list the
known limitations.

## Qualification and history

Current acceptance and unresolved defects are tracked in the
[release checklist](../status/alpha-1.0-2plus1-checklist.md).
The [October source audit](../status/2026-10/docs-audit-20261027.md) and
[earlier live audit](../status/2026-10/docs-audit-20261025.md) apply to their
recorded builds. Documentation edits do not rerun those gates.
