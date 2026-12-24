# K515: the pause before unanswered data is sent again (design, no code)

Purpose: [K515](../k/K515.md). Verdict: NOTRUN; all below is read in the source at 05a4ee4ca (`src/raft/raft.c`).
Figures "today" for a muted member were measured (D173); every "after" figure is computed.

## Where it is decided

- Entries: `ae_inflight_fresh` (932) holds a batch back only while it is younger than one heartbeat (10 ticks, 50 ms).
  After that `send_ae` builds and sends it again; `broadcast_ae` (1270) times the next beat to exactly then (K256).
- Image pieces: `send_ae_behind` (985) asks the same question, then `send_snap` reads and sends the same piece.
  `snap_retry_tick` paces only a piece the member answered "still importing" (`on_snap_rep`, 2501).
- Nothing counts repeats, so an unanswered send is due again at every heartbeat, for ever.

## Rule

- Per peer: repeats so far and the tick the next one is due. The pause after a repeat doubles: 50, 50, 100, 200, 400,
  800 ms, then 1 s (20 heartbeats). The first repeat stays at one heartbeat.
- While the data is held, the member gets an empty frame each heartbeat whose answer releases nothing (`vote_granted`):
  at its `match_index`, or, below the log floor, at prefix zero with no commit, which a compacted follower accepts
  (`is_read_probe`, 1782). No path may send data or a second frame in answer to it.
- The pause ends at: an answer to data that moves it on (batch accepted or refused, next piece asked, image
  installed); or the first answer after 2 heartbeats of silence (`heard_stamp`, which all three reply paths call).
  "Still importing" does not end it: the installed image is reported unasked (`efs_raft_snap_imported`), and a lost
  report is found by the next repeat.

| case | today | after |
|---|---|---|
| one frame lost | +50 ms | +50 ms |
| two in a row | +100 ms | +150 ms |
| batch answered after 300 ms | 6 copies | 3 copies; next batch at the answer, as today |
| silent 10 s, then back | data within 50 ms | within 100 ms |
| muted or halted ([K507](../k/K507.md)), entries | 8.07 MB/s | about 0.4 MB/s |
| the same, image piece | 77.6 MB/s | about 4.2 MB/s |

Not improved: a member that answers heartbeats and lost the same data twice waits up to 1 s. The 1 s bound is the
choice to rule: 5 s would give 0.8 MB/s for an image and that wait five times as long. K507's page still has a cost to
state, the rows above.

K475's marks: silent reads `peer_ack_tick`, stalled reads `peer_lag_tick`, `peer_lag_match`, `snap_pending` and
`snap_importing`; the rule writes none of them. One change in what they see: a member taking an image now accepts the
heartbeat, so its `ack_age` stays young while it answers. A muted or halted member reads silent as today.

By source, not run: today an importing member is sent an empty append it refuses, the refusal calls `send_ae`, which
is held by `snap_retry_tick` and sends the empty append again, once per round trip for 50 ms of every cycle
(2130-2200, 985-1020). The heartbeat above is accepted, which ends that; the unit has to show both.

## Red, then code

- Unit on a raft harness with its own ticks: replies of one peer dropped, 12,000 ticks, entries and image: bytes sent
  (today about 1,200 copies, after at most 70). Green cells: first repeat at 10 ticks, a heartbeat every 10 ticks while
  held, release by an answer and by the return from silence, an importing peer's frames per second.
- Live: the switch of d11590db2075, bytes a second in the `raft-mute` lines, entry case. The image case with the file
  switch has not been tried. Cost on distinct hosts is Astra's measure.
