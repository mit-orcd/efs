# N5 · Restart and recount

**All 305,640 expected paths were present, there were no extras and all 1,000 files sampled had the expected contents. Before listening, members logged storage inventory, reclaim journal replay and peer heartbeat failures, with Raft and packer startup immediately beside the listener messages.**

| Files expected | Files found | Expected and absent | Present and unexpected |
| --- | --- | --- | --- |
| 305,640 | 305,640 | 0 | 0 |

| Files read | SHA-256 equal |
| --- | --- |
| 1,000 | 1,000 |

Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. The namespace comparison covers the entire tree. Content verification covers a random sample without replacement.

## Restart times

| Member | Seconds to listener | Seconds to first status answer | Seconds to first OK | Last three log lines before listener |
| --- | --- | --- | --- | --- |
| 1 | 23.567 | 24.068 | 30.012 | <code>2027-01-01T08:30:36.222Z kv-obs: mt_bytes=751942 l0_bytes=24478515 l0=24 l1=24</code><br><code>2027-01-01T08:30:36.222Z raft-host: up raft_id=0 n=3 formed boot=8971801263939869 salt=9519746031204055548 g0=hosted g2=hosted</code><br><code>2027-01-01T08:30:36.222Z packer: started min_age_ms=60000 interval_ms=1000 segments_per_pass=8 files_per_s=5000 busy_files_per_s=50 busy_commits_per_s=100 unpacked_gib=64 space_pct=50-80 compact_idle_s=60 compact_idle_segs=256 compact_idle_ms=10000 compact_daily=03:00+120min compact_cold_s=86400</code> |
| 2 | 24.063 | 24.067 | 30.010 | <code>2027-01-01T08:30:26.167Z heartbeat: node 1 (10.1.223.66:24310) unresponsive — marked down for 30s</code><br><code>2027-01-01T08:30:26.168Z heartbeat: node 3 (10.1.223.66:24312) unresponsive — marked down for 30s</code><br><code>2027-01-01T08:30:32.170Z gc-health: stage=0 group=0 elapsed_ms=0 last_pass_age_ms=18446744073709551615 passes=0 sampled=0 pending=0,0 reap=0,0 removed=0 file_bytes=0 payload_bytes=0 delete_errors=0 sweep_errors=0 reap_errors=0 ack_errors=0 missing_exports=0</code> |
| 3 | 23.975 | 24.064 | 30.010 | <code>2027-01-01T08:30:36.633Z kv-obs: mt_bytes=3561058 l0_bytes=21381109 l0=24 l1=24</code><br><code>2027-01-01T08:30:36.633Z raft-host: up raft_id=2 n=3 formed boot=8971788381336531 salt=4393890731915911666 g0=hosted g2=hosted</code><br><code>2027-01-01T08:30:36.633Z packer: started min_age_ms=60000 interval_ms=1000 segments_per_pass=8 files_per_s=5000 busy_files_per_s=50 busy_commits_per_s=100 unpacked_gib=64 space_pct=50-80 compact_idle_s=60 compact_idle_segs=256 compact_idle_ms=10000 compact_daily=03:00+120min compact_cold_s=86400</code> |

Times start immediately before each server launch. The listener column uses the member's UTC log timestamp. The first answer is the first completed `efs-mgmt status` that printed the cluster and the addressed member's state. The attempt at zero could not connect and the 10 s attempt timed out. The 20 s queries returned just after 24 s with three members up, state UNKNOWN and no reported leaders, exit code 1. The 30 s queries showed OK and exited 0. These are observed query completion times with ten-second polling.

Inventory took 1.485, 1.500 and 1.477 s for members 1–3, and each logged 316 journal records replayed. The logs do not time every phase of the remaining interval. For member 2 the listener line has two timestamps and precedes its Raft startup message in file order. The table preserves the three physical lines immediately above each listener.

| Check | Members agree per raft-status | Leader of group 0 | Leader of group 2 |
| --- | --- | --- | --- |
| After restart | Yes | 1 | 1 |
| Before recount | Yes | 1 | 1 |
| After recount | Yes | 1 | 1 |

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. The initial leaders of groups 0 and 2 were members 1 and 3. I moved group 2 once to member 1 and waited for all three views to agree. All three raft-status views agreed on member 1 for both groups before and after all 2 cells. All 24 writers ran on one plain mount for 30 minutes, following the M5 sequence of exclusive create, 4 KiB write, fsync, close, stat and rename. Each used a new directory every 10,000 files and unlinked every second file. The writers completed 611,267 creates and 305,627 unlinks including drain, with no recorded call failures. Each wrote a separate list of retained paths and SHA-256 digests on fstor007 outside the mount.

I detached the mount, stopped the three members normally and relaunched them once with their original stores. I queried the three addresses concurrently every ten seconds with a 600 s overall limit and a 9.75 s per-attempt timeout. After the first all-OK responses and agreement on leadership, I reattached and compared the tree with the union of the 24 lists in both directions. I drew 1,000 distinct names with Python `random.Random(202612315).sample` on the sorted list and checked file length and SHA-256. I independently regenerated every writer digest from the writer ID, sequence number and fill pattern, then checked the readback records against the lists. The second mount detached and all three restarted processes exited normally.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn"
python3 -Bu run.py n5 >n5.log 2>&1
```

```sh
python3 -B report5.py --publish
```
