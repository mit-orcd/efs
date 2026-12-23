# Astra E2 · File attributes and times

Ran on `fstor007` at 2026-12-23T21:26:17+00:00, using stock EFS
`f3ef950d96c3d615e9942f61d5509883f5839c8d` from
`/home/erbmi1/efs/src/f3ef950d96c3-astra` with private libfuse 3.18.3.
The E2 mount bootstrapped over TCP at `10.1.223.66:23840` on the
shared E0 cluster with peers on ports 23841 and 23842. EFS mounted with
`relatime`. The local XFS control was mounted with `noatime,nodiratime`.

Each row used a fresh file `p`; `q` was a fresh sibling. The probe
used umask 022. After creating each fixture the probe wrote 4096
bytes of `x`, flushed, sought to offset zero and set atime and mtime
60 seconds before A and M. Creation had no fixture, write started
empty, and fsync had an additional pending 4096-byte write at offset
4096. The probe waited 20 ms after the baseline observations. For
chown it passed the process UID and primary GID used for file creation.
A is epoch `1700000000.123456789` and M is `1700000001.234567890`.

Each result starts with return value / errno. F is `fstat(fd)` on the
original descriptor and S is `stat(p)` in a separately executed Python
process, sampled in that order before and after each call. After rename
S follows `q`. After close F observes the closed descriptor, and S
measures attribute changes. The table lists fields that changed (or the
initial values for creation). Blocks are in units of 512 bytes and
mode includes the file type. For changed clock-generated fields,
the value in ms is the signed distance to the nearest edge of the
call's host `CLOCK_REALTIME` bracket, rounded to 1 ms, with zero
for timestamps inside the bracket. † marks an unrounded distance
greater than 1 ms. The comparison accounts for
call results, attribute transitions, exact explicit times and
whether clock-generated times were within 1 ms of each bracket.

| Check | Exact call | EFS | Local XFS | Comparison |
| --- | --- | --- | --- | --- | --- |
| create | `open(p, O_CREAT\|O_EXCL\|O_RDWR, 0644)` | `3/0`<br>before: F unavailable, S −1/ENOENT(2)<br>F=S: size=0, blocks=0, nlink=1, mode=0o100644, atime=-1 ms, mtime=-1 ms, ctime=-1 ms | `3/0`<br>before: F unavailable, S −1/ENOENT(2)<br>F=S: size=0, blocks=0, nlink=1, mode=0o100644, atime=-1 ms†, mtime=-1 ms†, ctime=-1 ms† | Different |
| write | `write(fd, x, 4096)` | `4096/0`<br>F: size=0→4096, mtime=+0 ms<br>S: size=0→4096, blocks=0→8, mtime=+2 ms†, ctime=+2 ms† | `4096/0`<br>F=S: size=0→4096, blocks=0→8, mtime=-1 ms, ctime=-1 ms | Different |
| pwrite | `pwrite(fd, x, 4096, 8192)` | `4096/0`<br>F: size=4096→12288, blocks=8→24, mtime=+0 ms<br>S: size=4096→12288, blocks=8→24, mtime=+8 ms†, ctime=+8 ms† | `4096/0`<br>F=S: size=4096→12288, blocks=8→16, mtime=-1 ms, ctime=-1 ms | Different |
| read | `read(fd, buf, 32)` | `32 (all bytes 0x78)/0`<br>F=S: none | `32 (all bytes 0x78)/0`<br>F=S: none | Same |
| truncate short | `truncate(p, 1024)` | `0/0`<br>F=S: size=4096→1024, blocks=8→2, mtime=+0 ms, ctime=+0 ms | `0/0`<br>F=S: size=4096→1024, mtime=-1 ms†, ctime=-1 ms† | Different |
| truncate long | `truncate(p, 16384)` | `0/0`<br>F=S: size=4096→16384, blocks=8→32, mtime=+0 ms, ctime=+0 ms | `0/0`<br>F=S: size=4096→16384, mtime=-1 ms, ctime=-1 ms | Different |
| ftruncate | `ftruncate(fd, 2048)` | `0/0`<br>F=S: size=4096→2048, blocks=8→4, mtime=+0 ms, ctime=+0 ms | `0/0`<br>F=S: size=4096→2048, mtime=-1 ms†, ctime=-1 ms† | Different |
| chmod | `chmod(p, 0600)` | `0/0`<br>F=S: mode=0o100644→0o100600, ctime=-1 ms | `0/0`<br>F=S: mode=0o100644→0o100600, ctime=-1 ms† | Different |
| chown | `chown(p, getuid(), getgid())` | `0/0`<br>F=S: ctime=-1 ms | `0/0`<br>F=S: ctime=-1 ms† | Different |
| both explicit | `utimensat(AT_FDCWD, p, {A, M}, 0)` | `0/0`<br>F=S: atime=A (exact), mtime=M (exact), ctime=-1 ms | `0/0`<br>F=S: atime=A (exact), mtime=M (exact), ctime=-1 ms† | Different |
| one explicit | `utimensat(AT_FDCWD, p, {A, UTIME_OMIT}, 0)` | `0/0`<br>F=S: atime=A (exact), ctime=-1 ms | `0/0`<br>F=S: atime=A (exact), ctime=-1 ms | Same |
| now | `utimensat(AT_FDCWD, p, {UTIME_NOW, UTIME_NOW}, 0)` | `0/0`<br>F=S: atime=+0 ms, mtime=+0 ms, ctime=-1 ms | `0/0`<br>F=S: atime=-1 ms†, mtime=-1 ms†, ctime=-1 ms† | Different |
| omit | `utimensat(AT_FDCWD, p, {UTIME_OMIT, UTIME_OMIT}, 0)` | `0/0`<br>F=S: none | `0/0`<br>F=S: none | Same |
| link | `link(p, q)` | `0/0`<br>F=S: nlink=1→2, ctime=-1 ms†<br>S(q) equals S(p) | `0/0`<br>F=S: nlink=1→2, ctime=-1 ms†<br>S(q) equals S(p) | Same |
| rename | `rename(p, q)` | `0/0`<br>F=S: ctime=-1 ms†<br>S(p) −1/ENOENT(2) | `0/0`<br>F=S: ctime=-1 ms†<br>S(p) −1/ENOENT(2) | Same |
| fsync | `fsync(fd)` | `0/0`<br>F: mtime=-47 ms†, ctime=-47 ms†<br>S: none | `0/0`<br>F=S: none | Different |
| close | `close(fd)` | `0/0`<br>F: −1/EBADF(9)<br>S: none | `0/0`<br>F: −1/EBADF(9)<br>S: none | Same |

The probe and launcher are retained in
`/data1/efs/runs/astra-e-e2/`, with the XFS fixtures in `local/`.
EFS fixtures are retained under `/e2/` in the shared namespace.
The run logs and nanosecond snapshots are retained in
`/home/erbmi1/orcd/scratch/efs/astra-e-e2/` on `fstor007`.
The EFS client log is
`/data1/efs/mounts/efs-fuse-astra-e-e2.log`. The mount was stopped
normally and verified unmounted. The mount directory and
`/home/erbmi1/efs/astra-e-e2-tmp` were retained, and both E2 holds
were released.

SHA-256 of the paired raw logs:

- `efs.jsonl` · `57975a7813c521253a9b1978e1a7f65dc66e5e933776f67c18c92355c2fae370`
- `local.jsonl` · `b0c6e0deb8505a74794175b367f412c236706e79a0c4b5634f9dfd00a9175660`
