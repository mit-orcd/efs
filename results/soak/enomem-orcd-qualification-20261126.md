# ENOMEM launcher ORCD qualification — 2026-11-26

## Verdict and scope

**FAIL: host prerequisites. Full launcher qualification remains blocked.**
The real Linux adapter refuses unavailable CPU delegation. Host-global namespace
proof is also unavailable to the test UID. No build, EFS node, mounted workload,
privileged cleanup, or soak restart was attempted. K170 remains a separate owner
and evidence stream; this does not reproduce or resolve its natural ENOMEM or the
old stopped-soak failure. Stopped outcome remains unchanged.

User authorized any ORCD host for the isolated qualification, following the stated
20-minute / 2 CPU / 3 GiB / 6 GiB maximum envelope. This did not authorize changing
shared host delegation or running privileged cleanup. The original parent chat
was unavailable; no admission from that chat was invented.

## Exact source and environment

Probe source commit: `56dd07bdaf57ba704dedb15f3227c3aa1cce3557`, based on private launcher `ba112b9a92978472b1b345091e32446f42219cfa`.
Executed the committed `scripts/evidence/enomem-admission/qualify_prerequisites.py`
plus unchanged `linux_backend.py`, `containment.py`, `readiness.py` and
`namespace_proof.py`. All five remote SHA256 values matched before execution.
The source manifest and archive SHA256 are in the external input receipt.
No EFS binaries were built or run; this is Python plus the real Linux cgroup adapter.

Host node9900, kernel `5.14.0-687.39.1.el9_8.x86_64`, UID 246111, systemd user
manager. Source directory `/tmp/efs-launcher-qual-cf4685d9542db6d881a1ee1617ae7db1`.
Nonce unit `efs-diag-cf4685d9542db6d881a1ee1617ae7db1.service`.
Other EFS work was active on node9900 and fstor007; no processes, ports, stores,
mounts or resources belonging to those runs were touched. The probe was a tiny
precondition check, not an exclusive campaign. No transport, fixture or server
quota was exercised. Files and failure evidence were retained; no payload exists.

## Reproduction

Requires a currently authorized ORCD slot, the existing shared SSH connection,
Python 3, systemd user services and cgroup v2. Follow
[host access](../../docs/how-it-works/test-hosts.md); never open a new shared login
or respond to authentication prompts. Export the five files above from the exact
commit, transfer into a fresh mode-0700 `/tmp/efs-launcher-qual-<nonce>` directory,
and compare all five SHA256 values before invoking the probe. No code may be
changed to bypass a failing prerequisite.

Use a fresh 32-character hexadecimal nonce and corresponding source directory:

```sh
systemd-run --user --wait --pipe --unit=efs-diag-${nonce}.service   -p Type=exec -p Delegate=yes -p MemoryMax=3221225472 -p MemorySwapMax=0   -p CPUQuota=200% -p RuntimeMaxSec=1200s -p TimeoutStopSec=45s   -p KillMode=control-group -p Restart=no   --setenv=PYTHONDONTWRITEBYTECODE=1   /usr/bin/python3 "${source}/qualify_prerequisites.py" "$nonce"
```

The probe validates its exact cgroup basename, creates only its supervisor leaf,
moves itself there, and invokes `Hierarchy.create/verify`. It attempts read-only
host identity/inventory. Inventory has the existing five-second internal bound;
remote commands had a 60-second outer wrapper. Expected output is structured JSON;
exit 0 means these prerequisites passed, **not** full campaign qualification.
Exit 1 retains a failing gate. Never relax the controller or visibility requirements.
Inspect only the nonce unit after exit with `systemctl --user show`, recording
MainPID, active state, invocation and cgroup. Do not prune stores based on this probe.

## Observations

- All three allowed ORCD hosts inspected (node9900, node9901, fstor007) expose only
  `memory pids` at the test user's cgroup. Host-level CPU controllers exist.
- Actual node9900 unit: `cgroup.controllers=memory pids`; `cpu.max` absent.
  `Hierarchy.create()` refused with `controllers unavailable` before any build.
- systemd reports `CPUQuotaPerSecUSec=2s` despite the missing kernel CPU controller.
  A configured property is therefore not proof of CPU enforcement.
- Reading `/proc/1/ns/pid` failed with PermissionError. The unprivileged observer
  cannot provide the independently verified host-global proof required by this launcher.
- `memory.max=3221225472`, `memory.swap.max=0`; no memory stress or enforcement
  test was attempted. `pids.max=2469784` remained unchanged because setup refused.
- Unit exit status 1, service runtime 28 ms, CPU 27 ms, peak memory 2.5 MiB.
- Post-exit observation: MainPID 0, failed/exit-code, empty ControlGroup,
  nonce cgroup removed, invocation `fee6f30c5a9b4ebabb34b2ebf6e84932`.
  This proves local probe retirement, not global reference closure.

The environment must first provide CPU delegation to the user service and an
independently admitted privileged observer (or another complete verified visibility
mechanism). Shared delegation changes and privileged cleanup require explicit
administrative authorization. Full-client build/capture, kernel limit stress,
interruption/normal unmount, independent outer retirement and root cleanup remain
NOTRUN. Preserve these failures rather than marking qualification complete.

## External receipts

Metadata-only receipts are under this chat's `work/` directory, outside Git:

- `orcd-prerequisites-inputs-20261126.json`: `523ba6d62ae15b9f68a1dc3d7ccc8a10f4497367be1281a6971291aa018c4124`
- `orcd-prerequisites-run-20261126.json`: `3ad38613216e890392192973d203bc784c2ea571f5333522a8993c0ed3d5e250`
- `orcd-prerequisites-stdout-20261126.json`: `f1ffaf097153176761c6aae74b1adb3c1f6700840221601cce976f5ce51a0f7b`
- `orcd-prerequisites-stderr-20261126.txt`: `c13cf21afe86554a3723a2e80ebe3aabc53c79f7c6f068e3c675ddb69b47e3f6`
- `orcd-prerequisites-retirement-20261126.txt`: `9bcb72b452b98e74329bf23474d10479f046d0b953fcd204195cf27010dd5f18`
- `orcd-node9900-prerequisites-20261126.txt`: `50079db311ff1b40ff487e5cea7e1a7e717bf2507836a2548ca334f5d1c56636`
- `orcd-node9901-prerequisites-20261126.txt`: `079cda005d5326c989c2345426007dace124850e5eb5619f371865517f8eaf55`
