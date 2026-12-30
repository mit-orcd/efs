# D173 metadata engine measurements, Dec 30

**PASS for empty-file creation and verification on the three test VMs.**
The old loader refused capacity 1,000. The general benchmark stalled at
8,192 files when its data-report queue filled. Both now create 10,000
empty files and finish. The general run also looked up all 10,000 names
and returned all entries in 40 directory pages. No member code changed.

## Results

One run per row. Three arm64 Linux VMs sharing a Mac, 1,944 MiB RAM each,
TCP, two Raft groups with three voters each. The client ran with the leader
of both groups. All members used their own /data1. No mounts, fragment
storage, data quota or file data. All three members matched on both
groups' per-kind digests at the same applied indices after 30 seconds idle.

| Work | Workers | Rate | Observation |
|---|---:|---:|---|
| Empty fill | 4 | 70.4 files/s | 142.057 s, 10,000 distinct planned names |
| Empty fill | 16 | 245.5 files/s | 40.730 s, 10,000 distinct planned names |
| General create | 4 | 69.6 files/s | median 56.212 ms, p99 99.574 ms |
| Direct lookup | 1 | 2,735/s | median 0.354 ms, p99 0.578 ms |
| Direct lookup | 32 | 32,222/s | median 0.964 ms, p99 1.755 ms |
| Local synchronous KV put | 1 | 210.9/s | 1,055 keys, median 4.671 ms |
| Local Raft append | 1 | 210.5 entries/s | median 4.127 ms |
| Local Raft append, batches of 32 | 1 | 3,259.4 entries/s | median 9.791 ms per batch |

**Investigate durable batching first.** At four writers the last periodic
client sample spent 56.754 ms per CREATE receiving the reply, 0.046 ms
sending and 0.0025 ms acquiring a connection. The leader used 0.139 cores.
During a 30 s trace there were 1,438 complete Raft log fdatasync calls
(median 17.05 ms) and 1,400 KV log calls (median 16.47 ms). At least one
was active for 29.13 s. They overlapped for 27.42 s. These durations
cannot be added to estimate the latency of one create.

At 16 writers, leader CPU averaged 0.198 cores. Raft sync time remained
similar (median 16.69 ms, 668 complete calls in 15 s). Apply rate divided
by Raft sync rate rose from approximately 1.51 to 5.38. This is an
estimate of entries per sync. The two groups advanced 2,279 entries in
31.394 s and 3,893 in 16.260 s. These brackets extend beyond the traces
and include background work. Measure actual coverage per durable prefix
and the wait for quorum before proposing a change. Directory placement,
compaction, logging and shared virtual storage limit the comparison.
Local append throughput does not predict replicated create throughput.

## Reproduce on a test cluster

Use the [metadata-only setup](../../using/metadata-only-cluster.md).
The members ran `7bda96a88c8dcd7b65858bdf031b5e9f8768fb30`. Build
`efs-bench` with the default optimized flags using `make -j2 efs-bench`.
The four-worker tests ran `3966814f7679a8d70fcdf0c98f24434a02628010`.
The isolated run, lookups and 16-worker run used
`6a2dad324e574eaa115bd15f35281ec0174c5f0c`, which adds local retention.
Set A to the first member's IPv4 endpoint. Use a new namespace for these
batches and a separate empty scratch directory D on its data disk.

```sh
export EFS_TRANSPORT=tcp
EFS_RPC_PROF=1 timeout 435 ./efs-bench --meta-fill "$A" 1000 0 10000 4
timeout 60 ./efs-bench --meta-fill "$A" 1000 0 10000 0
timeout 480 python3 tests/live/d173_bench_empty.py "$A"
timeout 90 ./efs-bench --bench meta --meta-storage "$D" --time 5 --skip-ceiling --keep
printf '\n' | timeout 180 ./efs-bench --meta-fill-read "$A" 1000 10000 1 lookup
printf '\n' | timeout 180 ./efs-bench --meta-fill-read "$A" 1000 10000 32 lookup
EFS_RPC_PROF=1 timeout 300 ./efs-bench --meta-fill "$A" 1000 10000 10000 16
timeout 30 ./efs-bench --meta-fill "$A" 1000 10000 10000 0
```

Expect ten `plan ok` lines per fill or verification, zero failed phases
and the local Raft last index equal to the number of successful appends.
Lookups run for 60 seconds per case. Leave all directories and logs intact.

During each fill, use the verified member PID P on each VM, an unused
output prefix L and 30 or 15 seconds T respectively. Bracket both captures
with `efs-mgmt raft-status` and process CPU ticks from `/proc/$P/stat`.

```sh
perf record -BN -p "$P" -e cpu-clock -F 249 -g -o "$L.cpu" -- sleep "$T" &
cpu=$!
perf record -BN -p "$P" -e syscalls:sys_enter_fdatasync,syscalls:sys_exit_fdatasync,syscalls:sys_enter_fsync,syscalls:sys_exit_fsync,syscalls:sys_enter_pwrite64,syscalls:sys_exit_pwrite64 -o "$L.sync" -- sleep "$T"
wait "$cpu"
perf script -i "$L.sync" -F trace:tid,time,event,trace --ns
```

Pair syscall entries and exits by thread and syscall. Exclude unmatched
boundaries and take the union of overlapping intervals. Identify log
descriptors from the member's open files. The captures and
`profiles.sha` are under `/data1/efs/runs/astra-meta-efs/engine-20261230` on
efs1, efs2 and efs3. The first leader syscall trace SHA-256 is
`3e55ee27ded23a2d51164667b95ef4e4b751d07d56a1b1ed06e8c91b75ef0ba5`.
Full release, mount, file-data and physical-host tests remain NOTRUN.
