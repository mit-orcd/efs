# K546: a row missing from a member's own store is not proof of deletion (design and red unit, Dec 24 2026)

For 1.0.2. Nothing here lands before the 1.0.1 cut. Source: devel `abc35f46b7`. Row: [K546](../k/K546.md).

## Source

`server_raft_host_inode_reaped` (`src/server/raft_host.c`) sets `dead = 1` when, after a ReadIndex, **this member's** store has no inode row, no pending intent, and a version above 0 for the row's key. The version key is raised when a transaction writes the row (`res_cb` and `txn_resolve_acc`, `src/meta/txn.c`) and when a row is deleted (`meta_ver_mark_item`). A create whose inode is on another shard than the directory puts the inode row through a transaction (`host_create_txn_prepare`, an exclusive `EFS_TXN_PUT`), and `res_cb` writes its version key at commit. So such a live file has one; if its inode row alone is hidden on this member, the answer is `dead`. A file whose row no transaction wrote has version 0 and is kept. ReadIndex proves the replica is up to date, not that its store can show what it applied.

Callers:

- `recover_walk` (`src/server/reclaim.c`), after a lost reclaim journal: a `dead` inode's local fragment files are fenced and deleted. This is the harmful one.
- `src/server/recovery.c`: a `dead` inode's missing fragment is taken as superseded, so it is neither marked nor rebuilt, and the barrier history is kept for it.

`recover_segment` (`src/server/reclaim.c`) deletes a segment file whose object is "absent"; by its comment the answer of a hosting member counts, which looks like the same rule for segments. Not traced further.

How a row gets hidden without an error: [K543](../k/K543.md) and [K507](../k/K507.md) (a store compacted under the defect holds overlapping level-1 segments, and a lookup takes one of them). The K543 repair stops new damage, not old.

## Red unit

`tests/test_k546_hidden_row.py`, commit `dd513468f6`: the real function over stubs of one member's store (row absent, version 1, no intent) and of another voter's answer. Red on devel: with the row present on the other voter it still says `dead = 1`. The control (absent everywhere, `dead = 1`) passes. Run: `python3 tests/test_k546_hidden_row.py`. By source, not run on a cluster: no store was damaged to produce the state.

## What it should answer

No rule that reads only this store can tell the two cases apart: they are byte for byte the same here. So `dead = 1` needs a second voter.

- Own store says absent: ask another voter of the inode's group, which answers after its own ReadIndex.
- It says absent too: `dead = 1`.
- It says present: `dead = 0`, and one line naming the inode and both members: this member's store lost a row.
- No voter answers: `EFS_ERR_BUSY`. Both callers already treat an error as doubt: the fragment file stays (a leak at worst).

This needs a member-to-member query for "does this inode row exist"; the pack object read from a voter (K28, same file) is the pattern. Two damaged stores agreeing is not covered. A group with one voter has no second opinion: keep today's rule there.

The alternative, a committed record of every deletion that outlives its reaping, answers without a peer but grows with every unlink; not proposed.
