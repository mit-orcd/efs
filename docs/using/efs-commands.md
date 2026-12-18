# Directory-local EFS commands

On an enabled Linux EFS mount, each directory has a lookup-only `.efs/` command
directory. Commands operate on that containing directory, regardless of your
current working directory. `.efs/ls` lists immediate children; `.efs/find`
searches names recursively. Hidden user entries are included. Real user `.efs`
entries take precedence. Python 3 is required; on a noexec mount, invoke a command
with `python3 /path/.efs/COMMAND`.

```sh
# Detailed listing, newest first, readable sizes and UTC dates
.efs/ls -l --human-readable --sort mtime

# Directories first, with short relative paths
.efs/ls --dirs-first --relative

# Large log files, largest first
.efs/find .log --match suffix --type file --min-size 100MiB \
  -l --human-readable --sort size

# Files modified in the last two days; empty literal matches all names
.efs/find '' --type file --modified-within 2d \
  -l --sort mtime --time-style relative

# Exact date interval, independent of the client's local timezone
.efs/find report --modified-after 2026-10-01T00:00:00Z \
  --modified-before 2026-10-08T00:00:00Z --json
```

## Display and ordering

Both `ls` and `find` accept:

| Option | Behavior |
| --- | --- |
| `-l`, `--long` | Permissions, local owner/group names with numeric fallback, logical size, modification date, path |
| `-n`, `--numeric-uid-gid` | Numeric `uid:gid`; implies long listing |
| `--human-readable` | Long-list sizes in B, KiB, MiB, GiB, etc. |
| `--sort name\|mtime\|size` | Default raw-byte name/path order; newest or largest first for the other keys |
| `-r`, `--reverse` | Reverse the chosen order, including path tie-breaks |
| `--time-style iso\|relative\|full` | Long-list UTC date/minute, relative age, or full UTC nanosecond timestamp |
| `--relative` | Paths relative to the directory containing `.efs` |
| `--json` | Structured entries, raw relative `path_hex`, metadata and snapshot status |
| `-0`, `--print0` | NUL-separated paths for scripts; combines with `--relative` |
| `-h`, `--help` | Command-specific help |

`ls --dirs-first` keeps directories first even with reverse sorting. Ties in
size or modification time use raw relative path bytes for deterministic output;
sorting is case-sensitive and independent of locale. Dates are modification
times, not creation dates or expiry deadlines. Relative ages use one client
clock sample taken when the command starts. Numeric IDs avoid dependence on
local account-name lookup or mismatched name services.

`--long` cannot combine with JSON or NUL output. Readable sizes and time styles
require `--long`. JSON always retains raw integer sizes/timestamps and relative
path bytes, so it rejects the redundant `--relative` option. Sorting applies to
all output forms. Human-readable names escape terminal controls and invalid
Unicode; use NUL output or JSON for exact filename bytes. Output without
`--relative` uses absolute paths in the invoking client's mount.

## Find predicates

The required pattern is a literal **filename** match, not a shell glob or path
expression. `--match exact|prefix|suffix|contains` selects its interpretation;
contains is the default. Quote shell metacharacters. Use `''` with contains or
prefix to request all names, subject to the normal limits.

| Option | Behavior |
| --- | --- |
| `--type file\|dir\|symlink` | Select entry type; symlinks are not followed |
| `--min-size SIZE` | Inclusive minimum logical bytes |
| `--max-size SIZE` | Inclusive maximum logical bytes |
| `--modified-after TIMESTAMP` | Modification time strictly greater than the timestamp |
| `--modified-before TIMESTAMP` | Modification time strictly less than the timestamp |
| `--modified-within DURATION` | Strictly between command-start time minus duration and command-start time; excludes future dates |

All predicates combine with AND. Within can narrow explicit date bounds; an
empty interval or reversed size range is an argument error. Size filters apply
to the selected entry's logical size; use `--type file` for regular-file sizes.
Values are bytes or explicit units: B, KiB/MiB/GiB/TiB (powers of 1024) and
KB/MB/GB/TB (powers of 1000). Fractional quantities such as `1.5GiB` must resolve
to whole bytes. Durations are positive integers with s/m/h/d/w suffixes; days
are 24 hours. Timestamps require ISO date and time plus `Z` or a numeric timezone
offset, and accept up to nine fractional digits. Pre-epoch values are refused.

## Snapshots, limits and expiry

`.efs/stats --json` also exposes a `build` diagnostic object on current source.
`index_ns` measures source/name preparation, `stats_ns` measures derived inode
preparation and aggregate folding, and `persist_ns` measures final verification,
fsync and manifest work. These exclusive phases use monotonic wall time, not CPU
time; the initial raw-record fsync belongs to index preparation. `pin_ms` and
`total_ms` describe the server's complete refresh, which includes other authority
and checkpoint work. Counts and query matches still share one published source
watermark and generation.

For `kind: "restore"`, `restore_ns` measures the current process's validated
restore; the three build-phase fields are zero. Original build timings are not
persisted or reconstructed.

`snapshot.build_seq` counts the catalog build attempts started, and
`snapshot.build_done_seq` is set to it when an attempt ends, whether it published
or failed (`refresh_error` is then set). An attempt is running while the two
differ; this is the only build state a reader should compare. Both change under
a lock-free atomic, so a query never waits for a build or for another query.
`snapshot.build_started_ns` is the start of the latest attempt on the server's
realtime clock, for display only: it is not compared, so a clock step cannot make
a build look running. Both counters and the clock are zero before the first
attempt. The case suite (`efs_wait_content`) starts a quiet clock at the write and
restarts it at every change of `build_done_seq`, failed attempts included: no build
may start within one refresh period plus poll of that clock, and a running build is
timed from when the reader first sees it running. A missing field is a refusal, not
a default.


Dates, sizes and filters use the published **server metadata snapshot**. They
may lag ordinary writes; the status on stderr and JSON snapshot fields report
freshness. Filtering does not issue a stat RPC per result or download the tree.
Sorting happens after complete result validation on the client. Opening a result
pins immutable bytes; this does not promise a globally atomic live-tree view.

Normal authorization, output, candidate-visit, memory and deadline bounds still
apply. Filtering reduces emitted bytes but does not bypass scan limits or grant
access to protected descendants. Exceeding a limit fails explicitly, without
partial successful output. The literal pattern limit remains 120 filename bytes;
reply size is bounded at 16 MiB. Extra metadata increases bytes per entry.

Expiry is **not part of these commands**: they do not set deadlines, renew
files or schedule deletion, and expiry arguments are rejected, not silently
ignored ("expiry unavailable" in their status). Expiry itself ships (D43) and
is operated with `efs-mgmt expiry-policy` (the cluster expiry policy, off by
default, and folder policies) and `efs-mgmt expiry`; see the
[alpha guide](alpha-1.0-guide.md#expiry) and the
[expiry test status](../status/2026-10/efs-command-options-20261008.md#expiry-testing).
For activation and restart/catch-up behavior, see
[persistent server policy](../status/2026-10/efs-query-persistent-policy-20261010.md).

Human status on stderr uses relative freshness, for example:

```text
Results as of 15 seconds ago; validated against this snapshot. Background refresh may lag recent writes.
Snapshot 17444155377256343:280; no refresh error recorded; expiry unavailable.
```

A file written seconds ago is not in the snapshot yet: a catalog refresh
starts at most every `EFS_QUERY_REFRESH_MS` (60 s by default) and is visible
after its build, which took 6-7 ms on an idle cluster and up to 17 s under
heavy disk load (seven mounts on one saturated disk, fcstor005, Dec 18). No
maximum age is promised, so `.efs/ls` on a fresh mount can show `0 results`
while `ls` shows the file.

The first snapshot number identifies the server instance; the second is its
published catalog generation. Freshness measures time since source metadata was
captured, not time since the command ran or a guarantee that all cluster writes
were included. Completeness is scoped to that snapshot, not an atomic live-tree
view. Refresh failures are shown explicitly while retaining the last available
snapshot. A server timestamp ahead of the client reports unknown freshness
rather than a misleading zero age. JSON keeps the exact timestamp and identity.

## Faults and recovery

A query is complete for its published snapshot, not a fresh `readdir` of the
live tree. A cold or returning publisher may report not indexed yet, an
explicit refusal, or an older snapshot with freshness/error diagnostics.
Do not count those as a fresh-query PASS or raise refresh budgets to hide a
failed default-profile check. Cold-query acceptance (K044, Dec 13) passes a
case only on content: it polls until the snapshot holds the case's own write
and fails if two catalog generations pass without it, or if a publish comes later
than one refresh period plus `2 * (its own build time + poll)` after the previous
change ("published late for its own build"). Before any publish there is no build
to judge, so no generation within five refresh periods fails the case ("published
nothing within 5 periods"). The period comes from the catalog's `refresh_ms`, not a
constant, and each passing case records its write-to-visible time.

Stored-row decoder failures fence the affected metadata replica (W130/W165).
Preserve evidence and use the [follower resync runbook](alpha-1.0-guide.md#a-metadata-replica-halts-w130w165);
editing the derived catalog cannot heal authoritative metadata. Query policy
and quorum checks still apply. K48's incomplete ordinary directory listing
is an open correctness finding, not snapshot lag and not a permitted partial
successful result from these commands.

## Local server cache backend

Publishers use a disk catalog under `<storage>/mdraft/query-cache`. Command syntax and permission checks are unchanged;
the cache is local derived metadata, not a user-visible directory or an additional
copy of file contents. Only hosts with both metadata groups can publish complete
catalogs. Adding storage nodes does not automatically add full publishers.

The disk catalog is the only backend (`EFS_QUERY_BACKEND` was removed, D42;
efsd refuses it). The per-candidate
allocation budget is a built-in 256 MiB (it is not a process RSS limit);
`EFS_QUERY_CATALOG_MIB` was removed (A6) and stops efsd when set.
`EFS_QUERY_REFRESH_MS` (default 60000, range 200..3600000) is the minimum time
between catalog refresh attempts. It also sets the pending age that is reported
as overdue (`refresh_ms` / `refresh_overdue`). A longer interval keeps the
catalog further behind the namespace and needs fewer rebuilds. An invalid
value keeps the default and logs `query-config`.
Garbage collection of already-unlinked files (lane sweep and reap) does not
schedule a refresh by itself: those rows reference no name. The next refresh
caused by another change still rebuilds the affected partitions exactly.
`EFS_QUERY_DISK_RESERVE_MIB` defaults to 64 and guards cache writes against low
filesystem free space; it does not reserve capacity against other writers or
provide a cache quota.
`EFS_QUERY_DISK_MAX_MIB` defaults to 16384 (range 1..16777216) and caps
conservatively accounted logical bytes per generation. A candidate exceeding
this limit is refused with QUOTA. It includes hard-linked partition bytes and
sort overlap, but does not cap the total of retained generations or physical
filesystem allocation overhead.

`EFS_QUERY_DISK_TOTAL_MIB` defaults to 32768 and caps aggregate logical bytes in
the cache root, including retained generations and interrupted build files.
Configure both disk limits for large namespaces; increasing the RAM budget
does not increase disk admission. Refused cache refreshes retain the previous
snapshot while ordinary file I/O continues.

Check server `query-restore`, `query-refresh` and `query-publish` logs if commands
fail. Stale/corrupt checkpoints are rebuilt after authority checks. A misplaced
live directory entry can refuse the entire candidate; raising a memory budget
does not repair that condition. Do not edit authoritative metadata to clear a
cache error. See [W92 deployment and remaining gates](../status/2026-10/query-disk-backend-20261009.md).

## Administrator command policy

The single `default` export has a durable versioned mask.
Use the current management binary on the trusted cluster network:

```sh
efs-mgmt commands-policy NODE:PORT get
# Use the version returned above; this example assumes version 0.
efs-mgmt commands-policy NODE:PORT set 3 0
```

Mask 0 disables queries; 1 permits stats; 2 permits find and ls; 3 permits both.
A set requires the exact current version and increments it, even for the same
mask. A stale version is refused. After a lost reply, get the current state
before deciding whether another set is needed. Policy survives restart. This
interface does not add authenticated administration or multiple exports.

This policy is the only switch for `.efs` (D42): `EFS_COMMANDS` and
`EFS_COMMANDS_SERVER` were removed and are refused at startup. Every node runs
its query worker, which idles when nothing changed. Fresh queries and export pages check server policy and current quorum;
already acquired immutable bytes remain readable. Ordinary file I/O continues
when command policy is disabled. Final scale/platform acceptance is
tracked in the [W92 ledger](../status/2026-10/query-cache-closure-20261010.md).

## NFS gateways

NFS re-export of an efs mount is not supported in alpha 1.0 (W152, D42): the
client never advertises FUSE export support, and `EFS_FUSE_EXPORT` was removed
(refused at startup).

Long listings resolve names using the executing host's account database (NSS).
User and group lookups are independent. An invocation caches up to 2,048
recent identity lookups, including unknown IDs; evicted entries may be looked
up again. JSON always retains numeric IDs.
