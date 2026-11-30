# Retained source for the Windows final gates

This archival source is excluded from active graph code roots; its historical
functions must not masquerade as current implementation navigation.

This is a source-only retention package for the already executed 2026-11-30
qualification of **3fdce1ddb9d44f0496484e509d740a6465beddcd**, tree
`846582446d311ead86d51066127ab95833c5f4a7`. It adds no new runner or runtime
claim. Product tests remain at their original repository paths. Raw logs,
trace mmap files, controller state, generated SSH stdin payloads, source
archives, binaries, stores and workload data are deliberately excluded.
The [owner status](../../../../docs/status/2026-11/windows-final-corrections-20261130.md)
records verdicts and externally retained receipts.

These sources retain their exact executed lab paths and identities. They are
not portable launch commands. **Do not run the retained stage, launch, start,
collect, terminal or driver files against their immutable identities.** No
copy, source rebind or launch is authorized by this page. A future execution
needs separate review of fresh paths, units, ports, source hashes, dependency
identities, resource admission and predecessor closure. Never reset an old
identity or weaken a guard to get a start.

## Integrity and provenance

[retained-source-manifest.json](retained-source-manifest.json) binds every
copied source/provenance file to its original path or Git blob, byte count
and SHA256. [SHA256SUMS](SHA256SUMS) additionally covers this README and that
manifest. To verify without importing or executing controllers, from this
folder run `shasum -a 256 -c SHA256SUMS`. Original Windows package metadata is
[windows33/source-manifest.json](windows33/source-manifest.json), SHA256
`903bf0e879678a08b409540529172db7f454304723ab06a65d2b0ff1d8d12a21`;
[package-inventory.json](windows33/package-inventory.json) inventories its
source-only files. The provenance package contains no credential values;
SSH aliases, usernames and lab paths are intentionally retained context.

The original supplemental branch `4cae68b76fc0f4faeedf8708ab1f9f75de5b0fbc`
is unmerged and diverges from devel at
`48893f6a407202bb740d263f8aa942540dd6d18b`. It is not a current product
baseline. Its historical controller blob is
`b2489abecddc325fc5309bd3d697129d694c8fa4`; the retained controller is byte
identical to that blob (the [actual diff](windows33/historical-to-executed-controller.diff)
is empty). The adapter, not the old controller's default 24-hour duration,
selects the final gate. `extended_coverage.py` blob
`b74ee6a40a168ace4238168370c3f1b92c861907` is retained solely as historical
source: it was **not executed by final33**. Historical persistence and suite
inputs are copied directly from their Git blobs and bound in the manifest,
so regeneration does not require a private capture or an old working tree.

## Windows preparation and execution history

[INVOCATION.txt](windows33/INVOCATION.txt) preserves the exact serial commands,
prerequisites, bounds, immutable owned roots/units/mounts, transport and
closure rules. It is the authoritative invocation history. The local
preparation commands generate checked artifacts; their SSH code is source
inside generated adapters. The later stage/start/collect/terminal adapters
do perform SSH and must not be mistaken for passive analysis.

For local regeneration in a disposable, offline layout, copy `windows33/build/`
to `work/w176-build03`, `windows33/gate/` to `work/w176-gate03`, and
`windows33/checks/` to `work/w176-composition`. Create the expected output
folders. Supply the exact Git archive at the path recorded in `prepare.py`,
or review all path/hash rebindings in a separate copy. The original archive
was `git archive` of the frozen commit (no prefix), compressed with Python
`gzip.GzipFile(filename='', mtime=0, compresslevel=6)`. Expected compressed
SHA256 is `e3a999b451c634c40c010634bbf86867a438c8bbcce4210a1ab34dee37e43b3d`;
raw tar SHA256 is `c4361633a1b846ddbf81ca6c9c272e68307c4602e48a77da3355ea3d17cf1d3c`.
`prepare.py` reconstructs and verifies every Git blob/mode and the full tree,
then regenerates the source-file manifest. The nine candidate source assets
are Git-bound in the owner manifest and available from that exact commit;
they are not substituted with historical product binaries. Hash/path
rebindings must preserve the build's source integrity checks and be reviewed
before any stage/launch. Generated configurations and runtime payloads belong
outside Git.

The historical `checks/bind-plan.py` additionally reads the generated
`outputs/w176-composition/unbound-plan.json` and prior `combined-build02` /
`combined-gate02` adapter trees to produce a review diff and bound plan. Those
old review-state inputs are not required by the executed gate controller and
are not retained as runtime payloads here. Consequently the full historical
preparation sequence is not a clean-clone turnkey command: prepare a fresh
review plan and explicitly supply/rebind its predecessor comparison context
before using that provenance adapter. Do not substitute an invented old
receipt or treat its prior bound-plan hash as approval of new source. The
actual build/gate source and generated-config recipe are retained; this
limitation concerns reconstructing the historical review envelope.

Original host prerequisites were the established `windows` SSH alias into
AlmaLinux WSL2, UID/GID1000, system and user systemd, passwordless owned-root
lifecycle controls, stock GCC/make, existing FUSE3/libibverbs, writable owned
roots, admitted ports19820/19821/19822 and original resource guards. No package
installation, account or FUSE configuration change was performed. Exact
transport is SSH stdin, with BatchMode, ConnectTimeout10 and one attempt.
Build must finish and its source/binary/cgroup checks must pass before gate
staging. Never reuse the recorded `*-3fdce1dd-03` identities.

Final33 means 29 original identity cases, 500-file prepare and clean-remount
verify (60 seconds each), and two concurrently released original mtime cases
on normal UID1000 clients (15 seconds each). The admission helper enforces
at least20 successful transactions per group; actual admission was20/20.
Earlier runners enforced only a positive count, although all five audited
older admissions observed20/20. Lifecycle collection uses original250ms
callbacks; no RPC or extra phase instrumentation is added. Only the approved
500 timing helper is enabled for prepare. Shared release and overlapping
suite intervals, plus reap, were checked; exact body overlap is not claimed.
The retained inherited `self.m.scope` string says29+500/allotherNOTRUN and
some historical docstrings describe a diagnostic. Actual reviewed
`COMPOSITION33`/selected_case_count33 and individual mtime receipts establish
the executed33, not a full601 or24-hour gate. Frozen source bytes are kept.
Original failure and ordinary-stop policy remains fail closed; terminal
collection independently checks all exact owned units, mounts and processes.

## Timing helper regeneration and analysis

The exact helper SHA256 is
`fbad91f4862c56836d2fdbbce42fe1501ee6553a8499438fe75d1905867596a7`.
`timing500/prepare_overlay.py` adds only its entry hook to pinned persistence
source; it does not change500 count,64-byte payloads, buffering, fsync,
timeouts or worker reap. In a scratch copy of `timing500/`, invoke:

```sh
python3 prepare_overlay.py /absolute/scratch/source.tar.gz
python3 decode_timing.py /absolute/scratch/traces/worker-EXAMPLE.bin
python3 analyze_measurement.py /absolute/scratch/traces /absolute/scratch/analysis
```

The decoder reads each newly generated `.bin` and sibling `.json`; analysis
reads new traces and writes generated CSV/JSON outside Git. It distinguishes
completed operations from in-flight markers, and is not a PASS/FAIL oracle.
Use original suite TSV/lifecycle receipts for verdict and reap. Context-close
includes buffered flush and FUSE work; it is not a definite FUSE_FLUSH call.

The original persistence SHA256 is
`5a12bb1dfc9280ca73c4fc13926499e9cb15927bcec219714dd7ad17510bb154`
(blob `8491a58ec2ea4d532f7cb78b21571aaf36ccfa5b`); suite SHA256 is
`2cb8a90addc2af781182441815332803e7cefa356c226df950d26b6400de8913`
(blob `840227b3cb531343d59073887cde7703d8e40df7`). These inputs are identical
at4ca,4e655404,DDD and3fd. Expected overlaid persistence SHA256 is
`ffc297a2a17735259d0c2e515b1a16e5e6d4e9dfec1158c6ae6a3a73cbc00ef5`.
The exact generator retains a legacy `source:4e655404...` descriptive field;
validate actual input blobs and archive identity independently rather than
reading that field as a final product binding.

`native_check.py` was executed as a native semantics/timeout-reap self-check,
not Windows performance qualification. It expects sibling
`../implementation/source-4e655404b7bf.tar` and writes `native-check/` fixtures,
logs and traces: restore that layout only in owned scratch before invoking
`python3 native_check.py`. `compare_final.py FINAL_ANALYSIS --output OUT`
expects earlier scratch analysis under `timed02` and `candidate-ddd52`; its
legacy `final70c1` label is not proof of tested source or causal speedup.
Decoding/analyzing a new trace does not require those private old captures.

## Linux executed drivers and dependencies

`linux/driver-3fd.sh` and `linux/cc-proof-3fd.py` are the exact executed42-gate
and compiler-proof sources. `linux/driver-0da.sh` retains the original975-command
and seven-sanitizer invocation, including the aggregate inventory FAIL.
They contain fresh-root guards and are not rerunnable under their original
IDs. See their complete selector, deadline, compiler flags and failure/closure
logic before adapting a copy. Invoke the reviewed fresh copy with `bash
DRIVER` only after the owned-root/source/dependency/predecessor-closure review;
the wrapper is selected by the driver and must not be bypassed. There is no
new sanitizer run in this retention change. The compiler wrapper records
actual compiler arguments and checks nm sanitizer symbols and linked runtime
libraries before temporary harness binaries disappear; models alone do not
qualify live pressure behavior.

Original environment: fcstor008 RHEL9/GCC11.5, nonroot erbmi1,24 CPUs, private
FUSE3.16.2, existing Valgrind headers, TCP loopback fresh pin3 stores. Driver
source records exact dependency paths and hashes; binary dependencies are
not vendored. The six cluster helpers are retained by external Git source
reference `301e21671afec9025e8a1f08735e49bf6cac2a0c` in the cluster repository,
not by an unavailable raw capture: `cluster.sh`, `ct-up.sh`, `gw-up.sh`,
`lib/client-stop.sh`, `lib/client-user.sh`, `lib/transfer.sh`. Export those
blobs and regenerate the checked identity map only from that ref; preserve
all six driver-embedded hashes. Original FUSE library SHA256
`fb55609c67087ec72de3338a7bf99e2c3ef87fba85cb65b70a1d3eac59bd6f7e`
and memcheck.h SHA256
`06e4839a3f45e1bc0f7767f6c48f0d9222d0fa0b0753911d5a8b6ec24886bf5a`
are lab dependency identities, not a portable installation recipe.

Regenerate the product archive and per-file SHA manifest from the frozen Git
ref, verify commit/tree/blob modes, then review all driver root/source/manifest
and compiler-wrapper SHA bindings before any new host action. Keep the
original35-second K171 write (including barrier),15-second mtime and60-second
500 bounds. Cleanup owns only exact admitted IDs; resume stopped members,
disarm/unlink FIFO before release and join writer before teardown. Failed
cleanup or a surviving writer is FAIL and retains ownership; do not fake
closure or convert forced termination into a passing retirement.

## Retained file index

- [`windows33/build/prepare.py`](windows33/build/prepare.py): exact executed source; not generated SSH payload or run data.
- [`windows33/build/prepare-stage.py`](windows33/build/prepare-stage.py): exact executed source; not generated SSH payload or run data.
- [`windows33/build/build.py`](windows33/build/build.py): exact executed source; not generated SSH payload or run data.
- [`windows33/build/stage.py`](windows33/build/stage.py): exact executed source; not generated SSH payload or run data.
- [`windows33/build/launch.py`](windows33/build/launch.py): exact executed source; not generated SSH payload or run data.
- [`windows33/build/collect.py`](windows33/build/collect.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/windows_controller.py`](windows33/gate/windows_controller.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/control.py`](windows33/gate/control.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/cases.py`](windows33/gate/cases.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/mtime.py`](windows33/gate/mtime.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/admission_counts.py`](windows33/gate/admission_counts.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/port_admission.py`](windows33/gate/port_admission.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/stage.py`](windows33/gate/stage.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/start.py`](windows33/gate/start.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/collect.py`](windows33/gate/collect.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/terminal.py`](windows33/gate/terminal.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/check-local.py`](windows33/gate/check-local.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/overlay/posix_persist.py`](windows33/gate/overlay/posix_persist.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/overlay/posix_suite.py`](windows33/gate/overlay/posix_suite.py): exact executed source; not generated SSH payload or run data.
- [`windows33/gate/overlay/timing500.py`](windows33/gate/overlay/timing500.py): exact executed source; not generated SSH payload or run data.
- [`windows33/checks/check-dispatch.py`](windows33/checks/check-dispatch.py): exact executed source; not generated SSH payload or run data.
- [`windows33/checks/bind-plan.py`](windows33/checks/bind-plan.py): exact executed source; not generated SSH payload or run data.
- [`windows33/historical/expanded_controller.py`](windows33/historical/expanded_controller.py): exact executed source; not generated SSH payload or run data.
- [`windows33/source-manifest.json`](windows33/source-manifest.json): source provenance/invocation metadata, not runtime observations.
- [`windows33/INVOCATION.txt`](windows33/INVOCATION.txt): source provenance/invocation metadata, not runtime observations.
- [`windows33/historical-to-executed-controller.diff`](windows33/historical-to-executed-controller.diff): source provenance/invocation metadata, not runtime observations.
- [`windows33/package-inventory.json`](windows33/package-inventory.json): source provenance/invocation metadata, not runtime observations.
- [`timing500/timing500.py`](timing500/timing500.py): tested helper/generator/offline analysis source.
- [`timing500/prepare_overlay.py`](timing500/prepare_overlay.py): tested helper/generator/offline analysis source.
- [`timing500/decode_timing.py`](timing500/decode_timing.py): tested helper/generator/offline analysis source.
- [`timing500/analyze_measurement.py`](timing500/analyze_measurement.py): tested helper/generator/offline analysis source.
- [`timing500/compare_final.py`](timing500/compare_final.py): tested helper/generator/offline analysis source.
- [`timing500/native_check.py`](timing500/native_check.py): tested helper/generator/offline analysis source.
- [`linux/driver-3fd.sh`](linux/driver-3fd.sh): executed source driver, not its logs/results.
- [`linux/cc-proof-3fd.py`](linux/cc-proof-3fd.py): executed source driver, not its logs/results.
- [`linux/driver-0da.sh`](linux/driver-0da.sh): executed source driver, not its logs/results.
- [`historical-4ca/posix_persist.py`](historical-4ca/posix_persist.py): historical frozen input, identical tested 500 overlay input.
- [`historical-4ca/posix_suite.py`](historical-4ca/posix_suite.py): historical frozen input, identical tested 500 overlay input.
- [`historical-4ca/extended_coverage.py`](historical-4ca/extended_coverage.py): historical source binding only; NOT EXECUTED by final33.
