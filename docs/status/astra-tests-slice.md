
## Cherry-pick result (onto devel f46e5689a)

Landed 3, conflicted and skipped 23, dropped 0 other. A conflicting cherry-pick was aborted and the commit skipped; no conflict was resolved by hand, so no reason beyond "conflict against devel" is recorded per commit.

| # | commit | result | slice commit / reason |
|---|---|---|---|
| 1 | `8c16c6a31` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 2 | `eab6ede5e` | LANDED | `74201f74f` |
| 3 | `c1dbdf16c` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 4 | `1a56939e2` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 5 | `e409b5f23` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 6 | `cfe122d5e` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 7 | `4cbfa2a99` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 8 | `cc9d2bd69` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 9 | `197fc4a42` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 10 | `cb901232d` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 11 | `6238beb0e` | LANDED | `5d739784b` |
| 12 | `3805562d9` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 13 | `3801eefa9` | LANDED | `7065c2537` |
| 14 | `c365b17a2` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 15 | `1d9b2eec0` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 16 | `1df014dfa` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 17 | `9250309ec` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 18 | `2cfd1201d` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 19 | `c21ac54eb` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 20 | `a4ad88c50` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 21 | `94358ab31` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 22 | `947713fd3` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 23 | `b36a1831d` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 24 | `1e701de89` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 25 | `33a2107f0` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |
| 26 | `633f3c5ab` | CONFLICT, skipped | cherry-pick conflict against devel: astra test base differs from devel; not applied |

## Keep / drop

- Kept: the 3 landed commits (`74201f74f`, `5d739784b`, `7065c2537`). They touch `tests/test_peer_pool_deadline.py`, `tests/test_qualify_driver.py`, `tests/test_put_reply_deadline.py`, all wired in the Makefile and `tests/budgets.tsv`. Each passes on the slice head (no `(ignored)` line for them).
- Dropped: the 23 conflicted commits (not applied; reason above).
- NOT_WIRED: none. No kept test is red, so no open-row registration is needed.

## Gate (amd, tracker hold `astra-tests-slice-gate`, released after the run)

Fresh trees from `git archive`, pushed with ecopy, `make libfuse LIBFUSE_VERSION=3.18.3`, `make`, then `make -i test`, run one after the other (head first):

- Head tree `/data1/efs/src/7065c2537-astraslice` (commit `7065c2537`), run logs under `/data1/efs/runs/astraslice-head/logs/`: libfuse rc=0, build rc=0, `make -i test` finished 09:08:56 to 09:24:59 (remote clock).
- Devel tree `/data1/efs/src/f46e5689a-astraslice-devel` (commit `f46e5689a`), logs under `/data1/efs/runs/astraslice-devel/logs/`: libfuse rc=0, build rc=0, `make -i test` finished 09:24:59 to 09:41:03.
- `(ignored)` lines, head vs devel: identical, one line each: `make: [Makefile:1762: test-kv-bench] Error 1 (ignored)`.
- `Aborted` / `core dumped` lines: 0 on both.
- Head and devel `(ignored)` lists diff: no difference.

`python3 tests/test_make_test_recipe.py`: PASS (1985 commands, 106 unit binaries, 864 Python tests, 41 listed as not wired; budgets 293 rows, budgeted gate 1663 s of 1750 s at 8 jobs).

`make docs-check`: PASS (rc 0).

Reproduce: `git switch claude/astra-tests-slice` on this page's branch, then `git archive <sha> | tar -x -C <dir>` for head and devel, copy each tree to a host, and run `make libfuse LIBFUSE_VERSION=3.18.3 && make && make -i test`, comparing the `(ignored)` lines.

Limitation: `test-kv-bench` is red on devel too, so it is not this slice's regression; its row is not checked here.
