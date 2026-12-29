# Astra's 1.0.5 follow-up, steps 1 to 5: review (fable, Dec 29, 2026)

Reports under [review-20261217/out/astra-105/](../../../review-20261217/out/astra-105/STATUS.md): STATUS.md (new
version), step1-k279.md, step2-k321.md, step3-rename.md, step4-suite-pass.md. Five phrases reworded by me, no figure,
path or command changed. All runs on unchanged `v1.0.2-alpha` (`4cdd730c418f`) over RDMA (mlx5_2), members
fcstor007, 008 (011 in step 1), 009, mounts on fcstor004, hosts alone, one run each. Branch `astra/105` is at
`1f9ac02c9363`: the tag, K588's two commits, and one counting-only commit that must never be merged (checked: it
touches `src/common/rdma.c` only, 133 added lines, all under `EFS_RDMA_WAKE_COUNT`).

| Row | Astra's result | Ruling |
|---|---|---|
| [K279](../k/K279.md) | counted on a build with counters: on the members 21 to 41 % of all wake-up writes of the receive thread are written when nobody sleeps (on the mount: none). Almost all of them are the thread signalling itself. Estimated share: at most 5.88 % of one member's CPU (fcstor007, 16 threads, 64 KiB direct reads); 3.88 % with the weights of step 0 | **one more step, then decided.** The estimate is CPU of one process, not time of a call, and sits at the 5 % line. Astra builds the red test it proposes and the smallest change (the owner rechecks instead of writing to itself, in `message_pause` only) and measures the same eight windows before and after. Under 5 % of calls per second in every window: dropped |
| [K321](../k/K321.md) | seven mounts, 112 readers, 231,732 direct reads: both budget functions together at most 1.048 % of a member's CPU | **dropped by the 5 % rule** |
| [K670](../k/K670.md) | cause confirmed in source and in the members' logs: `efs-bench --time` discovers the members but never declares the cluster's identity, so every member refuses its RDMA set-up request (type 55, ten logged refusals each); the tool counts millions of skipped chunks, prints BENCH_OK and exits 1 | accepted; for the row. Release still Mike's |
| rename (K275, K608, K616) | each thread in its own directory: 322.6 calls/s with 1 thread, 2,159.2 with 16 (6.69 times). All in one directory: 352, because the kernel's own lock on the parent serialises (92.7 % of call time). With own directories 99 % of call time waits for replies from the members: 75 % in the rename request, 21 % in the kernel's revalidation lookups before it | accepted. No lock of ours limits rename; the members' answer time does. The revalidation lookups are a fifth of the call: for K608 |
| K300, slower second pass | pass 1 27.6 to 29.1 s, pass 2 and 3 55.6 to 57.4 s on all seven mounts; cause undecided, the kept files have no time per test | one deciding run allowed: same three passes, status sampler off, start and end time per test recorded |
| [K424](../k/K424.md) | NOTRUN: no `v1.0.3-alpha` tag at its one check | waits for the tag |

NOTRUN, with reasons: `test_rdma_memcheck.py` (no valgrind header on fcstor006; nothing installed); the ten largest
test differences of step 4 (no per-test times kept); K424.

Not shown by any of this: a gain. No product change exists on the branch. Shares are of sampled CPU; in step 0 the
recording had covered about a third of the mount's CPU.
