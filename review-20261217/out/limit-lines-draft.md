

## Final user text, one section (for the tech lead's review)

Source for the rows marked "by source" is devel a15da70ac; cells marked "measured" are the named runs, figures as reported by their lanes and not re-run here.

### L30 (final, replaces the current row)

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L30 | A dead appender is fenced by the operator only; no session expires by itself in alpha | A client is killed or powered off while it has a file open for append and its append report is parked, not yet stored | While the reservation stands, other mounts' `open`, `stat`, `read`, append and `truncate(path)` on that file return `EIO`, each after about 26 s. It stands until the operator fences the dead session (`efs-mgmt raft-session NODE:PORT fence UUID`, [user guide](../using/alpha-1.0-guide.md#a-dead-client-that-held-a-file-open-for-append-k129)) or the writer's own `ftruncate(fd, 0)` resolves it. The writer's own `ftruncate(fd, 0)` waits about 30 s and then returns `0`; afterwards other mounts see size `0` and `read()` returns 0 bytes | measured on efs1: `claude/cells-vm` `80a37a5c5`, case `lost-killed-ftruncate` (`tests/test_k188_held_append.py`, timings printed, not asserted); decided cell `lost-killed` in the same file. Figure 26 s is the existing L30 figure, not re-measured in these cells. [K129](../status/k/K129.md), [K155](../status/k/K155.md), [K194](../status/k/K194.md) |

### D151 line (ID to assign; K329 silent holder)

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L-ID | Another mount's `stat()`, `open()` for reading, `write()`, append and `truncate()` on a file that a live mount still holds unstored bytes for return `EIO` | A live mount's flush makes no progress for the budget (about 30 s). A healthy cluster whose holder keeps flushing waits and returns the right size, with no `EIO` | `EIO` at 30.0 to 30.1 s on each call, until the holder stores or discards its bytes; one release-note line, no code | measured on amd, figures from the forced-failure arm of the K329 cell; decision D151 ([decisions](../status/decisions.md)); [K329](../status/k/K329.md) |

### L45 (first route)

| L45 | An extending write fails with `EIO` (blocking descriptor) or `EAGAIN` (with `O_NONBLOCK`) after an earlier `fsync()` or `close()` of an append on this mount failed | Only after a failed `fsync()` or `close()` of a file this mount appended to. The next `write()` or `pwrite()` that ends past the appended bytes first tries to publish the append, and fails if it cannot | The call returns `-1` with `EIO` or `EAGAIN` and does not write. It keeps failing until the append's bytes are stored. A later `fsync()` that succeeds lets the next write past the end clear the condition, once the append's chunk is stored. The last close of the file on this mount drops the condition even when that close returns `EIO`: the flush fails, then the release runs regardless (see the Reference cell). Do: `fsync()` the file again once the cause is gone. No fixed deadline | by source, not measured: `src/client/efs_fuse/write.c:331-348, 557-565, 737-744`; `src/client/write.c:11667-11685`, `2708-2715`. Close path: the flush handler returns `-EIO` (`src/client/efs_fuse/write.c:1125-1139`), and the release handler does not read that result (`src/client/efs_fuse/release.c:10-34`), so the last release reaches `efs_close_note` and `efs_client_append_closed` (`src/client/efs_fuse/open.c:510-537`). The kernel sends release after flush on the last close; that is FUSE behaviour, not in this repo, not measured. [K273](../status/k/K273.md) |

### L47

| L47 | `fsync()` or `close()` on a full cluster can return `EIO` where `ENOSPC` is expected | The cluster is full and a flush fails before the members give their quota verdict | The call returns `-1` with `EIO`, not `ENOSPC`. Bytes are kept and offered again on a later `fsync()` or `close()` unless the members refuse them for good. L41 covers the unreachable-server case; this line covers the other failures before the verdict | by source, not measured: `src/client/efs_fuse/write.c:1068-1074, 1138-1139`; `src/client/write.c:4269-4280` (D86). [K176](../status/k/K176.md), L41 |

### L35 sentence (add to the Trigger cell of L35)

fsync() can return `EIO` when a member that issued a transaction is gone and the transaction is still unresolved after leadership moved; a retry can succeed once recovery completes. (K148 page: the 400 ms mechanics are in the draft, "For K148's page".)

### P22 sentence (replaces "the times are owed")

`utimensat()` with no quorum returns `EBUSY` when the last member answer was BUSY, otherwise `EIO`. `futimens()` is not in this sentence until a mounted cell confirms its errno.
