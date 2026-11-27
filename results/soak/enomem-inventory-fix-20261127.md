# Root global inventory qualification — 2026-11-27

**PASS: root global inventory, real cgroup creation/readback, and live inventory
negative controls in the isolated Mac-hosted Linux VM. Full campaign NOTRUN.**
This resolves the two scanner failures in the [previous qualification](enomem-mac-vm-qualification-20261126.md).
K170 and natural ENOMEM reproduction remain separate; no soak restart or shared deployment.

## Tested source and change

Private branch `codex/launcher-local-qualification`, source `ca5bf8c0f818731bef98d8742a583ed8cb91484f`.
No EFS binary/build is involved: Python source plus the guest Python interpreter.
The integrated namespace projection and retirement contracts remain unchanged.

The scanner formerly treated hidepid in any service-private procfs mount as an
observer visibility failure. It now checks the observer's procfs view, while still
requiring readable process/namespace data and stable identities for every PID.
The second failure was requiring every reference mount to appear in its process's
own mount table. Inherited references and chroots violate that assumption. The
scanner now collects mount tables before resolving pinned reference metadata,
accounts for observed mounts globally, and checks the union of projected owner
aliases. An unobserved reference on the owner's filesystem still refuses proof.
A pinned reference on a different device cannot be owner data (e.g. memfd or an
inherited /dev/null). Path aliases remain conservatively reported as references.
No blanket missing-mount exemption, permission-error exemption, or deletion authority.

## Environment and exact reproduction

Same isolated Tart VM `efs-launcher-qual-20261126`, MAC `72:af:40:38:73:18`,
IP `192.168.2.15`, Fedora kernel `6.19.14-108.fc42.aarch64`, 4 vCPUs, 4 GiB RAM,
12 GB CoW root disk. No soak disk attached; existing VMs unchanged. Root observer
UID 0; unprivileged control UID 1000. Host boot/PID namespace identity is admitted
from this dedicated VM, not inferred as authority for an arbitrary container.
No EFS topology, transport, direct/buffered workload or client fixture was run.

Start only this VM with automatic pruning disabled:

```sh
TART_NO_AUTO_PRUNE=1 tart run --no-graphics --no-audio --no-clipboard --net-softnet-allow=0.0.0.0/0 efs-launcher-qual-20261126
```

Transfer `qualify_prerequisites.py`, `qualify_inventory.py`, `linux_backend.py`,
`containment.py`, `readiness.py`, and `namespace_proof.py` from
`scripts/evidence/enomem-admission/` into a new 0700 `/tmp/efs-launcher-vmqual-<nonce>`
in the isolated VM. Compare local and remote `sha256sum` before execution. In that
guest directory, run (root only for the observer/control probes):

```sh
nonce=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
sudo systemd-run --wait --pipe --unit="efs-diag-$nonce.service" \
  -p Type=exec -p Delegate=yes -p MemoryMax=3221225472 -p MemorySwapMax=0 \
  -p CPUQuota=200% -p RuntimeMaxSec=1200s -p TimeoutStopSec=45s \
  -p KillMode=control-group -p Restart=no --setenv=PYTHONDONTWRITEBYTECODE=1 \
  /usr/bin/python3 "$PWD/qualify_prerequisites.py" "$nonce"
sudo systemd-run --wait --pipe --collect --unit=efs-inventory-controls-20261127 \
  -p RuntimeMaxSec=60 -p MemoryMax=3221225472 -p CPUQuota=200% \
  -p KillMode=control-group --setenv=PYTHONDONTWRITEBYTECODE=1 \
  python3 "$PWD/qualify_inventory.py"
```

The user-unit comparison uses the previous page's temporary delegation override
and `systemd-run --user`. Its permission failure remains expected and recorded.
All SSH executions had a 60-second outer bound (75 seconds for live controls).
No workload retries. The controls create a fresh tiny text file under /tmp, hold
an owner FD, and use one direct child with a private mount namespace to bind/open/
detach that synthetic file. They reap the child and remove only the fresh fixture.
The detached bind is a negative control, not a cleanup fallback for EFS mounts.

## Results and limits

- Root prerequisite unit `efs-diag-9378224f1a21aa2223b2ce2849037f68.service`: exit 0;
  hierarchy PASS, complete=true, closure_proved=true, errors=[]; 96 ms elapsed,
  87 ms CPU, 9 MiB peak. CPU `200000 100000`, memory 3221225472, swap zero;
  hierarchy verifies pids.max 512 after creation (JSON shows the prior value).
- Unprivileged comparison: hierarchy PASS; inventory FAIL reading `/proc/1/ns/pid`.
- Live controls: clean global inventory PASS; held owner file detected PASS;
  detached owner mount refused PASS; post-control clean inventory PASS.
  Exit 0, 233 ms elapsed, 225 ms CPU, 13.1 MiB peak.
- All 86 local admission tests PASS under normal Python and `python3 -O`, including
  13 inventory regressions. New cases cover service-private versus observer hidepid,
  inherited cross-namespace aliases, and different-device pseudo-filesystems.
- Both root services retired: MainPID=0, ControlGroup empty, inactive/success.
  The isolated VM was shut down after testing; its disk remains retained.

Global inventory remains a bounded conservative snapshot, not a race-free deletion
capability. Unknown held namespaces, persistent namespace mounts, unreadable
processes, detached owner-device references and unstable process/mount snapshots
still refuse. This does not qualify full-client build/capture, runtime/input
identity, resource stress, partial-launch interruption, normal unmount, integrated
privileged observation, outer retirement or privileged synthetic-store cleanup.
The full launcher remains unqualified and the soak remains stopped.

## Retained evidence

Raw metadata/logs remain outside Git in
`/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/`.
The dated November 26 JSON/stderr evidence remains intact; the two undated
retirement convenience files were overwritten by this rerun, so their old hashes
are historical rather than currently verifiable. New dated retirement copies
are retained below. No preserved soak evidence was touched.

- `vm-prerequisites-receipt-20261127.json`: `ea79174c3a7dba72c497eb4b00cead6cc34f5848c64c3fc4b4a11ea9af6a0fb3`
- `vm-prerequisites-root-20261127.json`: `975479bf4a1c14762b6a228e75506f0c4863526608d40c85fc8f82ec641f7374`
- `vm-prerequisites-user-20261127.json`: `f7b6e430f647a4c9912c37b8c14f833ef1d04960b4d3205395cdf7224b8823c3`
- `vm-inventory-controls-20261127.txt`: `723e0807e69a4b8167176794323d644b238bf742ca8b8f8d965063f5aecc73a7`
- `vm-inventory-retirement-20261127.txt`: `beeb37de22822c3914a45af56356b7e1f24fef1c27c53c029fab15de06151a23`
- `vm-inventory-qualified-receipt-20261127.json`: `ef93127a41538c257ee04d174536996913bf95621cf1e83eb4e903770708ed1b`

Documentation checks PASS. Canonical graph rebuild and 13 regression tests PASS; known coverage gaps remain: partial protocol.h parse, 91 files without extracted symbols, 3109 unresolved calls, and 4/24 paraphrases reaching the owner within ten nodes. Generated graph/architecture outputs were verified then excluded from the private patch for regeneration at integration. The original parent chat was unavailable for delivery; this record and the patch are the handoff.
