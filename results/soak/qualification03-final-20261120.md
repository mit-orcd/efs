# Qualification03: pressure recurrence and clean closure

Verdict: FAIL for complete coverage; pressure causality remains OPEN. Exact
normal source bf59657958a679aa9a6f2af50bbfeac1b0a4e2b5 includes bounded
append-stripe contention avoidance. It did not resolve all pressure failures.
The three-VM/two-group/four-mount TCP fixture used eight workload workers,
100 deleting/reusing slots per host, 2GiB/member quotas and unchanged disk,
memory and90-second lease guards. Normal binary hashes/version are recorded
in the local run's build.json; no fault or diagnostic build was used.

Final transactions:1322 PASS16 FAIL/1338; all1322 successes cleaned.
efs1:643 PASS16 FAIL/659,8 exact retry attempts; efs2:679/679 PASS.
Full original coverage:214 PASS6 FAIL3 SKIP/223. Both deep-directory cases
passed. Failures: many files75s, unusual directory names15s, concurrent
creates15s, mtime15s, and two large-truncate EAGAIN cases.

Failure-only write_buf buffer logs show rc=-11 roughly29s before the inherited
deadline. This differs from previous at-deadline observations. The compact
pressure-recurrence.json retains grouped errors and bounded admission lines;
failed immediate retries are distinguished from unrelated recurrence. Existing
pressure fix chat resumed; neither the earlier contention fix nor these timings
prove the natural failure's full cause. Coverage and build overlap are context,
not an isolated seed reproduction.

Reproduction uses scripts/soak/prepare_continuous.py with the frozen source and
normal build receipt, then start_continuous.py on a fresh identity. The harness
runs original POSIX deadlines and continuous delete/reuse. Closure uses
closure_gate.py until READY, close_continuous.py until CLOSED, then its --prune
option. Never reuse a prior run identity or retained store. All owned mounts
normally unmounted, services exited, and process/mount absence verified on all
three hosts. Owned raw stores/binaries/logs removed. Compact shutdown/prune/
coverage/build/analysis receipts remain at
/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-03.
Prepared qualification04 is a separate source/revision boundary for the
many-file candidate; these failures remain unchanged.
