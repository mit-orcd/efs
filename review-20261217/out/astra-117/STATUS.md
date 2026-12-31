| Note | State (changed, shown by a test and stopped, taken out by its count, not shown on 1.0.4, observed, NOTRUN) | What a program saw before and after | Commits | Host, transport |
|---|---|---|---|---|
| K564 | changed | 12 stale inode sizes → 0 in 20 cases. 64 ftruncate successes and 2,506 stat samples. TSan and ASan 8/8 each. Two unit command failures below. | d2921781e4, 999ef839e0, 61c33d05cc, 270730b177, f4976b31a1bb, 11507caf79 | Mac, fcstor006 TCP |
| K413 | shown by a test and stopped | QUOTA after 3 admits, member 6 untried. A silent retry and an explicit full reply both set the mark. Inner helper outside scope. | e3457b901400 | Mac, unit |
| K570 | changed | 2,000 → 1 entry for existence, all four cursor counts unchanged. Eight writers synced 256 MiB, verified by another mount. 150 unit commands, TSan 56 and ASan 57 passed. | 15652685dfde, dbfb8365893f | Mac, fcstor006 TCP |
| K553 | shown by a test and stopped | Unit captured 48 bytes and failed with INVAL. After 65,536 creates, mkdir and touch succeeded. Requested edit requires stored key kind 70. | 78b9d5c9cc15 | fcstor006 TCP |
| K556 | observed | Kernel. B create waited 29.005 s, reached B after the EIO reply. Other directory and other mount ≤8 ms. Two stats EIO after 30 and 60 s. | — | fcstor006 TCP |
| K686 | observed | Full, peer after writer unmount saw EIO on stat and open. Writer reopened and read all 4,096 bytes. With space close succeeded and both read the append. | — | fcstor006 TCP |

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
