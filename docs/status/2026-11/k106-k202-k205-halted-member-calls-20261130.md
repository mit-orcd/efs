# K106, K202, K205: what ordinary calls cost while one member is halted (Nov 30)

Facts for [K106](../k/K106.md), [K202](../k/K202.md), [K204](../k/K204.md) and [K205](../k/K205.md). No product change, not a
release gate.

**Verdict: FAIL, by one call.** On `19229fbd3` one `ftruncate()` with a member stopped returned -1 `EBUSY` after 8.0 s
(section 2; POSIX has no `EBUSY` for it). Every other timed call returned the right result: no errno, wrong byte or
wrong name in any run on `4e655404b`, and the forced runs of section 1 passed their read-back 48 of 48. Many calls
took 5 to 20 s; POSIX sets no time limit for them, so those findings are delay.

**Three trees.** Section 1 was run on devel `19229fbd3` and again on `9a5b886d7`; section 2 is `19229fbd3`; sections
3 to 5 are `4e655404b`. `9a5b886d7` changes name lookup, permission checks at `open()` and the `REPORT` wait: only
section 1 was measured again on it, and the other results that involve those hold for the head they name.

## 1. The second mount's `open()`: 15.0 s in 11 of 24 runs, then 10 of 24 on a later head, TCP and RDMA

Setup: `scripts/evidence/k205/forced_prepare.py`, cases `after-abort-write` and `after-abort-truncate`, run unchanged
but for timing and stack sampling. Six members (the `EFS_FAULTS` build), group 0 led by member 2, group 2 by member 3;
two mounts through member 1; the second mount has `stat()`ed the file before the stop. Member 3 is stopped holding a
forwarded `PREPARE`, group 2's leadership is moved to member 4, and the second mount calls `open(O_WRONLY)` 5.7 to
7.8 s after the stop.

| Transport | Case | `19229fbd3`: runs, of them 15 s | `9a5b886d7`: runs, of them 15 s |
|---|---|---|---|
| TCP | write | 6, 3 | 6, 3 |
| TCP | truncate | 6, 2 | 6, 4 |
| RDMA | write | 6, 2 | 6, 2 |
| RDMA | truncate | 6, 4 | 6, 1 |

(Each row is one first run that doubled as the start check, then 5.) A slow `open()` took 15.005 to 15.012 s, a fast
one 0.001 to 0.005 s; every one returned a descriptor, on both heads. The call that followed on that descriptor
returned the full count and 0: `write()`+`fsync()` in 5.0 to 5.1 s (7.5 to 7.6 s in some fast-`open()` runs),
`ftruncate()` in 0.005 s or less.

The 15 s, the same in all 21 slow runs by the mount's log, with stacks 3, 8 and 13 s into the call:

| From the call's start | Waiting for | Log line at its end | Stack of the waiting thread |
|---|---|---|---|
| 0 to 5.0 s | member 3's answer to the connection hello (protocol declaration), first time | `node 3 refused or did not answer the protocol 9 declaration (rc=-6)` | `ll_lookup` … `efs_client_rpc_lookup_parent` < `rpc_send_recv_shard_once` < `efs_client_conn_get` < `efs_conn_declare` |
| 5.0 to 10.0 s | the same, second time, inside the **same** name lookup | the same line, then `inode-rpc: slow-ok type=43 attempts=1 … us=10004066` | as above |
| 10.0 to 15.0 s | the same, third time, now in the open itself | the same line | `ll_open` … `efs_open_acquire_fileid_mode` < `efs_client_lease_resume` < `efs_client_session_admit` < `efs_client_rpc_publication_session` < `efs_client_conn_get` < `efs_conn_declare` |

Three 5 s waits in a row for a stopped member that no longer leads the group; the mount dials it again each time,
and after the third the call goes on elsewhere and returns at once.

| First line about member 3 in the mount's log, from the stop on | `19229fbd3` | `9a5b886d7` |
|---|---|---|
| slow: the call's own first hello, 5.0 s into the `open()`; **nothing about member 3 before the call** | 11 | 10 |
| fast: a failed hello logged 0.07 to 1.1 s **before** the call | 4 | 5 |
| fast, `write` case: a failed hello logged 0.1 to 2.0 s **after** the `open()` returned, so under way during it | 7 | 7 |
| fast, `truncate` case: no such line | 2 | 2 |

In a fast run the `open()` itself did not wait for member 3, whether or not other activity on the mount was dialing
it. **Why one `open()` needs member 3 and another does not is not established**: the logs do not say where a request
that was not slowed went.

## 2. `fsync()`, `ftruncate()` and a later plain `open()` on `19229fbd3`

The cells a change to the resending of `PREPARE` could move, again on `19229fbd3`: `write()`+`fsync()` and
`ftruncate()`, 5 runs per cell, each call on its own mount, **2 calls started together per run** (section 3 had 10).
Seconds are median/worst of the calls begun 1 s after the stop; the same mounts' second calls at 20 s all took 0.03 s
or less with no errno. `write()` took 0.001 s everywhere.

| Call, transport, tree | 3: I1 | 3: I2 | 3: O1 | 3: O2 | 6: I1 | 6: I2 | 6: O2 | 6: O3 |
|---|---|---|---|---|---|---|---|---|
| `fsync` TCP `19229fbd3` | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.5/10.5** | **10.0/10.5** | **6.1/10.0** |
| `fsync` TCP `4e655404b` | **6.1/6.1** | **6.1/6.1** | **6.0/6.1** | **6.0/6.0** | **6.1/6.1** | **6.1/6.3** | **10.5/12.3** | **9.8/10.6** |
| `fsync` RDMA `19229fbd3` | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/10.5** | **6.1/10.6** | **10.8/12.6** |
| `fsync` RDMA `4e655404b` | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **10.3/12.1** | **6.1/9.2** |
| `ftruncate` TCP `19229fbd3` | **6.1/6.1** | **6.1/6.1** | 0.003/0.004 | 0.003/0.004 | 0.003/0.004 | **6.1/6.1** | **6.1/8.0** `EBUSY`×1 | 0.004/0.004 |
| `ftruncate` TCP `4e655404b` | **6.1/6.1** | **6.1/6.1** | 0.003/0.003 | 0.003/0.003 | 0.004/0.005 | **6.1/6.1** | **6.1/6.1** | 0.003/0.003 |
| `ftruncate` RDMA `19229fbd3` | **6.1/6.1** | **6.1/6.1** | 0.004/0.006 | 0.003/0.007 | 0.003/0.004 | **6.1/6.1** | **6.1/6.1** | 0.006/0.009 |
| `ftruncate` RDMA `4e655404b` | **6.1/6.1** | **6.1/6.1** | 0.003/0.01 | 0.01/0.01 | 0.004/0.007 | **6.1/6.1** | **6.1/6.1** | 0.003/0.01 |

The same cells are slow on both trees. One difference in size: `fsync` at `6: I2` reached 10.5 s in 3 of 10 runs on
`19229fbd3` against at most 6.3 s in 10 on `4e655404b` (5 runs per transport, 2 against 10 concurrent calls: not
enough to call it a change).

**The `EBUSY`** (`tcp-6-O2-1`): a shrinking `ftruncate()` of a 4 MiB file to 1 MiB + 100 bytes returned -1 `EBUSY`
after 8.0 s. In the other 49 six-member runs of the cells where `ftruncate` is slow (`N2`, `I2`, `O2` on `4e655404b`;
`I2`, `O2` on `19229fbd3`) the `GETATTR` that went unanswered had gone to member 2, the halted one; the mount's own cut
ended that wait and the call returned 0 after 6.1 s. In this run it had gone to member 1, which is running and leads
group 0. Member 1 logged that it cut a forwarded `GETATTR` to member 2 at its heartbeat mark
(`forward-cut rpc=47 to=1 why=mark`, the only such line in the run), 10.97 s after the stop; the call's 8 s budget ran
out 9.0 s after the stop. **Why this mount asked member 1, and what the request needed from group 2 (member 1 has no
vote there), are not established.** Count at `6: O2`: 1 of 10 on `19229fbd3` (1 of 5 TCP, 0 of 5 RDMA), 0 of 10 on
`4e655404b`; too few runs, with a different number of concurrent calls, to call it a change between the trees.
This is the symptom of [K204](../k/K204.md), whose invariant is that a leader change is waited out inside
`ftruncate()` and never reported as `EBUSY` (here the stopped member led group 2; on `4e655404b` this cell's group
gets a new leader within about 1 s, and this run logged no election line).
It is none of that row's three recorded causes as the page words them (a publication's marks blocking the shrink; the
serving member stopping inside the truncate; a `PREPARE` forwarded to a stopped leader, fixed in waves 166 and 175,
which this tree has): the request held here is a `GETATTR`. To count it: `inode-rpc: retry-stop type=47 ...
reason=deadline` in `m-ftruncate.log`, and `forward-cut rpc=47` in `n1.log`.

**A plain `open()` and `stat()` begun 7 s after the stop**, on mounts made before it, no test hooks (`6: O2`, `O3`,
TCP and RDMA, 5 runs each): 6.1 s in 20 of 20 for each call, then 0.001 s or less for the same mount's second call at
20 s. Each mount sends its `LOOKUP` on a connection it already had to the stopped member and pays the same one cut as at
1 s (`node-waiter-cut: conns=1 dials=0`, `retry LOOKUP why=recv`, no connection hello): a mount that has made no call
since the stop has not learned of it 7 s later. This is not section 1's 15 s, where the waits are three new dials.

## 3. Every ordinary call while one member is halted (`4e655404b`)

Seconds are median/worst of 5 runs; bold is a worst over 3 s. Column = members : condition. The digit is the halted
member's number. `N` it leads no metadata group, `I` it leads group 0 (the group of every test file and directory: odd
inode numbers), `O` it leads group 2; `D5` (six members) member 5, which has no metadata vote. Six members: group 0
voters 1, 2, 3; group 2 voters 2, 3, 4. Mounts go through member 1, except the new mounts. In the control without
mounts a running member led the halted member's group 0.51 to 0.84 s after the stop (42 of 42 runs, polled with
`efs-mgmt raft-status`).

The calls of one run start together, each on a mount of its own made before the stop (10 mounts), 1 s after the stop
and again on other targets 20 s after it. **A "20 s" cell is that mount's second call**, made after its first one had
met the stopped member; no cell of these tables is a mount's first call that late. The `new mount` rows come from
separate runs that time nothing else: `mount` = endpoints in member order, `halted first` = the halted member's
endpoint first; `first_stat` = the first `stat()` on that new mount.

#### TCP: calls begun 1 s after the stop (new mounts: started 1 s after it)

| call | 3: N1 | 3: N2 | 3: I1 | 3: I2 | 3: O1 | 3: O2 | 6: N1 | 6: N2 | 6: I1 | 6: I2 | 6: O2 | 6: O3 | 6: D5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| open | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | **6.1/6.1** | **6.1/6.1** | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | **6.1/6.1** | **6.1/6.1** | 0.001/0.001 |
| open_creat | 0.001/0.02 | 0.02/0.02 | 0.001/0.004 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.001/0.02 | 0.001/0.004 | 0.004/0.004 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.02/0.02 |
| stat | 0.000/0.001 | 0.001/0.001 | 0.000/0.001 | 0.000/0.000 | **6.1/6.1** | **6.1/6.1** | 0.000/0.001 | 0.001/0.001 | 0.000/0.001 | 0.000/0.001 | **6.1/6.1** | **6.1/6.1** | 0.000/0.001 |
| open(), stat() of a 1 MiB file, alone | - | - | - | - | - | **6.1/6.1** | - | **10.0/11.0** | - | **0.001/10.1** (2 of 5 slow) | **6.1/6.1** | **6.1/6.1** | - |
| readdir | 0.02/0.02 | 0.02/0.02 | 0.004/0.004 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.02/0.02 | 0.004/0.004 | 0.004/0.004 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.02/0.02 |
| read_cold | **5.0/5.0** | **5.0/5.0** | **6.1/6.1** | **6.1/6.1** | **5.0/5.0** | **5.0/5.0** | **5.0/5.0** | **14.6/14.7** | **6.1/6.1** | **6.1/6.1** | **14.9/16.0** | **5.0/5.0** | **5.0/5.0** |
| read_cached | 0.003/0.003 | 0.003/0.003 | **6.1/6.1** | **6.1/6.1** | 0.003/0.003 | 0.003/0.003 | 0.003/0.003 | **9.6/9.7** | **6.1/6.1** | **6.1/6.1** | **9.9/11.0** | 0.003/0.003 | 0.003/0.003 |
| write | 0.01/0.01 | 0.01/0.01 | 0.001/0.001 | 0.001/0.001 | 0.01/0.01 | 0.01/0.01 | 0.01/0.01 | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.01/0.01 | 0.01/0.01 |
| fsync | **6.1/7.0** | **7.0/7.0** | **6.1/6.1** | **6.1/6.1** | **6.0/6.1** | **6.0/6.0** | **7.0/7.0** | **7.0/10.5** | **6.1/6.1** | **6.1/6.3** | **10.5/12.3** | **9.8/10.6** | **7.0/7.0** |
| unlink | 0.002/0.002 | 0.002/0.004 | 0.002/0.003 | 0.002/0.003 | **6.1/6.1** | **6.1/6.1** | 0.004/0.004 | **9.6/9.6** | 0.003/0.005 | **0.002/9.7** | **6.1/6.1** | **6.1/6.1** | 0.003/0.004 |
| rename | 0.005/0.005 | 0.005/0.005 | 0.003/0.004 | 0.003/0.004 | **6.1/6.1** | **6.1/6.1** | 0.005/0.005 | **9.6/9.7** | 0.005/0.006 | **0.004/9.7** | **6.1/6.1** | **6.1/6.1** | 0.004/0.005 |
| ftruncate | 0.003/0.004 | 0.003/0.004 | **6.1/6.1** | **6.1/6.1** | 0.003/0.003 | 0.003/0.003 | 0.004/0.004 | **6.1/6.1** | 0.004/0.005 | **6.1/6.1** | **6.1/6.1** | 0.003/0.003 | 0.004/0.004 |
| mount | **19.6/19.6** | **3.1/3.1** | **19.6/19.6** | **3.1/3.1** | **19.6/19.6** | **3.0/3.1** | **19.6/19.6** | **3.0/13.0** | **19.5/19.6** | **3.0/3.1** | **3.1/13.1** | **3.1/3.1** | **3.1/3.1** |
| first_stat | **5.0/5.0** | 0.000/0.000 | **0.000/5.0** | 0.000/0.001 | **5.0/5.0** | 0.000/0.000 | 0.000/0.000 | **5.0/5.0** | 0.000/0.000 | **5.0/5.0** | **5.0/5.0** | 0.001/0.001 | 0.001/0.001 |
| mount (halted first) | **19.6/19.6** | **6.6/6.6** | **19.6/19.6** | **6.6/6.6** | **19.6/19.6** | **6.5/6.6** | **19.6/19.6** | **6.6/16.6** | **9.6/19.6** | **16.6/16.6** | **16.6/16.6** | **6.6/6.6** | **6.6/6.6** |
| first_stat (halted first) | **0.001/5.0** | 0.000/0.000 | **0.000/5.0** | 0.000/0.001 | 0.000/0.001 | 0.000/0.000 | 0.000/0.001 | **5.0/5.0** | 0.000/0.000 | **0.001/5.0** | **0.001/5.0** | 0.001/0.001 | 0.001/0.001 |

TCP, begun 20 s after the stop: every other call took 0.05 s or less; the rest:

| call | 3: N1 | 3: N2 | 3: I1 | 3: I2 | 3: O1 | 3: O2 | 6: N1 | 6: N2 | 6: I1 | 6: I2 | 6: O2 | 6: O3 | 6: D5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fsync | 0.006/0.007 | 0.007/0.01 | 0.007/0.01 | 0.006/0.01 | 0.007/0.01 | 0.007/0.01 | 0.01/0.01 | 0.006/0.01 | 0.01/0.01 | 0.01/0.01 | 0.007/0.01 | 0.006/0.01 | **0.01/5.0** |
| mount | **19.6/19.6** | **3.1/3.1** | **19.6/19.6** | **3.1/3.1** | **19.6/19.6** | **3.0/3.1** | **19.5/19.6** | **13.0/13.1** | **9.6/19.6** | **3.1/13.0** | **13.1/13.1** | **3.0/3.1** | **3.1/3.1** |
| first_stat | **5.0/5.0** | 0.000/0.000 | **0.001/5.0** | 0.000/0.000 | **5.0/5.0** | 0.000/0.000 | 0.000/0.001 | **0.001/5.0** | 0.000/0.001 | **5.0/5.0** | **0.001/5.0** | 0.001/0.001 | 0.001/0.001 |
| mount (halted first) | **19.6/19.6** | **6.6/6.6** | **19.6/19.6** | **6.6/6.6** | **19.6/19.6** | **6.6/6.6** | **9.6/19.6** | **6.6/16.6** | **9.6/19.6** | **16.6/16.6** | **16.5/16.6** | **6.6/6.6** | **6.6/6.6** |
| first_stat (halted first) | **0.001/5.0** | 0.000/0.000 | **5.0/5.0** | 0.000/0.000 | **0.000/5.0** | 0.000/0.000 | 0.001/0.001 | **5.0/5.0** | 0.000/0.000 | **0.001/5.0** | **0.001/5.0** | 0.001/0.001 | 0.001/0.001 |

#### RDMA: calls begun 1 s after the stop (new mounts: started 1 s after it)

| call | 3: N1 | 3: N2 | 3: I1 | 3: I2 | 3: O1 | 3: O2 | 6: N1 | 6: N2 | 6: I1 | 6: I2 | 6: O2 | 6: O3 | 6: D5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| open | 0.001/0.001 | 0.001/0.001 | 0.001/0.004 | 0.001/0.001 | **6.1/6.1** | **6.1/6.1** | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.001/0.004 | **6.1/6.1** | **6.1/6.1** | 0.001/0.001 |
| open_creat | 0.004/0.02 | 0.02/0.02 | 0.004/0.004 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.004/0.02 | 0.004/0.004 | 0.004/0.004 | 0.004/0.005 | **6.1/6.1** | **6.1/6.1** | 0.004/0.02 |
| stat | 0.001/0.001 | 0.001/0.001 | 0.000/0.004 | 0.001/0.001 | **6.1/6.1** | **6.1/6.1** | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.001/0.004 | **6.1/6.1** | **6.1/6.1** | 0.001/0.001 |
| open(), stat() of a 1 MiB file, alone | - | - | - | - | - | **6.1/6.1** | - | **10.8/10.9** | - | **9.0/9.9** (3 of 5 slow) | **6.1/6.1** | **6.1/6.1** | - |
| readdir | 0.02/0.02 | 0.02/0.02 | 0.004/0.004 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.02/0.02 | 0.004/0.004 | 0.004/0.004 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.004/0.02 |
| read_cold | **5.0/5.0** | **5.0/5.0** | **6.1/6.1** | **6.1/6.1** | **5.0/5.0** | **5.0/5.0** | **5.0/5.0** | **14.2/15.8** | **6.1/6.1** | **6.1/6.1** | **14.4/15.4** | **5.0/5.0** | **5.0/5.0** |
| read_cached | 0.003/0.004 | 0.003/0.003 | **6.1/6.1** | **6.1/6.1** | 0.003/0.004 | 0.004/0.005 | 0.003/0.003 | **9.2/10.8** | **6.1/6.1** | **6.1/6.1** | **9.4/10.4** | 0.003/0.005 | 0.006/0.006 |
| write | 0.01/0.01 | 0.01/0.01 | 0.001/0.001 | 0.001/0.001 | 0.01/0.01 | 0.001/0.01 | 0.01/0.01 | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.001/0.001 | 0.01/0.01 | 0.001/0.01 |
| fsync | **6.1/6.1** | **7.0/7.0** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **6.1/6.1** | **7.0/7.0** | **6.3/10.5** | **6.1/6.1** | **6.1/6.1** | **10.3/12.1** | **6.1/9.2** | **7.0/7.0** |
| unlink | 0.002/0.01 | 0.004/0.006 | 0.003/0.006 | 0.003/0.003 | **6.1/6.1** | **6.1/6.1** | 0.003/0.006 | **9.2/10.8** | 0.004/0.006 | **9.3/10.4** | **6.1/6.1** | **6.1/6.1** | 0.01/0.01 |
| rename | 0.004/0.005 | 0.005/0.005 | 0.004/0.006 | 0.004/0.004 | **6.1/6.1** | **6.1/6.1** | 0.004/0.005 | **9.2/10.8** | 0.005/0.006 | **9.3/10.4** | **6.1/6.1** | **6.1/6.1** | 0.01/0.01 |
| ftruncate | 0.006/0.007 | 0.004/0.006 | **6.1/6.1** | **6.1/6.1** | 0.003/0.01 | 0.01/0.01 | 0.007/0.007 | **6.1/6.1** | 0.004/0.007 | **6.1/6.1** | **6.1/6.1** | 0.003/0.01 | 0.01/0.01 |
| mount | **19.6/19.6** | **3.1/3.1** | **19.6/19.6** | **3.1/3.1** | **19.6/19.6** | **3.0/3.1** | **9.7/19.6** | **3.1/13.1** | **19.6/19.7** | **13.1/13.1** | **13.1/13.1** | **3.0/3.1** | **3.1/3.1** |
| first_stat | **0.001/5.0** | 0.001/0.001 | **5.0/5.0** | 0.001/0.004 | **5.0/5.0** | 0.000/0.001 | 0.001/0.001 | **5.0/5.0** | 0.000/0.001 | **0.004/5.0** | **0.007/5.0** | 0.004/0.02 | 0.004/0.004 |
| mount (halted first) | **19.6/19.6** | **6.6/6.6** | **19.6/19.6** | **6.6/6.6** | **19.6/19.6** | **6.6/6.6** | **9.6/19.6** | **16.5/16.6** | **19.5/19.7** | **6.6/16.6** | **16.5/16.6** | **6.6/6.6** | **6.6/6.6** |
| first_stat (halted first) | **5.0/5.0** | 0.001/0.001 | **0.001/5.0** | 0.001/0.001 | **0.003/5.0** | 0.000/0.001 | 0.001/0.001 | **0.004/5.0** | 0.000/0.001 | **5.0/5.0** | **0.004/5.0** | 0.004/0.007 | 0.004/0.004 |

RDMA, begun 20 s after the stop: every other call took 0.05 s or less; the rest:

| call | 3: N1 | 3: N2 | 3: I1 | 3: I2 | 3: O1 | 3: O2 | 6: N1 | 6: N2 | 6: I1 | 6: I2 | 6: O2 | 6: O3 | 6: D5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fsync | 0.007/0.01 | 0.01/0.01 | 0.01/0.03 | 0.01/0.01 | 0.01/0.01 | 0.007/0.01 | 0.01/0.01 | 0.01/0.01 | 0.007/0.03 | 0.01/0.03 | 0.007/0.01 | 0.01/0.01 | **0.02/5.0** |
| mount | **19.6/19.6** | **3.1/3.2** | **19.6/19.7** | **3.1/3.1** | **19.6/19.7** | **3.0/3.1** | **9.6/19.6** | **3.1/13.0** | **19.5/19.6** | **13.0/13.1** | **13.1/13.2** | **3.1/3.1** | **3.1/3.1** |
| first_stat | **5.0/5.0** | 0.001/0.001 | **5.0/5.0** | 0.001/0.001 | **0.000/5.0** | 0.000/0.000 | 0.002/0.003 | **5.0/5.0** | 0.000/0.006 | **0.004/5.0** | **0.006/5.0** | 0.004/0.004 | 0.004/0.004 |
| mount (halted first) | **19.6/19.6** | **6.6/6.6** | **19.6/19.7** | **6.6/6.6** | **19.6/19.7** | **6.6/6.6** | **9.6/9.6** | **6.6/16.6** | **19.6/19.6** | **6.6/16.6** | **6.6/16.6** | **6.6/6.6** | **6.6/6.6** |
| first_stat (halted first) | **0.003/5.0** | 0.001/0.002 | **5.0/5.0** | 0.000/0.001 | **0.004/5.0** | 0.000/0.001 | 0.003/0.003 | **5.0/5.0** | 0.000/0.000 | **5.0/5.0** | **5.0/5.0** | 0.004/0.004 | 0.004/0.004 |

Single-call controls agree with these cells (40 of 40 runs). The `1 MiB file` row is `open()` and `stat()` of a
larger target timed with no other call: at `6: N2` and `6: I2` it is slow where the 4 KiB file in the 10-mount runs
was not. Why is **not established** (file size and concurrency both differ).

## 4. Each slow cell: what the mount waited on, and its row

"On `4e655404b`" says whether a merged change for that wait is in the tested tree. Row assignments for B, D2 and G are
the tech lead's rulings (Nov 30).

| # | Cells (both transports unless said) | s | What the mount waited on, by its log and stacks | Row | On `4e655404b` |
|---|---|---|---|---|---|
| A | `open`, `open_creat`, `stat`, `readdir`, `unlink`, `rename` at `O1`, `O2`, `O3`; `ftruncate` at `3: I1`, `I2` and `6: N2`, `I2`, `O2`; `read_cold`, `read_cached` at `I1`, `I2`; `fsync` at `3: I1`, `I2`, `O1`, `O2` and `6: I1`, `I2` (at 3 members also `PUT degraded`) | 6.0 to 6.1 | Its own request, sent to the halted member after the stop: `node-waiter-cut` (1 s silence, then a 5 s probe), then `retry LOOKUP` / `GETATTR` / `REPORT` or `put-ticket: lost exchange`, answered elsewhere | K106 (a) | The cut is in; about 6 s is what it leaves |
| B | `read_cold` at `N`, `O` (3 members), `6: N1`, `D5`, `O3` | 5.0 | A data-fragment GET to the halted member, fixed 5000 ms bound (`get_two_parallel`, `src/client/read.c`), then the parity fragment and correct bytes. **Nothing is logged**: a gap in the log | K106, a fact of the class of (a) | No change |
| C | `6: N2`, `I2`: `unlink`, `rename`; and `open`/`stat` of the 1 MiB file | 9 to 11 | A `LOOKUP` that member 1 (no vote in group 2) forwards to the halted member until member 1 marks it down (`forward-cut rpc=43 to=1 why=mark`); the mount logs `slow-ok LOOKUP attempts=1`. In all 20 ten-mount runs of `6: N2` and `I2`, `unlink`/`rename` were slow exactly when member 1 logged these cuts; the same for the 1 MiB `open`/`stat` in all ten `I2` runs timed alone | K205 | The 30 s wait is gone; the wait until the mark remains |
| C2 | `6: N2`, `O2`: `read_cached` | 9 to 11 | `read()` of a cached file: `GETCHUNKS` forwarded the same way (`forward-cut rpc=69 to=1 why=mark`), mount stack in `efs_client_rpc_getchunks_fileid` (read in two `N2` single-call runs; `O2` by the same cell times, its stack not read) | as C | as C |
| C3 | `6: N2`, `O2`: `read_cold` | 14 to 16 | C2, then B | K205, K106 | as C and B |
| D | `fsync` at `3: N1`, `N2` and `6: N1`, `D5` | 6.1 to 7.0 | The data upload: `PUT degraded` or a connection hello the halted member does not answer (`D5` 5 of 5 per transport), then `placing again`; some runs also cut a `REPORT` (A) | K106 (b)/(c) | Partly |
| D2 | `D5` `fsync` begun **20 s** after the stop | 5.0 in 4 of 10 | The same 5 s hello, paid again: section 5 | K106 (b), seen again | No change |
| E | `fsync` at `6: O2`, `O3`; the slow runs of `6: N2` | 6 to 12 | The cut of A, then a further wait. At `O2` the mount asks another member for its PUT ticket and member 1 forwards that to the halted member until its down mark: in 3 TCP runs with stacks the call ended 0.01 and 0.08 s after member 1's mark in two and 1.6 s after it in one (that run also placed two chunks again away from member 1; not explained). `O3` and `N2` were not stack-sampled: their second wait is **not established** | K106 (a), then C. [K204](../k/K204.md) lists `fsync()` up to 12 s with a member stopped as seen, not looked into | Partly |
| F | new mount | 3 to 19.6 | A chain of waits on the halted member, each in the mount's log: 3 s first endpoint, 3 to 3.5 s protocol check, 3 s membership view (halted member 1), then 0, 1 or 2 session-start hellos of 5 s (what decides that number is not established) | K202 | Down to this (wave 156) |
| G | `first_stat` on a new mount | 5.0 in some runs | After `fuse serving`: one 5 s hello to the halted member inside a `LOOKUP` (`slow-ok type=43 attempts=1 us=5000…`) | K106 (b), seen again; K202 | No change |
| H | `19229fbd3`, `6: O2`, TCP: `ftruncate`, 1 of 5 | 8.0, `EBUSY` | The wait of C on the truncate's `GETATTR`, longer than the truncate's own 8 s budget (`efs_fuse_truncate_ino`, `src/client/efs_fuse/namespace.c`): section 2 | [K204](../k/K204.md) (recorded there as one more refused shrink, not one of its three causes); the wait is K205's | not seen there (0 of 10) |

No run met `EIO` or `EAGAIN` ([K171](../k/K171.md), [K172](../k/K172.md)). A killed member ([K148](../k/K148.md)) was
not exercised. `utimens()` and `O_APPEND` `write()` are the K205 session's measurements; there is no cell for them here.
The mount's wording for a member that is only stopped is `refused or did not answer … (rc=-6): incompatible server`.

## 5. Why a stopped member is dialed again: `D5`, `fsync()` begun 20 s after the stop

**It was never marked down.** The 10 runs of `6: D5` split on one number, the 5 s protocol-declaration failures for
member 5 that the `write()`+`fsync()` mount logged during its first `fsync()`, one per chunk of the file that needed
member 5:

| Failures logged in the first `fsync()` | Runs | Second `fsync()`, 20 s after the stop | More failures logged |
|---|---|---|---|
| 3 | 4 (`rdma-1`, `rdma-4`, `tcp-2`, `tcp-5`) | 4.988 to 4.990 s | 1 or 2 |
| 4 | 6 | 0.007 to 0.019 s | none |

By reading `src/client/node_cache.c`:

* a marked member is not dialed, so the second call's dial shows there was no mark when it was made;
* no earlier mark can have been cleared: each clear needs the member to answer (a stopped one cannot; this covers
  `efs_client_node_reprobe` and the background probe), or the 30 s to pass (a mark from the first `fsync()` runs past
  the second call), or the forced clear (its one caller prints `clearing down-marks`: absent from all 10 logs), or the
  table's initialisation, which runs in mount bootstrap;
* **a dial that gets no answer counts one failure, and the mark needs 4** (`EFS_NODE_DOWN_FAILS`), then lasts 30 s;
* **a silent probe made for a request that is waiting for its reply marks the member at once**
  (`efs_client_conn_await_reply` sets the count to the threshold). No `node-waiter-cut` line is in these 10 logs: no
  request of these mounts was left waiting on member 5, only dials.

So a mount that only ever dials a stopped member keeps paying 5 s per dial until it has 4 failures, while a mount with
a request in flight to it learns after one probe. The failure count and the mark are not logged themselves: the count
is the log's lines, the threshold is the code's.
The `refused or did not answer` line is printed at most 5 times per mount process, so a count of 5 may hide more.
To count: in each `m-write_fsync.log` of `<out>/m6/*-6-D5-*`, the lines `node 5 refused or did not answer` before the
first `fsync-split` line, and after it.

Section 1's three waits are also three dials in a row, one short of that threshold (a reading: each went out, so the
mark was not set when it began; the count on that mount was not measured). The tech lead's ruling (Nov 30): section 1
is [K205](../k/K205.md)'s owed `open()`; its waits, D2 and G are [K106](../k/K106.md) (b) seen again.

## 6. Withdrawn

* The new-mount times of the first 120 runs (up to 28.4 s) and the stacks sampled in them: the harness delayed the new
  process (each of 240 printed its first line within 18 ms of another call's `fsync()` returning). The tables use only
  the separate mount runs.
* `write_fsync` stacks of the single-call control runs, for the same reason.

## 7. Limits and NOTRUN

* One host, loopback (TCP) or the host's own RoCE port (RDMA); the halted member is resumed only after all calls.
* A call in flight at the instant of the stop was not measured: in sections 2 to 5 calls begin 1 s, 7 s or 20 s after
  it (section 1: 5.7 to 7.8 s), and a 20 s call is always the mount's second.
* Section 2's `EBUSY` is one run. The truncate failed in its `GETATTR` (stack and code), so no size change was sent;
  the file's size was **not read back**, and the run's stores are deleted.
* Foreground mounts only, through member 1 (at six members member 2 votes in both groups); every test inode odd.
* `eu-stack` pauses a process briefly for each sample.
* Not run: separate hosts, nine members, a killed (not stopped) member, two halted members, load. On `9a5b886d7`
  only section 1 was run, and two single runs that check the section 3 harness there (`3: O2` TCP, `6: O3` RDMA;
  `open()`, `write()`+`fsync()`, `ftruncate()`: no errno, `open()` 6.1 s, `fsync()` 6.1 and 12.6 s).

## 8. Reproduce

Linux, FUSE, `eu-stack`, Python 3.9 or newer, 100 free ports, an RDMA device for `rdma`. Build `make all` (section 1
also `make tests/faults/efsd`). `H=scripts/evidence/halted-member`; `export EFS_EVIDENCE_PORTS=19400-19499
EFS_RDMA_DEV=mlx5_0`; a cell is `<tcp|rdma>:<3|6>:<condition>`. The harness is
`scripts/evidence/halted-member/halted_calls.py` (its header defines the calls, conditions and checks); the runners are
`scripts/evidence/halted-member/run_halted.sh` and `scripts/evidence/halted-member/run_open_after_abort.sh` (around
`scripts/evidence/halted-member/open_after_abort.py`, which needs a tree that has
`scripts/evidence/k205/forced_prepare.py`, devel from `19229fbd3`); `scripts/evidence/halted-member/summarize.py` prints the tables.

```sh
sh $H/run_open_after_abort.sh <tree> <out>/open 6 19400-19499                       # section 1, 24 runs
EFS_HALT_TAG=new sh $H/run_halted.sh <tree> <out>/dev 5 "<3:I1 I2 O1 O2, 6:I1 I2 O2 O3, both>" write_fsync ftruncate   # section 2
EFS_HALT_FIRST_AT=7 EFS_HALT_TAG=solo-at7 sh $H/run_halted.sh <tree> <out>/at7 5 "tcp:6:O3 rdma:6:O3 tcp:6:O2 rdma:6:O2" open stat
sh $H/run_halted.sh <tree> <out>/m3 5 "<cells: 3 members, N1 N2 I1 I2 O1 O2, both transports>"
sh $H/run_halted.sh <tree> <out>/m6 5 "<cells: 6 members, N1 N2 I1 I2 O2 D5, both>"
sh $H/run_halted.sh <tree> <out>/o3 5 "tcp:6:O3 rdma:6:O3"
EFS_HALT_TAG=mounts sh $H/run_halted.sh <tree> <out>/mounts 5 "<the 24 cells of m3 and m6>" mount mount_halted_first   # and 6:O3 into <out>/mounts-o3
EFS_HALT_LOOKUP_BYTES=1048576 EFS_HALT_TAG=solo-open1m sh $H/run_halted.sh <tree> <out>/open1m 5 "<3:O2 6:N2 6:I2 6:O2 6:O3, both>" open stat
EFS_HALT_TAG=election sh $H/run_halted.sh <tree> <out>/election 3 "<3:I1 I2 O1 O2, 6:I1 I2 O2, both>" election
EFS_HALT_TAG=solo-fsync-stacks EFS_HALT_MEMBER_STACKS=1 EFS_HALT_SAMPLE_AT=3.5,9 sh $H/run_halted.sh <tree> <out>/fsync-stacks 3 "tcp:6:O2" write_fsync
python3 $H/summarize.py <out>/m3 <out>/m6 <out>/o3 <out>/mounts <out>/mounts-o3      # the tables
```

Checks and bounds: each call's errno and what it returned (bytes, names, sizes) are verified; a call running over 120 s
is reported as blocked and the member resumed; a run is bounded by `timeout` 900 s (section 1: 300 s). Cleanup: the
scripts resume the member, stop their own processes, delete each run's stores (`EFS_HALT_RM`; on ORCD hosts
`"$HOME/bin/edelete --force --delete"`), name any mount left and print how many listeners remain on the ports.

Runs, all verdict RUN: 10-mount calls 130 (`m3` 60, `m6` 60, `o3` 10); new mounts 130; single-call controls 40;
1 MiB `open`/`stat` 50; election 42; `fsync` stacks 3. Section 1: 24, all PASS. Section 2: 80, then 20.

## 9. Tree, build, environment, evidence

| Tree | Build | SHA-256 (first 16) |
|---|---|---|
| `4e655404b` (base `6ede10a1e` + `git diff --binary`; 4,907 files blob-checked, 0 differ; 9 warnings) | `efsd`, `efs-fuse`, `efs-mgmt` | `50d9308571325e20`, `2afce10786cfe0f3`, `52704f05557ffec1` |
| `19229fbd3` (same method; 4,942 files, 0 differ; 10 warnings) | `efsd`, `tests/faults/efsd`, `efs-fuse`, `efs-mgmt` | `ef219747d156ebb8`, `4983183d558bfba1`, `c216d7e727d8c281`, `341a09bd744c1118` |
| `9a5b886d7` (same method; 5,023 files, 0 differ; 11 warnings) | `efsd`, `tests/faults/efsd`, `efs-fuse`, `efs-mgmt` | `873153fbd20b28e6`, `7fbc0d968d33c839`, `fd6b2dfb1de3ab60`, `4389e9e46388503d` |

Script commits per series: 10-mount calls `b2b933b36`; single-call controls `9f4699efc`; 1 MiB, election, mounts
`3e8bd7615`; `O3` and `fsync` stacks `196809009`; section 1 `cca076c4e` with `forced_prepare.py` of `19229fbd3`
(SHA-256 `353a47b3877e2e0c`); section 2 `cca076c4e` (`write()`+`fsync()`, `ftruncate()`) and `b8b40910a` (the 7 s series); section 1 on
`9a5b886d7`: `7ca22c912` (`open_after_abort.py` follows that head's `forced_prepare.py`, SHA-256
`b79866604b7c8f62`, and still matches the older one).

Host `fcstor010`: kernel 5.14.0-687.39.1.el9_8, 24 CPUs, 250 GB, Python 3.9.25, all members on the one host, TCP on
loopback and RDMA on `mlx5_0` (RoCE), ports 19400 to 19499, stores on `/tmp` (local md RAID), buffered I/O, quota per
member 8 GiB (`halted_calls.py`) and 4 GiB (section 1), host otherwise idle.

Evidence (outside Git): `~/efs-artifacts/halted-member-20261130/fcstor010/`, listed in its `SHA256SUMS`:

| File | Holds | SHA-256 (first 16) |
|---|---|---|
| `open-runs.tar.gz` | section 1: the 24 runs (4 of them the start check), mount and member logs, stacks | `6ffa0e3ef4bd1121` |
| `series-19229fbd3.tar.gz` | section 2: 80 + 20 runs and one start check | `d0046997b8883747` |
| `series-4e655404b.tar.gz` | section 3: 395 runs and 5 start checks | `2c034360b2d2ed71` |
| `method.tar.gz` | series scripts and logs, summaries, the diffs and blob lists of both trees, build logs | `3a35f3ab5b01df41` |
| `run-diag.tar.gz` | early diagnostic runs; nothing here is cited | `5f753255fb40f80b` |
| `series-9a5b886d7.tar.gz` | section 1 on `9a5b886d7`: the 24 runs, the two harness check runs, scripts, diff, build log | `39ffa91bfc8eb1c6` |

Stores are not kept.
