# Astra test-only slice

Source: `codex/astra-alpha-integration` (4103c2893), commits not in devel (`git cherry devel`, `+`), whose files are all under `tests/` or the Makefile/`tests/budgets.tsv` lines that wire them. Base: devel f46e5689a. Count: 364 unique commits on the astra branch; 26 test-only (under the 60 limit).

| # | commit | subject | files |
|---|---|---|---|
| 1 | `8c16c6a31` | K397 reproduce repeated first-voter probes across read deadlines | tests/test_k168_hint_unit.py |
| 2 | `eab6ede5e` | test(peer): reproduce pre-lock clock underflow on a freshly returned l | tests/test_peer_pool_deadline.py |
| 3 | `c1dbdf16c` | Isolate K379 fake sweep cursors by inode, generation and lane | tests/test_k379_trunc_unhosted.py |
| 4 | `1a56939e2` | Exercise generation isolation through the fake cursor lookup | tests/test_k379_trunc_unhosted.py |
| 5 | `e409b5f23` | K386: run the writer regression in the fast suite | Makefile tests/budgets.tsv |
| 6 | `cfe122d5e` | Reject mixed six-member selectors and report K395 episodes after flag  | Makefile tests/budgets.tsv tests/test_k106_accept_starved.py tests/test_k395_sixcut_evidence.py |
| 7 | `4cbfa2a99` | Reject short K395 writes and measure calls and settlement on a monoton | tests/test_k106_accept_starved.py tests/test_k395_sixcut_evidence.py |
| 8 | `cc9d2bd69` | K393: reproduce unchanged local PUT reply polls with an inert clock | tests/test_put_reply_deadline.py |
| 9 | `197fc4a42` | K393: follow wave 723 third replies through retry and degraded recordi | tests/test_put_reply_deadline.py |
| 10 | `cb901232d` | K384: check whole REPORT retry ownership after restoring a chunk | tests/test_k171_report_wait.py |
| 11 | `6238beb0e` | Run A13 and E4 status regressions without launching the qualification  | tests/test_qualify_driver.py |
| 12 | `3805562d9` | K393: pin caller outcomes after local TCP send pressure | tests/test_put_reply_deadline.py |
| 13 | `3801eefa9` | Synchronize the simulated member down mark in the threaded PUT regress | tests/test_put_reply_deadline.py |
| 14 | `c365b17a2` | K393: pin caller decisions after a TCP send cap with budget left | tests/test_put_reply_deadline.py |
| 15 | `1d9b2eec0` | K393: exercise socket caps under a real K171 progress scope | tests/test_put_reply_deadline.py |
| 16 | `1df014dfa` | K34 regression only: expose late probes and contradictory recovered ma | tests/test_put_retry_budget.py |
| 17 | `9250309ec` | K34: exercise retained ACKs and down-mark recovery through actual PUT  | tests/test_put_reply_deadline.py |
| 18 | `2cfd1201d` | K106: compare non-OK PUT replies across the down-mark recheck | tests/test_put_reply_deadline.py |
| 19 | `c21ac54eb` | K379: test malformed stamps only after a successful sweep proposal | tests/test_k379_trunc_unhosted.py |
| 20 | `a4ad88c50` | K106: exercise TCP PUT frame completion across the down-mark recheck | tests/test_put_reply_deadline.py |
| 21 | `94358ab31` | K393 reproduce TCP setup expiry attribution through PUT checkout | tests/test_k387_checkout_order.py |
| 22 | `947713fd3` | Cover both chunk-only files through K384 failed REPORT restoration | tests/test_k171_report_wait.py |
| 23 | `b36a1831d` | K393 test local TCP expiry at the cooldown threshold and after restric | tests/test_conn_checkout_budget.py tests/test_k387_checkout_order.py |
| 24 | `1e701de89` | Trace partial K384 snapshot allocations and recovery under stopped-clo | tests/test_k171_report_wait.py |
| 25 | `33a2107f0` | K379 exercise host GC against extracted LSM work and callback cursors | tests/test_trunc_gc_fairness.py tests/trunc_gc_cursor.c |
| 26 | `633f3c5ab` | K379 trace malformed truncate markers and healthy tail recovery in mem | tests/trunc_gc_cursor.c |
