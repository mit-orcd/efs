# PUT-to-REPORT responsibility transfer — Nov 13

Latest full-source attempt `b3dadd800` failed an earlier settings-generation gate
and was then stopped for a newly communicated host limit; it did not reach the
PUT-owner test. The generated-header fix is `31d9f8201`, with focused checks
passing and a fresh full run still owed. See the [exact failure and interruption](read-proof-live-shutdown-20261113.md#latest-source-full-run-failed-inventory-gate-then-host-limit-stop).

**PASS for the ticket-owner schedules and existing REPORT-focused checks.**
W171 structure tasks #3/#4/#5: the [active ownership guide](../../how-it-works/put-report-transfer.md)
now distinguishes landed bytes, REPORT acknowledgement and ticket retirement.
No production algorithm or ownership interface changed. The trace did not
justify another broad extraction. A live REPORT-versus-new-PUT race is **NOTRUN**;
the new real-owner race covers settlement, not the entire publication path.

Tested test/owner source: `68ab44ccc` on `devel-split` (local tests ran the same
files immediately before commit; clean archive used on Linux). The test now
links the complete `put_ticket_owner.c` separately, removes its private ledger
assertion, and checks retention via outstanding count and fresh retry admission.
A deterministic two-thread schedule holds the actual settlement RPC while a
newer PUT in the same stream becomes landed. Exact old acknowledgement removes
only the old entry; an unknown reply retains both; stale `done` cannot finish the
new entry. All cases end with an empty ledger. Network replies are adapters,
not a cluster. The existing eight-thread admission cohort still runs.

## Results and retained failures

- Unmodified test baseline PASS. Separately linked owner PASS. New concurrent
  schedules PASS locally and on Linux, ordinary, ASan/UBSan and TSan.
- First local TSan run FAIL: the preexisting fake `efs_client_session_admit`
  incremented `sessions` without synchronization during cohort admissions.
  Changed only that fake counter to relaxed atomic increment and its fake RPC
  deadline to thread-local storage. Final TSan PASS. Initial report retained;
  this is not a production ticket-owner defect.
- A negative control makes `settle_forget` erase the newest live ledger entry
  instead of the exact acknowledged entry. The new schedule rejects it at the
  outstanding-count assertion. The failing log and mutant hash are retained.
- Existing `test_report_resolved_retry.py`, `test_report_pressure.py`,
  `test_k38_stale_span_replay.py`, `test_report_snapshot_locks.py`: PASS locally.
  These source-splice/structure tests remain limited evidence; replacing them
  needs a larger write-owner seam and was not justified by this task.
- The unfamiliar-reader query initially returned 776 nodes, starting at an
  unrelated process-ownership helper and truncating at 19 nodes. The new exact
  question route points directly at `client/write` and the short handoff guide.
  The write-map statement that the completion wrapper releases the slot/PUT IDs
  was corrected: `report_dirty_ino_run` releases them, the wrapper owns retries.
  Staged publication-owner interfaces have no callers in the active REPORT
  path; their unit tests are not credited as proof of that path.
- Canonical graph rebuilt: 19,961 nodes / 84,435 edges, eight known-bug checks.
  The recorded question now names the owner in its first NODE; traversal is
  still broad (815 nodes). Paraphrase owner recall remains 4/16 within ten
  nodes. Coverage gaps: partially parsed `protocol.h`, 81 symbol-less files and
  1,985 unresolved calls. The 13 graph checks pass (46.7 s); catalogue routes
  are navigation, not runtime proof.

The full Linux suite on earlier `000aa73c6` also passes, including existing
live K43 coordinator-loss-during-REPORT recovery (16 MiB exact fresh readback).
It does not include the new test changes; see the [exact-source qualification](read-proof-live-shutdown-20261113.md).

## Reproduce

Prerequisites: C compiler, Python 3, pthreads and repository BLAKE3 sources.
Use a clean checkout/archive of `68ab44ccc` and run:

```sh
python3 tests/test_put_ticket_owner.py
EFS_TEST_SANITIZE=1 python3 tests/test_put_ticket_owner.py
EFS_TEST_TSAN=1 python3 tests/test_put_ticket_owner.py
python3 tests/test_report_resolved_retry.py
python3 tests/test_report_pressure.py
python3 tests/test_k38_stale_span_replay.py
python3 tests/test_report_snapshot_locks.py
```

Each test compiles its fixture in a private temporary directory and removes it
on exit. No mounts, data-store quotas, transport or direct/buffered I/O apply.
The cohort has a test-only 20 s admission linger (ends when all eight queue);
the new scheduling barrier is bounded at 5 s. The production 1 ms admission
linger remains covered by the separate K32 entry-count test.

To reproduce the negative control without a private capture, copy
`src/client/put_ticket_owner.c` outside the repository, insert
`if (g_ledger.n && !g_ledger.e[g_ledger.n-1].done) gone = &g_ledger.e[g_ledger.n-1];`
immediately after `struct ledger_entry *gone = ledger_find(t[j].id.seq);`, then
run `EFS_PUT_OWNER_SOURCE=/absolute/path/to/copy.c python3 tests/test_put_ticket_owner.py`.
An assertion failure is the expected result; never install this mutation.

Environment: local Apple arm64 macOS Darwin 25.6.0 / Apple clang 21.0.0;
Linux xorinox x86_64, kernel 6.12.0-211.67.1.el10_2, GCC 14.3.1, 16 CPUs /
60 GiB RAM. Linux source archive ran under `/home/efs/put-report-20261113`;
no shared services or VM processes were signaled. Evidence:
`/Users/mike/Documents/Codex/artifacts/put-report-transfer-20261113` and
`/data1/efs/evidence/put-report-20261113`, with `SHA256SUMS` and source hashes.
Linux scratch source was removed after process/mount checks; `PRUNED.txt`
records cleanup. Local mutant source is reproducible by the recipe above;
its hash and failed log are retained outside Git.

Linux source SHA-256: ticket-owner test
`5eb7bc90ea92ef0ceced1e261e0a24847ffbb249291dc4ef437b4e26bf65482e`;
production ticket owner
`e5ff82e94acd15b88d5619f005d29854d897877dbf20ac962128df46bb4622e2`.
