# Native transaction retirement efficiency — 2026-11-30

Focused and combined qualification PASS; see the authoritative
[combined gate results](../../testing/test-gates-20261130.md).
This is follow-up to the three timing exceptions in
[the test efficiency qualification](../../testing/test-efficiency-20261130.md).

## Source, cause and change

Baseline: a102e2b78d53c541a70592ff0db9a5963e7c4a6a. Product correction:
e3612f099012ba334715fbe3b51426ed51e6fb2e; sanitizer wiring:
81407a548854fdc817a906ba6bb70e214f001b7c. Only `src/kv/kv_mem.c`
changes product behavior. Its SHA256 is
`8c274a6b4f4b83b7912b401fdab3ca4f88101dc984f5424a8b2ec38d70bba6b5`.

On idle fcstor005 the unchanged retirement command took 10.173 seconds
(user CPU 10.090), exceeding its existing 10-second budget. An external
instrumented copy took 10.187 seconds; `test_bounded` consumed 9.981 seconds.
The memory backend allocated 143,159,394 objects / 2,958,912,369 requested
bytes over 10,139 whole-store clones. Clone allocation/copy alone consumed
3.151 seconds; that measurement excludes subsequent frees and traversals.
The other retirement cases together took approximately 0.204 seconds.

`mem_batch` now prepares only batch inputs before an allocation-free ordered
commit. It copies all keys and values before changing the store, so later
invalid items or allocation failures leave the whole store unchanged. Repeated
PUT/DEL operations retain input order, missing deletes succeed, unrelated
records stay in place and the existing batch counter/fault behavior remains.

The focused candidate retained the original retirement source byte-identically,
SHA256
`ccbb41c147514a45eb432b68ec08ff16069fef76369a8fb457deb3a1bedeff6a`.
All 3,000 transactions, 400 replay transactions / 1,569 commands, crash/reopen
boundary, LSM flush/compaction fixture, cursor repetitions and assertions remain.
No timeout, budget, fixture, attempt count, sleep or scenario was changed by
this fix. Wave 182 later adds retirement checks in the combined candidate.

## Focused results and reproduction

Environment: fcstor005, AMD EPYC 7402P, Linux 5.14, Python 3.9; existing
private libfuse dependency, normal native compiler flags. No competing EFS
workload was observed. Baseline built under `/tmp/efs-g30-n5/src`; candidate
was copied to `/tmp/efs-g30-n5/candidate` and patched from the exact baseline.
These unit commands use no network/FUSE cluster. LSM fixtures retain NOSYNC,
16 KiB replay memtables and the original restart/flush workload.

| Command/check | Exit | Result |
| --- | --- | --- |
| `make -j16 all efsd tests/test_txn_retire tests/test_kv tests/test_txn` | 0 | Candidate rebuilt |
| `./tests/test_txn_retire`, three runs | 0 | 4.844 / 4.445 / 4.633 s, original 10 s budget |
| `./tests/test_kv`, `./tests/test_txn` | 0 | All original unit checks |
| `python3 tests/test_kv_mem_batch_work.py` | 0 | 0.455 s; 18 allocations, original backend 6,160 |
| New regression, ASan/UBSan and TSan flags | 0 | Both instrumented executions pass |
| Original retirement fixture with changed backend ASan/UBSan | 0 | Changed backend instrumented, other library objects normal |
| Three regression mutants | 0 | All compile and reach runtime; all killed |
| Python 3.9 `py_compile` | 0 | New regression |

The deterministic regression fails the original backend's work bound and
checks every staged allocation failure for full-store rollback and zero leaks,
ordered duplicate operations, absent deletes, empty values and all 2,048
unrelated records. Reproduce the runtime mutants (restored whole-store clone,
reversed commit order, leaked rollback records) without editing the checkout:

```sh
python3 tests/test_kv_mem_batch_work.py
python3 scripts/evidence/test-efficiency/kv_mem_batch_mutants.py --output /tmp/efs-native-mutants-new
EFS_TEST_SANITIZE=1 python3 tests/test_kv_mem_batch_work.py
EFS_TEST_TSAN=1 python3 tests/test_kv_mem_batch_work.py
```

Integrated catalogue row: `python3 tests/test_kv_mem_batch_work.py`, 5 seconds,
one slot. The existing retirement budget remains 10 seconds. The combined summary records catalogue integration, full ASan/TSan, native/RDMA,
graph and documentation gates.

## K36 retained exception

No K36 product, harness, schedule, slot or limit changes are proposed. Its
historical pooled 46.4/35-second failure remains. New unchanged runs passed:
solo 21.919, 22.099, 27.416 and 23.725 seconds; a representative eight-command
pool passed in 20.175 seconds. Every run retains all 11 per-step recovery,
fault, fence, missing-fragment and packed-segment checks. The final repetition
had already started when the coordinator bounded further diagnostics; the
owned launcher was stopped and no subsequent repetitions ran.

The pool included the original K129 dead-appender, K137 foreign-hold,
expiry-policy, K54 fence, concurrent-create observer, put-ticket compaction
and soak-name commands; every command ran once and passed. External process
group CPU, threads and I/O samples were retained. This does not reproduce the
historical overrun or establish a contention cause. Only the coordinator's
full final pooled catalogue can close the current timing gate.

Raw text evidence, source/binary hashes and external diagnostic scripts are
outside Git under `outputs/test-gates-20261130/native/` in the coordinator's
workspace. Original failures remain separately retained. Remote scratch root
is `/tmp/efs-g30-n5`; cleanup is coordinator-owned after evidence collection.

The wave 183 full pool on 697465829 passed K36 recovery in 20.7/35s and expanded
retirement in 4.5/10s. The original K36 overrun remains recorded; this does not
establish its historical cause.

The wave 184 composition f3a09e907 also passes the full native and sanitizer gates; exact timings and source-bound evidence are in the [combined qualification](../../testing/test-gates-20261130.md).

The final wave 185 composition 347d45400 also passes the full native and sanitizer gates; the [combined qualification](../../testing/test-gates-20261130.md) preserves all source identities and timings.
