# K171 delivery fixture correction, 2026-11-30

Purpose: repair the SETUP precondition of tests/test_k171_halted_leader_abandon.py, not production permission or REPORT semantics. Local deterministic model PASS; corrected live nonroot Linux case NOTRUN here. Preserve the original 70c1bfd40975ff34fa486664a11335d51b6a2252 case786 FAIL: second write returned EBUSY after30s from GETATTR type47, with no proved sent append and no expected abandon line. The separate case573 GCC11 REPORT-test compile FAIL is corrected by parent commit d5474f0f6 (braces/newlines only).

Source/build: this commit on70c1 plus d5474f0f6; normal server changes are wholly inside EFS_FAULTS guards. No host binary or live cluster was built/deployed here. Local macOS arm64 system Apple clang compiles the actual extracted fault helper in the model. The normal full-TU conditional streams with includes identically elided are byte-identical (SHA256 cb7fe3aca98369683c34aba518c310694ac7dcd949c24042b697ee51adf481c9); Linux normal preprocessing/object equivalence with identical build metadata remains a required gate before reusing prior normal-product qualification. Header elision is a local source check, not that Linux object gate.

The fixture now keeps quorum through the mounted nonroot write's permission preflight. A fault-build-only raw-reserve barrier, after PROBE/ABANDON branches and before host_append_gate, selects inode, BODY length, full mount UUID and epoch, and logs the actual sequence. Only after that delivered identity is observed does the fixture stop members2/3. It waits for WUNTRACED stop notifications from each exact owned child before releasing the request. A sent SIGSTOP alone is not enough. The original35s writer bound starts at thread entry and includes marker/stop handshake; marker/stop timeout, early write failure or child exit is SETUP FAIL. The original downstream abandonment/probe/readback bounds stand; both owed/answered abandon logs must match that inode/length/sequence on the selected mount session.

The owned FIFO uses O_RDWR|O_NONBLOCK. Disarm unlinks selector and FIFO before a byte is written to its keeper; this safely releases a reader already holding the old FIFO and cannot leave a retry re-held. Failure cleanup disarms/releases, resumes members, and joins the writer against its original absolute bound. Last-resort cancellation logs irreversible FAIL plus exact owned client's PID/executable/process start identity/elapsed, TERM/reaps then KILL/reaps only that process, and joins the writer before descriptor/mount teardown. Cancellation cannot be PASS; a surviving writer retains ownership and prevents normal fd/mount/cluster teardown. No deadline was increased.

Reproduce local affected gates from repository root (Python3 and C compiler):

```
python3 -m py_compile tests/append_reserve_pause.py tests/test_k171_fixture_barrier.py tests/test_k171_halted_leader_abandon.py
python3 tests/test_k171_fixture_barrier.py
EFS_TEST_SANITIZE=1 python3 tests/test_k171_fixture_barrier.py
EFS_TEST_TSAN=1 python3 tests/test_k171_fixture_barrier.py
python3 tests/test_append_reservation_reply.py
python3 tests/test_atomic_append_host.py
python3 tests/test_k171_report_wait.py
python3 tests/test_make_test_recipe.py
python3 tests/test_refit_test_budgets.py
```

Local PASS: selector mismatches for inode/length/UUID/epoch never hold; exact request marker carries sequence; raw helper hold/release and same-identity retry after disarm; normal conditional exclusion; missing-marker, early-EBUSY and held-FIFO ownership cleanup; forced cancellation never passes; delayed member-stop acknowledgements delay release and missing/exit/wrong-child notifications fail. Fault-helper native/ASan+UBSan/TSan PASS; subsequent stop-ack model addition is Python control logic and its native model PASS. Reply/atomic-append/publication-slot selectors, recipe and budget checks PASS. No runtime storage, transport, buffered/direct I/O or quota is exercised in these models. Temporary fixtures self-clean.

Required separate qualification: reviewer approves exact cleanup/stop-ack patch; nonroot Linux fault-build K171 live case with original35s/downstream bounds and exact identity/readback; real GCC11 native plus Linux ASan K165 four-schedule/eight-mutant gate; normal product full preprocessing/object equivalence; integrator final graph/catalogue/docs checks. A corrected fixture PASS must be recorded separately from the original Linux aggregate FAIL. This is not a new-head Windows or971-case PASS claim.

Raw original receipts and local patch/equivalence/check summaries are outside Git in workspace outputs/windows-500file-fix-20261130/{implementation,report-latency-audit}/. The above reproduction does not depend on them. Prior normal source/runtime receipts can only be reused after explicit normal-product equivalence, without claiming new-head execution.
