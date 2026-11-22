# Reviewed cgroup fix integration — 2026-11-22

Status: isolated integration prepared; Linux qualification NOTRUN.
Parents: devel `f82e40dde0c5bc92ab34395a724366d58525ff12` and reviewed branch
`ba7502d2b9a3f764a46e76ca1b9476fc4be51244` (product a4a43451b).
The [original qualification](cgroup-buffer-budget-20261122.md) remains scoped:
OOM regression PASS, original timeout causes OPEN, full suite incomplete on
an inherited K136 harness compile error. No active soak deployment changed.

Product merge was clean. Status README and test-budget conflicts were additive;
both sides were retained. Generated architecture and canonical graph are
rebuilt, never selected wholesale from the older branch. Integration also
executes `test_buf_memory_limit` in `make test` and `test-client-memory`;
the older branch only built it through TEST_BINS.

Local commands: `make tests/test_buf_memory_limit tests/test_bufpool`, both
binaries, `python3 tests/test_pressure_notifications.py`, and
`python3 tests/test_k136_create_capture.py`: PASS. Linux tests must run from a
fresh immutable export and retain failures under
`/home/erbmi1/efs-artifacts/four-timeouts-20261122/` on the owned fcstor013
fixture. Use the prior source-bound controls with fresh output names, the same
250MiB client/512MiB daemon limits,2GiB/member, TCP/direct I/O, guards and
original deadlines. A serial `make test-all` is required before integration
is described as fully qualified. No push or active-soak restart is authorized.
