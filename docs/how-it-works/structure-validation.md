# Validate a component boundary with a real task

[Developing](developing.md) · [Server guide](../../src/server/README.md)

Use these three tasks before calling a structural change easier to maintain.
They are investigation tasks, not permission to change product behavior.
Start with the symptom, find the owner, answer the questions from code, and
run the focused tests. Follow dependencies when the answer requires it.

| Task | Question to answer | Entry and required boundary | Focused checks |
| --- | --- | --- | --- |
| Read-proof failure | Can a read succeed on an old proof after a published leadership change? What ends a waiting request? | `graphify explain server/read_proof`; `read_proof.h`, request loop in `read_proof.c`; follow `group_view.h` and host publish/drain sites for wakeup and shutdown claims | `tests/test_read_proof`; owner privacy check |
| PUT completion/error | On a failed PUT, who restores retry eligibility, closes the window and returns the error? Does a closed window prove publication? | `graphify explain client/put_window`; `put_window.h`, [PUT lifecycle](put-lifecycle.md), `dcache_flush_complete`, `dcache_flush_keep` and `flush_pipe_drain` in `write.c`; follow REPORT for publication | `tests/test_put_window_interface`; nine `test_put_window_callers.py` scenarios |
| Metadata apply visibility | Who can see staged rows? Does abort restore both KV rows and derived counters? Is readable the same as fsynced? | [Apply visibility](apply-visibility.md); `host_apply`, KV `apply_begin/end`, GC/degraded note/derive functions | `tests/test_meta_apply gc_pending degraded`; `EFS_TEST_KV_APPLY_ONLY=1 tests/test_kv_lsm` |

Build the four named C binaries using the platform's normal test build.
Run all three sets with `python3 scripts/evidence/structure/validate.py
/absolute/new/output-directory`. The runner requires new output outside Git,
retains every failure, records commands, times and full log hashes, and bounds
each command at 180 seconds. Test success does not prove the whole lifecycle:
the read owner uses a fake core; PUT caller tests splice selected functions;
KV and counter tests do not reproduce a full host crash or shutdown.

## Record reading rather than guessing savings

For an unfamiliar-reader comparison, give both revisions the same question
and acceptance rubric. Record every opened file/range, including searches,
contracts, historical notes, tests and review corrections. Count overlapping
ranges once for unique lines and separately count rereads; include validation
reading in the total. Record elapsed investigation time, answer correctness,
missed dependencies and tests selected. A generated list of suggested files
is not a measurement of what someone read. Do not cap reading to improve the
score, or reuse an informed reader and call the result blind.

A boundary earns further extraction when these tasks repeatedly require
unrelated internals. Keep a boundary when callers can rely on its contract
and focused tests. Do not split files merely to meet a line-count target.
For a real fix, include the patch and review corrections in the comparison;
answering a navigation question alone is insufficient.
