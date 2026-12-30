| Row | State (counted / dropped, below 5 % / changed / no gain shown / stopped / NOTRUN) | Requests per call before and after | Test commit | Change commit | Median B over A | Tests run and result | Left on hosts (full paths) |
|---|---|---|---|---|---|---|---|
| K608 | stopped | 10 to 8 same dir, 11 to 9 other dir (with 76edfe4ac3, since reverted) | ccf57e08d6 (stubs 41a3fb3dd1, edit f0060260fd) | 76edfe4ac3, reverted by a114a0f6e8 | rename 1 / 16 threads: same 1.105 / 1.045, other 1.021 / 1.037, over 1.020 / 1.061; guards: save 1.029 / 1.037, create-unlink 0.958 / 0.990, ls -l 0.961 / 0.965 (node9900 alone, TCP, 6 runs) | 47 PASS, 1 NOTRUN (stage_evict_lru, LSan refused); TSan 8/8 PASS; ASan 9/9 PASS; code graph and docs-check PASS; make test FAIL 0 on both | node9900:/data1/efs/src/b1e8ac72db00-grok106, node9900:/data1/efs/src/76edfe4ac390-grok106, node9900:/data1/efs/runs/grok106-k608-count, node9900:/data1/efs/mounts/grok106-k608-count, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k608-count, node9900:/data1/efs/runs/grok106-k608-base, node9900:/data1/efs/mounts/grok106-k608-base, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k608-base, node9900:/data1/efs/runs/grok106-k608-mt-base, node9900:/data1/efs/mounts/grok106-k608-mt-base, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k608-mt-base, node9900:/data1/efs/runs/grok106-k608-tests, node9900:/data1/efs/mounts/grok106-k608-tests, node9900:/data1/efs/logs/76edfe4ac390-grok106/grok106-k608-tests, node9900:/data1/efs/runs/grok106-k608-gate, node9900:/data1/efs/mounts/grok106-k608-gate, node9900:/data1/efs/logs/76edfe4ac390-grok106/grok106-k608-gate, node9900:/data1/efs/runs/grok106-k608-mt-branch, node9900:/data1/efs/mounts/grok106-k608-mt-branch, node9900:/data1/efs/logs/76edfe4ac390-grok106/grok106-k608-mt-branch, node9900:/data1/efs/runs/grok106-k608-rate, node9900:/data1/efs/mounts/grok106-k608-rate, node9900:/data1/efs/logs/76edfe4ac390-grok106/grok106-k608-rate, fstor007:/data1/efs/src/76edfe4ac390-grok106, fstor007:/data1/efs/runs/grok106-k608-asan, fstor007:/data1/efs/logs/76edfe4ac390-grok106/grok106-k608-asan |
| K359 | stopped | 3 / 9 STATUS by source (3 / 9 members); no change | none | none | NOTRUN (no change) | none (no change) | node9900:/data1/efs/runs/grok106-k359-count, node9900:/data1/efs/mounts/grok106-k359-count, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k359-count |
| K654 | stopped | 3012 (1,000 entries), 300400 (100,000); no change | none | none | NOTRUN (no change) | none (no change) | node9900:/data1/efs/runs/grok106-k654-count, node9900:/data1/efs/mounts/grok106-k654-count, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k654-count |
| K637 | counted | n/a (tests only) | 8a1a1e9685, 42b594f2c6 | none | NOTRUN (tests only) | strict form FAIL as found (44 wrong times); totals form PASS; recipe, code graph, docs-check PASS | node9900:/data1/efs/src/8a1a1e968504-grok106, node9900:/data1/efs/runs/grok106-k637-unit, node9900:/data1/efs/logs/8a1a1e968504-grok106/grok106-k637-unit, node9900:/data1/efs/src/42b594f2c662-grok106, node9900:/data1/efs/runs/grok106-gate, node9900:/data1/efs/mounts/grok106-gate, node9900:/data1/efs/logs/42b594f2c662-grok106/grok106-gate |

## Waiting for Mike

Nothing.

## For the tech lead

- K608: the revert keeps the guide counts in src/client/README.md and src/client/efs_fuse/README.md, which the surviving test needs. The stub in test_k206_namespace_size.py and the drop form in test_committed_directory_stage.py stay on the branch unused.
- K637: the repair belongs in src/meta. The rollup times of a directory keep an entry that left it. Nothing reads those time rollups (details in K637.md). The `totals` form of the test stays in make test.
- The bodiless `if (ptab != dtab)` in src/meta/metadata.c 2867 is left unrepaired.

## Declined or skipped steps

- K608: TSan for k206_namespace_size and stage_evict_lru NOTRUN; the TSan list has no such entries. Both passed under ASan.
- K608: ASan on node9900 NOTRUN (asan runtime missing); run on fstor007. test_stage_evict_lru on node9900 NOTRUN (LeakSanitizer refused).
- K608: an empty line in my test list stopped the first test run with exit 125 after all 48 tests; the count, sanitizers and make test ran in later runs.
- K608: no further rate series and no investigation of the guard shortfalls; rule 11 forbids repeating a series and sends the row to closing.
- K359 measured STATUS count: NOTRUN. EFS_RPC_PROF does not count STATUS and the strace of my mount recorded nothing.
- K359 and K654: no code, as decided.
- K637 4a count: not run; the row is tests only and Astra is measuring the mount's share.
- K637 first unit run at 8a1a1e968504: aborted on an assertion of my own test (keep_last 0); that case was removed in 42b594f2c662.
- 4h Q3T and Q3R: not run, as decided; cited from docs/status/2026-12/gate103-run-20261229.md (at 84a33b4f27), 1.0.3 tested commit fa53680e6c, fcstor006 alone. Q3T (TCP): PASS, 28 of 28 gates. Q3R (RDMA): 31 of 31 gates passed, the four POSIX gates among them; that part's one red line was a card line expected beforehand. Neither covers the reverted K608 change.

## Commits of grok/106 in order

Base b1e8ac72db002c8d025c6a0a4e583329edfc920e. Nothing pushed, nothing merged. No grok-106 hold remains.

1. 8a1a1e96850441a63a707ceef54a87127ea7f6e7 test(K637): parent rollup times and totals after an entry leaves a directory
2. 42b594f2c6626052fcadea4a88af82d7905990f6 test(K637): keep to the unlink form the mount uses (keep_last 1)
3. ccf57e08d60853a256b110cf039567a81417b24b test(K608): parents show the change after rename() on the same and a second mount
4. 41a3fb3dd15ecb11cce83b808e1ba52fc73057a6 test(K608): stub efs_client_stage_drop_live in tests that cut efs_client_rename_at
5. f0060260fda10df66792eec62f2898e315434446 test(K608): each parent of a committed rename is dropped or read again
6. 76edfe4ac39070df8f9be61feb1d040e84d4a238 perf(K608): drop cached parent rows after rename() instead of reading them
7. a114a0f6e8d1106e624987c982ba539d2fff4477 Revert "perf(K608): drop cached parent rows after rename() instead of reading them"

## Summary

1.0.6 as it stands on grok/106 would contain no speed change. It contains tests only: the accepted K637 unit test that a directory's rollup totals stay right after an entry leaves, the K608 mounted test that both parents show the change after rename(), and the K608 edit of test_committed_directory_stage.py with its stub. K608's change, which cut rename() from 10 to 8 and from 11 to 9 requests and reached 1.105 in its best cell, is left out and reverted because three guard cells fell below 0.97 (0.958 to 0.965), within a spread between runs of one side that was larger than the shortfall. K359 is left out because a shorter per-member bound is Mike's decision and parallel requests gain under 1 ms once per 5 s; its open part is the 5 s EFS_NODE_ADMISSION_MS wait in efs_client_conn_get. K654 is left out because the choice belongs to K639. Not tested: the POSIX suites on this branch (cited from 1.0.3, which lacks the K608 change), the K608 rates over RDMA or across several hosts, the cause of the guard shortfalls, a parent changed by another mount during rename() and a server failing right after it, TSan for k206_namespace_size and stage_evict_lru (no such entries), the six make test entries node9900 cannot run, make test after the revert, and the measured STATUS count of K359.

## Not committed

Not committed: nothing.
