# Deep phase diagnostic: full-suite result

Attribution-only run mac-continuous-diagnostic-deep-phase-20261121-01.
Product52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e uses unchanged normal binaries;
harness38829deffbe66d4df3014bd59f57e4aab017a49e is separately pinned.
Three Linux VMs, TCP, two groups, four mounts, eight deleting/reusing workers,
100 slots/host and unchanged disk/memory/2GiB-member/lease guards.
No product profiler, syscall wrapper, tracer or extra filtered case was enabled.

Full ordered POSIX suite, jobs1, original case deadlines and1200s outer ceiling:
214PASS7FAIL2SKIP/223. Coverage now DRAINED after its one diagnostic round;
background workload remains active,1425/1425PASS at934s. Failures:
dir_readdir_listing15s,dir_deep_nesting15s,dir_many_files75s,
names_crazy_roundtrip15s,names_crazy_dirs15s,concurrent_creates_same_dir15s,
mtime_monotonic_many_writes15s. Beyond64 deep case PASS.

Deep-base worker1395261 emitted paired monotonic intervals:

| Interval | Seconds |
| --- | ---: |
| Worker entry to setup | 0.000057042 |
| Setup | 0.079781165 |
| Setup complete to create | 0.000072917 |
| Create to leaf-write | 14.246104879 |
| Leaf-write to leaf-read | 0.522512838 |

Post-Popen parent marker to worker entry was0.052955649s; this is not total
process startup. Worker phase ordering valid. Collector error null, no record
overflow or receive cap;18datagrams,7accepted and11invalid. Invalid-event
classification remains under review; no assumption of loss-free capture.
No later paired read/cleanup/completion interval was received. Missing phases
or a last phase cannot establish a blocked syscall or its owner.

The measured creation interval dominates the15s deadline in this run; this is
phase attribution, not proof of which filesystem call or server work caused it.
The base case builds growing full paths; beyond64 uses descriptor-relative
operations and different cleanup. Its PASS is not an equivalent control.
Natural timeout remains OPEN. Existing deep investigation chat owns source
review and targeted regression; no timeout widening or speculative fix claimed.

Compact full receipt and every staged hash remain in
/Users/mike/Documents/Codex/efs-soak-continuous-diagnostic-deep-phase-20261121-01/coverage-round0-summary.json
and prepared.json. Reproduction and deployment boundary:
[qualification08 final](qualification08-final-20261121.md).

Final closure:4205/4205 background transactions PASS and cleaned (efs1:2114,
efs2:2091). Coverage214PASS7FAIL2SKIP/223 unchanged. Admissiongate READY,
owned services/mounts CLOSED, allowlisted rawfixturefiles PRUNED.
Subsequent background overlapped the bounded normal candidate build; completed
phase capture preceded that build. Compact closure/evidence retained locally.
