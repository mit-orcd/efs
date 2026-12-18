# K256 worker receipts

Base 164e82ee9f16118315dde659b02fdcb7b23ae99d, Darwin arm64, Python 3.15.2.
Run `python3 scripts/evidence/k256/test_create_rate.py` first with only the
new test and then with the producer change. The test executes the actual
script with stubbed command helpers, file operations, threads and clock.

Baseline yielded seven failures and two errors. A 4095-byte pwrite counted
as a file and printed a successful 2 files/s summary. Workers could vanish
on error. The original row lacked workers and elapsed_ns. All three test
methods passed after correction (16 scenarios). Short writes, open/write/
close errors, combined write and close errors, partial progress and a missing
worker now prevent row and summary output. Failure diagnostics retain counts
and exceptions. The test checks exactly one close per successful open.
Five rounding cases cover ties and a one-nanosecond difference. Empty
progress, short time and zero time fail. A successful 8000-file row
projected into the unchanged synthetic fixture preserved its pinned digest
and yielded 6/5. Key order matters for this byte-level check.

Run `python3 scripts/evidence/k256/test_compare.py` for the existing summary
and 34 CLI controls. Both methods passed. The legacy summary remains
descriptive. Only the offline comparator scores the two medians.

This supplies the worker, load and timing fields requested in compare.md.
The attached launcher still shares a client and member. Do not run it.
Distinct placement, tracker bookings, device and binary receipts, complete
bound logs and independently approved staging remain outstanding. No live
timing, concurrency or qualification is established by these stubs.

## Integration check

On the same base with the worker patch, the added Producer.test_start
control raised during the second start and recorded no join for worker 0.
The integration change joins all workers that started before propagating
the start failure. Repeat with `python3 -B scripts/evidence/k256/test_create_rate.py`.
All four groups passed, including the new control with one join and no
success output. The fixture uses simulated threads.
