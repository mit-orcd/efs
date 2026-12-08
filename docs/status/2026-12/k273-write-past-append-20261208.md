# K273: write() past an unpublished O_APPEND write() (Dec 8)

Item [K273](../k/K273.md), blocks alpha. Verdict: fix on `claude/k273-refused-report`, scoped checks PASS; stops at
VERIFY.

## In POSIX terms

One mount. Descriptor B (`O_APPEND`) `write()`s 100 bytes; before they are published, descriptor A `pwrite()`s past
the end of the file. Both calls succeed. Then `fsync()` returns -1 `EIO`, as do the `close()`s; the file's bytes are
never published. Expected: `fsync()` 0 with every byte stored. With the K272 fix a second `write(B)` also returns
`EIO`; before it, that append could succeed and overwrite the `pwrite()`'s bytes (K272's mechanism).

The "122 s" in the row is a total, not one call: the client log of the instrumented run shows four flush waits of
about 30 s (30.0 to 30.7) for each of the six files. In the one-chunk shapes the read afterwards returns `EIO` too.

## Cause

A reservation is open until its bytes are published, and while one is open the metadata leader refuses every
publication of the file whose size claim passes its end (`meta_apply/publish.c`, `pub_stage.c`). A REPORT claims one
size per file. After the extending `pwrite()` that size is past the reservation, in the append's own record too, so
the append can never be published and the reservation never closes.

All three shapes are this one cause. Instrumented run on `db6876768`, reserved end 100, every refusal one of the two
watermark checks (probes: `scripts/evidence/k273/probes.py`):

| Shape | Claim | Path | Client sees |
|---|---|---|---|
| two-chunks | 262244 | one set (W77 unit); pin and publish checks | `report-receipt rc=-35 phase=unit`, `report-loop rounds=41 rc=-13` |
| one-chunk | 1100 | single record | `report-busy phase=wait`, `report-loop busy=1 rc=-13` after ~30 s in one RPC |
| far | 525288 | single records | `phase=wait fail_rc=-13`, as one-chunk |

## Fix

Client only; no wire or format change, and the leader's rule is unchanged. The mount notes the end of each append it
stages. A `write()` that would end past that, while the append is not yet published, publishes the file first
(`efs_client_append_ahead`, called by `fuse_unit_begin`, which every non-append `write()` passes). The kernel runs
one extending write of a file at a time and the mount keeps the kernel writeback cache off, so no append of the mount
can be staged between that look and the write.

## Evidence

Source: devel `db6876768` against `d25015d85` (product change `7ec248a9b`) and `14b32b2ea` (a comment in `write.c`,
more tests). amd, 3 members on one host, TCP, buffered,
quota 1 GiB a member, `make EFS_FAULTS=1`, libfuse 3.18.3, gcc 15.2.0.

- Reproduce: `python3 tests/test_k273_write_past_append.py` (six shapes, ten alternations, an appender thread beside
  an extending thread; second mount compared). In `make test`: the K273 block of `tests/test_append_prepared.py`, red
  on devel at the first `-EIO` assertion. Its cache-state stub stands for `unit_chunk_state`; the mounted test runs
  the real one.
- Mounted test: devel fails all 8 cases (six shapes `EIO`, `alternate` and `threads` `EIO`); the fix passes.
- `scripts/evidence/k272/refused_report.py`: devel 6 of 6 fail; the fix passes 10 rounds (60 case runs), each call set
  done in 0.1 s or less.
- `tests/test_k272_append_second_fd.py 5` on the fix: PASS.
- On `14b32b2ea`: the mounted test with the `burst` case added (appends over several chunks, then `pwrite()` and
  `ftruncate()` past them) and the K272 test without its `fsync()` workaround both PASS. `burst` was not run on devel.
- `tests/test_append_prepared.py` passes plain, `--sanitize` (ASan, UBSan) and once built with TSan.
- `make -i test` on `d25015d85` against devel: both fail `src/meta/txn.c`'s frame limit and
  `test_b6_room_claimant.py` (ledger). Devel alone failed k102 (busy unmount). The fix alone failed
  `test_k90_unmount_enospc.py` (`close()` returned 0 where the test wants `ENOSPC`); in 10 alternating reruns that did
  not recur and both trees failed its unmount 5 or 6 times in 10. That test makes no `O_APPEND` call, so the new check
  returns at its zero count there. Five link errors in both runs came from building the tree with `EFS_FAULTS=1` first;
  those five tests pass on a clean build of `14b32b2ea`.
- Binaries, SHA-256 prefixes (`efs-fuse`, `tests/faults/efsd`, `efs-mgmt`): devel 551472e7a8864370, dd77aa8b0af922bf,
  c57c418e02f93df8; `d25015d85` facd3afdb013f0c5, 29fba76577935519, ab61a332c7777925; `14b32b2ea` d82794f5e2c5aa96,
  8e43a81a0c1a56c0, 61724919b60f0bed.
- Sliced client harnesses on the Mac: pass (`test_meta_flush_batch.py` does not build there, a Linux-only call).

## Limits

- Each switch from appending to extending the file by `write()` now publishes once. While any file with a staged
  append is open, every other `write()` of the mount also takes one global mutex briefly, on the path K260 and K261
  measure. No rate measured.
- That `write()` can now return the error of publishing the append, with nothing of its own stored.
- Only this mount's own appends. A `pwrite()` past another mount's open append waits for that mount (K211).
- An append whose reservation outcome is unknown and whose cancel is still owed (K191) is not noted: a `write()` past
  it is refused until the cancel is answered, as before.
- Anything else that leaves a size claim past an own open reservation still ends in `EIO` after 30 s a call; the
  leader's rule has no way out of that state.
- Not run: RDMA, direct I/O, `make test-long`, a sanitized mounted client, Valgrind.
