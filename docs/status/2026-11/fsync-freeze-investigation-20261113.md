# Successful fsync spanning a 40-second freeze: investigation handoff

Verdict: **CONFIRMED for one isolated TCP reproduction — successful fsync waited 40.001 seconds in the durability barrier. Original 20/30 frequency and K106fix comparison NOTRUN.** Related K106, K114, K110; no K-row closure or product fix. Tech lead review required before a fix. Branch `investigate/fsync-freeze-20261113`, pinned devel base `8b619076a3915529a91e7e89ab91a55fadd51440` (verified against `/Users/mike/git/efs` on Nov 13). This is an independent clone under `/Users/mike/Documents/Codex/2026-11-13/efs-fsync-freeze-wait/checkout`; the shared checkout, devel, product sources, `docs/status/k/*` and `docs/status/README.md` were not edited. The explicit task instruction overrides AGENTS' usual status-index update rule.

## Observation versus proof

The supplied observation is successful fsync calls lasting the whole 40-second server freeze in roughly 20/30 runs on devel and K106fix, explicitly not uploads. Those original raw runs and the exact K106fix commit were not supplied here; that frequency is not a measurement of this investigation. Read the current K106/K110/K114/K122 rows and the K106 halt and in-flight evidence. Their historical upload/ticket/REPORT failures do not prove this successful-wait case.

The original `tests/test_k106_halt_fsync_live.py:114` accepts latency up to HOLD + VERDICT: **46 seconds for a 40-second hold**. With no errno or PUT-window error, a 40-second successful fsync passes. Lines 108–109 detail errors only, although `ops.jsonl` keeps successes as well. The original driver also normally deletes passing artifacts (`:124–125`) unless `K106_KEEP=1`. Its PASS counts therefore do not establish bounded availability below the freeze. Temporal overlap alone does not prove a request was already sent.

**Proven on the pinned source:** a pending durability barrier can keep fsync's production proof algorithm waiting for 40 seconds and then succeed, without any upload, ticket admission, REPORT or receipt query running. A second diagnostic exercises the production receive code to distinguish the socket timeout from the enclosing deadline. A subsequent owned three-member TCP/FUSE run reproduced the same mechanism with a real stopped server; see the live trace below.

## Source attribution on the pinned base

1. `src/client/efs_fuse/main.c:256` → `ll_fsync_run`, `src/client/efs_fuse/ll_run.c:385–394`: no enclosing fsync deadline is installed here.
2. `src/client/efs_fuse/write.c:614` runs `efs_append_flush_report`. `src/client/efs_fuse/append.c:111–120` installs a 30,000 ms deadline **only for flush/report**, then restores the previous deadline. It does not pass its remaining budget to the subsequent barrier. The ordinary callback enters with no prior deadline.
3. `src/client/efs_fuse/write.c:621` next calls `efs_client_data_commit`. `src/client/data_commit.c:417–420` creates a **fresh 60,000 ms** proof budget when the restored parent is zero. `:478–485` passes that deadline to every COMMIT worker; `:314–315` installs it in worker TLS. `src/client/inode_rpc.c:3327–3334` maps that TLS directly to the network deadline.
4. **Barrier state:** `src/client/data_commit.c:325–327` sends DATA_COMMIT and does a raw receive, without the node-waiter cut. `:497–500` waits for **all** workers, or until the proof reserve point (approximately 55 seconds with no parent). Two completed matching COMMITs do not wake the proof algorithm into an early return while the third is pending. When all three answer at 40 seconds, the loop proceeds and retires the fully durable stripe successfully. Even after an early degraded proof the function joins its workers (`:512–514`); their lifetime cannot be ignored by simply returning.
5. **TCP receive state:** `src/common/protocol.c:488–494` delegates to `efs_recv_msg` and `efs_recv_all`. `src/common/network.c:353–397` uses `MSG_DONTWAIT` and `poll` with `efs_net_remaining_ms(INT_MAX)` when TLS has a deadline. Thus an enclosing 60-second deadline can keep a receive pending beyond `SO_RCVTIMEO=30s`; this need not be two consecutive 30-second exchanges. RDMA instead caps its wait with `EFS_IO_TIMEOUT_MS` in `src/common/protocol.c:457–460`; do not infer TCP's exact timeline for RDMA.
6. Existing `fsync-split` is insufficient for attribution: `src/client/efs_fuse/write.c:622–637` computes `flush_ms` **after data-commit**, and `report_ms` after an immediate assignment. A 40-second `flush_ms` can be barrier time; it does not prove an upload or even flush/report wait.

Read-only trace of `src/client/write.c`: `dcache_flush_ino_pass` at 7709 onward owns the dirty-chunk pass; `efs_dcache_flush_ino:7762–7793` then waits for other PUT windows (8,000 ms), before the append helper publishes REPORT. The barrier above is a later, separate stage. `rpc_report_receipt_query` (`src/client/inode_rpc.c:3574`, receive `:3600`) is another raw receive; no receipt-query attribution was measured here. Queue, ticket, publication, read-proof and mutex waits remain alternatives until live thread/RPC evidence distinguishes them.

Graph navigation used `graphify explain client/write`, `client/inode_rpc`, then `client/data_commit`; the latter routes to production `src/client/data_commit.c` and `tests/test_data_commit.c`. These edges are navigation only. No graph rebuild or product instrumentation was needed.

## Diagnostics, environment and reproducibility

Prerequisites: Linux, C compiler, pthreads and project headers. No FUSE, daemons, existing stores or mounts. Run from a checkout at the pinned base plus the committed investigation drivers. **These are mechanism probes, not substitutes for the owed live run.**

```sh
cc -O0 -g -D_GNU_SOURCE -Iinclude -I. \
  scripts/evidence/fsync-freeze/barrier_wait.c -pthread -o /tmp/fsync-barrier-probe
timeout 90 /tmp/fsync-barrier-probe
cc -O0 -g -D_GNU_SOURCE -ffunction-sections -fdata-sections -Iinclude -I. \
  scripts/evidence/fsync-freeze/tcp_deadline.c -Wl,--gc-sections -pthread -o /tmp/fsync-tcp-probe
timeout 65 /tmp/fsync-tcp-probe
# Only after the probes exit:
rm /tmp/fsync-barrier-probe /tmp/fsync-tcp-probe
```

Use unique owned output names on shared hosts; acquire the specified host cooperative mkdir lock first and record task/PID/ownedroot. The run here used `/tmp/efs-fsync-freeze-01a1d6e0` and `/tmp/efs-amd-investigation-gate.lock`, serially, removing only its own owner record and empty lock after each probe. The live driver signalled only its verified newly spawned node 3; an independent identity-checking guard would resume it after 43 seconds if the controller failed. The controller resumed it at 40 seconds and then stopped its own guard.

- Actual host: amd-395, Ubuntu kernel `7.0.0-42-generic`, 32 CPUs, cc Ubuntu `15.2.0-16ubuntu1` 15.2.0. Full build commands above, `-O0 -g`, no sanitizers. Source was exported with `git archive` from the pinned commit; drivers were added separately. No product diff. Driver binaries are standalone diagnostics, not an EFS build.
- Barrier fixture: production `data_commit.c` included via the existing `tests/test_data_commit.c` stub-node harness; one already acknowledged and published stripe on nodes 1/2/3, same verifier 101, three pending fragment obligations. One fsync thread; COMMIT workers per production. Node 3's successful stub reply is withheld for 40 seconds. No payload, quota, disk I/O, actual transport or server. This stub does not model transport timeout; the separate socket probe addresses that limitation.
- Barrier negative controls: healthy replies, no pending obligation, and already-down third node with a successful degraded mark. None waits 40 seconds. Harness END timestamps are sampled by a one-second observer, so reported elapsed times include up to one second of observer delay.
- Socket fixture: production `src/common/network.c`, one private AF_UNIX stream socketpair and one delayed writer; unused network/verbs functions discarded by linker. This tests the same stream receive path TCP uses, but is not a TCP connection to a server. Socket timeout 30 seconds; enclosing deadline 60 seconds; one byte sent after 40 seconds. Controls: no enclosing deadline with 300 ms socket timeout; 300 ms parent with 30-second socket timeout. The 300 ms values are private control fixture settings, not product changes.

## Measured results

| Check | Verdict | Evidence / scope |
|---|---|---|
| Barrier delayed-success mechanism | PASS | START 310098886 ms monotonic; worker deadline 310158886 for all three; sends 1/1/1, still pending at 39,003 ms; END 40,003 ms, rc=0, marks=0, remaining=0. Exactly one COMMIT send per stub node; no upload code linked into execution. |
| Barrier healthy / no-obligation / already-down | PASS | END 1,000 ms each (observer sampling); already-down writes one degraded mark; no-obligation issues no COMMIT. |
| Original operation-log analyzer | PASS | Synthetic original-format fixture retains a 40-second successful fsync and an 8-second failed fsync, reporting RPC and stage UNKNOWN. |
| Actual 40-second SIGSTOP cluster reproduction | PASS reproduction / FAIL availability | One run, fsync rc=0 after 40.001346 s; proof barrier identified in two debugger snapshots; exact readback. |
| Original devel versus K106fix frequency | NOTRUN | Original raw success/failure captures and exact K106fix identity unavailable here. |
| RDMA, distinct-host, crash durability | NOTRUN | One host, TCP only; live readback passed but no crash test. |

Private socket probe: PASS. Without a parent, the 300 ms socket control failed in 304 ms (EAGAIN); a 300 ms parent failed in 300 ms (ETIMEDOUT); the 60-second-parent/30-second-socket case received the delayed byte successfully in exactly 40,000 ms. Binary SHA-256 `55d294892b883fbcb4a08d3184a64623c730bf81b7a9b0bd7233041714689307`; source `src/common/network.c` SHA-256 `c61e01d08c081b4206f66d7c6a7d6c781aea857f7fc1b2680c5469b1723469c2`.

## Live trace: no upload during the freeze

At 16:55 ET a fresh all-user process/mount/port/resource check found amd load 1.48 on 32 CPUs (the foreign pump-logging fixture remained running). A two-job build and one low-volume private run were safe under the amd cooperative lock. Build identity: base above, GCC 15.2.0, Makefile defaults `-O3 -g -fno-omit-frame-pointer -march=native -mtune=native`, explicit `EFS_GIT_ID=8b619076a391 EFS_GIT_DESCRIBE=8b619076a391 EFS_GIT_BRANCH=investigate/fsync-freeze-20261113`. No source overlays. New loopback ports 37133/43433/48335, three `tests/faults/efsd`, 1 GiB quota/member, two server writers/member, default async PUT acknowledgement (`window_ms=200`), default export, FUSE through node 1, TCP, buffered I/O, discovery off. One deterministic 256 KiB file (two chunks), written and closed before STOP; reopened without writing; one fsync caller.

`live_barrier.py` records `/proc` executable, uid, command line, starttime, owned store and executable hashes before signalling. Frozen node 3 PID **2920806**, starttime **31056110**, executable `/tmp/efs-fsync-freeze-01a1d6e0/live-src/tests/faults/efsd`, SHA-256 `ff9464a8dc562d26d3ff92e9d57c1691518915cc507dfac66845368070b4a1e4`; FUSE PID **2921388**, executable SHA-256 `83c32c2ba7ad256886152e7de954986a3e296d84d4829bfbe1507dd9eb44cac1`. Full identities and all binary hashes remain in raw events/build logs.

| Monotonic seconds | Event / proof |
|---|---|
| 310564.985074 | 262,144-byte write and close complete; publication finished before freeze. |
| 310564.985981 | STOP of the verified owned node 3. |
| 310564.986163 | fsync starts **after** STOP by 0.182 ms; this request was not in flight at STOP. |
| +10 s and +25 s | Same inode 4097 in `stripe_prove` at `data_commit.c:499`, `parent=0`, `deadline=310624986` ms, `n=3`, `group.completed=2`. Only first three jobs are initialized: nodes 1/2 `rc=0 done=1`, node 3 `rc=-6 done=0`; its -6 is the initial value, not a completed transport failure. |
| Same snapshots | Node 3's COMMIT worker is `commit_one:325` → `efs_conn_recv_msg:489` → `efs_recv_msg:183` → `efs_recv_all:374` → poll, fd 4. This is an outstanding barrier **reply**, after the COMMIT send returned success (the send/receive expression short-circuits on send failure). No claim that the halted server had processed the request; no packet capture. |
| 310604.986733 | CONT; measured hold 40.000752 s. |
| 310604.987580 | fsync returns success, elapsed 40.001346 s, 0.847 ms after CONT. Readback exact; `c.stop_all` cleanup notes empty. |

The two GDB attachments lasted approximately 216 and 266 ms and detached successfully; this is a diagnostic run, not a throughput measurement. Optimized locals outside the first `n=3` jobs are uninitialized stack contents and are not evidence. `proof_at` was optimized out; its approximately 55-second value follows from the unchanged source formula, not a measured local. The client log independently says `fsync-split ino=4097 flush_ms=40001 report_ms=0 rc=0`, demonstrating that this label includes the barrier.

Reproduce with the committed live driver, a fresh owned OUT outside Git, and the same host safety gate:

```sh
make -j2 EFS_GIT_ID=8b619076a391 EFS_GIT_DESCRIBE=8b619076a391 \
  EFS_GIT_BRANCH=investigate/fsync-freeze-20261113 efsd efs-fuse efs-mgmt tests/faults/efsd
timeout 180 python3 scripts/evidence/fsync-freeze/live_barrier.py /tmp/UNIQUE-OWNED-EVIDENCE
```

Keep OUT and its logs on failure too. Do not reuse its stores. The live driver has a 43-second independent CONT guard with PID/starttime/executable/cmdline/uid checks and normal finally cleanup; a controller killed outside Python can still leave its owned cluster needing cleanup. Inspect only that run's identities and mounts before removal. No product instrumentation or diagnostic source diff exists beyond the committed test-only drivers.

## Raw retention and failures

All original output of **this investigation**, including setup/connect failures, remains outside Git under `/Users/mike/Documents/Codex/2026-11-13/efs-fsync-freeze-wait/work/raw/`. Committed scripts reproduce the experiment without that directory. No original reported 30-run captures have been copied, pruned or rewritten.

`amd-barrier/` holds `build.txt`, empty successful `compile.txt`, complete `barrier.txt`, exact driver and `SHA256SUMS`. Barrier binary SHA-256 `ce73523b7d0708e62bf4f62ec6bb87992c49196efd6b22795212a61a56a100dc`; production data_commit source `6661ce78a4f9ff5d8bfddd9caab95d306b7ea3a68cac79a422f8ecdd75587412`; harness `1e5b9e22f9e650c41683cfcb69d2018d09b5a53e5923aefee5fd1c9d8aa49c47`; driver `c110678f4aa543f0e9a415d2c88635fb6ba2c2792c9a68d99af0da6ac371b247`; raw barrier log `52e5e777410103ebfc6a964ea223ce9d029d040d0f37eae37ccfb445923bd928`.

Setup failure retained: amd's canonical `/data1/efs/evidence` is `efs:efs` mode 2775; SSH user `maik` is not in that group and mkdir failed. No permission changes were attempted. Evidence was temporarily captured under the owned `/tmp` tree and copied to the Mac. A later SSH transport connection timed out **before the socket diagnostic started**; it is retained separately, not counted as a product failure or hidden by a passing run.

## Host limitation and owner handoff

At 16:46 ET intel2 load was 9.74 with foreign sanitizer D4 daemons/FUSE mounts plus another session's make test. At 16:47 ET amd load was 14.89 with a foreign D4 plateau cluster and substantial RXE work; no cooperative gate was present, but that does not reserve a host against tech lead sessions. The very small mechanism probes were allowed after acquiring the amd gate; a new cluster/timing campaign was deferred to avoid interfering with ongoing gates and producing ambiguous timing. A later low-load recheck permitted the single live run above. No foreign cluster/VM/store was used or changed; intel1, fstor007 and node9900 were not used.

**Next owner: tech lead reviews the confirmed barrier finding and selects a design before product changes.** Remaining comparison/coverage work, if requested:

1. Export the exact devel and named K106fix commits, hash source archives and all relevant binaries, use separate fresh three-member TCP stores and mount roots, 1 GiB/member as the original driver. Acquire the appropriate host gate and repeat all-user process/mount/port/resource inspection. Never use an existing store or signal a discovered foreign PID.
2. Use the original four-thread, 256 KiB workload with `K106_HOLD=40 K106_KEEP=1 EFS_RPC_PROF=1`; retain both successful and failed runs. Do not increase its timeouts. Before stopping a newly spawned member, record `/proc/PID/exe`, executable hash, `/proc/PID/stat` starttime, command line and owned store path; guard SIGCONT independently, verifying the same process identity. The existing driver's finally is useful but is not an independent cleanup guard. Do not run the unaugmented driver and call that requirement met.
3. Record wall+monotonic STOP/CONT and fsync start/end events. On the owned FUSE process only, use an external debugger/trace to identify the **same request/thread** at flush/report completion, `stripe_prove`, DATA_COMMIT send and receive, `group.completed`, `proof_at`, worker deadline, and final proof/return. Verify actual request send before calling it in flight. A stack alone can show barrier wait but cannot prove bytes were sent. Trace safety/overhead review precedes instrumentation; no product edit is necessary for the initial breakpoint/stack experiment. Keep tracing separate from performance claims.
4. Preserve original complete ops/logs/captures and exact command/environment manifest, even on success. Analyze every fsync with `python3 scripts/evidence/fsync-freeze/analyze_ops.py OPS --stop EPOCH --resume EPOCH`; UNKNOWN stage/in-flight stays UNKNOWN until matched to the trace. Record cleanup process/mount state before removing owned scratch.

Options for review, **not implemented**: (A) put one caller deadline around the entire fsync, inheriting it through flush/report and proof (bounds the operation, but can turn existing slow success into an error; not an availability solution by itself); (B) investigate a replay-safe COMMIT node-verdict cut and degraded-proof opportunity once two durable fragments exist, preserving worker/connection lifetime and the durable missing-fragment mark; (C) retain current waiting policy if explicitly accepted, but then report successful full-freeze waits as an availability limitation. Any option must preserve K110 incarnation/barrier proof, require at least two durable fragments plus a durable degraded mark where needed, and leave REPORT replay safety to its owner. No timeout widening, compatibility design, or edits to other sessions' product files are proposed here.

## Final evidence identities and cleanup

All retained live captures are in the same external `work/raw/amd-barrier/live-1/` directory. Complete remote text-capture manifest `amd-barrier/FINAL-SHA256SUMS` SHA-256 `df676286ca9a3720fb0011f5d48aaae6b7d1b025f9ed921f60fdc3fc55ecf975`; local manifest including preflights, connection/setup failures, source archive identities and cleanup `work/raw/LOCAL-SHA256SUMS` SHA-256 `9cc6e39850e7f91940c83d4211d156cb8501d84b9887aa48824a41f10ee49682`. `live-1/events.jsonl` SHA-256 `90446b45063f9dae0cf9e8c87766b4a795607f7dd18844c2ca1670b6925fe1a8`; `stack-10.txt` `f9b8401749ccb4685de86a744d0c742e608c4ab056874aa425a5b77344f75445`; `stack-25.txt` `2684bcb37281cd6d56f694ae45e727f12d868b777e1764eb858132eba8d510b6`. Live driver SHA-256 `50937e5bfa815e24735197a3f6e6f534900d6c2bbbe1a3d2a51306187b946d8d`.

After verified local copying, an owned-process and mount scan at 16:59 ET found **zero owned processes and zero owned mounts**. Removed only the owned remote scratch root (source/build trees, standalone binaries, runtime stores); `PRUNED.txt` records the removal. Full text logs/events/debugger captures and initial failures remain outside Git; no runtime stores, payloads or binaries are committed. The cooperative lock was released after each job and cleanup. No merge, push, product edits, timeout changes or K-row edits.
