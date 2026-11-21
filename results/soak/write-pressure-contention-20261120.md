# Write pressure: skip a contended append stripe

Gate/dedupe: `write-buffer-deadline-fdafd8248`, continuous Mac EFS soak.
Verdict: targeted defect/regression PASS; natural soak cause OPEN; Linux full
build, loaded reproduction and redeployment NOTRUN in this fix chat.

Source: baseline `fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef`; tested candidate
`4f7bef20ebff00aca7f9f047c3a170ed1176df4f` (the exact source bytes used by the
local tests, then committed). No fixture deployment or shared checkout edits.

## Finding and change

`fuse_write_admit` selects the lowest retained inode, then
`fuse_pressure_flush` used `wb_lock_budget` on its append stripe. A held stripe
could consume the entire inherited write deadline before admission considered
a second inode that could release capacity. The background worker could wait
behind the same lock. This is a deterministic head-of-line defect, not proof
that it caused the observed natural failures.

Pressure now tries the stripe once. A distinct positive
`FUSE_PRESSURE_CONTENDED` means no PUT/REPORT was attempted and lets either
bounded walker select another inode. Negative PUT/REPORT errors are propagated
unchanged. Sixteen selections, capacity reservations, memory limits, deadline
checks/restoration and the eight bounded capacity waits are unchanged. Normal
fsync/close still uses its strict blocking flush path. The new result cannot
acknowledge bytes, retire records or release someone else's stripe.

Review checked both callers, balanced drain enter/leave, acquired-lock release,
all-held bounded refusal, deadline restoration and unchanged real-error mapping.
Known limit: sixteen contended selections can still fail despite a later
reclaimable inode; an acquired inode's slow PUT/REPORT can still consume the
budget. The change does not solve all pressure stalls.

## Local reproduction and results

Darwin arm64, Apple clang 21.0.0 (clang-2100.3.34.2), Python 3.15.2.
Temporary C executables use `-std=gnu11 -Wall -Wextra -Werror -pthread`.
One test executable at a time; no cluster, transport, FUSE mount, daemon,
listener, disk payload, buffered/direct I/O fixture or quota involved.
The new test executes production admission, pressure locking and baseline
`wb_lock_budget` with real pthread mutexes; storage and reservation capacity
are deterministic adapters. Simulated deadline is 40 ms starting at 1 ms.
This tests control flow/ownership rather than distributed durability.

Run from the repository root with Python and a C compiler:

```sh
python3 tests/test_pressure_contention.py
EXTRA_CFLAGS='-fsanitize=address,undefined -fno-omit-frame-pointer' python3 tests/test_pressure_contention.py
python3 tests/test_pressure_admission.py
python3 tests/test_pressure_cohort.py
python3 tests/test_pressure_background.py
python3 tests/test_write_budget.py
python3 tests/test_pressure_index.py
python3 tests/test_report_pressure.py
python3 tests/test_append_flush_budget.py
python3 tests/test_append_reserve_budget.py
python3 tests/test_append_idle_publish.py
```

All ten scripts PASS; the new regression also PASS under ASan/UBSan. The
background test additionally requires skipping a contended first inode.
The new test checks success from the next inode, one reservation, retained
ownership on real BUSY/IO/QUOTA/NOMEM, all-held bounded refusal and expiration
before selection. Existing cohort tests retain strict foreground completion.
Temporary build directories clean themselves on success or failure.

Negative control, with no private artifact dependency:

```sh
python3 - <<'PY'
import os, subprocess, tempfile
from pathlib import Path
base = 'fdafd82489ba8192cc1984ac4341fbbfc3cfe2ef'
with tempfile.TemporaryDirectory(prefix='efs-pressure-baseline-') as d:
    p = Path(d) / 'fuse.c'
    p.write_bytes(b'\n'.join(subprocess.check_output(
        ['git', 'show', base + ':src/client/efs_fuse/' + f])
        for f in ['open.c', 'append.c', 'write.c']))
    r = subprocess.run(['python3', 'tests/test_pressure_contention.py'],
        env=os.environ | {'PRESSURE_CONTENTION_SOURCE': str(p)})
    assert r.returncode != 0, 'baseline unexpectedly passed'
PY
```

Baseline FAIL at the first assertion: no flush, 39 waits, time reaches 40,
no credit, `-EAGAIN` (Darwin numeric -35). Candidate PASS: one flush, zero
waits, time remains 1, one credit. This distinguishes the actual production
locking/admission behavior rather than a source-pattern assertion.

## Natural evidence and remaining gates

External compact evidence: local
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261120-02/analysis-0010.json`
and `repro-many-01.json`; fixture evidence root
`/data1/efs/evidence/mac-continuous-qual-live-20261120-02`.
No raw evidence copied into Git or payload retained here.

Source fdafd8248, three VMs, two groups, four FUSE mounts, TCP, 2 GiB per
member; fixed 512 MiB node / 250 MiB workload limits, eight continuous
workers across clients, plus full coverage and a bounded directory repro.
Seven recorded buffer-stage write refusals cover 262144, 4 and 1048528-byte
requests, at/after inherited deadlines. Full coverage records 214 PASS,
6 FAIL, 3 SKIP, including two large-truncation write EAGAINs. These logs do
not identify the contended stripe, chosen pressure inode, or where drain time
was spent. There is no isolated no-load exact-seed proof of this mechanism.

Coordinator gates: fresh source-only single-job Linux build bounded to 512 MiB
with explicit identity and cleanup, then coordinator-owned guarded loaded
comparison. Keep all write progress/deadline checks and existing fixture
limits. Preserve the natural issue as OPEN until attribution and loaded
validation establish whether this candidate addresses it.
