# PUT admission return timing

From a disposable, unpacked source root run `python3 -B /path/to/resume.py` before building the client with `make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efs-fuse`. Use the same source revision and build identity as the other executables. Keep profiled runs separate from production measurements. The probe edits three client files in the unpacked tree and refuses a Git checkout.

After clean unmount, run `python3 -B analyze.py /path/to/write.mount.log`. A directory argument scans its `write.mount.log` files recursively. Pass other mount logs, including mixed workloads, by filename. Add `--json` for machine-readable per-mount results. For the deterministic collector and analyzer tests run `python3 -B test_resume.py`.

## Reading the output

Each completed batch participant contributes once. The start and end are the same two timestamps charged to `ADMIT_SPLIT` return. For batches that skip the RPC, the existing admission code uses the batch pickup time as its answer. Single-ticket fallback RPCs run after this interval. `sync` covers callers that wait synchronously, including inline admissions. `async` covers parked jobs. These are elapsed times per participant and can overlap across jobs.

| Async stage | Starts | Ends |
| --- | --- | --- |
| callback | shared RPC answer | callback about to lock the original shard |
| lock | before mutex acquisition | original shard lock acquired |
| enqueue | original shard lock acquired | queue entry linked under destination lock |
| ready | entry linked, before wakeup | worker takes entry while holding queue lock |
| pickup | worker takes entry | admission finish entry, before verdict handling |

The five stage totals add to the async total. Each mount reports exact nearest-rank percentiles. Quantiles do not add. The raw log and JSON use nanoseconds, and the display table uses microseconds. Depth is always a count of ready entries already in the chosen queue at insertion. It excludes pending replies, unstarted jobs, and the executing worker.

Two independent breakdowns cover the same `ready` time. `ready_idle` and `ready_busy` distinguish an empty ready queue with the worker outside or inside a job. `ready_one` and `ready_many` cover one or more than one entry ahead. `ready_home` and `ready_redirect` compare destination against submitting shard. Empty classes have no output row.

The probe adds four monotonic clock reads per async participant, one atomic reservation per participant, and an in-memory sample. The collector sorts at shutdown. Runs above 262,144 participants per mount or with invalid timestamps are rejected. The analyzer also rejects inconsistent stage sums, group counts or times, and parked counts that disagree with the drained pool.
