# Owed harnesses for the candidate run plan (Task V1, Nov 22)

**Verdict: NOTRUN for every gate (no candidate is frozen, so no K row changes); PASS for the dry runs of all eight harnesses on devel, with one intermittent product failure found by H-c (finding 1).**

**Result:** the eight harnesses that [the candidate run plan](candidate-run-plan-20261121.md) listed as owed are built, so every VERIFY row now has a command that runs on one host (N members on private ports, TCP, or RDMA when an HCA is named). None was dropped. Seven passed their dry runs; H-c runs correctly and finds an intermittent FLOCK failure of the product (finding 1).

- **Purpose and gate:** make the eight "owed harness" rows of the run plan runnable without particular hosts (user, Nov 21: "we dont need specific hosts available to reproduce / gate issues, the only exception is, whether a host supports rdma or not"). Linked: [K1](../k/K001.md), [K5](../k/K005.md), [K12](../k/K012.md), [K17](../k/K017.md), [K18](../k/K018.md), [K21](../k/K021.md), [K33](../k/K033.md), [K38](../k/K038.md), [K44](../k/K044.md), [K102](../k/K102.md), [K118](../k/K118.md); [checklist section A](../alpha-1.0-2plus1-checklist.md#a-stage-2-freeze-a-reproducible-candidate-and-support-matrix).
- **Tested source:** devel `65cc5b54f` (wave 111 and the soak harness), built on node9900 from `git archive` with `make -j16 EFS_GIT_ID=65cc5b54f10a… EFS_FAULTS=1 efsd efs-fuse efs-mgmt tests/faults/efsd` (gcc 11.5, libfuse from `/data1/efs/deps/libfuse`, read only; the one tree serves as SRC and FAULTS). The harnesses are the files of the branch head's first commit (`scripts/evidence/v1/`, `k05/`, `k12/`, `k17/`, `k18/`, `k21/`, `k33/`, `k118/`, `x6/`); the dry-run copies were pushed from the working tree and equal the committed files (hashes in `SHA256SUMS` of the artifacts directory).
- **Environment:** node9900 (192 CPUs, RHEL 9, Python 3.9.25), TCP loopback, direct fragment I/O, trees under `/tmp/efs-v1-run/w/`, `TMPDIR=/tmp/efs-v1-run/tmp`. Load average 20 to 60 (a wave gate and other sessions were running), so the times are upper bounds. No RDMA run: RDMA needs `--rdma-dev HCA --rdma-ip IPV4` (node9900 has `mlx5_0`; not used here).
- **Raw logs:** `~/efs-artifacts/v1-harnesses-20261122/` on node9900 (user erbmi1, shared home, outside Git): one `.log` and `.done` per harness, `finding-k21-flock/` (work-directory logs of the failed run), `SHA256SUMS`.

## The harnesses

All commands run from the tree that holds the binaries (`cd FAULTS`); `DIR` is an empty directory. Each prints one `VERDICT <row> PASS|FAIL <detail>` line per row and exits 0 only when all rows pass (3 = NOTRUN without FUSE). Common code: `scripts/evidence/v1/common.py` (arguments, TCP or RDMA environment, the verdict lines, stop of every daemon and mount by the pids the helper `tests/k33_daemons.py` holds). The cluster launcher is that existing helper; nothing new starts daemons.

| Harness | Rows settled | Command | Dry run (node9900) | What it does not prove |
| --- | --- | --- | --- | --- |
| H-a | K12 | `python3 scripts/evidence/k12/create_lost_reply.py --work DIR/w` | PASS, 5 of 5 creates, 6 s | the historical W58 trigger (never isolated); a reply lost by a real network |
| H-b | K5 | `python3 scripts/evidence/k05/partition_client.py --work DIR/w [--partition netns]` | PASS both variants, SIGSTOP 7 s, netns 6 s | a physical link, NIC or switch behaviour, TCP retransmission across a link, RDMA queue-pair errors |
| H-c | K21 | `python3 scripts/evidence/k21/seven_clients.py --work DIR/w` | 11 runs at `--quota 16G` or equivalent: PASS 5 (about 55 s), FAIL 6 on a flock test, `K21-stop` PASS every time (finding 1) | seven physical hosts or a fabric; the Oct 15 build differs, so a failure is a finding on the candidate |
| H-d | K33, K44 | `python3 scripts/evidence/k33/addition_under_load.py --work DIR/w` | PASS both rows, 68 s | cross-subnet addition (essential, no one-host form), distinct hosts, the K33 fatal-read subfinding |
| H-e | K118 | `python3 scripts/evidence/k118/local_rebuild.py --work DIR/w` | PASS, 144 fragments rebuilt locally, 10 s | the INVAL on a non-default chunk size, a fenced local PUT (stubs only) |
| H-f | K1, K102 | `scripts/evidence/x6/run_cmds.sh SRC FAULTS DIR/cs cs tcp scripts/evidence/x6/clean-stop.cmds` | PASS, 12 of 12 rc 0, 173 s | the devops `stop.sh` itself (not ours to edit); orcd-mini |
| H-g | K17 | `python3 scripts/evidence/k17/c1_one_host.py --work DIR/w --seconds 3600` | PASS at 150 s (2 min 44 s with setup); full 3600 s run not made | cross-host timing; whether `pub-stale` refusals fail the row (coordinator decision) |
| H-h | K18, K38 | `python3 scripts/evidence/k18/ior_hard.py --work DIR/w` (K38: add `--cases 8:2 --no-restart-scan`) | K18 full geometry PASS, 4 ranks 25 s and 36 ranks over 9 mounts 88 s; K38 shape PASS, 14 s | nine physical hosts or a fabric; K38's `ior hard` was an RDMA mount: run with `--rdma-dev` |

What each harness does, in one line:

- **H-a** (K12): a fresh EFS_FAULTS client per repetition; `EFS_FAULT_CREATE_RETRY_FILE` loses the CREATE reply of `w58-live-retry`, answers BUSY once, then lets the committed reply through (stages 0, 1, 2 with identical identity in the mount log); the `O_CREAT|O_EXCL` must return a descriptor, the directory holds one file, a second exclusive create is EEXIST, a cold mount through another member reads the same inode and bytes.
- **H-b** (K5): mount A holds an flock, an acknowledged `O_APPEND` record and a dirty buffered write, then is cut off (SIGSTOP, or with `--partition netns` a packet-dropping veth); the operator fence (`efs-mgmt raft-session fence`) commits epoch 2, mount B takes the revoked lock, rewrites the file and appends; after the heal every mutation of A fails EIO and A's dirty bytes never reach the file; a cold mount reads B's bytes and A's one acknowledged record exactly once. The `leader-change` variant steps both groups' leaders down every 2 s during the barrier. A shell started before the stop runs every `efs-mgmt` call: closing a descriptor of a stopped mount blocks (FUSE flush), and `subprocess` closes every inherited descriptor on fork, which hung the first attempt.
- **H-c** (K21): 7 mounts over the members run `posix_suite.py --suite all` at once while every mount is queried in a loop (`.efs/stats`, rc 0 or 75 only); then all 7 stop together with `scripts/client.sh stop` (rc 0, efs-fuse exit 0, `session revoked at unmount ... rc=0`).
- **H-d** (K33, K44): 3 writers on one mount create, fsync and close files while node 4 joins and group 2 moves; no write error across the move, every acknowledged file reads back, node 4 stores fragments; then the retired seed answers `raft-mkfs`, `commands-policy get/set` rc 0 and `raft-resync 2` rc -15, is stopped, and a cold mount through node 4 reads every file, takes new writes and a cold `.efs/stats` counts them (waits one advertised catalog refresh).
- **H-e** (K118): the rebuild passes are held, node 3 is stopped, large files are fsynced (two fragments, degraded marks), node 3 returns, both groups' leadership is moved to it, the hold is released: node 3's log shows `rebuilt ... on node <its id>` for every file, `Protection: full`, its store holds the fragments, and with node 1 stopped a cold mount reads every file.
- **H-f** (K1, K102): a command list around the existing tests (no new code): stuck worker, blocked handler, blocked stderr, removed-inode flush, 3 repetitions each.
- **H-g** (K17): port of `scripts/evidence/orcd-mini/orcd_mini_c1.sh`: two mounts of one cluster run `w125_concurrent.py` (A: writers, readers, deleters, modifiers; B: `--remote`, started 60 s later), a compaction loop every 60 s, then the cross-check; the verdict follows the K17 invariant (both workers `errors=0 mismatch=0 verified_bad=0`, cross-check rc 0, no `publish-stalled` or `flush-meta`); the `pub-stale` count is printed and not a criterion.
- **H-h** (K18, K38): real IOR hard (`-t 47008 -b 47008 -s 3000`, signature 271828) through 1 to 9 mounts of one cluster: write, cold verify (`-r -R`), every member restarted in turn, `hardscan` (`DONE records=N bad=0 short=0`), unlink and physical reclamation of every fragment within 900 s.

## Network namespaces

Checked on node9900 (not assumed): `unshare -rnm` works without root, a veth pair can be created inside, and FUSE mounts and the whole cluster work inside it (H-a ran unchanged in it). `partition_client.py --partition netns` re-executes itself there, puts the members and mount B on `10.77.0.1`, runs mount A in a child network namespace behind a veth (`10.77.0.2`) and partitions with `ip link set vh down`. This is a real packet-dropping partition on one host. It is TCP only: a veth has no RDMA. It does not make the cross-subnet part of K33 testable (the members share one subnet), and a silent host for K35 is not built (the netns variant of the member side would need members in their own namespaces).

## Findings

1. **K21, H-c: the flock tests fail intermittently with 7 clients at once.** `flock_unlock_on_close` (`LOCK_EX after other fd close: [Errno 11]`) and `flock_second_fd_exclusive` (`BlockingIOError: [Errno 11]`) each failed in some runs, one to two of the seven suites per run, every other case passed (219 of 223). Counts, 3 members, jobs 8: run alone on the host, 1 failing run of 3 (plus one passing run at jobs 4); four runs started together under load average 40 to 60, 4 of 4 failing runs. Two mount logs carry `efs-fuse release-flock: resource busy (efs_rc=-13)`. K146 says one failure of `flock_unlock_on_close` reopens the row, and the FLOCK path is Z3's area (K120, K146): not investigated here. Logs: `finding-k21-flock/` (three failed runs, their daemon and failing-mount logs) and `finding-k21-batch-all-fail.log`. The clean stops were fine in every run.
   - Not a product failure, fixed in the harness: with the default 1 GiB member quota, two runs failed every suite on `truncate_big_*_honest` with ENOSPC (7 suites each write 300 MiB at once); H-c now takes `--quota` (default 16G, as the K18 gate).
2. **The plan said `ior` is not installed; it is not on `PATH`, but `$HOME/orcd/scratch/efs-io500/io500/bin/ior` (IOR 4.0.0, Sep 18) is in the shared ORCD home** and runs with node9900's OpenMPI 5.0.10rc2 (`/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430/bin/mpivars.sh`). fstor007 has other OpenMPI versions only; whether this IOR links there was not tried (`--ior` and `--mpivars` override).
3. **K17 dry run:** 5 `pub-stale` refusals in 150 s on the daemons; every convergence check passed. The criterion stays open.
4. A first H-h attempt appeared to show fragments not reclaimed after the unlink; the cause was the harness (it unlinked through a closed mount). After the fix reclamation took seconds. Not a product failure.

## Limitations and remaining gates

- No candidate is frozen: each harness must run on the frozen build. H-g needs 62 minutes, H-h's K18 geometry took about 2 minutes here.
- RDMA was not run for any harness. H-f is TCP only (its tests start TCP daemons); the others take `--rdma-dev HCA --rdma-ip IPV4`, which the batch passes from `RDMA_DEV` and `RDMA_IP`.
- The dry runs used 3 members. H-c takes `--members`, H-h `--members`; the 6- and 9-member cells of the run plan do not change these harnesses.
- `K21`'s original had 4 daemons on 4 hosts and 7 clients on 7 hosts; here one host carries all of them.

## Reproduction

1. Build the candidate on a Linux host: `make -j16 EFS_GIT_ID=<sha> EFS_FAULTS=1 efsd efs-fuse efs-mgmt tests/faults/efsd` (the harnesses use `tests/faults/efsd`; H-a needs the EFS_FAULTS client). On node9900 add `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`.
2. Run a harness from that tree with `--work DIR/w` (empty), one screen per run with `SCREENDIR=$HOME/.screen`; or the batch: `scripts/evidence/x6/own_runs.sh SRC FAULTS DIR tcp` (includes `scripts/evidence/x6/clean-stop.cmds` and `scripts/evidence/x6/owed-harnesses.cmds`).
3. Raw output goes outside Git (`~/efs-artifacts/`); remove the work directories with `edelete --force --delete`.
