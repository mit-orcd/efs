# dir-many-files-timeout-fdafd8248

Purpose: continuous Mac qualification functional gate, original `dir_many_files`
timeout. Product verdict **FAIL, cause OPEN**. Diagnostic unit checks **PASS**;
live diagnostic and product fix **NOTRUN**. This commit is diagnostic preparation,
not a repair candidate or a performance claim.

Base: fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef, normal production binaries per
coordinator receipt. No binary was built or deployed here. Supplied evidence:
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-02/repro-many-01.json`
and `analysis-0010.json`. Remote root:
`/data1/efs/evidence/mac-continuous-qual-live-20261120-02`.
Three Linux VMs, two groups, four FUSE mounts, TCP, 2 GiB/member, eight concurrent
delete/reuse workers. Buffered Python file I/O; precise mount/cache configuration
and binary hashes must be retained by the coordinator, not inferred here.
Full coverage and independent mount-b/jobs1 both FAIL at unchanged 75 s;
independent receipt is complete 1/1, exit 1, duration 75.1 s. Original case:
300 serial create/write-one-byte/close cycles, list/count, 300 unlinks, list/count.
The supplied receipt has no operation timing. Nearby write-admission errors do
not identify this case's inode or prove its cause. Prior deep-MKDIR fix is not
proof for regular create/flush/unlink. Graph navigation and source review confirm
CREATE already uses its committed inode reply; close performs durable publication.
No durability, error, count or deadline behavior was weakened.

This diagnostic adds at most 29 nonblocking, opt-in phase markers, including
completed batches of 25 files. Missing datagrams are possible; the last marker is
only a lower bound on completed progress. It cannot identify the syscall within
create/write/close. No paths, payloads or per-operation dumps are retained.

Local validation on macOS, Python 3, no cluster:

```
python3 tests/test_posix_phase_trace.py
python3 tests/test_soak_deep_phase.py
git diff --check
```

PASS: native observer test (including unchanged operation AST/budget, all 29
many-files markers, controlled write-26 failure before the next batch marker),
11 aggregation/lease/owned-process-group tests, whitespace check. Expected controlled-failure
tracebacks are test inputs. Native observer test needed sandbox permission for a
temporary local Unix datagram socket. Temporary trees/sockets cleaned by tests.

Coordinator-only reproduction, after reviewing/staging this diagnostic:
copy this revision's `tests/posix/posix_suite.py` to
`ROOT/many-observer/posix_suite.py`, preserving the normal ROOT/posix suite.
Stage `scripts/soak/many_phase_probe.py` beside `continuous_coverage.py`, then run:

```
python3 scripts/soak/many_phase_probe.py ROOT
```

ROOT must be the owner-controlled active fixture with matching run.json, a current
allow_write lease, and mount-b. Run once in a fresh bounded owned service with one
job, at most 250 MiB, and RuntimeMaxSec=110s, KillMode=control-group. The probe has a 90 s outer
safety ceiling plus two bounded 3 s cleanup waits. The service cgroup contains
POSIX runner worker groups as well as the suite leader. The original case deadline remains 75 s. The probe rejects
existing receipts, hashes the diagnostic suite, retains only bounded markers and
complete case results in diag-many.json, and removes socket/temporary TSV. SIGTERM unwinds the runner cleanup. An attempt receipt without a final result
is incomplete, never PASS; verify service cgroup emptiness after interruption. The
90 s ceiling permits runner cleanup after 75 s; it does not extend acceptance.
Coordinator must verify owned service/process absence and prune any interrupted
case payload and the separately staged suite, leaving compact receipt only. Do
not run it alongside another reproduction or change the frozen product identity.

Remaining: authorize coordinator messaging, run diagnostic, identify production
cause with finer attribution if required, add distinguishing production regression,
review candidate, then coordinator merge/deploy and unchanged-budget acceptance.
No shared checkout, remote host, service, mount or disk was modified here.


## First live attribution and native-call follow-up

Coordinator supplied `LOCAL/diag-many.json`, frozen fdafd8248 normal binaries,
same topology and workload. **Incomplete diagnostic, not another complete
case FAIL:** 90 s outer timeout, suite exit 143, complete=false. Markers show
25/50/100/150/200/225/250 created at 6.545/12.380/25.829/39.914/55.955/64.554/72.741 s
from create-write-close. No list/unlink marker. Receiver invalid/dropped counters
zero do not prove sender delivery. Coordinator verified diagnostic closure and
pruned private copies. Earlier complete original FAIL75s remains the primary
reproduction. This localizes observed elapsed time to the create/write/close
loop, but not to a syscall or server phase.

CREATE already reuses its committed inode reply; the retained CREATE/adoption
and durable close paths require separate attribution before proposing a change.
Do not drop durable publication or session checks on this evidence.

For the next coordinator-only private diagnostic, additionally stage
`scripts/soak/many_steps_sitecustomize.py` as
`ROOT/many-observer/sitecustomize.py`. The updated runner sets PYTHONPATH only
for this owned child and hashes the observer. It uses fresh `diag-many-native.*`
receipts, preserving the first diagnostic. Command and 250 MiB/110 s service
limits above are unchanged. It uses the unchanged native `wr()` operations and
sys.setprofile C-call events to time `open`, buffered `write`, and `__exit__`.
The exit duration includes buffered flush and close; it is not a pure RELEASE
measurement. It neither wraps file objects nor replaces filesystem functions.
Only cumulative count/errors/total/max are emitted every 25 completions, at most
36 aggregates plus 29 original markers. Collector retains only the latest three
operation aggregates and at most 29 markers. Missing emissions, in-progress
operations and profiler overhead limit attribution. No path, inode or payload
is recorded. A pre-existing profiler is never replaced. Stage only under the
private diagnostic directory and prune it after cgroup/process absence checks.

Local `python3 tests/test_soak_deep_phase.py`: **13 PASS**, including actual
300-file native operations with 36 summaries, unchanged function identities,
original open failure propagation, bounded/monotonic aggregation and process
group cleanup. This is a diagnostic regression, not the requested distinguishing
product regression; production cause/fix remains OPEN pending native timing.
