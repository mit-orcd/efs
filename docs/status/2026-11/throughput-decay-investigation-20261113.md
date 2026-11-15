# Within-run rewrite throughput decline: quiet-host follow-up (Nov 13)

**Quiet nuc follow-up:** the home-NVMe run now reproduces 22.5→7.7 ops/s without competing investigation; see [comparison and durability-path attribution](throughput-decay-nuc-comparison-20261113.md). The fstor007 result below remains valid for its configuration.

## Verdict and scope

**NOT REPRODUCED on fstor007; original cause INCONCLUSIVE.** Two fresh-store runs were authorized after the initial screening (results below). Linked finding: [K133 investigation, section 4](k133-store-growth-20261113.md#4-the-throughput-fall). No new defect or K-row closure claim. No product change, diagnostic product diff, merge or push. Tech lead review is required before any product fix. Initial intel2/amd screening found other investigation workloads. The user then authorized node9900, node9901 and fstor007; fstor007 was selected after all-user process/mount/port/resource screening. No repeat-until-green attempt: one baseline and one planned fresh-store repeat, no attribution run because no decline repeated.

Isolated checkout `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/efs`, branch `investigate/throughput-decay-20261113`. Exact base: `8b619076a3915529a91e7e89ab91a55fadd51440`, verified from shared `devel` before cloning with `git clone --no-hardlinks --no-checkout /Users/mike/git/efs work/efs` and checking out that explicit hash. Source and existing guidance/K106/K133/K136/K137 were read only. Status rows and `docs/status/README.md` remain unchanged by explicit instruction.

## User-authorized ORCD follow-up: two fresh stores, no collapse

The user requested `node9900`, `node9901`, `fstor007` after the initial report. All three were inspected through `orcd-login` (all-user tasks, mounts, ports, memory, filesystems). Node9900 had the existing orcd-mini mount and a historical waiter; node9901 ran four existing `efsd` plus a FUSE mount. None was touched. Fstor007 had no EFS workload or wave gate in its all-user task list and was selected. The gate dependency shim was present, but no running wave95 task was found. The user authorized these hosts; absence of a lock alone was never used as quietness proof.

**Results (aggregate acknowledged pwrite+fsync operations/s, actual elapsed windows):**

| Fresh-store run | 0–30 s | 30–60 s | 60–90 s | 90–120 s | 120–150 s | Errors / total completions including final drain |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 372.2 | 363.8 | 365.1 | 364.0 | 368.3 | 0 / 55,004 |
| 2 | 376.8 | 358.9 | 367.8 | 362.3 | 364.4 | 0 / 54,908 |

Last/first 30-second rate ratios: 0.990 and 0.967, versus the historical approximately 0.3. Longest completed call: 0.120 and 0.118 s. Both drivers and wrappers exited 0. All four writers progressed; no syscall/blocked-stack tracing or `EFS_WRITE_PROF` run was started because the decline did not repeat. **PASS:** workload completion/startup/cleanup, narrowly scoped. **NOT REPRODUCED:** 20→6 ops/s within 90 s on this host/configuration. **INCONCLUSIVE:** whether the original nuc behavior is a product defect and its cause. No historical FAIL was waived.

Quietness evidence: all-user task/mount/port captures over 45 samples at approximately 5-second cadence in each run. Only the owned fixture/monitor and ordinary host services appeared; no other investigation workload. A prewindow capture also contains our own build in its first six samples; those are not counted as quiet measurement. Its subsequent six captured samples contain no compiler or other investigation workload. Normal XRAID scanner service remained (reported lifetime CPU approximately 10.1% of one CPU); it was not disabled. Whole-host minimum idle was 84.30% / 84.10%; maximum iowait 1.55% / 1.57%; `xi_dev00` maximum interval busy time 70.98% / 70.96% (sampled block counters, not proof that individual I/O is cheap). PSI files are unavailable on this kernel. These resource checks supplement the full task/mount/port inspection; quietness was not inferred from low CPU alone. No claim that the appliance has zero background I/O.

Environment: fstor007-mgmt, kernel `5.14.0-687.36.1.el9_8.x86_64`, two AMD EPYC 9274F sockets, 96 logical CPUs/754 GiB as recorded by `lscpu`, `uname` and `free` in JSONL; `/data1` XFS on `/dev/xi_dev00`, `/tmp` XFS on `/dev/md0`; gcc 11.5.0, Python 3.9.25. Three members, TCP loopback, two FUSE mounts, 4 own-file writers, 8×128 KiB rewrite at offset zero + fsync, 1 GiB quota/member, buffered FUSE writes with direct fragment storage I/O. Each run starts absent owned stores. Hardware and storage differ from nuc, so absolute rates are not a before/after comparison. Last-window rates remain similar despite far more completed operations than the historical run.

Post-shutdown n1 accounting (not an in-window time series): run 1 `data` 205,484,032 bytes / 2,951 files, `mdraft` 419,269,632 bytes / 44 files; run 2 `data` 7,032,832 / 101 files, `mdraft` 424,669,958 / 46 files. This demonstrates substantial metadata history can coexist with steady throughput in these runs; it does not exclude all history-dependent mechanisms. No claim that the live store was always flat or that all leftover bodies are orphans. In-window storage-class accounting and readback integrity are NOTRUN; the initial payload/store was fresh in both runs.

Build: tested archive commit `be9f4eb5434f369cb632883c6da0a236150a27f0`, product source identical to pinned base `8b619076a3915529a91e7e89ab91a55fadd51440` (intervening commits touch only investigation scripts/docs). First `make -j4 all tests/faults/efsd` failed against system FUSE 3.10.2 headers. Preserved `build-system-fuse-fail.log`; then `make clean`, rebuild with `make -j4 EFS_FUSE_PREFIX=/data1/efs/evidence/throughput-decay-20261113-2153/fuse EFS_GIT_ID=be9f4eb5434f369cb632883c6da0a236150a27f0 all tests/faults/efsd` passed. A new owned shim linked read-only dependency include/library paths under `/home/erbmi1/orcd/scratch/efs/orcd-test/deps/libfuse`. Runtime libfuse is 3.16.2. No dependency target or shared checkout changed. Archive runtime `--version` says no git metadata; source identity is the verified archive plus recorded hashes, not an inferred embedded git string.

Binary SHA256: fault daemon `5d865aca34d0f729179bedf4eee3c65c61f0c94628ea795687058c42a05d3330`; FUSE client `f4bba8889bf6d7ee7ec280c8d436f599e0d307b9c027227bcbf04c063f740a5c`; management `e1b84ab6d02afd24d99eded850d5e4f1e2d54afb26b9b437335ecf1a680cdea2`; libfuse `fb55609c67087ec72de3338a7bf99e2c3ef87fba85cb65b70a1d3eac59bd6f7e`.

Exact run commands are retained in `provenance/fstor007-run{1,2}.sh`; from the evidence root each runs `python3 source/scripts/evidence/throughput-decay/measure.py --source-commit be9f4eb5434f369cb632883c6da0a236150a27f0 --owned-root /data1/efs/evidence/throughput-decay-20261113-2153/runN --quiet-window user-authorized-fstor007-all-user-preflight-2154 --seconds 150`, alongside `host_capture.py --count 45`. The driver atomically acquired `/tmp/efs-fstor007-mgmt-throughput-decay-gate.lock`, recorded owner identity and removed only its own empty lock after cleanup. No other diagnostic workload overlapped. `summarize.py MEASURE --host HOST` recreates the table and resource summaries from retained JSONL.

Evidence root on fstor007: `/data1/efs/evidence/throughput-decay-20261113-2153/`; raw daemon/client logs, build failure/success logs, all-user captures, inventories, provenance and `SHA256SUMS`. Local copies outside Git: `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/raw/`. Source archive SHA256 `f3ea350610624d67a9ffb36e736fa80b5c4ba82dd482e1b60754cf2475ed6919`; run 1 capture archive `6bb0b36f80932b0567574d5bafc1f2869e060998d07d78066723df18b013542c`; run 2 capture archive `1d849eee274762f018ed81c2ab53d3db6fcc6361cabc7642dc1535119c437a09`. Final pruned evidence bundle SHA256 `0e69da08d275eb16fb59a4b329d484e13b135eade7224311f8adad9ef702248d`; remote `sha256sum -c SHA256SUMS` passed for every listed retained file. Local `FINAL-SHA256SUMS` hashes the full local raw tree. Local manifests include the earlier failed capture retrieval (started just before final accounting files existed), retained as `fstor007-run1-captures-early-partial.tar.gz`; final archives above are complete. No failed output was overwritten.

Cleanup: driver reported no remaining processes/mounts, then independent all-user `ps`, `findmnt`, `ss` captures showed no owned fixture workload or mount. A further `/proc` process/mount and exact gate-absence check precedes pruning. Owned runtime stores and private source/build tree were pruned; `PRUNED.txt` lists exact removed paths. Text evidence and hashes remain, dependency targets remain untouched. Remote `SHA256SUMS` digest: `27f7ba1095def40cc0586aa5a155186f83533f26e920a402593138308d321047`. This is not a product fix or K-row disposition.

Tech lead options: (1) accept this as a scoped quiet-host counterexample and leave original attribution open; (2) obtain a quiet nuc-equivalent window, bounded to ≤300 s, to isolate host/storage differences with the same driver; (3) if the decline repeats there untraced, run separate existing phase profiling and external blocked-I/O attribution. Do not change durability, timeouts, garbage collection or product code based on the current evidence.

## Initial intel2/amd observations (not attribution)

- At 2026-11-13 21:46:41 UTC, intel2 had Task GG's TSan three-member cluster, two FUSE clients and Python tests; PID 2903621 alone reported 160% CPU. Load 9.37/6.05/5.98. All-user task listing, mount table, listening ports, memory and disk state retained. This is evidence of interference, not a throughput measurement.
- At 21:46:57 UTC, amd-395 had Task GB's `test_d4_plateau.py`, three `efsd` and FUSE; PID 2815779 reported 136% CPU, with additional RXE workers. Load 12.08/5.80/3.82. `/tmp` is tmpfs, `/data1` is NVMe: a future amd store must use disk, not `/tmp`.
- Neither cooperative gate existed in these snapshots. This does **not** establish quietness or reserve a host. No lock was acquired, fixture started, port claimed, or foreign process/mount/store altered. No remote scratch was created, so no remote fixture cleanup was needed.
- Retained K133 evidence reports the decline both with four own files and GC disabled. Those are useful counterexamples to an explanation requiring shared-file contention or orphan collection; the shared busy host prevents excluding host interference or treating them as controlled causal proof.
- Source verification: retained driver `scripts/evidence/task-gb/k133_growth.py:74-94` starts three fault-build members, leaders on member 3, two mounts, four writers, 1 MiB rewrite at offset zero followed by fsync. Lines 97-105 divide acknowledgements by a fixed 30 seconds while synchronously running `sample()` (recursive store walks and management requests, lines 24-71). The first sample is at t≈0; delays are not included in the denominator. This is a measurement limitation, **not proof** that the reported fall is a sampling artifact.

## Hypotheses and discriminating evidence

| Hypothesis | Evidence needed; present proof |
| --- | --- |
| Foreign CPU, disk or shared-filesystem writeback interference | Known quiet window plus all-user tasks, CPU/disk/PSI deltas throughout; baseline then independent fresh-store repeat. Both hosts currently fail the prerequisite. Low daemon CPU does not exclude I/O or sleeping waits. |
| Metadata/log history or compaction | Match decline to existing daemon KV/compaction/snapshot telemetry and accumulated operations, compare fresh store versus continued same-store windows in a later reviewed driver. `src/server/raft_host.c:4326-4363` triggers snapshots by log bytes, not elapsed 90 seconds; no 90-second mechanism established. |
| Filesystem-wide durability/writeback | `src/server/reclaim.c:717-720` describes two syncfs per checkpoint. Correlate I/O pressure and blocked stacks on a separate attribution run; do not weaken durability to improve a score. |
| Packing, data growth or original sampler overhead | Own-file full chunks were reported with no packed segments; reproduce that accounting after timing. Separate lightweight timing from recursive scans; compare retained sampler only after the decline repeats untraced. No current packing attribution. |
| Warmup/initial burst | Keep t=0 through 150 s; compare 0–30, 30–60, 60–90 and 90–150 s, including writer distribution and pwrite/fsync times. Do not discard the first 90 seconds as warmup. |

Graph navigation preceded source verification: `graphify query 'throughput falling write fsync'`, `graphify explain client/write`, `graphify explain server/raft_host --all`. The graph exposed the writeback/write component and fixture catalogue; these links select source to inspect, not runtime coverage.

## Reproduction driver and method

New scripts are diagnostic only:

- `scripts/evidence/throughput-decay/measure.py`: same 3-member/2-mount/4-own-file/8-chunk/offset-zero/fsync semantics and 1 GiB quota per member as the retained control. Buffered FUSE I/O over TCP, fault-build daemon with no enabled fault hooks. No timeout or durability settings changed. Actual monotonic 10-second windows, per-writer completed operations/errors and summed pwrite/fsync durations; final drain is distinct from the measured interval. No recursive store scan or management request during timing. Python timing/counter overhead remains; an uninstrumented client/server baseline precedes optional `--profile` attribution. Profile uses existing `EFS_WRITE_PROF` (`raft_host.c:709-724`), which emits only per 10,000 proposals and may yield no histogram in a short run.
- `host_capture.py`: read-only all-user processes/mounts/ports and `/proc` CPU, disk, VM and pressure counters every approximately 5 s, max 60 snapshots. It never asserts quietness automatically. Resource capture itself has overhead; compare a reduced capture only if repeat evidence warrants it.

Prerequisites: tech lead supplies a known quiet authorized-host window with no other investigation workload, normal Linux build/FUSE dependencies, a new source checkout and absent fixture root on `/data1`. Read all-user processes/mounts/ports/resources before starting. The workload driver atomically mkdirs the specified host's cooperative lock and records task/PID/ownedroot; existing lock means refusal, never steal it. The lock does not exclude tech lead sessions. `--quiet-window` records authorization/screening context, not automated proof. The user authorized the three ORCD hosts; host capture still decides whether a run is uncontaminated. Abort qualification on any unexpected concurrent investigation; retain the run and mark contaminated, not PASS/FAIL performance.

From the isolated source checkout, with `$EV` a new `/data1/efs/evidence/throughput-decay-<run>` directory outside Git:

```sh
mkdir -p "$EV"
git rev-parse HEAD > "$EV/source.txt"
git diff --binary > "$EV/diagnostic.diff"
make -j4 EFS_FUSE_PREFIX="$EV/fuse" all tests/faults/efsd > "$EV/build.log" 2>&1
sha256sum tests/faults/efsd efs-fuse efs-mgmt > "$EV/binaries.sha256"
python3 scripts/evidence/throughput-decay/host_capture.py --count 60 > "$EV/host.jsonl" 2>&1 &
CAPTURE_PID=$!
python3 scripts/evidence/throughput-decay/measure.py --source-commit be9f4eb5434f369cb632883c6da0a236150a27f0 --owned-root "$EV/fixture" --quiet-window '<confirmed window>' --seconds 150 > "$EV/measure.jsonl" 2>&1
wait "$CAPTURE_PID"
```

Inspect build success before proceeding to either Python command; commands are deliberately not an unattended pipeline. The driver has a 300 s alarm covering fixture setup/work/drain and retains fixture/logs on failure. Harness cleanup targets only its own children/mounts; cleanup may extend past the alarm and must be checked. On a writer drain failure, retain descriptors until process exit; do not remove scratch. Independently check all-user `ps`, `findmnt`, `ss` for the exact owned fixture/process identities and inspect harness notes. Retain daemon/client logs and small outputs, hash them with exact commands/environment/source/build metadata. Only after cleanup verification prune owned data stores/generated payloads, write `PRUNED.txt`; never remove another owner's lock or tree. No scratch deletion is automated.

First run is fresh-store and untraced. Repeat once on another fresh owned root only if the quiet first run provides interpretable results. If decline repeats, use a separate fresh run with `--profile`, then targeted external blocked-stack/I/O tracing if justified; record instrumentation overhead. Store accounting and pack/metadata sizes should be taken after timing, before pruning. Future same-store history controls need a reviewed extension; current driver does not claim them.

## Validation and retained evidence

**PASS, narrowly scoped:** both scripts compile with `python3 -m py_compile scripts/evidence/throughput-decay/*.py`; both `--help` paths exit 0 locally. **PASS, scoped:** Linux fixture startup/shutdown, workload completion, independent post-run process/mount checks on fstor007 (results below). **NOTRUN:** data readback/integrity gate, traced attribution, product regression tests (no product changes). A workload's `PASS-workload-only` means no operation errors and drained workers; it is not a quietness, data-integrity or performance verdict.

Raw captures and script copies are outside Git at `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/raw/`; `manifest.sha256` records hashes. `intel2-preflight.txt` SHA256 `f8596310aec5517db8590db71a679801da2188870c39aceaa93db023035cbeae`; `amd-preflight.txt` `7023be01d8af54ab9e3518453514db7fc02b1cb703f3719d7670eeed70700bde`. Exact remote inspection command for each was `ssh -o ConnectTimeout=10 HOST 'date -u; hostname; uptime; ps -eo user,pid,ppid,etimes,pcpu,pmem,args --sort=-pcpu; findmnt; ss -lntup; free -m; df -h /tmp /data1; if test -d LOCK; then ls -la LOCK; cat LOCK/*; fi'`, HOST/LOCK respectively intel2 and `/tmp/efs-intel2-four-task-gate.lock`, amd and `/tmp/efs-amd-investigation-gate.lock`. Initial intel2/amd screening built no binary. Subsequent fstor007 build identity is recorded below. Original nuc K133 captures remain at the earlier page's `~/efs-artifacts/taskGB-20261113-k133/`; not altered or independently rehashed here. This reproduction does not depend on access to those private captures.

Remaining dependency: tech lead review of the fstor007 counterexample and a quiet nuc-equivalent window if exact historical-host attribution is required. The evidence supports neither a product fix nor dismissal of the original observation as host load.

## Scripts

Reproduction and summary scripts of this investigation, in addition to those named above:

- `scripts/evidence/throughput-decay/flush_control.py`
- `scripts/evidence/throughput-decay/stage_a_gate.py`
- `scripts/evidence/throughput-decay/stage_a_perf.py`
- `scripts/evidence/throughput-decay/stage_a_probe.py`
- `scripts/evidence/throughput-decay/stage_a_probe_target.py`
- `scripts/evidence/throughput-decay/stage_a_run.py`
- `scripts/evidence/throughput-decay/stage_a_summarize.py`
- `scripts/evidence/throughput-decay/summarize.py`
- `scripts/evidence/throughput-decay/summarize_block.py`
- `scripts/evidence/throughput-decay/summarize_control.py`
- `scripts/evidence/throughput-decay/summarize_trace.py`
- `scripts/evidence/throughput-decay/summarize_xfs.py`
- `scripts/evidence/throughput-decay/trace_windows.py`
