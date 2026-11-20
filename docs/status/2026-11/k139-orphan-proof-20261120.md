# K139: a member deletes an orphan fragment only on a proven orphan record (Nov 20)

## Purpose and verdict

- Purpose: K139 ([row](../k/K139.md)): `server_put_orphan_delete` deleted the fragment of any well-formed ticket that named this member, without proof that an orphan record exists (K133 removed the per-request re-read). Verdict: **PASS on fstor007** for the unit tests, `make test`, TSan and ASan, and the live K133 store-growth test; the live cost is within the run-to-run noise. Not a defence against a forged "yes" (see Limits).
- Source: branch `claude/v1-k139-orphan-proof-855e10`, cut from devel `02c3c2f02`; tested tree = the branch head that carries this page's code (`78e3475d6`; this page and the graph are the commit after it). Build: `make -j16 all` and `efsd` on fstor007, build id `unknown` (a tree copy without `.git`).
- Not merged, not pushed. The K rows and the ledger are the coordinator's and were not edited.

## The change

- New RPC-only request `EFS_MD_REQ_PUT_ORPHAN_PROOF` (105, never logged): `[n:1]` then n tickets, all on one group. The group's replica does **one ReadIndex per request**, then `efs_put_ticket_orphan_get` per ticket (the stored record must name exactly that ticket, checksums included); the reply salt has bit i set for each ticket with a record (`host_put_orphan_proof`, `src/server/raft_host.c`; routed like `DEGRADED_CHECK`: a member that does not host the group forwards).
- `server_put_orphan_delete` (`src/server/put_orphan.c`) now decodes and checks every item, sends **one** proof query for the batch of up to 32 (`server_raft_host_put_orphan_proof`), and only then seals the stream floor and deletes the items whose bit is set. No record: `EFS_ERR_STALE` and nothing sealed or deleted. No answer (BUSY, NOT_PRIMARY, IO): that error for every queried item. Items of another group than the first are refused (INVAL) by the group; the collector never mixes groups.
- Why it is cheap: the collector already does one ReadIndex on the session group per record (`put_orphan_revoked`); this adds one per batch of 32. A record never becomes live again, so a proof from a replica that lags or a leader that changes is as true as a fresh one; the proof is only the existence of the record, which `retire_head` writes together with the stream's `PUT_FLOOR`.

## Tests

| Test | On devel | On the branch |
|---|---|---|
| `tests/test_put_orphan_server.c` (member side: a ticket with no record, or no proof answer, is refused before the seal and the delete; one query per request; per-item bits) | FAIL (rc 134: the delete ran for a ticket without a record) | PASS |
| `tests/test_put_orphan_proof.py` (group side, the real `host_put_orphan_proof` source: one ReadIndex, a bit only for an existing record, malformed or foreign-group batches refused, IO not a "no") | not applicable (function does not exist) | PASS |
| `tests/test_k133_orphan_bodies.py` (live, 3 members, 2 mounts, 4 writers, 60 s) | PASS | PASS |

Mutants (all killed): member ignores the mask (`else if (1)`); member ignores a proof error (`if (0)`) (both by `test_put_orphan_server`); group sets a bit for every ticket; group skips the ReadIndex; group skips the group check (by `test_put_orphan_proof.py`).

## Measured cost (live, fstor007, K133 test, four runs, load average 6 to 10 on 96 CPUs at each start)

| Tree | Rewrites in 60 s (all writers) | Peak fragment files per member | Files per member at the end of writing | After drain |
|---|---|---|---|---|
| branch, run 1 | 32,388 | 811 | 89 | 1 |
| branch, run 2 | 34,463 | 903 | 551 | 1 |
| devel `02c3c2f02`, run 1 | 31,668 | 841 | 393 | 1 |
| devel `02c3c2f02`, run 2 | 33,797 | 802 | 358 | 1 |

The branch is not slower: production (rewrites, hence abandoned uploads) is the same within the 6 percent spread between runs of one tree, the peak stays under the 2,000 bound, and the collector drains to one file per member with the mounts up. The collector rate itself (records per second) was not isolated; the bound is the test's end and peak counts.

## Reproduction

On a Linux host with FUSE: `make -j16 all efsd && make tests/faults/efsd && python3 tests/test_k133_orphan_bodies.py`; unit: `make tests/test_put_orphan_server && ./tests/test_put_orphan_server && python3 tests/test_put_orphan_proof.py`; gates: `make test`, `python3 tests/test_make_test_recipe.py`, `python3 scripts/gen_settings.py --check`, `tests/sanitizer_check.sh tsan` and `asan`. Raw output (outside Git): fstor007 `~/efs-artifacts/k139-20261120/` with `SHA256SUMS`; trees under `/tmp` deleted.

## Results of the gates

`make test` rc 0; `test_make_test_recipe` rc 0; `gen_settings --check` rc 0; TSan 68 run, 0 failed; ASan 82 run, 0 failed.

## Limits

- The proof is the group's answer on a trusted network. A sender that can forge the whole path (a fake group reply) is F12 (no member authentication, L22), not this item. What is closed: a ticket for a live object, whose fields are known to a sender, no longer deletes anything: no record exists, so no proof.
- A proof request that cannot reach the group's leader refuses (fail closed): the orphan body stays until it can.
- A member whose replica of the group is far behind is not a reason to refuse: the ReadIndex waits for the replica to catch up.
- Not measured: `make test-all`, the other live gates, a three-host cluster over a real network (fstor007 is one host), the collector rate in records per second.
