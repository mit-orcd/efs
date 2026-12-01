# Many files published while another mount reads them: what the reader sees and what it costs (Dec 1)

**Verdict: PASS for the measurement (piece 2, step 1). In 49,248 reads by a second mount, every one showed a file as
empty or whole: no errno, no zeros, no size over missing bytes. Beside the reading mount the transaction sets of 1,024
files took 7.5 to 11.0 ms a file against 4.1 to 5.5 ms without, and the stop 5.9 to 10.8 s against 2.4 to 2.6 s, with
more records left to the stop's largest `REPORT`; the cause is not isolated (everything ran on one host). No product
change.** Row: [K190](../k/K190.md).

## What an application sees

One mount creates N files and writes each with one `pwrite()` of three 128 KiB chunks (so each file is published as its
own transaction), keeps all open without `fsync()`, and `efs-fuse` is stopped with `SIGTERM`. A second mount, on another
member, loops `open()`, `fstat()`, `pread()` to the end, `fstat()`, `close()` over the files with 8 threads, from before
the first `write()`.

- 21,069 reads returned nothing at size 0 and 28,179 the whole file. None showed part of a file, zeros, fewer bytes than
  the size before the read, more than the size after it, or less than that thread had seen before. No call failed.
- Longest call: `open()` 131 ms, `fstat()` 163 ms, `pread()` 143 ms.
- The files were first seen whole over 0.8 to 0.9 s (256 files) and 6.5 to 11.3 s (1,024), writing included.
- POSIX promises no order between files for unsynced data on two machines; nothing here contradicts a stated efs rule.

## Results

Three rounds, the order turning. "Largest `REPORT`" is the longest one a member logged (it logs those of 100 ms or
more); "per file" is the transaction-set time of all logged `REPORT`s over their files.

| Files | Reader | Stop (`SIGTERM` to exit), s | Largest `REPORT`, ms | its transaction sets, ms | per file, ms |
|---|---|---|---|---|---|
| 256 | none | 1.0, 0.7, 2.2 | 210, 330, 251 | 121, 152, 174 | 0.8, 2.6, 1.1 |
| 256 | 8 threads | 1.0, 1.1, 1.0 | 525, 480, 550 | 115, 227, 236 | 3.0, 3.5, 3.5 |
| 1,024 | none | 2.6, 2.6, 2.4 | 1,339, 1,302, 1,577 | 672, 967, 1,072 | 4.1, 5.0, 5.5 |
| 1,024 | 8 threads | 10.8, 5.9, 6.0 | 7,611, 2,702, 3,755 | 6,021, 1,968, 2,928 | 11.0, 7.5, 8.8 |

All 12 cases: every file read back whole through a fresh mount; no `REPORT` of 8 s or more, no `report-sync-fail`, no
expired send budget, no stale round, no `UNMOUNT DATA LOSS`; publication aborts (`pub_unit_aborts`) 0; `txn-recover`
and `txn-sweep` lines 0; `efs-fuse` exit status 15. The members' `stage_busy` counter (a chunk
asked for while committed and not yet applied, retried by the reading mount) was 4, 17, 10, 6 and 8 in five of the six
cases with readers, 0 in one, 0 without readers.

## Bearing on piece 2

Piece 2 would publish the files' transactions together. By reading it changes no single file's publication, so it
removes none of: zeros under a size, bytes above a size, a size over bytes not stored, an errno; none of these was seen
here. What it could change is the time: the spread between the first and last file and the length of the drain.

## Limits

- Only files written by one `pwrite()` were used, which can read as empty or whole. A file with plain records and a
  unit, or one written chunk by chunk, was not run: "none seen" says nothing about those shapes.
- The largest logged `REPORT` of a 1,024-file case held 1,185 to 1,764 records with the reader and 153 to 255 without,
  so the stop times do not compare equal work.
- The reader samples: one pass of a thread over its files took 0.07 to 0.17 s at the median and up to 2.3 s, so a
  state shorter than a pass can be missed.
- Which files went in the stop's drain and which in a background `REPORT` during the writes was not separated; on this
  head many are published before the stop. A first series whose reader started after the writes saw only whole files
  for that reason (archived, not counted; its stop times without readers agree).
- One 7.6 s `REPORT` is older than the 5 s recovery scan's age while its sets ran, with no abort counted: one sample,
  no rate.
- The Nov 29 figure (1,024 such files: drain `REPORT` 12.8 to 15.1 s, devel `35329a2ce`, intel2) was not repeated here
  or on that host; the difference is not explained.
- fcstor009 (kernel 5.14.0-687.39.1.el9_8, 24 CPUs, gcc 11.5.0, Python 3.9.25, `/tmp` on XFS, private libfuse), three
  members and both mounts on one host, TCP, default member I/O, member quota 8 GiB, writer cache budgets 1 GiB,
  `EFS_RAFT_OBS=1`. NOTRUN: chunk-by-chunk files, mixed files, RDMA, separate hosts, six members, a stopped member.

## Reproduce

Devel `09c8e12f6` (5,254 files compared, 0 differ) with this branch's
[`many_files.py`](../../../scripts/evidence/k190/many_files.py); `make efsd efs-fuse efs-mgmt`. Binaries (sha256, first
16): `efs-fuse` `9284f78a1466cdc8`, `efs-mgmt` `3a3c10040b62eee1`, `efsd` `11b3a48f7cf37e3b`. Linux with FUSE,
`EFS_FUSE_PREFIX` where libfuse is older than 3.12, ports in `EFS_EVIDENCE_PORTS`. One case per command, under 5 minutes
each, three times each in turning order, `N` = 256 and 1024:

```bash
EFS_RAFT_OBS=1 K190_ONE_WRITE=1 K190_READERS=8 K190_LOGS=DIR/rR-N-rd8 python3 scripts/evidence/k190/many_files.py stop:N > DIR/rR-N-rd8.out
```

and the same with `K190_READERS=0` and `rd0` names; then `python3 scripts/evidence/k190/many_files_sum.py DIR`
(`many_files.py --self-check` tries the reader's rules without a cluster). The script deletes its stores. Host scripts,
all logs and outputs, source diff and manifest: `~/efs-artifacts/k190-20261130/drain-step1/` in the ORCD home,
`SHA256SUMS` sha256 `4c730d48ee7bb91608c99486d5ea860dac8dd845cabdf5a646113704084de425`. The run tree was deleted.
