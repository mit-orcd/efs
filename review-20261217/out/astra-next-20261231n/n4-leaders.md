# N4 · Four mounts with one or two leaders

**Two leaders lowered throughput by 34.3% and added 57.43 ms to the median delegation request inside a FUSE callback, 1.01 ms to create submit, 0.54 ms to probe and 0.52–0.55 ms to surrender, open and close. Member 1 used more than one CPU with either placement, and member 2 also exceeded one CPU when it led group 2.**

| Leaders | Total creates/s | Request type sent | Requests/create | Median ms | p99 ms | Median change ms vs one |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 4,059.88 | CLIENT_HELLO | 0.0026500 | 0.8917 | 14.1838 | +0.0000 |
| 1 | 4,059.88 | CREATE_RETAINED / probe | 1.0000000 | 0.3430 | 2.3418 | +0.0000 |
| 1 | 4,059.88 | CREATE_RETAINED / submit | 1.0000000 | 4.3948 | 11.7971 | +0.0000 |
| 1 | 4,059.88 | INODE_GETATTR | 1.0000000 | 0.3571 | 1.7329 | +0.0000 |
| 1 | 4,059.88 | INODE_LOOKUP | 1.0000000 | 0.3885 | 1.6897 | +0.0000 |
| 1 | 4,059.88 | MEMBERSHIP_READ | 0.0010625 | 0.0716 | 0.1519 | +0.0000 |
| 1 | 4,059.88 | RAFT_MKFS / DELEGATION | 2.7036875 | 8.3943 | 19.8290 | +0.0000 |
| 1 | 4,059.88 | RAFT_MKFS / DELEGATION_NEXT | 0.0022000 | 900.5104 | 902.4166 | +0.0000 |
| 1 | 4,059.88 | SESSION / COLLECT | 0.0005750 | 1.0572 | 1.7494 | +0.0000 |
| 1 | 4,059.88 | SESSION / DELEGATE / SURRENDER | 1.0000000 | 4.4523 | 11.4631 | +0.0000 |
| 1 | 4,059.88 | SESSION / ESTABLISH | 0.0003000 | 2.5516 | 4.3529 | +0.0000 |
| 1 | 4,059.88 | SESSION / GET | 0.0038000 | 0.0917 | 0.2956 | +0.0000 |
| 1 | 4,059.88 | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 1.0000000 | 4.4483 | 11.3119 | +0.0000 |
| 1 | 4,059.88 | SESSION / LEASE_EDGE_DEFERRED / OPEN + CLEAR_PENDING | 1.0000000 | 4.3003 | 11.2326 | +0.0000 |
| 1 | 4,059.88 | SESSION / REGISTER | 0.0003000 | 2.6412 | 4.3460 | +0.0000 |
| 1 | 4,059.88 | SESSION / REGISTER_ESTABLISH | 0.0003000 | 2.6993 | 4.3055 | +0.0000 |
| 2 | 2,666.22 | CLIENT_HELLO | 0.0063000 | 0.1543 | 17.1372 | -0.7373 |
| 2 | 2,666.22 | CREATE_RETAINED / probe | 1.0000000 | 0.8815 | 4.1964 | +0.5385 |
| 2 | 2,666.22 | CREATE_RETAINED / submit | 1.0000000 | 5.4071 | 14.5193 | +1.0123 |
| 2 | 2,666.22 | INODE_GETATTR | 1.0000000 | 0.3138 | 3.4523 | -0.0433 |
| 2 | 2,666.22 | INODE_LOOKUP | 1.0000000 | 0.5322 | 4.2796 | +0.1437 |
| 2 | 2,666.22 | MEMBERSHIP_READ | 0.0015750 | 0.0749 | 0.2531 | +0.0033 |
| 2 | 2,666.22 | RAFT_MKFS / DELEGATION | 2.1895500 | 63.3499 | 150.5343 | +54.9556 |
| 2 | 2,666.22 | RAFT_MKFS / DELEGATION_NEXT | 0.0034000 | 900.6672 | 903.8340 | +0.1568 |
| 2 | 2,666.22 | SESSION / COLLECT | 0.0005875 | 1.4627 | 4.2250 | +0.4055 |
| 2 | 2,666.22 | SESSION / DELEGATE / SURRENDER | 1.0000000 | 4.9773 | 13.9182 | +0.5250 |
| 2 | 2,666.22 | SESSION / ESTABLISH | 0.0003000 | 5.8322 | 7.9988 | +3.2806 |
| 2 | 2,666.22 | SESSION / GET | 0.0038000 | 0.0971 | 0.6978 | +0.0055 |
| 2 | 2,666.22 | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 1.0000000 | 4.9636 | 13.9212 | +0.5153 |
| 2 | 2,666.22 | SESSION / LEASE_EDGE_DEFERRED / OPEN + CLEAR_PENDING | 1.0000000 | 4.8523 | 12.9214 | +0.5519 |
| 2 | 2,666.22 | SESSION / REGISTER | 0.0003000 | 3.1121 | 4.1073 | +0.4709 |
| 2 | 2,666.22 | SESSION / REGISTER_ESTABLISH | 0.0003000 | 2.9868 | 5.5287 | +0.2875 |

Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. This table pools every completed exchange in the window, including work outside callbacks. A positive change denotes a slower median with two leaders. The counts behind the rates and the callback-only and other traffic are in `pooled.csv`, `linked.csv` and `outside.csv`, respectively.

## CPU during the writers

| Leaders | Sample | Member 1 CPU % | Member 2 CPU % | Member 3 CPU % |
| --- | --- | --- | --- | --- |
| 1 | 1 | 320.0 | 46.7 | 46.7 |
| 1 | 2 | 281.2 | 50.0 | 50.0 |
| 1 | 3 | 231.2 | 56.2 | 50.0 |
| 1 | 4 | 306.7 | 46.7 | 46.7 |
| 1 | 5 | NOTRUN · writers finished | NOTRUN · writers finished | NOTRUN · writers finished |
| 1 | Active mean | 284.77 | 49.90 | 48.35 |
| 2 | 1 | 173.3 | 173.3 | 40.0 |
| 2 | 2 | 166.7 | 186.7 | 60.0 |
| 2 | 3 | 162.5 | 175.0 | 50.0 |
| 2 | 4 | 180.0 | 160.0 | 53.3 |
| 2 | 5 | 160.0 | 146.7 | 53.3 |
| 2 | Active mean | 168.50 | 168.34 | 51.32 |

All ten snapshots were saved. The fifth single-leader sample started at 20.054 s, after the writers exited. It read 0.0% on each member during drain. Its in-workload values are NOTRUN because the 80,000 creates finished in 19.705 s. The means above use four and five active samples. The two-leader cell took 30.005 s.

## Interpreting the request times

Each cell produced 160,000 RAFT_MKFS / DELEGATION requests from RELEASE, two per create. With one leader all went to member 1. With two leaders 80,000 went to each leader. Including the few from CREATE, callback medians were 9.0183 and 66.4517 ms. Another 56,020 and 14,829 delegation requests respectively ran outside callbacks. Their inclusion changes the pooled medians to 8.39 and 63.35 ms. DELEGATION_NEXT is a separate background poll. RELEASE can continue after the caller closes the file. Concurrent and deferred waits therefore cannot be added to reconstruct call time.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. The initial leaders of groups 0 and 2 were members 1 and 2. I moved group 2 once to member 1 and waited for all three views to agree. The first cell had both groups on member 1. I moved group 2 once to member 2 for the second cell with `efs-mgmt raft-step-down 10.1.223.66:24300 2 2`. All three members agreed on the requested placement and unchanged terms at both ends of each cell.

A preparation mount created separate directories for each writer and detached. Each cell then used four fresh helper mounts with 12 writers apiece, creating 20,000 empty files per mount by exclusive open and close. Total rate divides 80,000 by the interval from first open start to last close return. The start spread was under 0.04 ms. Helper windows include 1.5 s after the workers for late replies. Every in-window send had a matching answer. The helper matches descriptor and send timestamp, then uses FUSE ID, thread and interval for the callback subset. The medians and nearest-rank p99 values pool delays across mounts and members. Process CPU comes from five separate `top -b -n 1 -p 1962553,1962584,1962585` snapshots on a five-second schedule per cell.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextn"
python3 -Bu run.py n4 >n4.log 2>&1
```

```sh
python3 -B report4.py --publish
```
