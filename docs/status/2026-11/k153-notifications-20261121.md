# K153 — capacity/reclaim notification candidate

Verdict: **PASS local deterministic/native regressions; NOTRUN Linux FUSE build,
cluster load and live acceptance.** [K153](../k/K153.md) remains a candidate for
independent review/integration. No natural soak timeout cause is established.

## Source and environment

- Baseline: `65cc5b54f10ae423391571d3703ebe5f83059b4c`.
- Tested implementation: `ee7937d7613497be3c6111db3adb15572b2918ee`.
  The evidence/status/graph follow-up changes no runtime or test source.
- Isolated `fix/k153` clone under the fix chat's `work/efs`; no shared branch,
  repair worktree, campaign ledger, active process, VM or storage change.
- Darwin 25.6.0 arm64, Apple clang 21.0.0 (clang-2100.3.34.2), Python 3.15.2.
  CPU model/RAM sysctl was unavailable under the sandbox. No hardware claim.
- Native C harnesses compile production functions with pthreads, usually
  `-std=gnu11 -Wall -Wextra -Werror -pthread`; their committed scripts contain
  exact compile lines. The make-built bufpool test used the identical runtime
  sources before commit, stamped `EFS_BUILD_ID=65cc5b54f10a-dirty`; extracted C
  harnesses have no daemon build stamp. No daemon binary, network transport, cluster topology,
  disk fixture or buffered/direct-I/O workload. Storage/RPC completion and
  enumeration are adapters. Notification tests use real pool/condition/stripe
  code and actual threads; the budget test uses a deterministic clock.
- Pressure fixtures own 32 MiB, with `EFS_DCACHE_HARD_BYTES=33554432` and default
  64 MiB drain + 64 MiB read headroom. Requested body credit is 2 MiB, metadata
  credit 4096 bytes (8 MiB metadata ceiling). Test buffers are recreated and
  freed; no raw logs, payloads or runtime stores retained.

## Change and synchronization review

Admission registers one stack node with sixteen stripe interests. It arms its
predicate, rechecks reservation, and tries at most sixteen selections per pass.
A stripe interest is installed **before** trylock; a successful try removes it.
Every production append-stripe release uses the notifying unlock. Release
unlocks the stripe first and then latches matching interests under `g_bp_mu`.
A release before the condition wait therefore remains visible; a release before
arming is seen by the following reservation/stripe check.

Capacity release (body free, metadata free, unreserve, TLS credit destruction)
latches other admissions' predicates under the same pool mutex that protects
budget state. A caller's own scratch releases do not wake itself. Actual reclaim
progress includes its own thread: PUT-window completion, last publication-unit
writer, dcache pin release (including bodyless metadata), and read-cache store,
last unpin or pending cancellation/invalidation. These events can make retained
memory reclaimable without directly freeing a body. More than sixteen productive
cohorts can thus continue; a successful no-op drain does not self-notify merely
because it unlocked a stripe.

The condition wait atomically releases `g_bp_mu`, loops on spurious wakes, and
uses the absolute inherited monotonic deadline on Linux. Darwin computes a
relative condition timeout from that same monotonic deadline. Notifications do
not renew the budget. No inherited deadline uses one 800 ms fallback wait bound.
The public write deadline is rechecked before returning successful admission;
a late reservation is returned. Storage errors keep their original errno map;
refusal never frees retained data or consumes another thread's credit.

Lock order: cache/unit locks may enter pool notification (cache allocations
already enter that pool mutex); notification never takes a cache, unit, PUT or
append lock. PUT completion notifies after releasing its window mutex. The
condition wait holds no cache/append lock. Cancellation unlocks the wait mutex
before unregistering its stack node. There is one global condition variable,
no new worker, no per-wait allocation, and at most one node per admission.
The notification scan is O(active admissions), or O(16 × active admissions) for
stripe interests. No fairness guarantee or large-concurrency throughput claim.

## Reproduction and results

Prerequisites: local C compiler, Python 3, pthreads; graphify 0.9.97 for graph
checks. Run from the implementation commit's repository root:

```sh
python3 - <<'PY'
import subprocess
names = [
 'pressure_notifications', 'pressure_wait_budget', 'pressure_contention',
 'pressure_admission', 'pressure_cohort', 'pressure_background',
 'append_flush_budget', 'append_burst_clock', 'append_reserve_budget',
 'append_idle_publish', 'append_lock_attribution', 'wb_runtime', 'write_budget',
 'k122_flush_direct', 'put_window_deadline', 'put_window_callers', 'pub_units',
 'client_memory', 'u1_owned_write',
]
for name in names:
    subprocess.run(['python3', 'tests/test_' + name + '.py'], check=True)
PY
make tests/test_bufpool
./tests/test_bufpool
EXTRA_CFLAGS='-fsanitize=address,undefined' python3 tests/test_pressure_notifications.py
python3 tests/test_client_memory.py --sanitize
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

The 19 scripts and native bufpool test PASS. Both ASan/UBSan commands PASS.
Make's macOS build emits the pre-existing unsupported
`-Wno-stringop-truncation` warning. Scripts remove their temporary compilation
and fixture directories; `rm -f tests/test_bufpool` removes the local make binary.
There are no services or runtime stores to clean up.

The native notification test covers six pre-wait owners (body, metadata,
unreserve, credit destructor, watched stripe, PUT window), release across the
atomic wait boundary, eight competing waiters with exactly one winning the
whole available reservation, spurious wake, wait error and cancellation.
Integrated actual admission wakes on a real held-stripe release, frees the
owned 32 MiB body and returns the correct credit. Permanent pressure performs
one condition wait to a 60 ms deadline and retains the body on EAGAIN. Scheduler
lateness was 0–10 ms in observed native/sanitized runs; the deadline is never
renewed and late capacity is never accepted. This is not a hard real-time bound.

The deterministic budget test preserves the 900 ms late-stripe and 1200 ms
in-flight release cases, exact-deadline refusal, permanent pressure, four
storage-error mappings, expired entry and no-deadline fallback. Comparison:

| Scenario | Baseline timer sleeps | Candidate condition waits | Same outcome |
| --- | ---: | ---: | --- |
| Stripe releases at 901 (clock starts at 1) | 9 | 1 | success at 901 |
| In-flight owner releases at 1201 | 12 | 1 | success at 1201 |
| Permanent stripe pressure, deadline 1001 | 10 | 1 | EAGAIN at 1001, body retained |
| Capacity releases exactly at 901 deadline | 9 | 1 | EAGAIN; no credit |
| No caller deadline / no selectable inode | 8 | 1 | EAGAIN at 801 |

The permanent-stripe case reduces attempted flush selections from 160 to 16.
These are bounded deterministic work counts, **not CPU/throughput measurements**
or a demonstration that the natural soak timeout had this cause. The native
60 ms test confirms actual blocking without a periodic wake in stable pressure.

Reproduce the baseline independently (temporary local clone, no shared edits):

```sh
k153_baseline=$(mktemp -d /tmp/efs-k153-baseline.XXXXXX)
git clone --no-hardlinks . "$k153_baseline/efs"
git -C "$k153_baseline/efs" checkout 65cc5b54f10ae423391571d3703ebe5f83059b4c
(cd "$k153_baseline/efs" && python3 tests/test_pressure_wait_budget.py)
rm -rf "$k153_baseline"
```

Final canonical rebuild PASS: 22,362 nodes, 93,313 edges and eight known-bug
navigation checks. `tests/test_code_graph.py` PASS (13 tests, 70.840 s).

Graph navigation began with `graphify explain write` (ambiguous) and
`graphify explain fuse_pressure_flush`, then source ownership review. Rebuild
coverage gaps: protocol.h partially parsed at line 386, 86 code files with no
extracted symbols, and unresolved call edges. These are navigation limitations,
not runtime proof. An intermediate rebuild refused to publish because a test
input changed during extraction; the final rebuild runs with fixed inputs.

## Remaining review gates

- Independent parent review/test/integration; full Linux build and pthread clock
  path execution are NOTRUN on this macOS-only fix host.
- Sustained-load CPU/latency, thundering-herd cost and fairness need measurement
  on an authorized idle Linux fixture. Global broadcasts and list scanning are
  bounded by current admissions, but not benchmarked at production concurrency.
- Audit future append unlock sites and new reclaim-eligibility transitions:
  bypassing notification can leave a waiter until its unchanged deadline.
- Fault-only `EFS_FAULT_DRAIN_FILE` is sampled by allocation/reservation calls;
  removing the file alone is not a notification or proof of released capacity.
  A test using it must drive the owner to release the held allocations.
- No merge, push, deployment, live acceptance or changes to normal24h
  (`5a0ecccca`). Archived fsync/PUT/deep investigations remain separate.

## Parent review and Linux validation (2026-11-22)

Parent independently reviewed registration/recheck ordering, cancellation cleanup,
absolute deadline refusal, self-notification filtering and append/cache/unit lock
ordering. Native macOS notification, budget, client-memory, publication-unit and
PUT-window-caller regressions PASS. Linux efs3 (Fedora42 ARM64, kernel6.14.0-63,
GCC15.0.1, fuse3 3.16.2) ran the exact implementation ee7937d7613497be3c6111db3adb15572b2918ee:

```
python3 tests/test_pressure_notifications.py
python3 tests/test_pressure_wait_budget.py
python3 tests/test_pressure_admission.py
python3 tests/test_pressure_cohort.py
python3 tests/test_pressure_contention.py
make -j1 EFS_GIT_ID=ee7937d7613497be3c6111db3adb15572b2918ee EFS_GIT_DESCRIBE=k153-ee7937d76134 EFS_GIT_BRANCH=fix/k153 efsd efs-fuse efs-mgmt
```

All five Linux tests PASS, including CLOCK_MONOTONIC condition execution; unit
250MiB/no-swap/180s, elapsed1.122s, peak27.6MiB. Full build PASS under
512MiB/no-swap/600s, elapsed56.377s, peak333MiB. No live cluster test or service
restart. Build hashes: efsd cee4083921bb1043ac80781d9cb382dc33799c29b15e146feba5d03aa3e3e711;
efs-fuse d1315a4931e7b13451d0c084ede4a8543b5907534fd61c8d3b27c701f62994c2;
efs-mgmt 3702c1baa3e6c8b15d6b7ed3b9d0f3cb29b728b226ba6c4c697661e1fe9906af.
The full SHA was found in daemon/FUSE; management identity relies on exact build
input and hash, not an embedded full-SHA claim. Test/build units exited0 and were
inactive/MainPID0; owned process/mount absence verified before source/build/temp
trees were pruned. Compact receipts remain in
/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01/k153-parent-{linux-tests.txt,linux-closure.json,build.json,build.log}.

Reviewed for integration, not live acceptance: sustained-load CPU/broadcast
fairness remains NOTRUN. The ongoing normal24h deployment stays on5a0ecccca;
no claim that its timeout or flock failures are fixed. Original child evidence
above describes its earlier validation state; this section adds parent checks.
