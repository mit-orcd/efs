# F4 immutable-ticket oracle correction — 2026-11-13

**Full F4 gate: PASS**, one invocation, both one-root and two-root configurations. This qualifies the named private TCP/O_DIRECT gate on the source below, not K016/RDMA/distinct-host/release acceptance. The stale baseline remains a retained FAIL.

- Branch: `test/f4-ticket-oracle-20261113`, isolated checkout `/Users/mike/Documents/Codex/2026-11-13/efs-verify-linux/f4-checkout`. The completed audit branch was not altered.
- Exact devel base at cut: `8b619076a3915529a91e7e89ab91a55fadd51440`. Tested source/build commit: `fef627fa037b2bca017605dc54d0f1b34d586911`. Runtime `src/` and `include/` bytes are unchanged from the base; only tests, their build dependency and evidence tooling changed. Final evidence/graph commit adds no test/runtime semantic change.
- Purpose: repair the F4 fragment-integrity oracle for K016/W75 and K013 ticket authority. The old `tampered[-1]` changes `order` at wire bytes 216–223. `include/efs/put_ticket.h` explicitly excludes order from identity; the production getter compares the immutable body. An accepted order-only change is not corruption acceptance.
- Correction: [test-only helper](../../../tests/live/ticket_probe_mutation.h) decodes with the production codec, flips the named `body_digest[0]`, and re-encodes with `EFS_PUT_TICKET_WIRE_LEN`. This is a well-formed same-key ticket whose immutable body differs. The [live probe](../../../tests/live/client_put_ticket.c) exposes this offline transformation; it changes no production RPC implementation.
- Regression: [test_put_ticket.c](../../../tests/test_put_ticket.c) uses the same helper, compares the complete production encoding against a semantic struct copy, checks decode succeeds and authority returns PROTO, and proves order-only changes remain ADMITTED. It also checks truncated/excess lengths leave output unchanged. It selects no serialized tail/absolute byte offset, so wire growth cannot silently retarget the negative probe.
- [Full gate](../../../tests/live/fragment_integrity.py) retains every prior root/quota/retry/restart/corruption check, replaces the invalid tamper with the immutable mutation, and adds order-only acceptance as a positive control using the existing BUSY-only PUT retry budget. Socket/formation/stop and durability assertions are unchanged.
- Failure retention: the fixture context copies closed daemon logs and a hash manifest before deleting bulk. Failures retain logs even without an explicit evidence parent; if retention fails, the original fixture is kept. [Retention regression](../../../tests/test_fragment_integrity_retention.py) proves the original exception propagates, exact log bytes survive, and payload bulk is deleted.

## Exact executions and results

Commands ran from `/tmp/efs-f4-oracle-20261113/src` on intel2. Each case was invoked once; the controller refuses an existing case result/log. No repeat-until-green or duplicate full gate occurred.

| Case | Exact command | Result | Time | Log SHA-256 |
|---|---|---|---|---|
| baseline | `python3 /tmp/efs-f4-oracle-20261113/baseline-retain.py` | FAIL (expected stale oracle; rc=1) | 4.937 s | `029d0a2dfc157168f466e09da1657bdf3b154598656bb43723d3d7623cdf8f02` |
| regression | `./tests/test_put_ticket` | PASS (rc=0) | 0.678 s | `f761ea9d37d02d49c0ec0729f5780cbcf60a4dd16301f2acaa5e35e858dc87b7` |
| full | `python3 tests/live/fragment_integrity.py` | PASS (rc=0) | 13.369 s | `d62eb76aa85882f11a89cb7680ec4a3fa57a572defd6ad6a3eb13c0b893a071b` |

The baseline body is exactly `git show 8b619076a3915529a91e7e89ab91a55fadd51440:tests/live/fragment_integrity.py`, SHA-256 `3bac256d6dc342815822fd5aeb2b4eedc7e23d866cac8d457cc56f7859adf798`. It fails at the unchanged `tampered ticket accepted` assertion in the first configuration; its three daemon logs were copied before TemporaryDirectory cleanup. [baseline-retain.py](../../../scripts/evidence/f4-oracle/baseline-retain.py) changes retention only, not the baseline body/assertion. The baseline uses the same newly built product binaries and the unchanged create/admit modes of the test helper.

The full result is from `python3 tests/live/fragment_integrity.py`: both configurations completed, each with hintless retries/lost-reply accounting, unticketed and wrong-length/byte refusal, running quota shrink/refusal, unsupported QUERY_STATS, immutable digest refusal, mutable order acceptance, byte-exact retained object checks, and restart/accounting replay. All four corruption probes per configuration—payload flip, missing record, truncated record and record flip—returned INTEGRITY. Six full-run daemon logs and two fixture manifests are retained. Nothing after the former failure point was skipped.

`./tests/test_put_ticket` also runs its existing admission/settlement/restart/W88 cases. `python3 tests/test_fragment_integrity_retention.py` separately PASSed locally on macOS; it is a file-retention regression, not Linux runtime qualification.

## Build, environment and reproduction

- Host: intel2, Rocky Linux 10.2, kernel `6.12.0-211.67.1.el10_2.x86_64`, gcc 14.3.1, libibverbs 1.15.61.0. Normal build (no EFS_FAULTS or sanitizer override), `-O3 -g -march=native -mtune=native`, TCP loopback, O_DIRECT only; FUSE is not used by this RPC gate.
- Topology: fresh three-member cluster per configuration, discovery port 0; `ticket_put.Cluster` holds three unused consecutive loopback ports selected by bind. One then two storage roots per member, all on this host; 16 MiB/member initial quota, 8 MiB running-shrink check, one admitted 64 KiB fragment body plus record. These are not independent host/disk failure domains.
- All-user workload/storage/port preflights were retained before build/cases. Foreign GG workloads were present and were neither signalled nor changed. Functional shared-host evidence is not quiet-host performance acceptance. The exclusive cooperative mkdir gate was owned as `task=F4-oracle-fix` before workload; final checked cleanup removed only its owned tree and released only its gate.
- Build: `timeout 900 nice -n 10 make -j2 efsd efs-mgmt tests/test_put_ticket` after exporting EFS_GIT_ID/EFS_GIT_DESCRIBE=`fef627fa037b2bca017605dc54d0f1b34d586911` and EFS_GIT_BRANCH=`test/f4-ticket-oracle-20261113`. Source archive SHA-256: `947ff92b9bdeeec79d8d27a2634568cda63a5002dd021078ef9a01884a1beb1b`. The daemon version embeds this exact commit, branch and build time `2026-11-13T18:53:32Z`.
- Runner: [scripts/evidence/f4-oracle/run.py](../../../scripts/evidence/f4-oracle/run.py). Recreate a fresh owned `/tmp/efs-f4-oracle-20261113`, acquire/record the cooperative lock without stealing it, export `git archive fef627fa037b2bca017605dc54d0f1b34d586911` into `src/`, and build as above. Copy the two committed evidence scripts to the owned root and export the baseline with the exact git-show command above.
- Invoke once per case: `python3 /tmp/efs-f4-oracle-20261113/run.py --root /tmp/efs-f4-oracle-20261113 --source fef627fa037b2bca017605dc54d0f1b34d586911 --case baseline`, then `--case regression`, then `--case full`. Stop if ownership/resource preflight or cleanup fails. The controller uses external TMPDIR and EFS_INTEGRITY_EVIDENCE_DIR, clears inherited EFS overrides, and keeps original internal test bounds. Outer safety deadlines: baseline/unit 120 s, full gate 3600 s.

| Binary | SHA-256 |
|---|---|
| `efsd` | `3e4274d888a70eb5ba6ac5e54de847937e70c2baa3050ec17cb5fc7bf3bacea9` |
| `efs-mgmt` | `5b085e839bb07d599fea527cfba999a2e2b763bd6114acce799115a5fee8b857` |
| `libefs.a` | `095d96ee26461509a24d365f353231259c4be35ba42ee5f595058f3739d28a85` |
| `tests/test_put_ticket` | `872eebf1564a07ccc03d2c039285d0dc5e9abbdc0736decccba922987f96a8c2` |

## Evidence, cleanup and limits

- Durable raw evidence: `/Users/mike/Documents/Codex/2026-11-13/efs-verify-linux/evidence-f4/`, outside Git. Remote `/tmp/efs-f4-oracle-20261113/raw` was staging only and was removed after verified transfer. Only concise summaries and reproduction code are committed.
- All 32 transferred files and the three per-case log hashes were verified. Archive verification checked 3,428 source files with zero mismatch. `cleanup.json` records zero owned processes/mounts, removal of the owned source/build/runtime/archive tree, and release of the gate. `PRUNED.txt` records bulk deletion; no bulk is kept for an open investigation.
- Prior audit evidence is unchanged: all 685 files covered by its original manifest verified before and after this task. Historical audit commit `b356019542464ef85bcfc312dee14d5c33def191` and raw `/Users/mike/Documents/Codex/2026-11-13/efs-verify-linux/evidence/` retain both original F4 failures. This page supersedes that oracle dependency, not its historical result or broader row limits.
- Canonical graph rebuilt with `sh scripts/rebuild-code-graph.sh`; eight navigation checks and 13 `tests/test_code_graph.py` tests PASS. Architecture checks PASS (6); document links checked at handoff. Graph has 20,300 nodes/85,871 edges; recorded gaps include protocol.h parsing, 81 files with no modeled symbols and 2,113 omitted unresolved calls. Graph links are navigation, not runtime proof.
- No production semantics, forbidden runtime file, K row or docs/status/README.md was edited. No merge or push. RDMA, distinct-host/hardware, frozen-candidate and whole-row/release acceptance remain outside this private F4 qualification.


## Tech-lead review correction: retention regression registration

Review of the two-commit handoff found a merge blocker: the new retention regression was absent from `make test-all`. The original failing `python3 tests/test_make_test_recipe.py` log is preserved unchanged at `/Users/mike/Documents/Codex/artifacts/f4-handoff-review-20261113/test-recipe-failure.log` and copied into the durable evidence directory `evidence-f4/review-correction/original-test-recipe-failure.log`. This failure was not waived.

The follow-up registers `python3 tests/test_fragment_integrity_retention.py` in the fast `make test` lane and adds its harness catalogue row with the standard 5 s, one-slot placeholder. It uses no daemon, hardware or cluster: local macOS execution took 0.157 s, supporting the fast lane. No test implementation or production behavior changed. Reproduce from this follow-up with `python3 tests/test_fragment_integrity_retention.py`, `python3 tests/test_make_test_recipe.py`, `python3 tests/test_refit_test_budgets.py`, `python3 docs/check-architecture.py`, `python3 scripts/check_doc_links.py`, `sh scripts/rebuild-code-graph.sh`, and `python3 tests/test_code_graph.py`.

Retention, recipe/catalogue/budget, budget-refit, architecture and document-link checks PASS. The recipe check reports a modeled gate of 1,263 s against its unchanged 1,750 s bound at eight jobs. Canonical graph rebuild and graph tests are retained with the correction evidence. Commands, exit statuses, timings and raw logs are outside Git at `/Users/mike/Documents/Codex/2026-11-13/efs-verify-linux/evidence-f4/review-correction/`.

The full live F4 gate was not rerun for registration: its PASS remains qualified exactly to `fef627fa037b2bca017605dc54d0f1b34d586911`, with the earlier binary hashes and cleanup unchanged. This local registration validation does not qualify a later integrated candidate or close the remaining acceptance gates above. No merge, push, foreign workload or reserved status-file change occurred.
