# K379C: truncate drain with the file's group leader split (host-run, Dec 18)

Row: [K379](../../status/k/K379.md) (VERIFY). Driver: `scripts/evidence/k379/truncate_drain.py` (not wired; host-run).
Tested source: commit c606d4313 (archive; the driver is the only change since f934ad87d's cells), xefs6, kernel 6.19.14-108.fc42.x86_64,
built `make EFS_FAULTS=1 all` plus the fault binaries. Four loopback members.

## Setup

- Group voters at four members (tests/k33_daemons.py voters_ok): group 0 on members 1-3, group 2 on members 2-4.
- The file's inode group is its shard parity (odd: group 0, even: group 2; efs_kv_anchor_shard).
- Split arm: that group's leader on the member hosting only that group (1 for group 0, 4 for group 2).
  Control arm: that group's leader on member 2, which hosts both.
- Write N MiB, fsync, ftruncate(0), fsync; fragment files counted across the four stores until back to the pre-write count
  (60 s bound).

## Results (one run each unless noted)

| Size | Inode group | Arm | Fragments after write | Drained in |
|---|---|---|---|---|
| 8 MiB | 0 | control | 192 | 2.5 s |
| 8 MiB | 0 | split | 192 | 2.5 s |
| 512 MiB | 0 | control | 12,504 | 5.6 s |
| 512 MiB | 0 | split | 12,504 | 6.1 s |

Verdict: not reproduced. Both arms drained within the bound at both sizes. The K379 reproducer (codex-2, four members) left
about 98,000 fragments for 32 s, about 4 GiB; not run here.

## Source note (for the K379 row)

The row cites a both-groups check at raft_host.c:13570. At the current head I found none in `host_gc_trunc_pass`
(src/server/raft_host.c:13753-13800) or in its caller's loop (14790-14835). The loop skips groups this member does not lead
(14807-14816) and runs the trunc pass for each group it leads. So the split in this cell (member 1 leads group 0 without a
group-2 replica) still runs the pass for its group, and the result is consistent with that code.

## 4 GiB run (the reproducer's scale), amd

Host amd (kernel 7.0.0-44-generic, 32 CPUs, /data1 with 185 GB free at start), tree commit 2ac27c573 (driver as of the
run; archive `/data1/efs/src/k379-4g-cells3`), EFS_FAULTS=1 build, member quota 6 GiB (K379_MIB=4096). Command:
`K379_MIB=4096 python3 scripts/evidence/k379/truncate_drain.py control split`, once per arm.

| Arm | File inode group | Group leaders (node ids) | Fragments after write | Drained in |
|---|---|---|---|---|
| control | 0 | group 0 on member 2 | 99,840 | 34.1 s |
| split | 0 | group 0 on member 1 (hosts only group 0) | 99,840 | 36.2 s |

Verdict: not reproduced at this size either. Both arms drained within the 60 s bound, and the split arm is not slower than control
by more than 2 s. The reproducer watched 32 s and saw no drain; here the drain takes about 34 to 36 s in both arms, so a 32 s
watch would end before the drain. The reproducer's own shape (its leader placement and timing) is not known to this cell.

Two runs failed before this one and are not counted: a 4 GiB single write returned short (ENOSPC on the 1 GiB default member quota).
