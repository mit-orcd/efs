# E5 — linear ReadIndex inbox retirement

Purpose: resolve E5 in [the third efficiency review](2026-11-29-efficiency-review3.md).
Local extracted-C correctness and operation-count verdict: **PASS**. Full Linux
build/test, TSan, product ASan, graph rebuild and documentation gates remain
**NOTRUN** here and are coordinated by the parent integration task.

Source base: `5ec3693989295a24b49e492b0bf647ba2171d67d`;
branch `agent/efficiency3-e5-readindex`. Tested changed-file SHA-256 identities:

- `src/server/raft_host.c`: `ce575c5d55da402070706b3c03e293a1b58845f10f8f3d354c583ba380ed16d9`
- `tests/test_raft_pending_reads.py`: `d45eb9ab4f74cf06ed95fd78ad21b856dc32c9c56c6b9491c1802bc0d138960f`

Retirement merges the ordered captured slots with the inbox using one cursor,
then performs the existing stable compaction. No heap allocation or bound
changes. Pointer identity, exact length and byte comparison still gate removal;
accounting, metrics, publication and acceptance handling are unchanged.

Slot stability was checked against all inbox mutation sites: admission appends
under `inbox_mu`; the sole pump's `host_inbox_take` removes a prefix outside
this helper, including before batch handoffs; shutdown clears the inbox only
after joining the pump. The helper keeps `h->mu` throughout capture, core
handling and retirement. Appends can race without shifting captured slots;
compaction reads each original slot before writing an earlier retained slot.

Environment: macOS arm64, Apple clang 21.0.0, Python 3.15.2. These are
source-extracted C fixtures, not product binaries or a cluster. Core/decoder
behavior is stubbed; no transport, storage, mounted I/O or quota is involved.
The pending fixture uses the production maximum occupancy of 256. Temporary
binaries are deleted automatically. From the repository root:

```sh
python3 tests/test_raft_pending_reads.py
EFS_TEST_SANITIZE=1 python3 tests/test_raft_pending_reads.py
python3 -m py_compile tests/test_raft_pending_reads.py
```

All three commands exited 0. Positive fixture builds honor `sanitize_env`
(`EFS_TEST_TSAN`, `EFS_TEST_SANITIZE`, `EFS_LEAK_WRAP`) and preserve custom
`EFS_TEST_CFLAGS`. Negative mutant builds use native flags unless custom flags
explicitly request sanitization.

The new performance assertion failed against the unmodified baseline. The
review's full-occupancy count was 32,896; the changed helper evaluates 256
candidates with all 256 accepted and 128 with alternating ordinary frames.
The latter verifies retained FIFO, bytes and consumed metrics. Existing
partial/refused/decode-error, one-time note/timing and raced ordinary/canonical
arrival checks remain. New controls alter pointer identity, length and bytes
during core handling and require retention. Removing each corresponding guard
kills the mutant; disabling retirement is also killed by the existing negative.

The following commands exited 0: `python3 tests/test_queued_read_control.py`,
`python3 tests/test_read_control_host.py`, `python3 tests/test_readindex_result.py`,
`python3 tests/test_read_waiters.py`, `python3 tests/test_readindex_operation.py`,
`python3 tests/test_readindex_admission.py`, `python3 tests/test_raft_read_admission.py`
and `python3 tests/test_raft_read_probe.py`.

`python3 tests/test_readindex_publish.py` exited 1 on Apple clang: four unused
static-inline helpers in the extracted fixture fail `-Werror`. No gate was
weakened; Linux verification remains required. An intermediate metric assertion
also failed because its fixture had diagnostics disabled; enabling diagnostics
corrected the fixture, and native/ASan reruns passed.

Raw logs are retained outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes3-20261129/e5/`.
`baseline.log`, `metric-fixture-failure.log`, `raft_pending_reads.log`, `asan.log`
and per-test logs retain failures and results. No live contention/latency or
throughput conclusion follows from these operation counts. Completion requires
parent review, combined probe refresh, Linux affected gates and ordinary
build/test/sanitizer qualification on the integrated source.
