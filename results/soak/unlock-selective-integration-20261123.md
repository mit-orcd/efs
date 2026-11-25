# Unlock diagnostic selective integration

Verdict: local diagnostic controls PASS; natural cause OPEN. No product fix.
Stopped run outcome remains INTERRUPTED_BY_USER_BEFORE_24H_WITH_FAILURES.

## Scope and identity

Base devel: `23cdb52a6e5134e94881805c01a9fd1460c5a139`.
Tested implementation: `5fb8b5771086749365c916f1fbd503d792424722`.
Selective reimplementation of refusal controls `d68c26fb005d045dcdaff5f5334de45fb80ae7a8`
and classifier correction `d0e5ed4b2498cb9cc3ef17fa0690a2fad5ee2515`.
The unqualified worker snapshot `019d76e6ab1dfeac494c454252449635de8d5add`
is NOT an ancestor/import. No launch.py, service lifecycle, bundle extraction,
collector, product hooks, generated graph snapshots or prior evidence pages are
included. No external worker import is required by these local tests.

Environment: Darwin arm64, Python 3.15.2, Apple clang 21.0.0
(clang-2100.3.34.2). No cluster, EFS binary, network, transport, direct I/O,
mount or remote quota. The native buffered-file workload uses temporary 16 files
of 256 KiB (4 MiB total), 16 threads x 8 trials. Only flock is injected; explicit
unlock raises Linux errno11. Each error remains in the workload result after a
successful close. Exceptions before a result propagate as failure.

## Reproduction

From the repository root, with Python 3, cc and pthreads available:

```
make test-unlock-diagnostics
```

This runs the four extracted current-source owner controls and six classifier
regressions under both normal and optimized Python. C compilation has a 30s
limit and execution a 5s limit. All native fixtures use TemporaryDirectory and
are removed on completion. No generated payload is retained. These are local
controlled seams, not a natural Linux/FUSE reproduction.

Results: four owner cases PASS per mode (row-cap, expired budget, unknown BUSY,
unknown AGAIN); six Python methods PASS per mode. Controls retain the failed
release and unknown request identity; later drain is an explicit test step,
never a workload retry. Generated C SHA256:
`bf0ce31553a2778d9ab37284397c903788cea36356088a8fde39c3ffb0f676d9`.
Binary SHA256: `3a354799f3733df31e99da50879bec81fd4f43ed8d2d94487db0fbab56cdefdf`.
Test receipts are outside Git in the sibling output directory:
`unlock-tests.txt` and `unlock-tests-committed.txt`.

## Classifier contract and integration gates

Only a successful workload acquire and successful matched phase1 callback,
explicit unlock errno11, and unique phase2 BUSY/AGAIN callback with LOCK_UN can
match. Inode and nonzero OFD owner must agree. Every callback has consistent
begin/end identity; begin precedes end in the input; begin_ns/end_ns must fit
inside the monotonic syscall interval, and acquire completes before unlock.
All observed acquire/unlock callbacks must match exactly once. Loss, overflow,
malformed metadata, duplicate/missing/ambiguous records or exceptions yield false.
Negative cases include unknown containers, booleans used as identity/schema/loss
counters, reversed completion order and callbacks ending outside their syscall.
Classification does not erase any workload error or establish a natural cause.

The prior WIP producer does not supply end_ns: its captures now deliberately
fail closed. Producer timestamp emission and complete capture closure, final
loss counters (including trailing drops), build/nonce binding, collector bounds
and joined-client proof remain NOTRUN integration gates. This library cannot
prove an absent capture tail from an input list. Its flag is only a classification
of supplied records, never sufficient by itself to qualify a full run. Any live
adapter must establish capture completeness before using it and must default
qualification to false on collector/lifecycle exceptions. Same-host monotonic
clock is required. Refusal events support later branch attribution, not cause
proof by themselves.

Full Linux client integration, resource/lease launcher validation, authorized
natural reproduction and baseline/candidate comparison are NOTRUN. No push,
shared merge, remote execution or restart was performed. Integration owns merges;
parent owns allocation and deployment.

## Verification limitations

Initial docs-check FAIL: the three new scripts lacked documentation references.
The receipt `unlock-docs-check.txt` is preserved; the status index now names each
script. Canonical graph rebuild PASS with 89 files yielding no symbols and 3018
unresolved call edges; these remain navigation coverage gaps, not runtime proof.
Generated graph changes are excluded so integration can rebuild at its final head.

Second docs-check FAIL: changing the status index made generated architecture
pages stale (`unlock-docs-check-final.txt`). Regeneration against this candidate
followed by docs-check PASS (`unlock-docs-check-rebuilt.txt`). These generated
pages are also excluded; integration must run `python3 docs/gen-architecture-full.py`,
`make docs-check`, `sh scripts/rebuild-code-graph.sh` and
`python3 tests/test_code_graph.py` at its final head.

Graph regressions PASS: 13 tests in 84.024s (`unlock-graph-tests.txt`).
Paraphrase owner discovery reached 4/24 within ten nodes; reported coverage gap.
External receipts reside at
`/Users/mike/Documents/Codex/2026-11-23/efs-unlock-integration/outputs/`.

Receipt SHA256:

- `unlock-tests-committed.txt`: `283baf3d5bf823568e0abd88070d7dd6d6c1131acd6b2e89ca6ded5938f574ae`.

- `unlock-docs-check.txt`: `c1924aed0226e92a66fd3e0c1acf15de50579818055b87b5a9f771f4b78cc8ff`.

- `unlock-docs-check-final.txt`: `845e287bb3033c13efa2e82b994eb7f7e7e8af8d79448d33db996ed5e3f6c5b7`.

- `unlock-docs-check-rebuilt.txt`: `e78e86c92b1961a5d16a17e8282beb6a5a2e592b95a2a4a57696f4ded66a34b3`.

- `unlock-graph-tests.txt`: `ed3e712306f513a5034276d13c24021aea93b3b7537ceaae496c765bc86281c4`.
