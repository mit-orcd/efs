# Bounded K170 Linux controls

These are the exact workload/measurement helpers used by the November 25 Linux
qualification. They do not start a soak. See
[the verdict and identities](../../../docs/status/2026-11/k170-linux-qualification-20261125.md).
A data-integrity PASS does not establish natural ENOMEM cause, foreign-writer
fairness, or K170 drain exhaustion. The charged-drain fault cases explicitly
exercise the existing fault hook; the normal integrity case does not.

## Prerequisites and containment

Use a fresh native scratch directory and evidence directory, a reviewed exact
source archive, GCC, Python 3, systemd user units, FUSE3 and working fusermount3.
Each source tree must retain `scripts/evidence/ior/ior_scaling.py`, the shared Cell helper. The code-tested identity is `7aed3306397654febc6874afe23965b8c0b5e120`, distinct from subsequent documentation/graph/packaging commits. Build separate `normal` and `fault` trees with `make -j4 all` and
`make -j4 EFS_FAULTS=1 all`, respectively. Before invoking either make command, export EFS_FUSE_PREFIX to the installed
FUSE3 prefix and EFS_GIT_ID/EFS_GIT_DESCRIBE to the archive's verified commit.
Never apply fault flags to a tree containing normal objects. Bind every receipt
to the commit and SHA256 of efsd, efs-fuse and efs-mgmt.

The outer coordinator is mandatory: admit only an available host and private
three-port range, inherit affinity to four CPUs, enforce MemoryMax=8G,
TasksMax=2048 (256 for builds/fixtures), KillMode=control-group and finite
RuntimeMaxSec (3600 normal, 1230 fault). Verify the actual child cgroup and CPU
affinity. Do not assume CPUQuota is delegated. Measure **all** owned native
scratch/evidence roots before starting and every three seconds:

```
python3 disk_measure.py /absolute/native/root /absolute/native/evidence
```

Require allocated bytes <20 GiB and available native space >5 GiB (10 GiB at
admission), with a 15-second measurement deadline. A listed child that disappears is rechecked once through the same protected lookup, with a linked-parent check. A reappearing object is counted; confirmed absence is recorded in bounded counters/samples. Roots, ancestors, directory reopens and other failures still invalidate the total. Only exit75 RETRY_MISSING
without a total permits retry, at most three attempts. All other errors,
timeouts or exceeded guards stop only the manifest-owned unit. The scanner
requires Linux x86-64 openat2 with NO_XDEV/NO_SYMLINKS; there is no weaker fallback.
Use stable trusted native root ancestors, never paths through mounted views. Run the scanner in the workload mount namespace and specify disjoint backing roots: descendant mounts, including native bind mounts, are excluded. Review both exclusion lists against the intended backing roots. This non-atomic allocated-block inventory is a guard, not a filesystem quota.
Mount polling is an optimization; the kernel rejects mount traversal before
child metadata access. Do not enlarge limits to turn a failure into a pass.

## Workload commands

Run from this directory inside that containment, substituting fresh absolute
paths and an available three-port range. The evidence directory must be native.
The normal case uses 32 writers ×8 blocks ×2 MiB (512 MiB), three local TCP
members, one client mount and a 4 GiB quota. It writes per-writer/per-block
SHAKE patterns, fsyncs and closes, remounts with a fresh client, and checks bytes
and EOF. It requires effective hard/drain/slab budgets 256/64/32 MiB.

```
python3 mounted.py --tree /path/to/normal --root /path/to/scratch/mounted-work \
  --out /path/to/evidence --tag normal --port 20040
```

Use the same command with the independently built owner tree for a baseline;
use the fault tree without an active hook for the fault-build integrity control.
Each gets a distinct tag and port range.

Create the fault manifest from the verified source and actual fault binaries:

```
python3 - /path/to/fault FULL_SOURCE_SHA /path/to/evidence/fault-manifest.json <<'PY'
import hashlib,json,pathlib,sys
root=pathlib.Path(sys.argv[1])
v={'source_id':sys.argv[2],'efs_faults':1,'binaries':{
 n:hashlib.sha256((root/n).read_bytes()).hexdigest()
 for n in ('efsd','efs-fuse','efs-mgmt')}}
with open(sys.argv[3],'x') as f:json.dump(v,f)
PY
python3 mounted_fault.py run --case release --tree /path/to/fault \
  --source-id FULL_SOURCE_SHA --fault-manifest /path/to/evidence/fault-manifest.json \
  --root /path/to/scratch/mounted-work --out /path/to/evidence \
  --tag release --port 20020 --case-seconds 1200
python3 mounted_fault.py run --case deadline --tree /path/to/fault \
  --source-id FULL_SOURCE_SHA --fault-manifest /path/to/evidence/fault-manifest.json \
  --root /path/to/scratch/mounted-work --out /path/to/evidence \
  --tag deadline --port 20030 --case-seconds 1200
```

Fault cases use 16 writers ×16 blocks ×2 MiB, leaving client control capacity.
Release requires actual logged release before writer launch+25s and no expiry;
marker deletion alone is insufficient. Deadline requires application EAGAIN
corroborated by same-inode daemon expiry, nonempty acknowledged prefixes, then
release, recovery fsync/close and fresh-client verification. Each has a 300s
cleanup reserve within its 1200s limit. No product deadline override is used.
Exit0 PASS, exit1 FAIL, exit3 INCOMPLETE. Preserve original failures separately.

## Cleanup and local launcher checks

Both launchers independently attempt owned worker/member termination and normal
unmount. The outer coordinator must additionally verify the owned cgroup has
no processes and no owned mounts remain, even after an exception. Never remove
payload directories before verified closure; no broad process-kill or unmount
is allowed. After closure, retain compact receipts, hashes and useful bounded
error excerpts; remove the owned generated stores/payloads and record what was
removed. Do not commit raw logs or payloads.

```
python3 test_mounted_fault.py
python3 test_disk_measure.py
# On Linux x86-64, without Python optimization:
python3 linux_scanner_check.py
```

These failure-path controls are local models, not a substitute for Linux
kernel/FUSE controls or product qualification. No receipt here alone authorizes
merging K170 or closing the separate append reservation-tail issue.
