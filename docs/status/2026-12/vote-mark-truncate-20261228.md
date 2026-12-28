# A cut log leaves the leader's synced mark high: commit with one synced copy (red, no repair)

Row: [K601](../k/K601.md). Taken unchanged below this line from `claude/vote-mark-truncate` `728d885315` (by local_de4255d0); the
red unit it names is on that branch.

`efs_raft.durable_idx` is what this member has synced as leader; its own vote does not count above it
(`commit_ceiling`, `try_commit`). It is only ever raised. A truncation does not lower it.

**Red:** `tests/test_raft.c`, `test_truncate_lowers_durable_mark`, at `f03c82bee5` (trial `4a2c0353e882` plus the
unit). On fcstor007, real `make tests/test_raft`, plain and `EFS_TEST_EARLY_READ_ACK=1`: the one check "one synced
copy of three does not commit" fails; every setup check passes. The unit shows the **commit index** advancing. That
the caller is then told success is by source, below. The in-memory store models the sync by the mark alone.

## 1. Can a change be confirmed with one synced copy of three? Yes, by source

1. A leads, appends entries it does not get replicated, syncs them: mark = H.
2. A loses leadership **without restarting**; B leads; A's tail is cut (`on_ae_req`). The mark stays H.
3. A leads again. Indexes from its tail at re-election (first its no-op) up to H are exposed.
4. A proposal on A while another caller's sync hold is open (`quiet == 2`): append, send, release without syncing.
5. One follower syncs and answers. A counts its own unsynced entry: 2 of 3, commit, apply.
6. The caller waits only for `applied >= index` (`host_wait_applied`), so it is told success before A's sync.
7. The holder's sync then runs. Between 6 and 7 the follower's copy is the only synced one.

Nothing closes it: `ae_capped` stays set and `efs_raft_arm_durable` returns early once set; the pump does not sync
the log, it only raises the mark from what is synced, never lowers it. A proposal that opened the hold syncs before
it waits, and one with no hold open syncs inside the append, so neither is told success early. The window is the time
to the holder's sync (not measured). A restart, or a detach and re-attach, clears the mark.

## 2. What is lost

- **One member loses power: nothing confirmed.** The leader A loses its unsynced copy; the follower f that answered is
  up, has the longer log and refuses both pre-vote and vote to the third member g, so while A is down f is elected.
  f losing power keeps its synced copy. Loss then needs a second failure: f unreachable when A returns, so that A and
  g elect without it.
- **One power cut that takes A and g (or all three): a confirmed change can be lost.** A and g come back without the
  entry. If either wins the other's vote before f asks, the two are a majority and f's entry is cut. It is a race of
  election timers, and the cut has to fall between the answer to the caller and A's sync. With a correct mark any two
  members include a synced copy and the change cannot be lost.

## 3. Releases and branches (by source, `src/raft/raft.c`)

| Ref | Vote skips above the mark | Truncations | Mark raised |
|---|---|---|---|
| 1.0.0 `d6c2a095ec` | 1312, 1355 | 314, 1862 | 3133, 3243 |
| 1.0.1 `156e831bb7` | 1320, 1363 | 321, 1874 | 3165, 3275 |
| `claude/landing-3`, `claude/landing-group6` | 1320, 1363 | 321, 1874 | 3165, 3275 |
| 1.0.2 trial `4a2c0353e8` | 1383, 1426 | 328, 1939 | 3264, 3374 |

None lowers the mark. Landings 1 and 2 were not grepped by themselves; landing 3 is built on them.

## 4. Smallest repair (tried on a throwaway copy, Mac build with stubs; not committed)

**Two lines in `become_leader`**, before the indexes are set:

    if (r->durable_idx > last_i)
        r->durable_idx = last_i; /* the log was cut since the mark was set */

The unit passes. Everything up to the tail at re-election that replaced cut entries came from a leader and was synced
before this member answered it; entries appended after are above the clamp. `send_idx` needs no change (entries may
be sent before the leader's sync). The other reader of the mark (hand-over readiness) is covered by the same clamp.

The other shape, lowering the mark at both `truncate_from` sites, also passes (about 5 lines); the unit proves only the
site in the batch conflict path, the direct one in the previous-term mismatch is by source.
