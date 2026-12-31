# WSL2 write trace collector validation and bounded rerun

The collector repair captured all 162 target FUSE writes in one traced full-context cycle. Both mtime cases passed in that cycle and in its untraced control. The write traces identify the main waits in the passing run. The previous 15-second timeout remains unexplained and its raw evidence is retained. C7 remains open and failing.

## Build, scope, and collector validation

Both cycles used the unchanged normal EFS product from `687c6f9cc66a11311ad6650f1cb2ff0c2f1acb1d` on WSL2 6.18.58.1 and verified the loaded private libfuse 3.18.3 by path, hash and PID incarnation on all 14 mounts per cycle. The binary and source receipts matched the previous run. The 80-write, 15-second mtime bound, other suite and cleanup limits, four main clients, two four-worker backgrounds, and default cache settings stayed in force. Metadata group 0 ran on node 1 and group 2 on node 2 in both cycles. All cycle stores were fresh.

The prior collector and its AttributeError remain intact. The repaired observer removed the stale shared stop field, expires each worker by PID and start time, records trace health separately from suite verdict, and attempts owned cleanup after capture errors. Its snapshot has a 128 MiB output cap. Two automated lifecycle tests passed locally and on WSL2, covering activation, overlapping deadlines and cleanup after an injected error. The live smoke used the same observer and paired all four writes by request and worker, confirmed one inode and recorded owner REPORT and Raft events. Its ring reported zero drops. The two tested cases and the live successful full cycle provide bounded lifecycle coverage. They do not establish behavior for every possible tracefs failure.

The observer helper archive used on WSL2 was SHA-256 `5c276c7a7927255ffeb4bc890363ccf7ab7582bfdee705fd23fa584517d0e735`. Only observation helpers changed.

## Full-context results

| Cycle | Basic A mtime | Basic B mtime | Total selected | Background passed |
| --- | --- | --- | --- | --- |
| Control | PASS 9.115 s | PASS 9.462 s | 653 PASS / 2 FAIL / 8 SKIP / 2 NOTRUN | 332 + 332 |
| Traced | PASS 10.185 s | PASS 10.683 s | 651 PASS / 2 FAIL / 10 SKIP / 2 NOTRUN | 377 + 371 |

Both cycles retained one strict pwrite(O_APPEND) failure per basic lane. The extra traced skips were catalog readiness in each basic lane. Each cycle had 72 peer passes, 27 persistence prepare passes, 27 persistence verify passes, 27 identity passes with 2 NOTRUN, and 58 root passes with 4 SKIP.

The traced cycle was approximately 1.1–1.2 seconds slower in the mtime receipts. Host load and I/O pressure were higher at traced-cycle entry and background completion counts differed. The pair cannot isolate observer overhead from those differences. Traced status receipts show about 6.4% of the 2 GiB node quota in use at the start of the target capture. They do not measure a packer stall.

## Attribution in the passing trace

| Matched request spans, summed per lane | Basic A | Basic B |
| --- | ---: | ---: |
| FUSE write request lifetime, 81 per lane | 3.845 s | 3.992 s |
| Kernel send to callback dispatch | 13 ms | 15 ms |
| Delegation admission and write-begin, combined | <1 ms | <1 ms |
| Append reservation, 80 per lane | 1.254 s | 1.151 s |
| Append flush and REPORT, 80 per lane | 2.560 s | 2.806 s |
| PUT routine, within flush | 1.040 s | 1.361 s |
| Client REPORT RPC, within flush | 1.034 s | 0.987 s |

The largest observed waits were append reservation and append flush/publication. The PUT and REPORT rows are nested and should not be added to the top-level total. The client and owner REPORT identities matched for all 160 appends. Each lane also had 78 successful PUT completion snapshots matched by inode, chunk and sequence. The snapshot callback duration is distinct from the time spent waiting in the PUT routine.

The capture reported zero ring drops. Some probe endpoints fall outside the observation window. All 162 target FUSE writes paired by worker, mount connection and request. Of those, 159 had a unique strace timing join within the reducer tolerance. The capture contains Raft and disk-sync events, but the reducer obtained no same-handler Raft verdict span for the matched owner REPORTs. Temporal overlap elsewhere cannot establish which Raft commit or durability operation served any of those requests. The passing trace does not support a specific durability or rights change. It narrows a future investigation to the append reservation and flush/publication paths, with an explicit owner-to-Raft handoff identity needed to attribute persistence.

## Evidence and closure

The smoke and both full cycles closed. Independent checks found the systemd unit inactive with no main PID and no experiment mounts, processes, trace instance or probes. Both phase receipts and original failures were kept. The bounded comparison stopped after one control and one traced cycle.

The prior archive was copied locally and verified at 396,824 bytes, 266 files, SHA-256 `60a413f4c09c21a95d1d58ddd6661b313fe00d7b5b6b1f2f07696e97e7b9cb3e`. The new archive was copied and verified at 3,194,174 bytes, 275 files, SHA-256 `92191fc8b1603e4249cf073cfcdba237a6998aaf9b827ec26cf64c16199286c2`. All 240 included comparison-manifest entries passed individual hash checks. The remaining 196 manifest entries and full fixtures stay on WSL2. Remote evidence is under `/home/mike/efs-artifacts/efs-687c6f9-write-trace-v2-20261206`.

No product change or canonical merge was made.
