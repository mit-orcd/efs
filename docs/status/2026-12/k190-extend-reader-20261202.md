# K190: a reader beside a writer that extends a file, on devel with nothing injected (Dec 2)

Row [K190](../k/K190.md). **Verdict: the invariant is still broken on devel for writers of 128 KiB or less. The red-before for
C step 2 and D (piece 3 of the [design](k190-piece3-design-20261201.md)).** Not run: a writer that dies during the
transient, more than one writer, RDMA, a second host, a gate.

## What a program sees

Mount A writes a new 8 MiB file with `pwrite()`; mount B, on another member, `stat()`s it and `read()`s what the size
has grown by, in a loop, until A is done. The bytes are random, so a 4096-byte block of zeros under the size was never
written. POSIX: a `read()` below the size a `stat()` returned gives bytes some `write()` stored, never a block nobody wrote.
Result: for writes of 128 KiB, B sometimes got the new length with whole chunks of zeros inside, no errno, and the next
read of the same range, 3 to 11 ms later, was right. Nothing wrong is stored; the writer was alive.

## Result

Devel `4aea47494`, intel2 (Linux x86_64, 8 cores, Python 3.12), 3 members and 2 mounts on the one host, TCP, buffered
FUSE, release `efsd`, no `EFS_FAULT_*`, ports 19600 to 19699. 150 files per shape, one file a round.

| Shape (A's calls) | Files with zeros | Reads with zeros of reads | Transient, ms (median, longest) | Stays over 10 s |
|---|---|---|---|---|
| `mib`: 1 MiB `pwrite()`, `fsync()` | 0 | 0 of 1,194 | none | 0 |
| `chunk`: 128 KiB `pwrite()`, `fsync()` every eighth | **4** | 5 of 1,832 | 3, 7 | 0 |
| `async`: 128 KiB `pwrite()`, one `fsync()` at the end | **4** | 4 of 305 | 7, 11 | 0 |
| `unit`: 512 KiB (4 chunks), `fsync()` each | 0 | 0 of 2,400 | none | 0 |
| `overlap`: 1 MiB rewriting half of the last and extending | 0 | 0 of 1,340 | none | 0 |
| `rewrite`: the whole file rewritten (no zero may appear) | 0 | 0 of 1,679 | none | 0 |

No read returned other wrong bytes; every file read back whole at the end; the longest `pread()` was 30 to 119 ms.
Examples: size 4,456,448 with chunk 33 zero (`chunk`); a 655,360-byte file with chunks 1 and 3 zero (`async`).
The zeros are whole chunks (128 KiB or 256 KiB) inside the new size; they heal when the other chunk records apply.
The transient was timed by re-reading every 5 ms, so 3 ms means "right at the first re-read".

## Reproduce

```
git archive 4aea47494 | tar -x -C tree; cp scripts/evidence/k190/extend_shapes.py tree/scripts/evidence/k190/
cd tree && make -j8 efsd efs-fuse efs-mgmt          # needs FUSE
EFS_EVIDENCE_PORTS=19600-19699 EFS_EVIDENCE_REUSE=1 python3 scripts/evidence/k190/extend_shapes.py chunk 150   # and async mib unit overlap rewrite
```

About 2 to 4 minutes a shape. Cleanup: the driver removes its cluster and mounts; delete the tree with `edelete --force --delete`.
Driver: [`extend_shapes.py`](../../../scripts/evidence/k190/extend_shapes.py).

## Limits

One host, one writer, 150 rounds a shape (4 of 150 is 2.7 %, a 95 % interval of about 1 to 7 %). Whether the zeros stay when
the writer dies in the transient is not run without a fault hook; D70 and D72 say that case must not leave a size over
unstored bytes.
