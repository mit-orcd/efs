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

Earlier ptrace attempts remain FAIL: symlink ELOOP (`bda80911…`), changing
baseline (`3c5e3066…`), and snapshot deadline (`8aee98a1…`, `d45fe528…`).
Kernel prototype compile/exec-decoding failures are also retained locally.
No failed trace run is relabeled as qualified by a later untraced PASS.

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
