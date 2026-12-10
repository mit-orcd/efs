# K255: the packer paused 30 s when a member said it was full (Dec 10 2026)

**For:** [K255](../k/K255.md). **Verdict:** VERIFY.

| owed item | result |
| --- | --- |
| a case that fails on demand | PASS: fails on `7e39eaf43` (devel `2e855776f` plus the test and its hook), passes on `ef8a511d8` |
| packer counters around a stall | PASS for the constructed stall; **NOTRUN** for a natural one |
| what the members hold after a failed `close()` | PASS (measured), with a separate finding below |
| a disk-backed run at a high fill rate | **NOTRUN**: the quota was never reached |

## In POSIX terms

A member's quota is full. `close()` of a new file with one 4 KiB `write()` has nowhere to put its bytes. The room comes
from the packer, which moves small files into segments. When a member refused a segment write because it was full, the
packer stopped packing that group for 30 s. Nothing freed room, `close()` blocked, and at the client's 30 s bound it
returned -1 `ENOSPC` (or 0 if the pause ended just before the bound).

With the fix such a refusal pauses the group for one packer pass interval (1 s). A network error or timeout still pauses
it for 30 s. No timeout, budget or bound was raised, and no sleep was added.

`close()` on a cluster that stays full still waits the client's 30 s before `ENOSPC` ([K176](../k/K176.md), unchanged).

## Cause

`pk_segment()` in `src/server/packer.c` set the group's pause after every failed or degraded segment write, whatever the
refusing member answered. A full member answers `EFS_ERR_QUOTA` (`segment_store.c`, quota plus reserve, or the device
floor). Two of the three sites are reached by that answer: segment written with two fragments (logged `written
degraded`), and fewer than two fragments stored (**logs nothing**; only `put_errors` rises). The third is the K41
spare-placement path, which needs more than three members.

## Measured, both trees

`tests/test_k255_packer_full.py`: three loopback members over TCP, 8 MiB quota each, packer pause at its default 30 s,
packer minimum age 500 ms, stores on XFS on NVMe. The new test hook `EFS_FAULT_DEST_FILE` `full segput` makes a member
answer a segment write as a full one does.

| case | `7e39eaf43` (devel + test) FAIL | `ef8a511d8` (fix) PASS |
| --- | --- | --- |
| all members refuse, cluster filled, refusal lifted: `close()` of a new file | -1 `ENOSPC` after 30.0 s | 0 after 2.0 s |
| `put_errors` / `degraded` / `admit_errors` at the lift, then after the `close()` | 2 / 0 / 0, 6 / 0 / 0 | 27 / 0 / 0, 27 / 0 / 0 |
| member 3 refuses throughout: files created after a degraded segment are packed after | 26.0 s | under 0.1 s |
| counters then | 2 / 2 / 0 | 3 / 3 / 0 |
| member 3's refusal lifted: `Protection: full`, 32 files read back | after 2.6 s, 0 wrong | after 2.6 s, 0 wrong |

The first row is the silent site (only `put_errors` rises, nothing is logged), the second the `written degraded` one. Two
of the four stalls of Dec 6 logged nothing. Inferred, not shown: that fits the first, but a timeout or network error at
the same site, and a failed admit proposal, are silent too and still pause 30 s.

While a member refuses, the packer now tries about once a second instead of once in 30 s, so `put_errors` rises faster,
and with one member full more segments are written with two fragments and rebuilt later (at most one pass a second a
group; before, one in 30 s).

## What the members hold after a failed close()

`scripts/evidence/create-stall/after_enospc.py`, devel `2e855776f` plus the hook: two files whose `close()` returned `ENOSPC`, one on a mount that
was then killed, one on a mount that stayed. Read through a third mount:

| when | writer still running | writer killed |
| --- | --- | --- |
| refusal still on | `stat()` `EIO`, `read()` returned 0 bytes | `stat()` and `read()` `EIO` |
| 2 s after it is lifted | size 0 | `EIO` |
| 10 s and 20 s after | size 4096, the bytes as written | `EIO` |

So the members hold the name but not the bytes. A mount that stays alive stores them after `close()` already said
`ENOSPC` (a neighbour of [K252](../k/K252.md)). **A file whose writer died stays unreadable, `stat()` and `read()` -1
`EIO`,** for at least the 20 s watched. POSIX expects `stat()` of an existing file to answer. Cause not looked at; not
changed here.

## Disk runs at a high fill rate: not reached

`create_saturation.py` (now samples the packer counters each second), devel `2e855776f`, stores on amd's `/data1`, which other
sessions kept 99.5 % busy (flush wait 5.5 to 5.8 ms):

| tree | shape, quota, seconds | files/s | highest used per member | counters | longest `close()` |
| --- | --- | --- | --- | --- | --- |
| devel | 4x8, 1 GiB, 60 | 37 | about 137 MiB | 0 / 0 / 0 | 1.8 s |
| devel | 4x64, 256 MiB, 90 | 24 | about 117 MiB | 0 / 0 / 0 | 10.3 s (`open()` up to 21.5 s) |

Neither filled the quota, so neither says anything about this stall. In the second run no file completed for stretches of
4 to 9 s well below the quota (seconds 17 to 29), with the counters at 0: not explained (the disk is a guess).

## Reproduction

Host: amd, 32 CPUs, Linux 7.0.0-44, gcc 15.2.0, Python 3.14.4, `/data1` XFS on NVMe, buffered I/O, TCP loopback, other
sessions' clusters running. sha256 (first 16 digits) `tests/faults/efsd`: `7e39eaf43` `750ef819f353ccb3`, `ef8a511d8`
`507344fd230e9a3a`; `efs-fuse`: `a50af0538c0244b4`, `fbf1df30ce581c5d`.

On a Linux host with FUSE, from a clean tree, `EFS_STORE_ROOT` a run directory on the data volume:

```bash
make -j16 all tests/faults/efsd
EFS_TRANSPORT=tcp python3 tests/test_k255_packer_full.py
python3 scripts/evidence/create-stall/after_enospc.py
python3 scripts/evidence/create-stall/create_saturation.py --seconds 90 --quota 256M --verify 4x64:1
```

For the red-before, check out `7e39eaf43`. The test is
not in the gate (its budget total is full); it is listed in `tests/test_make_test_recipe.py` `NOT_WIRED`. The scripts stop
their own clusters; remove the run directory afterwards.

## Checks

All on `ef8a511d8`.

- amd, TCP, live: `test_k255_packer_full`, `test_k37_segment_rebuild`, `test_k38_protection_now`,
  `test_b6_unavailable` (all modes, `full` has a member really at its quota), `test_k41_packer_placement`,
  `test_d4_progress`, `test_put_quota_reclaim`, `test_k176_full_store`: all PASS. B6, K37 and K38 shorten the pause to
  2 s, so they show that nothing broke, not that the fix acted on a really full member. No case asserts that a refusal
  other than "full" still pauses 30 s.
- amd, `make -i test`, fix against devel `2e855776f`: the same three `Error 1` on both (Makefile:874
  `test_k33_setup.py`, 925 `test_tmpdir_hygiene.py`, 953 `test_qualify_driver.py`); nothing new.
- Mac: the packer slicer tests (`test_pack_*.py`, `test_b6_log_accounting.py`), `make docs-check`,
  `test_env_inventory.py`, `test_candidate_run.py --check-plan`, `test_make_test_recipe.py`,
  `test_sanitizer_run.py`: PASS. No threaded harness changed, so no TSan run.

## Not checked

- A natural stall on a disk, and so which site starts it. If it is a failed admit proposal (`admit_errors`, the other
  silent site), this fix does not cover it: that site still pauses 30 s.
- The K41 spare path (more than three members) with a full member.
- A segment write that times out because the full member is slow to answer: it still pauses 30 s, and on Dec 6 members
  left status calls unanswered for 27 to 30 s.
- Why `efs-mgmt status` got no answer for 27 to 30 s during the Dec 6 tmpfs stalls.
- The cost of a member that stays full for a long time: the packer now tries each second (up to 8 segments a group), each
  try an admit and, when it stores too little, a cancel proposal; degraded segments pile up for the rebuild. Neither was
  measured over more than a minute.
- More than three members, RDMA.
