# J3 · One create and two leadership arrangements

**The submit took the largest share at 49.8% of total CREATE time, almost tied with the 48.2% outside the two exchanges. With separate leaders the observed rate was 21.21% lower than with one leader (3,034 vs 3,850 creates/s), a single comparison on shared hosts.**

## J3a · Inside a single kernel CREATE

| Part of one create | Median, ms | 99th percentile, ms |
| --- | --- | --- |
| First request · probe | 0.109 | 0.183 |
| Second request · submit | 2.954 | 4.682 |
| Everything else | 2.889 | 4.830 |
| Whole kernel CREATE | 5.989 | 8.822 |

The probe accounted for 2.0% of total time. Most of the remainder came **after the submit answer**. From that answer to the mount's kernel reply took 2.760 ms at the median and 4.693 ms at the 99th percentile. The median before the probe was 0.115 ms and the gap between requests was 0.008 ms. The helper sees only retained CREATE exchanges. The residual can include other requests, scheduling and local work. These timestamps measure elapsed time.

The untraced [J2](j2-one-mount.md) writer took 62.375451 s (160.319 creates/s). With the helper it took 62.387708 s (160.288 creates/s), **12.257 ms longer over 10,000 creates**, or 0.020%. The writer's open-through-close median went from 6.208 to 6.172 ms. One run each cannot distinguish this small elapsed difference from run variation.

Both shared hosts also had E0 cluster holds in tracker samples for J3a and J3c. J2 finished before the helper ran, and the first cluster had stopped before the leadership comparison started.

## J3b · Timers on the leader

**I found no fixed sleep that every ordinary submit must serve.** A successful submit does require a read proof and a verdict for its own applied entry. The pump can wake on an event before its 5 ms timeout.

| File and line | What waits there | Value | Which creates encounter it |
| --- | --- | --- | --- |
| H 22989, 6917–30, 7080–90, 6944–46, 6981–83 · R 3744–58, 3810–18, 3930–44 | Parent ReadIndex needs quorum and local application. A new round can start on a kick or ACK. | No fixed sleep visible on the leader. One 400 ms grant for lagging follower apply. | Every ordinary submit checks. Only lag or a pending proof holds it up. |
| H 22161–78, 22202–11, 17999–18008, 6410–69, 6662–75, 6695–6710 | First use can need the session owner. A remote call retries when routing or contact fails. | 5 ms retry sleep, 400 ms read budget, 30 s mutation transport timeout. | Only if a needed remote call takes that branch. A usable leader hint permits immediate retry. |
| H 7421–56, 7495 · R 3279–91 | The proposer lets already queued proposers append, kicks the pump and waits for disk sync. | Up to 10,000 scheduler yields, no fixed duration. | Only the batching owner yields while others are queued. Sync time is variable. |
| H 538–45, 9567–72, 10841–53, 10904–19, 11033–45 · R 3338–56 | The pump flushes submissions on a pass. It polls an eventfd for proposals or incoming messages. | 0 ms with queued input, otherwise up to 5 ms idle. Logical ticks are at least 5 ms apart. | Normal replication uses the pump. Work wakes it between ticks. |
| H 68, 79, 86, 1425–38, 1492–94, 11163 · R 983–93, 1333–39, 2138–45, 2826–28 | Idle sender condition, Raft heartbeat and unanswered batch retry, peer busy hold and socket deadlines. | 10 ticks ≈ 50 ms, busy for up to 20 ticks ≈ 100 ms, 250 ms send and receive timeouts. | Queuing work wakes the sender. Only slow, busy or unanswered peers need the fallback intervals. |
| H 22835–41, 7689–7702, 6941–46, 6970–7019, 7038–41, 10958–63, 117 | Verdict waits on the published applied index. The pump publishes and wakes eligible waiters. | 400 ms grant renewable on progress, 2 s total cap. | Every successful local proposal checks. It sleeps only while behind and can wake immediately on apply. |
| H 10319–23, 10342–66, 10958–63, 10992–11005 | The derived KV log worker briefly waits for another batch after Raft durability. | Up to 1 ms, new work wakes it. | Only an uncovered idle tail. The pump wakes verdict waiters before it dispatches this work. |
| H 9731–52, 9794–9813, 11013–20 | The applied-index checkpoint pass defers saving the recovery position. | Default 100 ms or 1,024 entries, with a force override. | Background checkpoint policy. No per-create checkpoint wait. |

H means `src/server/raft_host.c` and R means `src/raft/raft.c`. The ordinary retained submit checks the route and receipt, admits the session, proposes the entry, waits for the exact verdict and reuses that proof for the successful receipt lookup (H 22927–45, 22980–23048, 22728–50, 22834–41). The table covers that path on a stable leader, including relevant conditional waits. It excludes fault hooks, elections, recovery and split-directory transactions.

These are source values. H 6695–97 and 11033–36 document the 400 ms budget and 5 ms tick. H 6921 and 7456 delegate to helpers outside the two permitted files. **NOTRUN** for any additional timers inside those helpers because their implementations were outside the source scope. The mount timings cannot assign the submit's milliseconds to individual server waits.

## J3c · Four mounts with 12 writers each

| Cell | Leader of group 0 / group 2 | Creates/s in sum | Median create, ms | 99th percentile, ms |
| --- | --- | --- | --- | --- |
| S | 1 / 1 | 3,850.35 | 11.374 | 25.994 |
| T | 1 / 2 | 3,033.59 | 14.651 | 33.383 |


Run order was S then T. All three initial `raft-status` readings named member 1 as leader of both groups. I issued one `raft-step-down` for group 2. All three members agreed on group 2's new leader, member 2, at poll 1. Group 0 stayed on member 1. The command used node ID 2, shown as zero-based target 1 in `step.transfer`. Each completed cell had the same leaders and leader terms at both boundaries. The two cells use one physical server host, so this comparison tests where the two groups are led within that host. A single run per placement cannot isolate an effect of leadership from order or shared load.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F through I.

**One writer.** I repeated the J2 one-writer cell on the same cluster with a new directory and the plain mount detached. I loaded H3's timing helper only in the new mount, changing the run path and private member ports. I matched FUSE CREATE reads and reply writes by unique ID, checked all 10,000 disjoint intervals against the writer records and matched 20,000 complete exchanges by containment. Every CREATE had one probe followed by one submit to member 2, the group 2 leader. The helper records completion of the send and the receive that finishes the reply.

I subtracted both waits within each CREATE before computing the remainder distribution. Each median averages the two central times and each 99th percentile uses nearest rank. Percentages divide sums of durations by the sum of all 10,000 CREATE intervals. Percentiles of individual parts need not add to the whole. The kernel interval excludes the separate close and is narrower than the J2 writer interval.

**Leadership comparison.** I used a second fresh cluster. A preparation mount made one fresh directory per writer for each placement and detached. As in [H2 A](../astra-next-20261230h/h2-member-limit.md), four untraced mounts started their writers together. Each mount contributed 10,000 exclusive creates and immediate closes. The rate divides 40,000 by the time from earliest open to last close across all mounts. Median and 99th percentile pool the 40,000 open-through-close durations. I used one-based node IDs, checked against the leader role and the zero-based leader field on all three members.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextj/series.py single >nextj/single.log 2>&1
python3 -Bu nextj/series.py leaders >nextj/leaders.log 2>&1
```

The controller ran the following management commands on fcstor012 against the private members. It repeated status reads at the placement and timing boundaries. The transfer ran once.

```sh
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24320
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24321
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-status 10.1.223.66:24322
/home/erbmi1/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt raft-step-down 10.1.223.66:24320 2 2
```

[paths.md](paths.md) gives all raw files, parsed status, timing triples and source extracts. Local analysis used these commands.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextj
bash source
python3 -B results.py single leaders
python3 -B report3.py --publish
```
