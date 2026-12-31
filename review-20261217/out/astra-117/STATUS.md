| Note | State (changed, shown by a test and stopped, taken out by its count, not shown on 1.0.4, observed, NOTRUN) | What a program saw before and after | Commits | Host, transport |
|---|---|---|---|---|
| K564 | changed | 12 stale inode sizes → 0 in 20 cases. 64 ftruncate successes and 2,506 stat samples. TSan and ASan 8/8 each. Two unit command failures below. | d2921781e4, 999ef839e0, 61c33d05cc, 270730b177, f4976b31a1bb, 11507caf79 | Mac, fcstor006 TCP |
| K413 | shown by a test and stopped | QUOTA after 3 admits, member 6 untried. A silent retry and an explicit full reply both set the mark. Inner helper outside scope. | e3457b901400 | Mac, unit |
| K570 | changed | 2,000 → 1 entry for existence, all four cursor counts unchanged. Eight writers synced 256 MiB, verified by another mount. 150 unit commands, TSan 56 and ASan 57 passed. | 15652685dfde, dbfb8365893f | Mac, fcstor006 TCP |
| K553 | shown by a test and stopped | Unit captured 48 bytes and failed with INVAL. After 65,536 creates, mkdir and touch succeeded. Requested edit requires stored key kind 70. | 78b9d5c9cc15 | fcstor006 TCP |
| K556 | observed | Kernel. B create waited 29.005 s, reached B after the EIO reply. Other directory and other mount ≤8 ms. Two stats EIO after 30 and 60 s. | — | fcstor006 TCP |
| K686 | observed | Full, peer after writer unmount saw EIO on stat and open. Writer reopened and read all 4,096 bytes. With space close succeeded and both read the append. | — | fcstor006 TCP |
| K572 | shown by a test and stopped | Check-only answered recorded with zero syncs. Test exited 1. | 443258280c | fcstor006 XFS |

Release tag v1.0.4-alpha at `eb7441bb28df4ae4049e27031dc7791b52ce6124`. Package 1.0.16 finished. Worktree `/Users/mike/git/efs-wt-astra-117` on `astra/117`.

- K564 planned functions before the change — `src/client/ops.c` — `adopt_rpc_inode`.
- K570 planned functions before the change — `efs_dcache_pressure_ino` in `src/client/write.c` (split the existing walk into `efs_dcache_pressure_scan` and the ordered entry point), `fuse_write_admit_run` in `src/client/efs_fuse/write.c` for the one Boolean call. Leave all ordered calls untouched.

## Host paths

- fcstor005 · `~/orcd/scratch/efs/a117-564/` (preflight script, summary and exit), `~/orcd/scratch/efs/efs-src.git` at `src/f4976b31a1bb-tree`. No data or mount directory created.
- fcstor006 · `~/orcd/scratch/efs/a117-564-check/` (source, run.sh, summary, build and logs), `/data1/13/a117-564-check/` (store), `/tmp/efs/mounts/a117-564-check/` (mount root), source mirror `~/orcd/scratch/efs/efs-src.git` at `src/f4976b31a1bb-tree`.
- fcstor006 · `/data1/13/a117-564-check/c-_4454aec`, `/tmp/efs/mounts/a117-564-check/.m/c/{a,b}`.
- fcstor006 · `~/orcd/scratch/efs/a117-570/` (source, run.sh, summary, build and logs), `/data1/13/a117-570/` (store), `/tmp/efs/mounts/a117-570/` (mount root), source mirror `~/orcd/scratch/efs/efs-src.git` at `src/dbfb8365893f-tree`.
- fcstor006 · `/data1/13/a117-570/c-807tohnb`, `/tmp/efs/mounts/a117-570/.m/c/{a,verify}`.
- fcstor006 · `~/orcd/scratch/efs/a117-553/` (source, run.sh, summary, build and logs), `/data1/13/a117-553/` (store), `/tmp/efs/mounts/a117-553/` (mount root), source mirror `~/orcd/scratch/efs/efs-src.git` at `src/78b9d5c9cc15-tree`.
- fcstor006 · `/data1/13/a117-553/c-ra8yx56w`, `/tmp/efs/mounts/a117-553/.m/c/a`.
- fcstor006 · `~/orcd/scratch/efs/a117-556/` (source, run.sh, summary, build and logs), `/data1/13/a117-556/` (store), `/tmp/efs/mounts/a117-556/` (mount root), source mirror `~/orcd/scratch/efs/efs-src.git` at `src/78b9d5c9cc15-tree`.
- fcstor006 · `/data1/13/a117-556/{arm2/c-6apdx_m1,arm1/c-056yn609}`, `/tmp/efs/runs/a117-556-{arm2,arm1}/c`, `/tmp/efs/mounts/a117-556/{arm2,arm1}/.m/c/{a,b,c}`.
- fcstor006 · `~/orcd/scratch/efs/a117-686/` (source, run.sh, summary, build and logs), `/data1/13/a117-686/` (store), `/tmp/efs/mounts/a117-686/` (mount root), source mirror `~/orcd/scratch/efs/efs-src.git` at `src/78b9d5c9cc15-tree`.
- fcstor006 · Under `/data1/13/a117-686/` left `unmounted/{cluster-w2utyfln,a117-686-w4xzswc6}`, `reopen/{cluster-rs6szq1u,a117-686-9aizq3qn}`, `room/{cluster-rfgda4a5,a117-686-uo1cc8h4}`. Matching per-case a117 directories under `/tmp/efs/mounts/a117-686/` hold `.m/cluster/{owner,peer}`.
- fcstor006 · `~/orcd/scratch/efs/a117-572-red/` (source, run.sh, summary, build and logs), `/data1/13/a117-572-red/` (store), `/tmp/efs/mounts/a117-572-red/` (mount root), source mirror `~/orcd/scratch/efs/efs-src.git` at `src/443258280c10-tree`.
- fcstor006 · `/data1/13/a117-572-red/a117-floor-Fz8Sg4`.
- fcstor006 · `~/orcd/scratch/efs/a117-final/` (source, run.sh, summary, build and logs), `/data1/13/a117-final/` (store), `/tmp/efs/mounts/a117-final/` (mount root), source mirror `~/orcd/scratch/efs/efs-src.git` at `src/443258280c10-tree`.
- fcstor006 · `~/orcd/scratch/efs/efs-src.git` at `src/eb7441bb28df-tree`, `~/orcd/scratch/efs/a117-final/base/` (tag) and `src/` (head).

## Checks and limitations

- Local working logs under `/Users/mike/Documents/Codex/2026-12-29/new-chat/a117`.
- K564 preflight on fcstor005 stopped before any build or test. The parent `/data1` failed the write check. On numbered hosts the volume is `/data1/13` itself. HTTP 200 release.
- fcstor006 · a117-564-check ended and released with HTTP 200.
- K564 · 16/18 additional units passed. Updated the outdated K220 mutation text. The create-error assertion passed before a temporary-directory cleanup error. See K564.md.
- fcstor006 · a117-570 ended and released with HTTP 200.
- fcstor006 · a117-553 ended and released with HTTP 200.
- K553 · Short row proved only in unit. No production edit. Last log grep found no layout message.
- fcstor006 · a117-556 ended and released with HTTP 200.
- K556 · No help mode. Arm 1 printer failed after the two stats. Used the original live snapshots and recorded headers.
- fcstor006 · a117-686 ended and released with HTTP 200.
- K686 · Peer read NOTRUN after open EIO. Writer unmounted, daemon exited −9 after its exit wait. With room the EIO did not occur. No script help mode.
- fcstor006 · a117-572-red ended and released with HTTP 200.
- fcstor006 · a117-final ended and released with HTTP 200.

## End runs

**1.0.17 is closed.** Branch `astra/117` at `443258280c107417d18c49acfc7d65a1e9d0beab`. One screen on fcstor006, 2026-12-31 01:01:34–01:33:23 UTC. Tag then head, one `make -i test` each. Both logs ended at `test_conn_fd: OK`.

| Check | v1.0.4-alpha | astra/117 |
|---|---:|---:|
| Test commands | 1,001 | 1,003 |
| Shared tests with different results | 0 | 0 |
| `python3 tests/test_k570_pressure.py` | Absent | PASS · Makefile 1095 · head.test 5000–5007 |
| `python3 tests/test_late_getattr.py` | Absent | PASS · Makefile 576 · head.test 5388–5511 |
| POSIX over TCP | — | PASS · 322 passed, 0 failed, 1 skipped |
| POSIX over RDMA | — | PASS · 322 passed, 0 failed, 1 skipped |

The comparator found no failures unique to either tree and no unexplained command difference. Both logs show one failed command, `python3 scripts/check_k_register.py`, at log lines 194–195 (Makefile 784 on tag, 785 on head). Both report the same 18 missing K numbers. The comparator counts the failure text and exit separately. Ten other commands were NOTRUN on both trees. Cluster scripts and the Valgrind header were absent. The TCP make environment left the RDMA transport test and seven segmented cases without a usable device. Both archives also printed a skip at line 190 because efs-build.sh needs a Git checkout.

The two head runs passed identity and all four POSIX gates on three members. Each passed 218 core, 5 extras, 72 two-client and 27 durability verification cases. Both skipped `mmap_write_read` with ENODEV. TCP used base ports 26000 and 26010. RDMA used mlx5_2 with 26050 and 26060. The screen ended with status 0 and no active mounts under its run root. Tracker release returned HTTP 200. Nothing was pushed or merged. No further branch commits.

### End-run paths on fcstor006

- `~/orcd/scratch/efs/efs-src.git` holds `src/eb7441bb28df-tree` and `src/443258280c10-tree`.
- `~/orcd/scratch/efs/a117-final/` resolves to `/orcd/scratch/orcd/001/erbmi1/efs/a117-final/`. It contains the two source and build trees, command logs, comparison and qualification outputs. Per-gate results are under `{tcp,rdma}-out/gates/posix-{core,extras,2client}/results.tsv` and `{tcp,rdma}-out/gates/posix-durability/verify.tsv`.
- `/data1/13/a117-final/{tcp,rdma}/w/` retains each POSIX workspace and its three member stores under `loopback/{n1,n2,n3}`. Mount directories are under `/tmp/efs/mounts/a117-final/{tcp,rdma}/w/loopback/{mnt-a,mnt-b}`.
- The following entries are relative to each named parent and include the retained unit fixtures. All run trees are left in place.

```text
~/orcd/scratch/efs/a117-final/
base
base.build
base.test
compare
exit
head.build
head.test
rdma.log
rdma-out
run.sh
src
summary
tcp.log
tcp-out
tmp
tools

/data1/13/a117-final/base/
collect-z6ookzqq
efs-control-09c4c85999be1f2f.lock
efs-control-3ce18e216fefdcd6.lock
efs-control-459353af8986302f.lock
efs-control-459353af8986302f.stop
efs-control-459354af898631e2.lock
efs-control-4e10c679fd8ba207.lock
efs-control-4e10c779fd8ba3ba.lock
efs-control-6a9ea9c1e64f8f4a.lock
efs-control-6a9eb4c1e64fa1fb.lock
efs-control-6a9eb5c1e64fa3ae.lock
efs-control-70fa802831c92483.lock
efs-control-70fa812831c92636.lock
efs-control-70fa822831c927e9.lock
efs-control-90aa3565e36ba8b0.lock
efs-control-99cd865458898cfe.lock
efs-control-99cd865458898cfe.stop
efs-control-c14066849ea956f7.lock
efs-fe-room-mn1qkd4t
efs-k102-0shh_6hn
efs-k518-bzyoxk6s
efs-k518-locks-2_lsncwp
efs-k90-zvqdzxw2
efs-lookup-eio-4goa97hk
efs-lookup-eio-gcw8vupz
efs-walhalt-CSJTia
efs-walhalt-RWTkPZ
efs-walhalt-ZuLDph
k102-keud30cn
k395dual-wx05yllm
k395shard-0g5x1yno
k396-2wxx86an
k396-room-8ueoauqx
k90-qii3cvjx
native-mismatch-247309-0-0.bin
native-mismatch-247318-0-3.bin
room-mjftiwzh
tmpoq4v0jfl
tmpq68sk9qn
tmpto2w44j3
tmpzt_r0xlf
tmpzxedf99u

/data1/13/a117-final/head/
collect-ch57b9pf
efs-control-0fd4026f7b4877ef.lock
efs-control-481694a70dd522a5.lock
efs-control-481694a70dd522a5.stop
efs-control-6bc2cccca8f1311c.lock
efs-control-6bc2cdcca8f132cf.lock
efs-control-6bc2cecca8f13482.lock
efs-control-918e875196d7427e.lock
efs-control-9484931eca3448e8.lock
efs-control-954f4be5c3cbe078.lock
efs-control-954f4ee5c3cbe591.lock
efs-control-ada83abc388b8a92.lock
efs-control-ada845bc388b9d43.lock
efs-control-ada846bc388b9ef6.lock
efs-control-afd4822a0a49bab7.lock
efs-control-d945d2a884361883.lock
efs-control-d945d2a884361883.stop
efs-control-d945d3a884361a36.lock
efs-fe-room-dxyglwhy
efs-k102-ocvfk65e
efs-k518-locks-gk3n_8qi
efs-k518-us2txxwi
efs-k90-r3mfg5wh
efs-lookup-eio-frxc6n6z
efs-lookup-eio-uosco856
efs-walhalt-8sVLkh
efs-walhalt-SqIuVw
efs-walhalt-ZQSVCb
k102-qy2031_7
k395dual-a_su5pyu
k395shard-47nurkwc
k396-pmnhs0lv
k396-room-5amisga1
k90-vh4l8w7q
native-mismatch-316792-0-0.bin
native-mismatch-316801-0-3.bin
room-lok5vn9n
tmpab3kbcf9
tmpchwxd23q
tmpizxy7ngi
tmpw2yk0xot
tmpzq35wocc

/tmp/efs/mounts/a117-final/
base
base/efs-fe-room-mn1qkd4t
base/efs-k102-0shh_6hn
base/efs-k190s-s7waryk_
base/efs-k293cells-bsulsjvs
base/efs-k38s-vgkhjnyu
base/efs-k90-zvqdzxw2
head
head/efs-fe-room-dxyglwhy
head/efs-k102-ocvfk65e
head/efs-k190s-6ia057hc
head/efs-k293cells-r7mkn42h
head/efs-k38s-9sh9tgp4
head/efs-k90-r3mfg5wh
rdma
rdma/w
tcp
tcp/w
```
