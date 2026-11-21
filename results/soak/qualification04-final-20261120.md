# Qualification04 closure

Verdict: OPEN/FAIL acceptance. Exact normal source
dfe1dcb3f42b79bb4304d0b0ddc782aed1dbad2f adds retained CREATE authority reuse;
it did not close the original300-file75-second timeout. Final transactions
1600 PASS14 FAIL/1614;efs1 787PASS14FAIL/801 with8exact retries;efs2 813/813PASS.
All1600 successful transactions cleaned. Full coverage214PASS7FAIL2SKIP/223:
base deep15s,manyfiles75s,namesdirs15s,concurrentcreates15s,mtime15s and two
large truncate EAGAIN cases failed. Beyond64 deep passed. Earlier scoped passes
remain valid; no phase attribution or build-overlap inference is available.

Three VMs,two groups,four buffered TCP mounts,eight workload workers,100slots
per host,2GiB/member and original fixed disk/memory/lease guards unchanged.
The full suite runs jobs1 with original deadlines. Normal binaries and commands
are recorded in many-files-timeout-20261120.md and the local build receipt.
A bounded512MiB candidate build ran during this window; case overlap unknown.

Reproduce with scripts/soak/prepare_continuous.py and start_continuous.py on a
fresh identity and exact build; never reuse stores or reset failure counts.
Closure used closure_gate.py,close_continuous.py then --prune only after CLOSED.
All owned units exited, normal unmount completed, and root process/mount absence
verified on all three hosts. Raw stores/binaries/logs removed; compact shutdown,
prune,coverage,analysis and report-profile receipts retained under
/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-04.

Retained slow REPORT sample window:31 single-record samples,zero errors,total
4.122s,submit1.988s,admit0.831s,sync0.611s,wait0.689s. Selection bias and lack of
case correlation prohibit interpreting these as complete case decomposition.
Existing many-file/deep chats continue investigations. Prepared run05 tests a
separate pressure wait revision and does not rewrite these results.
