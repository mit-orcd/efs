# K578: `efs-bench` fails with more than 256 MiB of unsaved data (Dec 26)

Known limit in 1.0.1, repaired in 1.0.2. The row is not on this commit.

`efs-bench` calls the client library's write without the wait for room that a mount does first, so its unsaved bytes reach the hard limit
(`EFS_DCACHE_HARD_BYTES`, 256 MiB, `src/client/bufpool.c`) and the write is refused. A mount waits there; it is not affected.

Three servers on fcstor012, healthy, build `24adeffd6e5c`:

| Command | Result |
|---|---|
| `--size 1G --workers 8` (the command in [benchmarks](../../using/benchmarks.md)) and with 2 workers, four runs in all | I/O error at about 264 MB, exit 1 |
| `--size 256M --workers 1` | exit 0 |
| `--size 1G` with 8 and with 2 workers, `EFS_DCACHE_HARD_BYTES=2147483648` | exit 0 |

1.0 (`d6c2a095ec2a`) fails the same way. Output: fcstor012 `/data1/01/f78da5ba-bprobe/`.
