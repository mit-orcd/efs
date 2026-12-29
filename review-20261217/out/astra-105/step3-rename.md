# Step 3 · rename within a directory

**Private directories scaled 6.69×, from 322.6 to 2,159.2 calls/s.** With all files in one directory the rate grew only 1.06×. The serialization in the reference case was Linux `lock_rename` in `fs/namei.c`. In the private case there was no evidence that EFS serialized all calls. The major wait moved to replies from the members. One shared stage of that work is the Raft pump already described by K616.

## One mount, one pass per cell

29 December 2026, v1.0.2-alpha, RDMA on mlx5_2, one mount on fcstor004. The client saw all members formed at 17:48:57 UTC. Fixtures and profiling began after 60 s. Before both 16-thread cells, fcstor007 led group 0 and fcstor008 led group 2. All three members were recorded, including fcstor009. Each cell used a new directory and each worker alternated its own file between two names, always in the same parent. Even in the shared reference workers used distinct files. At completion, every file retained its inode and byte, and the other name was absent.

| Threads | Shared calls | Shared /s | Shared mean ms | Own calls | Own /s | Own mean ms | Own vs 1 | Own min–max calls per thread |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2325 | 332.1 | 3.011 | 2258 | 322.6 | 3.099 | 1.00× | 2258–2258 |
| 2 | 2554 | 364.6 | 5.483 | 3424 | 489.0 | 4.088 | 1.52× | 1712–1712 |
| 4 | 2686 | 383.3 | 10.428 | 5768 | 823.4 | 4.855 | 2.55× | 1434–1450 |
| 8 | 2564 | 365.0 | 21.880 | 9712 | 1386.3 | 5.768 | 4.30× | 1207–1221 |
| 16 | 2483 | 352.2 | 45.269 | 15124 | 2159.2 | 7.404 | 6.69× | 941–953 |

Timing used a barrier, seven seconds for issuing work, then the last in-flight call. Counts include that last call and the rate includes drain. Mean latency is the sum of timed rename calls divided by completions. No setup, verification or cross-directory moves enter the measurements. The private case still improved 1.56× from eight to sixteen threads, while mean latency rose from 3.100 to 7.404 ms between one and sixteen.

## Where the 16 threads waited

Values are aggregate thread-seconds across a seven-second window. The caller, mount and member observe overlapping parts of the same operation. Do not sum the three views. CPU samples below are inclusive and overlap too.

| Layer and observation | Shared | Private |
| --- | ---: | ---: |
| Timed rename calls, s | 112.4035 | 111.9817 |
| Caller off CPU in `do_renameat2`, s | 112.3099 | 111.0651 |
| Caller in `lock_rename` → `down_write` slow path, s | 104.2446 | No observed wait |
| Caller in FUSE `request_wait_answer`, s | 8.0653 | 111.0650 |
| Of that, `fuse_rename_common`, s | 6.3568 | 83.7720 |
| Of that, `fuse_dentry_revalidate`, s | 1.4016 | 23.9868 |
| Of that, `fuse_lookup_name`, s | 0.3069 | 3.3062 |
| Mount off CPU in `efs_client_conn_await_reply`, s | 7.3859 | 105.0203 |
| Mount off CPU with visible pthread mutex lock, s | 0.0009 | 0.4118 |
| Idle FUSE reads in `fuse_dev_do_read`, s | 48.3104 | 12.5747 |
| Mount CPU samples | 1,228 | 5,957 |
| With reply wait on CPU | 340 | 1,555 |
| With `ll_rename` on CPU | 305 | 1,538 |
| With `ll_lookup` on CPU | 258 | 1,562 |

**Caller.** In the shared case 92.7% of the measured call-seconds were off CPU waiting for the parent’s write lock, before FUSE could handle the next rename. With a private directory, 99.2% of call-seconds are instead visible in `fs/fuse/dev.c`, `request_wait_answer`, through rename, revalidation and lookup in `fs/fuse/dir.c`. The profile resolves the shared-directory outcome without positing a global EFS rename lock.

**Mount.** In `src/client/efs_fuse/main.c:339–349`, `ll_rename` enters the mount's change gate and calls `ll_rename_run`. `src/client/ops.c:2323–2424`, `efs_client_rename_at`, observes the victim, calls the rename RPC, updates the local index under `idx_mu`, then refreshes the parent. The RPC precedes this index critical section. With private parents, `src/client/node_cache.c:1405–1492`, `efs_client_conn_await_reply`, accounted for 105.02 s off CPU, equivalent to about 15 workers concurrently waiting. The visible mutex waits across the whole mount were only 0.412 s. Its RPC wait includes lookup, transport, peer service and scheduling. There is no basis for assigning it all to a single RPC or to network latency. Sleeping workers reading the FUSE device and background timers are excluded from the interpretation of active work.

## Member work at 16 threads

| Member | Window | CPU samples | `server_handle_conn` | `host_pump` | `host_apply` | `apply_txn_cmd` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| fcstor007 | Shared | 4,471 | 932 | 1,047 | 706 | 592 |
| fcstor007 | Private | 8,220 | 1,620 | 2,290 | 1,768 | 1,335 |
| fcstor008 | Shared | 8,085 | 2,279 | 1,110 | 703 | 578 |
| fcstor008 | Private | 22,273 | 9,606 | 2,754 | 1,958 | 1,402 |
| fcstor009 | Shared | 3,981 | 765 | 986 | 704 | 585 |
| fcstor009 | Private | 7,543 | 1,341 | 2,256 | 1,776 | 1,344 |

On the busy group 2 leader, 2,411/22,273 private CPU samples were in `server_raft_host_rename_at` (10.8%) and 2,010 in `server_raft_host_lookup` (9.0%). The server path runs through `src/server/handler.c`, `server_handle_conn`, into `src/server/raft_host.c:30197,30889,30911–30915` for rename, preparation and transaction commit. These operations overlap. Their own waits include the following directly observed stacks.

| fcstor008 private, selected switch-out paths | Sampled wait seconds |
| --- | ---: |
| `server_raft_host_lookup` → `host_read_index_admitted` → `host_waiter_sleep` | 1.1081 |
| `host_read_inode_lanes_reuse` → `host_read_index_admitted` → `host_waiter_sleep` | 0.9859 |
| `host_wait_refs` → `host_wait_ref_groups` → `host_wait_applied_mode` | 0.9679 |
| `host_propose_wait_idx_impl` → `host_wait_verdict` → `host_wait_applied_mode` | 0.7445 |
| `host_rename_txn_prepare` → `host_command_cohort_flush` → `host_report_release` → `efs_raft_disk_sync_release_wait` | 0.6294 |

These are raw matched durations from **every thirteenth member switch**, with no multiplication by 13. `src/server/read_proof.c:323` supplies the read fence. Apply waits are in `raft_host.c:6963,7689,23247–23281`. The batch release at 23382 and 32232 waits for disk sync in `src/raft/raft_log.c:1320`.

**Shared server stage.** On fcstor008 a single TID, 2941248, accounted for all 2,754 visible private `host_pump` stacks. On fcstor007 the corresponding 2,290 were all TID 1827046. Each member’s pump takes `h->mu`, flushes groups, drains the inbox and advances state in `src/server/raft_host.c:10796,10832–10988`. Proposals enter the same mutex at line 7377. Committed changes pass through `src/raft/raft.c:669`, `apply_committed`, and `raft_host.c:4387`, `host_apply`. This stage serializes work within a member. The profiles do not establish pump saturation, the fraction of time lost to this mutex, or a single cause of sublinear scaling in the private case.

**Row check.** Searched `docs/status/k/` starting with K633 (create rate as one directory grows) and K300 (directory timeouts on seven mounts). K616 already describes the shared pump and host mutex. K243 and K290 concern earlier sequential PREPARE waits, K556 a parked lookup in the same directory, K637 cross-directory rename rescans, K369 a memtable flush and K279 receive wakes. This run used regular files in the same parent throughout. It supplies context for K616 without testing one group’s backlog against another. No new row or change.

## Profile limits

The two caller records paired 14,919 and 112,739 non-preempted switch samples. Mount records paired 109,253 and 642,608. For each TID match a switch sample to an OUT within 200 µs and its subsequent IN inside the same cell. Exclude labelled preemptions, unmatched events and negative intervals. CPU and switch summaries used the complete caller and mount interval, with 100 ms trimmed at each end on members using host clock pairs. perf reported five out-of-order events on the private mount and 42 and 265 on the two fcstor008 switch recordings. Missing callers and sampled member waits limit attribution. Only the 16-thread cells incurred the extra switch recording cost. No unprofiled comparison, latency distribution, cross-member request trace or repair measurement was collected.

## Commands to repeat

Use the [Step 0 stock build and cluster commands](step0.md#how-to-repeat-the-stock-measurements) in fresh private directories and screens under exclusive tracker grants through ORCD, logged in as the normal user. Use slot 09 and RDMA mlx5_2 with two writers, 16 GiB quota, no discovery, seed `172.16.223.61:24351`, joiners `172.16.223.62:24352` and `172.16.223.63:24353`. After 60 seconds from full formation, check membership and use one mount on fcstor004 against the seed. Use C as the new shared coordination directory and R for the host-local logs. Record the monotonic/real-time pair for matching time spans before each CPU profile. In each member and mount screen run the CPU recorder on that foreground process only.

```sh
python3 -c 'import time; print(time.monotonic(),time.time())' > "$R/offset"
perf record -k 1 -e cpu-clock -c 1000000 -g -p "$PID" -o "$R/cpu.data"
```

Save the driver below in the run directory as `rename.py`. Run `python3 rename.py "$M/m0" "$C" "$tag" "$n"` once per cell, tag `same` then `own`, n = 1, 2, 4, 8, 16 in that order. Immediately before each 16-thread cell run `./efs-mgmt raft-status "$SEED"` and start the following additional recorder on each member and the mount, period 13 on each daemon and 1 on m0. Use the second command instead of launching the driver directly for these two cells. Keep stdout for the count, wall time, throughput, mean latency, minimum and maximum per-thread counts, aggregate call time and maximum latency. Stop that cell’s recorders with SIGINT to their PIDs, then stop the CPU recorders after the last cell.

```sh
perf record -k 1 -e context-switches -c "$period" --switch-events --call-graph dwarf,3072 -p "$PID" -o "$R/cs$tag.data"
perf record -k 1 -e context-switches -c 1 --switch-events -g -o "$R/call$tag.data" -- python3 rename.py "$M/m0" "$C" "$tag" 16
perf script --no-inline --ns -i "$R/cpu.data" -F tid,time,event,ip,sym
perf script --no-inline --show-switch-events --ns -i "$FILE" -F tid,time,event,ip,sym
```

```python
from pathlib import Path
import time,sys,os,threading,concurrent.futures as cf
root,C=map(Path,sys.argv[1:3])
kind=sys.argv[3]; n=int(sys.argv[4]); label=kind+str(n)
D=root/label
D.mkdir()
pairs=[]
for i in range(n):
    parent=D
    if kind=="own":
        parent=D/str(i)
        parent.mkdir()
    src=parent/("a%d"%i)
    src.write_bytes(bytes([i+1]))
    pairs.append((str(src),str(parent/("b%d"%i)),src.stat().st_ino))
def start():
    epoch.extend([time.time(),time.monotonic_ns()])
epoch=[]
bar=threading.Barrier(n,action=start)
def work(i):
    a,b,ino=pairs[i]
    c=0;dur=0;slow=0
    bar.wait(timeout=30)
    until=epoch[1]+7000000000
    while time.monotonic_ns()<until:
        t=time.monotonic_ns()
        os.rename(a,b)
        d=time.monotonic_ns()-t
        dur+=d;slow=max(slow,d)
        a,b=b,a
        c+=1
    return c,dur,slow,time.monotonic_ns(),a,b,ino
with cf.ThreadPoolExecutor(max_workers=n) as pool:
    rows=list(pool.map(work,range(n)))
sec=(max(r[3] for r in rows)-epoch[1])/1e9
with (C/"spans").open("a") as out:print(label,epoch[0],epoch[0]+sec,file=out)
count=sum(r[0] for r in rows)
s=sum(r[1] for r in rows)*1e-9
for i,(c,d,slow,end,a,b,ino) in enumerate(rows):
    assert c and os.stat(a).st_ino==ino and not os.path.exists(b)
    assert Path(a).read_bytes()==bytes([i+1])
print("CELL",label,count,round(sec,6),round(count/sec,3),round(s*1000/count,4),min(r[0] for r in rows),max(r[0] for r in rows),round(s,5),round(max(r[2] for r in rows)/1e6,3))
```
