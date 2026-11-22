# Devel soak client memory: observed pressure, cause OPEN

Purpose: preserve bounded memory evidence relevant to the unresolved POSIX
timeouts. **Pressure observed; leak and per-timeout causality NOT ESTABLISHED.**
No product fix, deployment, allocator setting or guard change is made here.

Run: `mac-continuous-devel-24h-20261121-01`, source/harness
`5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`. Three existing ARM64 Linux VMs,
TCP, two groups, 2GiB/member, clients/workloads on efs1/efs2 and coverage on efs1.
Normal coverage uses mount-a/client-a. Node cap512MiB; client/workload/coverage
cap250MiB. Disk/memory guards and90s lease unchanged. Full24h verdict pending;
this evidence covers selected observations around2026-11-22T02:58–03:34UTC.

## Read-only observations

All10 manifest-owned units active/running with unchanged PIDs, no restarts or
OOM kills at the sampled boundaries. MemorySwapMax was infinity; swap was
available. These are observations of the existing configuration, not a proposed
limit change.

- efs1/client-a cgroup swap488427520B at02:58:03UTC. Over the next275.5s,
  swap increased135168B, memory.events `max` increased5170 and
  `sock_throttled` increased260. No OOM/restart delta. These counters do not
  measure failure counts, blocked duration, or bytes allocated.
- At03:23, cgroup MemoryCurrent261214208B and swap490430464B. MainPID2128860
  was the Python supervisor, **not FUSE**. Its small RSS must not be used as
  product RSS. Owned child2128866, executable under this run's bin/efs-fuse,
  had132 total threads, RssAnon248140KiB and VmSwap472120KiB.
- At03:33:58, a numeric-only scan of client-a.log and client-a.previous.log
  (under2MiB total) found136 `dcache-pressure` records. The last three retained
  records had backing335544320B (320MiB), live296747008/274071552/264634368B,
  reserved0 and metadata around0.64MiB. These rotated records are not a full
  history or instantaneous readings and lack case-aligned timestamps here.

Compact external receipts, under the local run directory
`/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01`:
`unit-health-latest.json`, `client-memory-latest.json`,
`client-budget-log-summary.json`. Latest files are bounded/replaced; baseline
and deltas are retained in repair-state.json. No process memory contents or
payloads were collected. No generated stores/builds/fixtures were created.

## Exact-source interpretation

`src/client/bufpool.c:59` defaults to256MiB hard +64MiB drain +64MiB read
headroom. `efs_buf_budget_stats` reports their384MiB combined body ceiling.
The verified process had none of the three corresponding environment overrides.
This exceeds its250MiB resident cgroup cap; swapping is possible without a leak.
Other allocations are outside that body budget. It does not prove all budgets
are filled, explain the entire process footprint, or attribute a timeout.

`bufpool.c:239` deliberately registers slabs for process lifetime. Freeing a
slab-backed body lowers live charge and returns it to the free list; it does not
release slab backing. Heap-backed buffers instead decrement heap charge and
free. Existing allocator tests check accounting/ceilings, not a resident target.
Do not add speculative slab release without proving registration and ownership.

`efs_fuse/main.c:606` already caps glibc arenas at4 and fixes its mmap threshold
at128KiB. A separate Python diagnostic's arena-cap issue is not product evidence.
Source FUSE loop defaults32max/8idle;132 total process threads include other
workers and do not prove that FUSE's worker limit failed. K150 describes server
receipt rows, not this client-memory observation.

## Reproduction and next gate

Using this run's run.json, query only its exact units with `systemctl show` for
Id,MainPID,ControlGroup,ActiveState,NRestarts,MemoryCurrent,MemoryMax,
MemorySwapCurrent. Read memory.events in the returned cgroup; compare same-PID
samples. Enumerate that cgroup's cgroup.procs (bounded16), verify each executable
path, then read only Name,VmRSS,RssAnon,RssFile,VmSwap,VmSize,Threads from status.
Never infer the child from MainPID alone. Inspect only the three whitelisted
EFS_DCACHE_HARD_BYTES/DRAIN_BYTES/READ_BYTES overrides, suppressing other env.
Scan at most2MiB per owned rotated client log; retain only numeric budget rows.
These read-only checks need no live configuration changes.

The next controlled diagnostic needs case-aligned live/reserved/backing and
latency/PUT observations with exact source identity and the same guards. Keep
normal and observer-enabled outcomes separate. No enlarged caps, swapped-in
builds, or retrospective PASS claim is justified by these observations.
