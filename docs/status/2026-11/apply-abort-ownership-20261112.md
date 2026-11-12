# Apply ownership and abort trial — 2026-11-12

Purpose: W171 unfamiliar-agent trial and W172 counter rollback correctness.
This is one investigation, not a controlled before/after benchmark. No
percentage context savings or full-cluster qualification is claimed.

## Verdict and source

Baseline **FAIL**: `fc9bfc5c86246ad90ed63b5c632ef54dc193e1ce` on
`devel-split`. Real DEGRADED_CLEAR and final GC_ACK stage their deletes and
lower known counters; a failed final KV commit retains both rows but leaves
both counters zero. This can suppress the host's next rebuild/GC scan.

Readability/concurrency commit: `53024a1ae`. The corrective change in this
page's commit adds a host-owned abort hook and cancels an in-flight counter
derive. Production source/test hashes and binary identities are retained in
the evidence manifest. Focused validation is described below; live cluster,
RDMA and whole-repository `test-all` are **NOTRUN**.

## Ownership result and correction

The LSM's thread-local apply scope owns staged rows and the writers lock.
Other threads' gets and scans see the old committed table before abort and
after abort; a successful end publishes rows and cursor atomically. A sync
hold separates publication from durable completion. Successful sync release
or captured-prefix sync gates recovery cursor/checkpoint advancement.

Shared counter notes have their own leaf mutexes. They can be observed
before the rows commit. The initial answer correctly separated these states
and found contradictory after-commit comments, but initially proposed only
contract corrections/tests while identifying the known-negative abort risk.
Review required a real production operation and preserved failing test before
any fix, plus explicit distinction between business refusal and scope abort.
The failing driver established that path. `host_apply` now invalidates both
hints only after an actual abort or failed final commit, not after a business
refusal normalized to a successful apply.

Undoing deltas or plain invalidation is insufficient: a pre-abort scan may
miss an earlier successful insert whose positive note the reset discards.
Each existing single-thread derive sequence now tracks active/cancelled
state under its counter mutex. A cancelled result leaves the hint unknown;
a fresh begin/scan/derived restores it. No KV callback framework, new lock
nesting, encoding change or backward compatibility is introduced.

## Investigation record

Stable local evidence:
`/Users/mike/Documents/Codex/artifacts/apply-abort-trial-20261112/`.
The initial conclusion was frozen read-only before edits; SHA-256:
`f383eaa7142e0f2236ea99f8bbc28c8b98b150e77503c35096fa48b084b9ab13`.
`ledger.jsonl` records commands, source ranges, searches, contracts, tests,
timestamps, review corrections and mechanical full-file edit reads. Command
outputs are retained separately, including all failures. Source ranges,
search output and automated file I/O are counted separately in the final
reading summary; rereads are not reported as unique lines. Before edits,
18 explicit range opens covered 2,890 unique file/line coordinates (including
instructions/contracts/tests), plus 425 command-output lines including graph
and search results. Later validation reading is included in the external
summary; these are not a comparison score. Mechanical editing and build/graph
tool reads are separate from text emitted for agent inspection. Inline edit
scripts are in the tool transcript; the ledger records their whole-file reads
and checkpoints, not a byte-exact replay of every inline command.

The first graph query was broad/truncated; it reached publish rather than
the apply-scope owner. The metadata guide led to the visibility contract and
KV owner. A failed search for nonexistent `kv_lmdb.c` is retained. The skill
read was tool-truncated; its query reference was read later. The initial
query did not first expand vocabulary as that reference asks. These are
trial limitations, not hidden improvements. A route for the exact question
now names the KV owner and points to the host/counter boundary.

## Reproduction and environment

Host `intel1_efs`: Linux 6.12.0-211.67.1.el10_2.x86_64, GCC 14.3.1,
8 logical CPUs. All-user workload inspection found no active EFS daemon or
build/test. Another user's sleeping monitor was left alone. No cluster or
transport is used: real local buffered LSM WAL/segment I/O in SYNC mode,
small rows, default test memtable limits, one apply owner and one joined
observer/derive thread. Tests run under 60-second external deadlines.

Only source was transferred to the newly owned directory
`/tmp/efs-apply-abort-trial-20261112-f383ea`. Stable raw logs:
`intel1_efs:/data1/efs/evidence/apply-abort-trial-20261112-f383ea/`.
No existing cluster, payload or other agent's fixtures were accessed.

From a clean checkout with GCC, make, Python and libibverbs headers/library:

```sh
make -j4 tests/test_kv_lsm tests/test_meta_apply
timeout 60 ./tests/test_kv_lsm
timeout 60 ./tests/test_meta_apply
timeout 60 python3 tests/test_apply_unsupported.py
for test in test_cursor_checkpoint test_host_checkpoint test_checkpoint_worker test_kv_prefix_worker test_host_retire test_publication_persistence; do
  timeout 60 python3 tests/$test.py || exit
done
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

For the original failure, build `libefs.a` from baseline
`fc9bfc5c86246ad90ed63b5c632ef54dc193e1ce` in a new temporary checkout,
and copy this commit's `scripts/evidence/w172/counter_abort_baseline.c` there:

```sh
gcc -std=gnu11 -Iinclude -Isrc -Isrc/common -Ideps/blake3 counter_abort_baseline.c libefs.a -lpthread -lm -ldl -libverbs -o counter-abort
timeout 30 ./counter-abort /absolute/path/to/new-owned-fixture
```

Expected baseline exit 1: `rows=1,1 counters=0,0`. This baseline-only driver
models the old host lifecycle; it deliberately does not call the new abort
hook. Fixed regressions execute each retirement separately through the real
metadata/LSM functions, and the actual `host_apply` source slice checks the
hook on dispatch/final-commit failures and its absence on normalized STALE.

## Validation and limitations

Baseline focused KV/metadata tests **PASS**, demonstrating the old coverage
gap. New concurrent KV visibility test **PASS** before the counter fix.
Original undercount reproducer **FAIL** as expected, retained unchanged.
Fixed focused counter/visibility tests, full KV and full metadata tests,
and production host apply test **PASS**. The host test initially failed to
compile because the added private LSM include conflicted with its controlled
Raft stubs; injection was moved to a separate test translation unit. Both
logs are retained. An early docs check failed while this page was still
absent; that failure is retained too.

Observers use joined threads/condition handshakes, not sleep-based visibility
claims. Counter rows remain staged while another thread observes the old
row and early zero; after abort it sees retained row plus unknown hint.
Concurrent cancellation covers a scan predating a committed insertion and
a later abort. Full cold/reopen and poisoned-scope tests remain in the KV
suite. These do not simulate power loss; visibility is not fsync proof.

The scope remains one serialized apply owner and one derive thread per
counter. Hints may temporarily lead staged lowers; successful-apply upward
drift remains intentional. Non-host users of raw LSM scopes own their own
metadata abort hook. Cluster retry timing and live repair/GC scheduling are
not qualified by these tests.

Documentation checks and canonical graph validation **PASS** after correcting
case-map formatting and adding the new route's required independent paraphrase.
Earlier failures are preserved. Graph coverage still has one partial parse
(`include/efs/protocol.h`, region at line 340), 80 symbol-less files and
1,922 unresolved calls; graph edges are navigation, not concurrency proof.

Linux binary SHA-256 identities:
- `test_kv_lsm`: `efde2c319c1b76ddbf9972b96d5f6aa9b266416cc4b3daa53a6c74cfc54c1f82`
- `test_meta_apply`: `646e603d4740c61bdcfa916e8ddd855413a3c5b3bdb981168e45b40b9bc5b714`

Cleanup completed after verifying all retained log hashes, ownership and
absence of processes/mounts referencing the owned directory. The temporary
source/build tree, binaries, archives and fixture were removed. Logs, source
and binary hashes, and the original failing driver remain in stable evidence;
`PRUNED.txt` records the deletion. No existing cluster was touched.
