# One `write()` held open: when another mount sees it (Dec 13)

Purpose: decide whether the [POSIX limits page](../../using/alpha-1.0-posix.md) needs an entry for bytes a mount has
written and not yet published ([D74](../decisions.md)). Measurement only, no code change.

## Verdict

- **Visibility: PASS.** In every case mount B's first `stat()` or `read()` showed the full size and the right bytes.
  B's `stat()` alone is enough: it takes A's cache rights back and A publishes, before B's call returns.
- **`st_mtime`: FAIL** (my reading of POSIX). When A had not published yet, `st_mtime` is the time of the publication,
  not of the `write()`. A's own `fstat()` showed `write+0.001 s`, and after another mount's look `write+1.006 s` or
  `write+60.008 s`, with no write or metadata call on the file in between. POSIX requires marked timestamps to be
  updated before a successful `fstat()`, so the value must not move afterwards. `make`, `rsync` and backup tools see a
  file "modified" when another host merely looked at it.

## Method

`scripts/evidence/p-pub/partial_chunk_visibility.py`: three members over TCP on one VM, mounts A (member 1) and B
(member 2). A does `open(O_WRONLY|O_CREAT)` on a new file, one `write()` of SIZE, holds it 60 s (no `fsync()`, no
`close()`), then closes. B, per arm: `idle` does nothing until second 60; `stat` calls `stat()` every second; `read`
does `open()`, `read()`, `close()` every second and compares the bytes. One more `idle` case opens a file that already
existed. Publication times are from A's log (`EFS_DCACHE_TRACE=1`, the `report` and `report-irec` lines).

```bash
EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=/data1/efs/runs/<run> python3 -u scripts/evidence/p-pub/partial_chunk_visibility.py
```

About 10 minutes; needs a built tree (`make efsd efs-fuse efs-mgmt`), FUSE, and the run directory. It stops its own
daemons and mounts; remove the run directory afterwards.

## Results

Times are seconds after `write()` returned (it returned in 0.000–0.004 s). "A reports size" is A's successful REPORT
carrying the new size; A waits for the member's reply, so the size is applied by then.

| SIZE | B's arm | B first sees size and bytes | A reports size | `st_mtime` after |
|---|---|---|---|---|
| 64 KiB (half a chunk) | idle | at its first look, 60 s | 60.009, at B's look | 60.008 |
| 64 KiB | stat | 1 s | 1.006, at B's look | 1.006 |
| 64 KiB | read | 1 s | 1.007, at B's look | 1.006 |
| 128 KiB (one chunk) | idle | at its first look, 60 s | **0.012, by itself** | 0.011 |
| 128 KiB | stat | 1 s | 0.011, by itself | 0.011 |
| 128 KiB | read | 1 s | 0.012, by itself | 0.011 |
| 1 MiB | idle | at its first look, 60 s | 60.010, at B's look | 60.010 |
| 1 MiB | stat | 1 s | 1.007, at B's look | 1.007 |
| 1 MiB | read | 1 s | about 1.06, at B's look | 1.059 |
| 64 KiB, existing file | idle | at its first look, 60 s | 0.004, before B looked | 0.003 (unchanged) |

After A's `close()`, B's `stat()` and `read()` agreed with what it had seen. B's first call on a new file took 23–28 ms (the
1 MiB `read()` 95 ms); on the existing file, where nothing was recalled, 1 ms.

- A new file's partial chunk stays in A's memory until another mount looks (nothing sent for 60 s).
- A single whole chunk is published by itself in about 10 ms.
- 1 MiB is not: chunks 0–6 were stored within 15 ms, but A's REPORTs carried size 0. The last chunk had arrived as two
  pieces (`patch` lines) and stayed in memory until B looked. Why that chunk is held was not examined.
- The existing file was published before B looked (mount rights come at the third use; see the K236 rule).

Consequence for the limits page: no entry for visibility. Unpublished bytes of a new file are lost if A's mount or host
dies before `fsync()` (already the D70 rule), still so 60 s after `write()` for a partial chunk and the 1 MiB case. The
mtime behaviour needs a fix or an entry; no existing K row, decision or limit entry for it was found.

## Environment and limits

Tree `5cf6f7df4d43` (devel), built on xefs2 with `make` (no git metadata in the copy, so `efsd --version` says
unknown): sha256 `efsd` `d3ee9921eeb0`, `efs-fuse` `3bfaa69b5a0a`, `efs-mgmt` `cab290f28f7a`. VM, 2 CPUs, Fedora 42,
kernel 6.19.14, XFS data volume, private libfuse 3.18.3, TCP, 1 GiB quota per member, default mount options. One run
per case. The run output was not kept.

Not covered: a third mount; B holding the file open before A writes (shared mode); what A does at `close()` when no
mount has looked; a 60 s wait under memory pressure; an existing file after A's third data call, when A holds cache
rights on it; `open()` apart from the lookup before it (the `read` arm does both); which clock stamps the mtime (one
host); RDMA.
