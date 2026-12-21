# K350 · XFS free extents after mixed-size file churn

Fable queue #59, D166 item 9. Tracker #677. No EFS code changed.

Each host ran four cases at 200,000 files per case. Every file contains one fragment. The uniform mixture contains equal counts of each 4 KiB multiple from 4 to 64 KiB. The small-file mixture repeats 4, 8, 16, 32 and 64 KiB with counts 8, 4, 2, 1 and 1 per 16 files. Each case compares the 4 KiB-aligned payload with explicit zero padding up to one XFS stripe unit. The writer issues a buffered write and `fdatasync` for each file. Allocation is the sum of post-close `st_blocks × 512` over the surviving files.

After the initial fill, each of five churn rounds sorts the owned file list by size, writes an exact-name and inode manifest for every second file, verifies its identity before unlink, and refills with 100,000 new names of the same distribution. This takes a size histogram before the fill, after the fill, after each unlink and after each refill. Each case then waits for its active-phase duration and samples twice across that no-fixture-write interval to estimate background drift.

Short extents are whole free extents shorter than the host stripe unit. The adjusted estimate subtracts the same-case idle change from the active-phase change, in both extent count and bytes. Adjusted bytes are normalized by final allocated bytes. The policy comparison divides the difference between the two adjusted byte deltas by the stripe-rounded case's final allocated bytes, so it uses the same denominator as stripe padding. Signed values preserve decreases. The idle control follows the active phase and can include delayed effects from the fixture. Shared-volume activity and allocator state can also differ between intervals. Short extents may still satisfy smaller requests. These measurements establish a workload- and fill-level-specific comparison.

The launch command for a checked-out host was:

```sh
/Users/mike/git/efs/.claude/coord-scripts/orcd HOST 'bash -s' < k350-scale-fixture.sh
```

The launcher requires a fresh run directory and a separate exact-name unlink authorization for any new run. It verifies `/data1` is mounted XFS, checks free space and inodes, and runs the fixture in screen. Each host retains `/data1/efs/runs/k350-sol-space-677-scale` and `/home/erbmi1/orcd/scratch/efs/k350-sol-space-677-scale-HOST`. The evidence directory holds source, `measure.log`, `measure.rc`, exact unlink manifests, and full unprivileged `xfs_spaceman -c freesp /data1` histograms by size bucket.

## Findings

Stripe rounding cost more space than the estimated accumulation of short free extents it avoided in all four comparisons. The closest result was node9901 uniform, where the margin was 26,046,464 bytes, or 0.32 percentage points of stripe-rounded storage. All eight matched idle controls showed zero change in short-extent count and bytes.

The churn trajectory differed by host and mix. On node9900 the uniform 4 KiB case grew from 408 MiB above baseline at fill to 840 MiB after five rounds, with nearly all growth occurring by the fourth refill. In the small 4 KiB case each refill reduced short-extent bytes relative to the preceding deletion. On node9901 the two 4 KiB cases ended below their initial full-case short-extent levels after five refills. Both hosts' stripe-rounded results stayed within about 11 MiB of their corresponding baselines across the full and refilled states.

Both scale screens exited 0 and both host releases returned success. Near-full behavior, allocator placement attribution by file, and randomized case order were not run.

### node9900 · 32 KiB stripe

| Case | Initial used | Full bytes written | Cumulative bytes written | Final payload | Final st_blocks × 512 | Padding | Active Δ short extents / bytes | Idle Δ short extents / bytes | Adjusted Δ short extents / bytes | Adjusted bytes / stored |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| uniform-4096 | 12.60% | 6,963,200,000 | 24,371,200,000 | 6,963,200,000 | 6,963,200,000 | 0 (0.00%) | +78,109 / +880,926,720 | +0 / +0 | +78,109 / +880,926,720 | +12.65% |
| uniform-32768 | 12.82% | 9,830,400,000 | 34,406,400,000 | 6,963,200,000 | 9,830,400,000 | 2,867,200,000 (29.17%) | +318 / +135,168 | +0 / +0 | +318 / +135,168 | +0.00% |
| small-4096 | 13.13% | 2,457,600,000 | 8,601,600,000 | 2,457,600,000 | 2,457,600,000 | 0 (0.00%) | +12,851 / +61,267,968 | +0 / +0 | +12,851 / +61,267,968 | +2.49% |
| small-32768 | 13.21% | 6,963,200,000 | 24,371,200,000 | 2,457,600,000 | 6,963,200,000 | 4,505,600,000 (64.71%) | +305 / +1,699,840 | +0 / +0 | +305 / +1,699,840 | +0.02% |

**node9900, did stripe padding cost more than the estimated stranding avoided?** uniform yes (29.17% padding vs +8.96% net short-extent bytes avoided), small yes (64.71% padding vs +0.86% net short-extent bytes avoided). Both comparison shares use the stripe-rounded stored bytes as denominator.

| Case | Full → refill 5 short bytes above baseline (MiB) | Rounds with fewer short bytes after refill than after unlink |
|---|---|---:|
| uniform-4096 | +408.13 → +638.95 → +738.05 → +778.21 → +837.39 → +840.12 | 0/5 |
| uniform-32768 | -0.80 → +1.11 → -2.09 → -0.42 → -2.51 → +0.13 | 2/5 |
| small-4096 | -40.90 → +41.95 → +38.88 → +38.34 → +45.73 → +58.43 | 5/5 |
| small-32768 | +2.97 → +3.36 → +1.21 → +2.14 → +0.78 → +1.62 | 0/5 |

| Case | Point | Free bytes | Short extent count | Bytes in short extents |
|---|---|---:|---:|---:|
| uniform-4096 | before | 2,795,934,490,624 | 4,376,712 | 125,146,415,104 |
| uniform-4096 | full | 2,788,855,287,808 | 4,427,201 | 125,574,369,280 |
| uniform-4096 | round1-deleted | 2,792,339,832,832 | 4,409,555 | 125,571,510,272 |
| uniform-4096 | round1-refilled | 2,788,857,389,056 | 4,443,749 | 125,816,406,016 |
| uniform-4096 | round2-deleted | 2,792,340,647,936 | 4,413,412 | 125,618,118,656 |
| uniform-4096 | round2-refilled | 2,788,854,538,240 | 4,450,568 | 125,920,321,536 |
| uniform-4096 | round3-deleted | 2,792,338,821,120 | 4,417,485 | 125,685,547,008 |
| uniform-4096 | round3-refilled | 2,788,856,303,616 | 4,451,844 | 125,962,428,416 |
| uniform-4096 | round4-deleted | 2,792,340,504,576 | 4,414,863 | 125,654,310,912 |
| uniform-4096 | round4-refilled | 2,788,854,308,864 | 4,454,370 | 126,024,478,720 |
| uniform-4096 | round5-deleted | 2,792,339,832,832 | 4,415,099 | 125,663,186,944 |
| uniform-4096 | round5-refilled | 2,788,857,339,904 | 4,454,821 | 126,027,341,824 |
| uniform-4096 | control-start | 2,788,857,339,904 | 4,454,821 | 126,027,341,824 |
| uniform-4096 | control-end | 2,788,857,339,904 | 4,454,821 | 126,027,341,824 |
| uniform-32768 | before | 2,788,857,339,904 | 4,454,821 | 126,027,341,824 |
| uniform-32768 | full | 2,778,911,518,720 | 4,454,848 | 126,026,498,048 |
| uniform-32768 | round1-deleted | 2,783,830,020,096 | 4,454,874 | 126,025,924,608 |
| uniform-32768 | round1-refilled | 2,778,914,045,952 | 4,455,002 | 126,028,500,992 |
| uniform-32768 | round2-deleted | 2,783,830,839,296 | 4,454,825 | 126,025,629,696 |
| uniform-32768 | round2-refilled | 2,778,911,326,208 | 4,454,805 | 126,025,146,368 |
| uniform-32768 | round3-deleted | 2,783,829,147,648 | 4,454,827 | 126,023,880,704 |
| uniform-32768 | round3-refilled | 2,778,913,193,984 | 4,454,961 | 126,026,899,456 |
| uniform-32768 | round4-deleted | 2,783,830,671,360 | 4,455,013 | 126,026,035,200 |
| uniform-32768 | round4-refilled | 2,778,911,240,192 | 4,454,781 | 126,024,712,192 |
| uniform-32768 | round5-deleted | 2,783,830,077,440 | 4,455,037 | 126,025,117,696 |
| uniform-32768 | round5-refilled | 2,778,914,275,328 | 4,455,139 | 126,027,476,992 |
| uniform-32768 | control-start | 2,778,914,275,328 | 4,455,139 | 126,027,476,992 |
| uniform-32768 | control-end | 2,778,914,275,328 | 4,455,139 | 126,027,476,992 |
| small-4096 | before | 2,778,914,275,328 | 4,455,139 | 126,027,476,992 |
| small-4096 | full | 2,776,341,278,720 | 4,453,727 | 125,984,591,872 |
| small-4096 | round1-deleted | 2,777,570,725,888 | 4,533,272 | 126,541,324,288 |
| small-4096 | round1-refilled | 2,776,342,327,296 | 4,473,320 | 126,071,459,840 |
| small-4096 | round2-deleted | 2,777,572,302,848 | 4,500,565 | 126,500,798,464 |
| small-4096 | round2-refilled | 2,776,340,697,088 | 4,463,539 | 126,068,240,384 |
| small-4096 | round3-deleted | 2,777,570,705,408 | 4,498,760 | 126,492,835,840 |
| small-4096 | round3-refilled | 2,776,341,962,752 | 4,462,569 | 126,067,683,328 |
| small-4096 | round4-deleted | 2,777,571,848,192 | 4,500,083 | 126,473,531,392 |
| small-4096 | round4-refilled | 2,776,340,758,528 | 4,464,906 | 126,075,424,768 |
| small-4096 | round5-deleted | 2,777,570,402,304 | 4,501,888 | 126,472,814,592 |
| small-4096 | round5-refilled | 2,776,341,667,840 | 4,467,990 | 126,088,744,960 |
| small-4096 | control-start | 2,776,341,667,840 | 4,467,990 | 126,088,744,960 |
| small-4096 | control-end | 2,776,341,667,840 | 4,467,990 | 126,088,744,960 |
| small-32768 | before | 2,776,341,667,840 | 4,467,990 | 126,088,744,960 |
| small-32768 | full | 2,769,263,038,464 | 4,468,133 | 126,091,862,016 |
| small-32768 | round1-deleted | 2,772,745,236,480 | 4,468,127 | 126,087,790,592 |
| small-32768 | round1-refilled | 2,769,264,508,928 | 4,468,452 | 126,092,263,424 |
| small-32768 | round2-deleted | 2,772,747,051,008 | 4,468,181 | 126,089,011,200 |
| small-32768 | round2-refilled | 2,769,262,673,920 | 4,468,142 | 126,090,010,624 |
| small-32768 | round3-deleted | 2,772,745,261,056 | 4,468,019 | 126,086,893,568 |
| small-32768 | round3-refilled | 2,769,263,890,432 | 4,468,343 | 126,090,985,472 |
| small-32768 | round4-deleted | 2,772,746,502,144 | 4,468,066 | 126,087,958,528 |
| small-32768 | round4-refilled | 2,769,262,755,840 | 4,468,141 | 126,089,564,160 |
| small-32768 | round5-deleted | 2,772,745,080,832 | 4,467,999 | 126,086,139,904 |
| small-32768 | round5-refilled | 2,769,263,710,208 | 4,468,295 | 126,090,444,800 |
| small-32768 | control-start | 2,769,263,710,208 | 4,468,295 | 126,090,444,800 |
| small-32768 | control-end | 2,769,263,710,208 | 4,468,295 | 126,090,444,800 |

### node9901 · 16 KiB stripe

| Case | Initial used | Full bytes written | Cumulative bytes written | Final payload | Final st_blocks × 512 | Padding | Active Δ short extents / bytes | Idle Δ short extents / bytes | Adjusted Δ short extents / bytes | Adjusted bytes / stored |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| uniform-4096 | 18.63% | 6,963,200,000 | 24,371,200,000 | 6,963,200,000 | 6,963,200,000 | 0 (0.00%) | +143,381 / +1,201,127,424 | +0 / +0 | +143,381 / +1,201,127,424 | +17.25% |
| uniform-16384 | 18.85% | 8,192,000,000 | 28,672,000,000 | 6,963,200,000 | 8,192,000,000 | 1,228,800,000 (15.00%) | -41 / -1,626,112 | +0 / +0 | -41 / -1,626,112 | -0.02% |
| small-4096 | 19.11% | 2,457,600,000 | 8,601,600,000 | 2,457,600,000 | 2,457,600,000 | 0 (0.00%) | +111,915 / +1,225,011,200 | +0 / +0 | +111,915 / +1,225,011,200 | +49.85% |
| small-16384 | 19.19% | 4,096,000,000 | 14,336,000,000 | 2,457,600,000 | 4,096,000,000 | 1,638,400,000 (40.00%) | -789 / -9,707,520 | +0 / +0 | -789 / -9,707,520 | -0.24% |

**node9901, did stripe padding cost more than the estimated stranding avoided?** uniform yes (15.00% padding vs +14.68% net short-extent bytes avoided), small yes (40.00% padding vs +30.14% net short-extent bytes avoided). Both comparison shares use the stripe-rounded stored bytes as denominator.

| Case | Full → refill 5 short bytes above baseline (MiB) | Rounds with fewer short bytes after refill than after unlink |
|---|---|---:|
| uniform-4096 | +1169.05 → +1144.42 → +1144.09 → +1143.80 → +1142.62 → +1145.48 | 0/5 |
| uniform-16384 | -3.30 → -2.42 → -3.14 → -2.64 → -3.36 → -1.55 | 4/5 |
| small-4096 | +1559.23 → +1538.41 → +1147.97 → +1164.12 → +1167.08 → +1168.26 | 0/5 |
| small-16384 | -8.47 → -8.12 → -10.00 → -8.90 → -10.29 → -9.26 | 3/5 |

| Case | Point | Free bytes | Short extent count | Bytes in short extents |
|---|---|---:|---:|---:|
| uniform-4096 | before | 2,602,668,503,040 | 4,723,627 | 57,707,335,680 |
| uniform-4096 | full | 2,595,596,034,048 | 4,872,947 | 58,933,170,176 |
| uniform-4096 | round1-deleted | 2,599,081,533,440 | 4,792,014 | 58,294,198,272 |
| uniform-4096 | round1-refilled | 2,595,597,828,096 | 4,866,663 | 58,907,344,896 |
| uniform-4096 | round2-deleted | 2,599,082,475,520 | 4,791,988 | 58,294,108,160 |
| uniform-4096 | round2-refilled | 2,595,595,198,464 | 4,866,678 | 58,907,004,928 |
| uniform-4096 | round3-deleted | 2,599,080,669,184 | 4,791,993 | 58,294,185,984 |
| uniform-4096 | round3-refilled | 2,595,596,988,416 | 4,866,624 | 58,906,697,728 |
| uniform-4096 | round4-deleted | 2,599,082,143,744 | 4,792,076 | 58,294,206,464 |
| uniform-4096 | round4-refilled | 2,595,595,063,296 | 4,866,515 | 58,905,464,832 |
| uniform-4096 | round5-deleted | 2,599,081,603,072 | 4,792,363 | 58,295,885,824 |
| uniform-4096 | round5-refilled | 2,595,598,188,544 | 4,867,008 | 58,908,463,104 |
| uniform-4096 | control-start | 2,595,598,188,544 | 4,867,008 | 58,908,463,104 |
| uniform-4096 | control-end | 2,595,598,188,544 | 4,867,008 | 58,908,463,104 |
| uniform-16384 | before | 2,595,598,188,544 | 4,867,008 | 58,908,463,104 |
| uniform-16384 | full | 2,587,299,893,248 | 4,866,729 | 58,904,997,888 |
| uniform-16384 | round1-deleted | 2,591,399,129,088 | 4,866,772 | 58,905,673,728 |
| uniform-16384 | round1-refilled | 2,587,302,252,544 | 4,866,790 | 58,905,923,584 |
| uniform-16384 | round2-deleted | 2,591,400,001,536 | 4,866,800 | 58,906,071,040 |
| uniform-16384 | round2-refilled | 2,587,299,495,936 | 4,866,710 | 58,905,165,824 |
| uniform-16384 | round3-deleted | 2,591,398,252,544 | 4,866,831 | 58,906,132,480 |
| uniform-16384 | round3-refilled | 2,587,301,355,520 | 4,866,783 | 58,905,698,304 |
| uniform-16384 | round4-deleted | 2,591,399,776,256 | 4,866,975 | 58,906,607,616 |
| uniform-16384 | round4-refilled | 2,587,299,401,728 | 4,866,688 | 58,904,940,544 |
| uniform-16384 | round5-deleted | 2,591,399,190,528 | 4,867,022 | 58,907,123,712 |
| uniform-16384 | round5-refilled | 2,587,302,436,864 | 4,866,967 | 58,906,836,992 |
| uniform-16384 | control-start | 2,587,302,436,864 | 4,866,967 | 58,906,836,992 |
| uniform-16384 | control-end | 2,587,302,436,864 | 4,866,967 | 58,906,836,992 |
| small-4096 | before | 2,587,302,436,864 | 4,866,967 | 58,906,836,992 |
| small-4096 | full | 2,584,737,763,328 | 5,016,283 | 60,541,812,736 |
| small-4096 | round1-deleted | 2,585,969,623,040 | 4,939,738 | 59,702,476,800 |
| small-4096 | round1-refilled | 2,584,738,791,424 | 5,014,451 | 60,519,981,056 |
| small-4096 | round2-deleted | 2,585,970,511,872 | 4,902,450 | 59,295,686,656 |
| small-4096 | round2-refilled | 2,584,736,808,960 | 4,976,791 | 60,110,573,568 |
| small-4096 | round3-deleted | 2,585,968,848,896 | 4,903,762 | 59,309,899,776 |
| small-4096 | round3-refilled | 2,584,737,996,800 | 4,978,477 | 60,127,506,432 |
| small-4096 | round4-deleted | 2,585,970,024,448 | 4,904,186 | 59,314,696,192 |
| small-4096 | round4-refilled | 2,584,736,772,096 | 4,978,665 | 60,130,607,104 |
| small-4096 | round5-deleted | 2,585,968,574,464 | 4,904,173 | 59,314,122,752 |
| small-4096 | round5-refilled | 2,584,737,734,656 | 4,978,882 | 60,131,848,192 |
| small-4096 | control-start | 2,584,737,734,656 | 4,978,882 | 60,131,848,192 |
| small-4096 | control-end | 2,584,737,734,656 | 4,978,882 | 60,131,848,192 |
| small-16384 | before | 2,584,737,734,656 | 4,978,882 | 60,131,848,192 |
| small-16384 | full | 2,580,534,525,952 | 4,978,151 | 60,122,963,968 |
| small-16384 | round1-deleted | 2,582,584,631,296 | 4,978,394 | 60,123,508,736 |
| small-16384 | round1-refilled | 2,580,535,836,672 | 4,978,381 | 60,123,336,704 |
| small-16384 | round2-deleted | 2,582,584,868,864 | 4,978,325 | 60,123,299,840 |
| small-16384 | round2-refilled | 2,580,533,174,272 | 4,977,948 | 60,121,358,336 |
| small-16384 | round3-deleted | 2,582,583,189,504 | 4,978,131 | 60,121,964,544 |
| small-16384 | round3-refilled | 2,580,534,329,344 | 4,978,181 | 60,122,513,408 |
| small-16384 | round4-deleted | 2,582,584,397,824 | 4,978,226 | 60,123,107,328 |
| small-16384 | round4-refilled | 2,580,533,182,464 | 4,977,915 | 60,121,055,232 |
| small-16384 | round5-deleted | 2,582,582,956,032 | 4,978,054 | 60,121,640,960 |
| small-16384 | round5-refilled | 2,580,534,128,640 | 4,978,093 | 60,122,140,672 |
| small-16384 | control-start | 2,580,534,128,640 | 4,978,093 | 60,122,140,672 |
| small-16384 | control-end | 2,580,534,128,640 | 4,978,093 | 60,122,140,672 |

## Pilot

Fable queue #59, D166 item 9. Tracker thread #677. No EFS code was changed.

The standalone fixture writes one fragment per file. Each case has 256 exclusive files. The uniform mix writes 16 of each size from 4 to 64 KiB in 4 KiB steps. Each small-file cycle has eight 4 KiB, four 8 KiB, two 16 KiB, one 32 KiB and one 64 KiB fragment. Sixteen cycles are run per case. Alternating cycles rotate the order so the exact-name removal of every second file preserves the distribution. The writer uses buffered writes followed by `fdatasync` and obtains `st_blocks × 512` after closing each file. The per-case `*.unlink.json` manifest records the authorized files and their identities. Each case retains 128 files.

The two rounding policies write either the original payload length or that length rounded up to the stripe unit with zero padding. The file padding fraction is (allocated bytes minus payload bytes) divided by allocated bytes. The short-extent calculation uses whole extents smaller than one stripe. These extents can still serve smaller requests. Filesystem-wide histogram changes include background activity and asynchronous free-space accounting. They do not identify extents by file or establish the total space unusable for a given allocation policy. Immediate free-space snapshots can differ from the amount ultimately reclaimed. This fixture did not stress a near-full volume.

Reproduce after checkout via `/Users/mike/git/efs/.claude/coord-scripts/orcd HOST 'bash -s' < k350-fixture.sh`. The launcher requires a fresh run name and contains the authorized alternating unlink for this run. It starts a host screen and records `measure.log`, `measure.rc`, and the raw before/full/deleted `xfs_spaceman -c freesp /data1` size histograms in `/home/erbmi1/orcd/scratch/efs/k350-sol-space-677-final-HOST`. Fixture files remain at `/data1/efs/runs/k350-sol-space-677-final`.

### node9901 · 16 KiB stripe

Initial filesystem use was 18.63%. Free bytes at start were 2,602,682,445,824. The screen exit code was 0.

| Mix and rounding | Bytes written | Allocated bytes | Padding bytes / allocated | Survivor allocated bytes | Survivor padding / allocated |
|---|---:|---:|---:|---:|---:|
| uniform-4096 | 8,912,896 | 8,912,896 | 0 / 0.00% | 4,456,448 | 0 / 0.00% |
| uniform-16384 | 10,485,760 | 10,485,760 | 1,572,864 / 15.00% | 5,242,880 | 786,432 / 15.00% |
| small-4096 | 3,145,728 | 3,145,728 | 0 / 0.00% | 1,572,864 | 0 / 0.00% |
| small-16384 | 5,242,880 | 5,242,880 | 2,097,152 / 40.00% | 2,621,440 | 1,048,576 / 40.00% |

The short-extent column counts whole free extents smaller than 16 KiB.

| Case | Point | Filesystem free bytes | Short extents | Bytes in short extents |
|---|---|---:|---:|---:|
| uniform-4096 | before | 2,602,682,445,824 | 4,723,434 | 57,705,500,672 |
| uniform-4096 | full | 2,602,673,520,640 | 4,723,627 | 57,707,085,824 |
| uniform-4096 | deleted | 2,602,675,195,904 | 4,723,531 | 57,706,291,200 |
| uniform-16384 | before | 2,602,677,977,088 | 4,723,531 | 57,706,291,200 |
| uniform-16384 | full | 2,602,667,479,040 | 4,723,534 | 57,706,328,064 |
| uniform-16384 | deleted | 2,602,671,607,808 | 4,723,533 | 57,706,315,776 |
| small-4096 | before | 2,602,672,721,920 | 4,723,533 | 57,706,315,776 |
| small-4096 | full | 2,602,669,563,904 | 4,723,718 | 57,708,314,624 |
| small-4096 | deleted | 2,602,670,190,592 | 4,723,626 | 57,707,323,392 |
| small-16384 | before | 2,602,671,136,768 | 4,723,626 | 57,707,323,392 |
| small-16384 | full | 2,602,665,881,600 | 4,723,628 | 57,707,343,872 |
| small-16384 | deleted | 2,602,667,012,096 | 4,723,627 | 57,707,335,680 |

On node9901, 4 KiB rounding allocated exactly the payload size in both mixes. Explicit 16 KiB padding consumed an additional 1.50 MiB for the uniform mix and 2.00 MiB for the small-file mix. From the full to the post-unlink snapshot, bytes in extents under 16 KiB fell by 794,624 and 991,232 for the two 4 KiB cases, and by 12,288 and 8,192 for the two stripe-rounded cases. Those signed filesystem-wide changes are −8.92%, −31.51%, −0.12%, and −0.16% of the corresponding full-case stored bytes. They cannot be assigned to the fixture alone.

Earlier node9901 attempts are retained at `/data1/efs/runs/k350-sol-space-677` and `/data1/efs/runs/k350-sol-space-677-measured`. Their evidence is under `/home/erbmi1/orcd/scratch/efs/k350-sol-space-677-node9901` and `/home/erbmi1/orcd/scratch/efs/k350-sol-space-677-measured-node9901`. The pilot sampled open descriptors and included transient allocation. The first corrected run stopped at an unsupported Python pathlib argument before any unlink. The table uses the final run only.
