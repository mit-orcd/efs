# Deep-directory phase-only attribution sidecar

Verdict: **unit/integration PASS; Linux/live attribution NOTRUN**. Linked gate:
[recurring deep timeout](../../docs/status/2026-11/mac-deep-nesting-20261120.md).
This implements Stage 1 collection, not a product latency fix or acceptance.
Code source: `73b5694784b36f537cd0171b095ad8ddf31d0d3a`, based on normal product
`b5462cf0350a4ef7bf007bba28a23620631e3d3a`. No product binary changed or built.

## Selection and behavior

For a future fresh coordinator-selected diagnostic identity, preparation accepts
`--diagnostic deep-phase-only` only with a `mac-continuous-diagnostic-...` identity.
The existing exact-source/hash checks, normal binary requirement, quota/resource
settings and denied leases remain. `deep_phase_only.py` is staged and hashed
with the other harness sources. No prepare/start/deploy command was run here.
After review, use the existing `prepare_continuous.py LOCAL IDENTITY BUILD_DIRECTORY
--diagnostic deep-phase-only` preparation interface; selection/start/closure remain
the coordinator's responsibility. Never edit a prepared or active manifest to
activate this mode.

Coverage preserves its full-suite argv, `--suite all --jobs 1`, original case
order, per-case 15-second deadlines and 1200-second outer bound. It completes at
most one coverage round, then marks coverage DRAINED without touching workload
processes. Interrupted, partial or timed-out coverage retains the existing halt
semantics. Normal mode passes the inherited environment directly as before;
phase-only mode adds only `EFS_POSIX_PHASE_SOCKET` and `EFS_POSIX_PHASE_CLIENT` to
the suite child. No server/client profiler or PYTHONPATH observer is enabled.
Inherited observer/profiler settings refuse phase-only admission.

The sidecar is a receive thread in the owned coverage process, not another
service. Its short private Unix socket is on `/tmp`, never the EFS mount. It
retains at most 32 phase records of at most 512 bytes, receives at most 4096
datagrams, and counts invalid/overflow/receive-limit events. Final drain is
bounded to 32 datagrams with a 50 ms receive timeout; only its private temporary
directory is removed. No syscall wrappers or high-frequency host polling run.

The existing suite's base-case phase events are joined using `spawned.worker`
and child `pid/worker`, not the suite parent's pid or arrival order. Duplicate
or reversed phase timestamps suppress interval inference. Missing endpoints
produce no interval; foreign/missing/duplicate spawn identities do not produce
a worker join. The last event and missing datagrams never prove a stuck syscall.
A wall/monotonic anchor and paired intervals are stored under `deep_phase` in the
existing compact coverage receipt, along with unchanged deep-case verdict/detail
pairs and suite exit when available. Partial TSVs are not promoted to results.
Beyond-64's verdict is retained; this stage does not add phase markers to its body.

Cancellation testing found a pre-existing runner race: SIGTERM during `Popen`
could unwind before the new child was assigned to its owner. The runner now
installs its handler before spawning, remembers a stop during that interval,
and terminates/reaps the assigned private process group. It does not change
suite argv, deadlines or normal environment. A deterministic regression injects
SIGTERM inside the Popen return window. Existing cancellation checks also pass.

## Reproduction and results

Local environment: macOS/Darwin arm64, Python 3.15.2, standard library only.
No cluster, transport, mount, payload or distributed fixture applies to these
unit tests. Real OS tests create short-lived Python sleep processes and private
Unix sockets; synthetic runners exercise full-suite argv and compact verdicts.
The sandbox initially denied Unix socket bind; rerunning the local-only test
with socket permission passed. No remote access was used.

```sh
python3 tests/test_soak_deep_phase_only.py
python3 tests/test_soak_continuous_coverage.py
python3 tests/test_soak_prepare_continuous.py
python3 tests/test_soak_start_continuous.py
python3 tests/test_soak_deep_phase.py
python3 tests/test_refit_test_budgets.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

- Phase-only: nine tests PASS (1.366 seconds); worker join/order/loss bounds,
  disabled/missing/full-socket sender, unchanged normal mode, exact suite/verdicts,
  one-round limit, real timeout/cancellation, receive cap and owned socket cleanup.
- Coverage six, preparation eight, startup eleven, existing deep-probe fifteen
  tests PASS; budget catalogue regression PASS. The new suite is registered in
  Makefile and `tests/budgets.tsv` with a 30-second ceiling.
- Graph rebuilt: 21,704 nodes, 91,284 edges; eight known-bug checks PASS.
  All thirteen graph tests PASS (62.578 seconds).
  Existing parser gaps remain one partially parsed header, 85 symbol-free inputs
  and 2,452 unresolved calls. An initial test against the stale stored graph
  failed two FileID-route checks (17 answers versus 18 routes); the in-place
  canonical rebuild resolves that mismatch. Generated graph bulk is not committed.

The existing coverage cancellation test's PID marker is now atomically published
so the test cannot read an empty partially written file. One private socket
directory from the failed pre-fix cancellation test was explicitly removed;
post-fix timeout/cancellation tests verify cleanup. No live fixture was modified,
no campaign created, no profiler activated, and no acceptance claim changed.
Parent Linux verification/review and a later selected diagnostic deployment remain
required; a diagnostic pass will not close the original normal-binary timeout gate.

## Startup marker gap follow-up

Source `0923efc59bedead78620afaa7f95a2617f4d857d`: **PASS** for the scoped
collector change; live attribution still **NOTRUN**. The suite parent emits
`spawned` after `Popen` returns and the worker emits `worker-entry` at entry to
`_worker_main`. Child entry can precede the parent's marker. Neither datagram
arrival order nor the parent marker alone measures total process startup.

The new `startup` object reports a measured nonnegative interval only for one
joined spawn/worker-entry pair with ordered timestamps and valid child-phase
order. Its scope explicitly says post-Popen parent marker to worker entry,
not total startup. Otherwise it reports `status=unknown`, `duration_ns=null`
and a reason: missing/ambiguous spawn, missing/duplicate entry, worker mismatch,
invalid child-phase order, or spawn marker after worker entry. No negative or
invented zero delay is reported. A genuine equal-timestamp pair may measure zero.
`phase_order_scope=worker-events-only` makes the existing `phase_order_valid`
meaning explicit; a late parent marker does not invalidate paired child phases.

Reproduction: rerun `python3 tests/test_soak_deep_phase_only.py` and
`python3 tests/test_soak_continuous_coverage.py` on the local environment above.
All eleven collector tests PASS (1.471 seconds), including both datagram arrival
orders, missing/duplicate/mismatched endpoints, equal timestamps and late-parent
markers; all six lifecycle tests PASS (5.407 seconds). Retention/receive bounds,
argv, environment, deadlines and ownership are unchanged. No new graph claim,
Linux build, profiling activation or active-fixture access accompanies this delta.

Parent integrated startup correction as eea12c68e and evidence e3087ce95. A parent baseline run exposed a test-only publication race: owned.json existed before its JSON write completed. Test marker publication now writes a sibling temporary file and atomically replaces it. No product/collector behavior changed for that correction. Updated collector11 and coverage6 tests PASS; active normal08 remains frozen and the diagnostic is undeployed.
