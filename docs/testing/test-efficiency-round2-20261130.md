# Test efficiency qualification — 2026-11-30

Scoped qualification: PASS. All changes are reviewed and the required gates are complete.
Cleanup follows the devel merge; its disposition is recorded separately below.

This work improves three test paths: current-generation daemon-log reads,
run-local reuse of identical generated harness builds, and a conservative
sanitizer lane with at most two audited entries running together. Existing
coverage and limits are preserved. Product code comes from the recorded devel
merges; this work changes the test harnesses and their documentation.

## Tested source and scope

| Evidence | Exact source | Boundary |
| --- | --- | --- |
| Initial baseline | `d60ecf58727e4dd3d33a5e0235ed04b5ad1f40dd` | Historical timings only; product subsequently changed upstream |
| F1 | `daa1a225241121f7a0bb719aab2c3be54b98930a` | Original native setup failure retained |
| Corrected F2 | `e59b5da0b3d6cf6618a4d57b50372cfe6a21a1bf` | Completed earlier gates and matched sanitizer controls |
| F2 native control | `042fdb6050e9efaf77697919118bc4f7b0d4f16e` | Same-host 987-command upstream control |
| Earlier F3 sanitizer qualification | `60fbfb22eebb2deeb37cefffb6f49de31692e874` | 113 ASan/UBSan/LSan and 100 TSan; binaries retain this build ID |
| Earlier F3a native, live, RDMA and focused benchmark | `811111600f1a20d976731bf1620b19ed74cd7937` | F3a; tree `3de732c19f67972590b0905c54456dcb1661ee88` |
| Earlier integration and two K205 reruns | `0de6805fb810ec636ab8322f77821d15608a779f` | Includes upstream `eadae2e3bb26910f74e1e20d593544c22ddbbef8`; tree `a41840bcf61fc52d56d0ec275f31f0512e98c621` |
| Final F4 qualification and focused benchmark | `59d03e1f140daea9548ea7f54317420906b3d1a3` | Includes upstream `97a764cc1652ce6bd056438a983fe62c3d032129`; tree `ef5ee1c10714168685ec549a6650aa99ed5d121f`; every final gate uses this source |

Wave 188 changed append retirement, PREPARE validation and existing tests, so the
F2 timings were retained under F2 and fresh correctness gates were run. F3a differs
from the sanitizer source only in two regenerated architecture documents. All
2,888 files under Makefile/include/src/deps/tests/scripts are identical between
those refs (manifest SHA-256
`867a01e8acedbbf24235c22f2de51b1d2a0a4c26a9d30a64536e88aafb634c68`).
No binary or result is relabelled with a different source ID.

The later upstream merge changes only documentation and K205 reproduction
scripts. Its helper is used by two native tests, so those exact callers were
rerun on 0de6805fb with fresh binaries. Product, Makefile and tests bytes match
F3a. The new optional EFS_K205_LATE/EFS_K205_AFTER probe modes were unset and
are not qualified by these default-path reruns. The other added reproduction
scripts are outside the executed gate catalogues. Wave 190 then changed append reservation and cleanup retry handling, settings
and two existing tests before the merge. The merge guard refused the stale
expected devel head without modifying it. F4 integrates that wave and repeats
all required gates, including the full native catalogue containing both K205
callers. Earlier source identities and measurements above remain unchanged.
After F4, upstream `31af46be6e5d2513809ee7e9b2b32e7078e8ddf4` added
documentation and standalone evidence scripts under gate-budget, K218, K96 and
Stage 2. Product, Makefile, tests and the executed qualification drivers are
unchanged. Those changed scripts are not called by these gate catalogues; no
new host-runtime verdict is claimed for them. The graph and documentation
checks were rerun after integration. Final evidence/status edits and their
generated copies do not change tested runtime inputs.

Frozen qualification drivers verify all tracked source hashes before and after,
and record native binary SHA-256 identities. Sanitizer audits also verify every
copied tracked build input and the instrumented efsd, efs-fuse, efs-mgmt and
libefs.a. Focused measurements have separate source/tool identities. Gate build
records retain commands and toolchain information; a compiler executable hash
is claimed only where the focused benchmark actually records it.

## Coverage and implementation

All 986 unique upstream budget rows are byte-identical. All 987 original native
invocations remain, including the intentional duplicate directory-migration case.
Three new regressions each have a five-second, one-slot row, giving 990 commands
and 989 unique rows. The 113-entry ASan and 100-entry TSan literal catalogues are
byte-identical. Existing repetitions, seeds, stress durations, sanitizer options,
negative controls, deadlines and hardware gates are unchanged by these changes.
Upstream separately removed an unlogged Stage 2 OR peer-stop command; this work
does not claim to close the remaining rehearsal coverage.

- The log helper validates its owned launch marker, file identity and offset
  before reading the current suffix. Replacement, truncation/regrowth, marker
  mismatch or unsupported decoding falls back to the full read. Historical
  reads, polling and deadlines retain their behavior. Constructed Cluster
  fixtures initialize the tracking map when starting a daemon.
- Generated harnesses reuse builds only with supported direct GNU compiler
  inputs and verified source/header/tool/link-input identity. GNU linker tracing
  resolves actual inputs. Unsupported flags, wrappers, environments, thin
  archives or ambiguous dependency syntax use ordinary compilation. Every
  scenario remains a separate process; no verdict is cached.
- The serial summary runner and default sanitizer supervisor provision a fresh
  private cache unless explicitly overridden. Plain Makefile and standalone
  native commands require an explicit cache setting. Parallel native reuse stays
  opt-in because the earlier eight-worker measurement regressed wall time.
- The sanitizer supervisor overlaps only consecutive audited entries, at width
  two. Other entries are serial barriers. Private scratch, process groups and
  report namespaces preserve isolation. Missing, duplicate, unfinished and
  required NOTRUN entries fail. Failed scratch is retained and successful
  deletion checks mounts. The exact existing independent ASan/LSan capability
  exception remains ASan-only and never suppresses an actual diagnostic.

## Qualification results

| Gate | Source / host | Result |
| --- | --- | --- |
| Native build, full catalogue, recipe, settings and docs | 59d03e1f1 / fcstor005 | Exit 0; all 990 commands ran in 1035.996 s, zero failures or overruns, one expected hardware-free RDMA NOTRUN marker |
| ASan/UBSan/LSan | 59d03e1f1 / fcstor006 | 113/113 PASS, zero skips/findings; 618 test seconds |
| TSan | 59d03e1f1 / fcstor007 | 100/100 PASS, zero skips/findings; 991 test seconds |
| Live modes | 59d03e1f1 / fcstor004 | 8/8 PASS |
| Hardware RDMA and identity | 59d03e1f1 / fcstor004 | Exit 0; 4/4 cases and start/end identity PASS, no NOTRUN |
| Current graph and documentation | 59d03e1f1, then evidence-only delivery | 8 known-owner checks, 15 graph tests and docs-check PASS; final evidence text receives docs-check before delivery |

The real hardware run supplies the coverage deliberately absent from the native
hardware-free marker. Require starting and ending executable identity, positive
RDMA application traffic and zero post-setup TCP payload or transport violations.
The device is mlx5_2, InfiniBand active, host address 172.16.223.58. The selected
cases are append failover, K14 torn-read, GC reclamation and AO readdir.

The eight live modes include deferred close and both checkpoint variants. Both
checkpoint variants verified eight cold objects through an offline follower and
its atomic KV cursor; no marker write was observed. Deferred close verified
9 MiB including 64 holes, with zero final global markers, reservations and
physical data usage across four members. These use private single-host clusters.

All gates preserve their source/environment/command records. Workload observations
cover same-user processes and host load; they do not establish exclusive host
ownership or universal process/FD visibility. No external same-user workload was sampled during the final native, sanitizer,
live, RDMA, K205 or focused runs; permission-limited observations remain recorded.

## Measured speed

Three paired trials per row on fcstor004, exact F4 source. All 24 trials
passed with the recorded order and case multiplicity. Medians include all build
probes/preparation; compiler, selected linker and Python hashes stayed identical.

| Mode | Cases | Compiles off → on | Wall seconds off → on | CPU seconds off → on |
| --- | ---: | ---: | ---: | ---: |
| Native (1 worker) | 31 | 30 → 3 | 9.094 → 5.027 (44.7% shorter) | 8.278 → 4.268 |
| Native (8 workers) | 31 | 30 → 3 | 1.176 → 1.352 (15.0% longer) | 8.314 → 4.280 |
| ASan/UBSan | 7 | 7 → 1 | 8.412 → 2.448 (70.9% shorter) | 8.337 → 2.402 |
| TSan | 18 | 17 → 3 | 7.525 → 4.023 (46.5% shorter) | 6.797 → 3.335 |

The table describes compile-heavy scenarios, not a whole-suite percentage.
Each case still runs independently; all probes and preparation are included.
The earlier F1 measurements were 44.6%, 71.0% and 46.5% lower wall time for serial
native, ASan and TSan respectively; native eight-worker opt-in was 15.0% slower.
Those original results remain source-bound. F1 and F2 relevant focused inputs
were identical. The separate F3a measurement showed 44.7%, 70.9% and
46.6% shorter serial-native/ASan/TSan time, and 14.9% longer eight-worker
native time. The final F4 measurement above uses the later wave 190 product.

Earlier F1 mutation controls, not rerun on F4, recorded equivalent detection:
all five waiter mutants were killed with reuse
off and on; the writer matrix detected eight of nine both ways. The same
pre-existing writer survivor at F1 write.c:8569 remains recorded; this work does
not claim complete mutation adequacy. New identity controls reject stale link
inputs and quoted-header mistakes, and caller overrides still force real builds.

Historical F2 whole-gate comparisons:

| Comparison | Control → default/candidate | Interpretation |
| --- | --- | --- |
| Native, same host | 1034.822 s / 987 commands → 1036.649 s / 990 commands | +1.827 s (+0.1765%); no demonstrated wall-time benefit; includes three new regressions |
| ASan, same instrumented build | 632 s → 618 s | 14 s (2.2%) shorter in one clean observed pair |
| TSan, same instrumented build | 989 s → 991 s | Default arm had three external workload sightings; timing inconclusive |

F1's clean observed ASan pair went the other way: 639 s control versus 646 s
default, with the recovery entry varying from 22 to 47 seconds. Thus no repeatable
whole-suite gain is established. Sanitizer controls isolate scheduling and
compile reuse: both arms retain the new supervisor and log reader. They are not
an end-to-end comparison with the old shell implementation. F2 measurements are
not presented as measurements of the later F3 product.

The log synthetic fixture read 49.53 times fewer logical bytes, not measured
physical I/O. A real FUSE ABBA comparison on unchanged d60 binaries and helper
55cc0ed passed both fixtures and all 12 restart/interruption/join-retry runs.
Aggregate means were 68.625 versus 67.528 seconds, with overlapping variation
and essentially unchanged CPU. No real log-reader wall-time gain is established.

## Original failures and corrections

- F1 ran all 990 native commands with one failure and no overruns: the existing
  setup test constructs Cluster without its initializer, and start() accessed a
  missing tracking map. Original fix 03e1f5a2d, integrated as 02e7d4576, initializes
  the map and adds a constructed-start case. Independent review reproduced the
  old failure and passed all six generation, five setup and two K121 cases.
- F1's first RDMA wrapper exited 3 because starting identity was missing. Four
  case passes did not satisfy the wrapper. A separate identity-inclusive rerun
  exited 0. Both attempts and their exact reason remain; the failure was not
  an unselected-ledger exemption.
- Review reproduced stale binaries after changing a searched static archive or
  quoted header. Link-input resolution and Make-style dependency parsing fixed
  both. A separate fixture's GNU static-link ordering was corrected with an
  explicit undefined seed; the original failed attempt remains.
- Review caught prefixed required NOTRUN being counted as PASS and failed scratch
  being deleted. The supervisor now rejects those skips and retains evidence;
  negative controls exercise both paths and the narrow leak exception.
- The K99 repeat script still read a flat report directory. Follow-up 1142e92d2
  (original 4498359f1) fixes its two globs. Stub gate exits 66/1 are preserved;
  original counts 0/0/0 become the exact 3/2/2 and 2/0/1 warning/frame counts.
- Initial launchers had an invalid SCREENDIR substitution or unavailable GNU time;
  both failed before tests. The first external portable-benchmark smoke launcher
  used an invalid path depth and failed before any measurement. Corrected runs
  used unchanged test/script bytes; original startup evidence remains.
- F2 live on fcstor004, and F3a hardware on fcstor008/010, refused before build/test
  when other sessions were present. Refusals remain separate from later runs.
  No outside process was stopped. F1/F2 TSan timing contamination is retained;
  the earlier d60 TSan attempt on fcstor013 also overlapped K106 work.
- F3 initially failed local docs-check because incoming generated architecture
  pages were stale. Regeneration produced 811111600. Already-running sanitizer
  binaries retain 60fbfb22e with the explicit two-document equivalence proof.
  Updating the final status later required regeneration again; its first failed
  delivery docs-check and corrected pass are retained separately.
- The original text collector omitted cmds.raw although phase SHA256SUMS named
  it. All four historical originals were fetched and verified as separate
  supplements. Later collections include it; no gate verdict was rewritten.

## Reproduction and retained evidence

Use fresh Linux checkouts of the exact refs above, GCC, libfuse 3.16.2, FUSE
access, the existing cluster helper prerequisites and active RDMA hardware.
Stores, mounts and ports are private. Fixture sizes, quotas, topology variants
and buffered/direct modes are the committed defaults of the selected cases.

The [qualification driver](../../scripts/evidence/test-efficiency/run_gates.py)
provides build/full/live phases. Use a distinct external output and scratch root
per phase and `--jobs 8`. Build runs `make -j16 all`, `make -j16 efsd` and
`make -j16 test-bins`; full runs the complete native summary, recipe/settings
checks and docs-check. Live runs all eight modes without dropping a variant.

For each sanitizer mode use `EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=<output> bash
tests/sanitizer_check.sh <asan|tsan>`. To reproduce a matched control, verify the
copied source and instrumented hashes, then set `EFS_SAN_BUILD=<output>/build`,
`EFS_SAN_RUN_JOBS=1`, `EFS_TEST_HARNESS_CACHE=` and a distinct log directory.
Preserve every `entries-*` namespace. The original 3600-second entry timeout
remains; do not change lists or instrumentation for a comparison.

Run the [focused benchmark](../../scripts/evidence/test-efficiency/measure_harness.py)
from F4 or a delivery checkout with the same relevant inputs:
`python3 scripts/evidence/test-efficiency/measure_harness.py <native|asan|tsan>
--repeat 3 --jobs 1`; native also has an eight-worker comparison. Inspect `--list`
first. The original ordering is reproducible with:

```text
native --case-order nomem,fetch,fail,retry,fetch_retired,drain,mixed,retired,ok,noreply,rdma,halted,race,deadline,dial_cut,ticket_halted,dial_answered_silent,two,ticket_slow,slow,dial_answered,dial_deadline,dial_marked,dial_silent,dial_thread,dial_late,drop_one,dial_counted,dial_refused,gating,ticket_src
asan --case-order ok,fail,retired,drain,nomem,fetch,fetch_retired
tsan --case-order ok,fail,retired,drain,nomem,fetch,fetch_retired,halted,slow,two,noreply,deadline,race,ticket_halted,ticket_slow,rdma,gating,ticket_src
```

The portable script was added as ba1e319a7 (original 4feb05336) after F2. It is
absent at the F2 ref itself. Its separate Linux validation used the exact script
bound to F2 ROOT, passing one pair per mode with 31/7/18 scenarios and compile
counts 30→3, 7→1 and 17→3. Those smoke pairs do not replace repeated timings.

The hardware command is `python3 scripts/qualify.py run --loopback 3 --candidate
<source> --rdma-dev mlx5_2 --rdma-ip <host-ip> --port-base 24740
--private-port-base 24700 --gates identity,append-failover,k14-torn-read,gc-reclamation,ao-readdir
--out <evidence>/qualify --work <private-work> --keep-work`. Require wrapper exit 0,
all four case passes and both identity stages with the transport counters above.

The earlier targeted K205 follow-up commands were `python3 tests/test_k205_prepare_stopped.py`
and `python3 tests/test_k205_utimens_stopped.py`, with the optional K205 settings
unset. Enforce their original 20/15-second budgets and ordinary 900-second
command execution bound; an overrun is a failure, not an increased allowance. Those earlier 0de6805fb
runs passed in 9.776/8.625 seconds; F4 includes both in the full native gate.

Sealed gate text, source/build manifests, original failures, control data and
verified source bundles live outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/test-efficiency-round2-20261130/`.
Focused raw output is also retained under
`/home/erbmi1/efs-artifacts/test-efficiency-round2-20261130/` on ORCD shared home.
Archive SHA-256 values:

| Archive | SHA-256 |
| --- | --- |
| `f3a-native.tar.gz` | `5d58af09e07a2aa0316fe414c3bdf657aa90e7fb0ff513bc043d22f163790437` |
| `f3-asan.tar.gz` | `6a1e975cb97db5c5104df67029a56b1e99949d055e58de1474857ce6c88186c1` |
| `f3-tsan.tar.gz` | `f78da1ff89e910efa16be098a3a82f8cc86a24a5f2c0da5314eb1ae4fd363c0b` |
| `f3a-live.tar.gz` | `7c2196b1b2aa1a07307b42fafa8123a2c401a7cbe97fce8e3ad3d56db101139f` |
| `f3a-rdma.tar.gz` | `656d2ce94460e1722fe7520523c75fa1a70a7f5715e049a41b62dd548726e1a0` |
| `f3a-harness-focused.tar.gz` | `36b749e4cf4349230c065ddc44496e573b267ae6e816b0a4561ae05bfa5c12f2` |
| `k205-latest-native.tar.gz` | `ca493c1bf3020947e8b9a5f5919c9b06413ee8a250c289a400f64526d4089a5d` |
| `f4-native.tar.gz` | `edc761dccc080a3f5112e266affe1fcb28bbb0b66642562410df26afbc5cc11d` |
| `f4-asan.tar.gz` | `3ddce6489648809cae0471018769cf79f95197d562de8ea1d26b71a74fa4ec6a` |
| `f4-tsan.tar.gz` | `a17eedd851dcd51c994b1b23c86b3ab5d5025030cee022747e5a4dbfd9bf05be` |
| `f4-live.tar.gz` | `8a867fb113659f01298fe09817fbbadab73ccc71c00ea506c078ebaf178c8ac8` |
| `f4-rdma.tar.gz` | `08795a55476c11fcdb68b8acd3fa36c7fd3ea5a1f03a11190930a2937064c9eb` |
| `f4-harness-focused.tar.gz` | `84ce7d10a091aa7e4ca8da1abb852613bb9b536b87f3618356ceec6e74408d55` |

Cleanup after the reviewed devel merge removed 35 task-owned Linux
scratch trees, 8 reproducible source-transfer archives and the three completed
agent checkouts. Source identities, tracked cleanliness, ownership and absence
of active processes/mounts were checked before remote removal. Local source
payloads and transfer copies were pruned after their metadata was preserved.
Sealed text archives, original failures, measurements, manifests and verified
source bundles remain at the external evidence location above. `PRUNED.txt`
lists removed paths and cleanup receipts record the checks. Shared dependencies,
other sessions' work and canonical uncommitted files were preserved.

The integration checkout is retained only until this cleanup note is delivered
and its final source bundle verified. `cleanup-local-integration.json` and
`cleanup-complete.json` record that final removal; no task branch was created
in the canonical repository.

## Remaining scope

This is scoped test-efficiency qualification, not whole-release acceptance.
Stage 3 G/H P1/A/B, Stage 1 alpha, candidate rehearsal cells, Windows gaps/K217
and the current K219/K221/K222 dispositions remain with their owners. The
[previous qualification](test-gates-20261130.md) retains its own tested source,
failures and open gates. New optional K205 investigation modes are not claimed.

The current graph has 29,599 nodes and 120,222 edges, with 4,479 unresolved calls;
protocol.h still has a partial parser region and only 4 of 26 paraphrases reach
the intended owner. All eight known-owner checks and 15 graph tests passed.
These limitations remain visible; graph edges are navigation, not runtime proof.
