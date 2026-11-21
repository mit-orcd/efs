# Many-file close attribution — 2026-11-21

Verdict: OPEN. Fresh diagnostic identity `mac-continuous-diagnostic-many-close-20261120-01` uses normal product `a6071ad352df9402a3f64c509349d0e4f122b147` and controller `429f49a30`; only efs1/client-b enables EFS_RPC_PROF. Results are attribution-only, not normal acceptance.

Full coverage: 215 PASS, 6 FAIL, 2 SKIP / 223. Failures: readdir listing, deep nesting, many files, crazy directory names, concurrent creates, and monotonic mtime. The private original 300-file/75-second many case completed with 0 PASS, 1 FAIL / 1 (75-second timeout); outer 90-second timeout did not fire, suite exit 1. This independently repeats the case failure in the profiled fixture; it is not an exact-seed workload retry.

Native markers observed 250 successful opens totaling 34.713882129 s, 250 writes totaling 0.001394511 s, and 250 context exits totaling 36.163061722 s. Created-250 occurred at 70.910 s; no listing/unlink marker was observed. Nonblocking markers can be lost.

Window 123833701–123904610 monotonic milliseconds contains 165 completed CLOSE-PROF samples at least 100 ms: zero errors/invalid lines, total 30.191 s, PUT 17.303 s, REPORT 12.888 s, buffer and append-lock waits zero. Max close 362 ms, PUT 259 ms, REPORT 196 ms. Eleven samples were outside the window. These are selected shared-client samples, not a complete or case-exclusive close denominator. They support prioritizing PUT/REPORT and open costs without proving a product cause or fix.

Compact source receipts are `close-window.json`, `native-prepared.json`, and `native-closure.json` in `/Users/mike/Documents/Codex/efs-soak-continuous-diagnostic-many-close-20261120-01`. The private service is inactive with MainPID 0; process absence was verified before removing observer copies and private logs. The main guarded deleting/reusing fixture continues. Existing dedicated many-file fix chat received the evidence; no duplicate chat or campaign was created.

## Reproduction and environment

Use the three existing Linux VMs (efs1–3), TCP, two metadata groups, four FUSE mounts, and eight deleting/reusing background workers (four each on efs1/2, 100 reusable slots per host). Limits remain 512 MiB per node, 250 MiB per client/workload/diagnostic, 2 GiB per member; guards remain Mac free 100 GiB, guest data free 5 GiB, OS free 1 GiB, MemAvailable 200 MiB, store 6 GiB, and a 90-second write lease. No concurrent build ran in the diagnostic window.

Prepare a **fresh** diagnostic identity using the committed `scripts/soak/prepare_continuous.py LOCAL IDENTITY BUILDDIR --diagnostic many-close`, then `scripts/soak/start_continuous.py LOCAL`, following their manifest and ownership checks. Product binaries must match the source above. Wait for full coverage to finish before launching the private probe. Follow the staging, one-shot unit, hash verification, original deadline and cleanup instructions in [the native probe reproduction](many-files-timeout-20261120.md). Stage `scripts/soak/many_close_profile.py` in the same private observer directory. Do not modify or restart an existing campaign to enable profiling.

After the native receipt exists, derive an inward-rounded integer millisecond window: ceil(first create-write-close marker / 1,000,000), floor(last created marker / 1,000,000). On the profiled host, aggregate its existing bounded log ring before pruning:

```sh
python3 many-observer/many_close_profile.py --start-ms 123833701 --end-ms 123904610 client-b.previous.log client-b.log
```

Use the new run's marker values and only log-ring members that exist; the values above reproduce this receipt's selection, not a future run's clock. Preserve compact aggregate JSON, not raw logs. Verify the private unit inactive/MainPID zero and no observer processes before pruning private files. Main fixture closure later uses `scripts/soak/closure_gate.py LOCAL`, `scripts/soak/close_continuous.py LOCAL`, then `--prune` only after verified CLOSED. The normal-run comparison is [qualification06](qualification06-final-20261120.md); these profiling observations do not establish a normal performance improvement.


## Final closure and next revision

Diagnostic fixture CLOSED and PRUNED after monitor shutdown and lease revocation,
normal client unmount and owned-service exit verification. Final workload:
3,117/3,117 transactions PASS and cleaned (efs1 1,554; efs2 1,563), zero workload
failures; full coverage remains 215 PASS, 6 FAIL, 2 SKIP /223. The independent
private many-file probe remains 0/1 PASS at75s. Compact local lifecycle receipts
are preserved; owned raw fixture stores/binaries/logs were removed. These are
profiled results, kept separate from normal qualification06 and future07.

Next normal product candidate `b5462cf0350a4ef7bf007bba28a23620631e3d3a`
completed its normal Linux build and six targeted Linux regressions (1.175s,
49.1MiB peak, no swap). Canonical graph13/13 and six parent behavior harnesses
also PASS. `mac-continuous-qual-live-20261121-07` is prepared with normal binaries
and unchanged guards. Initial read-only preflight encountered port19433 TCP
TIME_WAIT after closure, with no listener; no run/startup receipt was published.
Wait for the original port to become available; do not bypass the bind check.
The candidate removes a redundant FileID lookup; elapsed-time acceptance remains
OPEN pending a complete normal workload/coverage window.

Preflight subsequently passed without bypass. Normal run07 startup receipt is RUNNING on b5462cf03, all ten owned services launched, profiling absent from manifest. Monitor owner receipt is retained locally; analysis begins at elapsed5min. No live acceptance result yet.
