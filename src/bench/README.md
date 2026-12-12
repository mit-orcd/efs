# src/bench/ — bench — local benchmarks

## Files

- `bench_local.c/.h` — local storage benchmarks, no daemon or network.
- `io_bench.c/.h` — independent raw-file I/O driver.
- `blake3_bench.c/.h` — multi-threaded BLAKE3 microbench.
- `storage_principles.c/.h` — finite EFS-shaped file I/O experiments; no production engine calls.
- `efs_kv_bench.c` — `make efs-kv-bench`: the metadata KV store alone (no daemon, Raft or network); flags below. It links
  `kv_model.c/.h` (`--model efsd`), `kv_scale_load.c` (`--mode bulk`, `--export`, subcommand `load`), and `kv_scale_bench.c`
  (`--ops`, subcommand `bench`), with the shared plan in `kv_scale.h`. Scripts of the recorded runs: `scripts/evidence/kv-scale/`.
- `latency.h` — exact integer latency counting; `perf_control.h` — perf control helpers (state not stated).

### efs-kv-bench flags

`efs-kv-bench --path DIR [options] PHASE...` runs the phases in the order given; options apply to the phases after them; counts
take `K`, `M` or `B`. It writes `DIR.state` (what was added and deleted) and `DIR.kvlog` (the store's own messages) beside `DIR`.

| Flag | Meaning |
|---|---|
| `--add-entries N` | create N more files through `meta_apply`; where is set by `--order` |
| `--read-random-entries N` | lookup and getattr of N random files |
| `--edit-random-entries N` | lookup and chmod of N random files |
| `--delete-random-entries N` | unlink N random files; a pick already deleted counts as a miss |
| `--ops LIST` | `lookup,getattr,create,unlink,mkdir,rename,readdir_small,readdir_big,pub_new,pub_append,chunkmap,setattr,truncate,...`, on a store built by one `--add-entries` |
| `--export PREFIX` | snapshot export of both groups to `PREFIX.g0` and `PREFIX.g2` |
| `--model efsd` | the store as one member uses it, for `--seconds` (below) |
| `--adopt FILES` | write `DIR.state` for a store built by `efs-kv-bench load` with FILES files (give `--big-dirs` first) |
| `--threads N` | default 1: one writer applying as `efsd` does (the table below: per entry room, begin, apply, end; one WAL fsync per batch, on a second thread). N > 1: N writers through the store's locks, each operation durable on return; **not how efsd writes**. Apply-path writers split directories by shard |
| `--mode real\|bulk` | how `--add-entries` fills an empty `--path`: apply functions (default) or segments written directly, same rows |
| `--big-dirs N` | directories of exactly 1,000,000 files |
| `--raw` | put/get/del of 128-byte values on synthetic keys, no apply code |
| `--nosync` | no WAL fsync (control arm) |
| `--settle S` | after a writing phase, wait until merges are quiet for S seconds (3) |
| `--seed N` | pick the same random entries again (default: the time) |
| `--profile[=S]` | `perf record` S seconds (default 30) from the middle of each phase |
| `--readers N` | model: reader threads (16) |
| `--seconds S` | model: length of a run (30) |
| `--apply-rate max\|0\|N` | model: creates/s offered to the applier (`max`); 0 is idle |
| `--apply-batch N` | most entries per applier cycle (32) |
| `--order load\|random\|interleaved=M` | where creates go: `load`, new directories of 1..1000 files one after another (default for `--add-entries`; in `--model` it is one directory); `random`, existing directories; `interleaved=M`, M new directories in turn (model default 256). Files added in the last two orders are not picked by later phases |
| `--export-every N` | model: creates between whole-group exports (5M); 0 none; 1 back to back |

#### --model efsd: what it copies, and what it leaves out

| Model | Source (`src/server/raft_host.c` unless named) |
|---|---|
| One applier thread: per entry `apply_room(0)`, `efs_kv_lsm_apply_begin`, the create, `apply_end` with a cursor row | `host_apply` |
| A cycle takes what has arrived, up to `--apply-batch`, under one `sync_hold` | `host_pump`; `src/raft/raft.c` `apply_committed` drains all committed, so the batch follows the load. Recorded: 19–31 applies per cycle (`docs/status/2026-10/w159-fixture-posix-timeouts-20261025.md`), 40 leader / 256 follower (`host_pump` comment) |
| The hold is detached; another thread runs `efs_kv_lsm_sync_prefix` on the newest prefix | `host_pump`, `host_kv_dispatch` |
| A third thread exports one group from a pinned view; the groups alternate | `host_maybe_snapshot`, `host_snap_export_pass`; production window 512 MiB of commands per group (`EFS_RAFT_SNAP_BYTES`), here counted as creates |
| Reader threads call lookup + getattr, and list a directory every 64th time, with no lock of the server's | `server_raft_host_getattr`, `host_lookup_once` |

Left out: the Raft log fsync that gates each apply, the read-index wait (a reader starts as if admitted), forwarding, the network,
the per-connection handler, the GC thread's reclaim and packing passes, chunk rows, and any second group's own log.
`LOCK` lines are time waited on the store's mutexes and view lock, by calling function, from link-time wrappers; condition-variable
waits are not in them. `MCPU rest_flush_compaction` is process CPU not spent by the named threads.

## Contract

- No production contract; benchmarks must not change production checksum policy ([`io_bench.c`](io_bench.c)).
- Evidence from benchmarks follows [AGENTS.md](../../AGENTS.md) rules.

## Calls

- May call: `kv/`, `raft/`, `server/store`, `common/` (observed private include `server/server_internal.h`).
- Called by: `client/efs_bench.c`, tests.

## Tests

Select the catalogue rows ([tests/budgets.tsv](../../tests/budgets.tsv), column `subsystem`) and print their commands (add `--run` to execute after `make all`):

- `python3 scripts/tests_for.py bench`
- `python3 scripts/tests_for.py bench/bench_local`
- `python3 scripts/tests_for.py bench/latency`

## Open findings

- none: no open K row or W item names this directory (checked `alpha-1.0-2plus1-checklist.md` and `work-queue.md`).
