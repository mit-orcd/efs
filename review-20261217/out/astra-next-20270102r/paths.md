# Package R · Retained evidence

Local root on the Mac is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr`. The measurement directory contains the scripts and logs. Report mirrors are in `pages/`. The only repository outputs are these five requested Markdown files. No commits.

## R1

- fcstor012 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-base-fcstor012-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-base-fcstor012-20270102r`) contains the private tree, index, `efsd`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/base`.
- fstor007 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-plain-fstor007-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-plain-fstor007-20270102r`) contains the private tree, index, `efs-fuse`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/plain`.
- fstor007 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r1a-fstor007-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r1a-fstor007-20270102r`) contains the private tree, index, `efs-fuse`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a`.
- fstor007 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r1b-fstor007-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r1b-fstor007-20270102r`) contains the private tree, index, `efs-fuse`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b`.

### R1A · TCP 26610–26612 and control 26613

- fcstor012 · `/data1/06/astra-r-r1a-20270102r`, stores `/data1/06/astra-r-r1a-20270102r/n1`, `/data1/06/astra-r-r1a-20270102r/n2`, `/data1/06/astra-r-r1a-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-base-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r1a-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r1a-20270102r-measured`. Client binary from `astra-r-build-r1a-fstor007-20270102r`.
- Screen names were `astra-r-r1a-20270102r-server` and `astra-r-r1a-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

### R1B · TCP 26614–26616 and control 26617

- fcstor012 · `/data1/08/astra-r-r1b-20270102r`, stores `/data1/08/astra-r-r1b-20270102r/n1`, `/data1/08/astra-r-r1b-20270102r/n2`, `/data1/08/astra-r-r1b-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-base-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r1b-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r1b-20270102r-measured`. Client binary from `astra-r-build-r1b-fstor007-20270102r`.
- Screen names were `astra-r-r1b-20270102r-server` and `astra-r-r1b-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

For both R1 cells, `measured.fuse.log`, the 24 sets of `writer-*.csv`, `writer-*.report.json`, `errors-*.csv`, `completed-*.bin`, `opens-*.bin`, `stat-*.bin` and `rename-*.bin` remain in the fstor007 run directories and under the Mac `final/client` directories. The test namespace retains each `writer-00` through `writer-23` with their `batch-00000` and later batches. Each Mac cell has `analysis.log`, `snapshots.csv`, `trims.csv`, `retries.csv`, `allocations-failed.csv` and `summary.json`. See `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/run1.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1-findings.txt` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/releases.log`.

## R2

- fcstor012 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r2a-fcstor012-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r2a-fcstor012-20270102r`) contains the private tree, index, `efsd`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a`.
- fcstor012 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r2b-fcstor012-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r2b-fcstor012-20270102r`) contains the private tree, index, `efsd`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b`.
- fcstor012 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r2c-fcstor012-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r2c-fcstor012-20270102r`) contains the private tree, index, `efsd`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c`.
- fcstor012 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r2d-fcstor012-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r2d-fcstor012-20270102r`) contains the private tree, index, `efsd`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d`.
- fcstor012 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r2e-fcstor012-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r2e-fcstor012-20270102r`) contains the private tree, index, `efsd`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e`.

### R2A · TCP 26626–26628 and control 26629

- fcstor012 · `/data1/06/astra-r-r2a-20270102r`, stores `/data1/06/astra-r-r2a-20270102r/n1`, `/data1/06/astra-r-r2a-20270102r/n2`, `/data1/06/astra-r-r2a-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r2a-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r2a-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r2a-20270102r-prepare`, `/data1/efs/mounts/astra-r-r2a-20270102r-t4-m0`, `/data1/efs/mounts/astra-r-r2a-20270102r-t4-m1`, `/data1/efs/mounts/astra-r-r2a-20270102r-t4-m2`, `/data1/efs/mounts/astra-r-r2a-20270102r-t4-m3`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r2a-20270102r-server` and `astra-r-r2a-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

### R2B · TCP 26634–26636 and control 26637

- fcstor012 · `/data1/08/astra-r-r2b-20270102r`, stores `/data1/08/astra-r-r2b-20270102r/n1`, `/data1/08/astra-r-r2b-20270102r/n2`, `/data1/08/astra-r-r2b-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r2b-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r2b-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r2b-20270102r-prepare`, `/data1/efs/mounts/astra-r-r2b-20270102r-t4-m0`, `/data1/efs/mounts/astra-r-r2b-20270102r-t4-m1`, `/data1/efs/mounts/astra-r-r2b-20270102r-t4-m2`, `/data1/efs/mounts/astra-r-r2b-20270102r-t4-m3`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r2b-20270102r-server` and `astra-r-r2b-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

### R2C · TCP 26642–26644 and control 26645

- fcstor012 · `/data1/06/astra-r-r2c-20270102r`, stores `/data1/06/astra-r-r2c-20270102r/n1`, `/data1/06/astra-r-r2c-20270102r/n2`, `/data1/06/astra-r-r2c-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r2c-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r2c-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r2c-20270102r-prepare`, `/data1/efs/mounts/astra-r-r2c-20270102r-t4-m0`, `/data1/efs/mounts/astra-r-r2c-20270102r-t4-m1`, `/data1/efs/mounts/astra-r-r2c-20270102r-t4-m2`, `/data1/efs/mounts/astra-r-r2c-20270102r-t4-m3`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r2c-20270102r-server` and `astra-r-r2c-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

### R2D · TCP 26650–26652 and control 26653

- fcstor012 · `/data1/08/astra-r-r2d-20270102r`, stores `/data1/08/astra-r-r2d-20270102r/n1`, `/data1/08/astra-r-r2d-20270102r/n2`, `/data1/08/astra-r-r2d-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r2d-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r2d-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r2d-20270102r-prepare`, `/data1/efs/mounts/astra-r-r2d-20270102r-t4-m0`, `/data1/efs/mounts/astra-r-r2d-20270102r-t4-m1`, `/data1/efs/mounts/astra-r-r2d-20270102r-t4-m2`, `/data1/efs/mounts/astra-r-r2d-20270102r-t4-m3`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r2d-20270102r-server` and `astra-r-r2d-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

### R2E · TCP 26658–26660 and control 26661

- fcstor012 · `/data1/06/astra-r-r2e-20270102r`, stores `/data1/06/astra-r-r2e-20270102r/n1`, `/data1/06/astra-r-r2e-20270102r/n2`, `/data1/06/astra-r-r2e-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r2e-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r2e-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r2e-20270102r-prepare`, `/data1/efs/mounts/astra-r-r2e-20270102r-t4-m0`, `/data1/efs/mounts/astra-r-r2e-20270102r-t4-m1`, `/data1/efs/mounts/astra-r-r2e-20270102r-t4-m2`, `/data1/efs/mounts/astra-r-r2e-20270102r-t4-m3`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r2e-20270102r-server` and `astra-r-r2e-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

### R2F · TCP 26666–26668 and control 26669

- fcstor012 · `/data1/08/astra-r-r2f-20270102r`, stores `/data1/08/astra-r-r2f-20270102r/n1`, `/data1/08/astra-r-r2f-20270102r/n2`, `/data1/08/astra-r-r2f-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r2e-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r2f-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r2f-20270102r-prepare`, `/data1/efs/mounts/astra-r-r2f-20270102r-t4-m0`, `/data1/efs/mounts/astra-r-r2f-20270102r-t4-m1`, `/data1/efs/mounts/astra-r-r2f-20270102r-t4-m2`, `/data1/efs/mounts/astra-r-r2f-20270102r-t4-m3`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r2f-20270102r-server` and `astra-r-r2f-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

The six server run directories contain `start-n1.steps`, `start-n2.steps` and `start-n3.steps`. Each client run directory has `writers`, `timing.so`, the corresponding sources and `t4-m0` through `t4-m3` files with suffixes `.pairs`, `.times.bin`, `.callbacks.bin` and `.joins.bin`. In the test namespace each mount index has writer directories d0 through d11. The Mac cell directories also hold `analysis.log`, `delegation.csv`, `received.csv`, `matched.csv`, `occupancy.csv` and `summary.json`. See `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/map-r2.csv`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/build2.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/run2.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/selection.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/winner`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/collect2.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/compare2.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2-cells.csv` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/releases.log`. The retained mount binary comes from the R1 plain build. `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2-findings.txt` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2-detail.txt` contain the interpretation.

## R3

- fcstor012 · `/home/erbmi1/orcd/scratch/efs/astra-r-build-r3-fcstor012-20270102r` (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-r-build-r3-fcstor012-20270102r`) contains the private tree, index, `efsd`, `efs-mgmt`, build log, exit code, `diffstat.txt` and `applied.diff`. The build screen used the same name as the directory. Mac logs and build scripts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3`.

### R3A · TCP 26674–26676 and control 26677

- fcstor012 · `/data1/06/astra-r-r3a-20270102r`, stores `/data1/06/astra-r-r3a-20270102r/n1`, `/data1/06/astra-r-r3a-20270102r/n2`, `/data1/06/astra-r-r3a-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r3-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r3a-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r3a-20270102r-plain-a`, `/data1/efs/mounts/astra-r-r3a-20270102r-plain-b`, `/data1/efs/mounts/astra-r-r3a-20270102r-helper`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r3a-20270102r-server` and `astra-r-r3a-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

### R3B · TCP 26682–26684 and control 26685

- fcstor012 · `/data1/08/astra-r-r3b-20270102r`, stores `/data1/08/astra-r-r3b-20270102r/n1`, `/data1/08/astra-r-r3b-20270102r/n2`, `/data1/08/astra-r-r3b-20270102r/n3`. Member logs are `start-n1.log`, `start-n2.log` and `start-n3.log` plus corresponding `.steps` files, Raft views, process logs and `member.jsonl`. Server binary from `astra-r-build-r3-fcstor012-20270102r`.
- fstor007 · `/data1/efs/runs/astra-r-r3b-20270102r` with `results.jsonl`, PID files, mount logs, workload output and scripts. Detached directories are `/data1/efs/mounts/astra-r-r3b-20270102r-plain-a`, `/data1/efs/mounts/astra-r-r3b-20270102r-plain-b`, `/data1/efs/mounts/astra-r-r3b-20270102r-helper`. Client binary from `astra-r-build-plain-fstor007-20270102r`.
- Screen names were `astra-r-r3b-20270102r-server` and `astra-r-r3b-20270102r-client`. On the Mac `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b` has `start.log`, `watch.log`, `stopped.log`, `gather.log`, `leaders-final.csv` and both `final/client` and `final/server`. Their `inventory.json` files list the exact files on each host with byte lengths.

For each cell, fcstor012 has `start-n1.apply`, `start-n2.apply` and `start-n3.apply` beside the `.steps` files. On fstor007 the run directories hold `directory`, `timing.so`, sources, `fill.ops`, the cell’s `dirs1.ops` or `dirs12.ops` and `.callbacks.bin` and `.times.bin` for that run. The retained test namespace has d01 through d17. The Mac directories `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b` contain `fill.csv`, `linked.csv`, `late-replies.csv`, `stage-us.csv`, `statistics-us.csv`, `summary.json`, `full-seconds.csv`, `apply-summary.json`, `analysis.log` and `windows.log`. Also retained are `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/map-r3.csv`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/build3.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/run3.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/collect3.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/releases.log`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3-findings.txt`, `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3-detail.txt` and `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/verify.log`.

## Mac scripts and diffs

The pinned Git archive is in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/orig`. Tracker receipts are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/ledger`. The run directories below retain the launch and collection transcripts, SHA-256 checks, per-host inventories, data files, analysis output and shutdown checks. The original remote C and Python files are also embedded in the corresponding stage scripts. Earlier Q material used to prepare or compare measurements remains under `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextq`. No files were removed from either host.

- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/apply_timer.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/base-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/base-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/book.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/budget.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/build.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/build2.sh`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/buildgen.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/cluster.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/cluster_r12.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/collect2.sh`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/collect3.sh`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/common.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/compare2.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/decode.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/directory.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/gather.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/launch.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/layout.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/make1.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/make2.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/make3.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/measure.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/member.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/plain-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/plain-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/plan.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-base`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-plain`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r1a`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r1b`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r2a`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r2b`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r2c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r2d`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r2e`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/pre-r3`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/prep1.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/prep2.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/prep3.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/q1keep.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3-applied.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3-instrument.diff`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/rate2.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/read1.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/read2.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/read3.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/release.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/remap.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/remote.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/report1.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/report2.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/report3.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/run1.sh`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/run2.sh`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/run3.sh`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/session.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/track.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/treecheck`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/verify.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/watch.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/windows.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/wire.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/writers.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/base/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/base/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/plain/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/plain/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1a/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r1b/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2a/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2b/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2c/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2d/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2e/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r2f/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3/build`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3/buildstate`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/cluster.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/stage-us.csv`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3a/workload.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/check-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/check-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/cluster.py`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/go-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/go-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/read-final-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/read-final-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/stage-client`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/stage-server`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/stage-us.csv`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/timing.c`
- `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextr/r3b/workload.py`
