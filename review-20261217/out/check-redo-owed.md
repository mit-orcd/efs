# The 15 unjudged CHECK rows, redone: Invariant and Reproducer, and proposed Owed lines

Source only. Read at devel `8d54b39d2`. Nothing run.

## What the rows contain

None of the fifteen rows has an `Invariant`, `Reproducer` or `Owed` bullet (grep of each row file: zero matches for `^- Invariant`, `^- Reproducer`, `^- Owed`). The only claim a row states is its `## Item` section. So the judgment below is against that Item, marked as a stand-in. Each row's Disposition reads "VERIFIED, Dec 11 (wave 382, candidate 3): every plan check PASS on `2e855776f`, TCP and RDMA combined." That is the only green line the fifteen rows carry.

Proposed Owed lines are written for the rows that have none. The fix is a proposal for fable to accept or reject; it is not a register edit.

## Per row

| Row | Item claim (stand-in for Invariant) | Plan test read | Verdict | Proposed Owed line |
|---|---|---|---|---|
| K028 | the code caps a cluster at four nodes; the user needs more than four | `tests/test_member_limit.py:1-6` (F14): 16 members form, the 17th joiner is refused | matches for the cap; 6- and 9-member formation (D48) not in this file | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. |
| K031 | devel RDMA clients lose larger replies | not read (plan: `test_rdma_fork_poller`, `test_rdma_message`). Disposition: "Its own checks passed"; group OR failed in K300 | unjudged (no read) | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, its own checks PASS, TCP and RDMA combined. The group OR failure is K300's. |
| K045 | a delayed AppendEntries below the snapshot index is refused and must not kill the receive path | `tests/test_raft.c`: snapshot hold at :92 and :188; no prev-below-snapshot case seen in the hits read | unjudged (partial read) | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. |
| K046 | a replica with `raft-resync` requested must not win an election (transfer or delayed vote) | `tests/test_w130_dir_fault.py:21-27` covers the resync procedure; no leadership-transfer or vote case found | does not match | Cell from the Codex spec (do-not-match). Not written here. |
| K047 | a packed read with NET and absent fragments must not return EIO | `tests/test_k36_segment_recovery.py`: no NET or absent case found; `tests/test_get_integrity.py` not read | does not match (for the test read) | Cell from the Codex spec (do-not-match). Not written here. |
| K054 | a clean stop fails at session revoke while a member is down; the fence must reach every member | `tests/test_k54_member_down_fence.py:2-3`: revoke completes with one member down; that member refuses the revoked epoch on return | matches | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. |
| K055 | the real-RDMA full gate on fcstor015: a B6 slow-mode EIO | plan group G is TCP; `tests/test_b6_unavailable.py` runs over TCP | does not match (claim is RDMA; plan is TCP) | Cell from the Codex spec (do-not-match). Not written here. |
| K062 | dirty overlays replaced fresh metadata; stale mapping freshness exposes discarded bytes after shrink/regrow | `tests/test_client_metadata_authority.py:10`: `--case overlay` | matches (overlay case exists) | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. |
| K063 | CHMOD/CHOWN/TRUNCATE skip an owner mutation when the cached value matches; cached type can veto UNLINK/RMDIR | same file, `--case mutations` and `--case unlink` | matches (both cases exist) | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. |
| K064 | FUSE permission checks used a stale writable row | `tests/test_readdir_permission_authority.py:60-63`: a stale writable grant gets EACCES with one fresh call and no local call | matches | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. |
| K066 | Item is the label "Task EIO" only | `tests/test_append_reservation_reply.py` not read | unjudged (no claim) | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. This is written only because the rule asks; the row must first state its claim. |
| K069 | Item is the label "Task EIO" only | `tests/test_attribute_authority_errno.py` not read | unjudged (no claim) | As K066. |
| K070 | Item is the label "Task EIO" only | `tests/test_create_credentials.py` not read | unjudged (no claim) | As K066. |
| K074 | a committed cross-group migration with an unresolved destination was invisible to READDIR | `tests/test_ao_readdir_live.py:12` loads `scripts/evidence/ao/qualify_ao_readdir.py`; the migration case not read | unjudged (partial read) | Nothing: verified by candidate 3 (wave 382) on `2e855776f`, every plan check PASS, TCP and RDMA combined. |
| K075 | Item is the label "Task AO" only | `tests/test_dir_migrate_route.py`, `tests/test_forward_once.py` not read | unjudged (no claim) | As K066. |

## K062 and K063: merge or keep apart?

Keep them apart. They share one test file but claim different things, and the file has separate cases for them:

- **K062** claims stale overlay and getattr freshness after shrink and regrow (EOF and mapping). Its case is `--case overlay`.
- **K063** claims owner mutations (CHMOD, CHOWN, TRUNCATE) skipped on a cached match, and a cached type vetoing UNLINK or RMDIR. Its cases are `--case mutations` and `--case unlink`.

Proposed Owed for each keeps its own case named: K062 "`test_client_metadata_authority --case overlay`"; K063 "`test_client_metadata_authority --case mutations` and `--case unlink`". A merge would drop one claim. Its Item text also says different things, so the row files should stay separate.

## Notes for fable

- Twelve rows get a "Nothing" proposal on the stated Dec 11 line: K028, K031, K045, K054, K062, K063, K064, K066, K069, K070, K074, K075. Five of them (K031, K066, K069, K070, K075) need a claim written first, and K031's proposal depends on K300 keeping its failure.
- K046, K047, K055 are "does not match" on the test read here. Their cells come from Codex specs, not from this file.
- Not checked: the bodies of `test_rdma_fork_poller`, `test_rdma_message`, `test_append_reservation_reply`, `test_attribute_authority_errno`, `test_create_credentials`, `test_dir_migrate_route`, `test_forward_once`, `test_get_integrity.py`.
