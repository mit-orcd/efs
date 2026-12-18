# Project rules

## Choosing tests

For a code change, start with [Choose tests for a change](docs/how-it-works/testing.md#choose-tests-for-a-change).
Use `python3 scripts/tests_for.py SUBSYSTEM` to list the existing commands for the
changed component and affected callers. Add the mounted POSIX case or fault scenario
that observes the changed behavior. Choose a fixture by capability (for example,
two independent mounts or a working RDMA path). In the handoff, name the behavior
tested, the result and any required coverage still outstanding. Follow the merge
or release gates for the stage being claimed.

## No backward compatibility

EFS is not in production. Unless the user explicitly says otherwise, never
design, implement, test or require backward compatibility: no preserved old
log, store, snapshot, wire or row encodings, no migration of retained data,
no downgrade support, no mixed-build clusters, no old-client fallbacks. A
format or placement change takes effect on a freshly formatted cluster.
Keep fail-closed refusal: a binary meeting an encoding, store or peer it
does not support stops with a clear error and never silently skips or
misreads it. Do not add legacy-compatibility gates to reviews or plans.

## EFS backing storage

On every host, including private test and fault fixtures, use the host's
designated local EFS data volume (for example, `/data1`) and its assigned store
subdirectory for all EFS daemon backing stores. Before starting any daemon,
check that the data volume is mounted at the expected location and that both
the volume path and the assigned store path exist and are writable by the
daemon's user. If either path is missing or unwritable, stop the run and report
the exact path. Never create a missing data volume or numbered slot, and never
fall back to `/tmp`, NFS scratch, a home directory, or any other directory.
The one thing a run creates is its own run directory under a verified, mounted
volume, as listed under "Store locations" below (tracker rule MKDIR, D114).

On ORCD, use `~/orcd/scratch/efs/` for results, temporary files, raw evidence,
analysis, source code, build outputs, and binaries. This NFS directory must
never contain EFS daemon backing stores.

Check the actual store paths resolved by the test harness before launch,
including paths derived from `TMPDIR`. If the harness cannot use the designated
backing-store paths, stop the run.

The test fixtures take the run's store directory from `EFS_STORE_ROOT`: set it to
that directory before `make test`, `make test-long` or a single daemon test.
Without it no test daemon starts, and there is no fallback. Temporary work directories may use `TMPDIR`.

Store locations:

- Test hosts with an `/data1/efs` tree: the assigned store directory is
  `/data1/efs/runs/<run>`, one directory per run. Create a missing directory
  of the path layout (tracker rule MKDIR, D114) only on a verified, mounted
  data volume; if the volume itself is missing or not mounted, stop and
  report it.
  Log in as the account that owns `/data1/efs` (the EFS service account, or on
  ORCD your ORCD user); a personal login account usually cannot write there.
- ORCD storage hosts with numbered data slots: the assigned store directory is
  `/data1/NN`, the slot your run owns (D47).
- Cleanup time (tracker rule CLEAN-IN, D114): after checking a host out, clean
  earlier runs' stores, mounts, logs and binaries before use; remove nothing at
  release. Removals the owner orders (such as D136 and D140) are separate,
  listed and by exact name, not routine cleanup.
- Never place a run's stores beside the live cluster's or live client's paths
  on a host that runs one.

## EFS client mount points

Create every EFS client mount point where the host's tracker entry
(`mount_root`) puts it: `/data1/efs/mounts/<run>` on hosts with that layout,
`/tmp/efs/mounts/<run>` on fcstor003 to fcstor006, the only fcstor hosts that
may mount (D114, D117; fcstor007 to fcstor015 are servers only). This holds for
private clusters, benchmarks and test fixtures. Before mounting,
verify the designated data volume is mounted, create the mount directory there
if needed, and check the resolved path that the client or harness will use.
If the directory cannot be created or used, stop before mounting and tell the
user the host, exact path and error. Never substitute scratch, home or any
path other than the host's `mount_root`; `/tmp/efs/mounts/<run>` is allowed
only where it is the tracker's `mount_root` (fcstor003 to fcstor006).

## Evidence and reproducibility

Commit concise evidence summaries and clear reproduction instructions. Do not
commit raw run artifacts, including daemon/build logs, profiler recordings,
packet captures, syscall traces, per-operation dumps, generated test payloads,
or copied runtime storage (Raft/WAL/data directories). This applies to both
`docs/` and `results/`, including compressed files and symlinks to raw captures.

A committed evidence summary must state:

- The purpose, linked W/D item or release gate, and PASS/FAIL/NOTRUN verdict.
- The exact tested source commit, relevant changes, and binary/build identity.
- The environment: cluster/hardware, topology, configuration, enabled features,
  transport, buffered/direct I/O, and fixture size/quota.
- Exact commands or a committed reproduction script, prerequisites, workload,
  concurrency, durations/deadlines, expected checks and cleanup instructions.
- Results and relevant failures, baseline/comparison, limitations and remaining gates.

Keep reproduction scripts in the repository; keep their raw output outside Git
or under ignored `/artifacts/`. Where raw captures are retained externally,
record their location and useful hashes in the summary. Reproduction must not
depend on an unavailable private capture. Small deterministic regression
fixtures needed by tests are source assets, not run artifacts.

On test hosts, `/data1/efs` holds only infrastructure at the top level:
cluster stores (`n1`–`n4`), `src`, `releases`, `devops`, `deps`, `logs`,
mounts, client directories and VM images. Raw evidence that a summary cites
goes under `/data1/efs/evidence/<name>` (cite that path). Scratch run trees
for build products and other non-store artifacts go under `/tmp` or a run
directory that is deleted when the run ends.
Never leave work directories at the top of `/data1/efs`.
Raw data on hosts is not kept once the work that produced it is merged into
devel and its summary records how the data was generated (commit, build,
commands or script, environment). From then on the whole run directory,
`/data1/efs/evidence/<name>` included, may be deleted, even if a page still
cites its path; a cited host path may no longer exist, and the method on the
page is what reproduces it. Keep raw data only while its work is unmerged or
a page marks it as kept for an open investigation.

Raw evidence committed before 2026-10-21 was moved off devel. It is preserved
unchanged at tag `archive/raw-evidence-20261021`; read
it with `git show archive/raw-evidence-20261021:<path>`. Devel keeps the
summaries under `results/`, and links to removed files name the archive path.
Keep unresolved findings and release verdicts traceable. Do not treat missing raw captures as a passing gate.
A session reports a changed status page or verdict in its hand-over; the
coordinator updates `docs/status/README.md` and the K rows.

## Canonical defect-navigation graph

When `tools/graphify/scope.json` exists, rebuild with
`sh scripts/rebuild-code-graph.sh`, not the generic `graphify update .` command.
See `tools/graphify/README.md` for directed relationship semantics, known-bug
validation and local hook installation. Run `python3 tests/test_code_graph.py`
after rebuilding. Treat missing edges and parser warnings as coverage gaps;
curated test links and literal document mentions are not runtime proof.
Component known: start with `graphify explain <tag>`. Owner unknown:
`graphify query` with the symptom in plain words to locate it, then `graphify explain`,
both before the first grep or source read. Curated question routes
(`tools/graphify/routes.json`): for a recorded question in its recorded wording
the first NODE line names the owner (`owner=`) and the next command (`next=`);
other wordings mostly miss, so add a route when you had to search. A literal log line or error code: look the key up in
`docs/how-it-works/diagnostics.md` (or `grep -rn '<key>' src`), then
`graphify explain` the component it names. For a recurring failure, read its route in `docs/how-it-works/failure-routes.md` first. A `tested_by` edge is the test selector's catalogue
route, not coverage; one inherited from the parent tag is INFERRED and labelled
with the parent.
