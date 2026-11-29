# Second efficiency fixes: integration qualification

Purpose: qualify E3, E4, D3 and H1 from the
[second efficiency review](2026-11-29-efficiency-followup.md).
Verdict: **PASS for the recorded native and sanitizer gates; hardware RDMA NOTRUN**.
The original full attempt remains FAIL. No live performance, soak or broader
Stage 3 acceptance is claimed.

Four Sol light agents worked in isolated branches from wave 158
`08e7fd97ef0e098b537223c1547d1f96cd27dc26`. Parent review integrated the
handbacks and the documentation-only devel update `0f0a1c05b3747d2a599371dcb1e411846bef5bd9`.

| Item | Change | Focused evidence |
| --- | --- | --- |
| E3 | Sort bounded candidate pointers once, select the original cursor prefix, gather accepted rows once | [Packer](2026-11-29-efficiency-e3.md) |
| E4 | Combine append state expiry, caller and FIFO head selection in one scan | [Append queue](2026-11-29-efficiency-e4.md) |
| D3 | Share byte-wise integer primitives while preserving record layouts, validators and wide sum arithmetic | [Codecs](2026-11-29-efficiency-d3.md) |
| H1 | Refuse whole-image collector capacity doubling before uint32 overflow | [Snapshot growth](2026-11-29-efficiency-h1.md) |

The parent registers all four regression commands in `make test` with new budget
rows and builds the canonical navigation graph. Existing budgets, pass limits,
timeouts and attempt counts are unchanged. Baseline failures and killed mutants
remain in the individual reports. Full integration gates use the unchanged
default sanitizer selectors plus these four instrumented focused fixtures.

Parent review caught a narrowed codec return type changing addition promotion;
the corrected implementation and regression preserve the previous 64-bit sum.
An initial local documentation run rejected a newly introduced cross-directory
private include. The correction reuses the established byte-order interface;
the include allowance is unchanged. These were review/integration corrections,
not hidden passing gates.

Local combined native checks passed the four new regressions, existing packer
selection (21 mutants), budget and scheduling tests, recipe validation and
settings generation. The updated read-only diagnostic reports one pointer sort,
4,096 sorted references, seven accepted rows, 22,176 gather/copy bytes and exact
resume cursor seven; queue visits are 256 for an unrelated inode and zero when
globally empty; the synthetic 2 GiB growth boundary returns an explicit error
without reaching the allocator. Counts do not establish live latency or throughput.
Whole-image import currently has only test callers; production streaming import
is unchanged. The later Linux results below include its default regressions.


## Sources and exact equivalence

- Original sanitizer and failed full source: `6b286c46752893f45366a38ea73a811607ad87a9`,
  tree `903ffe4a440d5ba711351a396dd8842562794b6b`.
- Corrected full native candidate: `2d381d1390b93430432836aca520d7ebd454b616`,
  tree `57d7fe0be0fede3a7983745114cae0c48318ab65`; corrected scoped native PASS.
- Common fix base: `08e7fd97ef0e098b537223c1547d1f96cd27dc26`.

Read-only Git comparison confirms the exact six changed paths between original
and corrected source: `tests/test_pack_compact_progress.py`,
`docs/evidence/2026-11-29-efficiency-d3.md`,
`docs/evidence/2026-11-29-efficiency-fixes2.md`,
`graphify-out/GRAPH_REPORT.md`, `graphify-out/graph.json`,
`graphify-out/source-manifest.json`. No other path changes. The harness correction
uses the shared byte-order helper after deletion of the duplicate local `put`;
all 14 existing mutations and controls remain. This harness does not honor
sanitizer flags, so no instrumented result is inferred for it.

The following exact comparison returns 0: product `src/` and `include/`, Makefile,
budgets, full runner, default sanitizer script and all four new instrumented
fixtures are byte-identical between the two commits:

```sh
git diff --name-status 6b286c46752893f45366a38ea73a811607ad87a9 2d381d1390b93430432836aca520d7ebd454b616
git diff --exit-code 6b286c46752893f45366a38ea73a811607ad87a9 2d381d1390b93430432836aca520d7ebd454b616 -- src include Makefile tests/budgets.tsv tests/sanitizer_check.sh scripts/make_test_summary.sh tests/test_pack_attempt_cost.py tests/test_append_queue_scan.py tests/test_record_endian.py tests/test_kv_snap_growth.py
```

This establishes input equivalence for carrying the explicitly original-source
sanitizer result into final review; it does not turn the original full FAIL into
PASS. The corrected native result is established by its separate sealed run.

## Environment and commands

Original full: fstor007 (`fstor007-mgmt`), Linux
`5.14.0-687.66.1.el9_8.x86_64`; original sanitizer: fcstor003, Linux
`5.14.0-687.39.1.el9_8.x86_64`. Both report glibc 2.34, GCC 11.5.0 (Red Hat
11.5.0-14), Python 3.9.25, private libfuse 3.16.2 whose shared-library SHA-256 is
`fb55609c67087ec72de3338a7bf99e2c3ef87fba85cb65b70a1d3eac59bd6f7e`.
Preflight load averages: original fstor007 1.19/1.12/1.10; fcstor003
0.02/0.01/0.00; corrected fstor007 2.93/3.70/4.84.
Runs use isolated `/tmp/efs-eff2-<source>-<host>-aN` roots, private FUSE prefixes,
`EFS_BUILD_JOBS=16`, `EFS_TEST_JOBS=4`, `EFS_SAN_JOBS=16`, source/version overrides
set to the full tested commit and branch `agent/efficiency2-integration`.
Cluster helpers and valgrind headers come from the retained
`~/efs-artifacts/t1t4-gate-prereqs-20261128` package. Individual default fixtures
control their own topology, fixture sizes, I/O mode and private ports; there is
no universal fixed cluster/quota configuration for these 938 commands. This suite records hardware RDMA runs as NOTRUN/host limit; no hardware-RDMA
qualification is claimed. No default timeout, budget, lease, bound, selector or attempt
count was raised.

The full driver intends these exact commands in order:

```sh
make -j16 all
make -j16 efsd
bash scripts/make_test_summary.sh
python3 tests/test_make_test_recipe.py
python3 tests/test_candidate_run.py
python3 tests/test_qualify_driver.py
python3 scripts/gen_settings.py --check
make docs-check
python3 -m py_compile tests/test_pack_attempt_cost.py tests/test_append_queue_scan.py tests/test_record_endian.py tests/test_kv_snap_growth.py
```

Sanitizer commands are the unchanged default `bash tests/sanitizer_check.sh tsan`
and `bash tests/sanitizer_check.sh asan`, each followed by the four
`python3 tests/test_{pack_attempt_cost,append_queue_scan,record_endian,kv_snap_growth}.py`
commands individually. TSan focused compiles use `EFS_TEST_TSAN=1`; ASan/UBSan
focused compiles use `EFS_TEST_SANITIZE=1`,
`ASAN_OPTIONS=detect_leaks=1:halt_on_error=1`; both set
`UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1`. The sealed executed driver,
configuration, selector lists, per-command environments and `results.json` give
exact invocations; no selector override was used. Temporary fixture compiler
outputs are removed by their committed tests.

## Original outcomes (immutable)

| Check | Source / verdict |
| --- | --- |
| Default TSan | Original 6b286: PASS, 84/84 selectors, original VERDICT PASS; outer rc 0, 981.047s |
| Default ASan/UBSan | Original 6b286: PASS, 96/96 selectors, original VERDICT PASS; outer rc 0, 712.860s |
| Four focused fixtures under each mode | Original 6b286: all eight PASS, each rc 0; instrumentation flags audited |
| Full builds | Original 6b286: both rc 0 (`all` 17.687s, `efsd` 0.370s) |
| Full default suite | Original 6b286: FAIL, all 938 timing indices present, one failure, no OVERBUDGET; outer rc 1, 1886.243s |
| Original failure | Index 443, `python3 tests/test_pack_compact_progress.py`, rc 1, `ValueError: substring not found` before C compilation |
| Original hardware support marker | Index 278, `python3 tests/test_qualify_rdma_live.py`: RDMA hardware NOTRUN, recorded host limit |
| Original remaining support commands | NOTRUN: wrapper aborted after its source guard rejected its own generated `tmp/fail-443.log` |
| Corrected full native | 2d381: PASS within recorded scope; 938 scheduled/completed unique indices, FAIL 0, OVERBUDGET 0, NOTRUN 1 / HOSTLIMIT 1 (278 hardware RDMA); runner rc 0, 1877.289s |
| Corrected harness regression 443 | 2d381: rc 0, 24.7s within unchanged 30s budget |
| Corrected outer/support commands | All nine outer commands rc 0; source/driver/monitor closure present |
| Corrected independent audit | AUDIT_CHECKS_PASS, no blockers; separate direct raw-record review PASS with hardware RDMA NOTRUN |

The original wrapper traceback is
`AssertionError: ('unexpected untracked path', 'tmp/fail-443.log')`.
Final source/monitor closure and `complete.json` are absent for that interrupted
attempt; independent audit therefore retains its FAIL/incomplete blockers.
Neither a successful build nor all other rc-zero rows replaces the failed
command or supplies the later support checks. Corrected source and wrapper have their own complete record, independently
reviewed below.

## Binary and evidence identities

Original binary `--version` strings identify full source 6b286 and branch above;
standard binaries were built `2026-11-29T14:56:40Z` on fstor007-mgmt, TSan
`2026-11-29T14:56:42Z` and ASan `2026-11-29T15:13:08Z` on fcstor003. Recorded
version and ldd invocations return 0. Corrected standard binaries identify
source 2d381, built `2026-11-29T15:34:07Z` on fstor007-mgmt with version/ldd rc 0.
Representative SHA-256 identities:

| Mode | efsd | libefs.a |
| --- | --- | --- |
| original standard | `5ed95286fe05fe0eeba636b274d4050ad66915918f185569f77292e9b27332f1` | `18676c7e916aabdd60fa91eff02ff826a35e42a27a0153b27e05c4011212ab76` |
| original tsan | `eb3f6b52b8e1b7035fc922137f6d358e0a927dbbfc217576c921614e4ba7af8e` | `16c12e283723a33078c19bae4709fcbccae1e7f01dcc84d7dea43cd587c4e6d4` |
| original asan | `9738c8521a52ba4030f00b7f64a9f6eb36f4b17414c424e3dd8fcd81e1ae9502` | `e1149d8f9bb3662035a4c3148ebe12ed33a4f532a7b8831d5d769d2242be8f89` |
| corrected standard | `bca76042d4881876e3eabe0382e28db136cda6d3912b6aa8d98f452c4ef97ad7` | `7d76f3a2c71babfd941fd080ffafb96ffdf4211a1823f6406aeb79b44b814575` |

All five binary identities (`efsd`, `efs-fuse`, `efs-mgmt`, `tests/faults/efsd`,
`libefs.a`) are retained in each `binary-identity-<mode>.json`. Corrected standard `efs-fuse` SHA-256 is
`140a2fbb27777f0b48e62c70e15cb96f492780cc04809438a6121c967df6fc55`;
`efs-mgmt` is `f2f914b5e2c1cddab21b6c06e0d8ef24efdd54b9603a0a050afdcd283e9b73e6`;
`tests/faults/efsd` is `f5d4bf0ed361eea875d231ed966e99a335e91f38e3980e1ffd206dc7c9ba3721`. The independent audit is records-only; runtime roots
are retained and have not been freshly rehashed by this utility.

Raw sealed directories are under the coordinator workspace
`outputs/efficiency-fixes2-20261129/linux/` (original attempts) and
`outputs/efficiency-fixes2-20261129/linux-corrected/` (corrected), and on their named hosts under
`~/efs-artifacts/` using these same directory names:

| Attempt directory | SHA-256 of SHA256SUMS | Files |
| --- | --- | --- |
| `efficiency2-20261129-6b286c467528-fcstor003-a1` | `c2cdedee1d2ae69ad32f11fd1c01bc63033561a6adcbb2d1879100b710351e35` | 250 |
| `efficiency2-20261129-6b286c467528-fstor007-a1` | `1a3b9487713b12085f6b6c6b95ec91260c048e0d27ce99785959d1e571effa18` | 43 |
| `efficiency2-20261129-2d381d1390b9-fstor007-a2` | `2ac6aa246c324e83fa1ad74bf10f969e720f3192eb7741af5cfc76e606b7ecd5` | 66 |

The original transfer manifest pins bundle SHA-256
`9e79a3442ff2d0860ce51776916a847f826b1680d329155b0310cfb03676ef35`.
Corrected transfer bundle SHA-256 is
`aaaad6a327446f4477e46b9d44f7662613c749b9864752c3c09e854b2acc3190`;
its base source archive is pinned to
`e259e1085770623541bfb163c08b03b2aecc503ec24bc67b1469c1b8403a09f2`,
with `source.patch.gz`
`208bc5a6d5001552122aaad4e6e3453ed21e505e08f092d1336a8026869fb9dd`.
All original and corrected manifest-listed file and fetched archive hashes were independently
verified. Audit `original-attempt-audit-v3.json` retains sanitizer
`AUDIT_CHECKS_PASS` and original full `AUDIT_BLOCKED`; v1 and the intermediate
v2 report are preserved unchanged. The audit independently compares tracked
hashes against pinned Git blobs and reconstructs all 938 exact source recipes,
including constrained GNU make variable expansion. Corrected audit
`corrected-attempt-audit.json` reports AUDIT_CHECKS_PASS with no blockers.
A separate direct raw-record check, `corrected-independent-review.json`,
reverified all 66 sealed files, exact index set, timing/failure/budget/support
markers, nine outer results, source/driver closure, monitor coverage and six-path
source delta. These audits do not promote rc 0
without command, selector, environment, source and monitor checks.

## Limitations and remaining gates

The completed sanitizer monitor has 135 samples, maximum gap 15.013044s and
covers the active interval; zero external workloads were observed within its
same-UID scope. All 540 opaque process-field observations across those samples
are retained and explicitly unclassified. They limit visibility; they do not
establish a fully quiet host or exclusive use. The legacy
`protected_identity_preserved` field means observer-error-free in this harness,
not verification of protected session identities. The failed full attempt has
132 samples, maximum gap 15.013079s and lacks final active-interval coverage;
its missing closure continues to block promotion of that original attempt.

A corrected native unit harness pass does not qualify hardware RDMA: the
recorded host-limit marker must remain explicit beside any 938-command completion
statement. The completion counts above retain that distinction.

The corrected monitor has 148 samples, maximum gap 15.013412s, covering command
start `1795966447.5993545` through end `1795968375.1429448`; the recorded sample
interval is `1795966447.5540187` to `1795968375.5260782`. No external workload was
observed and no observer error file exists. All 592 opaque observations across
those samples remain explicitly unclassified and retained. The same-UID and
records-only limitations above apply; no exclusive-host or zero-load claim is
made. Corrected source guards at command boundaries/final seal are clean.

Corrected native qualification and the independent source/binary/monitor records
review PASS within this scope. No live performance reduction is inferred from
deterministic operation counters; no hardware-RDMA pass, new memcheck gate, soak
or broader Stage 3 release verdict is added by this qualification. Whole-image
collector growth is exercised through its test callers; production streaming
import is unchanged and is covered by the default Linux regression selection.

## Navigation, review and retention

The canonical graph was rebuilt for the corrected harness and checked: 13 graph
tests PASS, four display-label tests PASS, all 2,526 input hashes match. It has
27,368 nodes, 112,440 edges and eight known-bug navigation entries. Existing
parser gaps remain: `protocol.h` partial parsing, 101 files without symbols and
3,840 unresolved calls. Navigation edges and curated test links are not runtime
coverage proof. The corrected Linux documentation check passes. Final evidence
and status edits are outside the graph input scope and do not change product,
build, default sanitizer or test inputs.

Independent agents reviewed all four fixes and their baseline/mutation evidence.
A final independent review checked the corrected sealed records directly, in
addition to the records audit; neither found a remaining qualification blocker.
The original harness failure, original wrapper failure, initial include-boundary
failure and narrowed-sum review correction remain recorded above and on the
individual evidence pages.

Raw evidence, all attempts, audit reports and scripts are retained outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes2-20261129/`.
The four child branch handbacks are preserved as verified recovery bundles under
`recovery/`. Focused logs formerly under task `/tmp` or `work/` paths are copied
byte-for-byte into `agent-evidence/{e3,e4,d3,h1}/` (E4's original checksum file is
named `ORIGINAL-SHA256SUMS`). Original local preparation failures remain retained.

The qualified fixes merged into local `devel` at
`fb22d5f1f898224ed1035032214b9dcab75b8f43`; the guarded merge preserved existing
uncommitted work. Three terminal Linux source/build roots and four reproducible
transfer archives were removed after fresh tracked-source, inventory, process
and mount checks. Every sealed evidence hash was verified again afterward.
Shared dependencies and other sessions' work remain. The first cleanup attempt
stopped before deleting anything because its SSH observer-name check omitted
fstor007's recorded `sshd` spelling; the narrow ancestor check was corrected.

Exact remote removals are recorded in `PRUNED-fstor007-1795968991.json` and
`PRUNED-fcstor003-1795969003.json` under the external evidence root, with separate
remote copies under `~/efs-artifacts/efficiency2-20261129-cleanup-receipts/`.
Local scratch disposition is recorded in `PRUNED.txt` and `local-cleanup.json`;
branch recovery bundles, copied focused evidence and retained orchestration
remain outside Git. Sealed attempt directories are immutable and contain no
cleanup-receipt edits. The final documentation update changes no qualified
product, build, test or graph inputs.
