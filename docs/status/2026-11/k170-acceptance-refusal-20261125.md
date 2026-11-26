# K170 acceptance-gate refusal: scoped fix, Linux qualification pending

Purpose: preserve an explicit pre-body acceptance-gate deadline refusal through
FUSE stores, including an exact short count when previous pieces were accepted.
Verdict: local regression and affected controls PASS; full Linux, mounted and
full-suite qualification of this change NOTRUN. K170 remains HOLD; soak stopped.

## Identity and reproduction

Base source: `6c96f5458edc76b091ee23ce626094c4b10588c2`. The fix is the commit
containing this note on private branch `review/k170-acceptance-refusal`; record
`git rev-parse HEAD` and binary hashes with any Linux deployment. It contains no
logging from diagnostic-only commit `6f2b73b6258cc44a8872e19ae0225340a61e949a`.

Local environment: macOS arm64, system `cc`, Python 3, temporary extracted C
executables; no cluster, network transport, mount, direct/buffered kernel I/O,
quota or remote execution. Real production gate, three cache wrappers and two
FUSE store functions are extracted. Receive copy, storage and clock are modeled.
Each executable runs one request, 10–37 bytes, using 16-byte modeled chunks;
append and ordinary store paths run separately. No live workload is implied.

From the checkout root:

```
python3 tests/test_write_gate_refusal.py
EFS_TEST_SANITIZE=1 python3 tests/test_write_gate_refusal.py
python3 tests/test_write_acceptance_gate.py
python3 tests/test_write_budget.py
python3 tests/test_wb_runtime.py
python3 tests/test_k122_flush_direct.py
python3 tests/test_pressure_wait_budget.py
python3 tests/test_k170_drain_scratch.py
```

Prerequisites: C compiler with pthreads (ASan/UBSan for the second command) and
Python 3. The new test honors `CC` and sanitizer/memcheck controls, uses temporary
files, disables assertion core dumps, and bounds each child to 5 seconds
(sanitizer-adjusted). The test budget is 30 seconds. TemporaryDirectory removes
all generated files; no daemon or mount cleanup is needed. Registered in the
normal test target, budget catalogue and sanitizer fixture lists.

## Proven defect and change

`write_accept_begin` returned an undifferentiated `-1` at its inherited deadline.
The full-owned and patch wrappers returned the same value for a refused gate
and a cache/store failure. The FUSE full-chunk fallback consequently reported
EIO without ever calling the backend when both gates had expired. A second
chunk could also fail this way after a first chunk had already been accepted.
The production-extracted reproduction on the base proved both cases separately
from a genuine store-plus-patch failure.

The gate now returns explicit `-EAGAIN`; all three cache wrappers preserve it
before calling their inner body operation. The ordinary FUSE store refuses
without copying/retrying. The vector store releases its current buffer and
stops, returning `-EAGAIN` if no piece was accepted, or exactly `size-left` for
the prior accepted prefix. No consumed receive-buffer bytes are copied again.
A short count is allowed only for this explicit pre-body gate refusal.

All five gate callers were audited: the full-owned, regular patch and sparse
patch wrappers preserve refusal; `efs_client_write` and
`efs_client_write_no_replicate` retain their existing `EFS_ERR_BUSY` mapping.
Neither their body execution nor reservation cleanup changes.

## Results and limits

The new test passes 26 production-path controls, native and ASan/UBSan: normal
and append stores; first/second whole chunk; initial partial and partial tail;
full-owned fallback patch; multi-chunk rest refusal and successful fallback;
ordinary store refusal; real copy error even at expiry; and generic inner
partial failure. It checks exact accepted bytes, EOF, balanced allocation/free,
no leaked acceptance slots, no fallback writeback on refusal, and one append
pin/stripe release. Restoring the lossy wrappers fails the EAGAIN assertion.
All seven affected scripts listed above pass locally (including the new one);
the old acceptance test's expired-gate expectation now requires `-EAGAIN`.

A generic patch may have accepted some inner chunks before returning `-1`.
That existing behavior is **not** converted to short success: the regression
explicitly preserves EIO when an inner rest patch partially accepts and fails,
then writeback fails. This change is not a general partial-storage-failure fix.
No blanket inference from the current clock relabels real failures.

Append coverage proves sparse-wrapper/store behavior and local pin/stripe
ownership only. Metadata-owner append reservation/retirement and real mounted
append short-write behavior remain unqualified by this fixture; those
protocols are unchanged.

The historical 32-writer mounted EIO remains an independently observed open
failure with an unproven cause. Parent-run controlled 16-writer release/deadline
and normal integrity runs passed on the base; five diagnostic late-release
repetitions produced application EAGAIN but no EIO/branch capture. Those facts
neither establish this path as the historical cause nor qualify this new fix.
Linux source/binary-bound rebuild, mounted prefix checks and full gates remain
required before merge. No remote run, merge, push or soak restart was performed.
