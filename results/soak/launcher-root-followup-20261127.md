# Launcher root qualification follow-up — 2026-11-27

**Ordinary workload, root retirement, store cleanup, SIGTERM and kernel-limit
controls PASS on the source revisions below. Complete external-input identity
remains OPEN. Tracing changes are private and do not authorize execution or a
soak restart.** Earlier failed runs remain evidence, not superseded PASS claims.

## Hosts and bounds

The user authorized orderly shutdown of efs1, efs2 and efs3 and creation of a
larger temporary root-testing VM. Their disks were preserved; all three and
efsgw are stopped. The separate Tart guest `efs-root-qual-20261127` remains
running on the Mac: Fedora 42, aarch64 6.19.14-108.fc42.aarch64, 4 vCPU, 8 GiB
RAM, 40 GB virtual disk, approximately 31 GiB initially free after XFS growth.
It was cloned from the stopped isolated qualifier, not a soak VM.
Root tests use UID 0; workload services use UID 1000. No soak is active.

Ordinary qualification retains the existing contracts: 3 GiB/200% CPU owner,
512 MiB/100% CPU root observer, 1200-second owner runtime, 240-second workload,
6 GiB allocated-file ceiling, three loopback TCP servers and two FUSE clients,
2 GiB logical quota per server, four workers with 64 operations each and a
300 MiB truncate case. Scanner/broker deadlines were not relaxed.

## Source-bound results

- On merged `0fc2c074850a85c935fc23b6835de49552aa0215`, efs1/2/3 each passed root
  inventory controls in normal and optimized Python and CPU-throttle/250 MiB
  child-OOM controls before shutdown. Their 2 GiB RAM and roughly 5 GiB free
  disk could not admit the full fixture; it was moved to the larger VM.
- On `95bad924c`, SIGTERM during build (nonce
  `1e7685765cb10b670719a9ea4da3082f`) and after client1 start (nonce
  `5f2f75978f1c8aed29b68227335ebea9`) passed interruption/outer-retirement
  checks. The interrupted inner workloads correctly remain FAIL.
- On `169b5f4dba2e818809675ba17bfafc05d39020b3`, ordinary full workload and
  retirement PASS, nonce `ab9607d24d9ad8767fb51192e9ac683d`, invocation
  `fb36ab8bedd241d682505431563c0538`. Cleanup sealed/pruned 1027 store inodes;
  evidence remained. All 418 exported source files compare byte-for-byte with
  that commit; export SHA256
  `d7c01d7a5d0bf9586b8d2fffc2737e87cce2ddac80e0c5958a6bddfbfd8fab5b`.
  Elapsed 296.596 seconds; root observer 111.832 CPU seconds
  and about 70 MiB. Three bounded snapshot retry records resolved. This run
  does **not** prove complete external-input identity.
- On `4f8043848`, kernel discovery fixture nonce
  `e9c5c3ee42b66217956eda7e33de937f` captured 581 events with matching counter,
  no observer diagnostics and two independently bound live cgroups. Both
  fixture processes completed. Its separate observer configuration is
  1 GiB/100% CPU/90 seconds; the pre-shutdown metric sample was 129536000 bytes
  memory peak and 2131319000 ns CPU. This is a small fixture, not full-workload
  overhead qualification. It exercises inherited/transferred descriptors,
  dup, file-backed mmap after close, child exec and unlinked generated files.
  Assessment **REFUSED** `/memfd:sd-executor-state (deleted)`. No exception
  exists for that object, and there is no accepted full traced run.

The readiness text now uses `ADMISSION_REQUIRED` with execution disabled;
completed source-bound qualification is not mislabeled NOTRUN. Remaining
identity and fresh per-execution admission requirements remain explicit.

## Reproduction and retained evidence

Use the staging and ordinary/SIGTERM commands in
[the original VM method](enomem-launcher-vm-20261127.md#reproduction), exporting
one exact source revision into fresh nonce-owned paths. Never use soak stores.
For the discovery fixture, stage `kernel_input_trace.py`, `external_inputs.py`,
`readiness.py`, `kernel_input_fixture.py` as `fixture.py`, and
`qualify_kernel_input_fixture.py` in a fresh root-owned 0755 directory
`/var/tmp/efs-kernel-fixture-$nonce`. Create a 4096-byte file named `input`
containing only byte `x`, and generate `probe.bt` with `program(nonce)` from
`kernel_input_trace`. Run as root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 "$root/qualify_kernel_input_fixture.py" "$root" "$nonce"
```

Prerequisites include bpftrace 0.23.5, matching kernel BTF/hooks, systemd user
services and CPU/memory/pids delegation for UID 1000. The script stops only its
nonce-specific fixture units and observer; retain its logs and manifests.
A stopped observer may already have been collected by systemd, producing a
final `Unit not loaded` stop message; this is not an input-coverage PASS.

Raw captures are outside Git under
`/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/`:

- `scanner-evidence-ab9607d24d9ad8767fb51192e9ac683d.tar`, SHA256
  `ecbc49e64d9e7b3f987c8809c183f43d5ebcf5c5a79447788c09b29658c1ac67`.
- `kernel-fixture-e9c5c3ee42b66217956eda7e33de937f.tar`, SHA256
  `064fd4f40fef31cfa16489c244f672e6acf5b5a70c245199459febfb3dd4e137`.
- `efs{1,2,3}-controls.json` and corresponding inventory/limits logs;
  `scanner-evidence-1e7685765cb10b670719a9ea4da3082f.tar` and
  `scanner-evidence-5f2f75978f1c8aed29b68227335ebea9.tar` retain interruption evidence.

## Failure and corrected-rerun ledger

All paths below are relative to the absolute `work/` evidence directory above.
`P` and `K` identifiers identify rows, not passing qualification stages. A
successor is the next corrective attempt, not retroactive acceptance of a failure.
The archive SHA256 pins the retained source bytes, including dirty candidates.
No new runtime run was made for this documentation review.

| ID | Full nonce | Exact source/export identity | Artifacts | Outcome | Successor |
| --- | --- | --- | --- | --- | --- |
| P1 | `bda8091166c496421148f770dbeb83c2` | `6b3ab87ff34249d73aed52ebf9fd3dd69eb83951` (every archived member verified against commit); archive SHA256 `03a88f757c712cf14b76cffb8a614bed628f0f4b85c2906ffce5cf4b2b3cba8f` | `launcher-full-bda8091166c496421148f770dbeb83c2.{tar,json,log}` | FAIL: ELOOP resolving Python symlink | P2 |
| P2 | `3c5e30660ca4aae559c4479a6ea7ac85` | `38b392b3c75ab09c3c0536b3fc3f95006095cb2f` (every archived member verified against commit); archive SHA256 `f5b45b01fe7c2b074c3dc842bfce6399d5565c34a26fe816ea027a50ffe85af4` | `launcher-full-3c5e30660ca4aae559c4479a6ea7ac85.{tar,json,log}` | FAIL: process baseline changed | P3 |
| P3 | `8aee98a13e9506783b74dadb975af02f` | `38b392b3c75ab09c3c0536b3fc3f95006095cb2f` plus uncommitted `external_inputs.py` and `test_external_inputs.py` (archive is authoritative); archive SHA256 `16768a175259d91cb31cb73e04d5dd1cab218a48cf6f4b7cc8c8cc4e3ba4ac1c` | `launcher-full-8aee98a13e9506783b74dadb975af02f.{tar,json,log}` | FAIL: broker snapshot deadline | P4 |
| P4 | `d45fe52803739c2606896f545a04049c` | `fc5f6a217b77d5790aeaa1df9dbfc011dc4b5dc9` (every archived member verified against commit); archive SHA256 `bd7b6d0226bb86a9c85c528231f095b3833876b19ea9d6cf6f5840e755a3e58e` | `launcher-full-d45fe52803739c2606896f545a04049c.{tar,json,log}` | FAIL: broker snapshot deadline with narrower trace | K1 (new observer configuration); no ptrace PASS |

Kernel archives contain `kernel_input_trace.py`, `external_inputs.py`,
`readiness.py`, `fixture.py`, generated `probe.bt`, and observer output. These
members pin the tested probe/fixture source. Except K1's two modules and K9's
committed files noted below, these are uncommitted snapshots, not exact-commit
runs. Early stdin controller bytes were not separately retained; that is an
explicit driver-provenance limitation of K1–K8, not repaired by assigning the
later controller to them. All K1–K8 outcomes remain failure/discovery evidence.

| ID | Full nonce | Tested source snapshot / archive SHA256 | Artifacts | Outcome | Successor |
| --- | --- | --- | --- | --- | --- |
| K1 | `ff80cc6e82f94dd76305b8cf645196d3` | `2d8014059` kernel/external modules; uncommitted fixture; `129a12bf0d2ad8f4933b0a058021b18c29d1c3895a0ad39caed0e9daa4d4d5b1` | `kernel-fixture-ff80cc6e82f94dd76305b8cf645196d3.{tar,log}` | FAIL: signed anchor type and nonexistent kernfs parent field | K2 |
| K2 | `5f6444dbb21e2ed4cecdb175c009b863` | Uncommitted snapshot in archive; `f1db793158c95b76164dd42b2f40cf1d009fdf281e49e008fc23fca430c56a20` | `kernel-fixture-5f6444dbb21e2ed4cecdb175c009b863.{tar,log}` | INVALID: empty EXEC filename; post-exit ControlGroup empty and inode 1 for both roots | K3 for live bindings; K8 for EXEC decoding |
| K3 | `478dd6559bac5b4cf94af21ba3fadd43` | Uncommitted snapshot in archive; `5b33baa0279373b5962d8f3ee82c74203327e53d9b865bf6284786d5061cf031` | `kernel-fixture-478dd6559bac5b4cf94af21ba3fadd43.{tar,log}` | FAIL: live bindings corrected, EXEC filename still empty | K4 |
| K4 | `39dc9cbe972df2dce8df62862f55aac2` | Uncommitted snapshot in archive; `564535ed7dd4311ccb5030fcecab9ba7c09a01ca458d6e29ae4f32e957b37e68` | `kernel-fixture-39dc9cbe972df2dce8df62862f55aac2.{tar,log}` | FAIL: struct declaration syntax/order | K5 |
| K5 | `0e0c456c1685b00a06bd373654239f58` | Uncommitted snapshot in archive; `da6faa7031dcfbfe273b240fd45c34cdb6c5a32533dcd4985e8efa8564ebf450` | `kernel-fixture-0e0c456c1685b00a06bd373654239f58.{tar,log}` | FAIL: args struct cast and char type | K6 |
| K6 | `14d1313bb7a662a606792168969d3cbc` | Uncommitted snapshot in archive; `0067d30d6d633d5585940f009cdc313d759d23f70270628231b7b104a4fb262d` | `kernel-fixture-14d1313bb7a662a606792168969d3cbc.{tar,log}` | FAIL: ctx unsupported for tracepoint / cast from none | K7 |
| K7 | `c8dcb89fb286d14ab374127aea13fd30` | Uncommitted snapshot in archive; `473b65831c6576619172b78bf72f07ff6e88c5905dac790869c0a9d814198b4e` | `kernel-fixture-c8dcb89fb286d14ab374127aea13fd30.{tar,log}` | FAIL: filename integer passed to string printf | K8 |
| K8 | `222d5e855d10cc90d646e87b335c8b7c` | Uncommitted snapshot in archive; `62201fba230e05d364983d2f7923f7d5944d0ed870bc01d61f4c7a7c226b218e` | `kernel-fixture-222d5e855d10cc90d646e87b335c8b7c.{tar,log}` | DISCOVERY ONLY: 583 events, rawtracepoint EXEC and live bindings work; systemd memfd unresolved | K9 |
| K9 | `e9c5c3ee42b66217956eda7e33de937f` | `4f80438485df67cfef313d4b927b397a0a3ed6fe` modules and fixture; intended driver identity and runtime attribution limitation below; `064fd4f40fef31cfa16489c244f672e6acf5b5a70c245199459febfb3dd4e137` | `kernel-fixture-e9c5c3ee42b66217956eda7e33de937f.{tar,log}` | DISCOVERY ONLY: 581 events; assessment REFUSED deleted systemd input | None; input gate OPEN |

K2's retained `bindings.json` records `ControlGroup=""` and `inode=1` for both
roots after exit. It cannot bind the observed events to the intended units.
K3 changed to a ready/go handshake and queried MainPID, InvocationID,
ControlGroup and cgroup inode while each process was alive. K8 replaced the
broken formatted EXEC decoding with the verified raw sched_process_exec hook.
K9 retained live bindings and added escape/io_uring refusal, owner-alias checks,
root/fresh-directory guards and the observer metric sample.

### Observer configurations and driver identity

P1–P4 charged ptrace to the existing 512 MiB/100% CPU root observer. P4 reduced
trace traffic; neither scanner's five-second nor broker's six-second bound was
increased. The deadline failures remain FAIL. Kernel discovery is a different
configuration: K1–K9 used a separate 1 GiB/100% CPU/90-second bpftrace observer
and two small 256 MiB/100% CPU fixture units. An earlier discussed 256 MiB
observer was not the configuration of these K runs. The 256 MiB trace-file
parser ceiling is a file-size bound, not the observer's RAM limit. This is not
qualification of total resource usage under a full workload. Only K9 retained
the quoted pre-shutdown CPU/memory metric sample; earlier peaks are unavailable.

K9's tar omits the stdin controller. The retained local runner
`work/run-kernel-fixture.py` reads the controller from a mutable working-tree path with `read_text()` and sends its bytes
to `sudo -n env PYTHONDONTWRITEBYTECODE=1 python3 - ROOT NONCE`; this differs
from the file-based reproduction command only in how Python receives the script.
The verified retained intended controller source is:

- Commit `4f80438485df67cfef313d4b927b397a0a3ed6fe`.
- Path `scripts/evidence/enomem-admission/qualify_kernel_input_fixture.py`.
- Git blob `34c882e8c15e5d51c7de868073af08ede5b1e07f`.
- SHA256 `9613657efaee6192fd9f53483363311f3505df83717c7f5b3244055f546fcdb8`.

Retrieve it with `git show COMMIT:PATH` using the exact values above. This verifies the retained intended controller identity. The runner did not
capture or hash the submitted stdin bytes in a per-run receipt, so exact
submitted-driver attribution for K9 is not independently provable from the
retained artifacts. Future runs must retain the submitted bytes and their hash
before launch. The existing K9 tar and its SHA256 remain unchanged.

## Outstanding gate

The existing complete-input contract does not permit silently excluding
systemd's inherited startup memfd. The parent confirmed this. A proposed
explicit trust boundary for live systemd control data is awaiting the user's
decision; no approval is inferred. Even if approved, persistent-input discovery,
pre-execution hashing of both roots, an accepted new run, post-execution
metadata/hash checks and full-workload observer accounting remain necessary.
The current kernel helper is a discovery prototype, not an admission authority.

Local validation: all admission test scripts pass when run directly, both with
normal Python and `python3 -O`. Aggregate unittest discovery failed because
`test_discriminator.py` inherited discovery command-line arguments; that failed
invocation is retained in `work/launcher-final-tests*.log`. The direct-script
results are in `work/launcher-final-individual-tests.log`. The rebuilt graph
reports a partial parse of `include/efs/protocol.h`, 97 files with no extracted
symbols and 3500 unresolved calls; it is navigation evidence, not runtime proof.

Final documentation checks PASS: 13 code-graph tests and `make docs-check`.
