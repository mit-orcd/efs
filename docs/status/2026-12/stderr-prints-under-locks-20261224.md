# Prints that can block a serving efsd on a full stderr pipe (K475, Dec 24)

Purpose: list the log statements that can block a serving member whose stderr (or stdout) is a full, unread pipe.
Verdict: inventory only, by source reading; nothing was run, so no row is closed by it. For the stall measurement
see k505-fix-20261223.md on `claude/group4-k265-k505`.

Line numbers are from `3f61f8e5c4` (branch `claude/k475-silent-print`). Its only `src/` change from devel
`177b41f64aed` is the voter-silent line in `raft_host.c`; `raft_host.c` lines after it are one higher than on devel.

## The repair's unit in the sanitizer lists

`tests/test_k475_silent.py` (red on devel, green with the voter-silent line queued) is in neither list: an entry
also changes the expected counts in `tests/sanitizer_run.py` (asan 183, tsan 176), which this repair leaves alone.
It passed once with `EFS_TEST_TSAN=1` and once with `EFS_TEST_SANITIZE=1` by hand on fcstor004.

## The repaired line on a running cluster

Build of `aae8cb31f9` (the repair's code), fcstor003, three members on one host, RDMA (mlx5_0), one mount creating and
fsyncing files, **pipes read**, member 3 killed 20 s in (`scripts/evidence/k505/stderr_serving.py ... drain kill`, on
`claude/group4-k265-k505`): "voter node 3 is silent" reached the leader's log **2.1 s** after the kill (group 0, node 1
or 2) and **3.0 s** (group 2); the line's own bound is 2 s without an answer. No call failed; longest 0.815 s.

Readers of the line, on the same code: `tests/live/k475_silent_live.py` 12 of 12 arms (TCP, loopback);
`scripts/evidence/k475/takeover.sh` 9 of 9 arms (four hosts, RDMA), run from a scratch copy that built with the
12-character commit id its own check needs. No test, gate judge or `qualify.py` other than these two matches the line.

## Method

- A regex scan (script not committed) of `src/server`, `raft`, `kv`, `common` and `meta`, then callers and locks
  judged by hand: `\b(fprintf|printf|perror|fputs|vfprintf|puts|dprintf|fputc|putc|fwrite|putchar|write|vprintf|vdprintf|psignal|backtrace_symbols_fd)\b\s*\(`,
  kept for stdio calls only if they name stderr, stdout or fd 2, plus `efs_telemetry_log` with a first argument
  other than 0. A site counts as fault-only if an enclosing `#if`/`#ifdef` names `EFS_FAULTS`.
  `src/data` and `wire` have no match; `mgmt`, `sim` are not linked into the serving path read here; `include/` has only usage text (`cli_help.h`).
- 160 non-fault sites in `server`, `raft`, `kv`, `common`: 11 in tables 1 and 2, 7 under no serving lock, 2 crash
  handler, 135 start-only, 3 stop-only, 2 the reporter's own. `src/meta` adds 8: 3 in the tables (`txn.c`), 3
  start-only (`query_disk.c:135-149`), 2 behind a check only the FUSE client arms (`metadata.c:51-52`).
- `efs_telemetry_log(0, ...)` queues for the log reporter and does not block. It is a raw print only while no
  reporter is bound (before `raft_host.c:16529`, after `16717`), which is start and stop.
  `efs_telemetry_log(nonzero, ...)` is a synchronous `vfprintf(stderr)`.
- The reporter holds the stderr `FILE` lock while its sink is full (`telemetry.c:96-118`), so a raw print can block
  on that lock too.
- `#if EFS_FAULTS` sites (90 outside `src/meta`), start-only, stop-only and the reporter's own writes are not in tables
  1 and 2.

Columns: **dies** and **returns** say whether the print can fire when a member dies or comes back (on any member,
the returning one included). **start/stop only** says whether it can fire only while the daemon starts or stops.

## Table 1: under `h->mu` or a lock on a serving path

| file:line | function, call | lock | thread | dies | returns | start/stop only |
|---|---|---|---|---|---|---|
| `raft_host.c:10497` | `host_silent_log`; **repaired on this branch** (`efs_telemetry_log(0)`), raw `fprintf` on devel at 10496 | `h->mu` | pump | devel yes (voter silent or stuck); here no block | devel yes (recovery, image catch-up states); here no block | no |
| `raft_host.c:15819` (15818 on devel) | `host_query_thread`, telemetry critical when `generation == 1` | `query_lock` (write) | query publisher | no: survivors printed it at their first publication (one that never published: unknown) | yes: the restarted process's first publication, after any snapshot import | no: once per process, at first publication, already serving |
| `network.c:602`, `606`, `607` | `efs_conn_destroy`, raw `fprintf`, `fflush`, backtrace to fd 2 | peer slot `p->lock` (`peer_pool.c:281`, `472`, `491`) | peer-pool users | yes, only with `EFS_RDMA_TRACE=1` on RDMA | yes, same condition (`491`: the peer restarted) | no |
| `rdma.c:1322` | `efs_rdma_conn_destroy`, telemetry critical if post-setup TCP bytes are not 0 | same `p->lock` | peer-pool users | unknown: normally 0 bytes; not measured | unknown, same | no |
| `rdma.c:488` | `dev_fallback`, raw `fprintf` | `resolve_mu` | any RDMA connection setup | unknown: once per local address per process | unknown: a restarted process resolves again, on hosts that need the fallback | no |
| `kv_seg.c:431` | `kv_seg_open`, raw `fprintf` | `l->mu`, `h->mu` (inline compaction only, when the compactor thread failed to start) | pump | no: needs an `open()` error other than ENOENT | no, same, also during an import step | no |
| `kv_seg.c:517` | `kv_seg_open`, raw `fprintf` | same | pump | no: needs an unreadable last block | no, same | no |
| `meta/txn.c:440`, `445`, `446` | `efs_txn_prepare_excl`, raw `fprintf`, only with `EFS_TXN_TRACE_STALE=1` | `h->mu` (apply) | pump | unknown: needs a stale expected version at apply | unknown: catch-up applies the same entries, refused ones included | no |
| `kv_lsm_internal.h:393` | `lsm_lock`, raw `fprintf` then `abort()` | caller's, can be `h->mu` | any KV writer | no: programming error | no | no |

## Table 2: on the pump, heartbeat or finisher threads

No separate apply thread was found: `host_apply` runs inside `efs_raft_*` calls under `h->mu`, mostly on the pump.

| file:line | function, call | lock | thread | dies | returns | start/stop only |
|---|---|---|---|---|---|---|
| `raft_host.c:10497` | `host_silent_log` (as above) | `h->mu` | pump | devel yes; here no block | devel yes; here no block | no |
| `kv_seg.c:431`, `517` | `kv_seg_open` (as above) | `l->mu`, `h->mu` | pump | no | no | no |
| `kv_lsm_internal.h:393` | `lsm_lock` (as above) | caller's | pump | no | no | no |
| `meta/txn.c:440`, `445`, `446` | `efs_txn_prepare_excl` (as above, trace on) | `h->mu` | pump | unknown | unknown | no |
| `cluster.c:700` | `heartbeat_thread`, telemetry critical when any GC error counter is nonzero | none | heartbeat | unknown: a GC command failing NOT_PRIMARY bumps a counter (`raft_host.c:11551`, `23811`); not shown that a death causes one. Once set, printed every 15 s | unknown: counters already set keep printing; a restarted process starts at 0 | no |
| `efsd.c:1140` | `efsd_malloc_trim`, raw `fprintf` (its "startup" comment is wrong) | none | heartbeat | unknown: only when a trim takes over 100 ms | unknown, same | no |
| `network.c:602`, `606`, `607` | `efs_conn_destroy` (as above) | none or `p->lock` | heartbeat, finisher (not traced) | yes, with the trace on | yes, with the trace on | no |
| `rdma.c:1322` | `efs_rdma_conn_destroy` (as above) | none or `p->lock` | heartbeat, finisher | unknown | unknown | no |
| `rdma.c:488` | `dev_fallback` (as above) | `resolve_mu` | heartbeat, finisher | unknown | unknown | no |

The raft sender (`raft_host.c:1578`, the send-failure path) and the inbound `conn_thread` (`efsd.c:729`) also reach
the two connection rows, with no lock.

## Serving-time prints under no serving lock, on other threads

| file:line | function, call | thread | dies | returns | start/stop only |
|---|---|---|---|---|---|
| `cluster.c:195`, `844` | join and rejoin, `printf` (stdout) | rejoin | no | yes, on the returning member | no |
| `store.c:3924`, `3927`, `3930` | `server_rejoin_cluster`, `printf` | rejoin | no | yes, same | no |
| `store.c:3933` | same, raw `fprintf` | rejoin | no | yes, when no persisted peer answers | no |
| `efsd.c:2061` | `main`, unconditional `printf` of the "listening" line, pump and heartbeat already running, before `accept` | main | no | yes (stdout): every restart; effect of blocking here not determined | yes |
| `efsd.c:2035` | `main`, `fprintf` when recovery cannot start | main | no | yes, only on that failure | yes |
| `kv_compact.c:123` | flush finish join failure, `fprintf` then `abort()` | KV flusher | no | no | no |
| `efsd.c:55`, `80` | fatal-signal handler, writes to fd 2 | the crashing one | no | no | no: any crash; a full pipe keeps the process from exiting |

## The return paths walked

| path | prints found |
|---|---|
| Restart of the member | start-only prints in `efsd.c`, `storage_roots.c`, `store.c`, KV open (`kv_lsm.c`, `kv_seg.c:517`) and raft host start. A full pipe there holds the restart. `efsd.c:2035` and `2061` are in the third table |
| Rejoin | the rejoin-thread rows above |
| Log catch-up, voter coming back | `host_silent_log` on the leader |
| Snapshot send: `host_snap_open` (pump), export (GC thread), chunk read | only `kv_seg_open` failures: every export opens each segment file (`vx_open`), on the GC thread; `l->mu` is released before the opens |
| Snapshot receive and import: `host_snap_chunk` and import steps (pump), import pass (GC thread) | telemetry `(0)` only, plus the same `kv_seg_open` failures in the local export (opened with `import_block` raised, which holds off that group's applies) and the inline-compaction and `lsm_lock` rows |
| Reconnect | the `efs_conn_destroy`, `efs_rdma_conn_destroy` and `dev_fallback` rows |
| Recovery after an unclean stop | its raw prints are `#if EFS_FAULTS` only |

## Not determined

- Whether `rdma.c:1322` is ever critical after a peer death or return.
- Whether a death sets a GC error counter (`cluster.c:700`).
- Whether a caller further up than the immediate ones holds `h->mu` over a connection get or destroy.
- Which of the finisher, GC and packer threads destroy a connection when a peer dies.
- Which non-pump thread can apply through `efs_raft_durable` (`raft_host.c:6875`).
- Function-pointer hops (raft callbacks, `kv->ops`) were followed by hand only on the snapshot paths.
- The bodies of `snap_import_poll`, `snap_import_settle`, `snap_import_failed` and the KV view export were not read
  through; for them this relies on the site list.
- Prints inside libraries (libibverbs, librdmacm, glibc) are not covered.
