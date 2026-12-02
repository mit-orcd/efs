# K170 nonappend acceptance-gate refusal: scoped Linux qualification PASS

Purpose: preserve an explicit pre-body acceptance-gate deadline refusal through
nonappend FUSE stores, including an exact short count when previous pieces were accepted.
Verdict: local and targeted Linux regressions plus mounted controls PASS on
7aed3306397654febc6874afe23965b8c0b5e120; scoped Linux qualification PASS with qualified latch/reclaim fixture corrections. Original full-suite incomplete/failure receipts and unrelated open gates are retained; soak stopped.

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
before calling their inner body operation. The ordinary nonappend FUSE store refuses
without copying/retrying. The nonappend vector store releases its current buffer and
stops, returning `-EAGAIN` if no piece was accepted, or exactly `size-left` for
the prior accepted prefix. No consumed receive-buffer bytes are copied again.
A short count is allowed only for this explicit pre-body gate refusal in
nonappend requests. Append retains the base fallback/error/return behavior;
the explicit wrapper result is treated as the same nonzero failure there.

All five gate callers were audited: the full-owned, regular patch and sparse
patch wrappers preserve refusal; `efs_client_write` and
`efs_client_write_no_replicate` retain their existing `EFS_ERR_BUSY` mapping.
Neither their body execution nor reservation cleanup changes.

## Results and limits

The new test passes 26 production-path controls, native and ASan/UBSan: fixed
nonappend stores and baseline-parity append stores; first/second whole chunk; initial partial and partial tail;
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

## Append reservation issue remains OPEN

The actual admitted wrapper, reservation loop, publication-burst functions and
local EOF reflection were tested against the frozen base, with a modeled
partial-body store accepting 4 bytes then returning EIO. Reserving 8 at offset
100 leaves the next append at 108 (expected 104) and reflected EOF 110 after a
2-byte next append (expected 106). This reproduces the preexisting contract
failure with injected partial-store EIO; it is not a real mounted reproduction.
The same test with the fd00 short-store result exposed why that commit's new
append short return could not be qualified. Full-size unit_end remained paired.

The deliberately failing executable is retained, not included in the passing
normal suite:

```
python3 scripts/evidence/k170-append-tail-open.py .
```

Expected current result: exit 1, FAIL/OPEN. It uses the existing reservation
fixture's RPC/session model and real production reservation/admitted functions;
it checks next placement, reflected EOF, and modeled owner watermark. The
metadata owner's production reserve uses max(physical EOF, watermark) and
advances watermark by the entire requested length. Completion and abandon
operate on whole reservation records; no safe suffix rollback was found.
This fixture does not execute owner transactions, a real mount or remount.

A request-owned acceptance slot was considered but not implemented: holding it
across reserve success also holds it through fuse_unit_begin, whose overlapping
unit-cap fallback synchronously REPORTs the same inode and waits on that slot.
Taking it afterward permits refusal after reservation. No deadline relaxation,
client-only truncate, new owner protocol or unsafe scope was introduced.

The new refusal/short-count branches are therefore guarded by `!append`.
Thirteen append cases were run with the actual base 6c96 gate/wrappers/stores
and the scoped implementation; stdout matched exactly for errno, accepted
bytes, copy/store/patch/writeback counts, allocation/free, pin/stripe cleanup,
and modeled EOF. Reproduce against a separate base checkout:

```
EFS_GATE_APPEND_ONLY=1 EFS_GATE_SOURCE_ROOT=/path/to/base-6c96 python3 tests/test_write_gate_refusal.py
EFS_GATE_APPEND_ONLY=1 python3 tests/test_write_gate_refusal.py
```

(Dec 1: `EFS_GATE_APPEND_ONLY` and the append legs were removed with the dead append branches of the two stores
(K171 section 56). Run the method with the test of devel `fde2d658a`: `git show fde2d658a:tests/test_write_gate_refusal.py`.)

Compare the two outputs. This is scope isolation, not append correctness
qualification. The separate reservation-tail bug remains OPEN and needs its
own ownership/protocol work and live tests. Generic inner partial-failure
behavior remains unchanged as described above.

The historical 32-writer mounted EIO remains an independently observed open
failure with an unproven cause. Parent-run controlled 16-writer release/deadline
and normal integrity runs passed on the base; five diagnostic late-release
repetitions produced application EAGAIN but no EIO/branch capture. Those facts
neither establish this path as the historical cause nor qualify this new fix.
At that original local review, Linux source/binary-bound rebuild, mounted prefix checks and full gates remained required before merge. No remote run, merge, push or soak restart was performed in the original local review.

Parent update: exact-source normal/fault Linux builds and 36 targeted rows, including
core native/ASan/UBSan/TSan, passed. Normal/fault integrity and controlled release/deadline
mounted cases passed with empty closure. Original attempts interrupted by measurement churn remain retained. The corrected full runtime completed with zero correctness failures but an INCOMPLETE verdict (host limits and timing); full ASan passed. The full TSan reclaim failure and subsequent ASan fixture failure remain recorded separately from qualified native/ASan/TSan reclaim reruns. Latch timing passed three corrected Linux runs within its unchanged budget. No fresh full-suite run after those test-only corrections is claimed.
See [parent receipts and remaining gates](k170-linux-qualification-20261125.md).
