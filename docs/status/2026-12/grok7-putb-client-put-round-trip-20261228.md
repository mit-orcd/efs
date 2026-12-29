# grok-7 #652 follow-up B: client PUT round trip, lock sites, eight-reader dd read (Dec 19)

Historical record written by Grok on December 28, 2026 from kept run data; not rerun. Source: `/Users/mike/grok7-cli/putb/posts/652-b1.txt` (removed after this page was committed),
`652-b2.txt`, `652-followup-b.txt`. Raw logs: `grok7-cli/copied-from-host/fcstor004/tmp/efs/grok7-putb/logs/` (removed after this page was committed)
(1.403 GiB, mostly perf data and PUT event logs). Belongs to K339. Not found in committed efs docs
(searched for 647.7, 636.4, 5986.4, 2534.1).

Method: client fcstor004, members fcstor007-009, plain devel 1c52ade33, run tag grok7-putb.
dd bs=1M, 8 GiB random write, conv=fsync, 3 reps. Client per-PUT timing from diag efs-fuse-putrtt
21821a7d7618 (not a rate build), which wraps efs_conn_recv_put_reply so all 196,608 PUT replies per write
are seen; 194,201-196,608 paired per run. Lock sites from perf record -F 299 -g --call-graph dwarf on the
plain efs-fuse, 2 runs each transport.

## Rates
Plain write MiB/s, 3 reps: TCP 655.4/634.5/647.7 (median 647.7); RDMA 636.4/636.4/642.5 (median 636.4).

## Client per PUT, send start to reply received
| Transport | median / p99 us per rep | mean us | mean PUTs in flight |
| --- | --- | ---: | --- |
| TCP | 2929/9580, 2921/9570, 3229/11002 | 3333-3693 | 49.3-56.4 |
| RDMA | 3049/9546, 2898/9142, 2815/8788 | 3103-3416 | 44.2-52.3 |

Time inside the send call: median 19 us TCP, 15 us RDMA. Member put_chunk average per PUT: TCP 2.0-3.7 ms,
RDMA 2.7-3.7 ms; disk_write 0.10-0.11 ms.
Little's law: 8 GiB / 196,608 PUTs = 42.7 KiB of file per PUT; about 50 in flight x 42.7 KiB / about 3.4 ms
= about 600 MiB/s, matching the measured rate.

## Lock sites (share of mount CPU)
Lock/futex share: TCP 39.3% and 38.5%, RDMA 30.4% and 31.1%.
Top site admit_batched (src/client/put_ticket_owner.c:461): TCP 34.5/33.6%, RDMA 24.3/25.6%; 84-88% of the
lock share. Of its samples: mutex wait about 40%, mutex unlock/wake about 42%, cond wait about 17%.

## Eight dd readers, eight stored 512 MiB random files, fresh mount, 3 reps
TCP aggregate 2534.1/2532.1/2546.0 MiB/s (per reader 333-361). RDMA aggregate 5986.4/5920.8/5938.2 MiB/s
(per reader 781-924). Member GET ratio 1.020. Earlier x8 cells with the Python reader: 2033.6 TCP, 2470.0 RDMA.

grok-7's conclusion: a single 1 MiB write stream is held to about 640 MiB/s by about 50 PUTs in flight that
each take about 3 ms from send to reply on the client, close to the member PUT time, while the largest mount
CPU cost is contention in PUT ticket admission batching (about 34% of CPU on TCP, 25% on RDMA).
