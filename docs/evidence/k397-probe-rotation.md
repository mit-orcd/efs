# K397 server probe rotation

Darwin arm64, Apple clang 21.0.0, Python 3.15.2. Base
484e8f5fd359b1ed500ca6f698654c8da86572d4.
At test-only commit 8c16c6a31950b07bbb69184255213ba297c13d9f,
`python3 tests/test_k168_hint_unit.py` aborted on the progression assertion.
Three 400 ms simulated read windows with failed submits picked members 2, 2, 2.

At a3fe80cfedf24548b6c8aa9402aad7542dc77de2 all eight checks passed.

    for t in k168_hint_unit k168_hint_writers forward_once host_read_deadline remote_cmd_halted_peer remote_cmd_stopping_leader read_retry_budget query_target_route
    do
        python3 tests/test_$t.py || exit 1
    done

The native routing slice picked 2, 3, 4 without learning on failure.
It also checked redirect and successful learning, voter removal, an empty
eligible set, liveness rank, skip and lowest-peer fallback. The static
hint audit initially missed the new probe name. It now covers both wrappers
and still counts 23 raw-pick functions and 246 server sinks.

For serialized blind probes with fixed equally ranked voters and no skip,
one complete rotation visits each candidate. Concurrent callers may share
a start. This does not bound wall time or guarantee a successful RPC.
The full translation unit requires Linux (local syntax check stopped at
sys/eventfd.h). Linux build, mounted K168 down and K397 sixcut/control
with per-attempt evidence, integration and release gates remain open.
