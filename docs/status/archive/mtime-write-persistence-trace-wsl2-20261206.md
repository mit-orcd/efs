# Bounded write-to-persistence tracing on Windows WSL2

## Candidate and investigation scope

The only product binaries used were the previously built normal executables from `687c6f9cc66a11311ad6650f1cb2ff0c2f1acb1d` (K236 integration). The build was not rebuilt or instrumented. The external recorder used tracefs and strace. The prior libfuse 3.18.3 evidence and the original 15-second failure were preserved separately. The normal Linux regression gates had already passed for this exact image.

| Runtime artifact | SHA-256 |
| --- | --- |
| efsd | `5b00b3be4ff504a28ca2831ede2980424212aa860a38bfa755dcc32d0a635d47` |
| efs-fuse | `25e2d1cbb7e9536b0432b1e169bca7caeb30c21aba4a20b09450bdadd62ea7d9` |
| efs-mgmt | `a300a20bc8bb6a37733823696f74f6b0cc31597cba27c4ca3eb62616715d9e3a` |
| private libfuse 3.18.3 | `e68d1b5793ca4d2c983f5d87a2677d713d9d8f05d5f93bff250682eed8a13f53` |

Upstream libfuse is pinned to tag commit `3dbcfce64ba0dd529cec7b94305662e7901a991b`. Every live mount was checked for the actual mapped private library using PID and start ticks. The kernel was WSL2 6.18.58.1, with ext4 stores and three TCP loopback nodes. The 3.18.3 library was built without io_uring. Source hashes and the two cycles' identical binary identities were retained.

## Capture gap and smoke validation

The previous capture filtered on procfs PIDs and had only partial FUSE endpoints. In the new smoke test the callback's `fuse_req.ctx.pid` matched the user worker's PID, while the same kernel request had a different ftrace task ID. Those numbers must not be compared directly. The new recorder filters FUSE events by the specific owned mount connections, scopes userspace probes to the two exact private ELF files, and joins the callback PID, request unique, mount connection and inode. Field offsets were obtained from this libfuse and EFS debug information. Clock calibration uses monotonic ftrace time, monotonic worker phase markers and paired realtime/monotonic samples for strace. No write payloads or credential contents were recorded by the probes.

The first smoke launcher used the wrong harness keyword and never entered its worker. Its failure and clean closure are retained. The corrected isolated smoke used an initial one-byte write plus three append/close/stat operations and verified the resulting bytes. It paired all four FUSE request and callback endpoints, observed snapshot PUT completion and window close on the same file, and matched all four client/server REPORT identities. It also produced Raft verdict, apply coverage and paired sync records. Its ring reported zero drops and closure was clean. It did not measure full-context performance. The full-run observer uses the same probes with a 16-second observation cap per independently owned target worker so an overlap does not consume the other worker's window.

The predetermined performance experiment was exactly one control and one traced full default-profile cycle. The original 80 writes and 15-second mtime limit, directory/persistence/outer deadlines, four main clients, both four-worker backgrounds, peer/persistence overlap and topology were unchanged. The isolated trace instance used an 8 MiB ring per CPU and only enabled its events during target windows. The complete host loads, quota receipts and metadata leader placement are retained. Results remain experimental, and strict pwrite failures are visible.

## Full-context results

| Cycle | Basic A mtime | Basic B mtime | Suite inventory | Background |
| --- | --- | --- | --- | --- |
| Control | PASS 8.151 s | PASS 10.221 s | 651 PASS / 2 FAIL / 10 SKIP / 2 NOTRUN | 350 + 350 passed |
| Traced | FAIL at 15 s (15.053 s receipt) | PASS 8.056 s | 650 PASS / 3 FAIL / 10 SKIP / 2 NOTRUN | 362 + 360 passed |

Times use the monotonic spawn-to-result receipts. Both cycles retained two strict Linux pwrite(O_APPEND) failures. Basic A was the only additional failure. In each cycle identity passed 27 with 2 NOTRUN, peer passed 72, persistence prepare and verify passed 27 each, and extended root passed 58 with 4 SKIP. Each cycle verified 14 runtime library mappings and 28 before/after settings records. Both used metadata group 0 on node 1 and group 2 on node 2. Different background completion counts and host pressure limit causal comparison.

The traced Basic A worker (PID 3099313) completed 78 file writes, including setup. The table shows completed target-file syscall intervals. These overlap neither each other in this worker nor any additional phases one might nest inside them. They do not account for all spawn-to-result time.

| Syscall | Timed calls | Total | Longest |
| --- | ---: | ---: | ---: |
| write | 78 | 6.680 s | 248 ms |
| openat | 78 | 3.480 s | 325 ms |
| newfstatat | 77 | 1.977 s | 125 ms |
| fstat | 78 | 0.232 s | 20 ms |
| close | 78 | 0.142 s | 78 ms |

The completed write and open intervals accounted for 10.16 seconds. For traced Basic B, 81 completed writes totaled 3.059 seconds and 81 opens totaled 1.619 seconds. The same ordering of the largest syscall totals appeared in the previous Basic A timeout, which independently recorded 7.847 seconds in writes and 3.436 seconds in opens. These observations identify the slow syscall classes. They do not establish whether rights admission, PUT, Raft, scheduler delay, or another wait explains them.

## Attribution limit and closure

The full recorder started on Basic B and failed immediately. Its per-worker deadline path still referenced the removed KernelTrace.bound field during the first active-window update. The isolated smoke validated the probe identities but did not exercise that final full-run update path. The ring retained only 10 entries from that first window. Basic A then ran with syscall tracing but without the FUSE/RPC/Raft capture. The traced failure cannot be attributed to persistence or rights admission. There was no third run.

A future capture would first need an automated active-window lifecycle check covering activation, overlapping workers, expiry and cleanup on the exact full-run collector, plus a readiness check requiring request endpoints. Only after that is a matched write-to-publication join worth collecting. The current evidence does not support a product fix.

Both cycles closed independently. The unit is inactive with MainPID 0. The scoped checks found no experiment mounts, processes, trace instance or probes. The source and binary hash receipts are unchanged. C7 remains open/FAIL. No product fix or canonical merge was made.

Complete raw evidence and failure fixtures remain on Windows WSL2 at /home/mike/efs-artifacts/efs-687c6f9-write-trace-20261206 and /tmp/efs-687c6f9-write-full-{control,traced}. The compact remote archive SHA-256 is 60a413f4c09c21a95d1d58ddd6661b313fe00d7b5b6b1f2f07696e97e7b9cb3e. The desktop approval review blocked copying it because the destination was not explicitly authorized for this evidence. The local report contains only scoped observations and summaries.
