# Readdir timeout phase observer — 2026-11-22

Purpose: attribute the first `concurrent_write_and_readdir` 15-second timeout
in round 5 of `mac-continuous-devel-24h-20261121-01`. Product cause remains OPEN.
Active source is `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`; this diagnostic is
prepared on repair base `d80c71b01`, not deployed into that run.

The exact deployed suite case passed three native macOS temporary-filesystem
controls in 0.350845, 0.282695 and 0.537337 seconds. This does not reproduce the
EFS failure. The case has one seed write/close, a thread doing 40 sequential
open/write/close operations, a thread doing 40 listdir calls, then joins and a
40-name cardinality check. The timeout alone does not identify the slow thread
or demonstrate a missing entry. Existing main-thread-only `many_steps` profiling
cannot observe these worker threads.

`scripts/soak/readdir_steps_sitecustomize.py` registers a future-thread profiler
only when explicitly enabled and no existing main/thread profiler is present.
It records native C-call durations without wrapping filesystem calls, scoped
to this case's writer and reader. Thread-local counters avoid shared start-time
collisions. It excludes the seed, final assertion, setup and cleanup. Four
cumulative summaries per phase contain counts, errors, total/max nanoseconds;
no filenames or payloads. Nonblocking datagrams can be lost. An absent summary
must never be treated as zero operations or a stuck operation.

## Reproduction and validation

Run `python3 tests/test_readdir_phase_observer.py` on a fresh Python 3.11+ process
with permission to bind a temporary Unix datagram socket. Native macOS control:
PASS, all four phases observed counts 10/20/30/40, no errors, 41 files verified,
disabled mode and existing thread-profiler preservation checked. Fixtures and
socket are removed automatically. Wired into Makefile and tests/budgets.tsv.
No EFS daemon binary is involved in this control; Linux/EFS attribution NOTRUN.

For a future **private diagnostic** suite process, stage this module as
`sitecustomize.py` in a dedicated PYTHONPATH directory and set
`EFS_POSIX_PHASE_SOCKET` to its bounded collector. Start the collector first.
Select only `concurrent_write_and_readdir`, retain the original 15-second gate,
and retain the existing manifest/lease/guard checks and outer process-group
termination/cleanup. Do not inject into an existing process or change the normal
soak's PYTHONPATH. Compare instrumented timings only as diagnostic evidence;
profiling has overhead. Preserve a distinct revision/run boundary and compact
summaries; remove the owned case directory after process closure.

A complete observer rollout still requires a source-matched bounded collector
and controlled EFS reproduction. This module alone is not a launch procedure
and does not fix or close the original timeout.
