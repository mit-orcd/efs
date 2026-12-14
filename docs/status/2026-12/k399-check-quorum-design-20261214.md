# K399: a leader that hears from no majority steps down (design)

- State: for fable, Dec 14. **No product code.** Item [K399](../k/K399.md), blocks alpha. Related: [K387/K395
  design](k387-k395-design-20261214.md). Source lines are devel `6ec80ace0`'s.

**In POSIX terms:** a call that needs the group to commit (`open()` with `O_CREAT`, `mkdir()`, `rename()`, `fsync()` of a
new file) fails after its budget (seen below: `open()` with `O_CREAT` returns `EIO`; the others are not measured), for as long as the leader can send but not hear.

## 1. The rule, with no new number

In `efs_raft_tick`'s leader branch: let `bits` be this member plus every peer heard from within the window. If
`quorum_ok(r, bits)` is false (it already requires a majority of both sets during a membership change), step down by the
path the capacity step-down takes (`leader_exit_note` with `why=no-quorum`, forget read proofs, `set_follower`, no
leader, reset the election timer).

- **Window: `2 * election_ticks`** (200 ticks of 5 ms = 1 s). `election_ticks` is `HOST_ELECT_BASE`; a follower's own
  deadline is drawn from `[election_ticks, 2 * election_ticks)` on every reset (`reset_election`). The upper bound means
  a leader never gives up sooner than a follower's timer would. The alternative is `election_ticks` (500 ms), the bound
  pre-vote already uses for "a leader is live". **I recommend the upper bound.**
- **Heard from:** a new per-peer tick, stamped on every append reply of the current term, **refusals included** (also
  the commit probes' and the K367 beats' replies), on the replies `efs_raft_read_control` consumes inline (they never
  reach `on_ae_rep`; both its accounted and its read-proof branch), and on every snapshot reply. Votes and pre-votes do not count.
  `become_leader` stamps every peer, so a new leader has one full window. `peer_ack_tick` is not reused: it is stamped
  only on success (`on_ae_rep`, and the batch path) and the hand-over depends on that.

## 2. No new churn

**Pre-vote exists** (`start_prevote`): a timer campaigns only after a majority grants, and a member that leads, or heard
its leader within `election_ticks`, refuses.

A leader that is slow, not cut off, does not step down:

- **its own pump stalls** (K367's case): a tick advances at most one per pump pass and missed ticks are never caught
  up, and `drain_inbox` runs before the tick in the same pass, so replies queued during a stall are counted first. The
  drain takes a bounded slice (`HOST_INBOX_SLICE_MAX`); a window is at least 200 passes;
- **replies are late but inside the window:** each one restamps.

**The cost, and the part that is a decision.** A follower answers only from its pump: during a long pass its
heartbeats queue (`server_raft_host_inbox` cannot take `h->mu`), and the one reply sent off the pass is for a read probe
during a log fsync (`efs_raft_read_control`), not for a beat. So a busy follower is silent. Leader passes of
0.73-2.52 s are measured ([K367 pump map](k367-pump-map-20261213.md)); for followers K342 measured waits with no apply
progress up to 2.5 s ([numbers](k342-leader-numbers-20261212.md)), not the reply silence itself. If **both** followers
of a three-member group are silent for more than 1 s, the leader steps down where today it waits. During that silence
it can commit nothing and serve no fresh read either way; the extra cost is one election after they return (their timers
advance one tick per pass, so they first process, then wait 0.5-1 s). It repeats once per such double silence, not on
its own: a new leader starts with a full window from voters that just answered it. **Recommendation: accept it.** The
alternative is a follower reply path that needs no `h->mu`, which is a larger change than this row. How often both are
silent that long under load is not measured; it is owed with the fix (the seven-mount suite, counting `why=no-quorum`
lines).

## 3. The starved hand-over

| | Acts when | Needs from the target |
|---|---|---|
| Hand-over (`host_stop_leading`, K106) | the first pump pass with the flag up, once live voters have answered | an append reply within 2 heartbeats (100 ms) and a matched log (`efs_raft_transfer`) |
| This rule | 1 s with no majority heard | nothing |

A leader that hears its followers hands over at once and this rule never fires. **A leader that hears nothing cannot
hand over at all** (with five or more voters one that hears a minority still can, to a caught-up member of it): the core refuses a target with no recent reply, so only this rule ends it. (K399's row says the
state ends if the starved hand-over finds a taker; it cannot find one.)

No ping-pong:

1. after stepping down for silence, the member cannot win a pre-vote: the grants are the replies it is not receiving, so
   its term never moves and it deposes nobody;
2. a hand-over goes only to a member that just answered, never to a deaf one;
3. a starved member still refuses `TIMEOUT_NOW`, and `accept_bad` still remembers a target that did not take over.

Links that heal and break repeatedly give one election each time, at most one per second.

## 4. Red before, in `tests/test_raft.c`

`scripts/evidence/k387/leader_deaf.py` made permanent, under tsan. Three voters:

| Case | Expect | Today |
|---|---|---|
| every message **to** the leader dropped | it steps down within a window, its term does not move, the followers elect and commit | **red**: it stays leader |
| control: both directions cut | the followers elect; the old leader steps down | followers elect; old one says leader |
| one voter alone | never steps down | passes |
| replies delayed by one window less a tick, for ten windows | never steps down | passes |
| the leader not ticked for ten windows while replies arrive | never steps down | passes |
| one follower of two deaf | stays leader and commits | passes |
| a follower that only refuses (log behind) | counts as heard | passes |

The delayed-reply case needs a delivery queue in the test's network (`hold_ae_replies` drops today).

## 5. Mounted sighting

**Reproduced.** Three members, member 1 leading both groups, one mount through member 2, two writer threads (`open`
with `O_CREAT`, `write`, `fsync`, `close`), `fcstor004`, devel `8a8686757` plus the diagnostic lines of
`member_listener.py lines` (`tests/faults/efsd` `e3559ace14d5`, `efs-fuse` `727afb7e1a76`), stores on `/data1/03`.
Run at a tree root: `EFS_STORE_ROOT=<dir> TMPDIR=<dir> EFS_EVIDENCE_PORTS=21000-21099 python3 k399_sight.py [control]`.

| | frames held, `accept()` fails | control: frames held, `accept()` works |
|---|---|---|
| member 1, both groups | still leader, term unchanged, 90 s | leader |
| members 2 and 3 | follow member 1, same term, no campaign; a failed dial to it every 2 s (`errno=110`) | follow, no failed dial |
| group 0 commit, 2 s to 90 s | **5339, not moving** | 6265 to 54967 |
| writer calls ended in 90 s | 4, **3 with `EIO`** (33-55 s each) | 5476, none failed |
| hand-over | none; member 1 logs `accept-starved: set` | none |
| after `accept()` works again (+10 s) | commit 5442 | |

**The calls:** the mount log shows the three failures as `create-eio stage=lookup-no-parent-row`: `open()` with
`O_CREAT` returned `EIO`. The durations in the table are of one writer iteration (`open`, `write`, `fsync`, `close`),
not of one call.

**Whether an arm already produces it is not settled.** The sighting is built
([`k399_sight.py`](../../../scripts/evidence/k387/k399_sight.py): one raft frame from each follower held in the leader's
handler while its `accept()` fails). In round 2 of [`sixrev`](k387-proofs-20261214.md#sixrev-with-a-control) group 0's
starved leader stayed leader for the whole window, both other voters logged failed declarations to it, and its applied
index went 508 to 522 in 93 s and then 524 in 70 s more. But group 2, led by a member that was not starved, barely
moved either (167 to 171), the failed-dial line does not name its dialer (raft sender or peer pool), and the logs hold
no time-stamped commit index. A deaf leader there is neither shown nor excluded.

Logs for the sighting: `k399-k387-destroy-logs.tar.gz`, sha256
`6da59b695e7cf636f8e403dab4aec8a2eefbcd009fbb5f85f11590f6823a36c2`, in the session group's notes folder.

## What ends it today

The cause ending (seen in the sighting: commit moves again once `accept()` works): a follower's raft sender dials again with its next frame, so the link returns when the leader accepts
again. Otherwise a restart of the leader, a step-down for low capacity, or an operator `raft-step-down`, which itself
needs a new connection to the member that is refusing them. Under a held connection cap or exhausted descriptors there
is no bound.
