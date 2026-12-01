# Timing, deferred-close and hardware RDMA qualification — 2026-11-30

PASS for the scoped delivery gates on 347d45400: 986 native commands with
zero failures/overruns, eight live modes, 113 ASan/UBSan entries, 100 TSan
entries and four actual RDMA gates. Devel wave 185 is included.
Original failures and earlier qualified candidates retain their own identities. This continues the retained exceptions in
[the D39/test-efficiency qualification](test-efficiency-20261130.md).

The starting devel was a102e2b78d53c541a70592ff0db9a5963e7c4a6a. The candidate
incorporated devel 9a5b886d7 (waves 178/179: K211 publication pins, join
readiness and related harness work) for the first combined run. Devel then moved
to c87f9eeff (wave 182, K205 transaction changes and expanded tests), requiring
new combined qualification. Earlier results below retain their original source
and binary identities.

## Changes and retained checks

- Pack progress adds a deterministic assertion against repeatedly validating
  the same held source at a frozen model clock. All nine original scenario
  bodies, fourteen mutants, fixture amounts, product extraction and 20-second
  subprocess watchdogs remain. The original gate limit remains 30 seconds.
- Memory KV batches stage only their own input records before an ordered,
  allocation-free commit. Unrelated records remain in place. Duplicate-key
  order, missing deletes, empty values, failure rollback and counters remain.
  The timing fix leaves the retirement fixture and its 10-second limit unchanged;
  wave 182 subsequently adds once-PREPARE coverage to that fixture. See the
  [allocation profile and focused checks](../status/2026-11/native-retire-efficiency-20261130.md).
- CLOSE_APPEND_NEXT is classified as a coordination RPC, like existing
  migration and expiry planning requests. Its generated mutations retain
  single-hop forwarding. Real submit validation still refuses wrong lengths,
  zero inodes, wrong groups and non-dual-host receivers. The regression covers
  actual dispatch wiring, scope restoration and those refusals.
- K36 has no product, test, scheduling, slot or time-limit change. Its original
  pooled 46.4/35-second overrun remains recorded; passing diagnostic repeats do
  not establish its cause. The final native pool decides the current run's gate.

No old native command or sanitizer entry is removed, and no existing timeout,
budget, fixture, attempt count or coverage is reduced. Four new regressions
have 5-second, one-slot rows. The memory and deferred-route regressions join
both sanitizer lists; transaction retirement (unchanged by the timing fix,
then expanded in wave 182) also joins ASan.
The evidence runner records the actual build checkout branch instead of an
inherited task label, alongside the immutable source commit and tree.

## Focused evidence (before composition with waves 178/179)

| Check | Source | Result |
| --- | --- | --- |
| Pack baseline on fcstor012 | a102e2b78 | PASS 28.942/30s; prior 33.6 and isolated 33.147 overruns retained |
| Pack candidate, all scenarios/mutants | e13f0195d | PASS 19.537/30s; new regression 0.152/5s |
| Retirement baseline on fcstor005 | a102e2b78 | FAIL budget 10.173/10s, assertions pass |
| Retirement candidate, unchanged test | e3612f099 | PASS 4.844/4.445/4.633s; atomic-allocation regression passes |
| Deferred-close baseline on fcstor010 | a102e2b78 | FAIL 192.282s at unchanged 180s cold OPEN frontier |
| First deferred candidate run | df8f98a1e | FAIL preferred-leader placement before frontier check; retained |
| Fresh deferred candidate run | df8f98a1e | PASS 127.657s, including exact 9MiB holes and complete remaining tail |
| Ordinary GC and session append | df8f98a1e | PASS 42.916/56.523s |

The deferred product source remains df8f98a1e bytes; follow-ups 59e1c8708,
1a3c7cd45 and e3e0f0ef6 strengthen dispatch regression, correct its GCC array
declaration and add sanitizer plumbing. The first Linux regression compilation
failure is retained. Peer review killed previously surviving dispatch-wiring
and length-validation mutants after the regression was strengthened.

Deferred close still requires a 1MiB body plus 64 unpublished 128KiB
reservations to survive as 9MiB for the live owner. Offline cleanup, exact
reopen bytes, DONE probes, stale replay and physical reclamation remain.
Neither its 180-second deadline nor its retirement waits changed. This scoped
fix does not imply that all K191 or alpha acceptance requirements are closed.

## First combined candidate: retained results

Source 829171df193d53d613a3b4a1f1b52a55ff985fce, tree
90fd654b8c279b615c083246a2e95f843bdbd180. All phase manifests confirm tracked
source unchanged during execution. Normal builds use the recorded source ID,
actual checkout branch, verified libfuse and Python 3.9 on Linux; native pool
uses eight slots. Sanitizers retain their full default lists and sixteen build
jobs. TCP live fixtures and hardware RDMA fixtures use private stores/ports.

| Gate | Host | Result on this source |
| --- | --- | --- |
| Native catalogue | fcstor005 | COMPLETE, 984 commands, FAIL 0, 1 expected hardware-free RDMA marker; 1050.606s |
| Pack / retirement / K36 recovery | fcstor005 | 23.3/30s, 4.5/10s, 20.0/35s, all PASS |
| Full append / expanded K211 pin tests | fcstor005 | PASS; both also rerun explicitly after the pool |
| D39 | fcstor005 | All three shards and unsharded model PASS; all 90 pairs retained |
| ASan/UBSan | fcstor006 | 112 run, 0 failed, 638s test phase; 757.147s with build |
| TSan | fcstor013 | 99 run, 0 failed, 996s test phase; 1025.952s with build |
| Live modes | fcstor013 | 7 PASS, session-append FAIL before ownership checks at required leader placement (12.229s) |
| Deferred-close live | fcstor013 | PASS 128.766s, original 180s frontier and full tail |
| RDMA append / torn read / GC / AO | fstor007 | PASS 217.272 / 170.530 / 147.833 / 12.055s |

The live failure is retained, not retried into a pass: the seed hosted group 0
as FOLLOWER instead of the required LEADER, while group 2 was correctly
unhosted. Its two-plus-three-second startup sleeps do not establish placement.
Correction 47a44eec5 replaces the fixed five-second grace with observed
leadership placement within the same total allowance. It discovers real member
IDs, issues at most one checked transfer from the observed leader, and proves
the original topology before mounting. Per-node 30s listening, 40s mount and
all downstream assertions remain. A new 5s regression fails the original
startup and kills wrong-ID, ignored-refusal, accepted-follower and
ignored-placement mutants. Independent review and eleven existing readiness
tests pass; the corrected candidate completed all scoped gates below.

RDMA ran on active mlx5_0, 200Gb/s InfiniBand. The four selected gate logs
contain measured RDMA counters with zero post-setup TCP traffic/violations.
The driver returned 3 / global NOTRUN because unselected release ledger rows
remain open; all four selected hardware gates passed. The native fake-runner
unit marker is intentionally preserved and does not substitute for hardware.

Sealed text archives under the coordinator workspace's
outputs/test-gates-20261130 (SHA256):

- final-native/evidence.tar.gz: 18045f99a9368955741f52b20231a19aa67aa842ebc348c38230de9bb11fc277
- final-asan/evidence.tar.gz: e0557599302279d5f31385b746c7caece4d0e9a7f56853d89fb3af062ea1ec40
- final-live-tsan/evidence.tar.gz: 99bfe96df8664d0ed5b5fa97917e1431c780a149b38a1831e9d083be7be2dbee
- final-rdma/evidence.tar.gz: b7fdb5651cd71efba083e753874f7a50235a045140c40b50e56c4c53ec48e4f2

Each archive includes source/build/environment and before/after hashes,
commands, logs and checksummed collection manifests. Native efsd SHA256 is
recorded in its phase identity; the RDMA efsd is
`e62727fd4826a7930e7ac021cdbd705a88fc8df1c49846a85589f71d473258fc`.
The manifests, rather than nominal source labels alone, identify the binaries.

## Corrected combined candidate

Frozen source bdf2f4d2af6d08ece16e7fbeac7431e415966164, tree
cb1342d4db30ee6a46f8819ccbc8e124116e1dd7, includes current wave 182 and the
reviewed placement correction. Every old catalogue row remains byte-for-byte;
four new regressions have 5s/one-slot rows. Native invocations: 986.
The recipe check retains the existing 1,750s allowance (calculated 1,715s).
Full native and TSan qualification passed on this source. The native catalogue
completed all 986 commands in 1057.122s, with zero failures or budget overruns;
the single intentional hardware-free marker is covered separately by actual
RDMA evidence. Pack passed 23.7/30s, retirement 4.5/10s, K36 recovery
22.1/35s. All 12 focused checks passed, including the three actual D39 shards
and full serial model: 90 pairs, 118 names and 19 negative controls retained.
The g32-native/evidence.tar.gz archive has 256 verified members, SHA256
c657e13372e17f508834ad5e8cef70f2af5c481f71def907bf82e75aad576319.
All 5,046 tracked source files match the frozen Git objects.

TSan passed all 99 entries with zero failures on fcstor013: 992s test phase,
1021.678s including build. All 99 raw entry outputs and source identities
were checked. The g32-live-tsan/evidence.tar.gz archive has 256 verified
members, SHA256
f9edeeeb734781b4bc15d34c45a71542f63a8dd44d6870a5fe8cd30729af6e76.
ASan/UBSan passed all 112 entries with zero failures on fcstor006: 633s test
phase, 752.488s including build. All 112 raw entry outputs and source/binary
manifests were inspected; no sanitizer defect markers were found. The
g32-asan/evidence.tar.gz archive has 163 verified members, SHA256
3017a6a7942fd1f77e0a3b6384546f111cd5a7ed182facc8fa8edef10e9cc66c.

All eight TCP live modes passed on fcstor013: ordinary GC 43.667s, WAL tail
57.433s, KV WAL 16.834s, default replay 23.041s, expiry 97.629s, session append
52.928s, deferred close 125.362s, explicit cursor replay 23.142s. The same
ownership, cleanup, frontier and final content checks remain.

The hardware rerun moved to idle fcstor008 because another session began
using fstor007. Its mlx5_2 port was active 200Gb/s InfiniBand, IP
172.16.223.62. Same driver command/fixtures/deadlines, substituting that device
and IP: append 140.162s, torn read 169.613s, GC 122.538s, AO 7.351s, all PASS.
All measured per-gate RDMA counter lines have post-setup TCP 0/0 and zero
violations. Raw global NOTRUN/exit 3 is retained for the unselected ledger.

The additional real-cluster check deliberately moved group 0 away from the
preferred node, then called the exact frozen helper. It discovered target
member 1 and alternate member 2, issued one transfer back from the actual
alternate endpoint, and established the required topology in 0.021673s of the
original 5s allowance. Four normal daemons exited orderly with rc 0; helper
and binaries were unchanged. The exact executed reproducer is committed as
[scripts/evidence/test-efficiency/check_preferred_leader.py](../../scripts/evidence/test-efficiency/check_preferred_leader.py),
SHA256 8331c9a781f16b1bdbe233435f569e61e86cb74cbb76b8624b685e8be864ed68.
This additional check supplements the eight unchanged live modes. Reproduce
against a built frozen checkout with its verified dependency adapter beside
it at `SOURCE/../fuse`, using a new work directory and free private ports:

```sh
python3 scripts/evidence/test-efficiency/check_preferred_leader.py --source SOURCE --work /tmp/efs-preferred-new --port 24900
```

The script clears inherited test/transport overrides and records its actual
environment, Python/platform, source/tree, script and binary hashes. Its
recorded task prerequisites include the existing Valgrind headers and cluster
scripts under ~/efs-artifacts/t1t4-gate-prereqs-20261128; those shared inputs
are read-only. This is TCP topology admission, not another RDMA claim.

The g32-rdma/evidence.tar.gz archive includes the hardware and forced-placement
text evidence: SHA256
336d3710201e552d63b348826b1ba10a8306549e85a7d4a4e5e0c681a00fa793,
312 verified files. The first g32 launch wrapper had a Python quoting error
before setup/build; its original logs remain. Corrected wrappers reconstructed
exactly the same immutable source and started the recorded runs.

## Qualified candidate after wave 183

Frozen source 697465829c1e201c5443b7d7098dbfa89d1885d3, tree
43b2b58da7b229a4f34f7a2cade4274a88fb81c9, incorporates canonical devel
18748ab7ea4b2c79c4f6b9ca8ce8f38121329243. Relative to the previous qualified
product, wave 183 changes three stop-flag reads to acquire atomics and eight
recovery-counter increment sites to relaxed atomics, with one matching test
expression update. Independent review found no conflict with the close RPC
classifier or memory batch fix. Every existing command and budget remains.
The exact tested transfer reproducer is also now in the source tree.

All delivery gates PASS. Native completed 986 commands in 1051.490s with
zero failures/overruns, exactly the expected commands and indices, and the
one intentional hardware-free RDMA marker. Pack passed 23.5/30s, retirement
4.5/10s and K36 recovery 20.7/35s. Full append, its k114 subset and expanded
K211 pin checks all ran. All five extra checks passed. The g33-native archive
has 239 verified text members, SHA256
e0b27b0ba6fcccefc6cb69e1397d6f55d6a69c710a164039d17cc72508d4fa78.

TSan passed all 99 default entries with zero failures: 984s test phase,
1013.445s including build. The g33-tsan archive has 150 verified members,
SHA256 2f52e2caaf246df7b113dc6bde8fb1cf49591011aed2bdda9b1b888a09cf4e6d.
ASan/UBSan passed all 112 default entries with zero failures: 623s
test phase, 742.034s including build. The g33-asan archive has 163 verified
members, SHA256
fdfb8484c7b9593097be80b7d09390655cd7c5a3585c9aaa38f767bb3becdb92.
Five independent hosts run the same full selections and limits: native fcstor005, ASan fcstor006, TSan fcstor013, live fcstor004,
RDMA fcstor008. Builds all passed. Per-phase source, environment and binary
manifests bind each execution to the frozen source.

All eight live modes passed on this source, including session append 53.879s
and deferred close 124.361s with the full original tail. The g33-live archive
has 126 verified text members, SHA256
bf80a2986320ad22a738f07de21937d9aefda31fdb87607b2c5a9649f8860118.
Both ordinary placement proofs already had the required leader; the forced
transfer proof remains explicitly attributed to bdf2f4d2 and the byte-identical
helper, not silently relabeled as a new execution.

All four RDMA gates passed on the same active fcstor008 mlx5_2/200Gb/s HCA:
append 149.625s, torn read 169.251s, GC 121.836s, AO 7.496s. Raw global
NOTRUN/exit 3 remains. The g33-rdma archive has 301 verified text members,
SHA256 8ff34ab8ed68fb55b3dd3f07f5566996ce753b81330fe15b7f2dae289e92bc76.

Graph regeneration passed 8 navigation checks and all 15 tests (112.319s);
all 2,777 input hashes match. It has 29,240 nodes and 119,109 edges, with the
reported protocol.h partial parse, 101 symbol-less files and 4,354 unresolved
calls still treated as graph coverage limits. Documentation checks passed.

The final evidence audit checks archive members against their collection
manifests, every one of the 5,048 frozen source files, before/after binaries,
all native command multiplicities and indices, all original budgets, exact
sanitizer entry sets and retained diagnostic files. All checks passed. The
single native fake-runner marker and global RDMA NOTRUN are retained; neither
is silently converted into a full release verdict. Optional K14 fault-build
phases 4–6 and distinct-host/cross-HCA transport are outside this run.

The wave 183 native run was 17m31s versus the earlier 18m10s observation (about
39s/3.5% less), not a controlled whole-suite speed comparison. The earlier
same-coverage D39 comparison remains 162.450s to 60.110s summed shard time,
2.7 times faster with all 90 pairs retained.

The standalone D39 serial/focused proof remains on bdf2f4d2: those files and
the evidence runner are byte-identical, while the current full catalogue
still executes all three shards. This avoids repeating an unaffected pure
model without removing any command or reducing its 90-pair coverage.

## Qualified candidate after wave 184

Frozen source f3a09e9073de349d80eeab339720aae2d6e8e84d, tree
472114395dd14fb64b996261f6b149d950378cec, incorporates canonical devel
a7f451ca061f29295f8016919624003392adcad0. Wave 184 changes client write and
append deadline handling, so all affected combined gates ran again. Independent
review found no conflict: the task's memory batch, close RPC, pack oracle and
placement fixes are unchanged. All canonical Makefile commands and budget rows
remain. The new canonical replay_fan_budget sanitizer entry is present exactly
once in each full default list; combined counts are 113 ASan/UBSan and 100 TSan.

| Gate | Host | Result on this source |
| --- | --- | --- |
| Native catalogue | fcstor005 | COMPLETE, 986 commands, FAIL 0, no overruns; 1044.877s |
| ASan/UBSan | fcstor006 | 113 run, 0 failed; 635s test phase, 754.536s including sanitizer build |
| TSan | fcstor013 | 100 run, 0 failed; 986s test phase, 1015.604s including sanitizer build |
| TCP live modes | fcstor004 | All eight PASS, original checks and limits |
| Actual RDMA gates | fcstor008 | All four selected gates PASS, mlx5_2 active 200Gb/s InfiniBand |

| Retained timing gate | Observed time / unchanged limit |
| --- | --- |
| `python3 tests/test_d39_model.py --shard 0/3 --workers 3` | 37.3/45s, PASS |
| `python3 tests/test_pack_compact_progress.py` | 24.0/30s, PASS |
| `python3 tests/test_k36_recovery.py` | 22.5/35s, PASS |
| `python3 tests/test_d39_model.py --shard 1/3 --workers 3` | 14.5/25s, PASS |
| `python3 tests/test_d39_model.py --shard 2/3 --workers 3` | 8.0/10s, PASS |
| `./tests/test_txn_retire` | 4.6/10s, PASS |
| `python3 tests/test_gc_preferred_placement.py` | 0.4/5s, PASS |

The eight live durations were ordinary GC 44.568s; WAL tail 54.479s; KV WAL 17.585s; default replay 23.142s; expiry 97.881s; session append 53.679s; deferred close 124.312s; explicit cursor replay 23.092s. Deferred close retains the original
180s frontier, 1MiB body plus 64 unpublished 128KiB reservations (9MiB), and
all cleanup, exact reopen, DONE/STALE and physical reclamation checks. Placement
regressions still exercise the transfer path; the additional real forced-transfer
proof remains on bdf2f4d2, whose helper bytes are unchanged. Full native coverage
still includes all three D39 shards, full append plus k114, and K211 pin checks.

RDMA durations were append-failover 143.066s; k14-torn-read 169.303s; gc-reclamation 123.889s; ao-readdir 7.648s. Every measured gate counter line reports
post-setup TCP 0/0 and violations 0. Raw global NOTRUN/exit 3 remains for
unselected release rows; the native fake-runner's one expected hardware marker
also remains. These are scoped passes, not a release-wide verdict. Optional K14
fault-build phases 4–6, distinct-host/cross-HCA transport, and broader K191/alpha
acceptance remain outside this qualification.

All five normal builds and five extra native checks passed. The final parent
audit verifies all 5,059 tracked source files against frozen Git objects,
unchanged phase binaries, every archive member/hash, exact native command
multiplicities/indices and budgets, and the complete sanitizer entry sets.
It inspected 117 ASan/UBSan and 100 TSan diagnostic files without defect markers.
Text evidence under outputs/test-gates-20261130 is sealed:

| Archive | Verified text files | SHA256 |
| --- | --- | --- |
| g34-native/evidence.tar.gz | 239 | 08f76a39401635d1518cd9f10d8d0ba44a4667caafba43690168c589af40b2c6 |
| g34-asan/evidence.tar.gz | 164 | dd9d3497591fc420d55d158f74908f0fd5f2e041b047299be55a6ada6cd69be9 |
| g34-tsan/evidence.tar.gz | 151 | 51dcb793804a25899914bd6902b9beb5c27473cfd7086d47940267f9702ec7c5 |
| g34-live/evidence.tar.gz | 126 | 131d8d8089c37392c8c77e1f3cdc5ea6f80402cbeef934ee9d45eadd353d21ae |
| g34-rdma/evidence.tar.gz | 301 | 9c282099d5170ad86fdbfc0e864acd63267be17d262bf8d76fb7fab580b6564f |

Graph regeneration passed eight navigation checks and all 15 tests (110.498s),
with 29,278 nodes and 119,258 edges. All 2,783 input hashes match the frozen
candidate; the graph records 03d273c8e as its pre-merge source base, not as
the tested product identity. The protocol.h
partial parse, 101 symbol-less files and 4,369 unresolved calls remain reported
coverage gaps. Documentation checks passed.

Native elapsed time was 17m25s versus the prior 18m10s observation
(45.1s/4.1% less). This is not a controlled whole-suite comparison.
The controlled same-coverage D39 comparison remains 162.450s to 60.110s summed
shard time, 2.7 times faster; the standalone serial/focused proof stays on bdf2f4d2.
Those pure-model and runner bytes are unchanged; no native command was skipped.

A reviewed squash delivery 660f6f09a was prepared from this candidate, with
an exactly equal integration tree and only the recorded documentation changes
from the frozen test source. Its final merge guard stopped before any canonical
mutation because wave 185 had just landed. The passes above remain attributed
to f3a09e907. The new composition below was qualified before delivery.

## Final qualified candidate after wave 185

Frozen source 347d454009e4ef2e3e3651654b614f17cf03830a, tree
aa69d27f43885d8ef6d3e54a2940b002f513925c, includes canonical devel
b471fcad32b587f0b8be11473d215ffa080cdaab. The new retirement batching changes
transaction handling, so the combined native, sanitizer, live and hardware gates
ran again. Independent review verified that the only runtime/test changes from
f3a09e907 are the reviewed incoming wave 185 changes. The task's memory batch,
close-RPC classifier, pack oracle and leader-placement fixes remain unchanged.
No command, default sanitizer entry, workload, timeout or budget was removed
or reduced. Fresh clusters use the new log format; no compatibility is claimed.

| Gate | Host | Result on this source |
| --- | --- | --- |
| Native catalogue | fcstor005 | 986 commands, COMPLETE, 0 failures/overruns; 1038.074s |
| ASan/UBSan | fcstor006 | 113 run, 0 failed; 632s test phase, 752.137s including sanitizer build |
| TSan | fcstor009 | 100 run, 0 failed; 1014s test phase, 1044.620s including sanitizer build |
| TCP live modes | fcstor004 | All eight PASS |
| Actual RDMA gates | fcstor008 | All four selected PASS; active mlx5_2, 200Gb/s InfiniBand |

TSan moved to idle fcstor009 because an external session began using fcstor013.
Every normal build and the five extra native checks passed. Exact native command
multiplicities, indices and original limits are verified. Full append plus k114,
K211 pins and all three D39 shards remain present.

| Retained timing gate | Observed time / unchanged limit |
| --- | --- |
| `python3 tests/test_d39_model.py --shard 0/3 --workers 3` | 37.7/45s PASS |
| `python3 tests/test_pack_compact_progress.py` | 24.5/30s PASS |
| `python3 tests/test_k36_recovery.py` | 23.5/35s PASS |
| `python3 tests/test_d39_model.py --shard 1/3 --workers 3` | 14.3/25s PASS |
| `python3 tests/test_d39_model.py --shard 2/3 --workers 3` | 7.9/10s PASS |
| `./tests/test_txn_retire` | 4.4/10s PASS |
| `python3 tests/test_gc_preferred_placement.py` | 0.4/5s PASS |

Live durations: ordinary GC 43.817s; WAL tail 55.632s; KV WAL 17.786s; default replay 23.142s; expiry 99.033s; session append 53.378s; deferred close 125.864s; explicit cursor replay 23.142s. Deferred close retains the full 9MiB ownership fixture,
180s frontier and complete cleanup, reopen, DONE/STALE and reclamation tail.
RDMA durations: append-failover 144.918s; k14-torn-read 169.504s; gc-reclamation 122.889s; ao-readdir 8.095s. All measured RDMA counter lines retain post-setup
TCP 0/0 and zero violations. The expected native fake-runner marker and raw
RDMA global NOTRUN/exit 3 remain recorded for unselected release gates.
Optional K14 fault-build phases 4–6, distinct-host/cross-HCA transport and broader
K191/alpha requirements remain outside this scoped verdict. K204/K208 and other
unrelated open findings retain their canonical dispositions.

The parent audit verified 5,067 frozen tracked files, unchanged phase
binaries, exact native and sanitizer selections, and every archive member/hash.
All 117 ASan/UBSan and 100 TSan diagnostic files were inspected without defect markers.

| Archive | Verified text files | SHA256 |
| --- | --- | --- |
| g35-native/evidence.tar.gz | 239 | 93e6980fe55300ccd498f62b6807668aacfccdba7270837062c223534b3fbf35 |
| g35-asan/evidence.tar.gz | 164 | 6f00df459178060d79ffb07117db70c412ea4268ecf4808c56e78361e63e47c8 |
| g35-tsan/evidence.tar.gz | 151 | 462059d796133332e2e64a82611ae6ef759ff8816ada5db142ed78adc913ffec |
| g35-live/evidence.tar.gz | 127 | 3623e991bcd24498982f2c50f134f0ffcd4e103d584fcd0aec0f91caad4a3a24 |
| g35-rdma/evidence.tar.gz | 301 | dbb7c7a28eec146d56e365e58de12b9966d41d96c71d0faa916b01481d0e8d87 |

Graph: 29,307 nodes, 119,333 edges; all 2,787 input hashes match this frozen
candidate. The recorded source base 660f6f09a is the pre-merge HEAD. Eight
navigation checks and all 15 graph tests passed (134.221s); documentation checks
passed. The protocol.h partial parse, 101 symbol-less files and 4,371 unresolved
calls remain coverage gaps.

Native elapsed time is 17m18s versus the prior 18m10s observation
(51.9s/4.8% less), not a controlled whole-suite speed comparison.
The source-bound D39 comparison remains 162.450s to 60.110s summed shard time,
2.7 times faster. The standalone serial/focused proof remains on bdf2f4d2;
those model and runner bytes are unchanged, and all native shards ran again.

Canonical 063a0c7b0 subsequently added only status documentation and seven
standalone evidence scripts. Product code, build configuration, test code and
active qualification scripts are byte-identical. The new scripts pass Python 3.9 grammar or shell syntax checks; they
were not executed by these Linux runs. The delivery graph was rebuilt for
those additions: 29,342 nodes, 119,421 edges and
2,794 matching input hashes; all 15 graph tests passed
(109.637s), plus the documentation checks. Its base is 347d45400.
The partial protocol.h parse, 101 symbol-less files and
4,385 unresolved calls remain explicit graph coverage gaps.
Linux verdicts remain attributed to 347d45400, not relabeled as this later merge.

This delivery branch descends from canonical 063a0c7b0 and the reviewed task
squash 660f6f09a; it does not restore the discarded generated-graph commit.
The post-test delta is limited to the reviewed incoming documentation/evidence
scripts, refreshed graph, and our evidence/status pages with generated
architecture; qualified product code, build configuration, test code and active
qualification scripts are byte-identical. The final fast-forward preserves unrelated dirty and
untracked canonical files. Original tested commits remain in verified source
bundles, whose restore order was tested before scratch cleanup.

## Reproduction and final gate boundary

Use a fresh Linux checkout of the recorded final source, verified libfuse3 and
compiler dependencies, a usable /dev/fuse, and private short scratch paths.
Set EFS_FUSE_PREFIX, PKG_CONFIG_PATH, LD_LIBRARY_PATH, CPATH and
EFS_CLUSTER_SCRIPTS to the verified dependencies. Clear inherited test selectors,
timeouts, Python paths, preload, sanitizer and make overrides. Preserve all
phase identity/complete manifests, exact commands, durations and binary hashes.

```sh
python3 scripts/evidence/test-efficiency/run_gates.py --phase build --jobs 8 --output /tmp/efs-evidence-build --scratch /tmp/efs-scratch-build
python3 scripts/evidence/test-efficiency/run_gates.py --phase full --jobs 8 --output /tmp/efs-evidence-full --scratch /tmp/efs-scratch-full
python3 scripts/evidence/test-efficiency/run_gates.py --phase live --jobs 8 --output /tmp/efs-evidence-live --scratch /tmp/efs-scratch-live
python3 scripts/evidence/test-efficiency/run_gates.py --phase focused --jobs 8 --output /tmp/efs-evidence-focused --scratch /tmp/efs-scratch-focused
EFS_SAN_LOGDIR=/tmp/efs-sanitizer-asan EFS_SAN_JOBS=16 bash tests/sanitizer_check.sh asan
EFS_SAN_LOGDIR=/tmp/efs-sanitizer-tsan EFS_SAN_JOBS=16 bash tests/sanitizer_check.sh tsan
```

Run modes on separate idle hosts or sequentially, not alongside the measured
native pool. Sanitizer defaults and all entries remain; inspect the run/fail
counts and diagnostic files, not only wrapper exits. The full native catalogue
must retain full test_append_transaction as well as its k114 subset and the
expanded test_k211_pin_claim against the changed memory backend.

On an available real HCA (the final run selected fcstor008, mlx5_2, active
200Gb/s InfiniBand), run the four actual hardware harnesses with their unchanged driver
fixtures and deadlines, using a fresh OUT/WORK outside Git:

```sh
python3 scripts/qualify.py run --loopback 3 --candidate RECORDED_SOURCE \
  --rdma-dev mlx5_2 --rdma-ip 172.16.223.62 \
  --port-base 24740 --private-port-base 24700 \
  --gates append-failover,k14-torn-read,gc-reclamation,ao-readdir \
  --out /tmp/efs-rdma-evidence --work /tmp/efs-rdma-work --keep-work
```

No shortened fixture overrides: append uses 8,000 records/four writers; K14
uses driver-default phases 1/2/3/7; GC includes POSIX and PUT-barrier fault;
AO uses its default workload. Runtime transport evidence must prove RDMA,
not merely a device's existence. This is one host/HCA with private loopback
clusters, not distinct-host or cross-ocean qualification. The native
test_qualify_rdma_live.py intentionally tests a fake runner and prints that
hardware is NOTRUN there; actual hardware evidence is recorded separately.
Unselected global qualification ledger rows can remain NOTRUN; report the four
selected gate results individually without claiming whole release completion.

Raw evidence is outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/test-gates-20261130`. After sealing text logs, results, source/binary
hashes and profiles, stop only owned processes/mounts and prune task-owned
runtime stores/build/source payloads. Exact deleted paths go in PRUNED.txt;
shared dependencies and other sessions' work remain. Cleanup completed after merge: 27 task-owned Linux scratch roots, six shared
transfer archives, five private task clones and their branches, and reproducible
local transfer/source payloads were removed. Source/owner, process and mount
guards passed. Text evidence, profiles and verified source bundles remain;
`PRUNED.txt` records the exact removed paths. Other sessions and shared
dependencies were preserved. The tested source objects are preserved
in verified source-bundles/tested-candidates.bundle; its manifest records
exact preserved refs and SHA256s.
Child bundles and their restore order are recorded beside it. On hosts use
`~/bin/edelete --force --delete <task-root>` only after source/owner, live PID
and mount guards pass.
