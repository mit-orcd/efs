# K273: write() past an unpublished O_APPEND write() (Dec 8)

Item [K273](../k/K273.md), blocks alpha. Verdict: fix on `claude/k273-refused-report`, scoped checks PASS; stops at
VERIFY.

## In POSIX terms

One mount. Descriptor B (`O_APPEND`) `write()`s 100 bytes; before they are published, descriptor A `pwrite()`s past
the end of the file. Both calls succeed. Then `fsync()` returns -1 `EIO`, as do the `close()`s; the file's bytes are
never published. Expected: `fsync()` 0 with every byte stored. With the K272 fix a second `write(B)` also returns
`EIO`; before it, that append could succeed and overwrite the `pwrite()`'s bytes (K272's mechanism).

The "122 s" in the row is the script's total: four calls (`fsync()`, two `close()`s, the read) that each wait about
30 s. In the one-chunk shape the read afterwards returns `EIO` too.

## Cause

A reservation is open until its bytes are published, and while one is open the metadata leader refuses every
publication of the file whose size claim passes its end (`meta_apply/publish.c`, `pub_stage.c`). A REPORT claims one
size per file. After the extending `pwrite()` that size is past the reservation, in the append's own record too, so
the append can never be published and the reservation never closes.

All three shapes are this one cause. Instrumented run on `db6876768`, reserved end 100, every refusal one of the two
watermark checks:

| Shape | Claim | Path | Client sees |
|---|---|---|---|
| two-chunks | 262244 | one set (W77 unit) | `report-receipt rc=-35 phase=unit`, `report-loop rounds=41 rc=-13` |
| one-chunk | 1100 | single record | `report-busy phase=wait`, `report-loop busy=1 rc=-13` after ~30 s in one RPC |
| far | 525288 | single records | `phase=wait fail_rc=-13`, as one-chunk |

## Fix

Client only; no wire or format change, and the leader's rule is unchanged. The mount notes the end of each append it
stages. A `write()` that would end past that, while the append is not yet published, publishes the file first
(`efs_client_append_ahead`, called by `fuse_unit_begin`, which every non-append `write()` passes). The kernel runs
one extending write of a file at a time and the mount keeps the kernel writeback cache off, so no append of the mount
can be staged between that look and the write.

## Evidence

Source: devel `db6876768` against `d25015d85` (product change `7ec248a9b`). amd, 3 members on one host, TCP, buffered,
quota 1 GiB a member, `make EFS_FAULTS=1`, libfuse 3.18.3, gcc 15.2.0.

- Reproduce: `python3 tests/test_k273_write_past_append.py` (six shapes, ten alternations, an appender thread beside
  an extending thread; second mount compared). In `make test`: the K273 block of `tests/test_append_prepared.py`, red
  on devel at the first `-EIO` assertion. Its cache-state stub stands for `unit_chunk_state`; the mounted test runs
  the real one.
- Mounted test: devel fails all 8 cases (six shapes `EIO`, `alternate` and `threads` `EIO`); the fix passes.
- `scripts/evidence/k272/refused_report.py`: devel 6 of 6 fail; the fix passes 10 rounds (60 case runs), each call set
  done in 0.1 s or less.
- `tests/test_k272_append_second_fd.py 5` on the fix: PASS.
- Sliced client harnesses on the Mac: pass (`test_meta_flush_batch.py` does not build there, a Linux-only call).

## Limits

- Each switch from appending to extending the file by `write()` now publishes once. No rate measured.
- Only this mount's own appends. A `pwrite()` past another mount's open append waits for that mount (K211).
- An append whose reservation outcome is unknown and whose cancel is still owed (K191) is not noted: a `write()` past
  it is refused until the cancel is answered, as before.
- Anything else that leaves a size claim past an own open reservation still ends in `EIO` after 30 s a call; the
  leader's rule has no way out of that state.
- Not run: RDMA, direct I/O, `make test-long`, ASan, TSan on the mounted client, Valgrind.
