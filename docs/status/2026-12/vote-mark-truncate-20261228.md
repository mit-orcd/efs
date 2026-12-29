# A cut log leaves the leader's synced mark high: commit with one synced copy (red, no repair)

Row: [K601](../k/K601.md). Taken unchanged below this line from `claude/vote-mark-truncate` `a001c7e691` (by local_de4255d0); the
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
- **One power cut that takes the leader and at least one other server, while the third does not yet hold the entry
  synced: a confirmed change can be lost.** If only the unsynced copy's server and one without the entry elect first
  (A with g after A and f, or A and g, or all three lost power), the entry is cut. It depends on boot order and election
  timers. With a correct mark any two servers include a synced copy.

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

## Which repair (Dec 28)

**Lower the mark at both truncations**, not the clamp. The clamp takes the tail at the election as synced. By reading,
an election cannot start while a follower's batch is being synced (`efs_raft_tick`, `recv` and `recv_batch` return
`EFS_ERR_BUSY` under `recv_persisting`, and a failed sync fences the group), but I have not shown every entry below
the tail is synced on every path. Lowering at the cut does not depend on it: what is appended afterwards counts only
once a sync covers it.

**A sync from the old leadership cannot raise the mark over new entries** (trial and 1.0.1). `efs_raft_note_durable`
takes any index, but every caller computes it under the host mutex from the current log and the current synced bytes
(`efs_raft_disk_covered_index`): `host_durable_synced_mode` and `host_mark_durable_covered`. The index
`host_mark_durable_covered` is given across a release of the mutex is only a threshold; the value noted is the fresh
one. A log is cut only on a follower, which both skip and `note_durable` refuses. The one caller value passed through
is with no disk store (tests). No second red.

**A snapshot install needs nothing.** `disk_save_snap` keeps the entries above the image when the log reaches it, and
empties the log only when it ends below the image, so no entry at or below the mark is replaced without a truncation.

## A follower's answer without a sync of its own: no confirmed change rests on it (by reading, no red)

A follower does answer an empty `AppendEntries`, and a lone duplicate entry (one entry, not batched), without syncing.
Lines: 1.0.1 `156e831bb7` / trial `4a2c0353e8`, `src/raft/raft.c` unless named.

- **Not while its first sync runs.** Only the pump thread takes appends (`drain_inbox`), and it is inside the sync;
  the second copy waits in the inbox. `efs_raft_recv` and `recv_batch` return `EFS_ERR_BUSY` under `recv_persisting`
  (2771, 3005 / 2864, 3099), and the control path that runs on other threads refuses replication replies then (3750 /
  3883). In a receive batch the replies are held until the batch's sync, and an empty request ends the batch first
  (2831 / 2924).
- **Not after a failed sync.** A batch fences the group (2970 / 3063), a single append fences on the store call's
  error, and a fenced group takes nothing more (2776 / 2869). A restarted process writes the replayed log again and
  syncs it before it counts as durable (K584, `raft_log.c`, `finish_replay`; in both refs).
- **What is left is not counted.** Unsynced entries in a follower's log can only be ones it appended itself as leader.
  A new leader commits only an entry of its own term (1358 / 1421), and this member holds such an entry only through an
  append from that leader, which syncs the whole log before the answer (341, 331 / 348, 338;
  `raft_log_defer_end`). So an answer over older entries alone cannot complete a commit, and the answer that can is
  behind a sync that covers them.

The earlier note here said such an answer "counts an unsynced copy". It is sent, but it cannot commit anything.
