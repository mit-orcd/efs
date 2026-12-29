| Row | State | Test commit | Change commit | Gain measured | Tests run and result | Left on hosts (full paths) |
| --- | --- | --- | --- | --- | --- | --- |
| K646 | dropped by the 5 % rule | — | — | — | 8 windows, at most 0.083% attributed CPU per process | See paths below |
| K279 | measured | `1f9ac02c9363` counting only | — | — | Keep for review. 5.88% estimated CPU on fcstor007 read16. 21 PASS, 1 NOTRUN. | See paths below |
| K321 | dropped by the 5 % rule | `4cdd730c418f` | — | — | 231,732 direct reads. Both functions together at most 1.048% per member. | See paths below |
| K300 | not reproduced | — | — | — | 42/42 target cases PASS, 0 timeouts on m0–m6 | See paths below |
| K424 | NOTRUN | — | — | — | `v1.0.3-alpha` absent at the single end-of-package check | None |

## Waiting for Mike

None.

## Declined or skipped steps

- Step 1b, `test_rdma_memcheck.py` NOTRUN on fcstor006 because `valgrind/memcheck.h` is absent. No installation attempted.
- Step 4, ten largest individual test deltas NOTRUN. The saved snapshots give only suite times, and the parallel case output lacks timestamps.
- Step 5, K424 NOTRUN because the required local release tag was absent.

## Commits on astra/105 in order

Base `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Step 0 uses the base tree alone. The two K588 picks are prerequisites shared with 1.0.4 and excluded from baseline measurements.

1. `592e44ccdacb918100b1d13fc640571aa86acecc` from `429188918b`. Includes the original evidence page and test registrations. Makefile and tests/budgets.tsv merged cleanly.
2. `1c41b72e0fa56c40d2ca5d1f40730dbfc444c0cb` from `300a1b15e3`. Its test depended on intervening test edits at `7447f8c863`. Resolved the conflict with the complete `tests/test_k588_pend_wakeup.py` from `300a1b15e3` and verified an exact match. No third pick. The net product diff moves the existing fence before the tail load in `pend_push`.
3. `1f9ac02c9363bab62d7abd7ef88e71ec5096c0ac` K279 measurement only. **Do not merge.** The default build has no counters.

Worktree `/Users/mike/Documents/Codex/2026-12-29/new-chat/work/astra-105`. No push or merge into devel or main. The accepted [Step 0](step0.md) and its original status are preserved at `d6cb60a76f`.

## Follow-up on 29 December 2026

- Step 1a. Decoded all four original recordings under shared inspect holds and released all four. The same inspection read the retained suite and benchmark files.
- Step 1b. Committed only instrumentation in src/common/rdma.c. The disabled source matches its parent apart from blank lines. Sent one commit via fcstor011. Built on fcstor006. Both build holds released. 21 of 22 transport commands passed, one NOTRUN.
- Step 1c–d. [K279 counters and design for fable](step1-k279.md). Eight windows once, fcstor011 in place of busy fcstor008. All four performance holds released. Peak with Step 0 weights was 3.88%. No product change.
- Step 2. [K321](step2-k321.md). Seven mounts, 112 readers, three member profiles. All four holds released. At the tag, `efs-bench --time 9` discovers nodes without setting a cluster ID. Every member logged type 55 refusals from fcstor004. All three inspect holds returned. The tool prints BENCH_OK for zero chunks and exits 1. No tool change.
- Step 3. [Rename](step3-rename.md). Ten cells. Private directories scaled 322.6 to 2,159.2 calls/s. The shared reference spent 92.7% of call time in the Linux parent lock. K616 covers the shared member pump. All processes stopped and all four holds released.
- Step 4. [Suite pass times](step4-suite-pass.md). Paired all seven mounts from the 21 retained result sets. Pass 2 added 27.9–29.8 s. Cause undecided. No rerun.
- Step 5. At 17:57:50 UTC on 29 December, `git rev-parse -q --verify 'refs/tags/v1.0.3-alpha^{commit}'` returned 1 with no object. No merge, edits to the three reserved paths, or K424 run. Final tracker verification found zero holds for `astra-105`.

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

The seven retained mount directories on fcstor004 are `/tmp/efs/mounts/astra105-step0/m0`, `/tmp/efs/mounts/astra105-step0/m1`, `/tmp/efs/mounts/astra105-step0/m2`, `/tmp/efs/mounts/astra105-step0/m3`, `/tmp/efs/mounts/astra105-step0/m4`, `/tmp/efs/mounts/astra105-step0/m5`, `/tmp/efs/mounts/astra105-step0/m6`. All are unmounted. No run directory was removed.

This package proposes no product change for 1.0.5 and establishes no release speedup. K279 stays for fable’s review because the same-run estimate reached 5.88% of one member’s CPU under 16-thread 64 KiB direct reads over RDMA. The diagnostic commit must stay out of the release. K646 and K321 fell below 5%, K300 did not reproduce, and K424 awaits v1.0.3-alpha. Private-directory rename scaled 6.69× with more threads on the stock tag. The suite’s per-case slowdown remains unresolved. Memcheck lacked its header, and no product patch reached the red/green, full sanitizer, mounted TCP/RDMA regression or before/after comparison stages.
