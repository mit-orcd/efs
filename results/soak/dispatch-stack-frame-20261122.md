# SETTLE dispatch frame gate repair — 2026-11-22

**PASS (targeted); full-suite and distributed qualification NOTRUN.** This
repairs the `tests/test_txn_stack_frames.py` release-gate failure recorded in
[cgroup integration](cgroup-integration-20261122.md). It is not evidence of a
stack overflow and does not close the original four distributed timeouts.

Source: isolated baseline `5e6b7f0b13a3bc40de960fcab657f2f7cf74c3df`;
fix `80afdd65f1a93ceefe56d5c59e4a715082e31a10`. No shared branch merge,
push or deployment. The active Mac soak was untouched.

## Diagnosis and change

GCC 11.5.0 (Red Hat 11.5.0-14), Linux x86_64 on fcstor013 (EPYC 7402P),
normal Makefile flags: `-O3 -g -fno-omit-frame-pointer -march=native
-mtune=native -std=c99`, normal warnings, includes and version definitions.
No fault, Memcheck or diagnostic product features enabled. Compile-only frame
checks plus native tests: no cluster, network transport, mount or payload
workload; ticket tests use their own temporary KV fixtures.

| Experiment | Dispatcher bytes | SETTLE helper bytes | Verdict |
| --- | ---: | ---: | --- |
| Exact baseline, normal flags | 8536 | — | FAIL >8192 |
| Baseline, diagnostic `-fno-inline` | 7536 | — | Attribution only |
| SETTLE extracted, compiler chooses inlining | 2424 | 7488 | Within limits |
| Committed explicit `noinline` helper | 2424 | 7488 | PASS |

Each native ticket is 232 bytes (7424 bytes for 32 tickets). Assembly inspection
shows the dispatcher restoring its frame and tail-jumping to the helper; these
frames are not retained together on that path in this build.

The bounded 32-ticket array and compiler inlining contribute to the original
frame. The fix moves the existing SETTLE arm verbatim into
`apply_put_ticket_settle_cmd`; `noinline` keeps the scratch allocation out of
the general dispatcher even if future compiler heuristics change. There is
no heap allocation, encoding change, ticket-count reduction, deadline or
ReadIndex change. Full-batch decode and group validation still precede all
settlement; IO/NOMEM propagate, and the first other rejection stops the batch
with the same successful apply verdict as before. Every existing frame limit,
including the default **8192 bytes**, is byte-identical to the baseline.

## Validation and reproduction

Use GCC 11.5.0 on the stated host for comparable frame sizes; architecture and
compiler affect allocation. In a private checkout at the baseline, run
`python3 tests/test_txn_stack_frames.py`: expected exit1 naming
`host_apply_dispatch: 8536`. Apply the fix, then run:

```sh
python3 tests/test_txn_stack_frames.py
python3 tests/test_txn_stack_frames.py --print
python3 tests/test_put_ticket_settle_apply.py
make -j2 libefs.a tests/test_put_ticket
./tests/test_put_ticket
python3 tests/test_put_ticket_batch.py
python3 tests/test_put_ticket_rpc.py
python3 tests/test_apply_unsupported.py
python3 tests/test_submit_unknown_tag.py
python3 tests/test_session_combined_group.py
```

All PASS. Baseline gate 16.085s, final fixed gate 16.082s, final fixed print 16.082s;
real-ticket build 19.887s; each native regression <1.2s. The unchanged gate
checks six production sources and refuses its on-stack accumulator and
full-sized cohort mutants. The new compiled production-helper oracle covers
1–32 tickets, every stopping position, decoder/group refusal, and fatal versus
logical settlement errors; controlled stubs isolate orchestration, while the
existing real ticket test covers wire and KV behavior. It is wired into
`make test` and the budget catalogue. Local macOS arm64 helper and recipe
checks PASS. `make docs-check` PASS after refreshing generated architecture
pages and the helper concern-map entry. Canonical graph rebuild and 13 tests PASS (92.586s); graph parse
warnings and 2772 unresolved calls remain navigation coverage limitations.

For exact dispatcher numbers below the print mode's 4096-byte display floor,
load the definitions in the frame test up to its final `with
 tempfile.TemporaryDirectory` block, then call its `frames()` function on
`src/server/raft_host.c` and read `host_apply_dispatch` and
`apply_put_ticket_settle_cmd`. This uses its same compiler/flags and .su
parser. The baseline inlining control adds `-fno-inline` to those flags;
the plain extraction control removes only `__attribute__((noinline))` from
the fixed helper. Neither diagnostic control is an acceptance configuration.

## Isolation and limits

Owned remote scratch: `/tmp/efs-dispatch-frame-20261122`; reservation recorded
in the existing four-timeouts handoff. Separate user systemd units named
`efs-dispatch-frame-{diagnose,gates,codegen,final}-20261122`, with control-group
cleanup. Diagnosis: 600s/2GiB/200% CPU/64 tasks; gates: 900s/2GiB/200% CPU/128
tasks (also the final rerun); code generation: 180s/1GiB/100% CPU/32 tasks. Test commands have outer
240s bounds, build 360s, targeted tests 60s, helper execution 10s. These are
fixture controls, not changed product deadlines. No existing lease, service,
store or mount was altered. The full Linux suite remains the integration
owner's gate; no independent standalone devel-parent run is claimed.

Build identity for the native ticket binary uses `EFS_GIT_ID=80afdd65f1a9`,
`EFS_GIT_DESCRIBE=80afdd65f1a9`, branch `codex/dispatch-frame-20261122`,
`EFS_BUILD_TIME=2026-11-22T17:10:00Z`. These metadata definitions were also
used for the final frame compiles; the initial before/after used prototype identity
`48ad557979aa` with identical behavior and attribute on the signature line.
The final layout puts the attribute on its own line for the concern-map checker
and adds the helper to that map. Source bytes, not these strings,
distinguish the baseline and fix. No efsd binary was deployed.


Final changed-source and gate/test hashes were checked against the local commit. Native
build SHA256 identities:

```
src/server/raft_host.c  4ab4af3c54b8974dd7948f02a54048df57856f18d7ee1a2ea7f1939d3ccbb132
tests/test_txn_stack_frames.py  86201e5886bf99f9715daaeef71a6e1ff6b48abe29967afdf0574010db7835cd
tests/test_put_ticket  3afdb4c6ff24ae7d769ba4285c7e5bab40f8b562f3ec7e9fc335c16280f02c66
libefs.a  a68eee8012f22f1199466732df71b9893c241af9dd53c3b07d805789bbfc3055
```

Cleanup **CLOSED_PRUNED**: all four owned units inactive/MainPID0, no owned
working-directory processes or mounts. Removed only this closed fixture's
source/build tree, archive and per-test scratch. No runtime stores or generated
payloads were created. Retained text evidence and controllers:
`fcstor013:/home/erbmi1/efs-artifacts/dispatch-frame-20261122/`, including
`closure.json` and `PRUNED.txt`. Key retained SHA256:

```
baseline-frame-gate.log  48575e8c53748a517c132a1e0a8f902e16906e5809de37ebb93c446502da6d63
final-fixed-frame-gate.log  f85be00caacc03454e7859c1544273b009d57a3d6bf093fabaef819a25c4d148
final-gates.json  4a00ddbd81f229bd7feb98a9578a6f94c49508b19c2c371948fe6f62288b378c
final-codegen.log  e8af8243f7b6be872aec308299e60976ba09f68de4d87601bd0c73dedca15657
```

Only this summary, implementation/test changes and the repository's canonical
navigation/document outputs are committed; no raw run logs, object files,
compiler dumps or native fixtures are committed.
