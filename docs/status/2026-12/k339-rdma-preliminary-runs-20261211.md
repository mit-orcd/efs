# K339 · What the December 11 RDMA pilot runs measured

Historical record written by Astra on December 28, 2026 from kept run data; not rerun. Figures are from the builds and hosts named below.

These historical runs supplement K339, K331 and K340. They used private builds from `485c730cb02ced04fe2226673da9dde84d34de4f`. One writer wrote a fresh 1 GiB file in 1,024 calls of 1 MiB each, followed by one `fsync()`. Buffer alignment and one FUSE callback per application call were not established. No release or restart qualification is claimed.

## Two four-root smoke runs

A private four-member RDMA cluster used four storage roots per member, 64 GiB quota per member, and a separate client. The Python writer preloaded the input and timed the first write through the return of `fsync()` with the monotonic clock. The stock-counter run took 1.644655 s including 218.044 ms for `fsync()`. The shared-guard trace took 1.388212 s including 186.245 ms for `fsync()`. Each was a single setup check. They used different instrumentation and cannot establish a speedup.

Both files passed the recorded fresh-mount SHA-256 check. The first run exited 71 because the stop script lacked its process-discovery helper. Recovery and teardown both returned 0. The second run and teardown returned 0. Neither observation enters the 40 planned measurements in K340 and K331.

The input and peer digests were `d629960883e0f5c284d578f9650aac0cc08ceb374d27f91691475b25ea16e442`. The client executable digest in both records was `69c7704e887787bd38c4d27c1d0cb6539c1d9af1372d8339fdf585624710f322`.

## Separate two-host timing and publication checks

Four members shared two hosts, two members per host and one XFS root per member, with 32 GiB quotas. The client ran on one of those hosts. The C writer read a block from a local random input file before each write. Its total includes those reads and ends at the return of `fsync()`. The three elapsed times were 1.680215, 1.785998 and 1.709722 s. Final sync took 86.548, 42.654 and 56.461 ms respectively. All three same-mount digests matched. These are separate from the GNU dd rates in K339.

A second experiment on that fixture alternated three stock and three instrumented mounts with private libfuse 3.18.3. Rates including final sync were 604.10, 632.18 and 605.50 MB/s on stock, and 613.63, 606.03 and 535.21 MB/s with instrumentation. All six reopened files matched the input. The third instrumented run was 11.6% slower than its control.

Of 3,072 instrumented writes, 124 took over 2 ms. They totaled 2,207.858 ms. Intervals joined by file offset, byte coverage and monotonic time included 2,003.869 ms waiting for publication slots, 3.143 ms taking the initial dirty mutex and zero waiting for global capacity. The slot interval includes waking and taking the mutex again. The observer could not identify the owner or join these waits to member-side storage guards. A same-store revision comparison was not run because the formats differed.

## Reproduction record

The retained recipes sit under `2026-11-25/efs-stage3-review-20261125/outputs/` in the original Codex workspace (outside this repository). For the smoke checks, use `k339-next/primary/client-arm.sh` and `write-1m.py SOURCE TARGET` with each matching member build. For the timing experiment, compile `k339-orcd-mini-485c730c/write-timing.c` with `gcc -O2 -Wall -Wextra -Werror` and invoke the writer with the local source and a fresh destination. The source archive SHA-256 is `1688469fd3c6af4a5e78900448dfb4eaab6828c0e365924475b98c0839d17d18`. The publication experiment used `k339-gate-followup-20261211/compare-gate.sh`, `probe-gate.py` and `analyze.py`. Preserve the site-specific recipes, observer patches, reduced results and review notes. This page records existing evidence. No new run was made.
