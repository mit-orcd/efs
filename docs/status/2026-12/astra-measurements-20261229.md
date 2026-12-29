# Astra's measurements of Dec 29: what each one found, by K row

Written by fable on Dec 29 from Astra's eight reports. The reports, the batch table and the scripts of each run are kept
in `review-20261217/out/astra-20261229/` (reports in `reports/`, one folder per run beside it). All runs: release 1.0.1,
`156e831bb7bd`, three members on fcstor012, the mount on fstor007, TCP, libfuse 3.18.3, Astra's own clusters on ports
24230 to 24342, as the normal login user. Shared hosts, one run each: counts hold, times are indicative, and no figure
here is a performance figure in the sense of the rule "physical host, held alone".

What fable checked, on the Mac, with no host run: the archive's 273 checksums; the create table's sums and rates from
`create-batches.csv`; the shares in the append and store-check reports from their own figures; the threshold in the
source. The traces and profiles themselves were not read by fable; they were on the hosts.

## By row

| Row | Report | What was measured | What it says for the row |
|---|---|---|---|
| K633 | `03-create.md`, `create-batches.csv` | 100,000 empty files, one writer, `open(O_WRONLY\|O_CREAT\|O_EXCL)` and `close()`, timed per 1,000. One directory: 161.07 files/s up to 65,000 entries, 115.50 in the batch 65,001 to 66,000, then 80.63 for the last 34,000 (74.87 to 86.39 per batch, never back). Ten directories of 10,000: 158.51, 168.36 and 158.31 over the same three spans. 833.96 s against 630.87 s, 24.4 % less | The fall is located: one step, in the batch that holds entry 65,537, and it stays. See "The step at 65,536 entries" |
| K627 | `01-append.md` | 2,000 `write()` calls of 4 KiB with `O_APPEND`, the mount traced; the first 200 calls timed send by send. The mount thread that answers the kernel sends one request in 193 of 200 calls and waits for its answer 11.161 ms (median; longest 12.812 ms): 1.572 s of the 2.432 s inside those calls, 64.6 %. Mean per call 15.24 ms traced | Most of an append's time is one wait for one answer from a member. Which request, and what the member does in those 11 ms, is NOTRUN (the trace has no request names) |
| K627 | `K627-control.md` | The same 2,000 calls as `pwrite()` at a growing offset: 0.063 ms per call against 14.134 ms, 0.04 send calls per call against 3.98, before `fsync()` | Already on the row (Dec 28). Kept here for the file |
| K275, C7 | `02-rename.md` | 100 `rename()` calls in one directory, on a fresh mount and after one listing: 10.00 `sendmsg()` calls per `rename()` in both; no call failed | The count holds and a listing does not change it. Which ten requests they are is NOTRUN: the mount's counters do not name `RENAME_AT` |
| K596 | `04-mount-cpu.md` | Mount CPU for writing 1 GiB, three pairs, untraced: 4.84 / 4.48 / 4.33 s with 64 KiB calls (user 2.68 / 2.50 / 2.58), 6.20 / 5.90 / 5.82 s with 1 MiB calls (system 3.99 / 3.49 / 3.46 against 2.16 / 1.98 / 1.75). A CPU profile of one 64 KiB run: 5 of 2,243 samples were spinning on a mutex (3 under `dcache_reclaim_main`, 1 each under `efs_line_busy` and `wait_cond`) | 1 MiB calls cost about 1.4 s more system CPU per GiB than 64 KiB calls. Spinning on locks is 0.2 % of user CPU, so it is not where the CPU goes. Time asleep on a lock is NOTRUN: the profile samples running threads only |
| K391 | `05-store-checks.md` | One member traced after a restart while 1 GiB is written (8,192 new fragments on it): with four store directories 32,768 `access()` calls, all failing, 0.568 s in all (69 µs per fragment), 0.07 % of the member's time in system calls; with one directory none | The four checks per fragment are confirmed and they are cheap. They do not explain a slower write after a restart; the row's cost must be elsewhere |
| K625 | `K625-restart.md` | Members full; `write()` of 4,096 returns 4,096, `close()` returns `ENOSPC`. The writing mount reads the bytes; a second mount, and a third mounted after all members restarted, read 4,096 zeros at the new size, until room is freed; then all three read the bytes | Already on the row (Dec 28) |
| K622 | `R3-snapshot.md` | A member takes a full copy of 1,103,365,728 bytes: the last piece, 263,784 bytes, arrived 96 times (25,059,480 repeated bytes). Exact rates NOTRUN: the member's log lost lines | Already on the row (Dec 28) |

## The step at 65,536 entries

By source at `156e831bb7bd`, not by a run: `EFS_DIR_SPREAD_MIN` is `1u << 16` (`include/efs/common.h:41`), and
`efs_meta_dir_note_entry()` (`src/meta/dir_layout.c`) changes a directory's layout from local to splitting when its
entry count passes that value. The measured step is in the batch that contains entry 65,537.

Shown: the place of the step, that the rate after it is half and does not come back within 34,000 more creates, and that
ten directories of 10,000 show no step. Not shown: that the layout change is the cause, whether the lower rate is the
moving of entries (which would end) or the cost of every create in a spread directory (which would not), and what
`stat()`, `unlink()` and a listing cost on the far side of the step. Those are the next measurements.

For the goal (create rates against NFS) this matters in one way already: a directory above 65,536 entries creates at
about half the rate of a smaller one, in 1.0.1.

## NOTRUN, as the reports state it

- K627: the name of the request behind the 11 ms wait; 12 of the 200 calls' later sends could not be attributed.
- K275: the kinds and order of the ten requests of a `rename()`.
- K596: time asleep on locks; the ranking of the three functions rests on five samples.
- K622: pieces per second and repeats per GiB.
- K391: why the 32,768 calls fail (no path or error code in the summary).

## What stays where

Kept in git: this page, the eight reports, the batch table, and each run's scripts, launch files and check output
(`review-20261217/out/astra-20261229/`). Not kept: the traces, the profile, member and mount logs, and the stores; they
are raw data, and the reports name their paths on fcstor012, fstor007 and the shared scratch. The 60 tracker receipts
are in the tracker.
