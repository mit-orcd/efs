# Retained EFS runs · December 29

The run roots below include all generated subdirectories. Each `n1`, `n2` and `n3` is a separate member store. Mount directories are detached. All paths are scoped to the runs by `erbmi1`. The binary manifest at `/home/erbmi1/orcd/scratch/efs/M1-20261228/verified/binaries.sha256` remains on shared scratch. The workload used the existing binaries under `/home/erbmi1/orcd/scratch/efs/M1-20261228/verified/156e831bb7bd/` and private libfuse 3.18.3. No new run files went to scratch.

## A1–A4 · TCP 24280–24282 · control 24283

- `fcstor012:/data1/07/astra-A-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/07/astra-A-20261229/n1/`
  - `fcstor012:/data1/07/astra-A-20261229/n2/`
  - `fcstor012:/data1/07/astra-A-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-A-20261229/` · client scripts, traces, tables and mount logs
- `fstor007:/data1/efs/mounts/astra-A-20261229-growth/` · mount PID 1725387
- `fstor007:/data1/efs/mounts/astra-A-20261229-reopen/` · mount PID 1847397
- `fstor007:/data1/efs/mounts/astra-A-20261229-setup60/` · mount PID 1848929
- `fstor007:/data1/efs/mounts/astra-A-20261229-ops-large/` · mount PID 1850643
- `fstor007:/data1/efs/mounts/astra-A-20261229-ops-small/` · mount PID 1850779

Host scripts in both primary run roots are `cluster.py`, `session.py` and `atest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/A/A/` on the Mac.

## A5 · TCP 24284–24286 · control 24287

- `fcstor012:/data1/07/astra-A5-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/07/astra-A5-20261229/n1/`
  - `fcstor012:/data1/07/astra-A5-20261229/n2/`
  - `fcstor012:/data1/07/astra-A5-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-A5-20261229/` · client scripts, traces, tables and mount logs
  - `fstor007:/data1/efs/runs/astra-A5-20261229/member/` · trace and results copied from the traced server with SHA-256 checks
- `fstor007:/data1/efs/mounts/astra-A5-20261229-leader/` · mount PID 1851235

Host scripts in both primary run roots are `cluster.py`, `session.py` and `atest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/A/A5/` on the Mac.

## B1–B4 · TCP 24260–24262 · control 24263

- `fcstor012:/data1/11/astra-B-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/11/astra-B-20261229/n1/`
  - `fcstor012:/data1/11/astra-B-20261229/n2/`
  - `fcstor012:/data1/11/astra-B-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-B-20261229/` · client scripts, traces, tables and mount logs
  - `fstor007:/data1/efs/runs/astra-B-20261229/member/` · trace and results copied from the traced server with SHA-256 checks
- `fstor007:/data1/efs/mounts/astra-B-20261229-prepare/` · mount PID 1859256
- `fstor007:/data1/efs/mounts/astra-B-20261229-b1/` · mount PID 1859289
- `fstor007:/data1/efs/mounts/astra-B-20261229-b2/` · mount PID 1859311
- `fstor007:/data1/efs/mounts/astra-B-20261229-b3/` · mount PID 1859359
- `fstor007:/data1/efs/mounts/astra-B-20261229-b4/` · mount PID 1859410

Host scripts in both primary run roots are `cluster.py`, `session.py` and `btest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/B/B/` on the Mac.

## C1 · TCP 24290–24292 · control 24293

- `fcstor012:/data1/08/astra-C1-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/08/astra-C1-20261229/n1/`
  - `fcstor012:/data1/08/astra-C1-20261229/n2/`
  - `fcstor012:/data1/08/astra-C1-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-C1-20261229/` · client scripts, traces, tables and mount logs
- `fstor007:/data1/efs/mounts/astra-C1-20261229-futex-64k/` · mount PID 1866685
- `fstor007:/data1/efs/mounts/astra-C1-20261229-futex-1m/` · mount PID 1866897
- `fstor007:/data1/efs/mounts/astra-C1-20261229-counts-64k/` · mount PID 1867129
- `fstor007:/data1/efs/mounts/astra-C1-20261229-counts-1m/` · mount PID 1867325

Host scripts in both primary run roots are `cluster.py`, `session.py` and `ctest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/C/C1/` on the Mac.

## C2 · TCP 24340–24342 · control 24343

- `fcstor012:/data1/01/astra-C2-20261229/` · server scripts, logs and stores
  - `fcstor012:/data1/01/astra-C2-20261229/n1/`
  - `fcstor012:/data1/01/astra-C2-20261229/n2/`
  - `fcstor012:/data1/01/astra-C2-20261229/n3/`
- `fcstor012:/data1/04/astra-C2-20261229/` · additional stores
  - `fcstor012:/data1/04/astra-C2-20261229/n1/`
  - `fcstor012:/data1/04/astra-C2-20261229/n2/`
  - `fcstor012:/data1/04/astra-C2-20261229/n3/`
- `fcstor012:/data1/05/astra-C2-20261229/` · additional stores
  - `fcstor012:/data1/05/astra-C2-20261229/n1/`
  - `fcstor012:/data1/05/astra-C2-20261229/n2/`
  - `fcstor012:/data1/05/astra-C2-20261229/n3/`
- `fcstor012:/data1/06/astra-C2-20261229/` · additional stores
  - `fcstor012:/data1/06/astra-C2-20261229/n1/`
  - `fcstor012:/data1/06/astra-C2-20261229/n2/`
  - `fcstor012:/data1/06/astra-C2-20261229/n3/`
- `fstor007:/data1/efs/runs/astra-C2-20261229/` · client scripts, traces, tables and mount logs
  - `fstor007:/data1/efs/runs/astra-C2-20261229/member/` · trace and results copied from the traced server with SHA-256 checks
- `fstor007:/data1/efs/mounts/astra-C2-20261229-checks/` · mount PID 1871667

Host scripts in both primary run roots are `cluster.py`, `session.py` and `ctest.py`. Staged commands, launch logs and the saved compact results are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/C/C2/` on the Mac.

## Local files

Reports and CSV files are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/`. The local driver, measurement scripts and reductions are under `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/dec29/`. The scripts archive is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/outputs/next-20261229-scripts.zip`. Its README describes the measured phases and the prerequisites for reuse.
