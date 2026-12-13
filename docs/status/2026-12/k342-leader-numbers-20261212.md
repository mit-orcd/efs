# K342: leader numbers from 12 stamped runs, and the EIO count (Dec 12)

Build: devel 63d351999 + claude/k342-stamps (7f44bc9a6, e225c8e64, e93404536; measurement only, not for merge; patch
on the branch `claude/k342-stamps`). intel1, TCP, seven mounts, `scripts/evidence/k300/one_member.sh 12`,
EFS_BATCH_OBS=1 EFS_RAFT_OBS=1 (all counters from run 1), 3 members on one NVMe, load 11.6-17.4 on 8 CPUs.
Raw logs kept: intel1:/data1/efs/logs/k300 (s7, s1, smoke7 and the other series).

## EIO count

36 devel-family runs = 24 earlier + these 12. **K342 stays blocking.** Two sightings, of different strength:

- **Application-visible (1):** s1 green-4, devel e5d4de470: `efs-fuse fsync: I/O error ino=7733`, `outcome=unknown -> EIO`.
  It is one of the 24 recorded as clean, so the page `k300-k342-seven-mounts-20261212.md` "0 of 24" is wrong.
- **Client signature only (1):** s7 run 2: `report-loop ino=13980 ... rpc_ms=30141 rc=-13 sent=3`, `outcome=unknown -> EIO`,
  no `efs-fuse ... I/O error` line, no test reported EIO, a later `fsync()` of the file returned 0. Coordinator's ruling: counted as a
  client signature, not as an application-visible sighting.
- Limit: s1 kept no mount logs for 3 passing devel runs and s2 for its 1, so 4 of the 24 could not be searched.
- The K341-patch tree had it in 2 of 6 (wip-1, wip-5), not 1.

## The two sighted reports, on the leader (`report-phases`)

| run | records | total | admit | admit->submit | unit commit | log sync | server's answer |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| s7 run 2 | 80 | 30.20 s | 0.5 ms | **28.31 s** | 1.87 s | 19 ms | rc=0, applied 7 ms after the client gave up |
| s1 green-4 | 1,064 | 32.85 s | 1.7 ms | 8 ms | **32.61 s** | 235 ms | BUSY, `report-busy phase=unit` (2nd attempt; 1st 7.6 s, also unit) |

In s7 run 2 the pack and push timers sum to 2 ms: the 28.3 s is in the untimed part of admit->submit (authority checks,
ACTIVATE_LANE `host_propose_wait`, `host_bootstrap_lane`, first pack). **Unstamped; the unit-commit and resend stamps do
not explain this sighting.** green-4 is the opposite case: all unit commit.

s7, all 12 runs, reports by duration (seconds summed):

| reports taking | n | total | admit->submit | units | rc != 0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| >= 1 s | 758 | 3,287 | 1,979 (60%) | 1,198 (36%) | 51 |
| >= 10 s | 97 | 1,560 | 1,411 (90%) | 141 | 15 |
| >= 25 s | 3 | 84 | 79 | 4 | 1 |

Of the 97 reports of 10 s or more: 82 answered rc=0 (no locator), 12 `report-busy phase=act` (200 s), 3 other errors.
`report-busy` in s7: act 51, unit 5, wait 2.

## Unit commits that waited >= 1 s (n=560, 1,119 s)

- Before the group's commit: 792 s. Apply queue: 0. Outside the wait slices: 327 s.
- **The split of the 792 s between leader and follower side is not usable; do not build on it.** The commit index is
  read before a wait slice (up to 400 ms) and the followers' matched index after it, so a slice in which a follower
  matched at the end counts as "leader only". My stamp's defect. It neither confirms nor contradicts the earlier
  "about 90% with a batch outstanding to a follower".
- Lower bounds that survive it (no follower had matched even at the slice's end): 168 s with one follower's batch resent
  on the timer, 64 s with both (what blocks a quorum); 237 and 121 of 560 waits respectively.
- A timer resend to some follower happened during 547 of the 560 waits (counter delta, any time in the wait).
- Round trips per wait (successful replies of the faster follower, summed over both groups): p50 40, p95 84, max 580.

## Send/ack on the leader

- Sends: 320,312 first, 47,754 timer resends (13,635 same window, 34,119 longer); 90,129 first sends started at or
  below an index already sent.
- Backlog at each send: mean 17 entries, p50 <= 16, p95 <= 64, max 426.
- Round trip, never resent (n=287,137): mean 24 ms, p50 <= 33 ms, p95 <= 66 ms, max 2.6 s. Resent windows, from first
  send (n=33,140): mean 126 ms, p50 <= 131 ms, p95 <= 524 ms. 54,809 replies took >= 50 ms. (Histogram bins are powers
  of two.) **The 50 ms resend timer is inside the normal round-trip distribution.**
- Losses seen: transport tx drop=0, fail=2; full-inbox drops 31,794: 599 carried data, 30,813 empty, 382 not classed (all in run 11, which also had first sends
  from two members).
  Against 47,754 resends.

## Follower cost of a duplicate

34,132 exact duplicates, all handled alone (none ended a pending cohort: end_duplicate=0), about 59 s in total over
12 runs. Time each took: 92.8% under 1 ms (absorbed without a sync), 4.3% 4 ms or more and 2.2% 16 ms or more (sync
sized; log sync averages 13 ms). Sync per duplicate was not counted directly. Another 90,483 batches overlapped partly.

## K345 additions

- 400 ms grant expiries, not own proposal: 3,332 (3,117 on followers). Own: 1,216 (1,207 on the leader), 1,214 with the
  entry in the log; 694 identical commands proposed again (lower bound). Next to 47,754 timer resends.
- Waiter intervals >= 400 ms with no apply progress: 688, 373 s, longest 2.5 s: 576 on followers, 112 on the leader.
  625 records (571 of them on followers) are all zeros because the pump did not finish one pass in the interval and the
  stamp sees nothing inside a pass. 439 raft-obs windows had a drain pass >= 400 ms; apply was >= 90% of it in 44 and
  < 10% in 77. What else a drain pass spends is not stamped.

## Why a batch is resent on the timer (from source)

- The loss it covers: `case EFS_MSG_RAFT:` in `src/server/handler.c` ignores `server_raft_host_inbox()`'s result and
  always answers EFS_MSG_RAFT_REPLY. A full inbox (256 msgs / 32 MiB), an oversize frame or a failed malloc drops a
  request the sender counts as delivered, connection healthy.
- Sender side: frames are freed on a failed send/ack, on an unreachable peer, at stop, and when more was popped than
  the connection may carry (no break). The Raft core is told in none of these.
- A rejecting follower answers success=0, which clears the window; it needs no timer. A lost reply (outbox full,
  2,048 msgs / 16 MiB) is also covered only by the timer.
- So yes: a request can be lost without the connection breaking. A rule "resend on reconnect or reject only" would
  need the inbox drop (and the other silent frees) to report to the sender first.

## Other `fsync()`/flush failures in s7 (not K342's signature)

- Run 5, the one failing mount: `efs-fuse fsync: resource busy` after 30,000 ms, `flush-prepare-fail stage=append-lock`.
  An application-visible `fsync()` failure (EBUSY). Opened as [K348](../k/K348.md) and parked.
- Runs 6 and 8: `dcache-flush-fail stage=put rc=-13` (3 mounts in all), the line the committed page ties to an `fsync()` EIO.
  No op-error line, so whether an application saw it is not shown.
- `release-flock: resource busy` in runs 2, 3, 5, 8, 10, 12.

## Suite results (not K342's verdict)

10 of 12 runs red: `dir_many_files` 75 s timeout (runs 2, 4, 6, 8, 10, 11, 12), `names_crazy_dirs` 30 s (4, 6, 12),
the query check (3, 8, 9, 12; `answers [0, 1]`, also 2-4 runs per earlier 12-run series), one mount's rc (5). Runs 1 and 7 passed. intel1 devel was also red in earlier series.

No design here and no change to the resend rule.

**Branches bundled (Dec 13, wave 573).** The superseded instrumentation branches are deleted from Git and kept as bundles under `~/efs-artifacts/bundles/` (sha256 in `SHA256SUMS`):
- `claude/k342-lanewait-stamp` as `k342-lanewait-stamp-ce98aba9b.bundle`;
- `claude/k342-plain-harness` as `k342-plain-harness-b4aa24d5a.bundle`;
- `claude/k342-stamps` as `k342-stamps-efe6b53a5.bundle`;
- `claude/k367-stamps` as `k367-stamps-33ccdc7ca.bundle`.
Restore one with `git fetch <bundle> <branch>`. `claude/k367-gstamps` stays for the K342 rerun.
