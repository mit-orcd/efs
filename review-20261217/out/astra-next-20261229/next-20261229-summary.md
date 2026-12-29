# EFS performance follow-up · December 29

Release 1.0.1 · `156e831bb7bd` · Existing binaries verified on both shared hosts · Normal login `erbmi1` · Private TCP clusters · No product changes

**[A · Large directories](A-large-directory.md)**  
Creation fell from 153.24 files/s through 65,000 entries to 89.06 after 66,000 and never regained the earlier average through 200,000, after idle (85.17) or after remount (90.29). At 60,000 and 70,000 entries the mount made the same 4,496 sends inside 500 creates, while the separately traced leader’s `pwrite64` calls per create rose from 15.99 to 35.55 and `fdatasync` calls rose from 12.49 to 18.48.

**[B · Rename and append requests](B-request-kinds.md)**  
Every rename included six lookups, three attribute reads and one rename request, with two extra connection and membership requests during rename 77. All 200 appends sent `EFS_MSG_INODE_APPEND` to 24260, with a median reply wait of 11.0155 ms covering 67.64% of total write time across the sample, while 198 of 200 positional writes started no request.

**[C · Waits and store checks](C-followups.md)**  
For 64 KiB and 1 MiB writes respectively, 117,690 and 71,899 completed futex waits spanned 917.36 and 431.06 s summed across 100 threads, while the writers took 11.60 and 6.07 s. All 2,048 fragment names had four consecutive `access` calls in order 01 → 04 → 05 → 06, all returning `ENOENT`.

## NOTRUN and exclusions

- **A1** · Untraced rates for batches ending at 11,000, 61,000, 71,000, 131,000 and 191,000 were excluded as requested because 500 creates in each were traced.
- **B2** · Two `EFS_MSG_RAFT_MKFS` waits at positions 2 and 3 of write 145 had no complete reply in the trace. Both rows identify the subset timed.
- **B3** · Two of 2,560 `fdatasync` calls lacked a return at detachment. The full median and full seconds per write are unavailable. The 2,558 timed calls had a 0.696 ms median and accounted for 8.4061 ms per write across threads.
- **C1** · Exact counts of waits that slept, total off-CPU seconds and longest sleep are unavailable for both sizes. `strace` records elapsed syscall time without scheduler state. Another 94 waits per trace lacked a return and therefore a duration.

[All 200 batches](A-large-directory.csv) · [42 earlier paths removed](cleanup-20261229.md) · [Retained paths](next-20261229-paths.md) · [Scripts and evidence](next-20261229-scripts.zip)
