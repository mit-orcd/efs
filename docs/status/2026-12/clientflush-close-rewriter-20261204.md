# close() beside a nonstop rewriter returns a false EIO (Dec 4, observation for K171)

**Purpose.** A clean reproduction of the `close()` EIO first seen in the hang of the first form of `read_beside_put.py`. This is an observation for K171; no fix and no source change.

**Verdict.** Reproduced on devel:
- shapes 1 and 2 give 30 of 30 `close()` calls returning EIO, a false error (every byte verified);
- the streaming shape gives 0 of 15;
- the control gives 0 of 3.

**Source and build.** devel `87874f290`, built on nuc; no `src/` change up to `dd81b1bff`. Driver `scripts/evidence/clientflush/close_beside_rewriter.py` (`c3eb449c6`, `7b2ad4784`, `bf7a09fb9`).

**Environment.**
- Host: nuc, 8 CPUs.
- Cluster: three members of the tree over TCP, both groups led by node 1, one mount on node 1.
- Settings: no `EFS_*` variable except `EFS_TRANSPORT=tcp` (default cache); chunk 128 KiB; buffered I/O.
- Load before the series: 0.61, nothing else of this user running.

**Command**, 3 runs per shape (raw output kept outside Git, see below):
```
TMPDIR=<run dir> python3 scripts/evidence/clientflush/close_beside_rewriter.py SHAPE [--cap-mib=N] --keep
```
- Each call of the main thread runs under a 120 s alarm.
- The writer is stopped and joined on every exit, and its own `close()` is timed.
- With every descriptor closed, `stat()` size and every byte are compared against the writer's last image.

**Results.**

| shape | what the threads do | result over 3 runs |
|---|---|---|
| 1 | writer: 1 MiB `pwrite()`s over chunks 1–64, nonstop, no fsync; main: `open(O_RDONLY)`, `pread(4096, 0)`, `close()` ×5 | `pread()` -1 EBUSY at 8.0 s, 15 of 15. **`close()` -1 EIO after 34.4–50.6 s, 15 of 15** (`dcache-flush-fail stage=put-window rc=-13`). |
| 2 | same writer; main: `open(O_WRONLY)`, `fsync()`, `close()` ×5 | `fsync()` 0 in 1.1–5.8 s, 15 of 15. **`close()` -1 EIO after 30.6–33.9 s, 15 of 15.** Why the fsync always succeeds and the close never does was not established. |
| 3 | writer: 1 MiB `write()`s streaming a new file to 2 GiB; main as in shape 1 | `close()` 0 in 15 of 15 (3.5–25.4 s while streaming); `pread()` -1 EBUSY at 8.0 s in 7 calls, all while streaming |
| 4 | control: the shape-1 writer runs 5 s, stops and closes its own fd | 0 in 1.3–1.7 s, 3 of 3 |

- **Every run:** the size and all bytes equal the writer's last image (shapes 1, 2 and 4: 8,519,680 bytes; shape 3: 2 GiB).
- **The rule behind the EIO** (`put_win_wait`):
  - a flush waits while any PUT window of the inode is open;
  - only the windows open at its start renew it, so a writer that keeps opening windows ends the wait at the K171 bound;
  - the rule keeps a flush from returning 0 while a window opened during its wait still holds bytes written before the call (a retried failed PUT, or a dirty entry stolen by pressure during the wait). Those bytes would be missing from the REPORT.
- **Raw evidence:** `nuc:$HOME/efs-artifacts/clientflush-20261204-r16` (shapes 1, 2, 4 and an `O_APPEND` variant of 3), `-r17` (shape 3, 512 MiB cap) and `-r18` (shape 3, 2 GiB).

| archive | SHA256SUMS hash |
|---|---|
| r16 | `d6184647c63ad4342a92f9d229791de38d27149ad206d8086b9d16dba78482bb` |
| r17 | `723c05641692251ad7fb0ce268129b34659217e225189881797c9490d1775171` |
| r18 | `1e972ed6eb949469d8ca35b553d81404a1b4ecb383d3018ec91be9b8621eb93e` |

**Again on devel `29ee9ea0d`** (piece 2 landed, Dec 4, r22): shape 1 once. `pread()` now returns at once (piece 2), and `close()` returns -1 EIO in **5 of 5** calls after 33.9–45.9 s; size and every byte equal. Load before: 6.72. Raw: `nuc:$HOME/efs-artifacts/clientflush-20261204-r19-p3/r22-shape1` (SHA256SUMS of that archive `0ca593ae5768a2c0831fcba816a9d62460020b03996eb13a32610c15e25ac4a7`).

**Limits.** One host, default cache, three runs per shape. In shape 2 the difference between `fsync()` and `close()` was not explained.
