# Three structure walkthroughs — November 12

W171 follow-up. Verdict: PARTIAL. Read-proof and PUT focused checks PASS;
apply-visibility source walkthrough complete, runtime NOTRUN on this Mac.
No product defect or release qualification is claimed. No product code changed.

Source: devel `41177a705`; branch `devel-split`. Environment: local macOS,
Apple clang, no cluster, mounts, transport, data quota or live workload.
The walkthrough uses the [three task cards](../../how-it-works/structure-validation.md).

## Answers verified against source

| Task | Result and boundary |
| --- | --- |
| Read-proof failure | The request checks the published role before using a covered floor on each loop pass; term/context changes refuse the proof. A published view is a copy, not a lifetime lock. Wakeups depend on group-view publication; shutdown depends on handler draining before host destruction. `read_proof.h`, the request loop in `read_proof.c`, `group_view.h` and the host bridge are the necessary route. The extraction makes the request-side task local; it does not make shutdown local. |
| PUT completion/error | `dcache_flush_keep` restores dirty state on a failed PUT. `flush_pipe_drain` closes each window after restoring/recording the result, frees the copy, and retains the first ordinary batch error. A confirmed removed inode takes the separate retirement/writeback-error path. A closed window does not prove REPORT publication. The route needs `put_window.h`, the PUT lifecycle, and the keep/drain/retirement functions in `write.c`; the window owner alone is insufficient. |
| Apply visibility | `host_apply` opens the scope and passes a cursor only for success. `efs_kv_lsm_apply_end` discards staged rows on abort and releases the writer lock; a successful batch includes the cursor. That does not roll back external counter notes. Readable commit is distinct from WAL fsync under a sync hold. The route crosses host, KV and metadata counter owners as the apply-visibility contract describes. The known-count decrement/abort gap remains outside the documented guarantee; this walkthrough does not close it. |

## Reproduction and results

Runner: `scripts/evidence/structure/validate.py`. It requires built binaries;
commands and test limitations are in the task cards. Raw logs and results:
`/Users/mike/Documents/Codex/artifacts/structure-validation-20261112/`.
`results.json` contains each command, exit, elapsed seconds and full log hash.
Original results remain unchanged, including exit 127 for the two absent
apply binaries; those are NOTRUN, not product test failures.

- Default `make -j4 tests/test_read_proof tests/test_put_window_interface
  tests/test_meta_apply` failed linking `ibverbs` on macOS.
- `make -j4 LDFLAGS='-lpthread -lm' tests/test_read_proof
  tests/test_put_window_interface tests/test_meta_apply tests/test_kv_lsm`
  built the first two. The shared library for the latter two failed compiling
  Linux `cookie_io_functions_t` / `fopencookie` in `src/common/log_ts.c`.
  Both build logs remain in the raw directory's `build/` subdirectory.
- Read-proof interface suite and owner privacy check: PASS.
- PUT-window interface suite and all seven caller scenarios (`ok`, `fail`,
  `retired`, `drain`, `nomem`, `fetch`, `fetch_retired`): PASS.
- Metadata counter and KV apply-scope tests: NOTRUN; run the same runner on
  Linux after building the four binaries. No stubs were substituted to make
  those tests pass on the Mac.

The build and test commands use existing fixtures, with no deployment or
persistent user data. Each runner command has a 180-second bound. Keep the
raw directory; no failed evidence was removed.

## Changes and next decision

The server README now begins with symptom → owner → focused validation,
links the existing lock-order map rather than claiming none exists, and
moves exhaustive interface-case tables to `src/server/testing.md`.
The contracts remain authoritative; the guide does not duplicate their state
machines. A reusable task rubric includes validation reading, rereads and
review corrections, and forbids treating a suggested file list as a reading
measurement.

This is an informed code/test walkthrough, not a blind-reader trial or a
before/after timing comparison. No percentage reduction is claimed. Further
extraction should follow repeated cross-owner investigations: PUT job
completion is a candidate, but changing publication/retirement ownership
without a measured task and complete lifecycle tests is not justified here.
The next evidence owed is the Linux apply run and an unfamiliar-reader
comparison using identical questions on both revisions, including a real
fix and its review corrections. Existing reader-trial evidence is preserved.

Documentation gate: `make docs-check` PASS after regenerating architecture.
The graph is rebuilt with the canonical script; graph tests are run before
commit. Parser coverage gaps remain (including the partial protocol header);
no missing graph edge is treated as proof of missing code.
