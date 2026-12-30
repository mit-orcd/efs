| Row | State | Test commit | Change commit | Gain measured | Tests run and result | Left on hosts (full paths) |
| --- | --- | --- | --- | --- | --- | --- |
| K646 | dropped by the 5 % rule | — | — | — | 8 windows, at most 0.083% attributed CPU per process | See paths below |
| K279 | dropped by the 5 % rule | `e0d2e50fd5e0` | `90ac940d08a1` record only | Best +0.36%, worst −5.54% | RED then 22 functional and 8 checker PASS. 6 timed rounds and 1 counted. | See paths below |
| K321 | dropped by the 5 % rule | `4cdd730c418f` | — | — | 231,732 direct reads. Both functions together at most 1.048% per member. | See paths below |
| K300 | not reproduced | — | — | — | 42/42 target cases PASS, 0 timeouts on m0–m6 | See paths below |
| K424 | NOTRUN | — | — | — | No local `v1.0.3-alpha` tag at 23:04:52 UTC on 29 December | None |

## Waiting for Mike

None.

## Declined or skipped steps

- Previous package, Step 1b, `test_rdma_memcheck.py` NOTRUN on fcstor006 because `valgrind/memcheck.h` is absent. No installation attempted.
- Previous package, Step 4, ten largest individual test deltas NOTRUN. The saved snapshots give only suite times, and the parallel case output lacks timestamps.
- Previous package, Step 5, K424 NOTRUN because the required local release tag was absent.
- Step 1b, automatic approval review rejected the optional shared fcstor012 source-transfer checkout as outside the authorized host scope. No grant or host access there. The tracker granted fcstor003 for the build work.
- Step 3, K424 NOTRUN. The local release tag `v1.0.3-alpha` was absent at the end of this package.

## Commits on astra/105 in order

Base `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Step 0 uses the base tree alone. The two K588 picks are prerequisites shared with 1.0.4 and excluded from baseline measurements.

1. `592e44ccdacb918100b1d13fc640571aa86acecc` from `429188918b`. Includes the original evidence page and test registrations. Makefile and tests/budgets.tsv merged cleanly.
2. `1c41b72e0fa56c40d2ca5d1f40730dbfc444c0cb` from `300a1b15e3`. Its test depended on intervening test edits at `7447f8c863`. Resolved the conflict with the complete `tests/test_k588_pend_wakeup.py` from `300a1b15e3` and verified an exact match. No third pick. The net product diff moves the existing fence before the tail load in `pend_push`.
3. `1f9ac02c9363bab62d7abd7ef88e71ec5096c0ac` K279 measurement only. **Do not merge.** The default build has no counters.
4. `e0d2e50fd5e04690add4a7a60fbb61523f525077` K279 deterministic private-wait regression test only.
5. `90ac940d08a1600eb1788ddc9b35d188ec0a7781` K279 private `message_pause` change. Counting off by default. Retained as a record after failing the release thresholds.
6. `89505993326e368fa8afd797a75b3a8d545ea680` POSIX suite receipts, only `tests/posix/posix_suite.py`.

Worktree `/Users/mike/Documents/Codex/2026-12-29/new-chat/work/astra-105`. No push or merge into devel or main. The accepted [Step 0](step0.md) and its original status are preserved at `d6cb60a76f`.

## Previously accepted steps 1–5 (29 December 2026)

- Step 1a. Decoded all four original recordings under shared inspect holds and released all four. The same inspection read the retained suite and benchmark files.
- Step 1b. Committed only instrumentation in src/common/rdma.c. The disabled source matches its parent apart from blank lines. Sent one commit via fcstor011. Built on fcstor006. Both build holds released. 21 of 22 transport commands passed, one NOTRUN.
- Step 1c–d. [K279 counters and design for fable](step1-k279.md). Eight windows once, fcstor011 in place of busy fcstor008. All four performance holds released. Peak with Step 0 weights was 3.88%. No product change.
- Step 2. [K321](step2-k321.md). Seven mounts, 112 readers, three member profiles. All four holds released. At the tag, `efs-bench --time 9` discovers nodes without setting a cluster ID. Every member logged type 55 refusals from fcstor004. All three inspect holds returned. The tool prints BENCH_OK for zero chunks and exits 1. No tool change.
- Step 3. [Rename](step3-rename.md). Ten cells. Private directories scaled 322.6 to 2,159.2 calls/s. The shared reference spent 92.7% of call time in the Linux parent lock. K616 covers the shared member pump. All processes stopped and all four holds released.
- Step 4. [Suite pass times](step4-suite-pass.md). Paired all seven mounts from the 21 retained result sets. Pass 2 added 27.9–29.8 s. Cause undecided. No rerun.
- Step 5. At 17:57:50 UTC on 29 December, `git rev-parse -q --verify 'refs/tags/v1.0.3-alpha^{commit}'` returned 1 with no object. No merge, edits to the three reserved paths, or K424 run. Final tracker verification found zero holds for `astra-105`.

## K279 change and suite control

The preceding set of five reports was accepted at `e7ddf1372e`. The status above reflects the latest package.

- Step 1a. Test-only commit sent with `send-src.sh` through fcstor006 under a build hold. Hold released.
- The subsequent fcstor006 build checkout returned 409 at 18:47 and 18:55 UTC. Claude’s K432/K425 mounted red session (`local_95f118ec-18d3-4579-b743-6a4a1a3b8e7f`) had it alone for the 1.0.1 TCP POSIX gate. No ORCD command was sent while held by that session.
- Step 1a continued on Mike’s instruction to find another host. The tracker granted fcstor003 with build activity. The real queued eventfd case delivered one frame, wrote once and entered one poll. `owner_writes == 0` failed on the unchanged code. Hold returned.
- Step 1b. Only `message_pause` changed. The separate external-FD path retains its level wake. No change to the K588 producer order or signal.
- Step 2 preparation. Added opt-in worker and parent timings and pass-start directory counts. A local harness check passed on a normal directory for ordinary and mount-level cases and with timing off.
- Step 1c. [K279 private wait](step6-k279-change.md). fcstor003 x86-64, mlx5_2. All 22 required functional checks passed, plus eight checker executions. No ThreadSanitizer report. The initial release was blocked as premature. After confirming the saved exit code 0 and both checker verdicts, released the sanitizer hold.
- Paired builds and suite harness prepared on fcstor003. The release was initially blocked as premature. A separate read verified the saved 0 exit and all four completion markers. The build hold was then released.
- First exclusive request for the common four-host layout at 20:33 UTC returned HTTP 409 on all four. Claude’s `local_c60d43e8` was running the 1.0.3 comparison. No timed host was contacted.
- Second request at 21:33 UTC. The three members were still exclusive to `local_c60d43e8` for rename16 placement. Only fcstor004 was granted. No process or mount started. An automatic review initially blocked return of the unused hold. The tracker confirmed the partial layout and fcstor004 was released.
- Step 1d–e. [K279 comparison](step6-k279-change.md). The third request granted all four performance holds. Automatic review initially blocked the client while grants were unconfirmed. Verified all four independently before the single client launch. Completed A B B A A B and B counted. No window gained 5% and stat1 lost 5.54%. K279 drops. All 28 process shutdowns successful and all holds returned.
- Step 2. [Suite control](step7-suite-pass.md). One new four-host performance reservation, returned after the three passes. Stock `4cdd730c418f` RDMA, seven mounts, external sampler off. All 4,704 cases timed, 4,683 PASS and 21 SKIP. The median was 60.1, 57.8 and 56.3 s. The original jump was absent because pass 1 was also slow. Both long in-suite queries wait for fresh content, as discussed in K342. No visible entries carried into any pass. The earlier sequence lacks individual timings, so its difference remains unexplained.
- Step 3. At 23:04:52 UTC on 29 December 2026 the single end-of-package check `git rev-parse -q --verify 'refs/tags/v1.0.3-alpha^{commit}'` exited 1 with no output in `astra/105`. K424 NOTRUN. No merge, client changes or K424 runs.

## Retained paths

| Host | Contents | Full paths |
| --- | --- | --- |
| fcstor005 | Stock build and build log | `/home/erbmi1/efs/src/4cdd730c418f-astra105` (shared), `/tmp/efs/logs/4cdd730c418f/astra105-stock-build` |
| fcstor007 | Member 1, logs and run coordination | `/data1/09/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0`, `/home/erbmi1/efs/src/4cdd730c418f-astra105/astra105-step0` (shared) |
| fcstor008 | Member 2 and logs | `/data1/09/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0` |
| fcstor009 | Member 3 and logs | `/data1/09/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0` |
| fcstor004 | Mount directory and logs | `/tmp/efs/mounts/astra105-step0`, `/tmp/efs/logs/4cdd730c418f/astra105-step0` |
| fcstor004, fcstor007, fcstor008, fcstor009 | Inspection only, each host | `/tmp/efs/logs/4cdd730c418f/astra105-inspect1` |
| fcstor006 | Counter build (shared) and unit output | `/home/erbmi1/efs/src/1f9ac02c9363-astra105`, `/tmp/efs/logs/1f9ac02c9363/astra105-wake-build` |
| fcstor007, fcstor011, fcstor009, fcstor004 | Step 1 profiles, logs and screen summary on each | `/tmp/efs/logs/1f9ac02c9363/astra105-wake1` |
| fcstor007 | Shared timing and coordination directory | `/home/erbmi1/efs/src/1f9ac02c9363-astra105/astra105-wake1` |
| fcstor007, fcstor011, fcstor009 | Private store on each | `/data1/09/astra105-wake1` |
| fcstor004 | Mount directory and unmounted directories | `/tmp/efs/mounts/astra105-wake1`, `/tmp/efs/mounts/astra105-wake1/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Step 2 profiles, logs and screen summary on each | `/tmp/efs/logs/4cdd730c418f/astra105-mount112` |
| fcstor007 | Shared timing and coordination directory | `/home/erbmi1/efs/src/4cdd730c418f-astra105/astra105-mount112` |
| fcstor007, fcstor008, fcstor009 | Private store on each | `/data1/09/astra105-mount112` |
| fcstor004 | Mount directory and unmounted directories | `/tmp/efs/mounts/astra105-mount112`, `/tmp/efs/mounts/astra105-mount112/m0`, `/tmp/efs/mounts/astra105-mount112/m1`, `/tmp/efs/mounts/astra105-mount112/m2`, `/tmp/efs/mounts/astra105-mount112/m3`, `/tmp/efs/mounts/astra105-mount112/m4`, `/tmp/efs/mounts/astra105-mount112/m5`, `/tmp/efs/mounts/astra105-mount112/m6` |
| fcstor007, fcstor008, fcstor009 | Step 2b retained log checks on each | `/tmp/efs/logs/4cdd730c418f/astra105-logmatch` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Step 3 profiles, logs and screen summary on each | `/tmp/efs/logs/4cdd730c418f/astra105-rename` |
| fcstor007 | Shared timing and coordination directory | `/home/erbmi1/efs/src/4cdd730c418f-astra105/astra105-rename` |
| fcstor007, fcstor008, fcstor009 | Private store on each | `/data1/09/astra105-rename` |
| fcstor004 | Mount directory and unmounted directories | `/tmp/efs/mounts/astra105-rename`, `/tmp/efs/mounts/astra105-rename/m0` |
| fcstor004 | Step 3 screen progress for the long mount decode | `/tmp/efs/logs/4cdd730c418f/astra105-rename-progress` |
| fcstor003 | K279 original Linux eventfd failure | `/home/erbmi1/efs/src/e0d2e50fd5e0-astra105`, `/tmp/efs/logs/e0d2e50fd5e0/astra105-k279-red` |
| fcstor003 | K279 B with counting disabled, all Step 1c results | `/home/erbmi1/efs/src/90ac940d08a1-astra105`, `/tmp/efs/logs/90ac940d08a1/astra105-k279-checks` |
| fcstor003 | asan checker build, log and entry directory | `/tmp/efs/logs/90ac940d08a1/astra105-k279-checks/asan`, `/tmp/efs/logs/90ac940d08a1/astra105-k279-checks/asan/build`, `/tmp/efs/logs/90ac940d08a1/astra105-k279-checks/asan/entries-4hcy_mwb` |
| fcstor003 | tsan checker build, log and entry directory | `/tmp/efs/logs/90ac940d08a1/astra105-k279-checks/tsan`, `/tmp/efs/logs/90ac940d08a1/astra105-k279-checks/tsan/build`, `/tmp/efs/logs/90ac940d08a1/astra105-k279-checks/tsan/entries-iynan1w8` |
| fcstor003 | A baseline source, B counting source, timing-only suite tree | `/home/erbmi1/efs/src/1c41b72e0fa5-astra105`, `/home/erbmi1/efs/src/90ac940d08a1-astra105-count`, `/home/erbmi1/efs/src/89505993326e-astra105` |
| fcstor003 | Paired build logs and screen status | `/tmp/efs/logs/1c41b72e0fa5/astra105-k279-pair` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Paired round screen summary on each | `/tmp/efs/logs/90ac940d08a1/astra105-k279-ab` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Round 1 logs on each, shared coordination on fcstor007 | `/tmp/efs/logs/1c41b72e0fa5/astra105-k279-r1`, `/home/erbmi1/efs/src/1c41b72e0fa5-astra105/astra105-k279-r1` |
| fcstor007, fcstor008, fcstor009 | Round 1 store on each | `/data1/09/astra105-k279-r1` |
| fcstor004 | Round 1 mount directory and m0 | `/tmp/efs/mounts/astra105-k279-r1`, `/tmp/efs/mounts/astra105-k279-r1/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Round 2 logs on each, shared coordination on fcstor007 | `/tmp/efs/logs/90ac940d08a1/astra105-k279-r2`, `/home/erbmi1/efs/src/90ac940d08a1-astra105/astra105-k279-r2` |
| fcstor007, fcstor008, fcstor009 | Round 2 store on each | `/data1/09/astra105-k279-r2` |
| fcstor004 | Round 2 mount directory and m0 | `/tmp/efs/mounts/astra105-k279-r2`, `/tmp/efs/mounts/astra105-k279-r2/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Round 3 logs on each, shared coordination on fcstor007 | `/tmp/efs/logs/90ac940d08a1/astra105-k279-r3`, `/home/erbmi1/efs/src/90ac940d08a1-astra105/astra105-k279-r3` |
| fcstor007, fcstor008, fcstor009 | Round 3 store on each | `/data1/09/astra105-k279-r3` |
| fcstor004 | Round 3 mount directory and m0 | `/tmp/efs/mounts/astra105-k279-r3`, `/tmp/efs/mounts/astra105-k279-r3/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Round 4 logs on each, shared coordination on fcstor007 | `/tmp/efs/logs/1c41b72e0fa5/astra105-k279-r4`, `/home/erbmi1/efs/src/1c41b72e0fa5-astra105/astra105-k279-r4` |
| fcstor007, fcstor008, fcstor009 | Round 4 store on each | `/data1/09/astra105-k279-r4` |
| fcstor004 | Round 4 mount directory and m0 | `/tmp/efs/mounts/astra105-k279-r4`, `/tmp/efs/mounts/astra105-k279-r4/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Round 5 logs on each, shared coordination on fcstor007 | `/tmp/efs/logs/1c41b72e0fa5/astra105-k279-r5`, `/home/erbmi1/efs/src/1c41b72e0fa5-astra105/astra105-k279-r5` |
| fcstor007, fcstor008, fcstor009 | Round 5 store on each | `/data1/09/astra105-k279-r5` |
| fcstor004 | Round 5 mount directory and m0 | `/tmp/efs/mounts/astra105-k279-r5`, `/tmp/efs/mounts/astra105-k279-r5/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Round 6 logs on each, shared coordination on fcstor007 | `/tmp/efs/logs/90ac940d08a1/astra105-k279-r6`, `/home/erbmi1/efs/src/90ac940d08a1-astra105/astra105-k279-r6` |
| fcstor007, fcstor008, fcstor009 | Round 6 store on each | `/data1/09/astra105-k279-r6` |
| fcstor004 | Round 6 mount directory and m0 | `/tmp/efs/mounts/astra105-k279-r6`, `/tmp/efs/mounts/astra105-k279-r6/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Round 7 logs on each, shared coordination on fcstor007 | `/tmp/efs/logs/90ac940d08a1/astra105-k279-r7`, `/home/erbmi1/efs/src/90ac940d08a1-astra105-count/astra105-k279-r7` |
| fcstor007, fcstor008, fcstor009 | Round 7 store on each | `/data1/09/astra105-k279-r7` |
| fcstor004 | Round 7 mount directory and m0 | `/tmp/efs/mounts/astra105-k279-r7`, `/tmp/efs/mounts/astra105-k279-r7/m0` |
| fcstor007, fcstor008, fcstor009, fcstor004 | Step 7 logs and screen summary on each, 21 pairs of .out and .tsv files on fcstor004 | `/tmp/efs/logs/4cdd730c418f/astra105-nostats` |
| fcstor007 | Shared timing and coordination directory | `/home/erbmi1/efs/src/4cdd730c418f-astra105/astra105-nostats` |
| fcstor007, fcstor008, fcstor009 | Private store on each | `/data1/09/astra105-nostats` |
| fcstor004 | Mount directory and unmounted directories | `/tmp/efs/mounts/astra105-nostats`, `/tmp/efs/mounts/astra105-nostats/m0`, `/tmp/efs/mounts/astra105-nostats/m1`, `/tmp/efs/mounts/astra105-nostats/m2`, `/tmp/efs/mounts/astra105-nostats/m3`, `/tmp/efs/mounts/astra105-nostats/m4`, `/tmp/efs/mounts/astra105-nostats/m5`, `/tmp/efs/mounts/astra105-nostats/m6` |

The seven retained mount directories on fcstor004 are `/tmp/efs/mounts/astra105-step0/m0`, `/tmp/efs/mounts/astra105-step0/m1`, `/tmp/efs/mounts/astra105-step0/m2`, `/tmp/efs/mounts/astra105-step0/m3`, `/tmp/efs/mounts/astra105-step0/m4`, `/tmp/efs/mounts/astra105-step0/m5`, `/tmp/efs/mounts/astra105-step0/m6`. All are unmounted. No run directory was removed.

No new 1.0.5 product change is proposed. On the three-member RDMA cluster with one fcstor004 client, K279 gained at most 0.36% and lost 5.54% on single-thread stat, missing both release thresholds. The test, change, counter build and suite timing code remain on astra/105 for review only. K646 and K321 fell below 5%, the directory timeouts did not recur and the separate-parent rename results called for no change. The one sampler-off control ran slowly from pass 1 and cannot establish why the original first pass was faster. K424 was untested because the release tag was absent. The earlier Memcheck run lacked its header. All holds were returned.
