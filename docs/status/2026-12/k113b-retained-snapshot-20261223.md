# K113 b production-window snapshot import on node9900

## Result

**PASS for the production-window workload.** The screen recorded exit
code 0. The exact count of import-active refusals remains unknown.

## Environment

Thread #757, reply 5146 authorized node9900 with a shared cluster checkout.
The tracker granted it at 16:29 UTC and listed K475's w159 timing and
slow-import work as the initial co-tenant. At handoff, the tracker also
showed K505 count (K423 fix session, joined at 17:03 UTC) and K475
test-long and status scripts (hold updated at 17:17 UTC). Treat elapsed
times as indicative.
All three members and the workload mount reported hardware RDMA on mlx5_0.
The three private members bind the tracker IPv4 address 172.16.99.0, in
the range 25770–25789. The host had 2.4 TiB free on /data1 at preflight.

The tested source is devel `1a38610f5bdd4e4e212a104a27a10fcad05a81a5`
at checkout. The verification archive is
`b17730fed9df1cf57898fdfd58424f9b208f5796`. Its additional files only change
test fixture routing, unmount flags and evidence retention. The private
build uses the installed pinned libfuse 3.18.3. Local checks passed for
Bash syntax, Python parsing, the assigned address, and the default and
evidence-specific fixture paths.

## Reproduction

Run in a logged screen after a tracker-granted cluster checkout on
node9900. Extract the verification Git archive into the path below.
The screen socket directory is under the same private scratch tree.

```sh
tree="$HOME/orcd/scratch/efs/k113b-757-01a2a398-n9900/tree"
bash "$tree/scripts/evidence/k113/k113b_retained.sh" "$tree" \
  k113b-757-01a2a398-n9900 \
  1a38610f5bdd4e4e212a104a27a10fcad05a81a5 \
  b17730fed9df1cf57898fdfd58424f9b208f5796 \
  25770-25789
```

The existing K22 production driver sets the snapshot window to its
512 MiB default. The workload uses POSIX file creates, writes, closes
and bounded-ring unlink, plus four concurrent metadata benchmark workers.
The test stops member 3 and resumes it after each group's leader has
advanced its snapshot four times past member 3's match index. It checks
installation and catch-up, drains the load, reads and compares the tracked
files through the recovered member, and creates and reads 30 more files.
The existing production driver provides the original stop, catch-up and
drain deadlines. The workload ran from 16:33:31 to 17:25:05 UTC (51 min 34 s). Before the stall the
warm RSS was 93,768 KiB, with the test bound at 805,592 KiB.

The stock import-active path returns `EFS_ERR_AGAIN` without an explicit
log line. A received offset-zero offer is not on its own evidence of a
refusal. Treat an unobservable refusal count as unknown.

## POSIX and Raft results

- Both groups advanced four times past the stopped member's match index.
  The harness signalled member 3 to resume at workload elapsed 2,940 s.
- First snapshot installation was observed 71 s after resume. Member 3
  caught up to the sustained write workload at 147 s after resume and had
  applied every commit when first sampled after the load stopped.
- The verification client read back 894 files byte-exact through member 3.
  This includes 30 new files written and read through its recovered mount.
  The harness reported success and returned 0.
- Member 3's sampled peak RSS was 443,092 KiB, under the bound of
  805,592 KiB. The stall-end member logs had 7,876,731,579 B (n1),
  7,782,785,979 B (n2), and 93,985,508 B (n3). Between the first and
  last stall samples (t=32 to 2,940 s), n1 grew by 7,777,509,433 B
  (160.5 MB/min) and n2 by 7,681,143,644 B (158.5 MB/min). Member 3's
  log size was constant while it was stopped. Final member log sizes were
  8,187,500,800 B, 8,090,955,134 B and 451,553,546 B respectively.
- The private screen ended. Post-run checks found no mount or daemon
  for this run. The normal unmount path was used and the tracker
  confirmed the release of this session’s node9900 hold.

## Images written

The members logged 16 completed exports, eight per group. Rows are
individual on-disk image exports. Both live members exported images.

| Group | Member | Included index | Bytes | Export ms | Completion UTC |
| --- | --- | --- | --- | --- | --- |
| 0 | n1 | 5510618 | 995888522 | 2990 | 16:44:47.006Z |
| 0 | n2 | 5510618 | 995888522 | 3000 | 16:44:48.450Z |
| 0 | n1 | 10845901 | 1958686902 | 6205 | 16:57:09.535Z |
| 0 | n2 | 10845901 | 1958686902 | 6215 | 16:57:08.869Z |
| 0 | n1 | 15927629 | 2874645118 | 9865 | 17:10:18.571Z |
| 0 | n2 | 15927635 | 2874646275 | 9560 | 17:10:18.811Z |
| 0 | n1 | 20826557 | 3758444099 | 13834 | 17:22:44.218Z |
| 0 | n2 | 20826557 | 3758444099 | 13672 | 17:22:43.467Z |
| 2 | n1 | 5460422 | 999817790 | 3053 | 16:44:54.341Z |
| 2 | n2 | 5460422 | 999817790 | 3264 | 16:44:53.680Z |
| 2 | n1 | 10691392 | 1942205279 | 6216 | 16:56:56.682Z |
| 2 | n2 | 10691392 | 1942205279 | 6435 | 16:56:55.245Z |
| 2 | n1 | 15677869 | 2840911002 | 9431 | 17:09:46.455Z |
| 2 | n2 | 15677869 | 2840911002 | 9562 | 17:09:46.380Z |
| 2 | n1 | 20499363 | 3709479826 | 13253 | 17:21:54.962Z |
| 2 | n2 | 20499363 | 3709479826 | 13092 | 17:21:54.204Z |

## Member 3 imports

Each group's only observed import started and installed the same image.
The transfer span is the difference between the first recorded offset-zero
receive and first closing-chunk receive for that image. The import span is
the difference between the recorded import start and install timestamps.

| Group | Included index | Transfer span (s) | Import start UTC | Installed UTC | Start to install (s) | Install rc |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 20826557 | 9.642 | 17:22:54.395Z | 17:24:26.191Z | 91.796 | 0 |
| 2 | 20499363 | 8.783 | 17:22:42.094Z | 17:23:41.226Z | 59.132 | 0 |

No failed or dropped imports were logged. The receive logs showed only
those two image indexes on member 3. The count of import-active refusals
is unknown for each group because devel does not emit a refusal event.

## Retained paths

| Contents | Path on node9900 |
| --- | --- |
| Runner stdout, build log, exit code and fixture logs | `/data1/efs/logs/1a38610f5bdd/k113b-757-01a2a398-n9900` |
| Daemon logs, floor samples and log-size series | `/data1/efs/logs/1a38610f5bdd/k113b-757-01a2a398-n9900/work/efs-k22-snap-l6uch5qv/snapimp` |
| Daemon stores | `/data1/efs/runs/k113b-757-01a2a398-n9900/store-3m65xhyz` |
| Mount root | `/data1/efs/mounts/k113b-757-01a2a398-n9900` |
| Build tree, screen socket and build temporary directory | `/home/erbmi1/orcd/scratch/efs/k113b-757-01a2a398-n9900` |

Retention is for this investigation. Leave the private run directories in
place pending Mike's explicit cleanup approval.

The screen log records the tested commit, binary identities and exact
terminal result. Its SHA-256 is
`8f3d1a7100268450a402d46b908caadc98ecc0eae816b0afb05496df3401ac59`.
The sample series SHA-256 is
`3ea90bb195de3596c3fa06b10fb5010de9a59755cea0492c3e10b8444d172f66`.
