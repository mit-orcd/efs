# K149: a rename reads the victim's inode row before its group's ReadIndex (Nov 20 2026)

- Purpose: fix K149 ([row](../k/K149.md)); follow-up of the independent review of U3 ([page](u3-k121-cost-20261119.md), "Follow-up for a new K row").
- Verdict: FIXED on this branch by reading and a source-order test with two killed mutants. NOTRUN: no daemon reproduction of a stale `nrow` (see Limits). Linux gates: see the table at the end.
- Base: `merge-wave107` at `55df2f632`. Code: `server_raft_host_rename_at`, `src/server/raft_host.c`.

## Question 1: does the nver EXCL alone prevent a wrong outcome?

No. By reading, the EXCL does not exist on the path that matters.

- `nrow` is the row of the destination dentry's inode (`ndent.ino`), read with `efs_meta_apply_get_inode` from the local KV. Before the fix no ReadIndex of the victim's group (`nsh`) preceded it. A host that follows `nsh`'s group could serve an old row. (`psh` and `ish` groups were read-indexed earlier; `nsh` only after the guard and victim compare.)
- `nrow.nlink` then picks the path:
  - `nlink > 1` (or a lease): `xput = 1`. The victim row gets only `host_prep_ino_delta(... nd)` with `d_nlink = -1`. No EXCL, no DEL, no reap marker. `host_ug_capture` returns with `on = 0` for `nlink != 1`, so there is no RENAME guard.
  - `nlink <= 1`, no lease: the nver EXCL plus DEL plus the reap marker.
- The EXCL (`efs_txn_ver_get(k_nino)`) is taken **only** for `!xput`. So for a stale `nlink > 1` there was not even the nver EXCL the K149 row names.
- Wrong outcome: the caller's tuple (`host_victim_check`) compares `nrow.nlink` with `v->nlink`. If the caller also saw `nlink = 2` (the other name was unlinked since, real `nlink = 1`) the compare passes on the stale row. The delta then applies at apply time (`txn.c`, `EFS_KV_KIND_INODE` reduce: `nlink = max(0, nlink - 1)`) to the real row: it reaches `nlink = 0` without the DEL and without the reap marker, and without the content guard. The file's last link is gone with no collection of its inode or content. The opposite staleness (stale `nlink = 1`, real `> 1`) was already safe: the capture's `nlink` compare refuses it at the entry.

## Fix (cheapest correct)

Take the ReadIndex of the victim's group before the `nrow` read, by moving the existing ReadIndex (the one that followed the victim check, same condition `group(nsh) != group(psh) && != group(ish)`) to just before the read. No ReadIndex is added. Rechecking `nlink` after the ReadIndex would add a second row read and still leave the `nrow` copy that `host_ug_capture` pins stale.

The `covered` masks passed to `host_ug_capture` and `host_victim_check` did not name `nsh`'s group, so the capture read-indexed it again for a one-link victim; they are left as they were (their cost is unchanged: the second ReadIndex was already there before).

## Test and mutants

`tests/test_k149_rename_victim_order.py` (fast suite, source only): in `server_raft_host_rename_at` the ReadIndex of `group(nsh)` must precede the `nrow` read and follow the `ish` read-index.

| Source | Result |
| --- | --- |
| base `55df2f632` (`EFS_RAFT_HOST_SOURCE`) | FAIL: "nrow is read before the victim group ReadIndex" |
| this branch | PASS |
| mutant: ReadIndex removed | killed (check refuses) |
| mutant: ReadIndex moved after the read | killed |

Reproduce on any machine with Python 3: `python3 tests/test_k149_rename_victim_order.py`; for the base, `git show 55df2f632:src/server/raft_host.c > /tmp/base.c; EFS_RAFT_HOST_SOURCE=/tmp/base.c python3 tests/test_k149_rename_victim_order.py`.

## Limits

- The test checks the order in the source. It does not make a follower serve a stale `nrow`; a daemon test would need a lagging replica of `nsh`'s group and a hold between the caller's look and the rename (the K126 hold hook is after the capture, so it does not cover this window). Not built; the order check plus the by-reading analysis is the evidence.
- The `nlink` delta at nlink 1 is still applied without an EXCL when `nrow` is current but an unlink commits between the read and PREPARE; that is the K121 late-execution window (a separate guard, not this row).
