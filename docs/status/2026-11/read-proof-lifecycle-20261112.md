# Read-proof publication and shutdown borrowing — Nov 12

Follow-up: [Nov 13 real daemon shutdown and Linux qualification](read-proof-live-shutdown-20261113.md). The verdict below describes this earlier local run.

**Verdict: PASS for local interface schedules; NOTRUN for live daemon shutdown
and Linux qualification.** W171 / structure task #2. No demonstrated production
bug and no runtime algorithm change. This extends the [owner extraction](read-proof-ownership-20261111.md),
not its distributed or performance qualification. The [ownership chain](../../how-it-works/read-proof-lifetime.md)
is the starting point for future lifecycle changes.

Tested source: `ac7c1eb3ab9d74498c0660087124c8355757d0aa` (test sources were
built before committing those identical files), based on devel `1ff2bb903ccd`.
The changes add five cases (42 total), test-only pthread wait observation and
replace the follower-redirect source splice with compiled production interfaces.
The public contract now states borrowing/cancellation explicitly. No new runtime
stop method or callback interface: adding one without a demonstrated bug would
obscure the existing external drain obligation. `read_proof_start_requested`
continues to publish without waking; the host owns the subsequent wake.

Environment: local arm64 macOS Darwin 25.6.0, Apple clang 21.0.0
(clang-2100.3.34.2), pthreads, fake Raft getters/host RPCs, two metadata groups,
up to four concurrent request threads plus the production persistent pair pool.
No cluster, transport, filesystem data fixture, buffered/direct I/O or quota
applies. All waits use explicit synchronization; harness barriers expire in five
seconds and production deadlines remain 400 ms. No remote host was used or signaled.

## Results

- Baseline: ordinary `make tests/test_read_proof` failed to link because this Mac
  lacks `libibverbs`; retained `baseline-build.log`. With `LDFLAGS='-lpthread -lm'`,
  unchanged 37-case baseline PASS. This is an environment limit, not a fixed bug.
- Updated 42-case test: PASS; read-proof selector PASS; follower redirect Python
  entry point PASS; existing coalescer, remote-pair and session-read-proof Python
  tests PASS; privacy and privacy self-test PASS.
- Targeted AddressSanitizer+UBSan: PASS, all 42 cases. Targeted ThreadSanitizer:
  PASS, all 42 cases. These are targeted binaries, not the whole sanitizer lane.
- Four intentional mutants: all rejected. Removing registration re-check or
  first-reply freeze trips assertions; removing helper join misses the expected
  join barrier and fails at its five-second deadline; removing timeout unlink
  triggers ASan fatal invalid stack access after the expired request has joined.
  macOS's ASan symbolizer failed for the latter; retained unsymbolized report.
- First graph suite attempt: FAIL because the new route lacked its required
  paraphrase inventory entry (`KeyError`); added that entry and retained the
  failing log. Architecture graph rebuilt and `python3 tests/test_code_graph.py`: PASS
  (directed navigation catalogue only, not runtime proof). Rebuild reports
  19,948 nodes / 84,347 edges, eight known-bug checks; coverage gaps are one
  partially parsed `include/efs/protocol.h`, 81 symbol-less files and 1,983
  unresolved call targets. Paraphrase routing reaches an owner within ten nodes
  for only 4/15 questions (reported, not asserted); use the recorded wording.
  These are not hidden by the PASS verdict.
- NOTRUN: actual efsd handler drain/host destruction race, Linux build, full
  `test-all`, full sanitizer lanes, transport and distributed workload. Those
  gates are not claimed by a test-only change on a Mac. Shutdown ordering is a
  source trace covering handler/TLS drain, external worker phases, internal host
  joins and pump/sender teardown; it is not an exhaustive runtime caller proof.

The new test schedule deliberately checks a publish before registration, a
first-group failure with the second RPC parked, a later coalesced reply arriving
before an older caller resumes, and a timed-out caller gone before issuer
completion. They drive public `read_proof_*` entry points and real group-view
publication. Test-only pthread-boundary probe routines replace neither owner
logic nor private state. Remaining splice tests retain private counter exhaustion,
frozen-error and worker creation/saturation coverage rather than silently losing it.

## Reproduce

From the repository root with a C compiler and pthreads:

```sh
make tests/test_read_proof LDFLAGS='-lpthread -lm'
./tests/test_read_proof
python3 scripts/tests_for.py server/read_proof --run
python3 tests/test_follower_read_redirect.py
python3 tests/test_readindex_coalescer.py
python3 tests/test_readindex_remote_pair.py
python3 tests/test_session_read_proof.py
python3 scripts/check_group_view_privacy.py
python3 scripts/check_group_view_privacy.py --self-test
```

For each sanitizer, use the following command with `SAN=address,undefined` and
then `SAN=thread`. `EVIDENCE` must be an owned directory outside Git; the raw
logs and executables go there. This target needs no RDMA library.

```sh
EVIDENCE=/tmp/efs-read-proof-lifecycle
mkdir -p "$EVIDENCE"
SAN=address,undefined
cc -std=gnu11 -Wall -Wextra -Werror -g -O1 -fsanitize="$SAN" -pthread \
  -Iinclude -Isrc/server -include tests/read_proof_wait_probe.h \
  tests/test_read_proof.c src/server/read_proof.c src/server/group_view.c \
  -o "$EVIDENCE/test-$SAN"
"$EVIDENCE/test-$SAN" > "$EVIDENCE/test-$SAN.log" 2>&1
python3 scripts/evidence/v4/read_proof_lifecycle_mutations.py "$EVIDENCE/mutations"
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

Raw evidence: `/Users/mike/Documents/Codex/artifacts/read-proof-lifecycle-20261112/`,
with `SHA256SUMS`. Built test SHA256:
`47aa47367399c4aadbeeb1043e32e3eff79eeb68318f5d02e73a297b9d915bd9`;
ASan binary `f2b0c90801a2529c2d83a557eb0aa7343f9b1bd9ddf214deb7638e6d295590b2`;
TSan binary `b835c0c42c7996a0d0fb9cab3c493d4c57b35f228c85ddf09299f1dcd32fad2d`.
No retry-until-green: initial successful schedules and the intentional failures
are retained; final rebuilds followed test assertion/summary edits.

Cleanup: no daemons or stores were created. Only owned generated executables and
mutation source copies were removed after hashing; text logs and hashes remain,
with `PRUNED.txt`. The worktree's pre-existing `last_query_stamp` dirt is excluded
from commits. For a reproduction, remove only the owned `EVIDENCE` directory after
retaining its logs and hashes; never use general cluster cleanup.
