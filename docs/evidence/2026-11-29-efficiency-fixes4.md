# W173 / W171 — fourth efficiency fixes and qualification

**Scoped E7/D5/N1 qualification PASS. Full and focused sources remain distinct. Remote and retained-bulk cleanup are complete; local workroot cleanup follows the docs merge.**
Purpose: close E7/D5 in W173 and the N1 portion of W171 from the
[fourth review](2026-11-29-efficiency-review4.md). Three Sol light agents
implemented and cross-reviewed [E7](2026-11-29-efficiency-e7.md),
[D5](2026-11-29-efficiency-d5.md) and [N1](2026-11-29-efficiency-n1.md).
Their changes and subsequent fixture corrections have scoped source reviews.
Every original attempt below retains its own source, failures and limitations.
No live speedup, whole Stage 3, hardware-RDMA or alpha acceptance is claimed.

## Sources and final gate inventory

| Source | Identity / role |
| --- | --- |
| Review baseline | `d7529ac5aac908da18fec46b11508f4c4463978d` |
| Original frozen candidate | `fa8f5b7a277079f35f7ba52d19ca792c2c6a40a6`; tree `3622829b8689446714dd7530d59df790e0071412` |
| Intermediate corrected candidate | `ba019afffb387298aa96a5265540adff7a4103ee`; tree `744c276b0dafce92f51900f8120ce802fb9f3ea2`; D5 declaration corrected, wave 159 incorporated |
| Failed selector candidate | `445786ddec59830f09b855f5984907706ed8e024`; tree `79bf8e269e83509cfbc9773d0fa2ab29cc546ab7` |
| Corrected early exits | `0c69eb277d51e88ab45edb08d47aefcc85a12968`; evidence retraction `07bb973fe75bfdaa060afc9a51d2002e9a76b5a1`; merged at `05f0c06726189d975b28aa295d86b5f157b37710` |
| Wave 160 devel integration | `e17d627b9` (wave 160), incorporated by `07d310890135a92e233d421d44aca427bc65f9f9` before final freeze |
| Wave 160 tested candidate | `fbd7a628924813130dd298c2cd998ae39a23a021`; tree `04641fdb4658cf5d252ca728efe43a4c33397bf6` |
| Evidence-only integration | `9e241a06204f583b203e2c079098cd1d9e538d24`, incorporating devel `22d7a1f730bbba9e32d565070995b33bab8bb450`; three evidence/helper additions only |
| Wave 161 full-suite tested freeze | `5ea4cfef69c58d89c5bde27d81b7a528f71eb75e`; tree `9d28d642360b7864826aa9c01b24734917f254c7`; incorporates canonical `0908af396baab1ae51f50920fbfb8f0c14ee84a5` (K206), integration `c2289b95ba3052bbf4e5b4a480014c75c17d1f73` and checked generated graph/architecture |
| Wave 162 focused integration freeze | `bc32f93f7f26c17af743b3da2247d275f317a847`; tree `225bbf081daee6a67438bffaed153f384fd1166b`; incorporates canonical `bcea02e01014b77f33d84416209ba8a301a8fbae` |

The full-suite frozen inventory is **951 native commands, 90 default TSan selections,
102 default ASan/UBSan selections**. The earlier fbd inventory was 949/90/101.
Counts alone are not execution results.
Waves 159/160/161 include other product changes: earlier results
must not be promoted to the current source or treated as identical-product runs.
`devel-evidence-delta.json` covers only fbd→9e241: that delta consists of the
K205 dated evidence page and `matrix_table.py`/`run_combined.sh`; product/build/test
paths remain identical. Helpers passed separate Python3.9 AST / `bash -n` checks.
Those earlier full gates remain bound to **fbd**, never relabeled as runs of
**9e241** or **5ea4**.
Final2 receipts retain the passing sanitizer and incomplete native attempts;
full-suite qualification is accepted only on **5ea4cfef** as recorded below.
The newer wave 162 integration is reviewed and validated separately; it is not
a full-suite rerun of the eventual merge head.

## Changes and retained constraints

E7 replaces repeated sorted-array shifts and restart scans with append-only
entries, bounded AVL lookup, a once-per-entry ancestor cursor and allocation-free
final heapsort. Entries grow 328→344 bytes and inline storage grows 16,384 bytes.
The unchanged 16 MiB heap cap admits 32,768 entries under doubling; simultaneous
old/new allocation charging and caller caps remain enforced. Added metadata can
cause earlier FULL fallback at a tight caller cap; this cost is not hidden.
Synthetic closure visits 4,096 entries versus 8,394,752 original done-bit checks.
That is helper work, not measured live latency or throughput.

Real incremental coverage preserves all original **1,100/1,100/1,100/80** directory
cases, their files/sentinels, topology, three builds and fresh-fold/refolded
assertions. Four explicit commands isolate these cases under **five seconds each**;
the default IO command keeps its prior non-dirty fixtures. Both default sanitizer
lists explicitly include all four instrumented cases. Unknown/multiple selectors
return 2. Subtree/sort negatives execute only their relevant unchanged oracle;
forced-FULL retains the full-size descending case and specific rejection marker.
No existing budget, warning, assertion, deadline or selector is waived.
The [cost correction](2026-11-29-query-negative-test-cost.md) retains the
original same-host comparison: old IO 1.1–1.2s versus combined fixture 6.4s;
old subtree/sort negatives 2.5/2.6s versus 10.1/10.5s. The repeated execution
was removed; the full-size fixtures remain independent required commands.

D5 replaces seven local BE64 helpers with existing alignment-safe shared helpers.
Source review confirms unchanged field offsets, lengths and guards. Independent
byte oracles, unaligned offsets, canaries and five mutants check actual extracted
operation paths; dependency stubs do not establish full simulator integration.
The GCC11 fixture declaration fix matches the public array bound without changing
product code, compiler warnings or assertions.

N1 restores the 58-line/ten-effort landing page. All 243 original lines and 154
links are reversibly preserved in one dated checkpoint; structural bounds tests
resist renamed headers. At this qualification cutoff, K174 was **VERIFY / blocks
alpha yes / candidate run owed**, after wave 130 gate `31cc06b36`; its unmerged R3
checkpoint is historical. K190 was **OPEN and blocks alpha**. The original native
product failure and prior inconclusive attribution are retained; these scoped
checks close neither broader gate. Current verdicts belong to the
[K register](../status/alpha-1.0-2plus1-checklist.md) and linked owners.

## Original frozen fa8 attempts — sealed, source-bound

| Host / attempt | Exact result and qualification limit |
| --- | --- |
| fcstor003 sanitizer | Default **TSan 84/84 PASS**, **ASan/UBSan 96/96 PASS**. Added D5 fixture FAILs GCC11 compilation in both modes (`-Werror=array-parameter`); other focused checks pass. Seal **FAIL_OR_INCOMPLETE**, not aggregate PASS. |
| fstor007 native | **943/943, FAIL 2, NOTRUN 1, OVERBUDGET 3, STATUS FAIL**. Failures: K190 swept-base live and D5 GCC fixture. Hardware RDMA host-limit NOTRUN. Overbudgets: subtree 10.1/5s, sort 10.5/5s, IO 6.4/5s. Raw overlap flag retained; later sample attribution supports a queued wave160 controller/sleep children, with no observed competing build/test workload; limits below apply. |
| amd native | **943/943, FAIL 2, NOTRUN 2, OVERBUDGET 5, STATUS FAIL**. Failures: K171 progress stepped-harness hang and D5 GCC fixture. NOTRUN: hardware RDMA and store durability because TMPDIR is **not XFS**. Five overruns: pack progress 32.8/30s, subtree 11.1/5s, sort 11.3/5s, query delta 8.5/5s, IO 8.0/5s. Raw flags later attributed to task-descendant workers and apport with task-temporary path operands; attribution limits below apply. **No accepted AMD gate.** |
| node9900 admission | **NOTRUN**: actual external wave 159 TSan active; zero task build/test commands. Private Valgrind probe PASS is not qualification. Admission refusal driver rc1 is not a product-test failure. |

Raw fa8 attempts remain under `linux/efficiency4-20261129-fa8f5b7a2770-*` and
`amd/fetched-original/efficiency4-20261129-fa8f5b7a2770-amd-a1/`.
Full source/monitor guards were recorded; driver rc0 means collection completed,
not that qualification passed. Original failures and raw `overlap_free=false`
flags remain unchanged. fstor007's 148 samples identify one queued controller and
92 sleep children; captured wait logs show no start marker or competing build/test
workload. They do not prove zero resource use, immutable scripts for every instant,
or absence of short unobserved jobs, and explain away no timeout or overbudget.
AMD's 15 flagged samples / 24 observations comprise 12 recorded task descendants
and 12 kernel-reparented apport observations with encoded task-temporary paths.
Apport exe/cwd were opaque; no historical executable existence/ELF proof exists,
and later paths are absent. Standing desktop/Hermes identity stability proves no
inactivity. This is limited retrospective attribution, not external-load causation,
exclusive-host or performance proof; failures/overruns remain unwaived. See
`queue-controller-review/final-review.json`, `amd/original-final-report.json` and
`amd/original-all-flag-attribution.json`.

## Intermediate ba019 results — not final-source acceptance

| Host / attempt | Exact result and limit |
| --- | --- |
| fcstor005 sanitizer | **TSan 85/85 PASS**, **ASan/UBSan 96/96 PASS**; all supplementary focused checks and D5 native/TSan/ASan preflight PASS. Seal PASS, no audit blockers for this attempt. |
| fcstor004 native | **944/944, FAIL 0, NOTRUN 1, OVERBUDGET 9, STATUS INCOMPLETE**; full recipe rc3, driver rc0 for collection. Hardware RDMA host-limit NOTRUN; observed external workload, so `overlap_free=false`. Source/monitor coverage and gap checks pass, but independent audit is **AUDIT_BLOCKED**. |
| Both hosts, D5 focused | Corrected native, TSan and ASan operation fixture PASS on both hosts (six rc0 executions); no broader runtime acceptance inferred. |

The nine fcstor004 overruns are stop-progress 24.3/20s, txn-retire 10.8/10s,
D39 shards 56.8/45s, 32.3/25s and 10.8/10s, subtree 12.2/5s, sort 12.7/5s,
forced-FULL negative 13.5/10s and IO 11.0/5s. They remain failed qualification
conditions despite zero command correctness failures. The sealed archive hash is
`f040a6f8c1f74048fb29f33d09d94d6ada66dcefe95f83286fb6255095e1ae8f`.
See `linux-corrected/efficiency4-20261129-ba019afffb38-*` and
`intermediate-independent-audit-d5.json`; the combined audit is blocked by the
native attempt, while the sanitizer attempt has no blockers.

## Failed 445786 build and checked correction

Both fcstor003 and fcstor008 attempts are sealed **FAIL_OR_INCOMPLETE**.
Only IO preflight **build row 1/11** ran: `make -j16 tests/test_query_disk_io`
returned 2 after 6.410/6.375s. GCC rejected two `continue` statements left outside
an order loop removed by the selector refactor. All ten runtime IO preflight
rows and subsequent D5/default gates were **NOTRUN**, not timing passes.

The earlier local `syntax-a5.log` PASS claim was false: it contains those two
compiler errors; later shell commands masked the compiler status. The evidence
explicitly retracts that claim and preserves the failed log. AST/diff success
never establishes C compilation. This error is not excused by later success.

The correction changes only those two early setup-failure statements to `return`.
`CHECK` already increments failures; allocation failure still frees both arrays
and closes KV, and selected main returns nonzero. All normal workload/oracle
bytes remain unchanged; no residual `continue`/`break` remains in that fixture.
`syntax-a7-check-true.json` records an explicit checked compiler run, rc0 and
empty output. Independent parent whole-TU syntax at `05f0c067` also records rc0
and a matching source hash. Both checks are **syntax only**; Linux qualification
on the newly frozen combined source is recorded separately below.

Other original local failures remain recorded: macOS lacks the existing Linux
`fopencookie` API; the first diagnostic had a C-string escaping error; the first
recipe check rejected the unregistered N1 test; stale architecture mirrors and,
later, ledger ordering failed docs checks. Each was corrected and rerun explicitly;
none is a passing Linux attempt.

## Final method, evidence and open gates

Before full gates: frozen-source guards, source-only reconstruction from verified
immutable fa8 archive plus full-index patch, exact target tree/commit verification,
fresh EFS build, then all eleven IO preflight rows with unchanged budgets/markers.
Bounded preflight commands own new process groups; timeout kills only that group,
records FAIL and permits no retry/limit increase. Preserve the D5 triple preflight.
Run all current 951 ordinary commands and full default 90/102 sanitizer selections;
record every source ID, command index, NOTRUN reason, overbudget and diagnostic.

The first fbd native attempt on **fcstor008 is INCOMPLETE**: 949/949 commands,
FAIL 0, hardware-RDMA host-limit NOTRUN 1 (index 278), and four OVERBUDGET rows:
transaction retirement 10.2/10s (913), D39 shards 56.9/45s, 32.4/25s and
10.7/10s (914–916). Recipe rc3, STATUS elapsed 1,877s, outer command 1,895.66s;
driver rc0 means collection completed. These are unwaived qualification failures.
The new IO rows passed: old 1.0s; ascending/descending/mixed/deep 2.0/2.2/2.1/0.3s;
subtree/sort/fallback controls 1.5/1.5/2.4s. All eleven preflights passed on both
hosts, with unchanged limits. `final2-independent-audit-d5.json` is BLOCKED by
native budget/recipe consequences only; source/transport/monitor checks pass.

On the same fbd source, **fcstor003 TSan 90/90 PASS** (986s; outer 1,015.26s),
**ASan/UBSan 101/101 PASS** (615s; outer 733.58s), and all focused controls PASS.
Both hosts used Linux 5.14.0-687.39.1.el9_8 x86_64, glibc 2.34, GCC 11.5.0,
Python 3.9.25, private libfuse 3.16.2 and fresh source-pinned builds.
The sanitizer evidence archive SHA256 is
`a9667593cdf247d06d008300dd692aedcd04e0782684322edc5d5ad1dfcb4e99`;
the incomplete native archive is
`c6a8ba86e7fee996923acca412e7e400b4ce6d7be902a347fe342d776101cf1f`.
All binary hashes, per-command durations, seals and limits are in
`final2-receipt-summary-d5.json` and the two `linux-final2/` attempt directories.

Read-only timing triage found D39's two model files byte-identical since budget
calibration `c25975a368`, with deterministic CPU work and no sleeps/subprocesses.
The EPYC 7402P hosts fcstor004/008 both took about 57/32/11s, versus 33/18/6s
on EPYC 9274F fstor007; this supports a host-capacity mismatch, not a test-code
regression. Transaction retirement has existing quadratic fixture/backend work;
its test, KV memory backend and transaction source are unchanged fa8→fbd, but
that alone is not a product-wide attribution. No budget or workload is reduced.
The exact-fbd final3 node9901 plan was prepared and independently reviewed,
but was **SUPERSEDED UNLAUNCHED** when wave 161 landed; no remote setup or
attempt occurred. Its manifest/bundle remain recorded, not counted as a run.

The current final4 plan uses fresh native node9901 and sanitizer fcstor003
builds of **5ea4cfef**, including wave 161's metadata/client K206 fix, two new
ordinary tests and one new ASan selection. Historical fbd sanitizer passes are
not reused as combined-source acceptance. Parent and independent N1 source,
path/identity and manifest reviews PASS. Transfer manifest SHA256 is
`4ed9711206bd601e441f9a9b5cbe72c2bb7d0c2bcb115dc02aa5d803c5eafb2d`;
bundle SHA256 is
`0717ef181d9fb8c909bd7d1b19d41f139ac7d1ae8525a729d46c0f8f70b446ed`;
uncompressed full-index source patch SHA256 is
`bd2a2f5dab262665f44a615de7cc06cc43410c97cca1750425b015f6031dbe57`.

Node9901 (EPYC 9474F, XFS) has four standing orcd-mini servers and a FUSE client.
Their exact PID/starttime/argv/executable/cwd and executable hashes are protected
at every sample; no stop, reconfiguration or remount is performed. It is a shared
host, not an exclusive one. Four fixed capacity commands (10/45/25/10s) precede
IO/D5 preflights and the full native suite. Both hosts refuse observed external
workload, monitor failure or protected-service changes before the main suites.
Final4 is **PASS** on exact source **5ea4cfef / tree 9d28d642**:

| Gate | Result |
| --- | --- |
| node9901 native | **951/951, FAIL 0, OVERBUDGET 0, STATUS COMPLETE**; sole NOTRUN is hardware RDMA (index 278). Summary 1,834s; outer 1,846.89s. |
| fcstor003 TSan | **90/90 PASS**, summary 986s; outer 1,014.76s. |
| fcstor003 ASan/UBSan | **102/102 PASS**, summary 613s; outer 731.26s. |
| Capacity | 6.825/10s, 34.163/45s, 18.893/25s, 6.375/10s; original limits, no retry. |
| Supplementary | Both IO eleven-row preflights, D5 native/TSan/ASan, query-path and D4 controls PASS; source and monitor guards PASS. |

Node9901 has 192 logical CPUs / EPYC 9474F, Linux 5.14.0-503.38.1.el9_5;
fcstor003 has EPYC 7402P / Linux 5.14.0-687.39.1.el9_8. Both use GCC 11.5.0,
Python 3.9.25 and glibc 2.34; full topology, build, dependency and binary hashes
are in `final4-receipt-summary-d5.json`. All five standing node9901 services
were state S in all 190 samples, with unchanged identity/hash and no T/Z/missing
observations. CPU tick deltas are retained, not interpreted as inactivity.
No external-workload or observer errors were observed; sampled same-UID scope
is not an exclusive-host or universal service-health proof.

Sealed and fetched evidence is under `linux-final4/`: 133 native and 307 sanitizer
files verified. Native archive SHA256
`5794056830c95920e4528ddbd11884108df5170a7d3a67c747d2b06c3527aa36`,
seal `89ac1495611a5092a50f8cc52db2a4d464dd222d98c6b588d69badec8b228108`;
san archive `c08cb05bd8d61158958b521dce8ccf64633498c0a97b2ca105b631925ec61085`,
seal `d80b5c52106cc9f816d56e15e28d0931b0fe7c96abe554d5e4880c84ba39a2fa`.
`final4-independent-audit-d5.json` is **AUDIT_CHECKS_PASS**, blockers `[]`,
SHA256 `d99f0b77f619f40f3ff51e7c153abf3eecca4d81834ba7e6d2d332054528d7c1`.

### Concurrent wave 162 integration — separately qualified

Canonical devel advanced to `bcea02e01014b77f33d84416209ba8a301a8fbae`
while final4 ran. Its K190 reader change touches `src/server/raft_host.c`, two
GETCHUNKS tests, evidence helpers and documents/graph; it does not change E7/D5
implementation or native/sanitizer selection counts. Full final4 results above
remain bound to **5ea4cfef**. Combined-source review and focused checks are
recorded below with their own exact source/build identities.
Wave 162 retains **K190 OPEN** for size beyond a lost record and **reopens K144**.
Its fstor native records include two distinct overruns: original K131
rename-open 30.7/30s, and second-run K96 status-slots 10.6/10s. Neither disappears
because another check passed on rerun; there is no aggregate clean-budget PASS.

Independent interaction review found no E7/D5/N1 overlap or changed wire ABI,
pin lifetime or retirement ordering; only the collector and authority-window
recheck change. Coordinator source `0de3a7ab65d00c1fc44fe16635d36017ca5781f5` and canonical bcea have
identical `src/`, `include/`, `tests/` trees and Makefile. This equivalence does
not relabel either source's run. The combined freeze is **bc32f93f / tree225bbf08**.
`wave162-review/interaction-review.json` and `wave162-parent-delta.json` record
the review and exact path/blob comparison. No unrelated full-suite restart is
required by this bounded delta; a focused regression or wider product change
would require reassessing that decision.

Focused plan: fresh native node9901 build, IO eleven-row preflight, both codec
regressions, changed GETCHUNKS extraction cases, budget/read-site tests, all
three swept-base rounds, staged publication, retirement, simulator and five
reader mutants. Original native budgets remain unchanged; the mutant script
retains its existing 120-second child deadline, with whole-script time reported
without inventing a calibrated budget. The changed GETCHUNKS extraction tests
are **native-only**: they do not consume the usual sanitizer environment flags.
Fresh supported TSan selections cover IO/four dirty fixtures/read-sites/K190
live (seven); ASan/UBSan covers four dirty fixtures/simulator (five). Both codec
regressions run additionally in each supported mode. The exact selected PASS
set, build/source identity, instrumented symbols and compiler flags are checked.
This is focused integration evidence, never a second full-default suite.
The first node9901 focused attempt is sealed **AUDIT_BLOCKED**, not clean PASS.
All native checks, IO preflight, five reader mutants, seven TSan selections and
TSan codec checks passed before a genuine foreign wave 163 build started.
Five ASan selections returned PASS, but their command overlapped the foreign
process lifetime by about **10.73s**. Its first sampled detection occurred after
the command returned; starttime conversion (boot epoch1790970475, CLK_TCK100,
approximately one-second resolution) places the overlap within that command.
The driver refused the next step (rc1), so both ASan codec checks were NOTRUN.
The 141-file sealed/fetched attempt, raw external flag and blocked audit remain
unchanged. `wave162-external-refusal-review-d5.json` and independent
`wave162-review/partial-overlap-review.json` preserve the attribution and scope.
A display-only local poll JSON truncation error is also retained; its replacement
was read-only and changed no active driver/input/limit or process.

Native/TSan rows are eligible only for separately reviewed, pre-overlap acceptance.
ASan correctness results are retained but not used as isolated acceptance.
A separate fresh exact-bc32 ASan build on **fcstor003** completed **five selected
tests PASS** (7s; build+run outer125.46s), plus ASan D4 **1.22s** and D5 **1.27s**,
all rc0 with actual instrumented symbols and compiler diagnostics. No external,
observer or protected events were recorded. The clean completion is sealed and
fetched (57 files): archive SHA256
`5e9c0bc1571388726a66b142014d11b3bb0ae4f86a1108c9dd2ba3700e4a0567`,
seal `100be6dd49f773cc29fc708901a452024a72aee200eb363aa020ad60a00f781c`.
The composed scoped audit `wave162-focused-composed-audit.json` is
**AUDIT_CHECKS_PASS**, blockers `[]`, on exact **bc32f93f / tree225bbf08**,
SHA256 `9898dcf12d73a4f9046e8a10514e7b1558a0f33b644c8ec4f674b98145d90eab`.
It accepts only the original earlier native/TSan/IO rows and this clean ASan
completion. The original refusal and contended ASan row remain explicitly
excluded from clean acceptance. Neither a clean first attempt nor a full
latest-source default-suite rerun is claimed.

The frozen 5ea4 graph passes 13 graph tests and four label tests; recipe and docs
checks pass, with all **2,569** input hashes verified. Initial stale architecture
mirrors failed docs-check and were regenerated before the checked PASS/freeze.
Graph: 27,621 nodes / 113,281 edges, eight curated navigation checks, partial
`protocol.h` parsing, 100 symbol-less files, 3,880 unresolved calls and 4/26
paraphrase-owner routes. These are navigation limits, not runtime coverage.
The wave162 graph refresh passes 13 graph tests, four label tests and recipe/docs
checks: **2,574** input hashes verified; 27,652 nodes / 113,390 edges, 1,157
communities and 3,909 unresolved calls. Eight curated navigation checks pass;
the same partial parser, 100 symbol-less files and 4/26 paraphrase limits remain.
Closing evidence/status edits are outside graph input scope; their generated
architecture mirrors and documentation gates are checked before merge.
K206 remains VERIFY/blocks alpha with candidate run owed; K174/K190 and the
reopened K144 retain their separate obligations.

Raw evidence home (outside Git):
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes4-20261129/`.
It retains exact commands, environment/dependencies, source/build/binary and driver
hashes, sealed original/corrected attempts and transfer receipts. Same-UID sampled monitor observations cover
all preflight/command intervals but prove neither exclusive-host use nor universal
process visibility; preserve opaque/external records and their audit limitations.
Final acceptance cannot follow from driver rc0, source review or missing records.

The original canonical merge is `9451e13eb19cf0fd11e8453a15b98af1ad97f103`;
its dirt-preservation and branch-reachability proofs are in `merge-receipt.json`.
This docs-only follow-up starts from canonical
`3c8386d7270a451339dee8273724138ba0956b1a`, which contains later upstream product
changes outside this batch's qualification. No earlier run is relabeled as a run
of that source. K144/K174/K190/K206 and other gate states above are cutoff
history, not a live register: use the [current K register](../status/alpha-1.0-2plus1-checklist.md)
and [November ledger](../status/2026-11/ledger.md) for later dispositions and owed
candidate, hardware, performance, endurance/memory and broader acceptance gates.

### Actual cleanup and retained evidence

Cleanup outputs are under the external root
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes4-20261129/cleanup-preparation/`.
`remote-cleanup-completion-n1.json` records **21/21 removed**: fourteen owned
scratch trees and seven task transfer directories, followed by independent
lexical/resolved-path absence checks. SHA256
`f0832c4bbe8fd3c2a8392edc8a64ace82b28d4e273e2a009cf05850fbd000b0b`.
The original approval refusal and partial process-visibility refusals remain.
The initial 21-path preflight was accepted before the first removal; resumes
retain that historical barrier and hash-bound completed prefix, while every
remaining worker repeats fresh source/content/process/FD/mount/socket/tool
checks. A separately reviewed, opt-in fcstor004 classifier proves root-owned
SSH transport lineage; arbitrary application/SCREEN/PAM opacity still blocks.
Final five helpers closed rc0 on host completion; earlier sessions also closed
within their recorded bounds. Unrelated K201 work,
standing services, shared dependencies and the separate Windows soak remain
untouched; same-UID/opaque visibility limits are not universal absence proof.

`local-retention-pruning-execution-1796006071533111000.json` records **5,064 exact
files and six whole archives pruned**, with five old containers replaced by five
verified evidence-only containers. Receipt SHA256
`042c895add608e0c4dd9f867f7e9902be0c2e08a45a0bfcee1989fb087cf6722`.
`PRUNED.txt` lists every removed path/hash and old-to-surviving container mapping
(SHA256 `9c33b84cdc13491c6acee7128f1b64a0ab3282034583d694db4d9350191ea2fe`).
All historical text/logs/results/manifests/proofs remain; original K190 case339
retains **101 files / 10,064,522 bytes** for investigation, with every hash rechecked.
Build/store/payload/cache exclusions require exact source/producer proof, never
a filename suffix. The encoded cache transport was pruned only after retaining
a complete blob/source hash index and successful comparison/run records.

The final local workroot action is deliberately **after this docs merge**. Its
outside-Git receipt at `cleanup-preparation/local-cleanup-final-receipt.json`
will record fresh path/ref/tag/dirt/use checks and actual removal; this page
does not claim that future action complete. Review5
`work/efficiency-review5-20261129` and `outputs/efficiency-review5-20261129`,
canonical user dirt and retained evidence are outside that cleanup. No push,
deployment, other-session change or soak restart is authorized by this record.

## Reproduction — full suite on 5ea4cfef

Use a fresh Linux checkout of the exact tested commit, GCC with libibverbs,
libfuse3 and Valgrind headers; use an XFS scratch filesystem for store durability.
The tests create their own temporary stores/loopback fixtures with recipe-defined
transports and buffered/direct IO modes; this is not a deployed or hardware-RDMA
cluster qualification. Preserve the recipe budgets and sanitizer defaults. Set
`TMPDIR` to an owned scratch directory, `EFS_FUSE_PREFIX` to the installed libfuse3
prefix and `EFS_CLUSTER_SCRIPTS` to the cluster helper checkout. Exact dependency
and per-host build/binary hashes are in the sealed identity/preflight records.

```sh
export EFS_BUILD_JOBS=16 EFS_TEST_JOBS=4 EFS_SAN_JOBS=16
make -j16 all
make -j16 efsd
bash scripts/make_test_summary.sh
python3 tests/test_make_test_recipe.py
python3 tests/test_candidate_run.py
python3 tests/test_qualify_driver.py
python3 scripts/gen_settings.py --check
make docs-check
bash tests/sanitizer_check.sh tsan
bash tests/sanitizer_check.sh asan
python3 scripts/evidence/efficiency/status_index_preservation.py
python3 scripts/evidence/efficiency/review4_cost_probe.py --output /tmp/efs-efficiency4-new-output
```

Before the native suite, build `make -j16 tests/test_txn_retire`, then run
`./tests/test_txn_retire` (10s), and
`python3 tests/test_d39_model.py --shard 0/3` (45s), `--shard 1/3` (25s) and
`--shard 2/3` (10s). Record wall and child CPU time; a nonzero return, missing
PASS oracle or exceeded limit refuses admission. These capacity controls run
only on the native host, once, with no retry.

In each sanitizer mode, also run `tests/test_sim_be64_d5.py`,
`tests/test_query_path_linear.py` and `tests/test_sim_be64.py` with the mode's
`EFS_TEST_TSAN=1` or `EFS_TEST_SANITIZE=1` and
`UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1`; ASan focused runs also set
`ASAN_OPTIONS=detect_leaks=1:halt_on_error=1`. D5 additionally runs native
and both sanitizer modes before the suites. Execute the ordinary IO case, four
dirty selectors, three negative controls and unknown/multiple-argument refusal
before the full suites; the retained `io-preflight.py` records their exact
commands, markers, 5/10-second limits and checked process-group timeouts.
No sanitizer selector/timeout overrides are set. After recording evidence,
remove only the owned scratch trees and reproducible source/build transfers;
retain text logs, source identities and seals. Shared dependencies remain.

### Focused wave 162 checks on bc32f93f

Use a fresh checkout of **bc32f93f**, with the same prerequisites and job counts.
Run the IO preflight described above and these native commands sequentially;
limits are 30/30/30/5/25/5/10/30 seconds in listed order. Both codec scripts
have ten-second limits. The five mutant outcomes must each be an assertion
rejection, not a compiler failure. Record and preserve any exceeded limit.

```sh
make -j16 test-bins tests/faults/efsd efsd efs-fuse
python3 tests/test_getchunks_collect_retry.py
python3 tests/test_stage3_getchunks_proofs.py
python3 tests/test_getchunks_budget.py
python3 tests/test_k114_read_sites.py getchunks
python3 tests/test_k190_swept_base_live.py
./tests/test_pub_stage
./tests/test_txn_retire
./tests/test_sim
CC='cc -v' python3 tests/test_sim_be64.py
CC='cc -v' python3 tests/test_sim_be64_d5.py
python3 scripts/evidence/k190/reader_mutants.py
EFS_SAN_ONLY='query_disk_io query_dirty_ascending query_dirty_descending query_dirty_mixed query_dirty_deep read_sites_getchunks k190_swept_base_live' bash tests/sanitizer_check.sh tsan
EFS_SAN_ONLY='query_dirty_ascending query_dirty_descending query_dirty_mixed query_dirty_deep sim' bash tests/sanitizer_check.sh asan
```

Use a fresh `EFS_SAN_LOGDIR` for each sanitizer command; its `build/` contains the
source-pinned instrumented tree. In each mode tree run both codec scripts again,
with `CC='cc -v'` and the corresponding supported mode/options listed above.
Verify compiler flags and exact mode-specific PASS sets; native-only extraction
tests must not be counted as instrumented. Do not set `EFS_SAN_BUILD` to reuse
an old binary, change standard time limits, or retry an assertion/race to green.
The task runner additionally records build/symbol hashes, source guards,
per-command time, exact markers and protected-service observations; those
records and the complete command plan are retained under `gates-wave162/`
in the external orchestration preservation archive.
