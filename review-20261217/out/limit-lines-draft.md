

## Final user text, one section (for the tech lead's review)

Source for the rows marked "by source" is devel a15da70ac; cells marked "measured" are the named runs, figures as reported by their lanes and not re-run here.

### L30 (final, replaces the current row)

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L30 | A dead appender is fenced by the operator only; no session expires by itself in alpha | A client is killed or powered off while its append report is parked, not yet stored, and it still holds the file open for append | While the dead client's reservation stands, other mounts' `open()`, `stat()`, `read()`, append (`O_APPEND` `write()`) and `truncate()` by path all return `EIO`, each after about 30 s (measured 30.00 to 30.09 s). No call returns old or partial bytes. The reservation stands until the operator fences the dead session (`efs-mgmt raft-session NODE:PORT fence UUID`, [user guide](../using/alpha-1.0-guide.md#a-dead-client-that-held-a-file-open-for-append-k129)). After the fence, calls succeed: `stat()` shows the stored size and `read()` returns the stored bytes, each call in under 0.35 s | measured on efs1 (aarch64 VM, kernel 6.19.14-108.fc42.aarch64), cell `lost-killed` in test file 5bff94db9 (also in `claude/cells-vm` 80a37a5c5), devel 974b12a37 as the lane reports it, three runs (run dirs `/data1/efs/runs/l30-974d-r1` to `-r3`), figures as printed by cells lane 1 (session local_d70a1141), not re-run here. The cell asserts `truncate()` by path returns `EBUSY` (test line 478); on this devel it returned `EIO` in all three runs, so the cell fails on that verdict. Decision open: EBUSY or EIO for truncate by path. [K129](../status/k/K129.md), [K155](../status/k/K155.md), [K194](../status/k/K194.md) |

Left out of L30 on purpose: `ftruncate()` on a descriptor opened before the holder died. Not measured (lane 1 could not set it up: opening the other descriptor first stopped the REPORT from parking), and not traced here.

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


## For K194's page note (not user text)

- Writer's own truncate, measured on efs1 (`claude/cells-vm` `80a37a5c5`, case `lost-killed-ftruncate`, `tests/test_k188_held_append.py`): with the writer's REPORT parked, `ftruncate(fd, 0)` on the writer's own descriptor blocks and returns 0 after about 30.79 s. Afterwards another mount's `stat()` shows size 0 and `read()` returns 0 bytes. So the writer's own truncate resolves the reservation.
- Other mounts' calls while the reservation stands are the decided cell `lost-killed`: `open`, `stat`, `read` and append return `EIO`; `truncate(0)` returns `EBUSY`.
- The `ftruncate()` arm on a descriptor opened before the holder died (the L30 case) is not measured. Lane 1 could not set it up.
