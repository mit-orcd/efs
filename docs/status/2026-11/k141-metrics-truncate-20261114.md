# K141 metrics reporter truncation — November 14, 2026

Purpose: repair the AMD sanitizer-lane compiler failure in
[K141](../k/K141.md), preserving the metrics reporter's failure semantics.
Verdict: **PASS for T1's required gates**; independent tech-lead review remains
required before merge. This is not an alpha release verdict.
The K row links only the coordinator-owned ledger, not a task evidence page;
this dedicated evidence page is supplied without changing either coordinator file.

## Source and behavior

Base: `ac1862cc5e4200c0e8a055d03f650a559495d179`.
Branch: `codex/t1-metrics-ftruncate-20261114`.
Product and regression commit: `8af2129e8`.
Tested source / reproduction script commit:
`7e1af1aef5a0972f885b88f6a2b16d104fb00243`
(tree `4440c5a7d0b14a68d9050e52489e14400459d872`).
Later evidence/graph-only commits do not change the tested runtime bytes.

The brief's premise that `report_main` has an existing write-error handler is
inaccurate at this base: a failed/short `pwrite` simply falls through to the
mutex reacquisition and next timed reporting cycle. There is no diagnostic,
shutdown or error propagation path to reuse. The minimal repair explicitly
checks both publication operations and directs either failure to that same
epilogue. A failed `ftruncate` leaves the current best-effort snapshot potentially
incomplete (including an old trailing suffix) until a later successful report.
It does not stop the reporter or application, close the sink, retry in a tight
loop, or claim snapshot durability. This preserves the existing sink-error policy.

`tests/test_metrics.c` interposes only the reporter's wait/write/truncate calls
and invokes the actual `report_main` for two deterministic reporting cycles:
ENOSPC from truncation then success; EIO from writing then success; short write
then success. It requires two writes, truncation only after complete writes,
and an unlocked reporting mutex on exit. No sleep or bound increase is used.
Existing metrics modes, thread retirement, bounded file and overwrite refusal
checks remain in `tests/test_metrics.py`; its existing 5-second budget is unchanged.

The restored ignored-result baseline fails the fortified `-Werror` build.
The stop-on-error mutant compiles, then fails the two-write assertion with
SIGABRT, establishing a behavioral oracle beyond warning suppression.
The new behavioral assertions also pass on the old reporter when its compiler
warning is separately bypassed: retry semantics are deliberately preserved,
not a new policy. An ignore-result mutant with a warning workaround would be
behaviorally equivalent; no claim that the test distinguishes it is made.

## Environment and reproduction

Host: `maik@amd` (`amd-395`), GCC 15.2.0 Ubuntu 15.2.0-16ubuntu1,
Linux x86_64 kernel `7.0.0-42-generic`, AMD RYZEN AI MAX+ 395
w/ Radeon 8060S, 32 logical CPUs, 119 GiB RAM. Owned trees are on the home
filesystem (ext4); no `/data1` or `/data2` runtime paths were used.
Owned source/scratch: `~/efs-T1/`, `TMPDIR=~/efs-T1/tmp`.
Raw evidence: `~/efs-artifacts/T1-20261114/`; outside Git.
These are unit/build gates, not performance qualification. No cluster fixture,
RDMA transport or buffered/direct workload is needed for the metrics controls.
The full suites may independently report hardware/infrastructure limits.

All-user processes, mounts, listening ports, memory and disk activity were
inspected before acquiring the cooperative atomic directory gate
`/tmp/efs-six-tasks-20261114-amd.lock`, whose owner record includes T1 and this
chat's identity. Rechecks and batch inventories are retained. Initial uptime
showed 4 days 18 hours and load 0.24/0.14/0.10; no other six-task workload was
observed. Foreign idle sessions were retained. This gate does not exclude
external tech-lead sessions; no performance claim is made from these runs.

Source was copied using `COPYFILE_DISABLE=1 git archive REF | ssh maik@amd
'tar -x -C ~/efs-T1'`. Long batches run under named T1 `screen` sessions,
write command exit receipts, and release only their matching owned gate.
No foreign processes, stores or mounts are changed.

From this branch in the owned AMD tree, with GCC, Python, make, FUSE and
libibverbs development prerequisites:

```sh
export TMPDIR="$HOME/efs-T1/tmp"
python3 tests/test_metrics.py
python3 scripts/evidence/k141/metrics_mutants.py --output "$HOME/efs-artifacts/T1-20261114/controls"
make -j8 all
make -j8 efsd
make test
# Fresh archive copies at ~/efs-T1/san-tsan and ~/efs-T1/san-asan:
cd "$HOME/efs-T1/san-tsan"
make -j8 CC=gcc EXTRA_DEFS='-fsanitize=thread' LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=thread' test-bins
EFS_SAN_BUILD="$PWD" EFS_SAN_LOGDIR="$HOME/efs-artifacts/T1-20261114/tsan" bash tests/sanitizer_check.sh tsan
cd "$HOME/efs-T1/san-asan"
make -j8 CC=gcc EXTRA_DEFS='-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic' LDFLAGS='-lpthread -lm -ldl -libverbs -fsanitize=address,undefined' test-bins
EFS_SAN_BUILD="$PWD" EFS_SAN_LOGDIR="$HOME/efs-artifacts/T1-20261114/asan" bash tests/sanitizer_check.sh asan
```

Run the sanitizer modes serially under the cooperative gate. Prebuilt trees use
the script's own flags; `EFS_SAN_BUILD` validates the instrumented binary before
running the entire unchanged default list. Explicit log directories preserve
failures and prevent the script's default automatic directory deletion;
bulk build trees remain in the owned source root, separate from evidence.
The baseline compiler reproduction was:

```sh
gcc -std=c99 -D_GNU_SOURCE -D_FORTIFY_SOURCE=2 -O2 -Wall -Wextra -Werror -pthread -Iinclude -c src/common/metrics.c -o tmp/baseline-metrics.o
```

At the pinned base this exits 1 at the ignored `ftruncate`, before any source
change. The control script reproduces that warning using the annotated syscall
interposer and preserves build/run logs and source hashes for all three variants.
It uses a 5-second execution limit and never counts timeout as a killed mutant.

## Gates and remaining work

| Gate | Exit | Result |
| --- | --- | --- |
| Baseline compiler reproduction | 1 | Expected failure, unused result |
| `python3 tests/test_metrics.py` on fixed source | 0 | PASS |
| Restored baseline regression | 1 | Expected compiler failure |
| Stop-on-error mutant regression | 1 | Killed by two-write assertion, child SIGABRT |
| `make -j8 all` on AMD | 0 | PASS |
| `make -j8 efsd` on AMD | 0 | PASS |
| `make test` on AMD | 0 | PASS; missing external cluster scripts initially NOTRUN, see limits |
| `python3 tests/test_make_test_recipe.py` | 0 | PASS, local |
| `python3 scripts/gen_settings.py --check` | 0 | PASS, local |
| `sh scripts/rebuild-code-graph.sh` | 0 | PASS, local |
| `python3 tests/test_code_graph.py` | 0 | PASS, 13 tests, local |
| `make docs-check` | 0 | PASS, local |
| TSan full default lane on AMD | 0 | PASS, 66 run / 0 failed, 728 s; `apply_ring` ran |
| ASan/UBSan full default lane on AMD | 0 | PASS, 80 run / 0 failed, 514 s |
| `make test` with cluster prerequisite configured | 0 | PASS, complete rerun including cluster assertions |
| Committed compiler/behavior control script | 0 | Fixed build/run 0/0; baseline build 1; mutant build/run 0/-6 |
| Previously missing cluster stop/remount assertions | 0 | PASS with owned prerequisite |

The initial `make test` log contains a missing `~/git/cluster` prerequisite for
`test_cluster_stop.py`. Committed cluster scripts
`301e21671afec9025e8a1f08735e49bf6cac2a0c` were staged by `git archive` under
`~/efs-T1/cluster-scripts`, preserving the dirty shared local dependency checkout.
Its previously omitted assertions passed separately with
`EFS_CLUSTER_SCRIPTS="$HOME/efs-T1/cluster-scripts" python3 tests/test_cluster_stop.py`.
The other NOTRUN text is the documented scope of `test_qualify_rdma_live.py`:
its hardware-free fake-runner assertions all pass; it never performs live RDMA
qualification. No live RDMA coverage is claimed or substituted with TCP.

The complete TSan lane retains its stated limitations: data-race checking is
enabled, lock-order/deadlock detection is disabled by the existing lane, and
TSan does not model the apply-ring fences. The apply-ring torn-record stress
and expected plain-payload race control both passed. These are not claims of
exhaustive synchronization proof.

Graph limitations remain navigation gaps: 2,301 unresolved calls at the first
rebuild; graph-test paraphrases reached the owner for 3 of 16 wordings.
The large graph HTML is a community overview. None is runtime coverage proof.

## Identity, evidence and cleanup

Archive builds have `unknown` version/build strings because the copied trees
have no Git metadata. Exact efsd SHA256 identities are:

| Build | SHA256 |
| --- | --- |
| Normal, unchanged across both full normal runs | `994bdf7f7d7e9161dcd83879e07ff804e7ae1f8fd69ee7cc08260568d514c05b` |
| TSan | `4adbadf1be7f32769cce8229dc4da93288db9664d89a150bcb294d96ae7ae143` |
| ASan/UBSan | `c60020d0154b55cfbf8c5e56512accffe875f898f0e2bf7710c520059aae6564` |

The respective `normal-binaries-final.sha256`, `tsan-binaries.sha256` and
`asan-binaries.sha256` also bind efs-fuse and libefs.a. `tested-files.sha256`
was verified against the normal, TSan and ASan source trees before deletion;
all checks passed (`source-verification.log`). The tested mutant count is
one behavioral mutant killed, zero survivors, zero hangs; the compiler
baseline is a separate expected-failure control.

All 230 retained host evidence files are indexed by
`maik@amd:~/efs-artifacts/T1-20261114/SHA256SUMS`, whose SHA256 is
`1b7779755bcc73a3c02e8836f12e2ba588a31ef9044cdd7b1a704d6d99e26b03`.
This includes baseline/compiler and mutant logs, both normal gate runs,
both complete sanitizer lanes, launchers, exit receipts, binary/source
identities, setup and cleanup inventories. Local tooling logs are outside Git
at `/Users/mike/Documents/Codex/artifacts/T1-20261114-local/` with their own
`SHA256SUMS`. The authoritative brief was preserved unchanged; SHA256
`755dc177e08d3fd3d30bb87dc471ffdf4727d217a051e14f1ba814db911ec8de`.

Cleanup exit 0: after the last gate released its matching owner record,
all-user argv, accessible cwd/exe/FD links and mounts were checked. There
were zero references to the owned tree and zero owned mounts. Inaccessible
foreign `/proc` entries are explicitly recorded in `precleanup.json` rather
than represented as inspected FDs. No process was signalled. Only
`~/efs-T1` was deleted using `~/bin/edelete --force --delete`; its absence was
verified. This removed normal/sanitizer build bulk, temporary fixture stores
and the owned dependency copy. The separate evidence root was retained;
`PRUNED.txt`, `cleanup.log` and `cleanup.rc` record this. T1's gate is released.

NOTRUN limits: live RDMA qualification, performance qualification and
independent tech-lead review are not claimed. The missing cluster-script
setup was resolved, its assertions passed separately, and the complete normal
gate was rerun with that prerequisite. No remaining required T1 gate is
omitted. No merge, push, shared checkout edit, K-row/README/ledger-index edit,
timeout/budget increase or added sleep was made.
