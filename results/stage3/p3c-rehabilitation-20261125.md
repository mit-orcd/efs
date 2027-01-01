# P3-C rehabilitation — 2026-11-25

**Local correctness controls PASS; product acceptance OPEN; P1, end-to-end A/B,
Linux and affected Stage 2 gates NOTRUN.** No performance measurements were run.
Purpose: [P3-C and P4](../../docs/status/archive/alpha-1.0-checklist-history.md#p-stage-3-performance).
The stopped soak remains stopped. No remote activity, grant, push or evidence pruning.

## Source and disposition

Private clone from requested devel `ec999268e8004ab0230fc7b57c58aa6909fd6507`.
The owner has no changes from parked base `620c46c37` through this devel commit.
Shared checkout dirty documentation/graph changes were inspected by status only;
none were imported or modified. Parked `868ff2b5f` was split selectively:

- `bce490c6b`: independently mergeable correctness tests and catalogue wiring.
  The public RPC pause tests exercise both successful and lost multi-stream
  replies while newer active and landed tickets appear. The included-owner
  oracle checks survivor bytes, flags, ordering, capacity and 256 duplicate ACK
  masks plus nine leading counts. Both old and new owner satisfy these checks.
- `a6457a8af`: PRIVATE optimization only, identical owner bytes to parked candidate.
- `f3d040f47`: independently mergeable mutation tool, after the test commit;
  cherry-pick it while skipping the optimization. It runs five controls on devel
  and adds the duplicate-filter control when that branch exists in the owner.

Do not cherry-pick the whole series as optimization acceptance. The old A/B
launcher and historical status page were not imported: the launcher does not
supply frozen-P1 or end-to-end qualification. Historical evidence remains intact
at `8000f066e:docs/status/2026-11/p3c-ticket-compaction-20261122.md` in the parked
clone and the [review](../../docs/status/2026-11/stage3-experiment-review-20261123.md).

## Checks and exact evidence

Source under test: `a6457a8af2dffdb179949f35a29f89d2e4705a74` plus the mutation
runner committed as `f3d040f47`. Test code was committed at `bce490c6b`.
Owner SHA-256 `ea044e864c5e7c59f2b60a99d13b0398f55cb331983181b9c103153368ba0f60`;
base owner `ce013baa3464da300d5dd0c6430a2b1a3901cbae09ed4eae078a4b8a381248b6`.
Oracle SHA-256 `e5bd1e59edad05447cda0e66ddefaddf788c38ba08bb2831ce05c49ae9a1b602`;
runner SHA-256 `e7d0f913e5f231a9fdae2e7590020a2120e6e338bd214c57360107d7c8d667ec`.

Environment: Darwin 27.2.0 arm64, Apple clang 21.0.0
(clang-2100.3.34.2), Python 3.15.2. In-memory fixture, 32–65536 ledger
entries; no daemon, mount, topology, TCP/RDMA, payload I/O, storage quota or
prebuilt libefs. Oracle compiles the entire owner with portable BLAKE3,
`-O2 -std=gnu11 -Wall -Wextra -Werror`, pthreads; flags and exact source list
are in the committed test. Temporary binaries are deleted automatically.

| Check | Result |
| --- | --- |
| Public owner and compact oracle on unchanged devel owner | PASS |
| Public owner and compact oracle on private candidate | PASS |
| Compact oracle (also invokes public fixture), ASan+UBSan and TSan, both owners | PASS |
| Ticket RPC regression | PASS |
| Baseline mutation control plus five semantic mutants | PASS control; 5/5 KILLED by assertions |
| Candidate mutation control plus six semantic mutants | PASS control; 6/6 KILLED by assertions |
| Make recipe, selectors, scratch-directory hygiene | PASS after catalogue row added |
| Initial catalogue check before row was added | FAIL, missing row; repaired and rerun |
| Linux/gcc 11, Python 3.9, full catalogue and K32 linked-library test | NOTRUN |
| Frozen P1, end-to-end A/B, affected Stage 2, performance keep decision | NOTRUN |

Mutations: ignore ACK selection, wrong sequence, no notification, wrong notification
identity, skip last ACK, and omit duplicate filtering. Compile success is explicitly
marked; a timeout, compile error or unclassified nonzero exit is ERROR, never a kill.
The published review says 4/5 historical mutants died but does not identify the
survivor. We do not claim these are those same five, or close an unidentified
historical mutant. The newly missing duplicate branch is now demonstrably covered.

Raw local logs and mutated source are retained outside this repository at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-tickets-20261125/work/`.
`mutations-{baseline,candidate}/results.json` records each source digest and exit.
No old capture was pruned. Binary identity is the freshly compiled fixture/source
and recorded flags; no persistent product binary was built.

## Reproduce bounded local controls

From this repository, use a fresh absolute `OUT` directory outside Git, Python 3,
a native compiler and pthreads. These commands do not run a benchmark:

```sh
mkdir -p "$OUT"
git show ec999268e8004ab0230fc7b57c58aa6909fd6507:src/client/put_ticket_owner.c > "$OUT/base.c"
python3 tests/test_put_ticket_owner.py
python3 tests/test_put_ticket_compact.py
EFS_PUT_OWNER_SOURCE="$OUT/base.c" python3 tests/test_put_ticket_compact.py
EFS_TEST_SANITIZE=1 python3 tests/test_put_ticket_compact.py
EFS_TEST_TSAN=1 python3 tests/test_put_ticket_compact.py
EFS_PUT_OWNER_SOURCE="$OUT/base.c" EFS_TEST_SANITIZE=1 python3 tests/test_put_ticket_compact.py
EFS_PUT_OWNER_SOURCE="$OUT/base.c" EFS_TEST_TSAN=1 python3 tests/test_put_ticket_compact.py
python3 tests/test_put_ticket_rpc.py
python3 scripts/evidence/p3c/mutations.py --owner "$OUT/base.c" --out "$OUT/base-controls"
python3 scripts/evidence/p3c/mutations.py --out "$OUT/candidate-controls"
python3 tests/test_make_test_recipe.py
python3 tests/test_tests_for.py
python3 tests/test_tmpdir_hygiene.py
```

Each mutation subprocess has 150 seconds; fixture execution has 120 seconds;
normal catalogue ceiling is 30 seconds. No timing verdict derives from these
limits. Preserve raw output and its SHA-256 alongside the results. Cleanup:
fixture temporary builds self-remove; retained evidence is not automatically deleted.
At integration, rebuild the canonical graph using `sh scripts/rebuild-code-graph.sh`
and run `python3 tests/test_code_graph.py` on the actual merged tracked source.
The original graph was used only for navigation; it is not an updated coverage claim.

## Remaining qualification recipe — NOT EXECUTED

1. Prerequisites: Stage 2 passes on a frozen baseline; P1 owner supplies immutable
   3-, 6- and 9-member topology manifests, supported TCP/RDMA cells, actual host
   authorization and frozen workload commands. Record source, compiler/link flags,
   binary hashes, filesystem/mount options, direct/buffered I/O, quota, fixture
   sizes, clients/concurrency, warmup, measured duration and deadlines. No host
   assignments or durations can honestly be filled in before that freeze. This
   page grants no resources and does not authorize restarting any soak.
2. Run P1's same-candidate three repetitions of tiny-file creation, ior easy/hard,
   two-client/core suite timings, delete/reclaim and `.efs` under load on each
   topology. Retain exact commands and all-user host activity. Do not substitute
   the parked fixture benchmark for this baseline.
3. Build A from that frozen baseline plus tests/tools. Build B from the same
   source plus only `a6457a8af`'s owner delta, re-reviewed if the owner has moved.
   Pin actual resulting commits and all binary hashes. Any correctness conflict
   returns this candidate to private review, not automatic acceptance.
4. Freeze identical workloads/fixtures and run three comparable trials per build
   and topology/transport cell (order A1,B1,B2,A2,A3,B3). Recreate the same fresh
   fixture for each run; execute the exact frozen P1 argv, not a newly chosen
   microbenchmark. Compare write/close throughput and p50/p95/p99 individually.
   Attribute CPU, allocation/copy volume, ledger occupancy/batch distribution,
   real ledger and closure-lock hold/wait, RSS, RPC/Raft entries and per-node
   activity in separate profiling runs. Do not compare profiled timings to plain
   timings or use a mocked callback as closure-lock evidence.
5. Preserve counterexamples: single-ticket copying is unchanged; historical
   capacity/tail/32 waiter p95 was 1567 µs candidate versus 175 µs baseline;
   capacity/head/1 hold p95 was 2069 versus 924 µs. Check tails and small batches
   explicitly against real occupancy frequencies. No blanket speedup or invented
   regression tolerance is authorized. Record inconclusive results as such.
6. Rerun the local controls above on both builds, Linux/gcc and applicable
   sanitizer/concurrency configurations, plus `tests/test_k32_entry_count.py`
   after building its required library. Run the affected Stage 2 gates using the
   frozen cluster JSON and new external output for each cell/build:

   ```sh
   python3 scripts/qualify.py run --cluster "$CLUSTER_JSON" \
     --candidate "$SOURCE_SHA" --out "$GATE_OUT" \
     --gates identity,topology,posix-core,posix-2client,posix-durability,k13-tickets,fragment-integrity,gc-reclamation \
     --allow remount
   ```

   This is a future recipe only: remount/cluster actions require that later run's
   explicit authorization and ownership. Preserve driver default deadlines and
   every PASS/FAIL/NOTRUN; satisfy any additional plugin prerequisites instead of
   dropping gates. Exercise lost settlement replies, concurrent PUT/settle,
   exact ticket authority, capacity and durable/read-back data on the supported
   TCP/RDMA cells. Extend the gate set if the integrated owner changes scope.
7. Record P4 with exact per-run results and affected-gate outputs. Keep only for
   reproduced end-to-end gain and passing gates; otherwise revert/park. Neither
   new tests nor lower fixture copy bytes satisfy this decision.
