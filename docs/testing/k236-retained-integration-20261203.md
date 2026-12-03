# K236 retained-close integration, December 3

**NOT QUALIFIED. K236 remains open.** The private lifecycle candidate is
`63d42f2951a138b3b12ec0a973a2e7691e1193de`, tree `3fc1c87a852e9eb1ab8a780dca055bbccf41a432`, on
`agent/k236-lifecycle-integration-20261203`. Its parent is combined
`24e9f928b835f00e67db1bfbe2f8905cb6826e4f`, tree
`2008934b00a2b10f20344cea08e082d3e0e408eb`. This branch has not been merged
into devel. Native Linux and sanitizer qualification of this exact candidate
is pending. Earlier isolated successes below do not qualify the combination.

## Scope and identities

The change combines the reviewed retained-close and shared-write error witnesses
from `8e831e3c55ab25367d5ba8535c65e5a17f2412e7` with the complete fixture cleanup
range `e6f5a53ad..f98587f3a22a8cc4d03ec9d04332daa9ef390c74`. The existing
publication-pin guards remain. Two merge conflicts were resolved by adding
reclaim notification after the existing successful pin check, and by preserving
the additive REAP_DONE/callback assertions after the original pin assertions.
The query-retry helper is byte-identical to the tested parent. The experimental
owner-resume protocol and K225 held-history replacements remain excluded.

This fresh-format candidate uses wire **23**, store **14**, and delegation row
version **3**, distinct from the private sources. Older peers/stores fail closed;
there is no compatibility or migration requirement. The inherited supported
Linux qualification uses the private libfuse 3.17.4 library, SHA-256
`715e80ee28ec9edbe6bd4c05f1e97998ed09516e485b3b72b30ccaf7153c8ffa`.

A final description may retain an exact unknown synchronous REPORT instead of
starting an extra voluntary surrender drain. It still returns EIO, preserves
dirty data and publication ownership, and performs the ordinary guarded lease
close. Real recall, later operations and stop retain their normal drainage.
Physical inode deletion adds an exact-generation durable recall witness in the
same batch. Local release requires that witness, zero descriptions, and a live,
exact **REJECTED** ticket; a generic STALE or RETIRED floor is insufficient.

For the narrow shared whole-chunk write history, the first implicit FLUSH may
return the previous EIO once, only after fresh identity, authority, ticket,
unchanged inode revision/content epoch and exact cached-image proofs. It does
not discard data, settle a ticket, release rights or report success. Later dup
closes, explicit fsync and other operations retain ordinary behavior. FUSE does
not expose the kernel dup-reference count; this is one use per description,
not a claim to identify its last kernel descriptor.

## Reproduction and required gates

On a freshly built candidate, with the repository's ordinary node9901 test
environment and the same system Python/private libfuse prerequisites:

```sh
make test-bins
make k122-retained-check
make k122-retained-cleanup-check
python3 tests/test_put_ticket_owner.py
python3 tests/test_client_memory.py
python3 tests/test_write_budget.py
python3 tests/test_k170_open_flush.py
python3 tests/test_flock_description_release.py
python3 tests/test_write_privileges.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

`k122-retained-check` includes real KV session/ticket tests, W155, K171, both
unlink orders and live/dead delayed REPORT histories. Each mounted case starts
a fresh three-member TCP cluster, with ordinary 128 KiB chunks and its original
fault/deadline checks. The cleanup target preserves a deliberate primary failure
and verifies actual local free after retention while the mount remains live.
Fixtures perform ordinary shutdown; verify all task-owned script argv/cwd,
executables, process groups and FUSE mounts have retired before the next stage.
Never touch protected `/data1/efs` services.

Also required: the protected one-copy shared T1 history and its historical
stamp-omission control; unchanged K102/K176/K90/K204; all 3/6-member TCP/RDMA
matrices and recovery/cancellation cases; full native/ASan/UBSan/TSan;
matched performance; clean D48. Preserve every command and original numerical
limit, including the audited floors of 1041/124/109 plus subsequent additions.
The original silent two-copy 74.605/70-second overrun remains recorded; dup and
explicit-sync supplemental durations are not substituted as passing 70-second
acceptance results. No test limit was raised.

## Evidence and remaining questions

The eight local extracted fixtures passed on macOS after the K171 adapter stopped
extracting an unrelated unused OPEN-unlink helper. Its original clang compile
failure is retained. The attempted native session/ticket build failed before
execution because macOS lacks glibc `fopencookie`; Linux execution remains owed.
Local logs and the exact command/outcome manifest are outside Git under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/k236-integration-20261202/lifecycle-local`.

Isolated worker evidence is retained under
`~/efs-artifacts/k236-delegation-20261202/node9901`, with matching workspace
archives in `/Users/mike/Documents/Codex/2026-12-02/efs-k236-delegation-20261202/outputs`:

| Archive | Exact scope | SHA-256 |
| --- | --- | --- |
| checks123 | Earlier ee5 one-copy positive 44.858/70; stamp mutant fails OLD bytes; original missing fullwait prerequisite retained | `deafd00015b5776b9a05af20258f7cbad8ed2a3584a6c0cc1e847e0f18917753` |
| checks124 | 8cf one-copy 44.310/70 and intended stamp kill; supplemental sequential/concurrent dup and explicit-sync behavior, original setup failures retained | `9abab0e1849190f630840362bbb7411b7ac78b8fa04bfb366b5e68f9840f96df` |
| checks126 | 1d935 real cache/ticket/witness positives and three intended omission failures; corrected K102; f985 free after log offset and deliberate cleanup; original W155 Python count failure retained | `2ff7e6ff3323f81e3589843c6bf4d3de84324ab5c957a370284b64aba231be86` |
| checks128 | 8e831 corrected W155 count adapter PASS 0.595 s; original counts and separate close/shared counts all retained | `b248cea581b94970ef04cfbf71f12bc5d6d34f2a534d15abad50904ef60ffb12` |

**Open safety obligations:** whether a still-referenced delta ticket can become
locally DONE and then settle before exact rejected cleanup; and bounded
reclamation of durable home/mirror delegation rows. Existing whole/span probes
both had DONE=0, so they cannot establish the first exclusion. The durable
zero-grant rows still retain anti-replay revisions and must not be deleted
without a proven replacement. Performance gates remain red on earlier K236
sources while canonical d926 passes its matched control. D48 still lacks an
owner-managed quiet window. K225 held-history replacements await the separate
human coverage decision. These are not waived by focused successes.
