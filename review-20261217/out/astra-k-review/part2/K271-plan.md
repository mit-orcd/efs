# K271 · Start a report immediately when a writer runs out of room

**Rank 1 · Under 40 production lines · No format change**

## Test first

Extend the blocked admission case in `tests/test_k171_report_wait.py:475-491`. Record the first kick’s target and delay immediately after the writer blocks, before the next upload completes. Today the target is the whole mount and the delay is 10 ms. Require a zero delay for this kick. Leave the subsequent 10 ms upload and 100 ms retry expectations intact. In `tests/test_meta_flush_batch.py`, also check that a duplicate urgent request advances a sleeping worker’s deadline.

## Change

1. In `src/client/write.c:1751-1774`, use the existing immediate scheduling path when admission has to wait. Request the drain after releasing the dirty-list lock.
2. Keep the ordinary delay for background work. The queue already brings an existing deadline forward before checking for a duplicate at lines 4662–4703.
3. Adjust the test double in `tests/test_report_pressure.py` so an immediate request actually exercises its simulated drain. Check both newly queued and already queued reports.

## What must stay true

Keep reservation limits, FIFO order, the caller’s deadline and explicit fsync() and close() behavior. Only a real release of capacity admits the writer. A busy server must still get retry backoff.

## Check the gain

Compare identical extending-write streams with and without pressure. Record the interval from blocked admission to worker start, p95 and p99 write() time, reports per MiB and throughput. Reject an improvement that merely shifts the wait into fsync() or floods the server with small reports.
