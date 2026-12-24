# K527 under a crowded upload stream, two mounts: the run says nothing (Dec 23)

Verdict: NOTRUN for the question asked. No round reached half of a ticket stream (2,048), so the K531 trial's rule
was never taken (`efs_client_put_stream_crowded()`: 360,000 calls, 0 true, in its one round). Whether the trial widens
K527 is not answered. Gate: 1.0.1, the K531 trial.

## Arms
devel `f0aa06f2bd`; trial `claude/k531-bounded` `0161371fef`; join = the trial merged onto `claude/k501-on-join`
`d6ce3ac75d` (no conflict; tree of `git merge-tree --write-tree d6ce3ac75d 0161371fef`). All three built, with the
release-site print of `11e9920b4b` and `scripts/evidence/k527/peak.py`. The join arm ran no round.

## The cell
`scripts/evidence/k527/k527_cell.py`, a variant of K501's "alone" arm, not `tests/test_k501_mounted.py` itself: three
members and three mounts on one host. A writes X at [4096, 8192) of a 1 MiB file once, then rewrites [8192, 1 MiB)
and reads the file; B opens it, writes Z over X's range, fsync()s; a third mount must read Z. K501's REPORT hold did
not engage on devel ("no background REPORT of X was held"), so the window was not forced.

## Peaks of one stream (live tickets, sampled each 100 ms or less often)

| Host, transport | Load | Peak |
|---|---|---|
| node9900, TCP loopback | 1 writer as the cell, 40 s | 506 |
| node9900, TCP loopback | 1 writer, whole 1 MiB (not judged), 90 s, three rounds | 445, 424, 653 |
| fcstor003, TCP loopback | 1 writer, whole 1 MiB (not judged), 90 s | 1,744 |
| fcstor003, TCP loopback | devel, 1 writer as the cell, 180 s and 8 writes of B | 876 |
| fcstor003, TCP loopback | trial, the same (a second devel run beside it) | 488 |
| fcstor003, TCP loopback | devel, 4 writers, 60 s | 861 |
| fcstor003, RDMA | devel, 1 writer / 4 writers, 60 s | 584 / 436 |

## Seen
- Every judged read of the third mount held B's bytes: devel 15 of 15, trial 8 of 8. None of them was in a crowded
  stream.
- In the six kept mount logs on fcstor003 the only EIO replies are `ll_read_body` (7 to 22 a run; A's own reader, as
  K473); no `flush` or `fsync` EIO, no unmount data loss.
- Not measured as asked: objects of one part outstanding per 1,000 write(); only the peak above.

The K531 run that does fill the stream has its members on one host and the client on another, over RDMA
(`k531-bounded-20261223.md`, 4 of 6 rounds on devel). This cell's check would have to run on that pair.
It was not run there: the form of the K531 fix is still being decided (the bound, or a REPORT when the stream is
half full), and this check is worth running only on the form that lands.

## Reproduce
On an fcstor mount host after `checkout.sh`, with the source in the shared repo and these files plus
`k473_streamdump.patch` (as `dbg.patch`) in `~/orcd/scratch/efs/k527`: `bash scripts/evidence/k527/fc.sh build`, `bash scripts/evidence/k527/rcal.sh` (RDMA),
`bash scripts/evidence/k527/fcrun.sh` (rounds). Stores `/data1/05/k527-bca85` (fcstor003), `/data1/efs/runs/k527` (node9900), mounts under
the host's mount root; both kept, nothing deleted.
