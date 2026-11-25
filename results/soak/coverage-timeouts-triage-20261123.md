# Recurring coverage timeouts: pinned-source triage, 2026-11-23

Purpose: original continuous-soak coverage latency gate. Product verdict remains
FAIL / CAUSE OPEN. Six native controls PASS; four observer regression programs
PASS. Current-source EFS reproduction and product-fix validation NOTRUN.
No product change, diagnostic deployment, shared merge or remote action.

Exact inspected/tested source: `08f70f62955a95ab5f14741da3462d860d71c45a`.
Product/harness comparison with `7bed2d6c8f567a0ab5666c75bbc3c81049b94825`
shows no changes in `tests/posix/posix_suite.py` or `scripts/soak/`.
Suite SHA256: `08e7c4476648cf0a7cb4090147165042e3b373687b383e76e77547624f063424`.
Local environment: macOS 27.2.1 arm64, Python 3.15.2 / Clang 21.0.0;
ordinary temporary filesystem, buffered I/O, no EFS binaries or transport.
No build performed. Fixtures are at most 300 one-byte files per case, eight
threads only in concurrent-create; cases run separately with jobs=1.

## Evidence kept separate by case

Frozen `coverage-round-5-review.json` covers rounds 0–5; this is a historical
snapshot, not a claim about the latest live round. Whole-case failures:

| Case | Deadline | Failures in snapshot | Current phase evidence / remaining discriminator |
| --- | --- | --- | --- |
| concurrent_creates_same_dir | 15s | 6 | Eight threads × 20 create/write/close; observer distinguishes open, buffered write, context exit and listing. Overlapping worker totals cannot be added as wall time. |
| dir_many_files | 75s | 6 | 300 create/write/close, list, 300 unlink, list. Older diagnostic reached 250 creates at 72.741s; original failure localized to creation loop on that older source only. Existing 25-file markers need finer open/close attribution. |
| mtime_monotonic_many_writes | 15s | 6 | Initial fixture plus 80 append/open/write/close/stat/check cycles. Current collector distinguishes regions; no backward-mtime assertion established. |
| names_crazy_dirs | 15s | 6 | 30 mkdir/write/read/list plus unlink/rmdir-retry sequences. Indexed markers present; delayed rmdir retries remain distinct from publication and mkdir hypotheses. |
| names_crazy_roundtrip | 15s | 4 | 30 write/read pairs, listing, unlink loop, final listing assertions. No operation-level markers in this case; directory-name evidence cannot be transferred. |
| dir_readdir_listing | 15s | 1 | 50 create/write/close regions precede listdir and external ls. Collector distinguishes these; timeout is not proof of stalled READDIR. |

Older [mtime close evidence](mtime-close-profile-20261122.md) on source `5a0ecccca`
used three loopback daemons, four mounts, eight workers and synthetic 16ms delays
before real durability syscalls. Its 60s diagnostic completed 80 iterations in
35.845s; 69 slow CLOSE-PROF samples attributed 5532ms to PUT and 10261ms to REPORT.
Those samples omit calls below 100ms and are not an exact census. This supports
publication work as a discriminator, not a current VM cause. The earlier 20.174s
aggregate is a different diagnostic, not a before/after comparison.

[Many-files history](many-files-timeout-20261120.md) already includes retained
CREATE proof reuse and single-record REPORT outer-hold fixes. Do not propose
those historical repairs again as the explanation for current recurrence.
No durability barrier, ReadIndex, retry, resource guard or deadline is relaxed.

## Reproduce local controls

From this private clone, with Python 3 and local Unix datagram sockets allowed:

```sh
python3 scripts/evidence/coverage-timeouts/native-controls.py
python3 tests/test_soak_listing_phase_only.py
python3 tests/test_soak_mtime_phase_only.py
python3 tests/test_soak_names_phase_only.py
python3 tests/test_concurrent_create_observer.py
```

The native script accepts no mount/host argument, runs each case once, retains
only case verdict/timing/identity and verifies empty fixtures. Temporary files
are removed automatically. The suite keeps default 15s and many-files 75s;
outer 30/90s subprocess bounds allow harness cleanup and are not acceptance gates.
The three phase suites passed 7/6/6 tests. Concurrent observer passed its native,
provenance, bounded-event and original-watchdog controls; injected 15s failure
returned after 16.184s including cleanup. These deliberately injected failures
are successful watchdog controls, not naturally reproduced EFS failures.
Initial restricted attempts failed temporary socket bind with EPERM; retained
separately, then rerun with local socket permission. Neither is a product failure.

Native elapsed time includes runner startup and cleanup:

- `concurrent_creates_same_dir`: PASS 0.200s; fixture empty.
- `dir_many_files`: PASS 0.238s; fixture empty.
- `mtime_monotonic_many_writes`: PASS 0.190s; fixture empty.
- `names_crazy_dirs`: PASS 0.268s; fixture empty.
- `names_crazy_roundtrip`: PASS 0.365s; fixture empty.
- `dir_readdir_listing`: PASS 0.350s; fixture empty.

## Integration handoff and remaining gate

Existing `mtime_phase_only.py` and `listing_phase_only.py` collectors own sockets,
not workloads or containment. `prepare_continuous.py` does not expose them as
launch modes. `names_phase_only.py` covers directories, not roundtrip. A collector
PASS is not a remote-ready launcher verdict. Requested coverage-specific handoff
from integration; no remote launcher readiness is asserted here.

Next run requires fresh parent allocation, exact source/build hashes, owned
lease/cgroup/process lifetime, fixed resources, unique receipts, explicit closure
and payload pruning. Keep normal original-deadline baseline separate from an
instrumented diagnostic. Start with recurrent mtime to distinguish open vs
context-exit vs stat; if publication dominates, attribute REPORT admission,
RPC attempts and committed-apply response without dropping barriers. Run other
cases separately and retain failures. Roundtrip requires its own indexed marker
preparation and operation/AST equivalence tests. A narrow local control cannot
qualify the distributed soak or establish any of these root causes.

Active efs1/2/3 soak is read-only. ENOMEM and truncate EBUSY belong other owners;
`fcstor004-enomem-20261123-01` is held pending readiness and is not this owner's
execution grant. No allocation, tracing, load, restart or cleanup was attempted.

## Evidence identity

Read-only active-run manifest: `/Users/mike/Documents/Codex/efs-soak-devel-24h-20261122-01/run.json`.
Manifest binary SHA256 values (not rebuilt or executed here):

- `efsd`: `73819a0a620ceb148f246aa220f76242a84a20aa55beffb3ab3ffd9b96e40b8a`.
- `efs-fuse`: `ded4b35f8e356a60bc7c3085ecc26f5f3bd3674a5268b47792f979f661a23824`.
- `efs-mgmt`: `14b22af11c446a4a68069158cd550cbcb10357250a044b7fc9d9d6577c8f6aa7`.

Local retained compact receipts/logs: `artifacts/coverage-owner/` in this private clone.
No payloads retained. Input/receipt hashes:

- `/Users/mike/Documents/Codex/efs-soak-devel-24h-20261122-01/run.json`: `1bee141dce6b927d62cda70c6ddac7bb2086edf8d83d224e96917cf3b8ac1f29`.
- `/Users/mike/Documents/Codex/efs-soak-devel-24h-20261122-01/coverage-round-5-review.json`: `94d317617be6612c2dc348c739f5c9fa8c73beff012b6559ef354d56208972ae`.
- `artifacts/coverage-owner/native-six.json`: `ce6efeb6101e6aa81fcf7ecb0e48db7eaadab2c7fd02531de964efe60908e4c6`.
- `artifacts/coverage-owner/results.json`: `5ec0f44fe746ca99cd1664d6d5a9b24c17583a65b713554754b6e4543f1f2547`.
- `artifacts/coverage-owner/results-socket-enabled.json`: `e12ecf3e1d3236a89e2510df9e72977e1f5933db4630a986f0f1cfb1de2d89e9`.
