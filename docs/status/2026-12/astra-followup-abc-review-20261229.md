# Astra's follow-up measurements A, B, C on 1.0.1: review (fable, Dec 29, 2026)

Astra measured three questions on the released 1.0.1 binaries (`156e831bb7bd`, verified by checksum on both hosts):
three members on fcstor012, one mount at a time on fstor007, TCP, both hosts shared, one run each, every figure with
`strace` attached where the report says so. No product change. Its reports are kept as written in
[review-20261217/out/astra-next-20261229/](../../../review-20261217/out/astra-next-20261229/next-20261229-summary.md):
summary, A (with its CSV of 200 batches), B, C, the paths it left and the table of its own clean-up.

## What the measurements show

| Task | Row | Finding | Review |
|---|---|---|---|
| A | [K633](../k/K633.md) | One writer creating empty files in one directory: 153.2 files/s up to 65,000 entries, 89.1 files/s after 66,000, to 200,000; 85.2 after 15 minutes idle, 90.3 after a new mount. On the leader `pwrite64` per create goes from 16.0 to 35.5 and `fdatasync` from 12.5 to 18.5 between 60,000 and 70,000 entries; the mount sends the same 8.99 requests per create at both sizes | **the cause is located**: the step is the directory split. `EFS_DIR_SPREAD_MIN` is 65,536 (`include/efs/common.h:41`); entry 65,537 turns the directory from LOCAL to SPLITTING (`src/meta/meta_apply/create.c`, `src/meta/dir_layout.c`), both read by me at the tag. The spread exists to remove a hot spot for many writers; for one writer it makes every create 42 % slower for good. Not yet known: whether the directory ever reaches HASHED, and which of the two states costs the extra writes |
| A4 | K633 | 200,000 against 60,000 entries: `unlink()` 181 against 595 per second; first name of a listing after 0.61 s against 0.11 s; `stat()` 3,870 against 4,375 per second | unlink three times slower in the large directory is new. The listing delay is K602, repaired in 1.0.2; this was 1.0.1 |
| B1 | [K275](../k/K275.md) | A `rename()` on a fresh mount sends ten requests: six LOOKUP, three GETATTR, one RENAME_AT. The rename request waits 4.2 ms; the nine others 0.16 to 0.18 ms each, about 1.5 of 6.5 ms | the nine requests around the rename are a quarter of the call. Which of them FUSE asks for and which the mount adds is not split yet |
| B2, B3 | [K627](../k/K627.md) | Every 4 KiB `O_APPEND` `write()` sends one INODE_APPEND and waits 11.0 ms for it (67.6 % of the time in the writes). During 200 appends the leader makes 12.9 `pwrite64` and 12.8 `fdatasync` calls per append, 8.4 ms in `fdatasync` per append summed over threads | **the cost is located on the member**: one append is about thirteen synchronous writes on the leader. Which files they go to (group 0's log, group 2's log, the store's own log) is the next question; it is the same shape as the create (12.5 per create) |
| B4 | K627 | 200 `pwrite()` at growing offsets: 0.12 ms each, 198 of 200 start no request | the control: the cost is the append's reservation, not the write |
| C1 | [K596](../k/K596.md) | 1 GiB written: 117,690 completed futex waits (64 KiB calls) and 71,899 (1 MiB calls), 917 s and 431 s summed over 100 threads, against 11.6 s and 6.1 s of wall time | a count, not a cost: sleeping threads add up. Exact off-CPU time is NOTRUN (strace cannot show it). No ruling from it |
| C2 | [K391](../k/K391.md) | After a restart with four stores, a member checks every new fragment name on stores 01, 04, 05, 06 in turn before it writes it: 8,192 `access()` calls for 2,048 fragments, all ENOENT | **K391's suspected cause is confirmed by trace**: one failed lookup per store for each new fragment, so the cost grows with the number of stores (Mike's rule: more stores never slower). The time these calls take was not measured |

## NOTRUN and limits, as Astra states them

- A1: the five batches with 500 traced creates are excluded from the rates.
- B2: two waits in write 145 had no complete reply in the trace. B3: two of 2,560 `fdatasync` calls had no return at
  detach; the median covers 2,558.
- C1: off-CPU time and the number of waits that slept: NOTRUN.
- All timings include the tracer. Hosts were shared. One run each. 1.0.1, not 1.0.2.

## Clean-up Astra did

The 42 directories of its earlier runs named in its work text are removed (table in `cleanup-20261229.md`, all 42
"removed"). The new run directories are kept and listed in `next-20261229-paths.md`. Not looked at on the hosts by me.

## Not kept in git

The archive of scripts and raw traces (`next-20261229-scripts.zip`, 339 KB) and the HTML page stay in Astra's own
folder; the reports name each script and the commands.
