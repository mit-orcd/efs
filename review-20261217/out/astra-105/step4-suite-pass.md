# Step 4 · the second and third POSIX passes

**Top ten by test duration change — NOTRUN.** None of the 21 retained result sets records individual test durations. There are zero test names with a comparable pass 1 and pass 2 elapsed time. The table gives the available paired measurement, in seconds, for each mount. This was one three-pass RDMA sequence on mlx5_2 with members fcstor007, fcstor008 and fcstor009 and all mounts on fcstor004. These are the final TSV summary times. The outer runner includes additional setup and reporting time.

| Mount | Pass 1 | Pass 2 | Change 2 − 1 | Pass 3 | Change 3 − 2 |
| --- | ---: | ---: | ---: | ---: | ---: |
| m0 | 27.6 | 57.4 | +29.8 | 56.7 | −0.7 |
| m1 | 29.1 | 57.0 | +27.9 | 56.2 | −0.8 |
| m2 | 28.9 | 57.1 | +28.2 | 56.1 | −1.0 |
| m3 | 28.5 | 57.0 | +28.5 | 55.9 | −1.1 |
| m4 | 28.9 | 57.1 | +28.2 | 56.7 | −0.4 |
| m5 | 29.0 | 57.2 | +28.2 | 55.6 | −1.6 |
| m6 | 29.1 | 57.2 | +28.1 | 56.4 | −0.8 |

Each pass ran seven suites concurrently on fcstor004. Each suite finished with 223 PASS, one mmap SKIP, no failures and 224 results. Each used eight jobs for 217 parallel cases followed by seven serial cases. The [original query counts](step0.md) were 161, 322 and 315. That is 23, 46 and 45 complete sweeps of seven mounts, respectively. Each sweep queried `python3 "$M/m$i/.efs/stats" --json` on each mount, with a one-second pause between sweeps until the suites finished. A longer pass permitted more sweeps. The total is not a measure of query frequency.

**Cause undecided.** The files do not separate prior directory state from status-query overhead, because the pass number, elapsed time and query count moved together.

**Single deciding run, proposed only.** Repeat the original three-pass sequence once on a fresh equivalent cluster and seven mounts with the status sampler disabled throughout, preserving the same pass-specific paths, case schedule, directory retention and jobs. Record monotonic spawn and completion times per case and mount, plus the initial directory entry counts. A repeated jump without queries would rule out their necessity and point to accumulated state. If it disappeared, the sampler would be implicated. Other changes over time would still need to be distinguished from directory contents. No new run was made.

## What survived

In `tests/posix/posix_suite.py` at the stock tag, `flush_tsv` (5385–5413) writes test, result and detail, a single cumulative `dur`, and a final completion marker. Each snapshot replaces the previous one with `os.replace`. `record` (5417–5437) prints verdicts without timestamps. `spawn_test` (5487–5506) has an optional receipt for just `mtime_monotonic_many_writes`. There were no such receipts. Test-specific detail fields do not give the case elapsed time. Neither mount logs nor parallel result order provide the missing start and finish pairs. Dividing the extra wall time among tests would manufacture a ranking.

## Repeat the inspection

Use an `inspect` hold for fcstor004, ORCD and a fresh screen name. Read the retained files in place. Do not rerun the suite.

```sh
cd /tmp/efs/logs/4cdd730c418f/astra105-step0
for pass in 1 2 3; do
  for m in 0 1 2 3 4 5 6; do
    file="t$pass-$m"
    printf '%s ' "$file"
    grep '^# summary' "$file.tsv"
    grep -E '^test[[:space:]]|^# complete' "$file.tsv"
    awk -F '\t' '$2=="PASS" && length($3)>0 {print $1,$3}' "$file.tsv"
    grep -E 'mtime-case-receipt|spawn_ns|result_ns|^parallel |^POSIX suite:' "$file.out"
  done
done
```

The only measurements used here are from the retained 29 December `4cdd730c418f` run.
