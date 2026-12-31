# P3-E/F proof rehabilitation — November 25, 2026

**PASS: bounded local test/tool rehabilitation. NOTRUN: Stage 3 acceptance.**
The independently mergeable subset changes tests, their Makefile/catalogue wiring,
and a negative-control runner. It changes no product source. The GETCHUNKS pair
candidate remains private; P3-F CREATE remains deferred. This follows the
[parked experiment review](stage3-experiment-review-20261123.md) and
[Stage 3 P1/P3/P4 requirements](../archive/alpha-1.0-checklist-history.md#p-stage-3-performance).

## Identity and changes

- Current base: `ec999268e8004ab0230fc7b57c58aa6909fd6507`.
- Tested test/tool source: `1de0d4d61a0e39e6f2156790987657cb040720de`.
  Runs before this commit used the identical staged source bytes.
- Parked source reviewed: `41cc1438d4413b132ac50fad967a6cd7a886c30a`.
- Private product commit: `51743ecb676e24b89991bcdfeb17a80ca8eecc4f`, based on
  the test/tool commit, contains only the original 18-line GETCHUNKS fence
  replacement reconciled against current raft_host. Do not integrate this commit
  with the test/tool subset. Its source SHA-256 is
  `f66508266d9ab7a358e8ae872d60da7365a4fc3a471cb70588a35a5135b13b76`.

`tests/test_stage3_getchunks_proofs.py` now uses the canonical `csrc` seam,
stubs current `host_accepting`/`set_inode_rc`, links pthread explicitly, compiles
with warnings as errors, and bounds compilation/execution to 10/15 seconds.
It is wired into `make test` and the catalogue. Default mode checks safety on
both the unchanged scalar handler and the private candidate. `--expect-pair`
adds an explicit dispatch assertion; unchanged scalar source must fail it.

The fixture resets freshness per collect rather than accepting accumulated
proof counts. It covers each proof's hard failure/BUSY, four-attempt exhaustion,
both single-group masks, one-chunk windows, changed stamps/count/generation/
epoch/history, moved pending decisions and pending overflow. It extracts the
real handler but replaces authority/collection/proof calls: it does not prove
concurrent storage publication or real network timing.

The runner retains each exact mutated source, command, exit, elapsed time and
log. Nine safety mutations are rejected on both sources; two additional pair
mutations (omit second proof, ignore pair failure) are rejected on the candidate.
Only an assertion failure **after COMPILE PASS** counts as a killed mutant.
Compile errors, timeouts and unmatched mutation anchors are FAIL, never PASS.
These are explicit current controls, not a claim that the historical review's
unnamed two surviving mutants were reproduced byte-for-byte.

## Failure and deadline disposition

No read_proof owner or active K fix is duplicated. The current owner already
requires a pair to drain its borrowed helper even when the first proof fails.
`test_pair_failure_drains_helper_before_host_free` and the remote-pair harness
pass. Returning early would leave borrowed stack/host references alive; no
cancellation scheme is introduced. **The private optimization still increases
failed-first latency by waiting for the second proof.** Mixed local-first still
serializes the remote proof. Both remain product limitations.

Existing remote-pair controls pass for inherited deadline ownership, helper
reuse, saturation, total/partial worker-init failure and refusal. The interface
suite's real local deadline test also passes. These do not establish a new
whole-handler deadline: BUSY may retry four times and remote/applied waits have
the owner's existing independent bounds. No latency acceptance is claimed.

## Local results and reproduction

Environment: macOS Darwin arm64; Apple clang 21.0.0
(`clang-2100.3.34.2`); Python 3.15.2 and system Python 3.9.6. Single local process
fixtures with fake authority/RPC seams, no cluster, topology or TCP/RDMA traffic,
no data-I/O mode, payload, store or fixture quota. Pair controls use the existing
bounded helper pool. No daemon was built. No resource grant, remote run, push,
soak restart or evidence pruning occurred; soak remains explicitly stopped.

From the test/tool checkout, with C compiler, pthread and Python available:

```sh
python3 tests/test_stage3_getchunks_proofs.py
python3 scripts/evidence/p3-ef/run_local.py --out /tmp/p3-ef-baseline-new
# Private branch is locally available; this does not change the checkout:
git show 51743ecb676e24b89991bcdfeb17a80ca8eecc4f:src/server/raft_host.c > /tmp/p3-ef-private.c
python3 scripts/evidence/p3-ef/run_local.py --source /tmp/p3-ef-private.c --expect-pair --out /tmp/p3-ef-candidate-new
CC='cc -fsanitize=address,undefined -fno-omit-frame-pointer' python3 tests/test_stage3_getchunks_proofs.py
CC='cc -fsanitize=address,undefined -fno-omit-frame-pointer' python3 tests/test_stage3_getchunks_proofs.py /tmp/p3-ef-private.c --expect-pair
python3 tests/test_getchunks_collect_retry.py
python3 tests/test_readindex_remote_pair.py
make tests/test_read_proof LDFLAGS='-lpthread -lm'
./tests/test_read_proof
python3 tests/test_make_test_recipe.py
python3 tests/test_tests_for.py
python3 tests/test_tmpdir_hygiene.py
/usr/bin/python3 tests/test_stage3_getchunks_proofs.py
/usr/bin/python3 scripts/evidence/p3-ef/run_local.py --out /tmp/p3-ef-python39-new
sh scripts/rebuild-code-graph.sh --out /tmp/p3-ef-graph-new
python3 tests/test_code_graph.py
```

Use new output directory names; the runner refuses to overwrite evidence.
Python drivers remove only their temporary generated build directories. Keep
runner outputs; do not run broad cleanup. The standalone binary was retained
outside Git with the raw evidence. The make build's identity was
`ec999268e800-dirty` (only tests/tools changed); Apple clang emitted the existing
unknown `-Wno-stringop-truncation` warning, but built and ran successfully.

**PASS:** native default/candidate oracle, 9/9 baseline and 11/11 candidate
mutations, scalar dispatch negative control, both oracle ASan/UBSan variants,
Python 3.9 default oracle and 9 mutation controls; collect-retry test; all six
remote-pair variants; full read_proof interface; Makefile/catalogue/tempdir
checks; 13 code-graph tests; documentation links (zero dangling links or orphan
scripts). The canonical candidate graph validates 8 known-bug navigation checks
(24,000 nodes, 99,052 edges). It reports protocol.h parser coverage gaps,
90 source files with no modeled symbols and 3,147 unresolved calls. A test edge
is catalogue navigation, not runtime proof. Generated graph stays outside this
merge subset and should be regenerated on integration.

Raw evidence root:
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-proofs-20261125/outputs/`.
No raw captures are committed. Useful retained manifests (SHA-256):

- `evidence-baseline-final/results.json`:
  `2decb41711beec67079b0f19820d54a533cd13aa4e0f968ab63bdcc47e4ea92b`.
- `evidence-candidate-final/results.json`:
  `0dfb830f9f73f473186d783d7523e273b266336688b38edb7c51cbc87e5c02dc`.
- `verification/results.json`:
  `117facb93c329839c48599ae0942edb9c125bebe29c32227b75b602ad503461e`.

## Remaining gates

**NOTRUN:** frozen P1 at 3/6/9 members; real private end-to-end A/B with pinned
builds and unchanged workload; read/create tails, CPU/RSS/allocations/lock wait,
RPC/retry counts; Linux GCC 11 full build and measured catalogue budget; TSan;
live changed leaders/lagging replicas, publication/truncate, stale routing,
same-name CREATE and lost replies; affected Stage 2/topology/TCP/RDMA gates.
The old fake-2-ms benchmarks are not imported or promoted to evidence. No
performance keep decision under P4 is justified. P3-E/F remain OPEN.
