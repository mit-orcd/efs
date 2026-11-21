# Run03 write admission: premature 800 ms pressure refusal

Gate/dedupe: `write-buffer-deadline-fdafd8248`. Targeted regression PASS;
loaded candidate validation OPEN. This follows the contended-stripe candidate
in [the earlier evidence](write-pressure-contention-20261120.md).

Baseline/source deployed in run03:
`bf59657958a679aa9a6f2af50bbfeac1b0a4e2b5` (normal build, pressure trylock fix).
Tested candidate: `4a94486b58c5a124684945f5143e564fa4dc1ae6`, branch
`codex/write-pressure-recurrence-20261120`. Exact tested source bytes were
committed unchanged. Local temporary C executables, no deployed binary.

## Attribution and scope

External compact evidence:
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-03/pressure-recurrence.json`.
At elapsed 582 s: 876 PASS / 12 FAIL of 888 transactions; efs1 428/440,
efs2 448/448. Four immediate retries, including repeated same-slot failures.
Concurrent full-coverage partial counts: 209 PASS, 5 FAIL, 3 SKIP of 217.
Fixture: three VMs, two groups, four FUSE mounts, TCP, 2 GiB/member;
node 512 MiB, client/workload/coverage 250 MiB each; eight continuous workers
across two client hosts. Existing guard/lease limits were not changed.

Read-only SSH inspected the existing efs1 log at
`/data1/efs/evidence/mac-continuous-qual-live-20261120-03/client-a.log`.
At 22:46:13.199 UTC, body pressure had live=263585792, reserved=0,
request=5242880 bytes. The corresponding inode7036 write refusal at
22:46:14.004 had now=117741593, deadline=117770788: 29195 ms remained.
Several other writes show the same roughly 804–818 ms admission interval.
Live charges subsequently reached 320864256 with reserved=0; metadata was
only 42456. Successful type67 REPORT RPCs in the interval took approximately
1.9–5.0 seconds. These observations establish real body pressure and refusal
well before the request deadline. They do not identify each retained body's
owner or prove a specific stripe held every request.

The production path had one sixteen-selection pass, then eight 100 ms waits
which only checked capacity. It neither waited for the remaining write budget
nor revisited an inode whose stripe became available later. The new regression
executes that path and fails at precisely the eight-wait cutoff on baseline.

Candidate: sixteen selections per pass, followed by a bounded 100 ms yield,
then recheck/revisit within the same inherited deadline. No deadline renewal,
new memory allowance or suppression of actual PUT/REPORT errors. No-deadline
internal calls keep a finite eight-wait fallback. A failure-only
`write-pressure-exhausted` diagnostic reports selections, skipped stripes,
completed cohorts, waits and final charges. A completed cohort does not claim
freed capacity or durability of held records. Full fsync/close semantics are
unchanged. Persistent pressure still fails at the deadline; resource contention
and other storage failures remain possible.

## Reproduction and validation

Local environment: Darwin arm64; Apple clang 21.0.0
(clang-2100.3.34.2), Python 3.15.2. All seven scripts below PASS. New regression
also PASS with ASan/UBSan. Temporary C builds use
`-std=gnu11 -Wall -Wextra -Werror -pthread`; no cluster, socket, listener,
mount, transport or buffered/direct I/O fixture is involved in these tests.

```sh
python3 tests/test_pressure_wait_budget.py
EXTRA_CFLAGS='-fsanitize=address,undefined -fno-omit-frame-pointer' python3 tests/test_pressure_wait_budget.py
python3 tests/test_pressure_admission.py
python3 tests/test_pressure_contention.py
python3 tests/test_pressure_cohort.py
python3 tests/test_pressure_background.py
python3 tests/test_write_budget.py
python3 tests/test_append_flush_budget.py
```

The new test includes production bufpool.c, pressure trylock and admission.
It owns a real 32 MiB buffer under a test-only 32 MiB hard limit, with sentinel
bytes; the clock, inode enumeration and storage completion are adapters.
A stripe released at 900 ms requires another pressure pass. A body held by an
in-flight owner is released at 1200 ms. Both succeed before the original
30000 ms budget; exactly 2 MiB body / 4096 bytes metadata credit is reserved
once and then released. Tests also cover permanent pressure at a shorter
inherited deadline, capacity released exactly at expiration (still refused),
real BUSY/IO/QUOTA/NOMEM without retry, expired entry, and no-deadline bounded
fallback. Refusal never discards the owned buffer or manufactures credit.
This does not simulate the distributed storage protocol or prove the live
soak will pass. Existing cohort tests exercise unchanged strict fsync behavior.

Baseline negative control (Python, cc and the baseline Git object required):

```sh
python3 - <<'PY'
import os, subprocess, tempfile
from pathlib import Path
base = 'bf59657958a679aa9a6f2af50bbfeac1b0a4e2b5'
with tempfile.TemporaryDirectory(prefix='efs-pressure-baseline-') as d:
    p = Path(d) / 'fuse.c'
    p.write_bytes(b'\n'.join(subprocess.check_output(
        ['git', 'show', base + ':src/client/efs_fuse/' + f])
        for f in ['append.c', 'write.c']))
    r = subprocess.run(['python3', 'tests/test_pressure_wait_budget.py'],
        env=os.environ | {'PRESSURE_WAIT_SOURCE': str(p)})
    assert r.returncode != 0, 'baseline unexpectedly passed'
PY
```

Observed baseline FAIL: rc=-EAGAIN (Darwin -35), sleeps=8, flushes=0,
elapsed=800, reserved=0. Candidate PASS: rc=0, sleeps=9, flushes=1,
elapsed=900, reserved=2097152. Temporary build/source trees auto-clean; no
raw log or payload is committed. Disable core dumps with `ulimit -c 0` if the
host enables them before running the intentional negative control.

## Review and remaining gates

Self-review checked bounded pacing, preserved deadline, balanced drain scope,
credit ownership and immediate storage-error propagation. Coordinator reported
independent review with no scoped blocker and independent PASS of
pressure_wait_budget, pressure_admission, pressure_contention and write_budget.

Linux source-only build NOTRUN in this chat: automatic approval review rejected
transferring the source archive to efs3 as unapproved source egress. No remote
build, service or fixture mutation occurred. Coordinator subsequently confirmed
ownership of the exact Linux build, integration and fresh deployment; those
receipts belong to its follow-up evidence. The observed baseline log is not a
candidate acceptance result. Loaded validation remains OPEN.

## Coordinator integrated Linux validation

Normal production source `7b22f996978489038fbda6bbf904a4dadc7846a4` built
successfully on efs1 with `make -j1 EFS_GIT_ID=7b22f9969
EFS_GIT_DESCRIBE=7b22f9969 EFS_GIT_BRANCH=codex/mac-soak-repair-20261120`.
Owned build `/data1/efs/evidence/mac-repair-20261120/pressure-wait-src` was
limited to512MiB/600s:125.593s,512MiB peak,no swap. Version built
2026-11-20T22:57:45Z. Binary SHA256:

- efsd: `1db9d22767055a12da2b520d0abced9db45f2a68275d5c59f149097a97accfab`
- mgmt: `341857425370c105f9b8639df2a962ac73501a6dcb7aa2fa30874dc6c07a3bbb`
- fuse: `a7b9c7944364f5874ee00e5443d412438c0ae6684a2346a4ba3711659263ae6d`

Initial Linux regression failed to compile because GCC treats the test fixture's
same-line if/return as misleading indentation under -Werror. Test-only commit
`4cad3d3f7` split the statements; production binaries unchanged. With that test
revision, pressure_wait_budget, pressure_admission, pressure_contention and
write_budget all PASS under512MiB/180s (0.281s,22.6MiB peak,no swap). No warning
was suppressed. Mac integrated tests also PASS; final graph13/13PASS.

Fresh qualification05 is prepared from the exact normal build with denied
leases, not started at this report. Run04 remains a separate older revision;
its failures are not results of this candidate. Loaded acceptance remains OPEN.
The owned build is temporarily retained for this pending deployment. Compact
binary and preparation receipts reside at
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-05`.


## Normal08 new fsync refusal

On52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e, snapshot901s has1352PASS1FAIL/1353
transactions, one exact retry attempted and passed. Failure is unlink_open
seed431/slot82 final fsync after writing4 bytes through an unlinked descriptor;
initial262144 bytes succeeded. Compact event time1795224512.6010156 matches
client-a01:28:32.599Z flush-prepare-fail inode41755, stageappend-lock rc=-13,
followed by fsync resource busy mapped to EIO. No concurrent build; guards healthy.
This identifies the failing preparation stage, not the lock owner or root cause.
It does not independently reproduce the failure or disprove the earlier scoped
buffer-pressure repair. Existing pressure chat resumed investigation. Compact
receipt: normal08 local unlink-fsync-failure.json. Active workload continues.
Full coverage215PASS5FAIL3SKIP/223; the five recurring timeout cases remain open.
