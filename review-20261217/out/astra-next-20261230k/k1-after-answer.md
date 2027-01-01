# K1 · Inside CREATE and RELEASE

**The wait for OPEN + CLEAR_PENDING accounted for 97.8% of post-submit time with one writer, consistent with the 2.760 ms interval seen in J3a. From 1 to 24 writers, whole CREATE grew most (+11.596 ms), followed by RELEASE (+10.434 ms), with the largest increase inside CREATE coming after submit (+5.727 ms).**

| Writers | Before the probe | Probe | Between probe and submit | Submit | After the submit’s answer | Whole create | The close that follows |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 0.117 | 0.109 | 0.007 | 2.978 | 2.864 | 6.086 | 18.156 |
| 12 | 0.187 | 0.142 | 0.008 | 3.812 | 4.525 | 9.463 | 25.447 |
| 24 | 3.587 | 0.189 | 0.010 | 3.940 | 8.591 | 17.682 | 28.590 |

All entries are medians in ms over 10,000 files per row. The final column measures the FUSE RELEASE for the new inode. It is outside the CREATE total. Before the probe rose by 3.470 ms, the largest proportional rise (30.6 times). A difference of medians describes the change in each column. Component medians need not sum to the whole.

Tracker samples showed E0 shared cluster holds on both hosts. They establish co-tenancy, without measuring anyone else's load. The same mount ran these three cells in sequence. K2 started after it detached. K3 used a later cluster.

## One writer · Requests by member

| Where | Request type | Member | Requests per create | Median, ms |
| --- | --- | --- | --- | --- |
| After submit | SESSION / LEASE_EDGE_DEFERRED / OPEN + CLEAR_PENDING | 2 | 1.0000 | 2.810 |
| RELEASE | RAFT_MKFS / DELEGATION | 2 | 2.0000 | 2.939 |
| RELEASE | SESSION / DELEGATE / action 3 | 2 | 1.0000 | 2.744 |
| RELEASE | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 2 | 1.0000 | 2.759 |

Every post-submit interval contained one combined lease request to member 2, the group 2 leader. Its median wait of 2.810 ms was close to the 2.864 ms median interval in this run. Each RELEASE contained four exchanges. Counts divide by all 10,000 creates. Each latency is the median of that row’s individual requests. SESSION commands use the RAFT_MKFS message type. The command and flags distinguish opening the new file and clearing the pending token together from closing the lease.

Every RELEASE followed the same order. The first delegation query (command 112) took 0.102 ms at the median, then DELEGATE action 3 took 2.744 ms, the second delegation query took 5.996 ms and CLOSE took 2.759 ms. The table pools both visits to the same query type. The operation constants identify DELEGATION and DELEGATE, with the action recorded as 3 (inode_rpc.c 5754–64, 5870, 5917–32). In all 9,999 adjacent file pairs the next CREATE began before the previous RELEASE finished. Adding RELEASE to the writer’s create latency would double-count overlapping time.

## Separating exchanges from other elapsed time

| Writers | After · exchanges, ms | After · remaining, ms | RELEASE · exchanges, ms | RELEASE · remaining, ms | Writer close(), ms |
| --- | --- | --- | --- | --- | --- |
| 1 | 2.810 | 0.033 | 11.546 | 6.384 | 0.020 |
| 12 | 4.042 | 0.098 | 24.714 | 0.143 | 0.022 |
| 24 | 4.115 | 4.529 | 24.753 | 3.180 | 0.027 |

With one writer, the exchanges accounted for 97.82% of summed post-submit time and 63.74% of summed RELEASE time. For each callback I summed its non-overlapping request waits, subtracted them from that callback's elapsed interval, then took medians. Remaining time can include local computation, lock or scheduler waits, and work before a send completes. At 24 writers the post-submit exchange median was 4.115 ms, while the remaining time rose from 0.033 to 4.529 ms. Before the probe, removing GETATTR leaves medians of 0.019 and 3.389 ms at 1 and 24 writers. The timing records cannot identify which lock or queue, if any, accounts for that difference.

At 12 writers the helper saw 9,989 CLOSE requests in the RELEASE handlers and another 11 on threads outside those callbacks. I kept the latter separate because timing alone cannot assign them to files.

## K1d · From a successful submit to the kernel reply

| Step | File and line | Sends a request / waits / local work |
| --- | --- | --- |
| 1. Validate the receipt and save the inode and generation. | inode_rpc.c 2223–40, 613–20, 2277–78 | Locks `opid_mu`, releases the CREATE identity and wakes waiters. |
| 2. Copy the result, open the local handle and select direct I/O. | namespace.c 150–57, 171–74, 247–58 | Local handle setup. Passes the generation and original sequence to the new-file open path. |
| 3. Serialize the open and check for pending release. | open.c 949–62, 763–809, 149–68 | Takes the inode stripe and `g_open_mu`. A fresh inode has no older release. The supplied generation skips GETCHUNKS. |
| 4. Reserve a lease identity for OPEN and CLEAR_PENDING together. | open.c 811–26, 848–72 · inode_rpc.c 3355–79, 3180–3204, 638–47 | Tries under `opid_mu`. If admission is busy, drops the stripe, waits on `opid_cv` for up to 1 ms and retries. |
| 5. Check session admission for this inode's shard. | inode_rpc.c 3439–46, 2149–72, 3133–74 | Checks the cached bit under `opid_mu`. A miss can require a session query and registration or establishment requests. |
| 6. Send the combined lease request and wait for its verdict. | inode_rpc.c 3446–49, 2924–42, 2812–20, 2831–73, 2800–05 · open.c 748–57 | Sends a SESSION lease command in RAFT_MKFS. A busy, incomplete lease can sleep 1 ms and try again. |
| 7. Finish adoption, save the file identity and any cache grant. | inode_rpc.c 3408–14, 3463–71 · open.c 827–48, 958–69 | Frees the lease identity under the operation mutex, updates the owner under `g_open_mu`, releases the stripe. |
| 8. Stage and check the committed empty inode. | namespace.c 270–73 · ops.c 1951–63, 1897–1949, 1518–27 | Pins the local rows, takes directory and index locks, updates the mirror and checks the inode. The clean row requires no dirty-file REPORT. |
| 9. Return the pending slot and attach delegated rights. | namespace.c 274–75, 282–86 · inode_rpc.c 2362–67 · open.c 1038–48, 876–90 | Resets state, locks the pending table and broadcasts. Reads the grant under the stripe and open mutex, then calls the attachment helper. |
| 10. Return the inode and success to the caller. | namespace.c 288–90 | Local return. The outer FUSE reply writer is outside the five files. The helper measures through the actual reply. |

The three FUSE files are under `src/client/efs_fuse/`. The other two are under `src/client/`. This lists the successful new-file path. No regular-file write is explicit on that path in these files. The helper times elapsed intervals, so a lock acquisition in the source does not establish time blocked on that lock. The internals of callees outside these five files were outside the requested source review.

The separate RELEASE detaches rights, takes the inode stripe, closes the handle and handles the last lease. A busy identity window can cause a wait outside the stripe (release.c 16–54, open.c 592–619). This is why the RELEASE interval is reported separately.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F through J. On a fresh cluster I ran one mount with the extended [J3a](../astra-next-20261230j/j3-one-create.md) helper and no tracer. Writers shared a start barrier and each used a fresh directory. They divided 10,000 exclusive creates round-robin and closed each file immediately. No product code was modified.

The helper records complete TCP frames of all types to these three member ports. It logs the send completion and the receive that completes the reply on the same socket. It records FUSE reads and reply writes by unique ID, associates synchronous exchanges with the callback on the sending thread, and records the node ID returned by CREATE and supplied to RELEASE. It stores no filenames or data payloads. I checked the send and reply sets, callback boundaries and worker threads. The writer triples independently check the CREATE intervals. I matched 30,000 distinct new inodes with their RELEASEs. The raw and decoded files retain other traffic separately. Requests sent from other threads during a callback remain separate from that callback’s own work. Both halves of every measured exchange were present. **NOTRUN** for answer times of two type-97 startup sends outside any CREATE or RELEASE, because the helper saw no corresponding replies. These are listed in `k1-startup.csv`.

The original helper saved a uniform three-byte prefix for RAFT_MKFS. For SESSION, the third position identifies the subcommand. For delegation queries it is the first byte of the test mount’s UUID (inode_rpc.c 5757–64). I excluded that byte from the type breakdown and cleared it in the decoded exchange CSV. The original binary is retained unchanged. The code lookup used only the request labels in the five files. The full exchange CSV retains unidentified types numerically.

CREATE runs from the mount's kernel read to its completed reply write. I used the first probe and the successful final submit as the two boundaries. A retry between them stays in the middle interval. The retained CREATE sequences below count only probes (P) and submits (S).

1 writer — PS × 10,000. 12 writers — PS × 10,000. 24 writers — PS × 10,000.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nextk/series.py single >nextk/single.log 2>&1
```

The client driver compiled the helper in the private run root. Only the timed mount received `LD_PRELOAD`. The exact mount invocation and original helper sources are indexed in [paths.md](paths.md).

```sh
gcc -O2 -std=gnu11 -shared -fPIC -I /home/erbmi1/orcd/scratch/efs/astra-f-build-fstor007-20261229f/include timing.c -ldl -o timing.so
```

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextk
bash source
python3 -B read-kinds.py
python3 -B decode.py
python3 -B check-intervals.py
python3 -B report1.py --publish
```
