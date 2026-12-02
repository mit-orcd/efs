# K227: partial fcntl unlock at every byte, devel against the fix branch (Dec 1)

Row: [K227](../k/K227.md). Release gate: NOTRUN (facts only, no product change). **Verdict: on the branch
`9524dbc8d` every probe's range, type and errno equals the local tmpfs reference in all 17 states; the only difference
left is `l_pid` (EFS reports 0 where the reference reports the holder's pid). On devel `55df57d87` 3,740 of 17,680
probes differ in range, type or errno (two mounts).** RDMA NOTRUN.

## In operator terms

Two processes. A takes and changes record locks on a new file; B then probes bytes 0 to 259 one byte at a time, each
byte with `fcntl(F_GETLK)` for a write and for a read lock (what is reported: type, start, length, `l_pid`) and with
`fcntl(F_SETLK)` for a write and a read lock (0 or `EAGAIN`; a granted lock is released at once). Seventeen states: a
range locked; head, middle, tail, across-the-start and across-the-end unlocked; whole unlock (control); read locks with
the middle unlocked; part upgraded read to write; part downgraded write to read; whole upgraded; `l_len` 0 (to end of
file) alone and with tail, middle and head unlocked; two adjacent locks with the seam unlocked; a read and a write lock
side by side. 17 states x 260 bytes x 4 probes = 17,680 per layout. The reference runs the same sequence on a file in
`/dev/shm` (tmpfs; Linux kernel POSIX locks) with the same two processes.

On devel a partial unlock frees nothing: `unlock(90, 20)` of a 50-byte-start, 100-byte write lock still reports at
byte 90 `F_WRLCK` start 50 length 100 where POSIX reports `F_UNLCK`, `F_SETLK` at byte 90 returns `EAGAIN` where
POSIX grants it, and for the surviving head and tail POSIX reports the pieces (start 50 length 40; start 110 length 40)
where devel reports the original range. `unlock` of the whole lock (control) agreed. On the branch the pieces, the
merged and split ranges after upgrade or downgrade, and the `l_len` 0 cases agree at every byte: 0 differences in
range, type or errno.

## Result (probes that differ from the tmpfs reference, of 17,680)

| Layout | devel `55df57d87`: range/type/errno | `l_pid` only | branch `9524dbc8d`: range/type/errno | `l_pid` only |
|---|---|---|---|---|
| A on mount a, B on mount b | **3,740** | 1,030 | **0** | 3,130 |
| both on mount a | **3,540** | 1,030 | **0** | 3,130 |

The `l_pid` difference is every non-`F_UNLCK` `F_GETLK` answer (3,130 on the branch): EFS reports `l_pid` 0, the
tmpfs reference reports A's pid. POSIX says `l_pid` is the pid of a process holding the conflicting lock; a caller
that uses it (a lock-holder diagnostic) gets 0 on EFS. I did not check whether devel reports the same 0 outside these
states; it does in all 3,590 and 3,850 non-free answers measured here. Both layouts, both trees: `F_SETLK` of A's
operations returned 0 everywhere, as on the reference. Per state, per byte-run differences are in `report.txt` of each
cell of the archive (devel: 1,823 lines).

## Method

fcstor010 (loopback, TCP), three members, mounts on members 1 and 2, builds `-O3` from `6ede10a1e` plus `git diff` to
each head (blob hashes checked). Binaries: devel `efsd` `278087cf...`, `efs-fuse` `8fb4705f...`; branch `efsd`
`2399ecad...`, `efs-fuse` `6626b036...`. Driver
[`scripts/evidence/k227/ranges.py`](../../../scripts/evidence/k227/ranges.py) (written for this witness):

```sh
EFS_EVIDENCE_PORTS=19400-19499 python3 scripts/evidence/k227/ranges.py run <built tree> <out dir> /dev/shm/<ref dir> two one
```

Raw JSON and logs stay outside Git: Mac `~/efs-artifacts/k231-k227-witness-20261201/`
(`SHA256SUMS` SHA-256 `13ed8057b18b23bdb32ff92b231162c1cdc5ea038ddcfc648122e7262d39fcae`). An earlier run on `896433a54` (before the review fixes) gave the same counts. Reference was tmpfs only; ext4
or xfs NOTRUN (the same kernel lock code serves all three). Host cleaned.

NOTRUN: OFD locks, `flock()`, blocking `F_SETLKW`, more than two processes, a third mount, locks surviving a mount
restart, RDMA, lock ranges beyond 260 bytes or past end of file.

## Proposed text

- K227: "Witness (facts session, every byte of 17 states, two processes, two mounts, tmpfs reference): branch
  `9524dbc8d` 0 of 17,680 probes differ in range, type or errno (devel `55df57d87`: 3,740 of 17,680); `l_pid` of
  `F_GETLK` is 0 where the reference gives the holder's pid (3,130 probes) — open separately if it matters."
