# L2 · One CREATE and the following RELEASE

**All 10,000 one-writer files kept K1’s six exchanges in the same order, with four median waits near 3 ms and the two delegation queries at 0.097 and 5.312 ms.**

| Writers | Before the probe | Probe | Submit | After the submit’s answer | Whole create | The close that follows |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 0.110 | 0.104 | 3.031 | 2.996 | 6.307 | 17.360 |
| 24 | 1.193 | 0.147 | 3.996 | 5.100 | 11.089 | 24.684 |

Each entry is a median in ms across 10,000 files. The whole CREATE includes the gap between the probe reply and the submit send. Its median was 0.006 ms with one writer and 0.012 ms with 24. Component medians need not sum to the whole.

Tracker samples showed E0 shared cluster holds on both hosts. They establish co-tenancy, without measuring anyone else's load. The plain L1 mount had detached. No other L workload overlapped these timings. K1 also ran beside E0 holds.

## One writer · Requests by type and member

| Where | Request type | Member | Requests per create | Median, ms |
| --- | --- | --- | --- | --- |
| Before probe | INODE_GETATTR | 1 | 1.0000 | 0.092 |
| Probe | CREATE · probe | 1 | 1.0000 | 0.104 |
| Between | SESSION / ESTABLISH | 1 | 0.0001 | 1.264 |
| Between | SESSION / GET | 1 | 0.0001 | 0.118 |
| Between | SESSION / REGISTER | 1 | 0.0001 | 0.729 |
| Submit | CREATE · submit | 1 | 1.0000 | 3.031 |
| After submit | Lease · OPEN + CLEAR_PENDING | 1 | 1.0000 | 2.948 |
| RELEASE | Delegation query | 1 | 2.0000 | 2.024 |
| RELEASE | Delegate · SURRENDER | 1 | 1.0000 | 2.533 |
| RELEASE | Lease · CLOSE | 1 | 1.0000 | 3.136 |

For one writer, every request type and count matched K1, including one GET, REGISTER and ESTABLISH apiece across the whole cell. OPEN + CLEAR_PENDING alone accounted for 98.1% of summed post-submit time. In this run member 1 handled all requests in the table. K1 used member 2 for the six main exchanges. Both groups were led by member 1 throughout L2, whereas K1 had separate leaders. The runs therefore differ in both version and leader placement.

The denominator for counts is 10,000 files, including files that needed no request of that kind. Each median is over the individual requests in its row. A delegation query uses RAFT_MKFS command 112. The other lease and delegation actions use SESSION commands. OPEN and CLEAR_PENDING share a single lease request.

## Each visit in send order

| Visit | Where | Request | Count on devel | Devel median, ms | K1 median, ms |
| --- | --- | --- | --- | --- | --- |
| 1 | Submit | CREATE · submit | 10,000 | 3.031 | 2.978 |
| 2 | After submit | Lease · OPEN + CLEAR_PENDING | 10,000 | 2.948 | 2.810 |
| 3 | RELEASE | Delegation query | 10,000 | 0.097 | 0.102 |
| 4 | RELEASE | Delegate · SURRENDER | 10,000 | 2.533 | 2.744 |
| 5 | RELEASE | Delegation query | 10,000 | 5.312 | 5.996 |
| 6 | RELEASE | Lease · CLOSE | 10,000 | 3.136 | 2.759 |

The six positions start with the submit. Earlier GETATTR, probe and session admission are listed separately above. I checked the K1 order and timing from its retained per-call records. These mount observations count exchanges and time their answers. They do not establish which requests the servers replicated.

## What changed at 24 writers

| Where | Request type | Count in K1 | Count on devel |
| --- | --- | --- | --- |
| After submit | CLIENT_HELLO | 0 | 8 |
| After submit | Delegation query | 0 | 100 |
| Before probe | CLIENT_HELLO | 2 | 31 |
| RELEASE | CLIENT_HELLO | 1 | 4 |
| RELEASE | Lease · CLOSE | 10,000 | 9,997 |

These are the only differences in counts by request type and callback phase across 10,000 files with 24 writers. The 100 extra delegation queries occurred after submit, inside CREATE. There were 9,997 CLOSE requests inside RELEASE callbacks and three more CLOSE requests elsewhere in the mount stream. Without an individual file match I kept those three separate. Type 165 is CLIENT_HELLO in both builds.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the new binaries built from this tree. I used L1's cluster with a new mount and the K1 timing helper compiled against devel. I restricted the helper to the private member ports and this exact mount binary. Only SESSION frames need the subcommand position, so L2 omits that byte for other commands. A barrier started the writers, each with a fresh directory. They divided 10,000 exclusive creates round-robin, with immediate close.

Kernel times run from the mount's FUSE read through the completed reply write. I paired each read and reply by unique ID, checked the worker thread and linked each CREATE result to its RELEASE by node ID. The close column measures the RELEASE handler. The writer's separate `close()` syscall had a median of 0.020 ms with one writer and 0.026 ms with 24. A RELEASE can continue after that syscall returns.

For each callback I matched the sending thread's complete TCP frames by socket and timestamps, from send completion through receipt of the complete answer. Work on other threads stayed separate. I checked that the measured request intervals fit inside their callbacks and that the CREATE intervals match the original writer samples. **NOTRUN** for answer times of 2 RAFT_STATUS sends at mount startup, outside all measured callbacks. The helper did not see their matching replies.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextl/series.py single >nextl/single.log 2>&1
```

The client driver built the timing helper in the private run directory. Only the timed mount received `LD_PRELOAD`. See [paths.md](paths.md) for binaries, frame records, decoded CSVs and invocation details.

```sh
gcc -O2 -std=gnu11 -shared -fPIC -I /home/erbmi1/orcd/scratch/efs/astra-l-build-fstor007-20261231l/include timing.c -ldl -o timing.so
```

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextl
python3 -B decode.py
python3 -B check-intervals.py
python3 -B compare.py
python3 -B report2.py --publish
```
