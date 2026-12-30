# E2 · Where a create waits under load

**Only one CREATE reached the mount at a time in the shared directory. Separate directories exposed a second limit inside the mount.** All six cases completed 20,000 empty creates each. Each ran once on shared hosts with EFS 1.0.2 over TCP. The earlier RDMA run's missing 15 ms cannot be assigned from this experiment.

- **48 writers, one directory.** The program averaged 308.15 ms including the leader trace. Only 6.25 ms went to foreground reply waits and 301.76 ms fell outside the foreground FUSE callbacks. Even with 48 application calls outstanding, at most one CREATE was in the mount. The 20,000 creates took about 128 seconds at 1, 8 and 48 writers. This localizes the queue to the syscall and dispatch side of the mount boundary. It does not identify a specific kernel lock.
- **48 writers, 48 directories.** The program averaged 61.15 ms including the trace and 42.34 ms for pairs wholly outside it. In CREATE callbacks wholly outside the trace, 11.32 ms elapsed between the getattr reply and sending the probe, and 21.12 ms between the submit reply and sending the open request. Both gaps include admission to the mount's **16-operation window**. Timed requests alone occupied all 16 slots for at least 10.151 of the 15.621 seconds outside the trace (**65.0%**, rounded). This is the strongest evidence of a limit inside the mount. The timings cannot assign every millisecond in those gaps to admission.
- **Log batching.** The ratio of applied entries to member syncs rose with separate directories. It does not explain why only one CREATE entered the mount for a shared directory. Separate directories also split work across two leaders. The experiment cannot isolate a throughput gain from batching alone.
- **K673.** Each of ten publications rewrote a 1,212,512-byte manifest. The whole published generation grew from 1,373,731 to 3,176,839 bytes as the directory grew.

The tracer had a large effect. At 48 writers with separate directories, the program took 175.41 ms inside the trace bracket against 42.34 ms outside it. Use the outside intervals when assessing which bounds matter in normal operation.

## 2a · Where the writer waits

“Own” means one directory per writer. The first table includes all 20,000 creates in each case, including the interval when the member was traced. Times are mean milliseconds per create. The foreground sum includes the lookup, getattr, probe, submit and open step. Rights and release work run alongside these waits. Adding them to the foreground sum would double count time.

| Writers | Directory | Program | Of which openat | Of which close | Foreground reply waits | Rest | Inside foreground callbacks beyond reply waits | Outside those callbacks |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | shared | 6.394 | 6.370 | 0.024 | 6.224 | 0.170 | 0.120 | 0.050 |
| 1 | own | 6.430 | 6.407 | 0.022 | 6.269 | 0.160 | 0.117 | 0.044 |
| 8 | shared | 51.169 | 51.139 | 0.030 | 6.221 | 44.948 | 0.136 | 44.811 |
| 8 | own | 11.423 | 11.398 | 0.026 | 9.305 | 2.119 | 2.065 | 0.054 |
| 48 | shared | 308.148 | 308.120 | 0.028 | 6.254 | 301.894 | 0.133 | 301.760 |
| 48 | own | 61.151 | 58.417 | 2.733 | 11.082 | 50.069 | 41.464 | 8.604 |

One extra getattr in each 48-writer run came from sampling the mount device. Both the RPC and its standalone GETATTR callback are excluded here. “Rest” means program time minus the foreground waits. Its last two columns separate work or waiting inside userspace callbacks from time outside those intervals. The latter includes time in the kernel, dispatch and wakeup. It does not identify an individual lock. FUSE receipt to reply is measured for foreground operations. RELEASE is excluded. See `src/client/efs_fuse/ll_run.c`, `ll_lookup` (47 onward), `ll_create_run` (847–895), `ll_flush_run` (505–517) and `ll_release` (519–530).

| Writers | Directory | Step | Requests / create | ms waited / request | ms / create |
|---:|---|---|---:|---:|---:|
| 1 | shared | Lookup | 1.0000 | 0.1670 | 0.1670 |
| 1 | shared | Getattr | 1.0000 | 0.1461 | 0.1461 |
| 1 | shared | Probe | 1.0000 | 0.1529 | 0.1529 |
| 1 | shared | Create submit | 1.0000 | 3.0410 | 3.0410 |
| 1 | shared | Open step | 1.0000 | 2.7171 | 2.7171 |
| 1 | shared | Rights query | 3.0000 | 4.0470 | 12.1409 |
| 1 | shared | Return rights | 1.0000 | 2.7106 | 2.7106 |
| 1 | shared | Close step | 1.0000 | 2.7485 | 2.7485 |
| 1 | own | Lookup | 1.0000 | 0.1708 | 0.1708 |
| 1 | own | Getattr | 1.0000 | 0.1499 | 0.1499 |
| 1 | own | Probe | 1.0000 | 0.1545 | 0.1545 |
| 1 | own | Create submit | 1.0000 | 3.0604 | 3.0604 |
| 1 | own | Open step | 1.0000 | 2.7334 | 2.7334 |
| 1 | own | Rights query | 3.0000 | 4.0615 | 12.1844 |
| 1 | own | Return rights | 1.0000 | 2.7320 | 2.7320 |
| 1 | own | Close step | 1.0000 | 2.7556 | 2.7556 |
| 8 | shared | Lookup | 1.0000 | 0.1770 | 0.1770 |
| 8 | shared | Getattr | 1.0000 | 0.1529 | 0.1529 |
| 8 | shared | Probe | 1.0000 | 0.1544 | 0.1544 |
| 8 | shared | Create submit | 1.0000 | 3.0283 | 3.0283 |
| 8 | shared | Open step | 1.0000 | 2.7088 | 2.7088 |
| 8 | shared | Rights query | 3.0000 | 4.0337 | 12.1010 |
| 8 | shared | Return rights | 1.0000 | 2.6946 | 2.6946 |
| 8 | shared | Close step | 1.0000 | 2.7369 | 2.7369 |
| 8 | own | Lookup | 1.0000 | 0.4386 | 0.4386 |
| 8 | own | Getattr | 1.0000 | 0.2863 | 0.2863 |
| 8 | own | Probe | 1.0000 | 0.3514 | 0.3514 |
| 8 | own | Create submit | 1.0000 | 4.1356 | 4.1356 |
| 8 | own | Open step | 1.0000 | 4.0929 | 4.0929 |
| 8 | own | Rights query | 2.8194 | 16.5071 | 46.5394 |
| 8 | own | Return rights | 1.0000 | 4.1662 | 4.1662 |
| 8 | own | Close step | 1.0000 | 4.1636 | 4.1636 |
| 48 | shared | Lookup | 1.0000 | 0.1702 | 0.1702 |
| 48 | shared | Getattr | 1.0000 | 0.1513 | 0.1513 |
| 48 | shared | Probe | 1.0000 | 0.1521 | 0.1521 |
| 48 | shared | Create submit | 1.0000 | 3.0428 | 3.0428 |
| 48 | shared | Open step | 1.0000 | 2.7377 | 2.7377 |
| 48 | shared | Rights query | 3.0000 | 4.0508 | 12.1523 |
| 48 | shared | Return rights | 1.0000 | 2.7306 | 2.7306 |
| 48 | shared | Close step | 1.0000 | 2.7580 | 2.7580 |
| 48 | own | Lookup | 1.0000 | 0.5992 | 0.5992 |
| 48 | own | Getattr | 1.0000 | 0.4298 | 0.4298 |
| 48 | own | Probe | 1.0000 | 0.7273 | 0.7273 |
| 48 | own | Create submit | 1.0000 | 4.6846 | 4.6846 |
| 48 | own | Open step | 1.0000 | 4.6410 | 4.6410 |
| 48 | own | Rights query | 2.6583 | 19.7025 | 52.3761 |
| 48 | own | Return rights | 1.0000 | 4.6144 | 4.6144 |
| 48 | own | Close step | 1.0000 | 4.6257 | 4.6257 |

### Effect of observing the leader

Same six runs. No pass was repeated. The outside column includes pairs wholly before the trace request or after its completion. The inside column includes pairs wholly inside that bracket, which also contains the boundary checks. Pairs crossing a boundary are in the full-case table only. These intervals are a check for disturbance, not independent trials.

| Writers | Directory | Pairs outside | Program ms outside | Pairs inside | Program ms inside | Pairs crossing | Total duration, s |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | shared | 18,842 | 6.241 | 1,156 | 8.891 | 2 | 127.90 |
| 1 | own | 18,824 | 6.285 | 1,174 | 8.752 | 2 | 128.60 |
| 8 | shared | 18,815 | 49.997 | 1,169 | 69.977 | 16 | 128.11 |
| 8 | own | 16,450 | 8.876 | 3,534 | 23.264 | 16 | 30.10 |
| 48 | shared | 18,800 | 300.715 | 1,104 | 429.159 | 96 | 128.56 |
| 48 | own | 17,125 | 42.338 | 2,779 | 175.414 | 96 | 25.93 |

### The two gaps inside CREATE at 48 writers

Only CREATE callbacks entirely outside the leader trace bracket are included here. The mount timer pairs each callback with its own thread's getattr, probe, submit and open messages. All 40,000 CREATE callbacks had those four exchanges in that order. Each gap ends at send completion, so it includes the send itself. The columns below are mean ms per CREATE callback. They exclude the preceding FUSE lookup and the later close.

| Directory | Callbacks | CREATE total | Before getattr send | Getattr reply to probe send | Probe reply to submit send | Submit reply to open send | Open reply to FUSE reply | Four reply waits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| shared | 18,847 | 6.084 | 0.011 | 0.014 | 0.008 | 0.037 | 0.033 | 5.982 |
| own | 17,141 | 41.788 | 0.017 | 11.325 | 0.033 | 21.117 | 0.494 | 8.804 |

The mount has 16 slots for outstanding operation identities. It also stops issuing new sequence numbers if the oldest outstanding one is 16 places behind. This can block a new request even with an empty slot. See `include/efs/opid.h:20`, `src/client/client_internal.h:165` and `src/client/inode_rpc.c`, `opid_take_locked` (444–488).

I counted a slot only from a probe's completed send through the matching submit reply on the same callback, or from the completed send of an open or close edge through its reply. These are lower bounds on the time held. The intervals exclude allocation, time before sending, time spent finishing and other users of the window. In every case the trace contains 20,000 probe/submit pairs, 20,000 opens and 20,000 close edges. Rights queries and surrender do not enter this count.

| Writers | Directory | Seconds outside trace bracket | Peak slots proven in use | Seconds with all 16 observed | Share of outside time |
|---:|---|---:|---:|---:|---:|
| 1 | shared | 117.607 | 4 | 0.000 | 0.00% |
| 1 | own | 118.320 | 4 | 0.000 | 0.00% |
| 8 | shared | 117.822 | 3 | 0.000 | 0.00% |
| 8 | own | 19.804 | 16 | 0.071 | 0.36% |
| 48 | shared | 118.267 | 4 | 0.000 | 0.00% |
| 48 | own | 15.621 | 16 | 10.151 | 64.98% |

**What could be waiting in each gap**

- After getattr, `src/client/efs_fuse/namespace.c`, `efs_fuse_create_at` (118–152) takes a pending-create slot and calls `efs_fuse_create_begin_wait` (64–78). In `src/client/inode_rpc.c`, `efs_client_create_begin` (2175–2191) calls `opid_begin` (507–583), which can wait. `efs_client_create_resume` (2260–2278) probes and submits the same request. `create_request_rpc` (2220–2240) releases the slot on a known result.
- After submit, `src/client/efs_fuse/open.c`, `efs_open_acquire_created` (949–958) goes through `efs_open_acquire_fileid_mode` (854–872) and `efs_open_acquire_fileid_run` (815–826). Admission can wait and retry before the open message. The release path uses the same lease admission in `efs_open_release_pending_run` (606–619). See `src/client/inode_rpc.c`, `efs_client_lease_begin` (3348–3372), `opid_try_begin` (3178–3197) and `lease_request_result` (3387–3406).
- The timer did not isolate mutex waits, scheduling, socket checkout for raw lease messages or the two reasons for refusing an operation identity. A direct check of slot versus sequence pressure would use the existing `EFS_OPID_STATS` counters in `opid_take_locked` (446–488). This run used no second pass.

### Independent counter check

The mount prints total receive time for profiled requests. The table compares that time to the four corresponding TCP categories, excluding the open step which does not pass through this counter. The final absent-name marker contributes one extra lookup to the stock counter. I subtract that lookup from counts only. Both sides retain the single sampler getattr at 48 writers for this check only. The time comparison retains the marker wait and includes different timing boundaries. Checkout and send are for the profiled path only.

| Writers | Directory | Profile calls less marker | Timed RPCs in same four categories | Profile receive ms / create | Four TCP waits ms / create | Pool checkout ms / create | Send ms / create | Checkouts ≥100 µs | BUSY sleeps |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | shared | 80,000 | 80,000 | 3.5147 | 3.5069 | 0.0020 | 0.0207 | 4 | 0 |
| 1 | own | 80,000 | 80,000 | 3.5434 | 3.5356 | 0.0021 | 0.0203 | 4 | 0 |
| 8 | shared | 80,000 | 80,000 | 3.5222 | 3.5127 | 0.0025 | 0.0242 | 1 | 0 |
| 8 | own | 80,000 | 80,000 | 5.2235 | 5.2118 | 0.3808 | 0.0245 | 2,771 | 0 |
| 48 | shared | 80,001 | 80,001 | 3.5257 | 3.5164 | 0.0024 | 0.0233 | 2 | 0 |
| 48 | own | 80,001 | 80,001 | 6.4628 | 6.4408 | 0.3896 | 0.0339 | 1,233 | 0 |

The 100 µs threshold is the profile's own definition in `src/client/inode_rpc.c`, `rpc_prof_add` (191–198). The five foreground rows cover the principal operations. Connection setup, maintenance traffic and occasional extra calls are outside these rows. “Rights query” counts file-specific requests (112), excluding the separate next-event poll (108). See `include/efs/meta_cmd.h:237–248` and `src/client/inode_rpc.c`, `delegation_query` (5739–5757).

## 2b · Log entries per member sync

After 7,000 creates the client asks the member supervisor to read the leaders and attach `strace -c -f -e trace=fdatasync,pwrite64` to the leader for the first writer's file group (H). Writers continue. The supervisor samples that leader's applied indexes with `efs-mgmt raft-status` immediately after attachment and again ten seconds later, then detaches. Both metadata groups are hosted on the process. The numerator is the file group's applied-index change. The denominator is **all** successful fdatasync calls on that member, including the other group and any unrelated files. This ratio is a proxy for batching. It cannot identify precisely which entries each journal sync covered.

With a directory per writer, the writers can span both groups. There is one member trace per case, so only H has a leader measurement. The other column is a follower index when the groups have different leaders. The directory inode selects the group by parity. `src/server/raft_host.c`, `host_create_ex` (22691–22709), routes by the parent's layout. `src/meta/meta_apply/create.c`, `create_file_batch` (223–232), allocates on that shard. See `include/efs/kv_key.h`, `efs_kv_inode_shard` (96–99) and `include/efs/raft.h`, `efs_raft_shard_group` (82–87). The mount supplies the inode in `src/client/efs_fuse/lookup.c`, `fill_entry` (13–21). I checked the open requests' group bytes against the selection.

| Writers | Directory | H / member | Open requests to H | Applied index start → end | Log entries applied H | Other group applied | fdatasync | H entries / fdatasync | fdatasync/s, approx. | pwrite64 |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | shared | 2 / 3 | 20,000 | 42,254 → 48,990 | 6,736 | 2,249 | 12,832 | 0.525 | 1,283.1 | 19,500 |
| 1 | own | 0 / 1 | 20,000 | 82,253 → 89,108 | 6,855 | 2,285 | 13,110 | 0.523 | 1,310.9 | 18,735 |
| 8 | shared | 0 / 1 | 20,000 | 202,265 → 209,127 | 6,862 | 2,288 | 13,043 | 0.526 | 1,303.9 | 18,761 |
| 8 | own | 2 / 3 | 10,000 | 228,474 → 239,002 | 10,528 | 16,576 | 5,586 | 1.885 | 558.4 | 55,802 |
| 48 | shared | 0 / 1 | 20,000 | 402,319 → 409,035 | 6,716 | 2,238 | 12,994 | 0.517 | 1,298.1 | 18,371 |
| 48 | own | 2 / 3 | 10,000 | 348,518 → 358,783 | 10,265 | 11,109 | 4,717 | 2.176 | 471.2 | 44,105 |

The leader and term were stable at the checks. Status requests started 10.0004–10.0100 s apart and took up to 10.9 ms. **The windows were not perfectly aligned.** The summary includes calls while strace was attaching and detaching. The full launch-to-exit intervals were 10.261–10.280 s, up to 0.270 s longer than the status interval. The rates use the nominal index window, so they may read high. A syscall summary cannot recover exact per-call boundaries or distinguish journal descriptors.

## 2c · What was actually in service

At 48 writers I took one `ss -Htn state established` sample per second for 30 seconds, matched to the three member addresses and ports on the client. The control socket is excluded. I read the mount device's minor number and the files under `/sys/fs/fuse/connections/<minor>/` as the login user. The outstanding-reply counts use the same sample instants, counting a request only between the end of its send and the last reply byte.

| Directory | Bound or counter | Value | Highest seen in the 30 s |
|---|---|---:|---:|
| shared | Member 1, connected TCP sockets from this mount | 4,096 ordinary connections per member | 64 |
| shared | Member 1, unanswered RPCs at sample times | 64 regular pool slots | 5 |
| shared | Member 2, connected TCP sockets from this mount | 4,096 ordinary connections per member | 1 |
| shared | Member 2, unanswered RPCs at sample times | 64 regular pool slots | 0 |
| shared | Member 3, connected TCP sockets from this mount | 4,096 ordinary connections per member | 40 |
| shared | Member 3, unanswered RPCs at sample times | 64 regular pool slots | 1 |
| shared | CREATE callbacks at sample times | 128 workers across all callbacks | 1 |
| shared | All FUSE callbacks at sample times | 128 workers | 5 |
| shared | RELEASE callbacks at sample times | Shared workers | 4 |
| shared | max_background | 128 | Background occupancy NOTRUN |
| shared | congestion_threshold | 96 | Background occupancy NOTRUN |
| shared | waiting, all FUSE requests | Counter | 5 |
| own | Member 1, connected TCP sockets from this mount | 4,096 ordinary connections per member | 64 |
| own | Member 1, unanswered RPCs at sample times | 64 regular pool slots | 54 |
| own | Member 2, connected TCP sockets from this mount | 4,096 ordinary connections per member | 1 |
| own | Member 2, unanswered RPCs at sample times | 64 regular pool slots | 0 |
| own | Member 3, connected TCP sockets from this mount | 4,096 ordinary connections per member | 64 |
| own | Member 3, unanswered RPCs at sample times | 64 regular pool slots | 64 |
| own | CREATE callbacks at sample times | 128 workers across all callbacks | 48 |
| own | All FUSE callbacks at sample times | 128 workers | 128 |
| own | RELEASE callbacks at sample times | Shared workers | 118 |
| own | max_background | 128 | Background occupancy NOTRUN |
| own | congestion_threshold | 96 | Background occupancy NOTRUN |
| own | waiting, all FUSE requests | Counter | 176 |

- 48-shared, connection 617. 30 of 30 samples were inside the application run. The sample timestamps spanned 29.00 s.
- 48-own, connection 617. 26 of 30 samples were inside the application run. The sample timestamps spanned 29.00 s.

**Which bound was reached?** At 48 writers in separate directories the 16-operation window filled repeatedly outside the trace, while all 128 FUSE workers and 64 simultaneous reply waits to one member coincided mainly with tracing. With a shared directory at most one CREATE was in service. The member's 4,096-connection cap was far above this mount's activity. The exact number of outstanding background requests was unavailable, so neither kernel threshold can be declared reached from `waiting`.

Across the 48-directory run, all 128 callbacks overlapped for about 6.651 s inside the trace bracket and 0.029 s outside it. The complete outside-trace request history peaked at 38, 1 and 59 unanswered RPCs to the three members. During the bracket these peaks were 64, 1 and 64. Established sockets stayed open between cases. This is why the 64 connections in the shared case do not imply 64 requests in service.

The complete timestamp sequences also give peaks between samples. The helper timestamps just after reply writes, so sub-millisecond handoffs can overlap. These counts cover the **whole case**, including the leader trace. A mount request awaiting a reply can still be in a network or server queue. This is not a count of CPU-active handlers.

| Writers | Directory | Concurrent application pairs | CREATE callbacks | RELEASE callbacks | Unanswered RPCs to members 1 / 2 / 3 |
|---:|---|---:|---:|---:|---|
| 1 | shared | 1 | 1 | 5 | 2 / 1 / 7 |
| 1 | own | 1 | 1 | 5 | 7 / 1 / 2 |
| 8 | shared | 8 | 1 | 5 | 7 / 1 / 2 |
| 8 | own | 8 | 8 | 98 | 64 / 1 / 40 |
| 48 | shared | 48 | 1 | 6 | 8 / 1 / 2 |
| 48 | own | 48 | 48 | 120 | 64 / 1 / 64 |

The member handles each ordinary connection on a separate thread, subject to `EFS_SERVER_MAX_CONNS` = 4,096. This ceiling applies to all ordinary connections on that member. The member-to-member allowance is separate. See `src/server/server_internal.h:15–22`, `src/server/efsd.c` (`main`, 2507–2518, `conn_start`, 786–797, `conn_thread`, 756–782) and `src/server/handler.c` (`server_handle_conn`, 257–277). The mount's regular pool has 64 slots per member (`src/client/node_cache.c`, `efs_client_conn_init`, 103–115 and `efs_client_conn_get`, 1005–1011, 1034–1049). Pool sockets may be idle. Counts of established TCP connections include other connections from this mount.

The mount configures a default of 128 FUSE workers (`src/client/efs_fuse/main.c`, `efs_fuse_parse_cmdline`, 1301–1328 and `efs_fuse_worker_config`, 634–647). It requests at least 128 background requests and a congestion threshold of at least 96 (`src/client/efs_fuse/plock_init.c`, `efs_fuse_init`, 823–846, 901–903). These requested settings cannot substitute for kernel readings. The kernel's `waiting` count is a different counter from active background requests. Neither the limit nor the congestion threshold counts synchronous CREATEs in service.


## 2d · K673, ten publications in a small directory

One writer targeted six empty creates per second in a new directory on a separate fresh cluster. Member 1 was observed throughout. The first existing generation is the baseline. Each row counts a successful rename of `current.new` to `current` and a matching change of the `current` link. The first interval starts partway through a timer period.

| Period | Publications | Bytes written per publication, all files | Of which manifest | Manifest size afterwards | Published generation size | Entries captured in this directory |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 1,464,571 | 1,212,544 | 1,212,512 | 1,373,731 | 288 |
| 2 | 1 | 1,771,855 | 1,212,544 | 1,212,512 | 1,573,891 | 648 |
| 3 | 1 | 2,078,575 | 1,212,544 | 1,212,512 | 1,774,051 | 1,008 |
| 4 | 1 | 2,386,163 | 1,212,544 | 1,212,512 | 1,974,767 | 1,369 |
| 5 | 1 | 2,692,867 | 1,212,544 | 1,212,512 | 2,174,927 | 1,729 |
| 6 | 1 | 3,669,255 | 1,212,544 | 1,212,512 | 2,375,643 | 2,090 |
| 7 | 1 | 4,091,159 | 1,212,544 | 1,212,512 | 2,575,803 | 2,450 |
| 8 | 1 | 4,513,079 | 1,212,544 | 1,212,512 | 2,775,963 | 2,810 |
| 9 | 1 | 4,936,187 | 1,212,544 | 1,212,512 | 2,976,679 | 3,171 |
| 10 | 1 | 5,358,091 | 1,212,544 | 1,212,512 | 3,176,839 | 3,531 |

**Each publication rewrote the entire fixed-size manifest and 32 bytes of it again. The generation grew with the names, and unchanged files could be reused.** The nine complete intervals were 60.01–60.14 s. The writer completed 3,601 files by the end of the observation. The rows use the entries in each published view, which can lag the live directory.

I summed successful write-family return values under each new `n1/mdraft/query-cache/view-*` directory from the member's descriptor-labelled strace, including temporary sort files. The generation size sums regular file lengths after publication. Neither number measures physical media traffic. The manifest writes were 96 bytes at offset 0, 1,212,416 at 96, then 32 at 48. The test directory's `00e0.n` has one eight-byte ordinal per name. The other name in `0001.n` is its parent entry. The client poll log independently bounds the counts.

At the tag, `src/server/raft_host.c` defines `HOST_QUERY_N` and `HOST_QUERY_T_MS` at 15639–15642. `host_query_thread` checks readiness at 15956–16006 and builds and checkpoints at 16047–16079. The normal refresh rule is in `src/server/query_refresh.h`, `efs_query_refresh_due` (40–48) and `efs_query_refresh_due_reason` (119–126). In `src/meta/query_disk.c`, `efs_query_disk_build_checked` creates the generation, links unchanged partitions and rebuilds changed ones (1251–1280), then writes the manifest (1330–1339). `efs_query_disk_checkpoint` updates its watermark and publishes the link (1744–1764). `names_build` writes the name ordinals (677–681, 743–764). These are per-publication costs. This run does not measure a split directory or prove what triggered the earlier K673 windows.

## Method and sources

All new measurements use unmodified EFS `v1.0.2-alpha` (`4cdd730c418fd956f6159bcb3577854b9510a452`), TCP, three members on **fcstor012** and one mount at a time on **fstor007**. Both hosts were shared. These measurements cannot be subtracted directly from the [Dec 25 result](../../../docs/status/2026-12/creates48-commands-20261225.md). That [run](../../../docs/status/2026-12/creates48-run-20261224.md) used RDMA, separate member hosts and a different build. It reported 19.9 ms per create and about 4.4 ms in foreground handlers at 48 ranks. No handler time from that run enters this arithmetic.

For 2a–2c the mount starts once on a fresh cluster. Each case uses new directories. A barrier releases 1, 8 or 48 native threads. They divide 20,000 distinct names by index modulo the thread count. Each thread times `openat(dirfd, name, O_WRONLY|O_CREAT|O_EXCL, 0600)` through `close(fd)` with a monotonic clock. There is no file data. Directory setup and final draining are outside the timings. The mean is the sum of the individual call times divided by successful creates. Throughput alone would hide time spent waiting by concurrent writers.

The mount has `EFS_RPC_PROF=1`. The stock output gives lookup and getattr waits and aggregate pool checkout and send times. It cannot print this entire table. In `src/client/inode_rpc.c`, `rpc_prof_add` (180–252) prints ordinary INODE_CREATE. This path uses CREATE_RETAINED for probe and submit (`create_request_rpc`, 2203–2224). The session path through `rpc_mkfs_exchange` (2800–2806) has no such counter. I triggered profile lines with separate absent-name lookups after quiet intervals. The timed application never issues those markers.

A timing helper on this test mount supplements the counters. It uses the TCP framing in `src/common/protocol.c`, `efs_send_msg_parts` (92–120), `send_iov_run` (19–37) and `efs_recv_msg` (179–246), and `src/common/network.c`, `efs_recv_all` (406–423). It records the interval from completed send to the last reply byte, including network, member work and client scheduling. The profile's corresponding interval is in `rpc_send_recv_shard_once` (1463–1493). The observer adapts the TCP framing in `scripts/evidence/creates48/rpcwire.c` for this mount and its three member ports. It saves timings and categories without names or file contents. The frame header is defined in `src/wire/wire.c`, `efs_wire_frame_header` (23–35). It also times this mount's FUSE requests from userspace receipt to reply. All 120,000 CREATE callbacks matched their four synchronous messages, and the 120,000 parent lookups matched their own callbacks. The one lookup per create here differs from the older study’s roughly four. This test uses preopened directory descriptors. This instrumentation has a cost that was not isolated.

The parent refresh and open are in `src/client/efs_fuse/namespace.c`, `efs_fuse_create_at` (108–120, 256–285). The lease flags distinguish open and close (`src/client/inode_rpc.c`, `efs_client_rpc_lease_edge`, 2924–2942 and `session_command_reply`, 2812–2842). The rights query is `delegation_query` (5739–5757) called by `efs_client_delegation_view` (5859–5864). Returning a grant is a separate action (`src/client/efs_fuse/delegation.c`, `answer`, 395–403). Count requests separately from replicated records. In particular, waiting for a reply can overlap another thread's open, close or rights work.

## Reproduction and evidence

The scripts, output, stores and empty mount directories are retained. No product file was edited. The release programs are under `/home/erbmi1/efs/src/4cdd730c418f-astra105`. SHA-256 matched on both hosts before running.

| Program | SHA-256 |
|---|---|
| efsd | `327a0b09af3a0df2b98e7024474d3060efaff40aef629c58251ace3be12cc58f` |
| efs-fuse | `7a26ef46027d8c9222da27e3b5fb22b29b9b1eebb14805abe2aafbc09a94ea67` |
| efs-mgmt | `aa088beac89ed2e272b0a9dd1ea1f1749c3977e8b0bc415eed1c7a5d299d6af7` |

| Host | Full path | Contents |
|---|---|---|
| fcstor012 | `/data1/09/astra-e-creates2-20261229e` | Member logs, status, per-case `.sync` syscall summaries and trace boundaries |
| fcstor012 | `/data1/09/astra-e-creates2-20261229e/n1` | Member 1 store |
| fcstor012 | `/data1/09/astra-e-creates2-20261229e/n2` | Member 2 store |
| fcstor012 | `/data1/09/astra-e-creates2-20261229e/n3` | Member 3 store |
| fstor007 | `/data1/efs/runs/astra-e-creates2-20261229e` | Mount log, timing helper (active source `timing-final.c`), writer, `.pairs`, `.samples`, `times.bin`, `callbacks.bin`, per-case JSON |
| fstor007 | `/data1/efs/mounts/astra-e-creates2-20261229e-one` | Create workload mountpoint |
| fcstor012 | `/data1/09/astra-e-catalogue2-20261229e` | Member logs, catalogue trace, link observations, file sizes and inode numbers per publication |
| fcstor012 | `/data1/09/astra-e-catalogue2-20261229e/n1` | Member 1 store |
| fcstor012 | `/data1/09/astra-e-catalogue2-20261229e/n2` | Member 2 store |
| fcstor012 | `/data1/09/astra-e-catalogue2-20261229e/n3` | Member 3 store |
| fstor007 | `/data1/efs/runs/astra-e-catalogue2-20261229e` | Mount log and `opens.jsonl` with each successful create and generation poll |
| fstor007 | `/data1/efs/mounts/astra-e-catalogue2-20261229e-one` | Catalogue workload mountpoint |
| Mac | `/Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/astra-e-create-load` | Test and reduction scripts and reduced data |

Both clusters stopped normally. Both mounts detached, ports cleared and the tracker returned zero remaining reservations for this session. No host data was removed.

The run roots include `start.sh`, `test.py`, `cluster.py`, `scenario.py`, `run.log` and `run.exit`. Reproduction requires fresh private paths and a fresh cluster. Use the same assigned host pair and a free port block. Run the server side first and the client when the three-member status is healthy. The original ports were 24380–24382 and the timing control channel was 24383. The two clusters ran sequentially.
