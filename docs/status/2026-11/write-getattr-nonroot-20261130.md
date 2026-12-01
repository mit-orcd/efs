# What the per-write attribute read costs a non-root writer (Nov 30)

A measurement of the set-ID clearing added by `f1f866d84` (in devel from `93154ed25`): `fuse_kill_privileges`
([namespace.c](../../../src/client/efs_fuse/namespace.c)) asks the metadata leader for the file's attributes before
every `write()` whose caller is not uid 0, and keeps no copy. No product change. No release gate applies; no K or W row
covers it.

**Verdict: measured, 28 of 28 runs completed, every `write()` returned its full count.** On this one host a non-root
process writing 4 KiB at a time makes **1/8 as many calls per second as before with one process and 1/7 with eight**.
uid 0 is unchanged for 4 KiB. For 1 MiB writes the before and after ranges overlap in every cell but one: non-root with
one process, 159 to 214 calls/s before and 150 to 156 after. uid 0, which sends no attribute read, fell in that cell
too, so the fall is not put down to the read (see below the rate table).

## In POSIX terms

`write()` returns the same counts and the file holds the same bytes; in these runs the only difference is time. Before
`write()` takes any byte from a non-root caller it now waits for one round trip to the metadata member (two for a 1 MiB
buffer that does not start on a page boundary). A 4 KiB `write()` went from 17 to 137 us with one process, and from 46
to 325 us in each of eight. POSIX sets no time limit.

By reading, not measured: if that read fails, `write()` returns its errno with nothing written (`EAGAIN` once the call's
30 s deadline has passed), and while the metadata leader does not answer, a non-root `write()` waits for it, where the
earlier client could take the bytes into its cache. A file with a set-ID bit also costs a `chmod` request on the first
write.

## Rates

Median of 5 runs (lowest to highest). "To close()" is bytes divided by the `write()` phase plus `fsync()` and `close()`.
MB is 10^6 bytes.

| Write, processes | Writer | `19229fbd3` calls/s | `524fd35d3` calls/s | after/before | MB/s, before → after | MB/s to close(), before → after |
|---|---|---|---|---|---|---|
| 4 KiB, 1 | non-root | 57,710 (56,774 to 59,440) | 7,274 (6,961 to 7,478) | 0.13 | 236 → 29.8 | 128 → 28.1 |
| 4 KiB, 1 | uid 0 | 58,506 (57,863 to 59,969) | 60,683 (58,106 to 61,476) | 1.04 | 240 → 249 | 124 → 132 |
| 4 KiB, 8 | non-root | 173,004 (166,067 to 181,184) | 24,627 (24,102 to 24,944) | 0.14 | 709 → 101 | 166 → 92.9 |
| 4 KiB, 8 | uid 0 | 169,127 (164,587 to 177,829) | 171,127 (157,494 to 180,966) | 1.01 | 693 → 701 | 167 → 170 |
| 1 MiB, 1 | non-root | 163 (159 to 214) | 152 (150 to 156) | 0.93 | 171 → 159 | 164 → 158 |
| 1 MiB, 1 | uid 0 | 196 (159 to 213) | 156 (147 to 170) | 0.80 | 206 → 164 | 174 → 153 |
| 1 MiB, 8 | non-root | 135 (122 to 135) | 143 (128 to 148) | 1.06 | 141 → 150 | 140 → 142 |
| 1 MiB, 8 | uid 0 | 133 (128 to 145) | 134 (125 to 146) | 1.01 | 139 → 141 | 138 → 139 |
| 1 MiB unaligned, 1 | non-root | 142 (134 to 157) | 148 (142 to 162) | 1.04 | 149 → 155 | 143 → 149 |
| 1 MiB unaligned, 1 | uid 0 | 138 (132 to 151) | 150 (144 to 155) | 1.09 | 144 → 157 | 138 → 147 |

- The 4 KiB cells write 98 to 156 MiB, so their `write()`-only rates are mostly the client taking bytes into its cache;
  the "to close()" column includes getting them stored. Longer writes than these were not run.
- 1 MiB with one process: every non-root run after is below every non-root run before. uid 0 also fell, from 196 to
  156 calls/s in the median, with overlapping ranges (159 to 213, then 147 to 170). The two heads differ in 19 source
  files, and the cause of the fall was not looked for. On `524fd35d3` itself non-root and uid 0 are 152 and 156.

## Attribute reads per `write()`

Two separate runs per head and writer, with profiling on (their rates are not in the table above). The count is the
mount's own (`EFS_RPC_PROF=1`, `getattr=`), taken between the first `write()` and the last return; both runs gave the
same counts.

| Write, processes | Non-root on `524fd35d3`: GETATTR sent per `write()` | Mean wait for the reply, us (2 runs) | `19229fbd3`, and uid 0 on either head |
|---|---|---|---|
| 4 KiB, 1 | 25,000 for 25,000 calls: 1 | 114, 119 | 0 |
| 4 KiB, 8 | 40,000 for 40,000: 1 | 249, 253 | 0 |
| 1 MiB, 1 | 1,024 for 1,024: 1 | 1,461, 1,237 | 0 |
| 1 MiB, 8 | 1,536 for 1,536: 1 | 1,986, 2,373 | 0 |
| 1 MiB unaligned, 1 | 2,048 for 1,024: 2 | 1,409, 1,385 | 0 |

- The wait accounts for the 4 KiB loss: 25,000 x 116 us is 2.9 s, and the `write()` phase grew by about 3.0 s
  (0.43 to 3.44 s). With eight processes, 40,000 x 251 us over 8 is 1.3 s against a growth of about 1.4 s.
- Members (`EFS_READ_PROF=1`, `ga=`): member 1, which led the group of every test file, counted all of them (24,991 and
  24,997 for 25,000; 39,970 and 39,973 for 40,000; the line prints every 1,000, so it is good to under 1,000). Members 2
  and 3 counted none, and no GETATTR was forwarded. `efs-mgmt io-stats` has no GETATTR class (chunk, disk and delete
  classes only), so it could not answer this.
- The unaligned buffer: by reading, the kernel passes it to the mount as two FUSE writes; the requests were not traced.
- `write()`, `fsync()` and `pread()` on a file unlinked while open succeeded for both writers on both heads (2 of 2).

## Rows and decisions

None found for a per-write attribute read or its cost: searched the K rows, work items, decisions, known errors, the
Nov 30 ledger entries and the POSIX limits page for set-ID, privilege and per-write GETATTR. The nearest is
[K64](../k/K064.md) (a permission question reads the owner's current row, not a cached one), which is about permission
checks, not about writes. The source comment gives the reason for asking on every write: libfuse 3.16 does not pass the
kernel's "clear set-ID" flag with a write.

## Setup

| Item | Value |
|---|---|
| Heads | `19229fbd3` (before) and `524fd35d3` (after), built `make -j20 all`, 9 and 10 compiler warnings |
| `efsd`, `efs-fuse` SHA-256, before | `08987185a957…`, `0a825d7fafc5…` |
| `efsd`, `efs-fuse` SHA-256, after | `ea37b2e68fb9…`, `2bdab65a32a7…` |
| Host | fcstor010, 24 cores, 250 GB, kernel 5.14.0-687.39.1.el9_8, private copy of the shared libfuse; idle before the series |
| Cluster | 3 members on loopback, TCP, `--writers 2 --quota 8G`, stores on `/tmp` (XFS on `/dev/md0`); group 0 led by member 1, group 2 by member 2, checked before and after every run |
| Transport | TCP (`EFS_TRANSPORT=tcp`). The runs' mount logs were deleted; a check after them with the same environment, on both heads, showed `transport tcp (EFS_TRANSPORT=tcp)` on the mount and all 3 members and no RDMA connection |
| Writers | non-root: uid 246111. uid 0: the whole run, members and mount included, under `unshare -Urm`, so uid 0 inside the mount's user namespace. Real root on the host: not run |
| Workload | a new mount per cell; each process `write()`s sequentially to its own new file: 4 KiB x 25,000 (1 process) or x 5,000 (8), 1 MiB x 1,024 or x 192 (8); buffers start on a page boundary except the unaligned cell (16 bytes past); size and last block of every file checked |
| Series | count x 2 then rate x 5, one cluster per head, writer and round, head order alternating by round, Nov 30 16:09 to 16:31 EST |
| Scripts | [write_rate.py](../../../scripts/evidence/write-getattr/write_rate.py) `a57f7b3afadf…`, [run_write.sh](../../../scripts/evidence/write-getattr/run_write.sh) `8a9de49f1076…`, [summarize.py](../../../scripts/evidence/write-getattr/summarize.py); hashes and behaviour as of `ecd9cec9f` (later extended for the [K220 page](k220-write-leader-network-20261130.md)) |

## Reproduce

On a Linux host with FUSE and unprivileged user namespaces, with both heads built (`make -j20 all`):

```
export EFS_EVIDENCE_PORTS=19400-19499
sh scripts/evidence/write-getattr/run_write.sh <tree 19229fbd3> <tree 524fd35d3> <out>/count count 2
sh scripts/evidence/write-getattr/run_write.sh <tree 19229fbd3> <tree 524fd35d3> <out>/rate rate 5
python3 scripts/evidence/write-getattr/summarize.py <out>
```

About 8 minutes for the counts and 13 for the rates. Stores are deleted after each good run (`EFS_RUN_RM`, default
`rm -rf`); a failed run's stores are kept and named. Raw results and logs: `~/efs-artifacts/write-getattr-20261130/`
on the Mac, hashes in `SHA256SUMS` there.

## Not measured

A real network between mount and member (each waiting `write()` then costs its round trip), RDMA, `O_APPEND`,
`O_DIRECT`, `O_SYNC`, files with set-ID bits, a halted member, several mounts, writes beyond 1.5 GiB. A real network,
RDMA and a stopped or killed metadata leader were measured later the same day:
[K220 page](k220-write-leader-network-20261130.md).
