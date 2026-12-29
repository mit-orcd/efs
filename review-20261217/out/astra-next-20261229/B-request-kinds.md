# B · Rename and append requests on EFS 1.0.1

The ten recurring rename requests were six lookups, three attribute reads and one rename. On append, the wait for `EFS_MSG_INODE_APPEND` accounted for **67.64%** of time inside the writes. The growing-offset comparison issued no append reservation.

## B1 · Frame layout and fresh-mount renames

At `156e831bb7bd`, the fixed TCP header is **5 bytes**. Bytes 0–3 are a network-order unsigned length L covering the type and payload. Byte 4 is the one-byte request kind. Total wire size is 4 + L. The kind comes from `enum efs_msg_type` in `include/efs/protocol.h` lines 14–16 and 48–324. `src/common/protocol.c` lines 92–124 put the header first in the I/O vector. Lines 19–67 use `sendmsg` or `writev` and advance the vector after a short send. Lines 179–250 read the reply length, type and remaining body.

The setup mount created 100 empty sources in one new directory. The measurement used a fresh mount without listing the directory. Each rename used a distinct absent destination. Final names were checked after detaching.

| Position in rename | Request kind × count | Port | Bytes sent | Median wait, ms |
|---:|---|---|---:|---:|
| 1 | `EFS_MSG_INODE_LOOKUP` × 100 | 24260 | 277 | 0.175000 |
| 2 | `EFS_MSG_INODE_LOOKUP` × 100 | 24260 | 277 | 0.165000 |
| 3 | `EFS_MSG_INODE_LOOKUP` × 100 | 24260 | 277 | 0.168000 |
| 4 | `EFS_MSG_INODE_LOOKUP` × 100 | 24260 | 277 | 0.166000 |
| 5 | `EFS_MSG_INODE_GETATTR` × 100 | 24260 | 21 | 0.163000 |
| 6 | `EFS_MSG_INODE_LOOKUP` × 100 | 24260 | 277 | 0.163000 |
| 7 | `EFS_MSG_INODE_GETATTR` × 100 | 24260 | 21 | 0.157000 |
| 8 | `EFS_MSG_INODE_LOOKUP` × 100 | 24260 | 277 | 0.156500 |
| 9 | `EFS_MSG_INODE_RENAME_AT` × 100 | 24260 | 617 | 4.204500 |
| 10 | `EFS_MSG_INODE_GETATTR` × 99 | 24260 | 21 | 0.163000 |
| 10 | `EFS_MSG_CLIENT_HELLO` × 1 | 24260 | 29 | 3.319000 |
| 11 | `EFS_MSG_INODE_GETATTR` × 1 | 24260 | 21 | 0.181000 |
| 12 | `EFS_MSG_MEMBERSHIP_READ` × 1 | 24260 | 5 | 0.169000 |

100 renames took 0.651344 s inside the calls, averaging 6.513440 ms. 1,002 requests started inside those windows, with 1,002 complete paired answers. 0 other requests began outside the measured calls.
99 of 100 renames contained exactly ten requests. Rename 77 also included `EFS_MSG_CLIENT_HELLO` and `EFS_MSG_MEMBERSHIP_READ`. Its final attribute read was at position 11. The 100 rename requests themselves all occupied position 9.

One reply completed after the corresponding application call returned.

## B2 · 200 appends of 4 KiB

Every write sent one 73-byte `EFS_MSG_INODE_APPEND` to 24260. Its complete reply took **11.0155 ms at the median** across all positions. It was first 192 times. Of the 200 write windows, 189 contained exactly one observed request. All mount threads are included below, so background work can appear in the same windows.

For the nonempty `EFS_MSG_RAFT_MKFS` frames here and in B4, the name identifies a reused protocol kind. The header also defines it for group submissions and reads (`include/efs/protocol.h:147–158`). The kind alone does not identify the subcommand.

| Position in write | Request kind × count | Port | Bytes sent | Median wait, ms | Share inside writes |
|---:|---|---|---:|---:|---:|
| 1 | `EFS_MSG_INODE_APPEND` × 192 | 24260 | 73 | 11.005500 | 63.58218% |
| 1 | `EFS_MSG_INODE_GETCHUNKS` × 6 | 24260 | 37 | 0.202000 | 0.05194% |
| 1 | `EFS_MSG_RAFT_MKFS` × 1 | 24260 | 28 | 0.271000 | 0.01110% |
| 1 | `EFS_MSG_MEMBERSHIP_READ` × 1 | 24260 | 5 | 0.183000 | 0.00750% |
| 2 | `EFS_MSG_RAFT_MKFS` × 8 | 24260 | 28 × 5, 51 × 2, 159 × 1 | 0.166000 (7/8 timed) | 0.16759% (partial) |
| 2 | `EFS_MSG_INODE_APPEND` × 1 | 24260 | 73 | 0.922000 | 0.03777% |
| 2 | `EFS_MSG_CLIENT_HELLO` × 1 | 24260 | 29 | 3.032000 | 0.12420% |
| 2 | `EFS_MSG_MEMBERSHIP_READ` × 1 | 24261 | 5 | 0.264000 | 0.01081% |
| 3 | `EFS_MSG_RAFT_MKFS` × 7 | 24260 × 5, 24262 × 2 | 32 × 5, 51 × 2 | 1.763000 (6/7 timed) | 0.42508% (partial) |
| 3 | `EFS_MSG_PUT_CHUNK` × 1 | 24261 | 65701 | 5.992000 | 0.24544% |
| 3 | `EFS_MSG_INODE_APPEND` × 1 | 24260 | 73 | 9.837000 | 0.40294% |
| 4 | `EFS_MSG_RAFT_MKFS` × 5 | 24260 × 3, 24262 × 2 | 32 × 3, 159 × 2 | 1.434000 | 0.25437% |
| 4 | `EFS_MSG_PUT_CHUNK` × 1 | 24262 | 65701 | 3.731000 | 0.15283% |
| 5 | `EFS_MSG_RAFT_MKFS` × 3 | 24262 | 32 × 1, 159 × 2 | 1.495000 | 0.19047% |
| 5 | `EFS_MSG_PUT_CHUNK` × 2 | 24260 × 1, 24262 × 1 | 65701 | 1.168500 | 0.09573% |
| 5 | `EFS_MSG_CLIENT_HELLO` × 1 | 24262 | 29 | 3.535000 | 0.14480% |
| 6 | `EFS_MSG_PUT_CHUNK` × 4 | 24260 × 3, 24261 × 1 | 65701 | 0.861500 | 0.13558% |
| 6 | `EFS_MSG_REPORT_CHUNKS` × 1 | 24260 | 417 | 9.127000 | 0.37386% |
| 6 | `EFS_MSG_RAFT_MKFS` × 1 | 24262 | 159 | 1.356000 | 0.05554% |
| 7 | `EFS_MSG_PUT_CHUNK` × 5 | 24261 × 3, 24262 × 2 | 65701 | 0.580000 | 0.12231% |
| 7 | `EFS_MSG_RAFT_MKFS` × 1 | 24260 | 161 | 2.604000 | 0.10666% |
| 8 | `EFS_MSG_PUT_CHUNK` × 4 | 24260 × 2, 24262 × 2 | 65701 | 0.659500 | 0.11858% |
| 8 | `EFS_MSG_RAFT_MKFS` × 1 | 24260 | 28 | 0.336000 | 0.01376% |
| 8 | `EFS_MSG_REPORT_CHUNKS` × 1 | 24260 | 417 | 13.444000 | 0.55069% |
| 9 | `EFS_MSG_REPORT_CHUNKS` × 3 | 24260 | 417 | 14.696000 | 1.75485% |
| 9 | `EFS_MSG_RAFT_MKFS` × 2 | 24260 | 56 × 1, 161 × 1 | 1.640500 | 0.13440% |
| 9 | `EFS_MSG_PUT_CHUNK` × 1 | 24261 | 65701 | 0.697000 | 0.02855% |
| 10 | `EFS_MSG_RAFT_MKFS` × 5 | 24260 × 3, 24262 × 2 | 28 × 2, 161 × 3 | 2.037000 | 0.32847% |
| 10 | `EFS_MSG_REPORT_CHUNKS` × 1 | 24260 | 417 | 15.022000 | 0.61533% |
| 11 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 5, 24262 × 1 | 28 × 4, 56 × 1, 161 × 1 | 0.337500 | 0.18814% |
| 12 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 × 3, 56 × 3 | 0.567500 | 0.12756% |
| 13 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 × 5, 56 × 1 | 0.182500 | 0.06673% |
| 14 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.165000 | 0.04002% |
| 15 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.153500 | 0.03863% |
| 16 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 5, 24262 × 1 | 28 × 5, 56 × 1 | 0.148500 | 0.07775% |
| 17 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147500 | 0.03842% |
| 18 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.151000 | 0.03826% |
| 19 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146500 | 0.03789% |
| 20 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146500 | 0.03826% |
| 21 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.149000 | 0.03830% |
| 22 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.154500 | 0.03826% |
| 23 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146500 | 0.03809% |
| 24 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146000 | 0.03834% |
| 25 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 5, 24262 × 1 | 28 × 5, 56 × 1 | 0.146500 | 0.06447% |
| 26 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 4, 24262 × 2 | 28 × 4, 56 × 2 | 0.179500 | 0.09425% |
| 27 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 4, 24262 × 2 | 28 × 4, 56 × 2 | 0.192000 | 0.09425% |
| 28 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.153000 | 0.03891% |
| 29 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.152500 | 0.03883% |
| 30 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.152000 | 0.03859% |
| 31 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147500 | 0.03768% |
| 32 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.149000 | 0.03818% |
| 33 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146000 | 0.03768% |
| 34 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146000 | 0.03797% |
| 35 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.143500 | 0.03740% |
| 36 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147000 | 0.03781% |
| 37 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.150000 | 0.03814% |
| 38 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147000 | 0.03768% |
| 39 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.149000 | 0.03793% |
| 40 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 × 5, 56 × 1 | 0.152000 | 0.06439% |
| 41 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 × 4, 56 × 2 | 0.174500 | 0.08991% |
| 42 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 × 5, 56 × 1 | 0.157000 | 0.06460% |
| 43 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.154500 | 0.03875% |
| 44 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.151000 | 0.03830% |
| 45 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.148000 | 0.03777% |
| 46 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.148500 | 0.03773% |
| 47 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147000 | 0.03777% |
| 48 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.152000 | 0.03793% |
| 49 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.151500 | 0.03822% |
| 50 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146500 | 0.03728% |
| 51 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.152000 | 0.03801% |
| 52 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.149000 | 0.03797% |
| 53 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147500 | 0.03801% |
| 54 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 5, 24262 × 1 | 28 × 5, 56 × 1 | 0.148500 | 0.06386% |
| 55 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 5, 24262 × 1 | 28 × 5, 56 × 1 | 0.161500 | 0.06152% |
| 56 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 × 5, 24262 × 1 | 28 × 5, 56 × 1 | 0.157500 | 0.06533% |
| 57 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147000 | 0.04022% |
| 58 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.152000 | 0.03855% |
| 59 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.148000 | 0.03777% |
| 60 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.157000 | 0.03912% |
| 61 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146500 | 0.03793% |
| 62 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.148500 | 0.03826% |
| 63 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.149000 | 0.03773% |
| 64 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.145000 | 0.03773% |
| 65 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.151500 | 0.03801% |
| 66 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.148000 | 0.03842% |
| 67 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.148000 | 0.03736% |
| 68 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.146000 | 0.03728% |
| 69 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 × 5, 56 × 1 | 0.147500 | 0.06341% |
| 70 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.147000 | 0.03744% |
| 71 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 × 5, 56 × 1 | 0.156000 | 0.06398% |
| 72 | `EFS_MSG_RAFT_MKFS` × 6 | 24260 | 28 | 0.155500 | 0.03887% |
| 73 | `EFS_MSG_RAFT_MKFS` × 5 | 24260 | 28 | 0.144000 | 0.03175% |
| 73 | `EFS_MSG_INODE_APPEND` × 1 | 24260 | 73 | 7.165000 | 0.29349% |
| 74 | `EFS_MSG_RAFT_MKFS` × 5 | 24260 | 28 | 0.149000 | 0.03195% |
| 75 | `EFS_MSG_RAFT_MKFS` × 5 | 24260 | 28 | 0.156000 | 0.03236% |
| 76 | `EFS_MSG_RAFT_MKFS` × 5 | 24260 | 28 | 0.147000 | 0.03195% |
| 77 | `EFS_MSG_RAFT_MKFS` × 5 | 24260 | 28 | 0.146000 | 0.03211% |
| 78 | `EFS_MSG_RAFT_MKFS` × 3 | 24260 | 28 | 0.169000 | 0.02028% |
| 78 | `EFS_MSG_INODE_APPEND` × 2 | 24260 | 73 | 16.675000 | 1.36608% |
| 79 | `EFS_MSG_INODE_APPEND` × 2 | 24260 | 73 | 15.955000 | 1.30710% |
| 79 | `EFS_MSG_RAFT_MKFS` × 1 | 24260 | 28 | 0.181000 | 0.00741% |
| 80 | `EFS_MSG_RAFT_MKFS` × 1 | 24260 | 28 | 0.184000 | 0.00754% |
| 81 | `EFS_MSG_INODE_APPEND` × 1 | 24260 | 73 | 15.819000 | 0.64798% |

200 writes took 2.441291 s inside the calls, averaging 12.206454 ms. 670 requests started inside those windows, with 668 complete paired answers. 65 other requests began outside the measured calls.

The largest measured share by kind and port came from `EFS_MSG_INODE_APPEND` on port 24260. Its 200 paired waits had a median of 11.015500 ms and covered 67.6375% of the time in the writes after merging overlaps. 200 started on the thread that issued the one observed `/dev/fuse` reply for the write.

2 replies completed after the corresponding application call returned.

Individual waits are **NOTRUN** for two `EFS_MSG_RAFT_MKFS` requests at positions 2 and 3 of write 145. Neither socket had a complete subsequent reply in the trace. Both partial rows use only measured pairs.

## B3 · Receiving member during a separate 200-append run

B2 selected member 1 on port 24260 by the largest union of wait intervals for one kind and port within the writes. The separate workload completed 200 appends in 2.845623 s inside the calls. The member sent 200 complete `EFS_MSG_INODE_APPEND_REPLY` frames to the mount host during the trace.

| pwrite64 calls per write | fdatasync calls per write | Median s in one fdatasync | s in fdatasync per write | sendmsg to peer ports per write |
|---:|---:|---:|---:|---:|
| 12.9000 | 12.8000 | 0.000696000 for 2,558 returns · full median NOTRUN | 0.008406100 for recorded durations · full total NOTRUN | 1.0800 |

Member 1 on TCP 24260 ran under `strace -f -T -ttt -yy -x -s 5` with the six calls listed in `b3.strace.json`. An independent count of syscall entries found 2,580 `pwrite64` calls and 2,560 `fdatasync` calls. Two syncs were in flight at tracer detachment. One record ended in `<detached ...>` and the other had an entry without a return. Their durations are unavailable. The 2,558 timed returns summed to 1.681220 s. The table uses those durations only. It supersedes the provisional server summary, which counted only completed calls. These are elapsed syscall durations across all threads. Background work is included. Each per-write column divides its observed total by 200.

Outbound `sendmsg` calls to the other two listening ports were 2 to 24261 and 214 to 24262. The count excludes 0 calls to the test client and 0 calls on same-host accepted sockets whose ephemeral peer ports do not identify a particular member.

## B4 · 200 positional writes of 4 KiB at growing offsets

There were no `EFS_MSG_INODE_APPEND` frames. The other 65 requests outside the write windows used `EFS_MSG_RAFT_MKFS`. The figures below exclude the later `fsync` and close, so they do not measure the full cost of persistence.

| Position in write | Request kind × count | Port | Bytes sent | Median wait, ms | Share inside writes |
|---:|---|---|---:|---:|---:|
| 1 | `EFS_MSG_RAFT_MKFS` × 1 | 24260 | 28 | 0.289000 | 1.16293% |
| 1 | `EFS_MSG_REPORT_CHUNKS` × 1 | 24260 | 113 | 0.198000 | 0.24475% |

200 writes took 0.024851 s inside the calls, averaging 0.124255 ms. 2 requests started inside those windows, with 2 complete paired answers. 65 other requests began outside the measured calls.
198 of 200 writes contained no request start.

One `EFS_MSG_RAFT_MKFS` wait lasted 0.289 ms and overlapped 1.1629% of the time inside writes.

One reply completed after the corresponding application call returned.

## Timing and scope

The B1, B2 and B4 mounts ran under `strace -f -yy -x -s 64 -ttt -T` with `sendmsg`, `sendto`, `writev`, `write`, `recvfrom`, `recvmsg`, `readv`, `read` and `close` selected. Each writer recorded the entry and return of the call in realtime nanoseconds. A position orders the first send of each TCP frame by entry time across all mount threads inside that operation. Ties use trace order. Only the three private service ports count. The trace can contain background requests. A shared time window alone does not show that the writer blocked on every request.

Wait time runs from the return of the last send to the return of the receive completing the reply on that socket. Pairing checks both frame lengths, the expected reply kind and socket order. A share sums measured waits at that position and kind clipped to their individual write windows, divided by the time inside all 200 writes. Concurrent waits can overlap, so shares across rows need not sum to 100%. Timings include tracing overhead. The writer used a new exclusive file on each mount. The file open preceded attachment and `fsync` and close followed detachment.

Counts following × denote occurrences. Port and size counts are separate distributions. The retained request TSV gives the exact pairing for every event. A position absent from an operation has no entry for that operation.

## Run and retained evidence

[Board #859](http://127.0.0.1:8765/ui/board/859) · K275 and K627 · login `erbmi1` · private TCP ports 24260–24262 for three members and 24263 for coordination. The hosts were shared. Both hosts checked the release 1.0.1 manifest in `/home/erbmi1/orcd/scratch/efs/M1-20261228/verified/`. The tested revision was `156e831bb7bdf2d3337ff3c8cca1f2d0e9835943`.

- `fcstor012:/data1/11/astra-B-20261229/` contains `n1/`, `n2/`, `n3/`, server logs and `b3.strace`.
- `fstor007:/data1/efs/runs/astra-B-20261229/` contains `b1.strace`, `b2.strace`, `b4.strace`, the corresponding `*.requests.tsv`, `*.summary.json`, all four `*.windows.json` files, mount logs, `b-client.md`, `b-client.json` and the final report.
- `fstor007:/data1/efs/runs/astra-B-20261229/member/` contains the copied `b3.strace`, `b3.monitor.json`, `b3-server.json` and `b3-server.md`. The `*.strace.json` files preserve the trace commands and `*.strace.err` holds tracer diagnostics. Both run roots retain `cluster.py`, `session.py` and `btest.py`.
- `fstor007:/data1/efs/mounts/astra-B-20261229-prepare`
- `fstor007:/data1/efs/mounts/astra-B-20261229-b1`
- `fstor007:/data1/efs/mounts/astra-B-20261229-b2`
- `fstor007:/data1/efs/mounts/astra-B-20261229-b3`
- `fstor007:/data1/efs/mounts/astra-B-20261229-b4`
