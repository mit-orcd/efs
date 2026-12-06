# Integrated K236 mtime investigation on Windows WSL2

## Candidate and library

The exact normal EFS source was `687c6f9cc66a11311ad6650f1cb2ff0c2f1acb1d`, fetched from the parent integration repository into private branch `investigation/mtime-current-20261206`. Its product merge is `e465e4181`. The three source lines are prior Sol evidence `d07ac3ddb`, canonical `e25da8d36`, and K236 `f922c9ee2`. The 5,695-entry EFS source archive SHA-256 is `fce2612e75e568addfdbb030c480272cefef00fdb6ec362ce508031a0ccc4c61`. No canonical branch was modified.

The reviewed integration routes mounted shared reads through K236's authoritative shared read machinery, preserves one deadline through delegation admission and read fallback, and keeps EOF/revision-checked seek under the delegation fence. It retains generic timestamp DAC and K236's compound barriers, and both mount harness argument styles. K236 remains experimental and the open review requirements remain.

The requested library is exactly upstream libfuse 3.18.3, tag commit `3dbcfce64ba0dd529cec7b94305662e7901a991b`. The private dependency recipe validated the commit. The upstream release archive was retained separately and matched the publisher's digest `bcd19582c5e30f7fe45dd86a5540e998590aa01903afc7ebcbeea6c8ac5421ee`. The compiled private `libfuse3.so.3.18.3` was `e68d1b5793ca4d2c983f5d87a2677d713d9d8f05d5f93bff250682eed8a13f53`. ELF dependency `libfuse3.so.4` resolved through the candidate's private RPATH, without a global library change. The recipe did not compile io_uring support, and the run kept the existing TCP cluster transport.

| Normal binary | SHA-256 |
| --- | --- |
| `efsd` | `5b00b3be4ff504a28ca2831ede2980424212aa860a38bfa755dcc32d0a635d47` |
| `efs-fuse` | `25e2d1cbb7e9536b0432b1e169bca7caeb30c21aba4a20b09450bdadd62ea7d9` |
| `efs-mgmt` | `a300a20bc8bb6a37733823696f74f6b0cc31597cba27c4ca3eb62616715d9e3a` |

## Preflight and historical run

Eleven Linux unit gates passed, including K167, export-root DAC, read references and deadline, sparse-seek EOF and deadline, K185, shared-read growth, own offers, shared-call table, one-request proof, C7 runner and read fencing. The old shared-growth rule was rejected by the negative control. Five live groups passed on fresh 3.18.3 stores: privileged root/remount (58 pass, four ACL skips), K236 cross-mount, K187 held growth, K188 dirty delayed flush (six files), and K195 dirty peer truncate (eight cases). Normal binaries were used for the root preflight. Fault binaries for the relevant K-gates were built from this same source, and the preflight and comparison stores were separate. Thirteen preflight FUSE processes were checked against the exact library path by PID and process start time.

The 3.17.4 preflight and control had already started at the version-change instruction. The preflight passed the same five live groups. Its control reproduced one 15-second mtime timeout, retained failed strict pwrite, and released all owned resources. There was no corresponding 3.17.4 traced cycle. Its evidence and fixtures are historical, separate from the 3.18.3 pair and unchanged EFS candidate.

## Full-context comparison method

The 3.18.3 pair ran sequentially on this WSL2 host with fresh ext4-backed stores, three owned TCP nodes, normal 2 GiB quota per node, the original leader placement routine, two 224-case basic lanes, four main mount clients, two four-worker background groups, peer, persistence, identity and the 62-case root suite and remount. The original 80 writes in 15 seconds, directory 75 seconds, persistence 60 seconds, and original outer and stop limits apply. Every tested mount, including every new remount, recorded the private library mapping and matching process incarnation. C7 is open and FAIL, and the bounded pair only exercises the default profile.

## Outcomes

| Suite (PASS / FAIL / SKIP / NOTRUN) | 3.18.3 control | 3.18.3 traced |
| --- | ---: | ---: |
| Basic A | 220 / 1 / 3 / 0 | 219 / 2 / 3 / 0 |
| Basic B | 220 / 1 / 3 / 0 | 220 / 1 / 3 / 0 |
| Identity | 27 / 0 / 0 / 2 | 27 / 0 / 0 / 2 |
| Peer | 72 / 0 / 0 / 0 | 72 / 0 / 0 / 0 |
| Prepare | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 |
| Verify | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 |
| Root | 58 / 0 / 4 / 0 | 58 / 0 / 4 / 0 |
| Total | 651 / 2 / 10 / 2 | 650 / 3 / 10 / 2 |
| Background transactions | 711 pass, 0 fail | 730 pass, 0 fail |

| mtime worker | 3.18.3 control | 3.18.3 traced |
| --- | --- | --- |
| Basic A | PASS, 5.991 s | FAIL at 15 s, 15.174 s including collection |
| Basic B | PASS, 13.046 s | PASS, 11.384 s |

The historical same-source 3.17.4 control had 651 pass, three fail, nine skip and two not run. Its mtime lane A timed out at 15 seconds. The four strict pwrite failures in the 3.18.3 pair and two in the historical control remain failures. ACL, mmap and catalogue exceptions stayed visible. No additional performance cycle was run.

Both 3.18.3 cycles recorded 28 default settings samples across 14 mount lifetimes. All samples joined by PID, start ticks and mount path to a runtime libfuse receipt. Leader group 0 was on node 1, group 2 on node 2. Main lane A used node 1 and lane B node 2, with opposite-node peer mounts. Target status on ext4 showed approximately 6.5–6.7% of each node's 2 GiB quota in use. The retained status and server logs preserve storage context. They give no evidence of a full-quota stall or isolated packer contribution. Initial host load averages differed, 2.97 / 6.77 / 4.95 versus 13.99 / 12.58 / 8.36, the latter measured just after the preceding cycle. Background work and observational overhead also varied.

Both fixture cold checks and both persistence/root remount phases passed. All owned processes, mounts, tracer processes and trace instances closed. Pre/post source inventories and binary/library hashes matched. All old and new failures and stores are retained.

## Captured timeout and attribution

| Target syscall | A timeout, count and elapsed total | B pass, count and elapsed total |
| --- | ---: | ---: |
| write | 71 / 7.847 s | 81 / 4.645 s |
| openat | 71 / 3.436 s | 81 / 3.101 s |
| close | 70 / 0.114 s | 81 / 0.139 s |
| Path stat | 70 / 1.432 s | 81 / 1.073 s |
| Descriptor stat | 71 / 0.182 s | 81 / 0.189 s |

The timed-out worker completed 71 write syscalls including the setup write, without completing all 80 append/stat iterations. Its median write was 67.6 ms and its longest paired write 431 ms. The completed writes account for about 52% of its elapsed time. The normal case deadline terminated the worker after a completed write. The final phase marker cannot establish where it was blocked. Close was a small part of this integrated run's syscall total. The two cycles cannot partition library, source, host load or observer effects.

The trace used strace -D for only the original target workers, a private ftrace instance with a 2 MiB per-CPU ring, owned task filters, a monotonic clock and bounded target windows. It retained 5,781 kernel events with zero ring overrun and zero ring-reported drops. The early probe registration failed because Python append mode sought on tracefs. The corrected writer registered without seeking or truncating the command file. Two optimized server symbols, host_propose_wait and host_read_index, were unavailable. Some phase and trace endpoints are missing despite the zero-overrun counters.

Kernel trace task IDs could not be directly equated to the process IDs from procfs. The target syscall files and worker PID/incarnation receipts are direct evidence. A narrower join used mount connection, nonoverlapping syscall intervals and request unique IDs, with a real-to-monotonic calibration spread of about 7.2 µs. It identified kernel task 5454 and inode 7384 for the timed-out worker and task 5138 and inode 4258 for the passing worker. Attributed completed FLUSH pairs totaled 1.04 ms across two A requests and 0.34 ms across three B requests.

Publication IDs tied one same-file client REPORT to the server receipt per lane. The A REPORT was 22.64 ms client-side and 22.17 ms in the server receipt, with same-file resolve, open, flush and release events also present. The B REPORT was 12.00 ms client-side and 11.62 ms at the server. Neither REPORT had the complete request-end join required to assign it to a long write or close. The trace includes actual sync syscall entry/exit and Raft apply/sync-hold events. Among observable same-thread pairs, 864 fdatasyncs had a median near 2.0 ms and 30 fsyncs a median near 5.7 ms. Endpoints were missing. The fd snapshots show Raft log, KV WAL and durable-epoch files, but there is no reliable kernel-thread-to-process mapping or exact publication-to-durable-log identity for the long writes.

The largest measured syscall cost in the failure was cumulative write time, followed by open. No performance patch was made. A future authorized capture should carry the append/write request and FileID through rights admission, PUT completion, publication and the concrete Raft durable/apply boundary. C7 stays open and the branch stays private.

## Evidence and reproduction

Raw 3.18.3 receipts are at /home/mike/efs-artifacts/efs-mtime-687c6f9-lib318-wsl2, with fresh stores under /tmp/efs-687c6f9-lib318-{control,traced} and separate preflight prefixes. The 3.17.4 evidence is at /home/mike/efs-artifacts/efs-mtime-687c6f9-wsl2. The compact remote archive SHA-256 is 6f99351a32a5b5eb59fcc2168d47469d23a0f09f08d3b99ab00646a183cf77e3. Twelve packaged control and 23 packaged traced files were checked against the remote manifests. The full raw manifests remain on WSL2.

Use the checked source and existing make libfuse LIBFUSE_VERSION=3.18.3 recipe, then a fresh normal build of efsd, efs-fuse and efs-mgmt with the exact EFS Git identity. The traced driver is scripts/evidence/mtime-comparison/trace-pair.py in the evidence follow-up. As root on an owned test host, pass the exact candidate tree path, a fresh output path for runtime library receipts, then control or traced and the stock comparison --candidate, --work, --out and --as-user arguments. Use fresh work/evidence per cycle and verify closure before advancing.
