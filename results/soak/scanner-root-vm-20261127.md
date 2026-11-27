# Strengthened scanner root VM qualification — 2026-11-27

Purpose: qualify the task and mapped-file inventory added during
[launcher integration review](launcher-parent-integration-20261127.md), on merged
`devel` `5cb5a9d2ec0527a6039505536c1a962ede5d7313` plus scanner corrections.
The soak stays stopped. This is an isolated Mac-hosted Linux VM, not macOS procfs.

## Failures and corrections

Initial root `qualify_inventory.py` on merged devel **FAIL**: `final mapping set
changed`. A diagnostic diff identified only the observer Python process's
inode-zero `[heap]` growth while building the inventory. Commit `3dae53e2b`
validates the bounded raw maps input, then compares all file-backed records.
Anonymous heap/stack VMAs retain no file. No PID is exempted; file identity,
address, offset, permissions, device, inode and pathname records must still
match across task/group and final snapshots. Raw per-task and aggregate input
bounds remain unchanged.

Full run `d89ebe97460e8af228fa92ff8fe2e355` on `3dae53e2b` **FAIL** during build:
`incomplete map_files coverage`. Diagnostic-only commit `b296d8e4b`, run
`9e571fbcdf97ce015d33a2d1b57dcb2d`, also **FAIL**. GCC mappings appeared as
`00400000-0052c000` in maps and `400000-52c000` in map_files. Commit `f3fc2e0b1`
normalizes the hexadecimal addresses for the range-name comparison. Full
file-backed record comparisons remain unchanged; missing or extra ranges fail.
Both attempts stopped descendants and passed outer retirement; payload remained
retained. Neither attempt reached the filesystem workload.

## Reproduction and environment

Follow the committed [root parent procedure](enomem-launcher-vm-20261127.md#reproduction),
using a fresh nonce/root and `qualify_campaign.py ROOT 1000 normal`. Before the
full run, execute the root-owned `qualify_inventory.py` directly in the guest.
It creates fresh synthetic files under /tmp and checks open descriptors,
closed-descriptor mappings before and after unlink, a nonleader thread with
private fd/fs tables, a detached private bind mount, and clean post-control
inventory. Its private thread uses `unshare(CLONE_FILES|CLONE_FS)` then opens a
file and changes cwd, proving references absent from the leader's fd/fs tables
are still found. The detached-bind control concerns only its fresh synthetic
mount and never an EFS mount.

Tart guest `efs-launcher-qual-20261126`: Fedora 42 aarch64, kernel
6.19.14-108.fc42.aarch64, 4 vCPU, 4 GiB RAM, 12 GB CoW boot disk; no soak disks.
Root scans and cleans up; UID 1000 builds and runs 3 servers and 2 FUSE clients
over loopback TCP. Four workers × 64 operations and the unchanged 300 MiB
write/truncate/O_TRUNC case. Owner cgroup 3 GiB/200% CPU/no swap/512 tasks/1200 s;
servers 512 MiB each, clients 250 MiB each; root observer 512 MiB/100% CPU/1300 s.
Workload deadline 240 s, per-store logical quota 2 GiB, total allocated bound 6 GiB.
No resource limit, deadline, reused contract or product code changed.

Tested full-run source: `f3fc2e0b1e926ba16b006f91ca67fa6882a59782`.
All 415 exported files match this commit. Full run nonce:
`1f19fc7fd82ce66cdcdb9b4a55dd490a`.

## Evidence and local review

Raw evidence stays outside Git under
`/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/`.
Original failures: `scanner-merged-inventory-initial.log`,
`scanner-map-change-diagnostic.log`, and `launcher-full-NONCE.{log,json,tar}`.
Metadata records source commit, every exported file hash and archive hash.
Root controls on the corrected scanner PASS, recorded in
`scanner-strengthened-controls.log`. Final source-bound controls and the full result are recorded below.

`make test-enomem-diagnostic-local` PASS: 110 unittest cases in each normal and
optimized Python mode plus standalone native diagnostic controls. The parent
independently reviewed the diff and ran 23 inventory and 5 retirement tests in
both modes: PASS. Real root controls supplement the mocked procfs fixtures.

## Workload-timeout attempt

Run `1f19fc7fd82ce66cdcdb9b4a55dd490a` on `f3fc2e0b1` **FAIL** at the unchanged
240 s workload deadline. Build, three servers and two mounts succeeded; the
300 MiB truncate case PASS 53.4 s. Operation workers did not complete all 256 rows.
Outer retirement PASS; stores retained. Elapsed 328.555 s, root observer 174.813 CPU
seconds, peak 98.4 MiB. Five bounded transient process-snapshot retry records were
retained. Required forced workload termination remains a failure.

`ba8c1ce2b` removes redundant per-thread pinning of process-level map_files.
It reads/pins that shared view once per TGID, requires each task's file-backed
maps to equal the group snapshot, then rechecks every task and the group maps
and map_files set at the end. Every task fd/cwd/root/executable and namespace
is still inspected. Deferred reference alias projection uses all namespaces,
including an alias found only in a later nonleader. No file reference is exempted.
Existing alias and mapping-change refusal tests and all root controls PASS.
Full rerun nonce `c81954251e00e47092f30a93e273e8c0` uses this source.

## Passing rerun

**PASS** on `ba8c1ce2bd66d9805c7e77b10e444996e39cbaef`, nonce
`c81954251e00e47092f30a93e273e8c0`, InvocationID
`5c9617da630540c4a5c75f6b88665dd3`. All 256 operations completed; the 300 MiB
truncate case passed in 23.5 s. Client 1 completed 995/995 admissions with zero
ENOMEM records, other errors or dropped records; client 2 capture joined with
zero requests. Both clients exited and unmounted normally. Global task, mount,
fd, mapped-file and port retirement checks passed. Cleanup sealed 1034 inodes
and pruned this run's fresh stores. Independent root inspection confirmed stores
empty, root-owned mode 0700, with logs/evidence retained.

Parent elapsed 285.916 s; root observer CPU 105.507 s, peak 64.7 MiB. One
bounded retry resolved process exits during a snapshot. The preceding failure
used 174.813 CPU s over 328.555 s. This single comparison supports reduced
observer cost; it does not isolate every source of host/workload variance or
establish general performance acceptance. No workload deadline, polling interval,
resource limit or required check was relaxed.

All six live inventory controls PASS in both normal and optimized Python on the
exact root helper from this run (`scanner-root-final.log` and
`scanner-root-final-O.log`). The isolated VM was shut down after evidence
collection. An unrestricted read-only Tart check confirms the qualification VM
and efsgw stopped; efs1–efs3 are running and were not touched by this task.
Earlier sandboxed Tart output incorrectly reported every VM stopped because
of restricted process visibility. Running VMs alone do not establish soak
workload activity. This task issued no soak start/restart command.
The first three failed run stores remain retained for investigation; only the
passing run's stores were pruned. This result qualifies the merged source plus
these scanner fixes. It neither proves the original soak's ENOMEM cause nor
authorizes a soak restart. Broader external compiler/loader closure and general
host/performance qualification remain outside this isolated result.

Source archive SHA256: `f97e15db7c95e26fd42854a6aad48952dcef7b53ebfa3b39f02712cbc7c51c26`.
Source digest: `1274a16e75c75238866b00ef8a9fc7f0c381a571871ec15aff28651e0f166403`.
Build digest: `42a504c6f03e0a8c3d2e2ad329d677adf592670e9244ce8859a5989e945f174c`.

- efs-fuse: `5ce36fe4647e947858e82b5712b0797c507e3b81bb6cda2eef26c6ccbfbc04f0`
- efs-mgmt: `9785d25e0fe96a937d3c008e00193310147227fa70f1d531cfd3692ad77495f6`
- efsd: `d454523435ce61e561c8b59f9f339091c6ef2b2c2597d1c8921a1050cc1100ac`

Raw evidence archives (work directory above), SHA256:

- `scanner-evidence-d89ebe97460e8af228fa92ff8fe2e355.tar`: `c1b8d4ea0c0caa8736e2f8a9f70a317e0cdb47b3b0513f86a8243365792c3ff5`
- `scanner-evidence-9e571fbcdf97ce015d33a2d1b57dcb2d.tar`: `ba6bf9b2d6e61991b7170338ab939026fee9397a429e6f289b8f9a1691ce0a4e`
- `scanner-evidence-1f19fc7fd82ce66cdcdb9b4a55dd490a.tar`: `b892dac402a7cf4a337e03a0a407b71e250f33aeac60a894074bc69a1e021514`
- `scanner-evidence-c81954251e00e47092f30a93e273e8c0.tar`: `dbdfafad429eae21af97b0621eeb00cab82d21795dc1c791c884defdca822c10`

Final documentation checks PASS after regenerating the architecture pages;
the first stale-generation failure remains in `scanner-docs-final.txt`, with
passing rerun in `scanner-docs-final-r2.txt`. Canonical graph rebuild PASS,
13 graph tests PASS (91.107 s), all 2350 manifest input hashes match. Graph
contains 25906 nodes and 105684 edges; coverage gaps remain (partial protocol
parsing, symbol-less files, 3483 unresolved calls, 4/26 paraphrases reach the
owner within ten nodes). Logs: `scanner-graph-final.txt` and
`scanner-graph-tests-final.txt`. Product source/include/dependency trees and
all five reused admission contracts are byte-identical to merged `5cb5a9d2e`.
