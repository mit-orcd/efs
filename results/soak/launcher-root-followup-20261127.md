# Launcher root qualification follow-up — 2026-11-27

**Full workload, persistent observed-file input qualification, root retirement
and synthetic-store cleanup PASS on combined devel candidate
`18fd1b417dccec94054606bb65e0c3c7a9b608e2` (with predecessor
`40df3588ff6da1713d8c5ff9cf822a999bd849fc` retained separately),
within the explicitly approved systemd startup trust boundary.** Prior SIGTERM
and kernel-limit controls remain source-bound below. This qualification does
not authorize activation or a soak restart. Earlier failures remain failures;
the combined devel integration qualification is recorded at the end of this page.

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
  Assessment **REFUSED** `/memfd:sd-executor-state (deleted)`. At that revision no exception
  existed for that object and no full traced run had been accepted.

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
| K9 | `e9c5c3ee42b66217956eda7e33de937f` | `4f80438485df67cfef313d4b927b397a0a3ed6fe` modules and fixture; intended driver identity and runtime attribution limitation below; `064fd4f40fef31cfa16489c244f672e6acf5b5a70c245199459febfb3dd4e137` | `kernel-fixture-e9c5c3ee42b66217956eda7e33de937f.{tar,log}` | DISCOVERY ONLY: 581 events; assessment REFUSED deleted systemd input | Later captured-driver and policy runs below; gate was OPEN at K9 |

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

The user subsequently explicitly approved trusting systemd live launch-control
data while hashing persistent program/configuration inputs. The reviewed
`systemd-live-launch-control-v1` policy limits that trust to the exact deleted
startup memfd, read by a bound root MainPID/TID in its original cgroup/namespace
while the prehashed systemd executor runs, between its initial and next EXEC
kernel timestamps. Every trusted event is retained in the result. This is not
all-input hashing. Policy-free assessment still refuses that memfd.

Persistent-input discovery, pre-execution hashing of both roots, a separate
accepted run, post-execution metadata/hash checks and full-workload observer
accounting remain required. The kernel helper is not an admission authority.
The parent accepted the focused startup-policy fixture and ancestry correction;
full tracing qualification and integration were still pending at that stage;
the later exact-source PASS is recorded below.

Local validation: all admission test scripts pass when run directly, both with
normal Python and `python3 -O`. Aggregate unittest discovery failed because
`test_discriminator.py` inherited discovery command-line arguments; that failed
invocation is retained in `work/launcher-final-tests*.log`. The direct-script
results are in `work/launcher-final-individual-tests.log`. The rebuilt graph
reports a partial parse of `include/efs/protocol.h`, 97 files with no extracted
symbols and 3500 unresolved calls; it is navigation evidence, not runtime proof.

Final documentation checks PASS: 13 code-graph tests and `make docs-check`.

## Captured-driver follow-up and focused implementation review

The parent independently accepted the original documentation ledger; its K9
stdin limitation remains historical fact. New runs execute a staged, captured
controller file after guest SHA256 checks, retain a driver-start receipt, and
compare the submitted bundle with returned bytes. No earlier archive is changed.
All artifacts below use the same absolute `work/` root documented above.

| Run | Source | Outcome | Runtime archive SHA256 |
| --- | --- | --- | --- |
| `a1bb8a88bc30e607a3f1c7bd054a4107` | `8c58e0ad25886cd1ffcb79b61c1c69aff8526e0a` | 581 events; driver bytes captured; deleted input REFUSED | `f291dd649c3291d1415345150eb52f340c464cca2ca485ceb31ac8cf94b96011` |
| `e4198fbd549a9658263346d58f71aa63` | `8398147027f38bdc5979c142424e7b2fefda5090` | 727 events; complete receipt enforced, optimized-Python checks and child status fixed; deleted input REFUSED | `75bde1268b74f4dfc31cf4bd3f765777195ebf0c95a6b278a402d45e8392193e` |
| `f9e63a70e2fcae5d55dc29bc4b54433e` | `b3b59057d15eb821498afd98190b5185468ab0ff` | 727 events; approved policy records four trusted startup reads; DISCOVERY_ONLY, persistent manifest incomplete | `3addff5755b929baf246146d78f2684bbf750e0d755b471fa1fa0ab7918c9dfb` |

For each nonce, retain `kernel-fixture-NONCE.{prelaunch.tar,receipt.json,runner.py,command.txt,log,tar}`.
The returned tar includes `qualify_kernel_input_fixture.py`,
`source-receipt.json`, `driver-start-receipt.json`, frozen file identities,
live cgroup bindings, trace, observer diagnostics and resource samples.
For `e4198…`, driver SHA256 is
`302d2f4941ed257befc640486f71330acbb4bd79d748d22f9c0201206ed93450`;
prelaunch archive SHA256 is
`7faf62fb75e6e006742bd9f217cd09e4f6924330776433d617af5831b24a7776`.
Both roots completed; each frozen input inode has two parent reads
(SCM_RIGHTS and dup), a mapping, a descendant read, and child exec/exit.
Observer peak sample: 129482752 bytes, 1847867000 CPU nanoseconds.

Parent review found a disconnected-fork-cycle bug in ancestry checking. Commit
`7b6b6d2dd362e220d80d6725029d7e4236a56c7f` fixes it with per-anchor
root-reachable ancestry, independent of cross-CPU record order. Disconnected
cycles, unbound parents, reused/root child PIDs and cross-anchor transitions
refuse. The parent independently passed nine tests in normal/optimized Python.
The later startup policy has ten passing kernel tests in both modes, including
wrong executable, cgroup, namespace, child, later executor re-exec, and later
mapping refusals. Thirteen external-input tests also pass in both modes.

To reproduce the captured fixture, create `source-receipt.json` before launch
with `source_commit`, `nonce`, and a `files` mapping of SHA256 values for exactly
`kernel_input_trace.py`, `external_inputs.py`, `readiness.py`, `fixture.py`,
`qualify_kernel_input_fixture.py`, `probe.bt`, and `input`. Export immutable
Git bytes; retain this bundle and the exact command outside the guest, check
its hashes in the guest, then run the captured driver file. The source-bound
controller now rejects omitted files, foreign nonces or changed bytes.

Full workload input qualification uses the committed
`qualify_kernel_campaign.py ROOT HELPER TRACE discovery|verify` controller.
Stage ROOT and HELPER as described in the original VM method. TRACE is a fresh
root-owned `/var/tmp/efs-input-trace-NONCE` directory with `source-receipt.json`
(mapping all staged helper filenames to SHA256), plus `candidate-paths.json`
(an array of persistent absolute paths). Retain controller/source bundles and
hash-check them before execution. The controller records the approved policy
in its prelaunch manifest/configuration and final result, inventories existing
inodes, freezes source/helper/candidate inputs before both roots, and verifies
them afterward. Discovery candidates must be frozen before a separate verify
run; never upgrade a discovery result after seeing its inputs.

## Full-discovery failures and corrective work

The following full runs remain FAIL; neither is input acceptance. For each,
`work/kernel-campaign-NONCE.{source.tar,driver-bundle.tar,control-bundle.tar,receipt.json,runner.py,command.txt,log,tar}`
retains the source/controller export, exact command and raw evidence. Returned
manifests, bindings, counters and cgroup metrics are in the extracted directory.

| Nonce | Exact source | Outcome / successor | Trace archive SHA256 |
| --- | --- | --- | --- |
| `4bc041df18e8ce14433f2040f6cc3ea4` | `cde80b6de1fb590fc20df324fa762e8f35aa0f35` | FAIL: `/proc/37857/cgroup` disappeared after inventory; workload forced down, retirement complete. 608897 events, 107719379 trace bytes, 463 unresolved keys, 640 next-candidate paths. Successor `6c76ee8d498639ddc7a5b9d09dfb2eaf`. | `8d9c77fb5304096868b142817b35101698618a6054f668d9419352c3054fd8d4` |
| `6c76ee8d498639ddc7a5b9d09dfb2eaf` | `6cb0a26bf23fe48fe6e090975b23be0dc89ad087` | FAIL: only 226 of 256 operations before the unchanged 240-second bound; 300 MiB truncate PASS, retirement complete. 600163 events, 33 unresolved keys. Follow-up classifier/overhead correction in progress. | `b4a959d2539ebeabb09edbd646f9ce8ff2db0697461e420bf5b2cad226525e7d` |

The first run's controller was outside the declared cgroup budgets and its
runtime policy was not bound into the inner grant/build identity. These review
findings invalidate complete resource/grant qualification for that run. On the
second run, policy/backend/phase/config SHA256 flow into grant inputs and build
identity; the controller has a separate 1 GiB/100% CPU/swap-zero/1500-second
scope. Total declared memory envelopes are **5.5 GiB** (3 GiB workload,
512 MiB root parent, 1 GiB observer, 1 GiB controller). Preflight recorded
7701164032 bytes available RAM, a 536870912-byte additional reserve and
31900794880 bytes free disk. Controller peak was 1039781888 bytes with
6670150 CPU microseconds at the saved pre-exit sample. That high parser peak
motivated deduplicating repeated immutable object identities, not raising its
memory limit. The 256 MiB trace-disk bound is a checkpoint/postrun refusal,
not a continuously enforced write cap.

Commit `6cb0a26bf23fe48fe6e090975b23be0dc89ad087` fixes the late procfs
cgroup-read race by retrying process inventory and membership together, within
the existing three attempts/six seconds. The parent independently accepted the
five focused tests in both Python modes. Directory-census enumeration errors
now refuse; the census records its root/device, excluded filesystems and
completion. The parent also reviewed these controller/grant/census fixes.

The 33 unresolved keys consisted of PIDFS process handles, short-lived XFS
OPEN-only files, and exact nonce-owned `/run` control outputs. They were not
silently dropped. New code records PIDFS OPENs explicitly as kernel handles;
generated-file classification requires positive kernel `FMODE_CREATED` evidence
from a rooted task, an admitted owner path and no prelaunch external-inode match.
Created root-filesystem paths require the independently captured device, root
inode, mount ID and mount namespace. Bounded dentry walks recheck sequence
counters and refuse loss, truncation, disconnected/deleted paths, mount aliases
and exhausted walks. Exact `/run/efs-enomem-NONCE` output roots require prelaunch
absence and root-created directory identity; no broad `/run` exception exists.

Short classifier iterations, with the same `kernel-fixture-NONCE` receipt/bundle
layout as earlier fixtures:

| Nonce | Source | Outcome | Runtime archive SHA256 |
| --- | --- | --- | --- |
| `cf8cb37484b27946a2785581a02ac6a3` | `4ac2d2b8c2935f9b107ee0255bc92fdcd4eda0be` | FAIL before fixture launch: bpftrace lacks `strcat`; next `9aeb41e39186c2d180c4fc729f95ea16`. | `0afd29403b6f8c264a9cbdf49bea2c9e64c0992922e1431d2a2fe78210e86319` |
| `9aeb41e39186c2d180c4fc729f95ea16` | `ebfc2ccd2c2742f4d89ee6bf1fe50bb5bf2053a8` | FAIL before fixture launch: BPF stack limit; next `fa514605a27f38fa0e848845f9611879`. | `5d5024374b38bb435e3e6449af8374fdf1bc88807fcf5be28211fd37640ac341` |
| `fa514605a27f38fa0e848845f9611879` | `fde330b14c9db4fae176801dc17b1f8fbbaf8d55` | DISCOVERY_ONLY: 751 counted events, no diagnostics, four positive created-file records with mount ID 74; four systemd startup reads explicitly trusted; 70 persistent keys still outside its minimal manifest. | `cd1da1343116f3c4d57bfd8258eb1bfee06701ce8c57fe4fe9216061b86b594d` |

The observer now filters known kernel pseudo-files before cgroup traversal and
caches positively identified cgroup ancestry. It retains the same file/provenance
checks and rejects unexpected anchors. Workload/deadline limits are unchanged.


## Peer mount input correspondence and frozen producer identity

Full discovery `f3dce75866d4766a9f8e09b85d1f193f`, source
`69924ccf5a8056bbded8fdc3a7b5f02a76799d02`, remains FAIL: 223/256
operations before 240 seconds, 300 MiB truncate PASS, retirement complete.
Its 791019 events (122986805 bytes) had 223 unresolved keys, all on the peer
FUSE mount. Trace archive SHA256:
`0b05297c0919ffa479123c88922374ec9b80c043a393d3725beb8e038efab04d`.
Controller peak fell to 764.7 MiB after parser deduplication. No deadline or
workload denominator was changed.

The source-bound peer contract checks three fresh private stores, three node
identities, matching export salt and Raft membership, two fresh mount devices,
mount IDs/namespaces, and the five producer process/build identities. EFS
exports authoritative inode numbers with kernel FUSE generation 1; that is
not the metadata FileID generation. The pinned allocator source refuses inode
reuse with durable transaction history. Every peer read still needs a unique
positive creation event before consumption. Equal inode numbers alone do not
admit an input. Root captures each producer's start identity and hashes its
executable while frozen; the trace EXEC inode/generation must match that file.
Pinned `/dev/fd/N` execution retains this exact-object requirement.

Short fixtures use the same retained bundles and command receipt layout above,
with controller phase `peer-fixture`. Its separate fixed plan writes/fsyncs and
reads one file in each direction across the two mounts, checks bytes and inode
correspondence, and retires the private cluster. This is not the full workload.

| Nonce | Source | Verdict and successor | Trace archive SHA256 |
| --- | --- | --- | --- |
| `adb89a80214d6c88d1d039d7f090bccd` | `1b2d5fd35c14ad916b0dbe6b2598f9f4f409e1ab` | FAIL before build: supervisor refused changed fixed plan; corrected with explicit peer-fixture plan. | `7e2d5564f4d17e75283e2e4a9d00f5a032f6fb13051a891e89d21d5f36b11122` |
| `059d3740848f0009a80470298676b008` | `ee27c5593e3c88719710f2c1dee37011c13448af` | Workload/retirement complete, input assessment REFUSED: EXEC pathname was pinned `/dev/fd/N`; object keys matched. Successor below. | `0e6b8a2f737dd874403c92665cbadd06ee5f6da6bd7368445b714137a74b86c5` |
| `f6aa5a072960bce3d751660fbea64105` | `fe9afd7765d65df69045f59b7c02675a67f01cf9` | DISCOVERY_ONLY: workload/retirement complete, 274497 events, zero unresolved inputs, two explicit creation-before-peer-read dependencies. | `e1a794699cc1f5f0f408b41441a87980ad5d757dbc51c2b91f53022aff4f6a40` |

The parent independently checked the last archive hash, both dependencies,
empty observer diagnostics and all five root producer observations. Focused
producer/pinned-descriptor checks were accepted, separately from full input
qualification. Review then found that producer hashing was outside the shared
six-second broker deadline. Commit `5307085ab` threads the clock through hash
chunks and uses the remaining-time real timer to interrupt interruptible blocked capture;
exception cleanup thaws the fixture and restores the timer handler. Its five
broker and sixteen external-input tests pass normally and with `python -O`.
The pre-fix fixtures retain that deadline limitation.

Measured short-fixture scans (`059d...`, 61 requests): freeze 1.177 seconds
total, accounting 7.856 seconds (median 0.129), inventory 20.782 seconds
(median 0.293, maximum 0.524), thaw 0.011 seconds. These are diagnostic
measurements, not permission to relax the full workload's 240-second limit.
Full verify `6e636e8c901e261da4f3d83232bc3dec` on
`58be9cfb7c1f46db1d38eb9a113331ebc3194463` finished FAIL: 230/256 operations, 300 MiB truncate PASS, retirement complete.
Its persistent-input assessment has zero unresolved keys, 811332 events and
978 external files. It retains the pre-fix producer deadline limitation.
Trace archive SHA256 `e0e6f1f7fd26ddd0012eaf742a55816b391115af242a30bfafa2f0202a1224ee`;
scanner evidence archive SHA256
`31a23abf36231789a8edeeaffcb538edd9bb3cdcc58432d0710ba9a5946a4eb7`.
Soak VMs remain stopped; only the temporary root qualification VM is used.

The parent accepted the focused deadline correction after independently rerunning
all 21 focused tests in both modes. Signals do not guarantee forcible termination
of every kernel-blocked syscall. The broader local suite passes as 21 individual
test scripts in both modes; unittest discovery is not supported by the existing
argument-sensitive discriminator test. The captured controller bytes for both
short peer runs have SHA256
`f481d650403928b6ce6ceab7d7ce8f2b51c6b81bfebfe9a8f3a78333a2c031ee`;
all helper module hashes are in each prelaunch receipt.


Full-run timing identified inventory overhead: 133 requests consumed 9.312
seconds freezing, 19.389 accounting, 106.745 scanning and 0.134 thawing.
An idle root-VM cProfile run (captured `work/profile-root-inventory.py` and log)
showed 7408 alias comparisons consuming 0.334 of 0.765 seconds. Commit
`07fe2df128acba4f2d318daa0ca43d383600221f` compares normalized POSIX anchor
and path components and caches at most 4096 immutable alias tuples. It retains
all PID, descriptor, mapping, namespace and deadline checks. Its 225 path-pair
controls match the prior PurePosixPath behavior, including relative/root paths,
`//`, `..`, prefix collisions and deleted suffixes. The post-change diagnostic
(`work/profile-root-inventory-after.py` and log) measured 0.489 seconds overall,
0.060 seconds for 7396 alias comparisons. Process counts were 159 versus 156;
this is hotspot evidence, not a controlled full-workload performance claim.
Corrected-source full verify `e91655e844e020bf80a0b1e1f9823183` failed
before workload: a `fusermount3` child inherited client1's cgroup and was
incorrectly treated as a replaced producer. The trace records client PID 63615
forking helper 63753 and its fusermount exec. Retirement completed; the partial
mount startup refusal remains in the failure record. Trace archive SHA256
`e20608423889344a8dd97102f601034893ae735797507147dddbbbf8ed6ceaf7`;
scanner archive `a15ac009071f66e8b58574cdb7863a16f0daa2ae8dd752fd3fdbab24d8134b64`.
Commit `af62b658b` checks the cached daemon PID/start/cgroup against the full
process inventory once; same-cgroup helpers continue through every normal
inventory and trace check. Tests refuse absent/reused/moved daemon identity
while permitting a helper alongside the unchanged leader.


Full verify `cd2b9dc8f47c6dddb85a2b59e27e4c62` on
`af62b658b845da02e70fe9d18c848fb03dd766f8` remains FAIL: 220/256
operations; input assessment has zero unresolved keys, 780015 events and
978 external files. Retirement completed. Trace archive SHA256
`560f43a4382afd40c33ed899274ff71f439204f4ce86788170eff55d4444f15e`;
scanner archive `4747eadf9fa12279372739fc95c7347307ed05a9e2a9f28c10cf4c54ae23dc57`.
Its 124 scans spent 79.030 seconds in inventory, 19.824 in accounting,
11.782 freezing and 0.126 thawing. The alias optimization reduced scanner
cost but did not establish a full-workload speedup or PASS.

Commit `b26536649` reuses parsed mappings only for identical text within one
inventory, with a 64 MiB raw-text key bound (parsed values and Python overhead are
additional, within the unchanged 512 MiB root-parent cgroup). Every procfs read, aggregate size bound,
thread/group mapping comparison and final stability check remains. Accounting
now launches one four-second worker for the same seven independent pinned
walks; no inode/mount traversal or per-component hardlink semantics changed.
All 16 allocation tests pass normally and under `-O` as root in the VM,
including actual kernel mount refusal and multi-path hardlink equivalence.
Captured test archive `work/accounting-b26536649.tar` SHA256
`13914cb7af30e31f9871a8d8d66bc70d828d258f7b134b3414a509b46cd01717`;
exact command and output are adjacent `.command` and `.log` files.


Full verify `804c1b4d4dbccdd2b2eae21e9ab103b7` on
`b26536649b762d1398179ccb1878beaef3e05c14` remains FAIL226/256,
300 MiB truncate PASS (31.9 seconds), retirement complete. Input assessment
has zero unresolved keys and 654955 events. Trace archive SHA256
`9cf58a86a0a54ef5fd4bababfc846f9a70528f3ec207dfcf1c8ca40c0c877318`;
scanner archive `ddacc389859b79fb5d020ce883615cc4827dfdbb70b30c5b4c8856044d3259a5`.
139 scans consumed 6.028 seconds accounting, 65.787 inventory, 13.928 freezing
and 0.119 thawing. Parent CPU was 73.168 seconds, memory peak 87097344 bytes.
These reductions did not close the workload gate.

Host capacity is 8 CPUs/24 GiB; temporary VM remains 4 vCPU/8 GiB. Service
CPU ceilings sum to 500%, but this does not establish concurrent contention.
Commit `c6b68d5e8` adds before/after scan cpu.stat/cpu.max and memory samples
for all four nonce-bound cgroups, with monotonic timestamps and workload
population. One snapshot during the workload is profiled under the unchanged
six-second deadline; profile modules and bytecode are frozen inputs. VM CPU
count and affinity are recorded before launch. This is diagnostic evidence,
not permission to raise budgets, skip tasks or lengthen the workload.


Diagnostic verify `c549bea71804b82124cd7b151663f46d`, exact source
`c6b68d5e81096f3ca9b5d5a402b8857bb545ec4a`, completed all 256 operations,
300 MiB truncate (23.5 seconds), and retirement. Overall verdict remains
REFUSED: the profiler loaded one unmanifested persistent inode, shared by
`/usr/lib64/python3.13/importlib/__pycache__/__init__.cpython-313.pyc`
and its `opt-1` hardlink. Offline discovery is retained separately as
`diagnostic-assessment.json`; it does not upgrade this run. The successor
`6547f444314f0b577c5446426a57cda9` uses identical code and freezes those paths
before both roots. Trace archive SHA256
`29ed301626310b7eedd415cc1f95fe34023c5f2573768c9c85651cbcdf630642`;
scanner archive `03c0fc7085791e2e8ba044c9be1099e806376cb93c11f18d0e33adf733ee03c2`.

Across 221.711 seconds of populated-workload samples, owner CPU usage was
57.649 seconds with no throttling; root parent 50.878 seconds with 0.132 seconds
throttled; observer 6.300 seconds with none; controller 0.164 seconds with none.
These samples do not support CPU-capacity contention as the limiter. One
profiled workload scan took 1.604 seconds: `observe` 0.712 seconds/28874 calls,
`reference_identity` 0.185 seconds/10114 calls. Profile overhead is included.
No kcmp descriptor-table reuse or VM capacity change was introduced.


The parent accepted focused instrumentation review on `c6b68d5e8`; six broker
tests pass independently normally and under `-O`. Profile module seeds do not
claim exhaustive transitive import coverage: the c549 refusal is preserved.
`freeze_seconds` measures entry into frozen state, not total workload pause;
accounting and scan time are also spent frozen. This instrumentation is qualified
only with the four kernel-tracing cgroups; ptrace configurations remain
unqualified. The successful c549 workload also passed evidence-preserving
cleanup: 1067 sealed synthetic store inodes pruned, evidence retained.


Fresh verify `6547f444314f0b577c5446426a57cda9` on identical `c6b68d5e8`
closed the manifest gap (zero unresolved inputs, 641380 events, 984 external
files), but remains FAIL224/256; truncate PASS33.7s and retirement complete.
Trace archive SHA256 `8fbd6c73cb068cbb94a6393153533e29de48f732b7b13d79c99e0ed8587698e1`;
scanner archive `bf1dbe4a23c1bebcaa7e6c9d3933a75db59e1cca069e81f032dc517428d5db06`.
The isolated earlier workload PASS does not erase this timing failure.

## Frozen descriptor table prototype and exact-kernel controls

The workload profile justified examining duplicated per-thread descriptor work.
Prototype `e135fc4e1`, strengthened through
`0448682a16e414ea30fd5c5f8dcd37d88f8e56ef`, reuses a descriptor table only
inside the independently pinned/frozen fixture groups. Root records and checks
the exact cgroup thread/start set and frozen=1 state before/after the scan.
Same-thread-group leader/member identities must both be frozen; positive
KCMP_FILES equality is required before and after. Every possible live outside
sharer is compared to the leader; equality or uncertainty disables reuse.
Live host/infrastructure/observer tasks always retain full scanning. Kernel
comparison errors never constitute sharing proof. Leader descriptor names
are rechecked, references are projected per task, and all per-task cwd/root/exe,
mapping, namespace and start checks remain. Unsupported kernels use full scans.
No host task is stopped to make this optimization possible.

The committed `qualify_frozen_files.py ROOT tests/posix/frozen_tables_control.c`
control compiles a small root fixture in fresh ROOT and runs within a
45-second/512 MiB/100% CPU unit. Its pthreads include genuinely shared and
unshared descriptor tables; a separate live CLONE_FILES process first prevents
reuse. After that process is killed/reaped, exactly one frozen thread can reuse
the leader table. Full and reused inventories return the same nine references.
The control then changes a sharing relation, confirms refusal, kills its owned
fixture and confirms exited-task comparisons fail. It retains its own result;
all processes are confined to and retired with the control unit.

| Root control nonce | Source | Result | Exact source archive SHA256 |
| --- | --- | --- | --- |
| `eb1d752a509166238d350c28f1bf9178` | `e135fc4e1` | PASS initial shared/unshared/change/exit/reference-equivalence control; lacked later real outside-sharer case. | `02cd74a5120c6ddbb2fd50cb04328b5127030533e14c1296fb150065af1b393f` |
| `d187dee47985d13ce0176add79c66aeb` | `0448682a16e414ea30fd5c5f8dcd37d88f8e56ef` | PASS normal Python, including live outside sharer. | `95548472023f1024f062890dd1fd0935ad6cf55571e666feef831ae6feae6049` |
| `113f344f084d445e3ab8b9691b7e772d` | same | PASS `python3 -O`, same controls. | same |

`work/frozen-table-control-NONCE.{tar,receipt.json,runner.py,command,log}`
retains exact prelaunch bytes/receipt/command and guest SHA256 checks for the
strengthened controls. The parent independently accepted seven broker tests
in both modes, including unchanged membership with thawed group refusal.
Full-campaign qualification was pending at this stage; see the subsequent
failures and final exact-source PASS below.


Full verify `36fe5c171056293200c1f946f86d4797` on `0448682a1` remains
FAIL/workload deadline: 224 operation logs and incomplete workload result,
zero unresolved inputs, 650621 events, retirement complete. Trace archive
SHA256 `dea254f3b94fb01627bff56362410ed8efd1efb6db53ebcf850b88524f6c7d80`;
scanner archive `49cb5031581141e4c88f87fd0fc85907b3be2b0c020e670a0760197288ca724c`.
146 scans reused 33470 thread tables (median 352.5, maximum 439 per scan),
but inventory still consumed 66.098 seconds. Its workload profile identified
remaining Python path projection and quadratic reference-list membership work.

Commit `40df3588ff6da1713d8c5ff9cf822a999bd849fc` caches exact target/immutable
alias projections within one inventory (8192 entries), replaces final reference
membership search with a set keyed by every existing row field, and projects
already-proved shared FD records without rebuilding Path objects. Initial
reference duplicates remain unchanged; all kernel reads and refusal checks
remain. The parent independently accepted 23 inventory, six backend and four
namespace tests in both Python modes.

Root controls `4387d0c099c2d2f5376ec3b3c9ba4d20` (normal) and
`a3281154929543dbfe06f9d2be5760c0` (`-O`) both PASS on `40df3588f`,
including live-outside-sharer refusal and nine-reference equivalence. Their
exact source archives share SHA256
`404164a95daae38be17313efd4ff5d27f2d6bf314766002d900df70921022b4b`.
The subsequent full workload/input qualification of this revision passed as
recorded below.


## Final full input qualification — PASS

Nonce `2847f9c9d6db2eaec521d55228760e6e`, exact tested source
`40df3588ff6da1713d8c5ff9cf822a999bd849fc`, passed the unchanged complete
campaign: **256/256 operations**, 300 MiB truncate PASS (22.8 seconds),
input verification, root retirement, and evidence-preserving store cleanup.
Root campaign elapsed 286.834 seconds including build/startup/retirement;
workload-populated samples span 236.301 seconds, within the unchanged
240-second workload gate. This is a configuration/source-bound pass, not a
claim of ample timing margin or a universal performance guarantee.

The loss-checked trace contains 696889 events, 991 external-file identities,
zero unresolved keys and 256 explicit creation-before-peer-consumption
records. It separately records four narrowly bound systemd startup reads and
170 PIDFS process-handle events. Observer diagnostics are empty. The persistent
manifest was frozen before both roots and verified afterward. No post-run
input was added to this passing run's admission manifest.

All 430 exported source files compare byte-for-byte with the tested commit;
all 54 controller/helper files match the prelaunch receipt. The guest's
startup receipt matches that retained receipt and exact driver SHA256:
`6301a9f872add29b851209d79f50c0003781c18b30ac8388f5b6d33d537157f5`.
Source archive SHA256:
`8acd93eebfe081bb12b0caa249a7f24a42eaacc561b6b96ef556fbc1821872b1`.
Trace archive SHA256:
`b051e2cfa29c86d341ce9b40054c281e1f7722014f1145b1c7b71829092b319d`.
Scanner/workload archive SHA256:
`dfeb6af911efd3c8870d555a3b442b470959ea280131634654f6d06003db2a55`.
Raw bundles/receipts/command/logs use the `work/kernel-campaign-NONCE` and
`work/scanner-evidence-NONCE` layouts documented above, outside Git.

153 scans reused 35943 proved frozen thread tables and spent 42.947 seconds
in inventory, down from 66.098 in the preceding failed revision. Accounting
consumed 5.728 seconds; entry into freeze 13.308 and thaw/final receipt checks
0.633 seconds. Accounting and inventory time also pause the workload. The
profiled and unprofiled scans retain the same deadlines.

Controller peak was 726843392 bytes (<1 GiB); observer peak 217939968 bytes
(<1 GiB). The captured root-parent unit log records 51.4 MiB peak and 52.443
CPU seconds (<512 MiB envelope). Owner sampled peak was 500957184 bytes
under its unchanged 3 GiB limit. Preflight recorded 7649533952 bytes available
RAM against 5905580032 bytes of declared envelopes plus 536870912 reserve,
and 29542256640 bytes free disk. No VM resize, service-budget increase or
workload/deadline reduction was used.

Retirement completed with no inner errors. Cleanup sealed/pruned 1078
synthetic store inodes and retained evidence. Earlier failed payloads remain
kept for this open investigation and comparison; their failures are not
upgraded by this pass. The final authoritative Tart inventory confirms efs1,
efs2, efs3, efsgw and the old qualifier stopped; only the temporary root VM
remains running. No production activation or soak restart occurred.

All 22 local admission test scripts pass normally and with `python3 -O`.
Root allocation controls passed all 16 tests in both modes; root shared-table
controls and parent-focused reviews are recorded above. Canonical graph rebuilt and all 13 graph tests passed; generated architecture
pages and documentation gates passed after linking the new private tools.
Graph coverage gaps remain explicit: one parser error region in
`include/efs/protocol.h`, 97 files with no extracted symbols and 3520 unresolved
call edges. Graph navigation is not runtime proof.


The original trace tar does **not** contain the separately collected
`kernel-bindings.json` and root `result.json`. They are retained explicitly in
`work/kernel-campaign-2847f9c9d6db2eaec521d55228760e6e.control-evidence.tar`,
SHA256 `51acc497195d639845ee9127d110ac86ae3006aeef381796b19515eecfbd7b31`.
Member hashes are respectively
`fe9bb72c4551ad33d6242c5a039f0eb479361427fcd387123c957b67a66e5bd0`
and `f4a63f2ac8fb83d84778a6d720c9defea1af328816e89ce3c50dc5f36e7db100`.
The parent independently matched trace/scanner/source hashes, all 430 source
files and startup receipts, and replayed all 696889 events to the same zero-gap
assessment. Runtime evidence was accepted for this exact observed workload;
guest posthash checks follow the successful source-bound controller path.

Final broad local test output is retained at
`work/launcher-final-local-tests-40df3588f.log`, SHA256
`3727a7bbd794d160167175766397f5996886d3ca79151922c94f91d350599706`.


## Combined devel integration qualification — PASS

The parent integrated the reviewed checkpoint `a5201518b2a2809e88b442f6ec9289e30d64a154`
against devel `02af2b4635324642c57a97633d769dd74a44484b` in an isolated checkout.
The immutable combined candidate is `18fd1b417dccec94054606bb65e0c3c7a9b608e2`.
No product source, include, or dependency files changed relative to that devel
base. The newer devel CREATE STALE retry logic preserves committed inode identity;
the reviewed `namespace.c` contract hash was updated accordingly. The other three
pinned EFS identity-contract files were unchanged.

Combined local validation initially failed in the native discriminator harness:
new devel wait APIs were not linked. The harness now includes the real
`src/client/progress.c` and supplies the deterministic network-deadline adapter,
as the current pressure-wait test does. No product behavior was patched for this
failure. All 22 admission scripts and the allocation test script then passed in
normal and optimized Python; six Linux-only allocation cases were skipped on the
Mac, with the preceding exact Linux results retained above. The original failure
and corrected output remain under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/`
as `launcher-integration-tests.log`, `launcher-integration-discriminator-rerun.log`
and `launcher-integration-tests-corrected.log`. Graph rebuilt; all 13 graph tests
and architecture/documentation checks passed. Combined graph coverage gaps are
one partial parser region, 100 files without extracted symbols and 3646 unresolved
call edges. These are recorded limitations, not runtime proof.

A fresh root verification used nonce `3141ea6610f7baeb475592ec32a6c7f8`
and exact candidate `18fd1b417dccec94054606bb65e0c3c7a9b608e2`, with freshly
frozen inputs and the same VM, budgets, workload and approved runtime policy.
It passed all 256 operations, the 300 MiB truncate case, input verification,
retirement and evidence-preserving cleanup. Overall parent elapsed 273.162 seconds
includes build/startup/retirement; populated-workload samples span 227.306 seconds.
The unchanged 240-second workload gate passed. Earlier failed runs and the
predecessor `40df3588f` PASS retain their original source attribution.

The parent independently verified all 432 source archive members against Git,
matched startup/prelaunch receipts, reparsed 682782 trace events, and reproduced
zero unresolved identities, 993 external-file identities and 256 explicit peer
creation dependencies. Trusted runtime records comprise four systemd startup
reads and 156 kernel process-handle events. This qualifies the observed workload
under the approved trust boundary, not universal input hashing or untraced speed.

Source archive SHA256:
`65501502f13d06ad096c670c225001f1b18cda148a4d4d734e25d52cc58a82e5`.
Trace archive SHA256:
`25a250316f035a89642234873f3984ecb2904ec53ca5ca26a93b5c8607a60957`.
Scanner/workload archive SHA256:
`002cfadbb56ab01912d2fda6ec7163cee58ac34c76c6fa09e4be8d712c089b38`.
The source chat's existing `work/kernel-campaign-NONCE` and
`work/scanner-evidence-NONCE` paths retain the source, driver, commands, manifests,
raw events and outcomes. Controller peak was 711782400 bytes and observer peak
213909504 bytes, both below their unchanged 1 GiB envelopes. Retirement completed;
1085 sealed synthetic store inodes were pruned and evidence was retained.

The parent runtime review accepts this exact combined candidate. Activation,
a fresh per-execution admission and any soak restart remain separate gates.
The existing dirty graph-cache and personal files in canonical devel are outside
this integration. Disposable review extracts were removed; evidence logs remain.


The combined run's separately collected root bindings/result are retained in
`work/kernel-campaign-3141ea6610f7baeb475592ec32a6c7f8.control-evidence.tar`,
SHA256 `51fd7a2776a5828698c84bf4291390b7525990de128ef74003186b19b45b9179`.
The `kernel-bindings.json` member has SHA256
`9886a5809492e6bf6c77ed4349ebb4bf5e4ae720772ff1f3923f898c2b55498f`;
`result.json` has SHA256
`2685be3ed62a111c0c20983c5fcdce98fc10e0f2c4339fb8b6aaa2f169119d4b`.
The 300 MiB truncate completed in 18.6 seconds. The 139 scans consumed 37.721
seconds inventory, 5.682 accounting, 12.198 freeze entry and 0.551 thaw/final
receipt checks, with 33573 reused frozen thread tables. Parent sampled peak was
53919744 bytes under 512 MiB; owner sampled peak was 504471552 bytes under 3 GiB.
Canonical merge uses a checked base and fast-forward only; further devel changes
must not be silently attributed to this tested candidate. Post-merge task-owned disposable cleanup is complete; raw evidence and VM disks remain intact.


## Post-merge cleanup — 2026-11-27

Qualification and integration merged into devel at
`f4bfa71c4b22557fda78ea6321069fea1b4e445e`. Cleanup PASS: 50 exact
receipt-matched build/store directories (26600 entries, approximately 1.74 GB
logical) were removed after rechecking root/leaf device and inode identities,
complete inventories, and absence of mounts and live process references. All
50 paths were verified absent. Source, input manifests, evidence, logs, receipts,
helper/trace trees and VM disks were retained. The external receipt is
`/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/qualification-cleanup-PRUNED.json`,
SHA256 `235a492d769b5de9d8b1733c13f000841e9d4948cb36aabe24de53b1b72ebb68`;
the adjacent `qualification-cleanup-plan.json` has SHA256
`3b92d808f1bea235404a14c60c449e36674133236d08f1f0c536d37d604f6ae2`.
`PRUNED.txt` beside these receipts records the deletion and retained artifacts.
The parent stopped `efs-root-qual-20261127` and verified it stopped with
`tart list`; efs1, efs2, efs3, efsgw and the older qualification VM also remain
stopped. Activation and fresh per-execution admission remain separate gates.
