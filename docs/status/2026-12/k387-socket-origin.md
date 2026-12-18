# K387 socket creation pressure · tracker #351

Base 164e82ee9f16118315dde659b02fdcb7b23ae99d. Fix and tests 300c5d1aad1ec72e64d1249c3fe6a5fd4218bab8. Offline native source extractions on macOS 27.2.1 arm64, Apple Clang 21.0.0. No live traffic, store, mount or actual descriptor exhaustion.

Only failed socket creation with ENOMEM, ENOBUFS, EAGAIN, EMFILE or ENFILE sets the per-call flag. It starts false. A previous cut/redial, peer closure, mute, cooldown or K106 restriction prevents local credit. Existing peer health accounting and retry policy stay intact. One shared hidden prototype in network_internal.h serves both translation units. The public network.h is unchanged.

With two carried ACKs and one empty slot in each 16/64 pool, all 10 injected creation errors were hard on base despite zero connect calls. All 10 now produce 0,0,4 with the original deadline. All 40 comparison cases retain 0,0,1 on both versions. The same five values came from SO_ERROR, stale errno with an empty host, direct connect or resolver failure. Each opened descriptor on a failed connect was closed once, even when close overwrote errno. Synthetic comparisons establish discrimination only. They do not establish which errors arise in production.

## Reproduction

Use Python 3, cc and pthreads at the fixed commit. For a red comparison, run the same harness with base checkout, using its monitored dial and discarding the origin as the original API did. Expect exit 1 and ten wrong masks. The earlier independent base extraction with the original network implementation gave the same masks.

    scratch=$(mktemp -d)
    git archive HEAD include src/client src/common/network.c tests/sanitize_env.py tests/test_k387_checkout_order.py | tar -x -C "$scratch"
    git show 164e82ee9:src/client/node_cache.c | sed 's/int fd = efs_connect_tcp(host, port);/int fd = checked_dial(host, port, \&(bool){false});/' > "$scratch/src/client/node_cache.c"
    python3 -B "$scratch/tests/test_k387_checkout_order.py"

Run the fixed tests separately. Six passed without warning overrides.

    for t in k387_checkout_order conn_checkout_budget connect_deadline put_reply_deadline put_retry_budget declaration_gate_handler; do
        python3 -B "tests/test_$t.py" || exit 1
    done
    python3 -B scripts/check_include_boundary.py
    python3 -B scripts/check_include_boundary.py --selftest
    make docs-check

All four pool expiry cells remained local. Controls covered reset across calls, success and expiry, a nonlisted socket error, refusal, noaccept, mute, cut then redial and silent declaration. The first fixture leaked its expected noaccept probe count into the next case. It now checks and resets the count. Separate PUT controls preserved hard slots, quota, STALE, the original pressure bound and no local degraded success or peer invalidation. All 21 K393 reply controls passed. Include checks passed at 24 includes across 10 pairs. Darwin nm -m on the extracted object showed external efs_connect_tcp and private external efs_connect_tcp_origin.

## Remaining gates

    make -k src/common/network.o src/client/node_cache.o src/client/write.o
    python3 -B tests/test_resolver_deadline.py
    for t in dial_refused dial_deadline answers_dial; do
        python3 -B tests/test_node_waiter_cut.py "$t"
    done

Base and fixed object builds exited 2 on unavailable SOCK_CLOEXEC and pthread_condattr_setclock. Resolver skipped on macOS. All three strict K106 compiles failed on empty-body and deprecated sem_init diagnostics. No warning suppression. Linux build, linked export check, resolver, strict K106, sanitizers and integrated loaded or mounted coverage remain open. Scratch archives and logs are disposable after review.
