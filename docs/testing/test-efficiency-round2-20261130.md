# Test harness efficiency and qualification — 2026-11-30

DRAFT — F2 runtime gates passed; current devel advanced with product changes.
Fresh F3 correctness qualification and a targeted upstream-script follow-up are running.
Do not interpret this draft as a merge or release PASS.

## Scope and source identities

This work improves three test-harness paths: a two-entry sanitizer lane,
current-generation daemon-log reads, and run-local reuse of identical generated
harness binaries. Our changes leave product source equal to their upstream.
F2 used `042fdb6050e9efaf77697919118bc4f7b0d4f16e` (wave 186). The final integration
takes `ec9a8ef78b93f29e1b2cbd361f6e42622266f76a` (wave 188 and later
documentation/scripts), then `eadae2e3bb26910f74e1e20d593544c22ddbbef8`
(documentation and K205 reproduction scripts). Append retirement, PREPARE validation and existing tests
changed upstream; F2 timing is not a measurement of the resulting F3 build.

| Role | Exact source | Disposition |
| --- | --- | --- |
| Initial baseline | `d60ecf58727e4dd3d33a5e0235ed04b5ad1f40dd` | Historical measurements; later upstream product changes prevent attributing whole-suite differences to this work |
| Updated upstream control | `042fdb6050e9efaf77697919118bc4f7b0d4f16e` | Matched native control, 987 invocations |
| F1 | `daa1a225241121f7a0bb719aab2c3be54b98930a` | Native FAIL: constructed Cluster lacked `_log_starts`; original evidence retained |
| Corrected F2 | `e59b5da0b3d6cf6618a4d57b50372cfe6a21a1bf` | All scoped runtime gates passed; timing controls recorded separately |
| Latest upstream | `ec9a8ef78b93f29e1b2cbd361f6e42622266f76a` | Product/test changes require combined-candidate rerun |
| F3 sanitizer builds | `60fbfb22eebb2deeb37cefffb6f49de31692e874` | Full sanitizer gates running; exact source IDs retained |
| F3a native/hardware/live | `811111600f1a20d976731bf1620b19ed74cd7937` | Same runtime inputs as F3, two generated architecture documents corrected; gates pending |
| Latest integration upstream | `eadae2e3bb26910f74e1e20d593544c22ddbbef8` | No product or test edits; two native callers of the changed reproduction helper require targeted reruns |

F2 tree is `29b02612829bf6542a4e144049a5ff0c3edec2a4`.
The frozen qualification drivers record all tracked file digests, source/tree
and native binaries before and after execution. Focused benchmarks retain their
own narrower command/source and measurement records. Sanitizer controls additionally verify every copied tracked
build input and the exact instrumented `efsd`, `efs-fuse`, `efs-mgmt` and `libefs.a`.
The raw build/version records retain build commands, toolchain information and
binary SHA-256 identities; a compiler executable hash is not claimed.
Post-F2 reproduction changes are `ba1e319a7` (original `4feb05336`, benchmark) and
`1142e92d2` (original `4498359f1`, K99 report consumer). Neither runs in the F2
native, sanitizer, live or hardware catalogues. Later documentation is separate
from the exact F2 runtime qualification.

## Coverage and limits

All 986 unique upstream budget rows remain byte-identical. All 987 existing
invocations remain, including the intentional duplicate directory-migration case.
Three new regressions each receive a five-second, one-slot row, making 990 native
invocations and 989 unique rows. ASan/UBSan/LSan's 113 and TSan's 100 literal
catalogue entries remain byte-identical. Existing deadlines, retries, repetitions,
seeds, stress durations, instrumentation, negative controls and hardware gates are
unchanged. The usual native hardware-free RDMA marker is not hardware proof;
the four real hardware cases are qualified separately.

The sanitizer runner overlaps only consecutive, explicitly audited entries, at
width two. Live, timing-sensitive, storage and unreviewed entries remain serial
barriers. Each entry has private scratch, process group and diagnostic paths.
Missing, duplicate, unfinished and required NOTRUN entries fail the gate. Failure
scratch is retained; successful deletion checks mounts. Only the exact existing
independent ASan/LSan capability message has its narrow ASan-only exemption;
it never suppresses a sanitizer diagnostic.

The log helper verifies its launch marker, descriptor identity and saved offset
before reading a suffix. Replacement, truncation/regrowth, marker mismatch or
unsupported decoding falls back to the full read. Historical reads, polling and
deadlines retain their behavior. Constructed Cluster fixtures initialize the
tracking map lazily when starting a daemon.

Generated-harness reuse verifies generated/header/linked-source and compiler,
linker and resolved link-input identities. Supported direct GNU compiler inputs
use GNU linker tracing. Unsupported wrappers, flags, environments, thin archives
and ambiguous dependencies fall back to normal compilation. Each scenario still
runs as a distinct process; verdicts are never cached. Serial `scripts/make_test_summary.sh` and the default sanitizer supervisor
provision a fresh run-private cache when the caller has not overridden it. Plain
Makefile or standalone native tests require an explicit cache setting. Parallel native reuse remains explicit opt-in
because its measured wall time regressed despite lower CPU use.

## Measurements

Focused harness measurements used F1 on fcstor008: three paired trials per row,
with alternating order, cold per-trial caches and all preparation/probe time
included. All 24 trials retained exact scenario multiplicity and passed. Relevant
harness, product, compiler-option, catalogue and mutation-script inputs are
byte-identical between F1 and F2; these remain measurements of F1.

| Mode | Cases | Compiles off → on | Median wall seconds off → on | Median CPU seconds off → on |
| --- | ---: | ---: | ---: | ---: |
| Native serial | 31 | 30 → 3 | 9.027 → 4.998 (44.6% lower) | 8.211 → 4.237 |
| Native eight workers, opt-in | 31 | 30 → 3 | 1.170 → 1.346 (15.0% higher) | 8.252 → 4.254 |
| ASan/UBSan | 7 | 7 → 1 | 8.377 → 2.428 (71.0% lower) | 8.300 → 2.385 |
| TSan | 18 | 17 → 3 | 7.476 → 3.996 (46.5% lower) | 6.750 → 3.308 |

These percentages describe the selected compile-heavy cases, not the full suite.
All five waiter mutants were killed with reuse off and on. The writer matrix was
unchanged: eight of nine sites detected, with the same pre-existing survivor at
F1 `src/client/write.c:8569`. This work does not claim complete mutation adequacy.

A synthetic log fixture read 49.53 times fewer logical bytes. It does not measure
physical I/O or suite speed. A real FUSE ABBA comparison on unchanged d60 binaries
and helper 55cc0ed passed both fixtures and all 12 restart/interruption/join-retry
runs. Baseline aggregate mean was 68.625 seconds versus 67.528 seconds, with
overlapping variation and essentially unchanged CPU. No real log-reader wall-time
gain is established by that sample.

F1 ASan default took 646 test seconds versus 639 seconds for the same-built
serial/no-cache control: seven seconds slower, with no sampled external workload.
The recovery entry varied from 47 to 22 seconds between arms. This single pair
establishes no whole-suite speedup and is retained alongside F2.

The F2 ASan pair completed 113/113 in both arms: 618 test seconds by default
versus 632 seconds serial/no-cache (14 seconds, 2.2% shorter). Neither arm had a
sampled external same-user workload, a skip or a sanitizer finding. Together with
the F1 counterexample, this supports a modest observed difference, not a
repeatable whole-suite gain. The F2 native control completed 987 original commands in 1034.822444 seconds;
F2 completed 990, including three new regressions, in 1036.649369 seconds. The
observed difference is +1.826925 seconds (+0.1765%); no native wall-time benefit
is established. Both had zero failures/overruns and no sampled external workload.
F2 TSan completed 100/100 in both arms: default 991 versus serial 989 test seconds.
The default arm had three external workload sightings; this pair is inconclusive. Sanitizer serial/no-cache controls use the
same instrumented builds and unchanged lists. They isolate scheduling and compile
reuse; both arms retain the corrected log reader and the new supervisor. They are
not an end-to-end timing comparison against the prior shell implementation.
F2 TSan also overlapped an external same-user SSH-launched pdeath fixture;
separate process ancestry was recorded. Its timing is contended, so no clean
whole-TSan speedup is established by that arm. Compare test-phase wall time,
excluding the default arm's initial build, and report one-pair uncertainty.
The native comparison uses upstream 042 versus F2 on the same host and includes
the cost of the three added regressions. Process observations cover same-user
workloads and host load, not exclusive hardware ownership or universal FD access.

Historical d60 native completed 986 invocations with zero failures and overruns
in 1041.138 seconds. ASan completed 113 in 630 test seconds; TSan on fcstor004
completed 100 in 985 test seconds. The separate fcstor013 TSan attempt overlapped
another session's K106 work (52 observed snapshots); retain it as a passing
correctness result with a contaminated timing, not a clean performance baseline.

## Qualification

Final F3 gates are PENDING on the combined source. Sanitizer runs retain source
60fbfb22e; native/hardware/live use 811111600. The sole difference is two generated
architecture documents. All 2,888 copied Makefile/include/src/deps/tests/scripts
objects are identical (manifest SHA-256
`867a01e8acedbbf24235c22f2de51b1d2a0a4c26a9d30a64536e88aafb634c68`).
Build IDs and binaries are never relabelled. Upstream eada subsequently adds
optional EFS_K205_LATE/EFS_K205_AFTER branches to forced_prepare.py, with both
unset in the standard gate. The two existing native callers will be rerun on the
integrated source under their original 20-second and 15-second ceilings; no
sanitizer entry calls this helper. F2 results below remain
source-specific evidence. Upstream wave 188 also removed an unlogged Stage 2 OR
peer-stop command; that upstream change is separate from our catalogue-preserving
work and does not close the outstanding rehearsal gates.

The F2 hardware gate on fcstor008 passed with wrapper/driver exit 0: four cases,
starting identity and ending identity, no NOTRUN. All 34 selected commands,
preflight and 18 identity commands passed. Every fixture had positive RDMA
payload/measurement counters and zero post-setup TCP bytes or violations.
Starting and ending executable hashes matched; all 5,097 tracked hashes matched F2.

All 990 F2 native commands ran: wrapper exit 0, STATUS COMPLETE, zero failures
and overruns, and one expected hardware-free RDMA NOTRUN marker. The real
hardware cases passed separately. Build,
recipe, generated settings and docs checks passed. F2 ASan/UBSan/LSan passed
113/113 with no skips or findings, in 618 test seconds (738.120 seconds including
its 120-second instrumented build); no external same-user workload was observed.

F2 TSan passed 100/100 with no skips or findings in 991 test seconds; three
external workload sightings make this a contended timing. The relocated live run
on fcstor008 passed all eight modes with no recorded external workload. Both
checkpoint modes verified eight cold objects through an offline follower and
its atomic KV cursor; no marker write was observed. Deferred close checked
9 MiB including 64 holes, with zero final global markers, reservations and
physical data usage across all four members.
Detailed checks are in `live-rdma-final/f2-live-audit.json`. All F2
runtime qualification gates have passed; final evidence review remains.

F2 ASan serial/no-cache also passed 113/113 in 632 test seconds using exactly
the same instrumented binaries and copied tracked inputs.

Both F2 controls are complete with unchanged counts, zero failures and no budget
relaxation. They remain historical measurements on their explicitly recorded sources.

F2's graph rebuild passed eight known-owner checks at 29,492 nodes and 119,919
edges. All 15 graph tests and docs-check passed. Existing graph limitations remain:
4,440 unresolved call edges, a partial protocol.h parser region, and only 4 of 26
paraphrases reaching the intended owner. The earlier post-F2 graph was refreshed after both reproduction-only follow-ups:
29,500 nodes, 119,951 edges, eight known-owner checks and all 15 graph tests pass;
4,450 call edges remain unresolved. No graph-scoped source is changed by the
later evidence/status text. F3 receives a new graph rebuild/check after its merge.
Graph relationships are navigation, not runtime evidence.

## Original failures and corrections

- F1 completed all 990 native invocations with exactly one failure and no budget
  overruns: existing `test_k33_setup.py` constructs Cluster without its initializer,
  and `start()` accessed `_log_starts`. Original fix 03e1f5a2d, integrated as
  02e7d4576, initializes the missing map and adds a constructed-start regression.
  Independent review reproduced the failure on the prior helper, then passed all
  six generation cases, five existing setup cases and two K121 count cases.
- F1's initial hardware wrapper exited 3: `_identity-end` was NOTRUN because
  starting build identity was not recorded. Its four selected cases passed, but
  that did not satisfy the wrapper. A separate identity-inclusive F1 run passed
  with exit 0. F2 selects identity from the start. Both original attempts remain.
- Independent review reproduced stale generated binaries after changing a linked
  static archive or a quoted header name. Link-input resolution and Make-style
  dependency parsing corrected both; GNU Linux controls passed.
- A final consumer review found the K99 repeat reproducer still searched the old
  flat report directory and would undercount warnings. Original follow-up
  4498359f1 corrects only its two globs. A stub retains gate exits 66/1; the old
  script reported 0/0/0 counts, while the fixed script reports the exact warning,
  frag_loc and host_export_salt counts 3/2/2 and 2/0/1. Bash syntax and independent
  parent review pass. This reproduction-only correction is outside the F2 gate
  execution path; the original and corrected control results are retained.
- Review found that the sanitizer supervisor accepted real prefixed NOTRUN lines
  and discarded failure scratch. Required skips now fail and failure evidence is
  retained. Negative controls verify those paths and the narrow leak exception.
- The initial focused archive fixture had incorrect GNU static-link ordering;
  an explicit undefined seed corrected only that fixture. Preserve the failed
  attempt. The initial cache's parallel overhead led to disabling default native
  parallel reuse, not to lowering coverage or increasing a limit.
- An initial launch template mangled SCREENDIR, and the first log measurement
  launcher required unavailable GNU time. Both stopped before tests. Corrected
  launchers retain the originals; no host package or test deadline changed.
- The first F2 live launch refused before any build or test because the process
  observer detected another session's `/tmp/efs-k217` job on fcstor004. The live
  rerun uses a fresh private root on fcstor008 after its RDMA run completes. Preserve the refusal and later clean launch
  as distinct startup attempts.
- F3's initial local docs-check found stale generated architecture documents
  inherited from upstream. Regenerating those two files fixed the gate as 811111600;
  original failure and corrected PASS are retained. The already-running F3
  sanitizers keep their exact 60fbfb22e identity with the input-equivalence proof.
- F3a hardware launches on fcstor008 and fcstor010 refused before any build/test
  because other sessions' K218 and K34 workloads arrived. Both clean source
  reconstructions and refusal logs are retained; no foreign process was touched.
- The original text collector omitted cmds.raw even though the native phase
  checksum listed it. All four historical originals were fetched and verified
  against their original SHA256SUMS as separate supplements. Later collection
  includes that file. No recorded gate result was changed.
- F1 TSan passed all 100 entries but six observations included external SSH
  namespace probes, whose ancestry was traced independently. Its timing is
  contaminated. F1 remains distinct from the final corrected F2 runs.

## Reproduction and evidence

Use fresh Linux checkouts of the exact source refs above, GCC, libfuse 3.16.2,
FUSE access, the existing cluster helper prerequisites, and a working RDMA device
for hardware tests. Use private `/tmp` stores, mounts and ports. Fixture sizes,
quotas, topology variants, buffered/direct modes and transport options are the
committed defaults of the named cases; no workload override was applied.

The committed [qualification driver](../../scripts/evidence/test-efficiency/run_gates.py)
provides build, full and live phases. For each phase use a distinct output and
scratch path outside the checkout, with `--jobs 8`. Build runs `make -j16 all`,
`make -j16 efsd` and `make -j16 test-bins`; full runs the complete native summary,
recipe check, generated-settings check and docs-check. Live runs all eight existing
modes, including deferred close and both checkpoint variants.

The committed [focused benchmark](../../scripts/evidence/test-efficiency/measure_harness.py)
derives its cases from the checked-out catalogues. It was added after F2: use
the delivery checkout, whose relevant harness/product inputs are unchanged, or
import that exact script separately and bind its `ROOT` to a clean F2 checkout
(as in the Linux validation). The script is absent from the F2 commit itself.
Run `python3
scripts/evidence/test-efficiency/measure_harness.py <native|asan|tsan> --repeat 3
--jobs 1`; native additionally has an explicit eight-worker comparison. Use
`--list` to inspect all commands first. For the historical F1 order, supply:

```text
native --case-order nomem,fetch,fail,retry,fetch_retired,drain,mixed,retired,ok,noreply,rdma,halted,race,deadline,dial_cut,ticket_halted,dial_answered_silent,two,ticket_slow,slow,dial_answered,dial_deadline,dial_marked,dial_silent,dial_thread,dial_late,drop_one,dial_counted,dial_refused,gating,ticket_src
asan --case-order ok,fail,retired,drain,nomem,fetch,fetch_retired
tsan --case-order ok,fail,retired,drain,nomem,fetch,fetch_retired,halted,slow,two,noreply,deadline,race,ticket_halted,ticket_slow,rdma,gating,ticket_src
```

A Linux validation of the exact committed script passed one pair per mode
against unchanged F2 sources, including all 31/7/18 scenarios and compile counts
30→3, 7→1 and 17→3. Its first external launcher placed the script too shallow for
its repo-relative path and failed before any trial; that original startup is
retained separately. These validation pairs do not replace the repeated F1 data.

The script was added after F2 solely to reproduce measurements; it is not a
runtime gate or a source change covered by the F2 gate result. Its extracted
arguments and multiplicity match the measured catalogue exactly. Record source,
compiler, host and workload observations with its JSON output. It keeps scenarios
independent, detects sanitizer reports and includes every build probe in elapsed
and CPU time. The actual suite continues to enforce its original per-row budgets.

For each sanitizer mode, run `EFS_SAN_JOBS=16 EFS_SAN_LOGDIR=<default-output>
bash tests/sanitizer_check.sh <asan|tsan>`. After it passes, verify the source and
instrumented binary hashes and run `EFS_SAN_BUILD=<default-output>/build
EFS_SAN_RUN_JOBS=1 EFS_TEST_HARNESS_CACHE= EFS_SAN_LOGDIR=<control-output>
bash tests/sanitizer_check.sh <asan|tsan>` on the same idle host. Preserve all entry
outputs and reports and confirm 113/100 unique named passes. No timeout override
is needed; the existing per-entry 3600-second wrapper remains.

The hardware command is `python3 scripts/qualify.py run --loopback 3 --candidate
<source> --rdma-dev mlx5_2 --rdma-ip <host-ip> --port-base 24740
--private-port-base 24700 --gates identity,append-failover,k14-torn-read,gc-reclamation,ao-readdir
--out <evidence>/qualify --work <private-work> --keep-work`. Require wrapper exit 0,
start/end identity, positive RDMA payload counters and zero post-setup TCP payload
or transport violations. The final hardware host is fcstor008, address
172.16.223.62. Full native uses fcstor005; ASan fcstor006; TSan fcstor007;
live modes fcstor008 after the hardware run. These are single-host private clusters, not WAN proof.

Raw text, per-command/source/build identities, original failures, timing samples,
review controls and checksummed collection manifests are retained outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/test-efficiency-round2-20261130/`
for the sealed gate archives. Focused measurement output is also retained at
`/home/erbmi1/efs-artifacts/test-efficiency-round2-20261130/` on ORCD shared home.
Final archive hashes, reviewed delivery identity and cleanup receipt: PENDING.
After sealing evidence and merging, remove task-owned stores, generated payloads,
build/dependency copies and scratch checkouts; preserve the text evidence and
source bundles and record exclusions/deletions in PRUNED.txt.

## Remaining scope

This work closes only the stated test-efficiency qualification when its final
gates pass. It does not close Stage 3 G/H P1/A/B, Stage 1 alpha, candidate rehearsal
cells, Windows gaps/K217 or other release-wide open gates. The
[previous qualification](test-gates-20261130.md) retains its exact-source verdict,
original failures and broader limitations. No backward-compatibility claim or
additional compatibility gate is introduced.
