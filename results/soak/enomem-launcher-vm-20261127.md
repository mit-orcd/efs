# Isolated VM launcher qualification — 2026-11-27

**Workload FAIL: real ENOMEM during dirty-cache flush. Build/capture, normal unmount, root retirement, interruption, kernel limits and separate synthetic cleanup controls PASS. Full launcher acceptance remains blocked.** The prior root inventory prerequisite PASS
is recorded in [the inventory report](enomem-inventory-fix-20261127.md).
This page records launcher testing, not a natural ENOMEM reproduction or K170 closure.
The original soak and its data remain untouched.

## Source and test host

Private branch `codex/launcher-local-qualification`. The completed full run used
`4ec278de5f1113fdf07d1ffb233f0098f495112b`; 415 exported source files were compared
byte-for-byte before execution. Their archive SHA256 is
`9047fb993beac4599b98dd787d8e50a48f02c4a9d507d2c5fe30a5c504601aeb`.
The integrated readiness, campaign plan, namespace projection, retirement and
workload-result contracts are reused unchanged.

Tart guest `efs-launcher-qual-20261126` on the Mac: Fedora 42, aarch64 kernel
6.19.14-108.fc42.aarch64, 4 virtual CPUs, 4 GiB RAM, 12 GB CoW boot disk,
MAC 72:af:40:38:73:18, IP 192.168.2.15. No soak disk is attached. The root parent
runs under UID 0; make, three efsd servers and two efs-fuse clients run under
UID 1000. TCP endpoints are 127.0.0.1:24681–24683; discovery is disabled. Each
node has a 2 GiB logical store quota. The workload uses normal POSIX I/O through
FUSE, not a direct-I/O benchmark: four workers each run 64 fixed operations,
plus a 300 MiB truncate/O_TRUNC case. The workload deadline remains 240 seconds.

The test service has 200% CPU, 3 GiB memory, swap disabled, 512 tasks and a
1200-second runtime limit. Server cgroups have 512 MiB each; client cgroups have
250 MiB each. Total input/source/build/stores/log/evidence allocation is checked
against 6 GiB. The separate root observer has a 512 MiB/100% CPU/1300-second
systemd envelope and does not execute the EFS workload.

## Changes found by running it

- A fixed-root Unix socket connects the unprivileged supervisor to a root-owned
  inventory service. SO_PEERCRED, nonce, root inode and host identity bind each
  request; there is no command execution, arbitrary path or deletion request API.
- The root helper freezes only the admitted test cgroups. It freezes callers,
  then clients, then servers, then the supervisor, and thaws in reverse order.
  Process and allocated-block scans are taken together. Changed procfs snapshots
  are reread at most three times within six seconds; failed attempts are retained.
  Every thaw is attempted even if another thaw fails.
- The scanner distinguishes single-thread zombies with no descriptors and
  PF_KTHREAD workers from live userspace tasks. New unrelated userspace processes
  still stop the run. Two exact root-owned OS cgroups are explicitly in the grant:
  systemd-udevd.service/udev and systemd-userdbd.service. They are never inferred
  from process names or a broad system.slice exemption.
- Known FUSE references use kernel mount metadata. Unknown reference devices use
  statx with AT_EMPTY_PATH, AT_STATX_DONT_SYNC and no requested file attributes,
  avoiding a getattr request into a frozen FUSE daemon. Detached owner-device
  references remain failures.
- Shared-propagation mount copies are accepted while running only when their
  FUSE device and admitted mountpoint match. Post-exit proof still requires every
  copy to disappear across all observed namespaces.
- Workload/build descendants are stopped before normal unmount. Required SIGKILL
  remains a failure, even if the tree later retires cleanly. No lazy/forced unmount.
- The parent keeps systemd-run's bus reference while checking the exited service,
  retaining the exact InvocationID. It checks processes, mounts, references,
  allocated blocks and TCP listener availability before cleanup. TIME_WAIT alone
  is not treated as a surviving listener: bind with SO_REUSEADDR plus listen is
  required on each reserved port.
- Full snapshot polling during build/workload waits is two seconds. The earlier
  50 ms loop spent most of the run scanning/frozen and badly perturbed the test.
  Workload size, deadlines, CPU/memory limits and operation semantics were not relaxed.

Kernel references: [exit resource release ordering](https://raw.githubusercontent.com/torvalds/linux/v6.19/kernel/exit.c),
[FUSE cached statx behavior](https://raw.githubusercontent.com/torvalds/linux/v6.19/fs/fuse/dir.c),
[statx UAPI layout](https://raw.githubusercontent.com/torvalds/linux/v6.19/include/uapi/linux/stat.h).

## Reproduction

Use only a disposable root-accessible Linux VM with cgroup v2, systemd user
services, make, gcc, libibverbs-devel, fuse3-devel >= 3.12 and Python 3. The
November 26 page documents this guest's temporary CPU/memory/pids delegation.
NetworkManager-dispatcher was runtime-masked and scheduled maintenance timers
were stopped in this isolated VM to keep unrelated jobs out of the process
baseline. These changes do not apply to shared ORCD hosts or soak VMs.

Export Makefile, src, include, deps, scripts/soak, tests/posix,
scripts/evidence/enomem-admission and
scripts/evidence/cgroup-budget/store_inspection.py from the source commit into
`/var/tmp/efs-enomem-<32-hex-nonce>/source`. Create a sibling input directory;
the owner root must belong to UID 1000 with mode 0700. Copy the admission Python
files plus store_inspection.py into a separate root-owned 0755 helper directory,
with root-owned 0644 files. Compare source hashes. Never stage a shared checkout
or an existing data tree.

In the guest, run the root-owned helper under its separate envelope:

```sh
sudo systemd-run --wait --pipe --unit="efs-qual-parent-$nonce" \
  -p RuntimeMaxSec=1300 -p MemoryMax=512M -p CPUQuota=100% \
  --setenv=PYTHONDONTWRITEBYTECODE=1 \
  python3 "$helper/qualify_campaign.py" "$root" 1000 normal
```

The committed parent creates the exact user unit, freezes the host baseline and
renews the short write lease. It retains raw results under `/run/efs-enomem-$nonce`
and the fixture's logs/evidence/input directories. Copy these small records out
before shutdown. `interrupt-build` and `interrupt-client1` select explicit SIGTERM
controls; they must retain workload FAIL while reporting clean outer retirement.
The normal run may call cleanup_stores only after successful independent proof and workload PASS. `cleanup-control` interrupts a build before any EFS process starts, creates one fresh synthetic store file, and tests the same cleanup helper with two new proofs.
Cleanup seals and removes only fresh synthetic stores, keeping all evidence.

`qualify_limits.py NONCE` runs separately inside a nonce-named delegated unit with
the same aggregate limits and OOMPolicy=continue. It deliberately exceeds only
the 250 MiB client child limit and checks oom_kill, then runs four CPU workers for
three seconds and checks cgroup throttling. It does not start EFS or touch stores.

## Results

### Complete workload and actual ENOMEM

Source `4ec278de5f1113fdf07d1ffb233f0098f495112b`, nonce
`5351a4ca658ba48f36a71544a5a51657`, service invocation
`837d5fce6560430897106f841a480383`: 237.224 seconds elapsed. Root observer used
28.569 CPU seconds, down from 172.754 seconds in the earlier 50 ms polling run.

- Full Linux build PASS; all three servers and both clients started.
- All 256 fixed operations completed. The truncate/O_TRUNC case failed with
  `OSError: [Errno 12] Cannot allocate memory` while `_write_big` was writing the initial 300 MiB file (`posix_suite.py:463`), before the O_TRUNC call; workload exit was 1. This remains
  **FAIL**, not an accepted workload or a retry-success claim.
- Client 1 capture PASS: joined=1, requests=finished=843, retained=total=1,
  dropped=0, other_errors=0. The event is request 513, size 1048528, inode 4305,
  stage=2, site=0, cause=-2 (`EFS_ERR_NOMEM`), terminal rc=-12 (`ENOMEM`).
  Instrumentation locates the error at `efs_dcache_flush_pressure_ino` in the
  append pressure path; it does not identify the underlying failed allocation.
  Client 2 was read-only for admission: requests=finished=0, complete joined capture.
- Both clients exited through normal unmount. Root independently verified the
  exact unit/invocation, MainPID=0, empty cgroup, no owner mounts/references,
  free listener ports and allocation within the bound: `RETIRED_RETAINED`.
- No fault-return injection was enabled. This is evidence from the bounded,
  instrumented synthetic workload; the receipt deliberately retains
  natural_reproduction=false. No original-soak attribution or K170 closure.
- The failed run's stores remain in the stopped VM at
  `/var/tmp/efs-enomem-5351a4ca658ba48f36a71544a5a51657/stores`, retained for the open
  ENOMEM investigation. They were not pruned or used for the cleanup control.

Build digest: `5e188b545fab42153a0c2d6c148f4a071312137a815363a842c1fa99e291cd18`.
Exported source digest: `9fd2d351fe4f54fdfd3e345d2424784f3403901b7aff7a61c3487cf2f6e23373`.

| ELF | SHA256 |
| --- | --- |
| efsd | b4a314eec30703217ab1b7b536f2e5bf9829026a437baa166106baee3d53b9b4 |
| efs-fuse | 3edc0bd866df7ad9ecc4212eabbe4cb237e125f3cbfb8319ce936c63ce24f288 |
| efs-mgmt | 727e5bc7db8b930b0497f481b62787e3d9ef4e859be7c595d25dccd13c9c2001 |

### Independent controls

The final controls used source `d7f7dee31` (the resource control script itself is
unchanged from `d05fd5084`). Each was a separate fresh nonce, not a restart of the
failed workload. All source, command and owner identities remain in the receipts.

| Control | Result | Evidence |
| --- | --- | --- |
| SIGTERM after client 1 mounted | PASS | nonce cb17dbb100a80482fa144a642558468f; 39.782 s; no client 2/workload start; normal unmount, clean outer retirement; workload FAIL preserved |
| SIGTERM during build plus fresh-store cleanup | PASS | nonce ca2fab835b7e24cc2c0abcb4bf77cab9; 5.688 s; no EFS process started; descendants killed before retirement; five sealed inodes; empty root-owned 0700 stores directory retained |
| Child memory limit | PASS | nonce 49d1ab417cf25072a94bcc6926fbf059; 250 MiB limit, swap 0; exit -9, oom_kill 0→2, oom_group_kill 0→1 |
| Aggregate CPU quota | PASS | same resource unit; four workers for three seconds; cpu.max 200000 100000; nr_throttled 0→30 |

The SIGTERM controls return an outer control PASS while keeping the interrupted
workload verdict FAIL. Cleanup is not allowed to erase a workload failure.
The memory/CPU service ran for 3.309 seconds, used 6.213 CPU seconds and peaked at
259.2 MiB including its supervisor. No OOM was induced outside its child cgroup.

### Earlier failures retained

Earlier candidate runs failed on compiler PID churn, service-private namespaces,
a zombie compiler, new kernel workers, newly started NetworkManager/userdb/udev
helpers, propagated FUSE mounts, freeze order, descendant shutdown and changing
allocation snapshots. Each ran with a fresh nonce; logs and exported source
archives remain outside Git under this chat's work directory. No earlier failure
is overwritten by a later result. The first SIGTERM control (67c378ff...) stopped
correctly but refused an incomplete outer snapshot; the bounded full-snapshot
retry fixed that collection failure, without treating missing observations as PASS.

Final pre-shutdown inspection found **no remaining test processes** and one stale
mount from the earlier failed freeze-order run, nonce
`6a1bbecad5b52a2059e278e09b4af998`. Its unproven mount was not adopted, lazily
unmounted or forcibly unmounted. It remained until the isolated VM was shut down.
The final full-run and final SIGTERM receipts independently show no mounts for
their own roots. Tart then reported the qualification VM stopped. Original VM
states and the stopped soak were unchanged.

## Limits and remaining gates

This is not a full acceptance PASS: the fixed workload returned ENOMEM. The next
filesystem investigation has a complete terminal trace for the dirty-cache flush
path. It should be handed to the existing owner; this patch does not change EFS
allocation/retry behavior or claim the original soak's cause.

A successful full workload followed by cleanup of its actual EFS stores remains
NOTRUN. Live cleanup here exercised the privileged seal/openat2/two-proof path on
five new synthetic inodes. The frozen input manifest pins all exported project
files, named tools and their ldd-resolved libraries; a complete independent census
of every compiler header, Python runtime module and system configuration file is
not certified. Cross-host admission/deployment is not qualified. Procfs scans are
bounded conservative snapshots, not a general race-free deletion capability.

## Evidence retention

Small logs, manifests, captures and result JSON were copied to
`/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/` before guest
shutdown. Raw stores/builds were not copied into Git. Guest stores and source/build
trees remain retained while this ENOMEM investigation is open. The stopped VM's
disk was not pruned. The three selected evidence archives contain owner/input/
logs/evidence only, not store payloads or build trees.


- `launcher-evidence-5351a4ca658ba48f36a71544a5a51657.tar`: `be29aa9a51b52e9ffad235ba1de2d0d0f71d4b4749866bab4cf0d0ad8016a27a`
- `launcher-evidence-cb17dbb100a80482fa144a642558468f.tar`: `04655ac974d531a26a4db6295a7fa5fbf757215c803eb0032699fd4c83ff9259`
- `launcher-evidence-ca2fab835b7e24cc2c0abcb4bf77cab9.tar`: `006923b299e75837b754515efe0ee6f92a9831cbb1c9c720213773e43039b1e2`
- `launcher-limits-20261127.txt`: `cec6c8b90949a7804cb63b76a52b7eca13f39347de4fc3e3adda6b92a5b42bcc`
- `launcher-limits-20261127.json`: `516d2817f21e9e1a34064ac575040ea31412735015cc236848fb42988e2af910`
- `launcher-vm-final-inventory-20261127.json`: `a900480a759e540d0558a94944d7e23fee1fc85940b3d387a999de604fe85fe4`

The original parent chat was unavailable when the handoff was attempted. This report and the private patch are the review handoff; no message was delivered to another chat.

## Local validation

All 96 admission tests PASS normally and under `python3 -O`; documentation checks
PASS. Canonical graph rebuild and all 13 graph regressions PASS. Known graph
coverage gaps remain: partial protocol.h parsing, 91 files without extracted
symbols, 3127 unresolved calls, and 4/24 paraphrases finding their owner within
ten nodes. Generated graph/architecture outputs were verified, then excluded
from the private patch for regeneration when integrated. These checks do not
turn the workload's ENOMEM into a passing result.
