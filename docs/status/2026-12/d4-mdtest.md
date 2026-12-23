# D4 metadata operations through one EFS mount

Tracker #770. Verdict **NOTRUN** pending launch preflight. Proposed stock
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
