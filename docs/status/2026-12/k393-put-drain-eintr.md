# K393 · Interrupted PUT reply drain

[Row K393](../k/K393.md) · tracker #340 · **PASS for the local extracted attempt**. Release qualification NOTRUN.

At 287326a9df8a381bfb9ddfd447b291055c90a504 the drain refreshes its monotonic clock after EINTR and checks the original absolute limit before watching again. Baseline 484e8f5fd359b1ed500ca6f698654c8da86572d4 with the same regression failed at +100 ms after one poll. Slots 0 and 1 stayed acknowledged, slot 2 became failed class 1 and no peer failure was recorded. With the fix the second poll requests the remaining 1900 ms and accepts slot 2 at +150 ms without a resend.

## Reproduction

Local macOS 27.2.1 arm64, Python 3.15.2 and Apple Clang 21.0.0 (clang-2100.4.1.1). Use a clean checkout of the tested commit with a C compiler and Python. The reply script extracts the production attempt and compiles a temporary GNU C11 executable with assertions and warnings as errors. It uses a three-slot ticket, one-byte fragments, pipe descriptors and stubbed connections. The 13 added cases use synthetic clock and poll results, one attempt at a time. The native executable has a five-second watchdog. No server, filesystem mount, transport, buffered/direct workload or storage quota is required. Temporary executables are removed by the scripts.

From the tested tree, reproduce the failing comparison in a fresh scratch directory. The last command is expected to fail with case 0 elapsed=100 polls=1 ACK=110 failed=1 peer_fail=0. Discard only the generated scratch directory afterward.

    ulimit -c 0
    scratch=$(mktemp -d)
    git archive 484e8f5fd359b1ed500ca6f698654c8da86572d4 include src/client/write.c | tar -x -C "$scratch"
    git archive 287326a9df8a381bfb9ddfd447b291055c90a504 tests/test_put_reply_deadline.py | tar -x -C "$scratch"
    python3 -B "$scratch/tests/test_put_reply_deadline.py"

Run the corrected checks from the tested tree. All four passed locally.

    python3 -B tests/test_put_reply_deadline.py
    python3 -B tests/test_put_retry_budget.py
    python3 -B tests/test_put_window_deadline.py
    python3 -B tests/test_put_window_callers.py drain

All 13 added controls passed, including 20 interruptions reaching 2000 ms without a late read, a 300 ms caller limit, hard poll error, receive failure, pre-quorum BUSY and early quota. A positive poll with a ready reply at equality retains credit. Timeout or EINTR at equality does not. Assertions check masks, drops, releases and peer failure notes. An initial retry-budget run piped to head exited 120 with output cut short. The complete run passed.

The injection establishes a conditional path only. No signal delivery, previous incident, durable publication or live timing is established. Linux build, full gates and mounted TCP/RDMA coverage remain with integration.
