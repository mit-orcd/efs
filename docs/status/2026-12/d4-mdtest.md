# D4 metadata operations through one EFS mount

Tracker #770. **Partial measurement**. Eight 1- and 8-rank cells completed
once each. The 64-rank run and subsequent repetitions are **NOTRUN**. Stock
`devel` source is `1e6cabc97f8a155b746c5005e166e27390b08cf2`.

## Planned workload and quota

Use one TCP mount on physical host `fstor007`, three co-located members on
physical host `fcstor012`, and one NVMe per member. The proposed EFS quota
is 4 GiB per member. Both grants are shared, so rates will describe this
configuration under shared-host load.

Use IOR mdtest with Open MPI 5.0.11rc1. Each shape uses 64 files per rank,
with 1, 8 or 64 ranks, 1 or 64 file-bearing directories, and either
0 or 4096 bytes per file. Run each shape three times beneath a fresh
precreated parent, keeping the parent and evidence. Planned invocation:

```sh
mpirun -np "$ranks" mdtest -a POSIX -F -C -T -E -r -n 64 \
  -I "$items_per_directory" -b 1 -z 0 -i 1 -f "$ranks" -l "$ranks" \
  -w "$file_bytes" -e "$file_bytes" -d "$shape_parent"
```

Set items per directory to 64 for the one-directory shape and 1 for
the 64-directory shape. There are 64, 1,024 or 8,192 files per shape,
depending on rank count. Across all repetitions, the plan creates
56,064 files, including 28,032 nonempty files. At the
[D3 measured allocation](2026-12-23-discovery-fragfiles.md) of 69,632 bytes
per nonempty file per member, that projects to **1,951,924,224 bytes
per member** (1.82 GiB) before reclamation. The largest nonempty shape
alone projects to 285,212,672 bytes per member. Empty-file metadata,
Raft and retained versions are additional. Verify the configured quota
and record store allocation between shapes.

The selected phases cover file create, stat, read and remove. The 4 KiB
create rate includes the write. The read phase does not measure readdir.
File rename and readdir are NOTRUN.

## Launch preflight

Both shared tracker grants returned HTTP 200. The read-only prelaunch
probe of `fcstor012` stalled without output and was interrupted. The D3
evidence also records an existing tenant on proposed slot `/data1/12`.
The new run needs a verified unused third slot and listener check before
launch. No daemon, MPI job or mount started, and no remote run artifacts
were created. All rates remain **NOTRUN**.

## Stock build and startup attempt

The later read-only preflight verified TCP ports 23770–23772 were
unoccupied and the target store paths were fresh. On fcstor012, slot
11 was mounted on `nvme12n1`, slot 14 on `nvme13n1` and slot 01 on
`nvme0n1`. Each was writable, showed no process using the drive in
the preflight, and had at least 7.47 TB available. The four-times
projected-capacity threshold was 7,807,696,896 bytes per drive.

Staged one compressed Git archive (22,193,376 bytes) with SHA-256
`be51b8678f4d5a1dc02e0d5cbd87dc2d569afc396f2611fbf4dc758a8e1a1020`
to shared ORCD scratch and verified it there. Extracted the stock
source to `/home/erbmi1/efs/src/1e6cabc97f8a-astra` and built a
private copy on fcstor012 with
`make -j8 EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" efsd efs-fuse efs-mgmt`.
The archive lacked Git metadata, so the build ID printed as unknown.

| Artifact | SHA-256 |
|---|---|
| efsd | `5a5310f606785ce7276d79018af23af9eecce4d04fb6f138a84cfe03468be80b` |
| efs-fuse | `c766389ef7237faaf8d4beb338f8000e13dd57562fa9cf9b030945ec37e389b2` |
| efs-mgmt | `ff381ac765afb7184ab21f0325d1fd5f1e74f835dfd1715874872f31693bea95` |
| member-23770.log | `648033cc654970221f7b246449801dc08f551a5f339bb2c43598d9805ac0267b` |
| seed-ready.log | `2bccc7b4b01c5a9740276d53addfe7b574f55719497aadf620160603e68b7bd4` |

In a D4-owned screen, the attempt used
`efsd 10.1.223.66:23770 /data1/11/d4-mdtest-770 --quota 4G --discovery-port 0`
with `EFS_TRANSPORT=tcp`. The positional seed form came from the D3
evidence. This build refused the fresh store because it had no member
identity and printed that founding a cluster requires `--init-cluster`.
The seed exited before binding. No followers, mount or mdtest job started.
The effective quota and all rates remain **NOTRUN**.

Retained the fresh directory `/data1/11/d4-mdtest-770` and the archive,
build, checksums, logs and PID record under
`/home/erbmi1/orcd/scratch/efs/d4-mdtest-770`. No fstor007 run paths
were created. Both tracker grants were released after verifying the
seed exited and the intended ports were unbound. Tracker reply 5395
records the refusal.

## Fresh initialized fixture

Tracker reply 5399 authorized a new empty seed after the positional startup
refusal. The fresh run uses suffix `d4-mdtest-770b` and retains the prior
attempt unchanged. The store order is `/data1/11/d4-mdtest-770b`,
`/data1/14/d4-mdtest-770b`, `/data1/01/d4-mdtest-770b`, with TCP ports
23770, 23771 and 23772 respectively. The seed initialized once as cluster
`8e291fc635ab114b`. The same source and binaries apply. The requested
4 GiB per member and pre-measurement allocation estimate of 1,951,924,224
bytes per member apply unchanged. The planned mount is
`/data1/efs/mounts/d4-mdtest-770b`, using screen-local control scratch
`/home/erbmi1/efs/d4-tmp-770b` for mount and stop. Run evidence and
MPI scratch are under `/home/erbmi1/orcd/scratch/efs/d4-mdtest-770b`.

The initial readiness check used a metadata RPC before follower startup.
This build refused it while the cluster was unformed. The seed then
stopped normally. Tracker reply 5405 authorized resuming the same
initialized seed, using listener readiness to start the followers.
All three members formed automatically and reported root=1 and a
matching export salt. No `raft-mkfs` was invoked. Each member log
confirmed 4,294,967,296 bytes of quota and direct I/O for the stores.
The single FUSE mount reported cluster `8e291fc635ab114b` and three
members. A root stat succeeded before the workload.

The first attempted cell used one rank, one file-bearing directory
and empty files. The actual invocation added `--warningAsErrors`
to the planned flags. IOR mdtest 4.0.0 rejected `-E -e 0` under that
setting because the read would only open and close each file.
MPI aborted and the launcher returned 255. No phase timings or
file counts were reported. No later cells started. Omit `-E` on
empty-file cells for a follow-up and retain read on the 4 KiB cells.
Create, stat, file read, remove, readdir and rename are **NOTRUN**.
No post-shape space snapshots were produced.

The first cell parent, three stores, mount directory and evidence
were retained. Evidence is in
`/home/erbmi1/orcd/scratch/efs/d4-mdtest-770b` and includes the
exact scripts, membership and quota logs, first-cell log and
`SHA256SUMS` (SHA-256
`aae09b2c1b80e31f0f367a4ed82dd91c15aaeb37b2489e37a53f9cf512916e04`).
`scripts/client.sh stop` with the matching TMPDIR unmounted cleanly.
The three owned member PIDs then exited after SIGTERM, the three
ports were confirmed unbound and both grants were released.
Tracker reply 5431 records the abort.

## Corrected phase retry

The retry (tracker #5444) retained strict warnings, omitted `-E` and
`-e` for empty files, and retained both for 4 KiB files. All three
members resumed normally from their existing stores with the same
cluster identity and export salt. The new local mountpoint
`/data1/efs/mounts/d4-mdtest-770c` mounted the same export. The first
parent creation failed with EEXIST because the script reused the
export-relative name `r01-p01-d01-b0000` preserved from the earlier
attempt. No mdtest invocation or measurement followed. A subsequent
retry needs a fresh export-relative prefix as well as fresh log paths.

The mount stopped normally using `/home/erbmi1/efs/d4-tmp-770c`.
All three owned members exited and both grants were released. The
retry evidence remains in
`/home/erbmi1/orcd/scratch/efs/d4-mdtest-770c`; its `SHA256SUMS`
digest is `12085ace9972c3ee96832c1e78bf9369a534fa377e184efa6b834b53ee961628`.
Tracker reply 5457 records the collision. D4 remains **NOTRUN**.

## Matrix with fresh export-relative cells

Tracker reply 5461 authorized fresh cell paths. Both shared grants
were acquired. The same three D4 stores on fcstor012 resumed normally
with the same identity, export salt, 4 GiB quota per member and TCP
endpoints. The run used `/data1/efs/mounts/d4-mdtest-770d` on
fstor007 and a matching mount and stop TMPDIR of
`/home/erbmi1/efs/d4-tmp-770d`. The controller created
`d4-mdtest-770d-cells` exclusively inside the verified export and
checked all 36 planned paths for uniqueness, a common prefix and
absence before starting the benchmark.

For empty files the explicit phases were `-C -T -r -w 0`; for
4 KiB files they were `-C -T -r -E -e 4096 -w 4096`. Both used
`--warningAsErrors` and the workload geometry above. The shared
run evidence directory is
`/home/erbmi1/orcd/scratch/efs/d4-mdtest-770d`. The retained
`client.sh`, `monitor.sh` and `cell-paths` specify the
commands and exact path for each cell. Each completed cell checked
that its retained parent was empty after mdtest removal and recorded
allocated bytes in each store before the next cell.

Eight cells finished in repetition 1. Mdtest reported 64 total files in
each 1-rank cell and 512 in each 8-rank cell. The 1- and 64-directory
layouts used `-I 64` and `-I 1` respectively, with depth zero and a
shared tree per directory loop. The harness verified every completed
cell’s retained parent was empty after removal. The largest post-cell
store allocation was 28,565,504 bytes on each member. This sampling
does not measure peak occupancy during a shape.

| Ranks | File directories | Bytes per file | Create/s | Stat/s | Read/s | Remove/s |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 0 | 317.949 | 1306.490 | — | 810.702 |
| 1 | 1 | 4096 | 160.165 | 1349.865 | 362.540 | 806.645 |
| 1 | 64 | 0 | 219.566 | 1313.381 | — | 810.251 |
| 1 | 64 | 4096 | 142.874 | 1264.428 | 365.539 | 779.092 |
| 8 | 1 | 0 | 375.650 | 8148.204 | — | 1285.363 |
| 8 | 1 | 4096 | 351.286 | 7377.286 | 1672.388 | 1197.577 |
| 8 | 64 | 0 | 1072.512 | 7985.259 | — | 3259.962 |
| 8 | 64 | 4096 | 597.471 | 8556.428 | 1618.901 | 3311.560 |

Each rate is one aggregate mdtest observation on shared physical hosts.
Run-to-run spread is unavailable. The 4 KiB create phase includes
writing the payload, and its file-read phase includes open, read and
close. Empty-file read was omitted as approved. Readdir and rename
remain **NOTRUN**.

PRRTE refused the first 64-rank launch before mdtest started. It
reported insufficient default slots and the matrix stopped with status
1. The client reports 48 physical cores, two hardware threads per core,
and an allowed CPU list of 0–95. A 64-rank run using hardware-thread
slots would need to record that placement and its comparability
limitations. Repetitions 2 and 3 and all 64-rank cells remain **NOTRUN**.
PMIx reported no compression library and continued through the eight
completed cells. No tool was installed.

The matching-TMPDIR graceful client stop succeeded. The three members
then exited after SIGTERM, the expected listeners were unbound, and
both grants were released. The cell parents and stores were retained.
See `summary.tsv`, `summary-verification.log`, and
`cpu-topology.log` in the run evidence. Its `SHA256SUMS` SHA-256 is
`db2a52eea0c08fa2b84836a4263aa6d30d33f89524b9c16234baca19151c13ca`.
Tracker reply 5469 records the launcher refusal.
