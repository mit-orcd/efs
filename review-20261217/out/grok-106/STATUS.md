| Row | State (counted / dropped, below 5 % / changed / no gain shown / stopped / NOTRUN) | Requests per call before and after | Test commit | Change commit | Median B over A | Tests run and result | Left on hosts (full paths) |
|---|---|---|---|---|---|---|---|
| K608 | stopped | 10 same dir, 11 other dir; no change | none | none | NOTRUN (no change) | none (no change) | node9900:/data1/efs/runs/grok106-k608-count, node9900:/data1/efs/mounts/grok106-k608-count, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k608-count, node9900:/data1/efs/src/b1e8ac72db00-grok106 |
| K359 | stopped | 3 / 9 STATUS by source (3 / 9 members); no change | none | none | NOTRUN (no change) | none (no change) | node9900:/data1/efs/runs/grok106-k359-count, node9900:/data1/efs/mounts/grok106-k359-count, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k359-count |
| K654 | stopped | 3012 (1,000 entries), 300400 (100,000); no change | none | none | NOTRUN (no change) | none (no change) | node9900:/data1/efs/runs/grok106-k654-count, node9900:/data1/efs/mounts/grok106-k654-count, node9900:/data1/efs/logs/b1e8ac72db00-grok106/grok106-k654-count |
| K637 | counted | n/a (tests only) | 8a1a1e9685, 42b594f2c6 | none | NOTRUN (tests only) | strict form FAIL as found (44 wrong times); totals form PASS; recipe, code graph, docs-check PASS | node9900:/data1/efs/src/8a1a1e968504-grok106, node9900:/data1/efs/runs/grok106-k637-unit, node9900:/data1/efs/logs/8a1a1e968504-grok106/grok106-k637-unit, node9900:/data1/efs/src/42b594f2c662-grok106, node9900:/data1/efs/runs/grok106-gate, node9900:/data1/efs/mounts/grok106-gate, node9900:/data1/efs/logs/42b594f2c662-grok106/grok106-gate |

## Waiting for Mike

- K608: may tests/test_committed_directory_stage.py be edited and a pin-respecting drop of a live directory row be added to src/client/stage_evict.c? Without both, only one GETATTR (4.7 % of rename() with absolute paths) can go. Options in K608.md.
- K359: may tests/test_statfs_refresh_order.py be edited for parallel STATUS requests, and how long should the per-member time bound be? Options in K359.md.
- K654: readdirplus helps only with an entry and attribute validity above 0 (K639). Which option in K654.md, if any?
- K637: keep the `totals` form in make test, or move the strict test to NOT_WIRED in tests/test_make_test_recipe.py?
- 4h: may make test and the POSIX gate run with their own ports? Several fast tests start efsd on kernel-chosen ports and Q3T/Q3R use fixed ports from 18900, outside 24600-24799.

## Declined or skipped steps

- K608 steps 4c to 4f: not done, the row stopped because the change needs files outside section 2.
- K359 measured STATUS count: NOTRUN. EFS_RPC_PROF does not count STATUS and the strace of my mount recorded nothing; not retried in another form.
- K359 steps 4c to 4f: not done, the row stopped because the change needs an existing test file edited.
- K654 steps 4c to 4f: not done, the kernel asks again at validity 0 and the brief stops the row there.
- K637 4a count: not run; the row is tests only and Astra is measuring the mount's share.
- K637 first unit run at 8a1a1e968504: aborted on an assertion of my own test (keep_last 0); that case was removed in 42b594f2c662.
- 4h make test comparison: NOTRUN. I started it without confining ports; it had run about 66 of 982 commands and started three efsd on ports 34393, 44665 and 59521 before I stopped it. All its processes ended and its mounts are gone. Several fast tests (for example test_env_removed.py, test_transport_select.py) choose ports themselves, so the full suite cannot be held to 24600-24799. To stop it I contacted node9900 twice inside the 3-minute interval.
- 4h Q3T: not rerun, cited. No product code changed (src and include identical to the 1.0.3 tested commit fa53680e6c). docs/status/2026-12/gate103-run-20261229.md: part 4 PASS, 28 of 28 gates including posix-core, posix-durability, posix-extras, posix-2client, TCP, fcstor006 alone.
- 4h Q3R: NOTRUN. The same page (at 3569896588) still lists part 5 as running, so there is no result to cite, and the gate's fixed ports lie outside 24600-24799.

## Commits of grok/106 in order

Base b1e8ac72db002c8d025c6a0a4e583329edfc920e.

1. 8a1a1e96850441a63a707ceef54a87127ea7f6e7 test(K637): parent rollup times and totals after an entry leaves a directory
2. 42b594f2c6626052fcadea4a88af82d7905990f6 test(K637): keep to the unlink form the mount uses (keep_last 1)

## Summary

1.0.6 as it stands on grok/106 would contain no speed change, only a unit test for K637 showing that the rollup times of a directory keep a removed entry while its totals are right. K608 is left out because removing the parent read after the commit needs an existing test edited and a safe eviction call outside the allowed files, and the one read that could go alone is 4.7 % of rename(). K359 is left out because an existing test admits only the serial form and the per-member bound is undecided. K654 is left out because readdirplus saves nothing at validity 0, which ties it to K639. Not tested: every before-and-after performance comparison, the measured STATUS count, the make test comparison against the base, and the POSIX suites over RDMA; the TCP POSIX result is cited from the 1.0.3 release run.
