# K387 · Local checkout expiry under PUT contention

[Row K387](../k/K387.md) · tracker #246/1286 · **PASS for local regression**, Linux and mounted gates outstanding.

Base ac435055e7ab6f33ea5b2f25065b0363088d5933 failed both new saturated-pool controls. The extracted checkout and PUT loop retained two ACKs and marked the remaining fragment hard (0,0,1) despite no dial. At 9930913d54ffbd6ed12a0398af7e438333fb54ec both report local (0,0,4). The private checkout result separates ordinary pool wait expiry from connection failure, cooldown and K106 restrictions. No protocol or public API change.

## Repeat locally

macOS 27.2.1 arm64, Python 3.15.2, Apple Clang 21.0.0 (clang-2100.4.1.1), default unsanitized native harnesses compiled from extracted source. Python 3, cc and pthreads required. No cluster, real transport, mounted data, quota allocation or buffered/direct workload. The harnesses use memory, stubs, pipes and local socket pairs. They remove temporary builds.

From the fixed checkout, reproduce the baseline in a new scratch tree. Adapt only the test's extraction and interception to the original one-argument checkout. The harness should exit 1. Discard only this scratch tree afterward.

    ulimit -c 0
    scratch=$(mktemp -d)
    git archive ac435055e7ab6f33ea5b2f25065b0363088d5933 include src/client tests/sanitize_env.py | tar -x -C "$scratch"
    git show 9930913d54ffbd6ed12a0398af7e438333fb54ec:tests/test_k387_checkout_order.py |
      sed -e 's/efs_client_conn_checkout/efs_client_conn_get/g' -e 's/efs_node_id_t n,int \*local/efs_node_id_t n/g' -e 's/(n,local)/(n)/g' > "$scratch/tests/test_k387_checkout_order.py"
    python3 -B "$scratch/tests/test_k387_checkout_order.py"

Run at the fixed commit.

    python3 -B tests/test_k387_checkout_order.py
    python3 -B tests/test_conn_checkout_budget.py
    python3 -B tests/test_put_reply_deadline.py
    python3 -B tests/test_put_retry_budget.py
    python3 -B tests/test_declaration_gate_handler.py
    for scenario in dial_refused dial_deadline answers_dial; do
        CC='cc -Wno-error=deprecated-declarations -Wno-error=empty-body' python3 -B tests/test_node_waiter_cut.py "$scenario"
    done
    python3 -B tests/test_resolver_deadline.py

## Results and limits

Eight passed, resolver skipped on macOS. The unmodified K106 compile initially failed on deprecated sem_init and an empty loop under Apple Clang -Werror. The three listed cases passed with those diagnostics demoted. These do not cover semaphore-driven interleavings on Linux.

* Real checkout order cells ran 64 PUTs with 16 slots and 96 with 64, rotating three members. All got three connections without out-of-order waits or timeouts. Then each fixture filled the missing member's pool with two ACKs carried and a 50 ms caller limit. Neither cell marked a peer. The separate checkout test includes caller expiry, wakeups crossing five seconds of simulated admission time, K106 restrictions and actual failure accounting with injected dial results.
* Four extracted attempt controls hold one ACK and one local miss fixed. The remaining slot is acknowledged, hard, full or stale. Checks retain exact per-slot masks and no added peer failure. The extracted outer loop injects attempt results separately. Seven added controls cover caller expiry, four hard attempts invalidating only the failed member, explicit full on a full cluster, STALE, previous full then local, recovery with all three ACKs, and scoped pressure expiry without renewal from waiting. No local-only degraded record, away mark or reprobe. Existing K34 BUSY and down-member retry controls passed.
* No end-to-end placement or incident claim. Linux resolver, strict compiler, sanitizer and integrated gates plus K34 mounted stop and loaded client validation remain for Astra. No live launches or ticket closure.

## Correction after review #246/1312

The first result covered condition waits only. At 0d74ccc855fffdb89a9d2fef07fb8bfcfce93564 run the checkout-order test from f988c50e408a61888c4a68921e28683d5f639943 in an otherwise unchanged archive as above, without the sed adaptation. Both cells (64/16 and 96/64) kept two ACKs, all slots busy and a 50 ms bound. Ordinary expiry gave 0,0,4 twice with one wait each. Advancing the test clock 80 ms across initial lock acquisition gave 0,0,1 twice with zero waits. Zero dials in all four. No member refusal or prior restriction explained the hard result.

At f988c50e408a61888c4a68921e28683d5f639943 the same four give 0,0,4 with unchanged deadlines. All eight listed native checks passed with the same Apple warning exceptions. The new PUT assertion initially failed compilation on a signed comparison, corrected to unsigned. No new Linux result.

* Checkout preserves active cooldown, K106 restrictions and observed peer closure. Expiry after reserving an empty slot releases it before TCP. A missing view entry is a separate membership failure. View lookup cannot distinguish a miss from an incomplete refresh, so its policy is unchanged. Actual dial outcomes remain separate.
* Before checkout and after borrowing before send, two carried ACKs still give attempt OK with the missing slot explicitly local. Both controls send nothing and release exactly what they borrowed. The separate retry controls enforce no local degradation or peer invalidation, preserve hard slots, quota and STALE, and keep the existing bound. No changes to drain or REPORT.
* These extracted tests establish the classification boundary for known members. They cannot establish live frequency or mounted behavior. The outstanding gates above still apply.
