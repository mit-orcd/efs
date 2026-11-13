# Within-run rewrite throughput decline: quiet-host follow-up (Nov 13)

## Verdict and scope

**NOTRUN / INCONCLUSIVE:** whether the reported 20 to 6 ops/s decline is a product effect, and its cause. Linked finding: [K133 investigation, section 4](k133-store-growth-20261113.md#4-the-throughput-fall). No new defect or K-row closure claim. No product change, diagnostic product diff, merge or push. Tech lead review is required before any product fix. Host screening and source review completed; Linux workload/build/attribution NOTRUN because both permitted shared hosts had other investigation workloads. No repeat-until-green attempt.

Isolated checkout `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/efs`, branch `investigate/throughput-decay-20261113`. Exact base: `8b619076a3915529a91e7e89ab91a55fadd51440`, verified from shared `devel` before cloning with `git clone --no-hardlinks --no-checkout /Users/mike/git/efs work/efs` and checking out that explicit hash. Source and existing guidance/K106/K133/K136/K137 were read only. Status rows and `docs/status/README.md` remain unchanged by explicit instruction.

## Observations (not attribution)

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

## Prepared reproduction (Linux live validation NOTRUN)

New scripts are diagnostic only:

- `scripts/evidence/throughput-decay/measure.py`: same 3-member/2-mount/4-own-file/8-chunk/offset-zero/fsync semantics and 1 GiB quota per member as the retained control. Buffered FUSE I/O over TCP, fault-build daemon with no enabled fault hooks. No timeout or durability settings changed. Actual monotonic 10-second windows, per-writer completed operations/errors and summed pwrite/fsync durations; final drain is distinct from the measured interval. No recursive store scan or management request during timing. Python timing/counter overhead remains; an uninstrumented client/server baseline precedes optional `--profile` attribution. Profile uses existing `EFS_WRITE_PROF` (`raft_host.c:709-724`), which emits only per 10,000 proposals and may yield no histogram in a short run.
- `host_capture.py`: read-only all-user processes/mounts/ports and `/proc` CPU, disk, VM and pressure counters every approximately 5 s, max 60 snapshots. It never asserts quietness automatically. Resource capture itself has overhead; compare a reduced capture only if repeat evidence warrants it.

Prerequisites: tech lead supplies a known quiet intel2/amd window with no other investigation workload, normal Linux build/FUSE dependencies, a new source checkout and absent fixture root on `/data1`. Read all-user processes/mounts/ports/resources before starting. The workload driver atomically mkdirs the specified host's cooperative lock and records task/PID/ownedroot; existing lock means refusal, never steal it. The lock does not exclude tech lead sessions. `--quiet-window` is a human coordination reference, not automated proof. Abort qualification on any unexpected concurrent investigation; retain the run and mark contaminated, not PASS/FAIL performance.

From the isolated source checkout, with `$EV` a new `/data1/efs/evidence/throughput-decay-<run>` directory outside Git:

```sh
mkdir -p "$EV"
git rev-parse HEAD > "$EV/source.txt"
git diff --binary > "$EV/diagnostic.diff"
make -j4 all tests/faults/efsd > "$EV/build.log" 2>&1
sha256sum tests/faults/efsd efs-fuse efs-mgmt > "$EV/binaries.sha256"
python3 scripts/evidence/throughput-decay/host_capture.py --count 60 > "$EV/host.jsonl" 2>&1 &
CAPTURE_PID=$!
python3 scripts/evidence/throughput-decay/measure.py --owned-root /data1/efs/evidence/throughput-decay-<run>/fixture --quiet-window '<confirmed window>' --seconds 150 > "$EV/measure.jsonl" 2>&1
wait "$CAPTURE_PID"
```

Inspect build success before proceeding to either Python command; commands are deliberately not an unattended pipeline. The driver has a 300 s alarm covering fixture setup/work/drain and retains fixture/logs on failure. Harness cleanup targets only its own children/mounts; cleanup may extend past the alarm and must be checked. On a writer drain failure, retain descriptors until process exit; do not remove scratch. Independently check all-user `ps`, `findmnt`, `ss` for the exact owned fixture/process identities and inspect harness notes. Retain daemon/client logs and small outputs, hash them with exact commands/environment/source/build metadata. Only after cleanup verification prune owned data stores/generated payloads, write `PRUNED.txt`; never remove another owner's lock or tree. No scratch deletion is automated.

First run is fresh-store and untraced. Repeat once on another fresh owned root only if the quiet first run provides interpretable results. If decline repeats, use a separate fresh run with `--profile`, then targeted external blocked-stack/I/O tracing if justified; record instrumentation overhead. Store accounting and pack/metadata sizes should be taken after timing, before pruning. Future same-store history controls need a reviewed extension; current driver does not claim them.

## Validation and retained evidence

**PASS, narrowly scoped:** both scripts compile with `python3 -m py_compile scripts/evidence/throughput-decay/*.py`; both `--help` paths exit 0 locally. **NOTRUN:** Linux setup/cleanup, workload correctness/data readback, quiet throughput repeat, growth accounting, traced attribution, product tests (no product changes). A workload's `PASS-workload-only` means no operation errors and drained workers; it is not a quietness, data-integrity or performance verdict.

Raw captures and script copies are outside Git at `/Users/mike/Documents/Codex/2026-11-13/efs-throughput-decay/work/raw/`; `manifest.sha256` records hashes. `intel2-preflight.txt` SHA256 `f8596310aec5517db8590db71a679801da2188870c39aceaa93db023035cbeae`; `amd-preflight.txt` `7023be01d8af54ab9e3518453514db7fc02b1cb703f3719d7670eeed70700bde`. Exact remote inspection command for each was `ssh -o ConnectTimeout=10 HOST 'date -u; hostname; uptime; ps -eo user,pid,ppid,etimes,pcpu,pmem,args --sort=-pcpu; findmnt; ss -lntup; free -m; df -h /tmp /data1; if test -d LOCK; then ls -la LOCK; cat LOCK/*; fi'`, HOST/LOCK respectively intel2 and `/tmp/efs-intel2-four-task-gate.lock`, amd and `/tmp/efs-amd-investigation-gate.lock`. No new binary was built: build identity NOTRUN. Original nuc K133 captures remain at the earlier page's `~/efs-artifacts/taskGB-20261113-k133/`; not altered or independently rehashed here. This reproduction does not depend on access to those private captures.

Remaining dependency: a confirmed quiet host window. Tech lead options are to provide it and run the prepared baseline, or defer the timing claim. The current evidence supports neither a product fix nor dismissal as host load.
