# ENOMEM diagnostic campaign — local implementation

This is diagnostic tooling. The isolated root VM workflow, including real store
cleanup, passed on source `dcf251e05`; see the
[qualification report](../../../results/soak/symlink-cleanup-vm-20261127.md).
Review found omitted non-leader task and mapped-file references in that older
scanner. The strengthened task/mapping scanner now has [root VM qualification PASS](../../../results/soak/scanner-root-vm-20261127.md) on merged devel plus corrections at `ba8c1ce2b`, including live private-thread and closed-fd mapping controls, the full workload, retirement and cleanup. The earlier heap-growth, address-padding and workload-timeout failures remain recorded. The current devel integration receives
local compatibility checks separately;
the older VM receipt does not qualify newer product bytes. The original soak
remains stopped. `readiness.py` still returns `ADMISSION_REQUIRED` without
an explicit, separately validated grant; there is no automatic activation.

## Review and tests

From repository root, Python 3 and a native C compiler:

```sh
make test-enomem-diagnostic-local
python3 scripts/evidence/enomem-admission/readiness.py
```

The test target creates only local temporary fixtures. It does not invoke Linux
services, mount/unmount anything, signal unrelated processes, use root privileges,
or activate remote resources. Cleanup tests simulate ownership transitions;
real root cleanup is covered by the separate source-bound VM receipt. Test scripts and evidence are linked
from the repository testing guide. The Make target executes each script separately in normal and optimized mode. Native diagnostic limits remain
15-second compilation, 5-second native case, 30-second actual-owner suite.

[supervisor.py](supervisor.py) offers `--review MANIFEST` for pure validation and
reviewable argv. It never invokes systemd-run or SSH. `--owned-unit` is an internal
entry point that requires a separately admitted existing Linux unit, a fresh exact
grant, complete input identity and host inventory. A held reservation is not a
grant. There is no automatic activation command in this package.

## Build, hierarchy and workload

[campaign_contract.py](campaign_contract.py) defines the integrated fixed plan.
[campaign.py](campaign.py) consumes that contract and pins the plan in the grant. It assembles
three loopback TCP nodes, two foreground clients, a two-job build, one four-worker
workload and one unchanged `truncate_big_o_trunc_honest` case. All services run
inside the owner unit's 2 CPU / 3 GiB / 1200-second envelope. The hierarchy has
three 512 MiB node leaves, two 250 MiB client leaves, and supervisor/build/workload
leaves. Build/input/source/stores/logs/evidence are all included in the 6 GiB
allocated-byte guard. Root metadata is charged too. No old 2 GiB / one-mount
launcher is imported or activated.

[containment.py](containment.py) and [linux_backend.py](linux_backend.py) provide
pinned ownership, stopped-child-before-exec attachment, pidfd signalling and
hierarchy checks. [linux_campaign.py](linux_campaign.py) connects them to the
fixed build/run lifecycle. A fresh root named `efs-enomem-<nonce>` must initially
contain only `source` and `input`; an existing owner record cannot be adopted.
The active supervisor is moved into its leaf before enabling child controllers.
Runtime properties and invocation identity are rechecked, and only known role
subtrees can be killed. Partial starts are included in shutdown even without a
successfully recorded process handle.

[artifacts.py](artifacts.py) verifies the entire exported source tree, including
imported project helpers and executable mode bits, then stages a private build.
The diagnostic generator is applied only to this copy. A noncircular build-input
digest binds source, external tool/runtime file identities, argv and environment;
source/output hashes and final binary hashes are recorded separately. Complete
external runtime/loader closure is an independent Linux qualification gate,
not something inferred from a short executable list. Frozen source is never used
as a writable Python bytecode cache.

Grant expiry is rechecked after preflight, before ownership writes. Lease and
inherited deadline checks run before ownership and hierarchy writes, every process start, and during source
copying, and throughout build/workload polling. Kernel enforcement must still be
qualified; Python checks do not replace it. Readiness polling is bounded and does
not retry failed workloads. Read-only topology probes require exactly three-node
voters before clients start. [workload.py](workload.py) keeps original bounds:
64 sequence slots per each of four workers, 45-second operation wrappers, a
20-second overlap delay, 190-second truncate wrapper, 240-second workload. The
underlying truncate case's 180-second deadline is unchanged. Final success needs
all 256 operation results, `ok=true`/cleanup success, and exactly one PASS TSV row
for the original case. Exit zero alone is not acceptance. The existing honest
truncate test can accept its documented EIO/EBUSY refusal semantics; a PASS is
not proof that no EBUSY occurred. No raw payload is part of capture output.

## Producer capture

[discriminator.py](discriminator.py), [terminal.h](terminal.h) and
[capture.h](capture.h) are the bounded diagnostic mechanism already integrated
into devel. BUSY traffic cannot exhaust terminal ENOMEM storage. Diagnostic source
copies bind startup nonce, producer instance, source/build manifest digests,
process-start identity and PID, then export after the FUSE loop returns. The
writer client must report nonzero admission observations. Both clients must exit
cleanly before pinned-inode capture files are accepted. The reader rejects loss,
unfinished requests, malformed output, changed identities or replaced paths.

A process-start digest is SHA256 of compact sorted JSON containing boot ID, PID,
PID namespace link text and procfs start ticks. The stopped-child handshake records
it before exec. Native controls test binding; the historical full-client Linux
run is source-bound to the qualification report. The separate EBUSY parser is not a duplicate launcher; its producer hookup
and per-syscall phase attribution remain NOTRUN. No aggregate counters imply a
natural failure cause.

## Shutdown, global proof and cleanup

The controller stops workload/build descendants, normally unmounts clients while
nodes remain alive, verifies client exit/capture, then stops all owned role
subtrees. Unknown or replaced mounts are retained; no lazy or forced unmount
fallback exists. Forced child shutdown remains a failure even if all processes
are eventually gone. A revoked write lease never prevents owned cleanup.

The inner controller rejects the former boolean-only closure shortcut. The inner
supervisor returns `PENDING_OUTER_RETIREMENT`, never final PASS, when
workload/capture/shutdown succeeded. [outer_retirement.py](outer_retirement.py)
collects facts after that supervisor exits; [retirement.py](retirement.py) verifies
unit/invocation/cgroup identity, MainPID zero, empty descendants, owner inode,
ports, allocation and global reference absence. A final result binds the outer
receipt back to the same inner nonce/invocation and cannot erase any earlier
failure. Inactive or failed unit state alone is insufficient.

[namespace_proof.py](namespace_proof.py) maps filesystem-root aliases in every
observed mount namespace. The scanner requires independently admitted host boot
and PID namespace identity, rejects hidden/incomplete procfs, unknown held mount
namespaces and persistent nsfs mounts, and checks actual reference mount IDs so
detached mounts do not disappear from proof. Enumeration keeps its own procfs
FD iterator open; every task has stable identity/namespace checks. Task maps
must match the PID-level maps/map_files view with complete stable range coverage.
Missing permissions or racing tasks/mappings refuse proof. Only the
collector's exact pinned root/sealed-store directory handles can be exempted,
never data-file handles. These are conservative snapshots, not deletion authority.

[pinned_cleanup.py](pinned_cleanup.py) is a separate, unactivated root-only helper
for NEW synthetic stores. It refuses privileged fixtures, non-fresh nonce roots,
unverified owner records, non-root/sticky parents, hardlinks, special files, mount
crossings, replacement entries, or absent closure. Symlink inodes are checked
with lstat and unlinked without opening or changing their targets. It seals the owner root and
stores as root-only, then requires a **second** global closure proof. This removes
the fixture UID's ability to replace names after proof. Directory-relative
openat2 operations never cross mounts. Only literal `stores` children are removed;
owner/evidence/source/build paths are not traversed for deletion. The empty stores
directory is retained and evidence access restored after deletion. A failed proof
leaves sealed data for parent review. Root/admin actors are trusted. The helper
inherits the campaign deadline and adds no runtime allowance (maximum 30 seconds
within remaining time). The strengthened inventory and root cleanup passed on the source recorded in
[the root VM report](../../../results/soak/scanner-root-vm-20261127.md). Each new run still requires
explicit host and resource admission. Preserved soak trees are ineligible.

## Remaining admission gates

The source-bound root VM report covers the full-client build/capture, task and
mapping inventory, normal unmount, retirement and real store cleanup. Earlier
reports record interruption and kernel-limit controls on their own sources;
current-source reruns are recorded separately. Complete external runtime/input
identity and admission of each new host remain separate requirements. A static
readiness command reports evidence and prerequisites; it never issues a grant.
No remote activation, resource change, push, soak restart or preserved-evidence
pruning follows automatically from qualification success.

## Integrated contract reuse — 2026-11-25

The private adapters use the exact contracts integrated at `1f6578d58`, unchanged
on shared devel `49b09516c`: readiness, campaign plan/runtime, namespace projection,
retirement and [workload_result.py](workload_result.py). No private plan, runtime or
result-validator implementation remains. [Local adapter evidence](../../../results/soak/enomem-adapter-reuse-20261125.md)
records compatibility and admission/retirement failure controls. K170 has a separate
natural IOR ENOMEM reproduction and remains OPEN/alpha-blocking; this launcher has
no natural reproduction evidence and does not establish the old soak cause.

## Actual ORCD prerequisite result — 2026-11-26

[qualify_prerequisites.py](qualify_prerequisites.py) reached the real Linux adapter
on node9900 and refused missing CPU delegation. Host PID namespace visibility also
failed. See [qualification evidence](../../../results/soak/enomem-orcd-qualification-20261126.md).
Full campaign remains NOTRUN; local controls do not override this environment failure.

[Local Mac-hosted Linux qualification](../../../results/soak/enomem-mac-vm-qualification-20261126.md): real hierarchy creation/readback PASS after temporary guest delegation; global inventory FAIL even as root. Full launcher remains unqualified.

[2026-11-27 inventory fix and root VM qualification](../../../results/soak/enomem-inventory-fix-20261127.md): root global inventory and live held-file/detached-mount controls PASS. Unprivileged observation still refuses; full launcher remains unqualified.

## Full Mac-hosted VM test — 2026-11-27

[End-to-end evidence](../../../results/soak/enomem-launcher-vm-20261127.md): full build, three servers, two mounts and 256 operations ran. The truncate case returned ENOMEM from dirty-cache flush; both captures were complete and shutdown/root retirement passed. SIGTERM, real CPU/OOM and separate five-inode privileged cleanup controls also passed. Full acceptance remains blocked by workload FAIL; actual failed stores are retained. The qualification VM is stopped and the soak is untouched. This newer result supersedes earlier NOTRUN statements only for the explicitly tested surfaces.
