# Landing order after 1.0.1: a rehearsal (Dec 24, 2026)

Read and merge only: nothing was compiled or run, and no branch was changed. Devel `c2c994fb58` (protocol 27,
ASan 182, TSan 175). Run it again after the cut; several heads are still moving.

```sh
python3 scripts/evidence/landing-order/rehearse.py scripts/evidence/landing-order/heads-20261224.txt c2c994fb58 /tmp/landing
```

Merges run in a throwaway worktree. A step with a conflict is redone with `-X theirs`, so later steps are
approximate, most of all counts and protocol numbers. The pair tests (every head against every other) do not
depend on order. The script prints every table and count on this page; function names come from a line
heuristic.

## Before the first merge

1. **Protocol numbers.** D173 has 29, C1b 28, K506 30. Landed as one joined head (group 2 below), D173 and C1b
   declare 29, C1b's `GET_CHUNK` change is part of 29, and K506 keeps 30. Only if they land apart, in Mike's order,
   would C1b need a new number above 29 (and K506 one above that). **K507 cannot land before K506:** it grows the
   wire struct `efs_raft_group_status` and still declares 27; its 30 comes from K506.
2. **K517 carries K510 and K478.** `fix-k510` is wholly inside `fix-k517-2`, so they land together and K509 cannot
   sit between them. K401's head contains K265; K537's contains K535.
3. **No head holds K506, K469 and K507 together**: each lacks a commit of another. Merge all three as one group.
   *(Dec 24, wave 1951:* group 3 is held: K506's mounted case is red ([K506](../k/K506.md)), K507 alone is not yet tried with it, K469 waits behind both.)*
4. **K489 is a stand-in.** It moved to 1.2 (D202) and its row does not have a head to land; `k489-on-join`
   `296f0a4e1d` (which contains `k489-queue-expiry`) is merged here to show what it touches. **K521 has no branch.**
   K520 is on devel already.

## Heads

| Item | Branch | Head | Item | Branch | Head |
|---|---|---|---|---|---|
| K515 | `k515-resend-pause` | `b436a657c7` | K515hook | `k515-mute-hook` | `d11590db20` |
| D173 | `vigilant-margulis-0c2dd7` | `d24bee9aaf` | C1b | `c1b-on-f25fe1cf6` | `c2bb6598e7` |
| K506 | `fix-k506` | `8ac69a9370` | K469 | `k469-image-sum` | `bf179f2fcc` |
| K507 | `fix-k507` | `f0a5278aa3` | K506cell | `k506-resend-cell` | `7449d40b31` |
| K265 | `fix-k265-rebased` | `6368906d81` | K505 | `fix-k505` | `ef851d1848` |
| K401 | `k401-on-k265` | `3f5318aa8f` | K378b | `fix-k378-b` | `52e611b1ff` |
| K517+K510 | `fix-k517-2` | `28c9d46d50` | K509 | `k509-form-c` | `7eb0e9e85c` |
| K480 | `k480-conn-limit` | `9419870201` | K480units | `test/k480-red-units-20261223` | `f4eaa2d93f` |
| K535+K537 | `k537-stop-path` | `79288a9a54` (moved: `3acd8ac42f`) | K536 | `k536-call-end` | `6c9d95c584` (moved: `d35f1ab5e8`) |
| port-log | `cut-read-log-race` | `51c67e0e1d` | port-fuse | `cut-libfuse-bounded` | `432fb93f00` |
| port-rdma | `cut-r2-rdma-cells` | `9ccc121ff8` | K209 | `append-4a` | `f273a3accf` |
| K454 | `fix-k454` | `84b459f06a` | K461 | `fix-k461` | `635678b456` |
| K481 | `k106-quota-16g` | `b92d7f241c` | K388cell | `k388-append-cell` | `e4547ec191` |
| K388 | `k388-design-20261217` | `a1a72555e3` | K412 | `k412-fix` | `2cc5a335d0` |
| K465red | `k465-fallocate-held-red` | `63ec630147` | K469red | `k469-red-devel` | `6cfdd1ef47` |
| K501wait | `k501-upload-wait` | `3e7fc2eda4` | K527 | `k527-pair` | `3f0abb2c8c` (moved: `81bb732e30`) |
| K529red | `k529-red` | `4d2ddf9511` | K534 | `k534-telemetry` | `99388d074c` |
| K534/517unit | `unit-k534-k517` | `a09936e248` | K506store | `store-durability-asan` | `eaea51f601` |

Branches without a prefix are `claude/*`. A session was still working on C1b, K480, K536, K537 and K527: their
heads are those of 00:40 (K489 is in the pinned list too).

## Merging in Mike's order

"num" is a conflict where the two sides differ only in numbers or comment text (protocol literals in tests and scripts,
generated counts in settings and diagnostics). "Lists" is `sanitizer_check.sh`, `sanitizer_run.py`, `budgets.tsv`.

| Step | Real code | Tests, lists, Makefile | num / docs |
|---|---|---|---|
| K515 | none | none | none |
| K515 hook | none | none | 2 |
| D173 | none | none | 2 |
| C1b | `efsd.c` (shutdown table) | `test_shutdown_bounded.py` | the version number in `protocol.h` and the literals |
| K506 | `common.h` (two new error codes, -37 and -38: keep both), `protocol.h`, `efs_mgmt.c`, `raft_host.c` | none | the version literals |
| K469, K507 | none | none | none |
| K506 resend cell | none | Makefile, `budgets.tsv`, `test_k506_resend_cell.py` | 2 |
| K265 | none | none | none |
| K505 | `store.c` `read_fragment_verified` (with C1b) | none | 1 |
| K401 | none | `sanitizer_check.sh` | none |
| K378 b | none | `test_k378_rebuild_return.py` | 1 |
| K517+K510 | none | `budgets.tsv` | 1 |
| K509 | none | `test_put_phase.py`, `test_put_retry_budget.py` | 1 |
| K480 | `efsd.c`, `efs_mgmt.c` (with D173, K506) | none | 1 |
| K480 units | none | four `test_k480_*.py`, which `k480-conn-limit` also adds: compare, then drop one | none |
| K535+K537 | none | none | none |
| K536 | `write.c` `put_fragments_parallel_once`, `_run` (with K509) | none | 1 |
| K489 (stand-in) | `write.c` (with K509, K536) | `test_put_reply_deadline.py`, `test_put_retry_budget.py` | none |
| three ports | none | none | none |

Sanitizer lists after the named items: **ASan 188, TSan 181** (C1b +1/+1, K401 +1/+1, K378 b +2/+2, K517 +2/+2).
That is devel plus the entries each branch adds; the rehearsal's own list ends lower because `-X theirs` drops
lines. K473 would add its own if it lands first. Set `EXPECTED` from the list length after each landing: two branches
that both write 183 merge clean and are wrong. On the rehearsal's final tree of the named items
`gen_settings --check`, the recipe test and the env inventory fail; whether only `-X theirs` causes that was not
separated. Run all three on every real landing.

## Clean merges that change the same function or structure

These give no conflict in that file, so read them by hand when the group is joined.

| Pair | Where | What to look at |
|---|---|---|
| C1b, K536 | `read.c` `get_fragment_run` | C1b changes the request and the refusal; K536 marks a reply as progress. Does a refused copy count as progress? |
| C1b, K378 b | `raft_host.c` `dg_one` | two new early returns in the rebuild: damaged source (C1b), full member (K378 b) |
| D173, C1b, K506, K480 | `handler.c` `server_handle_conn`; `efs_mgmt.c` `cmd_status` | separate message cases by the hunks read (D173, C1b, K506); K480 not read |
| K515, K506 | `raft.c` `efs_raft_recv`, `struct efs_raft` | a stopped raft returns before K515's reset; both add fields |
| K506, K517 | `inode_rpc.c` `rpc_send_recv_shard_once` | K506 adds a fault hook, K517 removes the busy mark; independent lines |
| K515 hook, D173, K506 | `raft_host.c` `host_pump` | separate places by the hunks read |
| K515, K461 | `raft.c` (also a text conflict in `send_snap` and near) | K515 holds back data by image offset; K461 gives each peer its own image. Check the key still names one image |
| K506, K461 | `raft.c` `efs_raft_tick` | a stopped raft returns first; independent |
| K209, K454 | `meta_apply.h`, `rows.c` (file scope) | not read |

## Proposed groups, one gate each

Every gate starts with `make -i test` against devel, both sanitizer lists on x86, and docs-check, on the joined
head with a freshly formatted cluster. Only the extra part differs.

| # | Group | Must be joined because | Extra in this gate |
|---|---|---|---|
| 1 | K515 + its hook | the hook is how K515 is measured | silent-follower traffic (`d173-mute/rate.py`) |
| 2 | D173 + C1b | one number decision, one pass over the version literals in about 25 files; shared `efsd.c`, `handler.c`, `cmd_status` | POSIX suites, C1b damaged-copy cells and RDMA run, D173 metadata-only cells |
| 3 | K506, K469, K507, resend cell | one protocol number and status layout | damaged-store and lost-reply cells. K469 is a design and a red unit, no fix: keep the unit out of the recipe |
| 4 | K265, K505, K401 | all client and drive speed, one held physical host | speed cells of each, every byte checked |
| 5 | K378 b | shares `dg_one` with group 2 | full-member rebuild cells |
| 6 | K517+K510+K478, K509 | the errno of a failed call, the slow member | errno cells on a mount, slow and stopped member cells |
| 7 | K480, K535+K537 | both start-up and mount control; independent of each other | connection limit over TCP and RDMA; race cell x20, `test-stop-control` |
| 8 | K536 | rewrites the same PUT loop as K509: rebase on group 6 | the one-clock cells; K489's frozen member |
| 9 | the three ports | nothing; small | TSan entries of `read.c`, libfuse build on Linux, one-host RDMA cell |

Code conflicts between groups (pair tests, settings counts and READMEs left out):

| Groups | Files | So |
|---|---|---|
| 2 and 3 | `common.h`, `protocol.h`, `efs_mgmt.c` (`cmd_raft_status`), `raft_host.c` (status and snapshot import), with D173 | 3 after 2 |
| 2 and 4 | `store.c` `read_fragment_verified` (C1b, K505) | 4 after 2 |
| 2 and 7 | `efsd.c` (D173, K480) | 7 after 2 |
| 3 and 7 | `efs_mgmt.c` (K506, K480) | 7 after 3 |
| 6 and 8 | `write.c` PUT loop (K509 with K536, and K489) | 8 rebased on 6 |

Also 8 after 2 (`get_fragment_run`, clean merge, above). No conflict among groups 1, 4, 7 and 9.

These conflict with devel by themselves, whatever the order: K515 hook and K506 resend cell (settings counts),
K509 (two tests), K461 (`raft.c`), K388, K501 upload-wait; several others only in `sanitizer_run.py`.

**`read.c` entries for the read-log port:** 12 ASan and 13 TSan entries slice the two functions (`put_window_callers_*`,
`k274_lazy_load`, `k274_skip_flush_read`, `k171_unit_gate`; TSan also `k485_row_floor`). Entries that link or mount
`read.c` are about 20 (ASan) and 28 (TSan) more; that count is a text match on the test sources, not a build graph.

## The rest of the "after the cut" rows

| Branches | Where they stand |
|---|---|
| K461 | conflicts `raft.c` with devel and K515; its own group after 1, with the snapshot cells |
| K209 (`append-4a`), K454 | 1.2; share `meta_apply.h` and `rows.c`, gate together |
| K412 | conflicts with K517 in `efs_fuse_truncate_ino`: rebase after group 6 |
| K501 upload-wait | conflicts in `write.c` and four tests: a 1.2 starting point, not a merge |
| K388 design, K388 cell | 1,000 commits and protocol 26 behind; `protocol.h`, `ll_run.c`, `main.c`, ~25 tests: port, do not merge |
| K481, K465, K469-red, K529, K527 pair | red units or cells: each waits for its fix (K465 with group 6; K469-red is the unit already in `k469-image-sum`) |
| K534, K534/K517 unit | tests only; after group 6, drop the unit's copy of `test_k517_reply_errno.py` |
| `store-durability-asan` | on devel in another form (its row in [the branch table](unmerged-branches-20261224.md) is corrected) |
