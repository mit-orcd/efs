# Growing-path LOOKUP parent authority candidate

## Verdict and scope

**Local regression PASS; Linux build and loaded normal acceptance NOTRUN.**
This is a candidate for the open deep-directory creation interval, not a proven
15-second timeout fix. The preceding [design and phase evidence](deep-lookup-parent-authority-design-20261120.md)
records the measured 14.246104879-second creation phase. That interval does not
attribute all time to LOOKUP or establish a stuck syscall.

Product/test source: `564292b36121178ded196d6d1bb44a7c90a73731` on isolated
`codex/deep-creation-attribution-20261120`, following design `685c604d4` and
collector-only correction `4e486074b`. Negative-control baseline:
`fc44a70969391b88fbba339bc316bf94fea297f7`. The collector correction remains
separate; the historical 11 discarded invalid datagrams remain unclassified.
No active fixture, VM, binary deployment, campaign or deadline was changed.

## Change and authority boundary

Ordinary FUSE LOOKUP now receives the freshly fenced, transaction-aware parent
mode/uid/gid with its child reply. This removes its separate parent GETATTR on
the successful ordinary callback path. It does not remove MKDIR permission
checks, namespace commits, or retries. Only LOOKUP has the extended exact frame;
the generic inode reply layout is unchanged. This is a fresh-build protocol,
with no mixed-build fallback.

Explicit PRESENT, ABSENT and NONE distinguish parent proof, authoritative
parent absence and pre-parent failure. FUSE checks directory type and search
permission before child status, victim observation or adoption. Child errors
and negative answers retain the parent proof; missing/wrong-parent proof cannot
produce successful or negative child authority. Root, dot/dotdot and virtual
paths preserve their separate policies, including permission before virtual
`.efs` fallback.

Full forwards carry the entire frame. Child-only GETATTR forwards preserve the
local parent tuple. Failed full forwards and bounded client retries retain an
already established same-call parent proof for error precedence, but never
synthesize proof from successful/negative child status. Independent calls start
without evidence. Retry limits, deadlines and routing policy are unchanged.
The existing retry test's 1024-byte packet buffer was too small for the current
CREATE frame; it now derives capacity from that frame and op-id suffix.

## Reproduction and results

Environment: local Darwin arm64, Apple clang 21.0.0 (clang-2100.3.34.2), Python
3.15.2. Production C functions are compiled into deterministic executable
harnesses with simulated RPC/KV boundaries. No cluster/topology, network
transport, mount, direct/buffered I/O fixture or quota participates. There is
no full product binary identity for this local qualification. Each harness
uses temporary directories and removes them on exit; executions are serial,
with existing per-test timeouts and 30-second catalogue ceilings unchanged.

From the source commit, with Python, cc and the baseline Git object available:

```sh
for test in lookup_parent_authority lookup_parent_wire lookup_parent_boundary lookup_errno lookup_replacement lookup_group_plan lookup_path_authority namespace_leader_route metadata_read_route metadata_retry_budget readdir_reply_boundary access_permissions readdir_permission_authority; do
    python3 "tests/test_${test}.py" || exit 1
done
python3 scripts/qualification/lookup-parent-controls.py fc44a70969391b88fbba339bc316bf94fea297f7
python3 tests/test_refit_test_budgets.py
cc -std=gnu11 -D_GNU_SOURCE -Iinclude -Isrc/client -fsyntax-only src/client/inode_rpc.c
cc -std=gnu11 -D_GNU_SOURCE -Iinclude -Isrc/server -fsyntax-only src/server/handler.c
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

- All 13 focused regression scripts PASS; budget-refit check PASS.
- Six executable negative controls PASS by failing their intended assertions:
  unchanged callback's extra parent RPC, permission bypass, premature victim
  observation, wrong-parent acceptance, full-forward proof loss, retry proof loss.
  These are executable assertion failures, not compilation failures.
- Client and handler translation-unit syntax checks PASS. Server LOOKUP,
  forwarding and peer boundary functions compile and execute in the harnesses.
  Full `raft_host.c` syntax check on macOS stops at missing `sys/eventfd.h`;
  a full Linux build was not attempted and remains required.
- Canonical graph rebuilt; all 13 graph tests PASS (63.001 seconds). Known graph
  coverage warnings remain: protocol header parser region at line 386, 85 files
  without extracted symbols, and 2454 unresolved calls. Graph navigation is not
  runtime proof. Generated graph bulk was restored after validation.

The controls verify request count and permission/error/forwarding semantics,
not elapsed performance, real quorum/transaction behavior under load, or a
full Linux product build. Parent review, Linux build/regressions, then a fresh
normal full ordered suite with the original 15-second cases and loaded
background acceptance remain owed. Do not promote this candidate to an accepted
fix from these local results.
