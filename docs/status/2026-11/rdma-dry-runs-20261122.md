# RDMA dry runs of the candidate run plan on fstor007 (Task V3, Nov 22)

**Verdict: FAIL for the dry run as a whole (0 of 4 runs passed outright), PASS for "RDMA between members on one host works". NOTRUN for the frozen-candidate gate: nothing here is evidence for a K row.** Every failure was triaged: 2 harness or build-prerequisite gaps, 1 load-sensitive gate, 1 known-family RDMA-only defect, 1 new defect found (not RDMA specific), 1 host limit.

- **Purpose and gate:** dry-run the RDMA rows CR3, CR6, CR9 and OR of the [candidate run plan](candidate-run-plan-20261121.md) (decision D48: 3, 6 and 9 members) on today's devel, to find harness problems and new defects before the freeze.
- **Tested source:** devel `65cc5b54f10ae423391571d3703ebe5f83059b4c`, built from `git archive` (without `graphify-out`, `results`, `docs/reviews`) with `make -j16 all efsd` and `EFS_GIT_ID` set to that commit, `EFS_GIT_DESCRIBE=devel-65cc5b54f`, `EFS_GIT_BRANCH=devel`, gcc 11.5.0. A second tree with `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt` served the own-run batch. `make tests/faults/efsd` was built in the first tree after CR3 failed without it (finding 1). No source file was changed.
- **Environment:** fstor007, 96 CPUs, 754 GB, Python 3.9.25, libfuse 3.16.2 through an `EFS_FUSE_PREFIX` shim (`lib64 -> .../lib`). RDMA: `mlx5_0` (IPoIB `ibp33s0f0`, 172.16.4.127), InfiniBand, active. Four HCAs are active (`mlx5_0` to `mlx5_3`). Direct fragment I/O (the only mode). Members, mounts and stores under `/tmp/efs-v3-*`, `TMPDIR=/tmp/efs-v3-tmp`, daemons on the matrix's private port windows (18940, 19240, 19940). The host is shared: the load average was 4 to 64 because other sessions' gates ran at the same time (peak values below).
- **Artifacts (outside Git):** `~/efs-artifacts/v3-rdma-dry-20261122/` on fstor007 (shared home, 699 MB, 1,747 files), `SHA256SUMS` of that file list: `73e1303a13b16f9ca1db5a52e583c828e9628af6df0607776f00f8989e75ea40`. `runs.tsv`, `rerun/rerun.tsv`, per-run logs `CR3.log`, `CR6.log`, `CR9.log`, `OR.log`, gate directories `CR*-out/`, `or/`, `rerun/`, `probe-loopback3/`, `rdma-resources.tsv` (sampler). The work trees were deleted; the stores are not kept.

## 1. Proof that the traffic was RDMA

Probe: `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --rdma-dev mlx5_0 --candidate SHA --work W --out O --gates identity,topology,posix-core --keep-work` (its daemon and mount logs are in `probe-loopback3/`). The probe binaries had no git identity (identity NOTRUN); they were rebuilt with it before CR3.

- Every daemon and mount logs `transport rdma: rdma on mlx5_0 (TCP carries setup)` at start.
- "RDMA transport up segmented-v1 on mlx5_0" lines: 78 (n1), 56 (n2), 58 (n3), 103 (mount a), 3 (mount b).
- Counter lines at close, summed per process (`rdma-counters-summary.txt`):

| Log | Data bytes sent / received over RDMA | TCP bytes after setup | Violations |
| --- | ---: | ---: | ---: |
| mount a (client of the 218-case POSIX load) | 1,226,541,498 / 173,265,181 | 0 | 0 |
| n1, n2, n3 (daemons, peers and client RPCs) | 158.6 / 73.1 / 92.4 MB sent, 469.8 / 453.1 / 454.4 MB received | 0 | 0 |

`post_setup_tcp=0/0` in every counter line says no application byte used TCP after the queue pair came up (`bootstrap` is the 90 to 98 setup bytes). Client metadata RPCs and data share the connection (`app_tx`/`app_rx`), so the same counters cover both. No `RDMA setup fail`, fallback or TCP-after-setup line appears in any log of the runs below.

- **Bind address:** members bind `127.0.0.1:<port>`. `EFS_RDMA_DEV=mlx5_0` is set in the daemons, mounts and harnesses, and `dev_for_fd()` (`src/common/rdma.c`) then uses that HCA for every connection: a same-host queue pair on one HCA, looped inside the card. **The traffic does not leave the host, and only `mlx5_0` is used.** `mlx5_1` to `mlx5_3` carry nothing in these runs.
- **Could both HCAs make the path leave the host?** Not with this matrix: it takes one `--rdma-dev` and 127.0.0.1 addresses. It would need members bound to the HCAs' IPoIB addresses (172.16.4.127, .152, .150, .153) with a different `EFS_RDMA_DEV` per daemon. That configuration was not tried here (it needs a harness change, not a host); the K49-style claim "RDMA across HCAs" stays unproven.

## 2. Runs

Wall times are from `runs.tsv`; load is the 1-minute load average at start and end, peak from the sampler (15 s). RDMA resources are the sum over the processes of that run's cluster (daemons, mounts and harness clients), from `rdma res show` every 15 s: peak queue pairs (QP), memory regions (MR) and registered bytes.

| Run | Members | Verdict | Wall | Load start / end / peak | Gates (PASS / FAIL / NOTRUN) | Peak QP / MR / registered |
| --- | ---: | --- | ---: | --- | --- | --- |
| CR3 | 3 | FAIL | 49.6 min | 4.3 / 14.9 / 34 | 22 / 2 / 1 | 496 / 1,560 / 343 MiB |
| CR6 | 6 | FAIL | 35.1 min | 14.6 / 8.6 / 41 | 7 / 7 / 3 | 507 / 1,562 / 348 MiB |
| CR9 | 9 | FAIL | 37.2 min | 8.6 / 3.0 / 30 | 7 / 7 / 3 | 608 / 1,873 / 417 MiB |
| OR (own-run batch, RDMA, includes `rdma-dirops`) | 3 to 6 | FAIL, 2 of 11 command files | 87.0 min | 3.2 / 29.9 / 64 | 55 of 57 repetitions rc 0 | 483 / 1,489 / 332 MiB |

The NOTRUN gate in every run is `topology` (three, six or nine members on one host: finding 1 of the run plan). The plan's "rdma-dirops through `run_cmds.sh`" step is already part of `own_runs.sh ... rdma`, so it was not run twice.

OR results (`or/*/results.tsv`): rdma-h01 6 of 6 (w52-20k x2 at 281 and 240 s, stepdown-8k x2, lostreply-2k x2), rdma-h02 k14-torn-read 1 of 1, rdma-h04 K33 payload 20 of 20, e2-peer-stop-loop, k35, k33-growth 10 of 10, k41 10 of 10, k54, rdma-h05 K36 3 of 3, K36 segment 3 of 3, K37 3 of 3, rdma-h06 gc 2 of 2, rdma-h14 k05 fence 2 of 2, rdma-k42-e2 3 of 3 (3 x 20 stops), tcp-h03 w130 3 of 3, rdma-dirops dir-ops-busy 3 of 3, ao-readdir-live 1 of 1. **Failed:** `dir-ops-core` (1 of 1) and `ao-readdir-posix` (1 of 1), finding 4.

## 3. RDMA resource limits at 3, 6 and 9 members

| Item | Value |
| --- | --- |
| `ulimit -l` (memlock) | unlimited (`/etc/security/limits.conf`: `* soft/hard memlock unlimited`) |
| `ulimit -n` | 1024 shell soft limit; no run hit it |
| `mlx5_0` device limits | max_qp 131,072, max_mr 16,777,216, max_cq 16,777,216, max_srq 8,388,608 |
| One efsd member (CR9, busiest process) | 11 QP, 11 CQ, 33 MR, 7.5 MiB registered; a client (`efs-fuse`) 8 to 9 QP, 24 to 27 MR, 5.5 to 6.1 MiB |
| Whole cluster, 3 / 6 / 9 members | peak 496 / 507 / 608 QP; 1,560 / 1,562 / 1,873 MR; 343 / 348 / 417 MiB registered (including harness clients that open their own connections) |
| Other users on `mlx5_0` | 49 QP and 139 MR from other sessions before the runs; counted out of the table |

**No limit was hit.** No log has an `ibv_create_qp`, `ibv_reg_mr`, ENOMEM or "Cannot allocate memory" line. The 3 to 9 step adds about 100 QP, 300 MR and 75 MiB: far below the device limits.

## Findings and triage

| # | Run, gate | Classification | Evidence |
| --- | --- | --- | --- |
| 1 | CR3 `soak`, `ao-readdir` FAIL | Harness or plan defect: the plan's build step (`make -j16 all efsd`) lacks `make tests/faults/efsd`, which `scripts/soak.py` and the ao harness need (`error: build all and tests/faults/efsd first`). Not a product defect. | `CR3.log`; after building it, `ao-readdir` PASS (`rerun/cr3-soak-ao-rdma.log`) |
| 1b | CR3 `soak` | Host limit: the soak gate needs a quiet host and refuses with "NOTRUN: quiet host required; unrelated jobs" on the shared fstor007. The 15-minute soak rehearsal cannot run here while other sessions work. | `rerun/cr3-soak-ao-rdma.log` |
| 2 | CR6, CR9 `d4-progress` FAIL "backlogs not drained within 900 s" | Load-sensitive, not deterministic: failed 2 of 2 in sequence at host load 14 to 60 (index `pending` stuck at 256, pack backlog drained about 350 s after the load, pack lag up to 268 s: the K151 family, packer behind); passed 4 of 4 on rerun at 6 members, alone on RDMA (load 22) and TCP (load 22), and in sequence on RDMA at load 4 to 5 (twice) and TCP. | `CR6-out/gates/d4-progress/d4-result.json`, `rerun/*` |
| 3 | CR6, CR9 `posix-durability` FAIL, then `e1-manifest`, `e2-client-stop` NOTRUN, `b6-member-down`, `c5-protocol-live`, `d1-packing`, `d3-efs-load`, `e4-scale` FAIL (ENOENT on mnt-b) | **New defect, not RDMA specific** (below). The cascade is the rest of the gates running on a mount left half stopped. | 4 of 4 RDMA, 1 of 1 TCP |
| 4 | OR `dir-ops-core`, `ao-readdir-posix` FAIL | Known family, RDMA only: K146 (`flock` `LOCK_EX` returns EAGAIN under harness mounts; the same suite passes under the qualify `posix-core` mounts). Here the cases are `flock_two_proc_exclusive` and `flock_second_fd_exclusive` (218 cases, 216 pass). Failed 2 of 2 on RDMA (`rerun/dir-ops-core-rdma.log`, `rr1`); the same two commands pass 218 of 218 on TCP; CR3 `posix-core` passes on RDMA at 218 of 218. K146 lists a different case (`flock_unlock_on_close`) and a TCP reproducer: the coordinator decides whether to widen K146 or open a row. | `rerun/dirops-core-tcp-suite.log`, `rerun/ao-readdir-posix-tcp.log` |

### New defect: client stop returns before the old efs-fuse releases its mount lock

- **Title:** `client.sh stop` reports "Client stop finished" while the old `efs-fuse` still holds `.efs-mnt-a.lock`, so an immediate `client.sh start` of the same mount fails after a heavy load.
- **Reproducer:** `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-6 [--rdma-dev mlx5_0] --candidate SHA --work W --out O --gates d4-progress,posix-durability` (about 20 minutes). `posix-durability` fails `remount failed: exit 1: ERROR: another efs-fuse already holds <W>/loopback/mnt-a (<W>/loopback/.efs-mnt-a.lock)`.
- **Log lines:** `11-client-stop.log`: "Awaiting drained efs-fuse PID ...", "Client stop finished for ...", "Unmounted ..."; `12-client-start.log` the error above, within the same second (`rerun/cr6-seq-rdma-out/gates/posix-durability/`). A one-second `lsof` watch (`rerun/lock-watch.log`) shows PID 137166 holding the lock at 01:50:18 while `client_processes.py retire` runs, and no holder at 01:50:20.
- **How often:** 4 of 4 runs that put `d4-progress` directly before `posix-durability` (CR6, CR9, two reruns on RDMA) plus 1 of 1 on TCP. 0 of 1 in CR3, where posix-core, posix-extras and posix-2client ran between them (the lock was free by then).
- **Member count and transport:** 6 and 9 members on RDMA, 6 on TCP: **not RDMA specific**. Not run at 3 members with the gates adjacent.
- **Likely cause (not verified):** `scripts/client_processes.py` `alive()` treats a thread-group leader in state Z as gone; the other threads of a 600 MB client can still hold the lock descriptor. The stop returns, the start races the exit.

## What was not done

- The rows of the plan that need other tools were not run (CT, OT, SC, SI, SK, SR, E3, DC).
- The soak rehearsal (NOTRUN), the 3-member `d4-progress` adjacent to `posix-durability`, and RDMA between two HCAs (needs a harness change).
- CR6 and CR9 were not rerun end to end after the findings; the passes after the fix of finding 1 are for `ao-readdir` (CR3 rerun) and `d4-progress` (6 members) alone.
- `docs/status/README.md`, the K rows and the checklist are the coordinator's and were not edited.

## Reproduction

1. Build on fstor007 as above, plus `make tests/faults/efsd`; `EFS_FUSE_PREFIX` as in the session rules.
2. Run the plan's CR commands (`--rdma-dev mlx5_0`) with `TMPDIR` set to a private directory, then `RDMA_DEV=mlx5_0 RDMA_IP=172.16.4.127 scripts/evidence/x6/own_runs.sh SRC FAULTS DIR/or rdma`; one `screen` per run, `SCREENDIR=$HOME/.screen`.
3. Count the resources with `rdma -j res show qp|cq|mr` (per `pid`).
4. Clean up: `~/bin/edelete --force --delete` of the work trees; no process was left (checked by pid).
