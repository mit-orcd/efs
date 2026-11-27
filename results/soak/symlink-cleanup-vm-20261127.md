# Store symlink cleanup and root VM qualification — 2026-11-27

**Full isolated VM qualification PASS, including real store cleanup.** Original soak remains stopped; no remote activation.

## Fix and source

Branch `codex/launcher-local-qualification`, tested commit
`dcf251e058014c50035fc4c1e22f52dddbcdc46c`.
The [preceding run](dirty-cache-enomem-vm-20261127.md) passed its workload but
cleanup failed with ELOOP on `stores/node1/mdraft/query-cache/current`.

The cleanup walker seals each directory root:root 0700 before enumerating it.
It uses directory-relative `lstat` for symlinks, requiring the fixture UID,
same device and a single hard link. It records the link inode without opening,
chmodding, chowning or reading the target. After the independent second global
reference proof, it rechecks link type, inode, owner and link count, then unlinks
that directory entry. Regular files and directories still use openat2 with
NO_SYMLINKS, NO_XDEV and BENEATH. Stores itself must remain a real directory.
Hardlinks, special files, changed entries and failed proofs are refused.
Root/admin actors remain trusted; this is not protection against malicious root.

## Environment and reproduction

Same [root-parent procedure](enomem-launcher-vm-20261127.md#reproduction) and
[dirty-cache workload](dirty-cache-enomem-vm-20261127.md#method): isolated Tart
VM `efs-launcher-qual-20261126`, Fedora 42 aarch64, kernel
6.19.14-108.fc42.aarch64, 4 vCPU, 4 GiB RAM, 12 GB CoW boot disk, no soak disks.
Root controls inventory and cleanup; UID 1000 builds and runs three servers and
two clients over loopback TCP. Four POSIX workers × 64 operations plus the
300 MiB write/truncate/O_TRUNC test through FUSE; 240-second workload deadline.
Aggregate 3 GiB/200% CPU/no swap; servers 512 MiB each, clients 250 MiB each;
2 GiB logical quota per store, 6 GiB total allocated fixture bound. Root observer
512 MiB/100% CPU. No limits, deadlines or integrated contracts changed.

Run the committed `qualify_campaign.py ROOT 1000 normal` in the documented
root systemd envelope after staging a fresh source export and immutable helpers.
Fresh nonce: `363454585642be3031fc635f72c72205`. All 415 exported files match
the tested commit byte-for-byte. Existing failed stores were not reused or pruned.

## Local checks

All 101 admission tests PASS normally and under `python3 -O`:

```sh
python3 -m unittest discover -s scripts/evidence/enomem-admission -p 'test_*.py'
python3 -O -m unittest discover -s scripts/evidence/enomem-admission -p 'test_*.py'
```

Ten cleanup tests include outside file/directory targets, relative/absolute
links, dangling links, cycles, replaced inodes, failed second proof, hardlinked
symlinks, regular hardlinks and FIFO refusal. Outside target data, owner, inode
and mode remain unchanged. These are unprivileged local filesystem tests with
simulated ownership. Running the new symlink regression against old cleanup at
`02dc33d76` fails specifically with ELOOP; the same test passes with the fix.

Raw evidence is outside Git in
`/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/`:
`symlink-cleanup-*-20261127.txt` and
`launcher-full-363454585642be3031fc635f72c72205.{json,log,tar}`.
The JSON records every source-file hash and archive hash. No raw data is committed.
This is isolated VM qualification, not a restarted soak or proof of the original
soak's root cause. Parent chat remains unavailable; this report is the review handoff.


## First VM attempt

Nonce `363454585642be3031fc635f72c72205` FAIL at cluster readiness, before
clients or workload. Build PASS; servers shut down normally and outer retirement
PASS, stores retained. Parent elapsed 306.407 s, observer CPU 115.482 s.
Server logs show formation still gathering promises as the readiness deadline
expired. Local graph checks ran concurrently and were unusually slow; resource
contention is a possible contributor, not an established root cause. No test
deadline or limit was changed. A fresh attempt is run after graph checks finish.
Raw logs and root result are in `symlink-cleanup-evidence-363454585642be3031fc635f72c72205/`
and its `.tar` in the work directory. This failed attempt remains part of the record.

Canonical graph rebuild and all 13 graph tests PASS (335.753 s under host load).
Coverage gaps remain: partial protocol.h, 91 symbol-less files, 3130 unresolved
calls and 4/24 paraphrases reaching their owner within ten nodes. Generated
graph files were verified, then excluded for regeneration during integration.

Second attempt nonce: `aae587842054530dff571c1c27e55abd`, after graph tests
finished, same `dcf251e05` and identical 415 exported source files. Its metadata
and log use `launcher-full-aae587842054530dff571c1c27e55abd` in the work directory.


## Passing VM rerun

Nonce `aae587842054530dff571c1c27e55abd`, InvocationID
`6daef53b9ce54fb8886d983c6309ec6e`: overall PASS, workload PASS,
outer retirement complete, `SYNTHETIC_STORES_PRUNED`, evidence retained.
Root cleanup sealed/checked 1092 inodes. A separate post-run root check confirms
stores is empty, root-owned 0700, with logs and evidence still present.
All 256 operations passed; the 300 MiB truncate/O_TRUNC test passed in 17.2 s.
Client 1 completed all 995 admissions with zero ENOMEM, zero other errors,
zero dropped records; both client captures are joined and complete.
Normal unmount and global process/mount/reference/port checks passed.
Parent elapsed 431.069 s; observer CPU 103.133 s, peak memory 48.9 MiB.
Two bounded process-set snapshot retries were recorded and resolved; no
assertion, quota, deadline or cleanup proof was relaxed.

The isolated VM was shut down after collecting evidence. Old failed runs,
including the previously sealed symlink-failure store, remain retained for their
open investigations. Only this fresh passing run's stores were pruned. This
qualifies the local launcher workflow; it does not certify every external
compiler/runtime input or authorize remote activation or a soak restart.

Source archive SHA256: `548f335a716addf1690bbb78fbafe1f5664e92993d3edf3fb0f8e8e02886b14e`.
Source digest: `8bb822c184c3ef230e9fdee4bbc7ebab43ae771e2ce9f27653f839e9087c862b`.
Build digest: `8ea60619301556f07e26bfa608a89f8ae6b415d674bbaf8a270a21f5f156046a`.

- efs-fuse: `b73f5f8324366c52be268c65fed242522485c6a7b1d7ad6b397460602cdef270`

- efs-mgmt: `313b096123e1040f71f954ee9ba70c0932fc8ea770cd632e1959b07741cfb227`

- efsd: `605782a0167d1884c9696e0b52ee8bcf95a6f1839c72185655495b3f9b1a1efc`

Evidence archive `symlink-cleanup-evidence-363454585642be3031fc635f72c72205.tar`, SHA256 `1de3d4bdb2fa0f173132d4302b680570396269c19ee2a020f64350ba2560b27a`.

Evidence archive `symlink-cleanup-evidence-aae587842054530dff571c1c27e55abd.tar`, SHA256 `0ec2d878ae34b4909ae8d47a9cf475eefff14794ab6bbf91120b4d85ac52564b`.

Each extracted evidence directory also holds `outer-result.json`; the passing
one holds `post-cleanup.json`. Raw source/build archives are reproducible from
the commit and method; retained failed stores are explicitly kept for investigation.

Final `make docs-check` PASS; generated architecture/status pages are current.
Tart inventory confirmed `efs-launcher-qual-20261126` stopped after shutdown.
