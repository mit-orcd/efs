# K341 natural-election verification, December 23

**NOTRUN.** Zero of approximately 111 seven-mount trials started. There is no read return value, caller errno, or admitted-read timeout count for the 400 ms condition. The candidate build completed, but the shared fcstor004 cluster grant did not establish that the host could also be used for seven mounts. Its tracker entry requires a plain client checkout and listed three concurrent holders. Astra was asked for a usable topology in tracker #753, reply 5103. The readiness and build holds were released.

The question for the run is whether a POSIX read times out while its Raft leader retains the host mutex for at least 400 ms. The K341 threshold needs a qualifying hold on that leader and evidence of the reads that overlapped it. Stock devel exposes sampled per-member drain and pump maxima and individual admitted-read timeout lines. These observations alone do not identify the time or leadership of the specific pass behind a maximum. Report that correlation as unavailable if the raw lines cannot establish it.

## Candidate and workload

Built stock devel `46c6abdc098a69d0cc48cd376e5d79028b056a2d`, the head at the start of verification, from `git archive`. On fcstor004 (24-core EPYC 7402P, RHEL 9.8, private libfuse 3.18.3), the build ran in screen with `make -j2 efsd efs-fuse efs-mgmt` and recorded exit 0. The archive lacks Git metadata, so the binary embeds `unknown` as its ID. The screen log names the archive commit. SHA-256 identities:

| Binary | SHA-256 |
| --- | --- |
| efsd | `6c8c80b79bd6aebe94a0f2c96dac1af0ecc27ea974b021403fe70f0ab8ff6ec2` |
| efs-fuse | `2b4b440980502a4bae9dd27210277f9b0849356ff37ed62fc0a6a2b8ce3f5924` |
| efs-mgmt | `bd9b9860d7815a3a5f3667092f97a2d2484da9146e5a328fbe924024c8ec08df` |

The proposed TCP workload is three private members on one eligible ORCD host, seven FUSE mounts, eight POSIX jobs per mount, 16 GiB quota per member, and rotating split placement of the group 0 and group 2 leaders before mount startup. It reuses the K21 POSIX suite and its deadlines. The earlier K342 series ran on intel1. The ORCD host, CPU and concurrent load differ.

With a valid host grant, prepare the existing stock build and private paths per #753. Run `bash scripts/evidence/k753/series.sh N` inside a dedicated screen with its own log and exit receipt. Provide `K753_RUN`, `K753_HEAD`, `K753_TREE`, `K753_MOUNT_BASE`, `K753_STORE`, `TMPDIR`, and a private `EFS_EVIDENCE_PORTS` range. The runner sets `EFS_RAFT_OBS=1` and `EFS_READ_PROF=1`. Run `python3 scripts/evidence/k753/summarize.py "$K753_RUN"` over the retained results. Check stock telemetry coverage, all seven complete POSIX tables, and seven clean unmounts per trial. Retain the paths for review.

Retained build, source and logs on fcstor004 under `/home/erbmi1/orcd/scratch/efs/46c6abdc098a-sol-raft-753-01a2a398`. Screen socket directory `/home/erbmi1/efs/sol-raft-753-01a2a398-screen`. No run stores or mount points were created.
