# K113 b production-window snapshot import on node9900

## Run in progress

Thread #757, reply 5146 authorized node9900 with a shared cluster checkout.
The tracker granted it at 16:29 UTC and listed K475's w159 timing and
slow-import work as the co-tenant. Treat elapsed times as indicative.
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
drain deadlines. The workload began at 16:33 UTC. Before the stall the
warm RSS was 93,768 KiB, with the test bound at 805,592 KiB.

The stock import-active path returns `EFS_ERR_AGAIN` without an explicit
log line. A received offset-zero offer is not on its own evidence of a
refusal. Treat an unobservable refusal count as unknown.

## Retained paths

| Contents | Path on node9900 |
| --- | --- |
| Runner stdout, build log, exit code and fixture logs | `/data1/efs/logs/1a38610f5bdd/k113b-757-01a2a398-n9900` |
| Daemon logs, floor samples and log-size series | `/data1/efs/logs/1a38610f5bdd/k113b-757-01a2a398-n9900/work/efs-k22-snap-l6uch5qv/snapimp` |
| Store root | `/data1/efs/runs/k113b-757-01a2a398-n9900` |
| Mount root | `/data1/efs/mounts/k113b-757-01a2a398-n9900` |
| Build tree, screen socket and build temporary directory | `/home/erbmi1/orcd/scratch/efs/k113b-757-01a2a398-n9900` |

Retention is for this investigation. Leave the private run directories in
place pending Mike's explicit cleanup approval.
