# Operations

**Alpha 1.0 scope:** 2+1 on 3 to 16 nodes; no two-node-loss protection.
See the [alpha guide](../using/alpha-1.0-guide.md) for the supported behavior
and [failure tolerance](../how-it-works/failure-tolerance.md) for the later design target.

[Quick start](../using/quickstart.md) ·
[Failure tolerance](../how-it-works/failure-tolerance.md) ·
[Architecture](../how-it-works/architecture.md) · [Testing](../how-it-works/testing.md)

## Scripts

```text
./scripts/server.sh [--perf] <addr:port> <path[,path...][:quota]> [join-addr:port] [efsd args...]
./scripts/server.sh stop <path[:quota]|addr:port>

./scripts/client.sh [--perf] [--strace] <server-addr:port> <mount-path> [efs-fuse args...]
./scripts/client.sh stop [--force-discard] <mount-path>
```

Pass server `--strace` after the positional storage/join arguments as an
`efsd` option; the server wrapper only parses leading `--perf`. The client
wrapper accepts leading `--perf` and `--strace`.

`client.sh stop` follows the client after the unmount through its stop
record, `/tmp/efs-control-<hash>.stop` beside the control endpoint, one line
`pid= phase= step= total= rc= reason=`. The phases are `flushing`, `draining`,
`settling`, `revoking` (the step counts revoked shards, fence then cleanup)
and the verdict `done` or `failed`. `scripts/client_processes.py retire`
waits while (phase, step) changes; 30 s without a change or 600 s in all is a
failed stop (`--stall S`, `--deadline S` override them). It never signals a
client it does not own and never escalates to SIGKILL.

The bind address must be a **real local IP** (not `0.0.0.0`). Peers connect
back to it.

`server.sh` retires an existing daemon on the same path/port before starting.
`scripts/server_processes.py` verifies executable, arguments and saved process
identity, then uses a Linux pidfd to send SIGTERM and wait up to 60 seconds.
A timeout retains the process and reports failure; it does not escalate to
SIGKILL. Stale PID identity is not authority to signal an unrelated process:
`Stale daemon identity for PID N; process retained` names a process the
wrapper leaves alone (on one host, every other local daemon connected to
the stopped port, or a PID from a previous boot). `server.sh stop` exits 0
for an orderly stop (or no daemon), 3 for a forced exit, 4 for a failed
durability barrier or an unknown outcome and 1 when the daemon did not stop
within 60 s (it is kept) or the wrapper itself failed; a start whose retirement of the
previous daemon was not orderly is refused once with that outcome and a
rerun starts on the preserved stores. A daemon that is already gone
(crash, `SIGKILL`) is simply started again; its store then runs verified
recovery (K36) and `efs-mgmt sync-status` shows the phase and result. The
first start on a fresh root prints a harmless
`…/log/efsd.log: No such file or directory` from the log-mark `wc` before the
daemon creates the log.
There is no node id to give: the first node is 1 and the cluster assigns the
others (K33). The member count and the metadata voters come from the committed
membership; efsd refuses the removed `--node-id` and `EFS_MD_RAFT_N`. A third
positional argument joins: a member's `addr:port`, or `join` to find the
cluster on the local subnet. If startup exits immediately, the wrapper prints
the last log lines.

The client needs **one** server address; it discovers the rest. If it runs on
the same host as a server, it prefers the local fragment.

`client.sh` daemonizes and returns **only after** the mount is serving
(FUSE_INIT completed and `stat` of the mountpoint works). `/proc/mounts`
listing the path is not enough. Pass `-f` to stay in the foreground.

Ordinary client stop quiesces mutations, attempts a bounded drain, and refuses
to detach unresolved writes. If stop fails, keep the servers available and
resolve the failure. The session revoke seals a strict majority of the
configured storage members, so one member that is down or stalled does not stop
it; with fewer than a majority sealed it fails closed at
`phase=storage-fence`: the servers answer with the code of the first member
that answered without sealing, else BUSY; the client repeats only BUSY and
NOT_PRIMARY for 15 s and then reports the call its deadline cut (`rc=-6` seen
with two members answering `-15`), while IO and NOT_FOUND end it at once with
their own code; the stop exits 1 with
the mount already detached; see the
[alpha guide](../using/alpha-1.0-guide.md#mount-and-unmount-a-client). `--force-discard` explicitly permits loss and lazy detach;
see the [controlled-stop contract](#scripts). Signals and
external unmount bypass that contract.

## Transport and storage mode

TCP and native-IB/RoCE RDMA are the two transports; fragment I/O is always
`O_DIRECT` (D42), whichever transport is used.
See [transport selection](../using/power-user.md#mounting-and-transport) for
verbs device/GID settings. Use the same intended transport on servers and
clients when validating a configuration, including clients remounted during
cold verification. AMD's release evidence uses RXE software RoCE on one host.

The portal shown in the [README preview](../../README.md#portal-preview)
is an external tool; its code is not shipped in this repository. For bundled
status inspection use `efs-mgmt status`, process/log inspection and the GC
counters. “Heal idle” is not proof of an implemented fragment repair owner.

## Upgrades

Stop participating daemons and clients before changing their build; all must
run the same build. EFS provides no backward compatibility, migration or
downgrade path. A format change requires a freshly formatted cluster, with
explicit authorization to replace that cluster's stores. A refused store is
never permission to erase it. `mkfs` initializes an export; it is not a format
converter or wipe command.

The one exception is 1.0.1 to 1.0.2: a 1.0.2 server takes over a 1.0.1 server's
store. Stop every server and mount, change them all together, then start the
servers. At the first start the server judges its drives and refuses data writes
until that ends (`reclaim: first start on a 1.0.1 store`). There is no way back:
once a 1.0.2 server has started on a store, 1.0.1 cannot open it. A store that
1.0.1 had already damaged stays damaged. Compile on the target machine class because native
CPU instructions can make binaries incompatible with a different host.

### Upgrade steps

For 1.0 to 1.0.1 the stores stay and there is no rolling upgrade. Follow these
steps; the [release notes](../release-notes/alpha-1.0.1.md#upgrading-from-10) give
what was tested and what a mixed cluster prints. **For a crashed mount take the
order here, not the notes':** they look for its session line after mounting again,
when the newest line is the new, live mount's.

1. Before downtime, copy the data you cannot lose. Write down each server's start
   command (address, storage roots in order, `--meta-storage`, quota) and transport
   settings. If a mount crashed or its host was lost, save its pid and session
   lines now, before anything mounts there again ([below](#the-session-of-a-crashed-mount)).
2. Stop the applications, then every client: `./scripts/client.sh stop MOUNTPOINT`.
   If a stop is refused, keep the servers running and resolve it.
3. Stop every server by its storage path: `./scripts/server.sh stop STORAGE`. It
   must print `stopped, orderly`. Exit 0 without that line means nothing was
   stopped (no daemon found there, or `process retained`): check that none runs.
   Investigate exit 1, 3 or 4.
4. Install the same build on every server and client host. A mount's build is
   not checked, so compare the version printed by `./efsd --version` and
   `./efs-fuse --version` yourself (the `Versions` line of `status` covers the
   servers only).
5. Start the servers with the same commands. Never run `server.sh init` or
   `--init-cluster` on an existing cluster.
6. Run `./efs-mgmt status SERVER:PORT`. Require every member, `Cluster state: OK`
   and `Protection: full`; exit 0 alone does not show full protection.
7. For a crashed mount, prove the saved session dead and fence it now, with the
   new `efs-mgmt`, before mounting again.
8. Mount again.

### The session of a crashed mount

Files a crashed mount was writing can answer `EIO` until you fence its session.
**Fencing a live mount destroys its unstored writes and makes it read-only**, so
first prove that the session is the dead mount's.

Each `efs-fuse` process draws a random session UUID and logs
`session uuid=UUID epoch=N`. `client.sh` appends every mount of a mount point to
the same log (`efs-fuse-NAME.log` beside the mount point, or `EFS_FUSE_LOG`), so
one log holds several sessions. Never choose a UUID because its line is the newest,
and never fence the `barrier` session only because it is listed: it is usually the
healthy mount that is waiting.

Save the pair while the mount is healthy, right after `client.sh` returns (here
for a mount at `/mnt/efs`; use one log per mount):

```bash
grep -E 'efs-fuse daemon pid=|session uuid=' /mnt/efs-fuse-efs.log | tail -n 2
```

**Do this before you mount again.** After a new mount the last pair is the new,
live session. If you already did, list every pair (the same command without
`| tail -n 2`) and apply the two tests below to each.

A UUID belongs to a dead mount when both hold:

1. It is on a `session uuid=` line of that mount's own log. A log shared by several
   mounts proves nothing.
2. The process of the `efs-fuse daemon pid=P` line before it is gone
   (`ps -o args= -p P` prints nothing, or a command that is not `efs-fuse` on that
   mount point), or its host is powered off, rebooted since or cut off from the
   cluster. A mount started with `-f` logs no pid line; use the pair you saved.

A UUID is never used by a second process, so one that a dead process printed cannot
belong to a live mount. The cluster says which session holds the file: `owner uuid=`
from `raft-rights-holder`, or `holder uuid=` from `raft-append-holders`
([steps](../how-it-works/failure-routes.md#raft-rights-holder)). Fence that UUID
only; if it is not one you proved dead, stop.

If the log is lost, the UUID the cluster names is a dead mount's only if you can
list every mount of this cluster and each live one shows another UUID in its own
log. If you cannot show this, do not fence: power off or isolate the host first.

```bash
./efs-mgmt raft-session SERVER:PORT fence UUID
```

`status=0` and exit 0 is done. If it prints `session cleanup incomplete`, follow
[the cleanup steps](../how-it-works/failure-routes.md#append-foreign-open). What
the dead mount had not stored is lost.

## Running the binaries yourself

```bash
# Disposable empty roots and free ports; do not reuse an active cluster here.
export EFS_TRANSPORT=tcp
./efsd --init-cluster 127.0.0.1:17432 /tmp/efs/s1                       # once: creates the cluster
./efsd 127.0.0.1:17432 /tmp/efs/s1 &                                    # first node
./efsd --join 127.0.0.1:17432 --listen 127.0.0.1:17433 /tmp/efs/s2 &    # joins it
./efsd --join 127.0.0.1:17432 --listen 127.0.0.1:17434 /tmp/efs/s3 &    # third: forms

./efs-mgmt status 127.0.0.1:17432
mkdir -p /mnt/efs
./efs-fuse 127.0.0.1:17432 /mnt/efs
```

`efsd --init-cluster ADDR:PORT STORAGE` creates a cluster, once: it makes the
empty store node 1, mints the cluster identity and exits. It refuses a store
that is in use. `efsd ADDR:PORT STORAGE` starts the node of that store, and ends
with an error on a store that names no member.
`efsd --join [SEED] STORAGE` joins: through SEED (any member's
`ADDR:PORT`, across subnets too) or, without SEED, through a cluster found on
the local subnet (UDP broadcast on each interface's own subnet, port 17430;
`--discovery-port`, `--discover-on IFACE`). A joiner takes the address of the
interface that reaches the cluster and the cluster's service port unless
`--listen ADDR:PORT` names its endpoint (needed for several nodes on one
host). Several clusters answering need a SEED; when nobody answers the node
says so and waits; discovery never creates a cluster and never decides
membership.

The cluster forms by itself once the first node and two joiners are there:
the first node proposes node ids in endpoint order, each joiner persists a
promise for that proposal, and the cluster commits it in both metadata
groups (docs/status/2026-10/k33-membership-protocol-20261023.md, M4'). Every daemon
derives the member count and the voters from the committed record from then
on, across restarts. A node that joins later is added online with the next
id; group 2 moves to {2,3,4} at four members and later nodes add storage.
Before formation a daemon serves no client metadata. `mkfs` (an alias for
`raft-mkfs`) is optional: before formation it proposes at once on the first
node; afterwards it repeats the notices and keeps the first membership.

Several storage roots (1–24, separated with commas in STORAGE) are allowed. New writes go to the path with
the shortest writer queue (fairness-weighted by bytes already assigned).
Overwrites stay on the existing path.

## Storage layout

Data lives under each storage path; membership, usage snapshots and wrapper
logs/PID files use the first root. Metadata uses the first root unless
`--meta-storage` selects another root:

| Dir | Contents |
|---|---|
| `data/` | fragments (file chunks) |
| `mdraft/` | metadata: this node's Raft log, KV segments, applied index per group; `owner.lock` (one daemon per store), `boot.bin` (durable boot counter) and `identity.bin` (store token, cluster identity, node id and endpoint, the formation promise or the committed membership) |
| `meta/` | node table (`cluster_nodes.bin`, the joined nodes; not the committed membership) and `usage.bin` |
| `log/` | logs, PID file, optional `perf` output |

Fragment paths are sharded by inode (five base-10000 segments) so the export
does not grow one directory per file:

```text
data/exports/{export_id}/{d4}/{d3}/{d2}/{d1}/{d0}/{chunk>>10}/{chunk}.{frag}.{generation}
```

Fragment payload length depends on the object; an ordinary full data chunk
produces 64 KiB fragments. Each fragment file ends in a 4 KiB tail page
holding the fragment record with its 8-byte sum (`O_DIRECT` writes, D42). Server GET fails closed on missing/corrupt checksum evidence;
client GET paths compare replies with captured metadata digests where available.
Fragment record format 3 binds the fragment identity and payload sum (K16,
W75; an 8-byte sum since K363); the only repair is W154 rebuild on return.

For a store-format change, follow [Upgrades](#upgrades). Neither startup
refusal nor this storage description authorizes deleting a cluster's data.

`--meta-storage <root>` puts `mdraft/` on a root the fragment writers do not
use. Default is the first storage root; the flag does not move an
existing `mdraft/`.

## Auto-rejoin

Membership is saved under the storage path. Restart with the **same
storage** and the server rejoins by itself through its persisted peers; the
store keeps its cluster, node id and endpoint (another endpoint is refused):

```bash
./efsd 127.0.0.1:17434 /tmp/efs/s3 &                    # or the same --join command
```

If peers are down it starts standalone and retries in the background. Local
data is kept.

A `--join` start that was killed before it finished is retried with the same
command and storage: a store whose initialization stopped before
`identity.bin` initializes again, and a joining store the cluster never
committed is added now (it gets the next node id).

An `--init-cluster` that was killed is refused when run again, naming
`mdraft`. Only when the storage holds nothing but `mdraft/` and `lost+found/`,
and `mdraft/` holds no `identity.bin`, `kv/` or `log/`, has that store never
been a member: remove that `mdraft/` and run the command again. In any other
case leave `mdraft/` alone.

A store that started before and lost `identity.bin`, or a wiped store at a
member's endpoint, is refused.

### A member whose metadata writes stopped

`efs-mgmt raft-status` says `store writes stopped` and `restart efsd`: a full
drive, no memory or a failed write stopped its metadata engine, and nothing on
the drive is marked bad. It leads nothing. Free the space or memory and restart
it; do not rebuild it. A flush that finds no memory to read its new file back
ends the same way (`kv-flush: no memory to read back`). A group with no
traffic shows this only from its next apply on.

### A member whose metadata store is damaged

Its log says so (`inconsistent rows` or an apply I/O error) and it then leads
and answers no group. Rebuild one member at a time, only while the others serve:
stop it and run `efsd --rebuild-kv STORAGE` (add `--meta-storage PATH` if you
start it with one), then start it as before. Identity, vote, log and data are
kept; the old metadata engine stays in `mdraft/kv.damaged`, taking space on the
same drive, until you remove it by hand.

The command first asks the other members. It refuses, changing nothing, unless
in each group a majority of the voters, without this member, has a sound
metadata store that has caught up with the group's leader; the message names the
members that do not answer, have failed or have not caught up. So a second
rebuild is refused until the first member has caught up.

### A member whose store is lost

This version cannot repair it: there is no rebuild onto another server and no
command that removes a member from the list. Both are K495, planned for 1.2.
Until then:

- keep the other members running. With three members you have two of three:
  every file reads, and a write is acknowledged on two copies and counted as
  degraded (`Degraded chunks` in `status`);
- the loss of one more member stops the cluster;
- do not run `--init-cluster` on it (that founds a second, separate cluster);
- do not join a new server in its place. Nothing is rebuilt onto it, the lost
  member stays listed and a voter, and on three members the newcomer adds to
  those whose loss stops the cluster: two before, three after.

The old address is refused (`can never be a member`). `efsd --join` waits
while a listed member does not answer and sends no request to join; it logs
`join waits:` with the members, again when that set changes, and joins by itself
once all answer. `--join-with-member-down` joins without waiting, for adding
capacity knowing the above. The check dials from the new server.

While the member is listed and down, `status` prints `Protection: DEGRADED: node N
is not up, answering and storing; its copies are not checked and one more failure
may lose access (X chunks and Y packed segments marked degraded)` and exits 1
(`Protection: LOST` instead when a packed segment has lost two fragments). The two
counts cover only what was written while the member was down, never the older files
whose third copy went with its store: a count of 0 does not mean they are whole
(K495; `tests/test_k498_lost_member.py`).

Membership is always persisted (`--no-persist` was removed, D42; efsd
refuses it).

## Quotas

```bash
./scripts/server.sh 127.0.0.1:17432 /tmp/efs/s1:5G
# or
./efsd 127.0.0.1:17432 /tmp/efs/s1 --quota 5G
```

Suffixes: `T`, `G`, `M`, `K`. The quota belongs to the node across its storage
roots, not independently to each path. A quota-refused fragment is not an
outage and cannot justify a two-fragment acknowledgement. The client retries
placement on an eligible member with room; without such placement the write
fails with `ENOSPC`. Degraded writes for an unavailable member are a separate
case. See the [alpha quota contract](../using/alpha-1.0-guide.md#quotas).

```bash
./efs-mgmt status 127.0.0.1:17432
```

`used` charges fragment payload on creation and is reduced by successful
fragment garbage collection; `meta/usage.bin` is an advisory persisted snapshot.
It is not physical filesystem usage: metadata, fragment checksum tails and logs
also occupy space. Unlink cleanup is asynchronous and open files can delay it.
Compare EFS node usage with physical `df` on each storage root; a quiet GC log
is not a completion signal. See [the GC review](../status/archive/gc-reclamation-review.md)
for the active incident and validation limits.

## Cluster management

```bash
./efs-mgmt status 127.0.0.1:17432
./efs-mgmt mkfs 127.0.0.1:17432          # alias for raft-mkfs
```

To change a node's quota, restart it with another `--quota`. The `shrink-quota`
command is out of alpha ([D61](../status/decisions.md#d61--alpha-10-surface-the-proposed-operator-commands-user-nov-24)): it lowers the running quota only, starts no migration and
is lost at the next restart.

A node is added with `efsd --join [SEED] STORAGE`; `efs-mgmt add-node` was
removed and is refused (finding F4). A node's storage roots are fixed when
its store is created: each root's marker (`.efs-engine`) records the root
set, its position and the count, and a restart with a root added, dropped
or reordered is refused. `efs-mgmt add-storage` was removed and is refused
(finding F11). More storage means another node.

`mkfs` initializes the single Raft export. Repeated application preserves an
existing root and its committed placement salt; it does not fail on an existing
name or create another named export. It takes exactly one argument, the node
address, and refuses a label. `efs-fuse` takes no export label either: a word
after the mountpoint is refused.

Applied-index checkpoints are replay hints, not acknowledgement watermarks.
`EFS_RAFT_APPLIED_INTERVAL_MS` defaults to 100 ms; integers 10–1,000 are
accepted and other values refuse startup. The current setting and its bounds
are listed in [settings](../how-it-works/settings.md). Each applied entry
commits its KV effects and applied cursor atomically; a failed scope does not
advance the cursor. The historical checkpoint experiment is retained in
[W93](../archive/status-20261011/w93-checkpoint-cadence-20261010.md).
There is no supported downgrade to a binary with different cursor semantics.

GC scheduling (W94/W97, W124): a pass reruns after a built-in 20 ms when a
leader's reap scan is capped, or a full fragment-GC batch commits ACKs and
exhausts its budget with pending work, and physical deletion makes progress in
that pass; otherwise it waits the 1,000-ms loop. Empty scans and wholly
blocked work retain the normal backoff; partially blocked work can still
accelerate if other deletions succeed. Per-group scan/fragment/ACK budgets,
deletion authority and durability ordering remain unchanged.
`EFS_GC_BACKLOG_IDLE_MS` was removed (A8) and stops efsd when set.
[AMD gates and limits](../status/2026-10/amd-sustained-20261011.md#opt-in-gc-scheduling-candidate).

Metadata plane (Raft + KV):

```bash
./efs-mgmt raft-status 127.0.0.1:17432            # per-group term/commit/applied/voters
./efs-mgmt raft-change 127.0.0.1:17432 0 0x7      # voting set of one group (out of alpha)
./efs-mgmt raft-dir  127.0.0.1:17432 <ino> begin|migrate|finish
```

`efs-mgmt` also has a `raft-<op>` for every metadata operation
(`raft-getattr`, `raft-lookup`, `raft-lookup-path`, `raft-create`, `raft-readlink`,
`raft-unlink`, `raft-rmdir`, `raft-link`, `raft-setattr`, `raft-rename`,
`raft-readdir`, `raft-publish`, `raft-getchunks`, `raft-append`, `raft-append-holders`,
`raft-hold`, `raft-flock`, `raft-fcntl`) and `raft-session` for the
session lifecycle (`raft-session fence` resumes a failed mount-session
revoke, and fences the session of a dead appender: name it with
`raft-append-holders NODE:PORT INO`; the steps are in the
[user guide](../using/alpha-1.0-guide.md#a-dead-client-that-held-a-file-open-for-append-k129)
and the [failure route](../how-it-works/failure-routes.md#append-foreign-open)).
With one member down the fence completes within its 15 s deadline (K163).
When one file returns `EIO` after 30 s from every other mount, name the session to
fence with `raft-rights-holder NODE:PORT INO`
([failure route](../how-it-works/failure-routes.md#raft-rights-holder)).

Except for those two, `raft-rights-holder` (and `raft-resync`, below, which alpha supports), the `raft-<op>` commands are debug commands: they bypass FUSE and are
the fastest way to test one operation against one node, which is what the smoke scripts under
`tests/stress/` use. `raft-resync NODE:PORT GROUP` asks a follower to take the leader's
snapshot (the leader refuses it: `this node leads the group`), and
`raft-step-down` (a leadership move used by the failover harness) is out of alpha ([D61](../status/decisions.md#d61--alpha-10-surface-the-proposed-operator-commands-user-nov-24)).
`efs-mgmt status` shows where the leaders are (`Metadata leader
placement`); elections alone place them (D42).

## Writer threads and direct I/O

One writer pool is shared across all storage roots; each daemon defaults
to eight writer workers, independent of CPU count. These workers overlap durable
file and directory I/O; increasing their count does not weaken durability.
`--writers <n>` overrides the total (maximum 64), and `--writers 0` runs PUTs
inline on the connection thread. New fragments go to
the path with the shortest writer queue. Each writer slot
preserves FIFO within a file and rotates that file’s queued chunks behind other
queued files after service. Busy streams cannot monopolize admission ahead of
a tiny write.

Fragment I/O is always `O_DIRECT` (D42). At startup efsd writes and reads
back one aligned page on every storage root and refuses a root whose
filesystem cannot do `O_DIRECT` (`storage root ... refused: fragment I/O
requires O_DIRECT`); there is no buffered fallback. The removed
`--direct-io` and `--no-direct-io` flags are refused.

`O_DIRECT` bypasses the page cache; it does not itself establish persistence:
acknowledged fragments still take explicit `fsync`/`syncfs` barriers.
The production fragment persistence gap is [W71](../backlog/work-items.md#w71).

## Profiling a server

`efsd --perf` attaches `perf record -g` to itself after it is listening and
writes `STORAGE/log/perf.data` (first root; `EFS_PERF_PATH` overrides);
`--strace` does the same with `strace -f -tt -T` to `STORAGE/log/strace.txt`
(`EFS_STRACE_PATH` overrides). SIGTERM stops the recorders first
(that is what writes the perf footer), then the daemon. Never start a
daemon under an external `strace` and quote its throughput.

## The fcstor test cluster

Everything above describes the product. The following is the recorded fcstor
test deployment (fcstor003–006 servers on port 19810, fcstor003–015 clients),
not a live inventory or the NUC/xorinox controller. Verify current topology and
use its operator runbook before running these historical entry points:

```bash
bash tests/cluster.sh stop|start|restart [--clients] [--perf] [--strace]
bash tests/cluster.sh start --fresh        # after tests/wipe_cluster.sh: seed + --join + raft-mkfs
bash tests/preflight.sh                    # read-only health check, run first
```

Rules for that cluster (build on the node, never in the NFS home; `pgrep
-x`, never `-f`; every long command in a screen) are in
`docs/operations/cluster-testing.md`.

## FUSE surface

Implemented entry points: `chmod`, `chown`, `truncate`, `rename`, `utime(2)`, `utimens`
(nanosecond mtimes so `rsync -a` is idempotent on a second pass).

This list is not blanket POSIX/concurrency acceptance: staged logical truncate
and public-path gates remain in the [queue](../status/README.md) and
[capability matrix](../status/archive/spec-implementation.md).

While the cluster commands-policy allows it (`efs-mgmt commands-policy`,
mask 3 by default; `EFS_COMMANDS` is removed, D42), each directory has a
**lookup-only** `.efs/` command directory (`.efs/ls`, `.efs/find`,
`.efs/stats`, `.efs/help`; [commands](../using/efs-commands.md)). `ls` does
not list it, and a real `.efs` entry takes precedence. A policy change
reaches mounted clients at once: with mask 0, `.efs` answers `ENOENT`. The former `.stats` and `.find` virtual files
no longer exist (W92).

The old whole-table `efs-query` tool was removed on October 21, 2026. The
server still refuses its `QUERY_STATS` request as unsupported, and never
returns totals ([W80](../backlog/work-items.md#w80)). For server-owned
snapshots, use a mounted directory's `.efs/stats` command. For capacity, use
node usage or physical filesystem measurements.
