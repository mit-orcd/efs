# K547: grant-0 callers, the rule, and whether a wrong inode number can still arrive (Dec 28)

A working session's page of Dec 28, taken from the session notes unchanged below this line. Row: [K547](../k/K547.md); release:
[D227](../decisions.md). The branches it names are not on devel.

By source at the 1.0.2 trial `4a2c0353e882`. Nothing was run. Builds on the design page of
`claude/k547-grant-check` 9adbdc67f1 (`docs/status/2026-12/k547-grant-check-design-20261224.md`).

## Answer first

- **"None known" cannot be said.** Segment index and data blocks have no checksum; only the 24-byte footer has a CRC
  (`src/kv/kv_seg.c` 347, 540-545; no other CRC or digest of a segment in `src/kv` or `src/meta`, the BLAKE3 in
  `kv_lsm.c` covers MANIFEST). A drive or memory that returns wrong bytes **without an error**, in a block that still
  parses, hides or changes rows. K543 (read error), K507 (block that does not validate) and K546 (reread) do not see
  it. If that member leads, `open(O_CREAT)` or a lookup by name can answer a number in use.
- **K549 is not in the trial:** `git grep K549` finds nothing in `src/` or `tests/` at 4a2c0353e882. K543, K545,
  K546, K548 are merged.
- The K547 rule narrows this way but does not close it (below). **The source would be closed by a block checksum that
  halts the member through K507's `host_store_damaged`** (a segment version change; fresh cluster anyway). Not
  designed or costed here.

## Who sends grant 0 today

The record's grant is set in one place: `ledger_add`, `src/client/put_ticket_owner.c` 325-327, from the hook
`file_grant` (`efs_fuse/delegation.c` 819-836): 0 when the mount has no delegation entry, or the file is shared
(`set_mode`, delegation.c 258-259), or no hook is installed. Server check: `permits()`, `src/meta/delegation.c`
166-171: grant 0 passes unless someone holds the file exclusively.

| Caller | Sends 0? | Under the rule (grant 0 needs the sender's lease row) |
| --- | --- | --- |
| `write()` on a shared file through FUSE (two writers; rights recalled) | yes | passes: its open holds the row, and the record is published inside the `write()` |
| `efs-bench` and other libefs users without the hook | yes | passes: bench holds a pending open made in the create (`efs_bench.c` 444-460) |
| `mmap` writeback | none exists | no shared mapping (`direct_io`; `MAP_SHARED` is `ENODEV`, measured Dec 24) |
| `close()` after a lost grant | no: kept bytes carry the old grant | refused -36 as today. Not proven: that no path zeroes the grant with bytes left (`set_mode(f,0,..)`, delegation.c 543, 570) |
| the mount's stop / exit drain (`release.c` 80-135, `CLOSE_ALL` delegation.c 1248) | only what `write()` left, which for shared is nothing | unchanged |
| repair, recovery, pack, reap | send no publication | unaffected: apply-publish is reached only from `raft_host.c` 3877 and 3958 and `pub_stage.c` 577 |
| REPORT record with `REJECT_GONE` | skips the check (`raft_host.c` 3955) | unchanged: it only rejects |
| a shared `write()` that already returned EIO, arriving after the close | yes | refused -36 (wanted; today it replaces the chunk) |

The typed `EFS_MSG_PUBLICATION` is still served (`handler.c` 1606, checked at `publish.c` 890); the train removes its
client, and the rule below covers it.

## Smallest form

In `efs_delegation_publish()` (inode group): when `grant == 0`, also require the sender's lease row (normal or
pending) for (file, generation), else `EFS_ERR_DELEGATION`. The same question at `ACTIVATE_LANE`. All three callers
of the check then carry it; no row, entry or wire change. `efs_lease_membership()` (`session.c` 943) is **not** usable
as is: it refuses a pending-only row (`EFS_ERR_STALE`) and scans for other holders.

- **Cost:** one KV point read per file per REPORT, only for grant-0 records, and one per lane activation. Not measured.
- **Gap:** a lane of the other group cannot read the row. Activation stops the case seen in K543 (lane 0 only); an
  already active other-group lane still takes it. fable's B (proposer asks the inode group) costs one cross-group read
  per (mount, file) and passes anyway when the damaged member leads both groups, which is the silent-damage case above.
- **setattr:** no rights rule is possible. `chmod()`, `chown()`, `utimens()`, `truncate()` by path have no open
  (`namespace.c` 787-841), so asking "does the session hold rights" refuses legitimate calls. Only a caller-uid check
  helps (`k547-by-path-design-20261224.md`); separate decision.

**Red unit:** `tests/test_k547_grant.c` on the branch (not on the trial): a session with no open writes chunk 1 of a
0600 file and chmods it, 3 of 3 accepted; its last case is the late record after a close. By reading, not run: with the smallest form the
activation and late-record cases turn green; the active other-group lane and `chmod`/`setxattr` cases stay red, so the
unit must be split before it can gate anything.

## The two side checks at 9adbdc67f1

`git merge-tree` onto the trial: conflicts in three doc files only (`diagnostics.md`, two client READMEs). Not built.

1. **Sessionless `ACTIVATE_LANE` refused: complete.** The trial still accepts that 25-byte form
   (`raft_host.c` 2681-2684, under a comment saying only the checked form exists). Both proposers (31706, 34187)
   append the session, and a REPORT without one is refused (34025).
2. **Last-close check: not complete.** It detects, it does not protect, and it aborts a fault build. It has not been
   run against the fault cells (take-back pending, fenced mount, `FLUSH_FAILED` with bytes left), and `make -i test`
   with it in a mounted client is still owed. Land it with the line only, or run those first. It also takes two mutexes
   on every last close, not timed.
