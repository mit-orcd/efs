# E2 · When the open-file records appear

**The caller did not wait for at least five of the seven open-file records.** In every one of 200 one-thread creates, the first home-group sync, DELEGATE, the second mirror and sync, and the close lease were behind the next CREATE in all three logs. Only the open lease and the first mirror preceded that boundary. The source puts the open lease on the synchronous path. The first mirror's timing relative to return remains unresolved.

With one thread the median caller times for an exclusive create were **6.827 ms in open and 0.025 ms in close**. Separating opens from closes in the profile mount placed three open-file records per name in the held-open interval and four in the release interval. The held-open interval includes background work. The first sync can land there when the next operation is delayed, even though the immediate pair test puts it behind the next CREATE.

All figures use EFS `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. Three private members on fcstor012, one private efs-fuse mount at a time on fstor007, TCP, normal user `erbmi1`. Both hosts shared under tracker activity `cluster`. Paths and binary identities are in [paths.md](paths.md). Fresh normal cluster on ports 24210–24212, one store per member with a 16 GiB quota. Every row uses 2,000 pairs per mode and thread count unless explicitly marked. One thread executes all 2,000. With eight threads each executes 250. One caller process, a shared directory descriptor and disjoint names per thread. Each new test directory starts with 1,000 empty files. Exclusive creates add 2,000 new names. Existing-file pairs cycle through the 1,000 names twice. Each mode has its own directory.

## 2a · Replicated records in the untraced pairs

| Pair | Threads | Record type | Records | Records/pair |
| --- | --- | --- | --- | --- |
| Exclusive create | 1 | SESSION/DELEG_MIRROR | 3998 | 1.9990 |
| Exclusive create | 1 | PACK_INDEX | 28 | 0.0140 |
| Exclusive create | 1 | CREATE (flags 0x03) | 2000 | 1.0000 |
| Exclusive create | 1 | SESSION/LEASE_EDGE_DEFERRED | 3997 | 1.9985 |
| Exclusive create | 1 | SESSION/DELEGATE | 1999 | 0.9995 |
| Exclusive create | 1 | SESSION/DELEG_SYNC | 3997 | 1.9985 |
| Exclusive create | 1 | **All** | 16019 | **8.0095** |
| Read-only | 1 | SESSION/LEASE_EDGE_DEFERRED | 4000 | 2.0000 |
| Read-only | 1 | PACK_INDEX | 10 | 0.0050 |
| Read-only | 1 | **All** | 4010 | **2.0050** |
| Write-only | 1 | PACK_INDEX | 10 | 0.0050 |
| Write-only | 1 | SESSION/LEASE_EDGE_DEFERRED | 4000 | 2.0000 |
| Write-only | 1 | **All** | 4010 | **2.0050** |
| Exclusive create | 8 | CREATE (flags 0x03) | 2000 | 1.0000 |
| Exclusive create | 8 | SESSION/LEASE_EDGE_DEFERRED | 3997 | 1.9985 |
| Exclusive create | 8 | SESSION/DELEGATE | 1999 | 0.9995 |
| Exclusive create | 8 | SESSION/DELEG_SYNC | 3997 | 1.9985 |
| Exclusive create | 8 | SESSION/DELEG_MIRROR | 3998 | 1.9990 |
| Exclusive create | 8 | **All** | 15991 | **7.9955** |
| Read-only | 8 | SESSION/LEASE_EDGE_DEFERRED | 4000 | 2.0000 |
| Read-only | 8 | **All** | 4000 | **2.0000** |
| Write-only | 8 | SESSION/LEASE_EDGE_DEFERRED | 4000 | 2.0000 |
| Write-only | 8 | **All** | 4000 | **2.0000** |

I counted one copy of the physical Raft entries in each group between applied-index snapshots, including concurrent maintenance. A record in a batch counts once. The reader checks frame lengths, group, index continuity and file identity. See `src/raft/raft_disk_internal.h` lines 29–37, `src/raft/raft_log.c` `raft_log_read_command` 35–52 and `rec_encode` 57–87, 116–120. I read the command tag at byte 33 of each entry and the subtype or flags at 34 when applicable. Tag definitions are in `include/efs/meta_cmd.h` lines 70, 111–116, 232–239, 271 and 296–299. Member 1 supplied this table. SESSION subtypes also use `include/efs/meta_cmd.h` 259–281. I paired each open immediately with close. A return may precede the final state updates. A count just below an integer can reflect the tail beyond the closing snapshot. These totals include maintenance and exclude the initial 1,000 files. Absent types have count zero.

## 2b · Caller time from a separate trace

| Pair | Threads | Open median ms | Open p95 ms | Close median ms | Close p95 ms |
| --- | --- | --- | --- | --- | --- |
| Exclusive create | 1 | 6.8270 | 7.6520 | 0.0250 | 0.0460 |
| Read-only | 1 | 2.5540 | 2.8370 | 0.0220 | 0.0280 |
| Write-only | 1 | 2.5390 | 2.8230 | 0.0230 | 0.0260 |
| Exclusive create | 8 | 55.7870 | 58.0590 | 0.0280 | 0.0440 |
| Read-only | 8 | 2.7950 | 6.2570 | 0.0330 | 0.0750 |
| Write-only | 8 | 2.8085 | 6.2230 | 0.0320 | 0.0860 |

I ran `strace -f -ttt -T -e trace=openat,close` on the test caller only. I matched each successful relative open by directory descriptor and test name to its close by thread and returned descriptor. The p95 is the 1,900th sorted duration. The initial reducer left a space in resumed close lines on the two eight-thread existing-file traces. Those two NOTRUN events in the raw transcript were parsing errors. Normalizing that space on the original traces recovered all 2,000 matched pairs per trace, with no repeated workload. These instrumented times do not supply the rates.

## 2c · What the RPC profile can time

A separate mount with `EFS_RPC_PROF=1` ran two batches of 1,000 opens, holding each batch until its close phase. This separates the phases at the cost of changing the descriptor lifetime. T indicates application threads. Each rate below divides by 2,000 phase calls. Receive times are sums of request waits per call. They can overlap across threads. Profile subtotals cover only instrumented calls. The record column names the associated operation, not proof of a one-to-one mapping.

| Pair | Phase | Request type | Requests per call | ms waited per call | Records it leads to |
| --- | --- | --- | --- | --- | --- |
| Exclusive create, 1T | open | LOOKUP | 1.0000 | 0.115195–0.115575 | No distinct matching mutation |
| Exclusive create, 1T | open | GETATTR | 1.0000 | 0.096842 | No distinct matching mutation |
| Exclusive create, 1T | open | Other profiled, combined | 2.0000 | 2.458825 | CREATE seen in phase |
| Exclusive create, 1T | open | CREATE_RETAINED | NOTRUN¹ | NOTRUN¹ | CREATE |
| Exclusive create, 1T | open | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Exclusive create, 1T | open | Delegation state query | NOTRUN² | NOTRUN² | DELEG_MIRROR / DELEG_SYNC when pending |
| Exclusive create, 1T | open | **Profile subtotal** | 4.0000 | 2.670863–2.671242 | See phase counts below |
| Exclusive create, 1T | close | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Exclusive create, 1T | close | RAFT_MKFS · delegate | NOTRUN² | NOTRUN² | DELEGATE |
| Exclusive create, 1T | close | Delegation state query | NOTRUN² | NOTRUN² | DELEG_MIRROR / DELEG_SYNC when pending |
| Exclusive create, 1T | close | **Profile subtotal** | 0.0000 | 0.000000 | See phase counts below |
| Read-only, 1T | open | LOOKUP | 1.0000 | 0.110180–0.110563 | No distinct matching mutation |
| Read-only, 1T | open | GETATTR | 1.0000 | 0.104998 | No distinct matching mutation |
| Read-only, 1T | open | GETCHUNKS | 1.0000 | 0.108474 | No distinct matching mutation |
| Read-only, 1T | open | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Read-only, 1T | open | **Profile subtotal** | 3.0000 | 0.323652–0.324035 | See phase counts below |
| Read-only, 1T | close | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Read-only, 1T | close | **Profile subtotal** | 0.0000 | 0.000000 | See phase counts below |
| Write-only, 1T | open | LOOKUP | 1.0000 | 0.115844–0.116370 | No distinct matching mutation |
| Write-only, 1T | open | GETATTR | 1.0000 | 0.110085 | No distinct matching mutation |
| Write-only, 1T | open | GETCHUNKS | 1.0000 | 0.113681 | No distinct matching mutation |
| Write-only, 1T | open | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Write-only, 1T | open | **Profile subtotal** | 3.0000 | 0.339609–0.340135 | See phase counts below |
| Write-only, 1T | close | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Write-only, 1T | close | **Profile subtotal** | 0.0000 | 0.000000 | See phase counts below |
| Exclusive create, 8T | open | LOOKUP | 1.0000 | 0.120787–0.121186 | No distinct matching mutation |
| Exclusive create, 8T | open | GETATTR | 1.0000 | 0.108163 | No distinct matching mutation |
| Exclusive create, 8T | open | Other profiled, combined | 2.0000 | 2.308470 | CREATE seen in phase |
| Exclusive create, 8T | open | CREATE_RETAINED | NOTRUN¹ | NOTRUN¹ | CREATE |
| Exclusive create, 8T | open | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Exclusive create, 8T | open | Delegation state query | NOTRUN² | NOTRUN² | DELEG_MIRROR / DELEG_SYNC when pending |
| Exclusive create, 8T | open | **Profile subtotal** | 4.0000 | 2.537421–2.537819 | See phase counts below |
| Exclusive create, 8T | close | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Exclusive create, 8T | close | RAFT_MKFS · delegate | NOTRUN² | NOTRUN² | DELEGATE |
| Exclusive create, 8T | close | Delegation state query | NOTRUN² | NOTRUN² | DELEG_MIRROR / DELEG_SYNC when pending |
| Exclusive create, 8T | close | **Profile subtotal** | 0.0000 | 0.000000 | See phase counts below |
| Read-only, 8T | open | LOOKUP | 1.0000 | 0.111402–0.111785 | No distinct matching mutation |
| Read-only, 8T | open | GETATTR | 1.0000 | 0.103738 | No distinct matching mutation |
| Read-only, 8T | open | GETCHUNKS | 1.0000 | 0.111013 | No distinct matching mutation |
| Read-only, 8T | open | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Read-only, 8T | open | **Profile subtotal** | 3.0000 | 0.326153–0.326537 | See phase counts below |
| Read-only, 8T | close | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Read-only, 8T | close | **Profile subtotal** | 0.0000 | 0.000000 | See phase counts below |
| Write-only, 8T | open | LOOKUP | 1.0000 | 0.108462–0.108858 | No distinct matching mutation |
| Write-only, 8T | open | GETATTR | 1.0000 | 0.101006 | No distinct matching mutation |
| Write-only, 8T | open | GETCHUNKS | 1.0000 | 0.103012 | No distinct matching mutation |
| Write-only, 8T | open | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Write-only, 8T | open | **Profile subtotal** | 3.0000 | 0.312479–0.312875 | See phase counts below |
| Write-only, 8T | close | RAFT_MKFS · lease edge | NOTRUN² | NOTRUN² | LEASE_EDGE_DEFERRED |
| Write-only, 8T | close | **Profile subtotal** | 0.0000 | 0.000000 | See phase counts below |

¹ **NOTRUN for the individual type.** The log's `create` field counts INODE_CREATE. The retained regular-file route sends CREATE_RETAINED. The unlabelled residual was exactly two calls per new file in both runs. That fits the retained probe and submission in the source, but the profile gives only a combined wait for all unlabelled operations. I did not assign the entire residual to one type. See `src/client/efs_fuse/namespace.c` `efs_fuse_create_at` 150–152 and `efs_fuse_create_resume_wait` 84–92, `src/client/inode_rpc.c` `efs_client_create_resume` 2260–2278, `create_request_rpc` 2220–2225 and `rpc_prof_add` 180–251.

² **NOTRUN for counts and waits outside the profiler.** Lease commands, delegation commands and queries use separate RAFT_MKFS exchanges. The printed counters cannot count redirects or time those answers. Zero profiled close RPCs does not mean zero close work. See `src/client/inode_rpc.c` `efs_client_rpc_lease_edge` 2935–2942, `session_command_reply` 2820–2846, `rpc_mkfs_exchange` 2800–2805, `delegation_submit` 5910–5925, `session_revoke_submit` 5648–5668 and `delegation_query` 5739–5787. A pending mirror can cause the server to log the mirror and home synchronization. See `src/server/raft_host.c` `host_delegation_view` 18685–18697 and `host_delegation_sync` 18607–18626.

For each boundary I waited 2.25 seconds and requested one new absent name. I subtracted the two terminal marker lookups per phase total. Wait ranges subtract between zero and their full observed syscall time, capped at the measured wait. Other profiled means total less all printed types, including the marker. The counter's receive interval and print cadence are in `src/client/inode_rpc.c` `rpc_send_recv_shard_once` 1463–1493 and 1641 and `rpc_prof_add` 180–213.

### Phase records per call

| Pair | Phase | CREATE | Lease edge | DELEGATE | Mirror | Sync | All incl. other |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Exclusive create, 1T | open | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 4.0020 |
| Exclusive create, 1T | close | 0.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 4.0010 |
| Read-only, 1T | open | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0025 |
| Read-only, 1T | close | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0020 |
| Write-only, 1T | open | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0040 |
| Write-only, 1T | close | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0030 |
| Exclusive create, 8T | open | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 | 4.0045 |
| Exclusive create, 8T | close | 0.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 4.0040 |
| Read-only, 8T | open | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0130 |
| Read-only, 8T | close | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0050 |
| Write-only, 8T | open | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0100 |
| Write-only, 8T | close | 0.0000 | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 1.0060 |

Each record window has a 750 ms settling interval after the final application call, before the end snapshot. Outstanding work can cross that boundary. These windows are separate from 2a. Counts are evidence of member work, not a substitute for missing RPC measurements.

## 2d · One-thread ordering, first 200 creates of 2a

| Record type | Share written before the call returned | Share written later | Before next CREATE, member 1 | Later, member 1 | Later, member 2 | Later, member 3 |
| --- | --- | --- | --- | --- | --- | --- |
| CREATE | 100% | 0% | 200/200 | 0/200 | 0 | 0 |
| OPEN lease | 100% (source + order) | 0% | 200/200 | 0/200 | 0 | 0 |
| DELEG_MIRROR 1 | NOTRUN · 0–100% | NOTRUN · 0–100% | 200/200 | 0/200 | 0 | 0 |
| DELEG_SYNC 1 | 0% | 100% | 0/200 | 200/200 | 200 | 200 |
| DELEGATE | 0% | 100% | 0/200 | 200/200 | 200 | 200 |
| DELEG_MIRROR 2 | 0% | 100% | 0/200 | 200/200 | 200 | 200 |
| DELEG_SYNC 2 | 0% | 100% | 0/200 | 200/200 | 200 | 200 |
| CLOSE lease | 0% | 100% | 0/200 | 200/200 | 200 | 200 |
| All seven | 14.29–28.57% | 71.43–85.71% | 400/1400 | 1000/1400 | 1000 | 1000 |

The shares are **bounds** at member 1, which led both groups. The direct CREATE is the synchronous reference. Its leader proposes the command and waits for the verdict in `src/server/raft_host.c` `host_create_ex` 22834–22837. For the open lease I combined the observed order with the synchronous path described below. NOTRUN on the first mirror means its position relative to the actual return is unknowable from this ordering. The other columns count later entries at each replica as an order check. I located each CREATE and the next one by file offset, using the 201st CREATE only as a boundary. Within a single log I joined the seven records by the inode from the caller's later stat. The two mirror and sync rounds are ordered by increasing revision. The next create could only start after the preceding close returned. Any record following that next CREATE was necessarily later at that member. A record before it may still have arrived after return. The proposed method cannot distinguish that gap. Follower order alone does not show what the caller waited for.

I used `src/server/raft_host.c` `host_unpack_lease_edge` 3445–3455 and `apply_session_cmd` 3553–3562 for inode and lease fields, `include/efs/session.h` 178–180 for OPEN, CLOSE and clear-pending flags, and `src/meta/delegation.c` `efs_delegation_mirror_command` 227–235 for inode and revision. All 200 first edges had flags 5, OPEN plus clear-pending. The create cannot succeed on this route until that lease completes. See `src/client/efs_fuse/namespace.c` `efs_fuse_create_at` 254–268 and `src/client/efs_fuse/open.c` `efs_open_acquire_created` 949–962, `efs_open_acquire_fileid_mode` 854–864 and `efs_open_acquire_fileid_run` 811–837. For the retained release see `efs_open_release_pending_run` 594–616 in the same file.

The leader submits and waits for the verdict before returning the settled lease result. See `src/server/raft_host.c` `server_raft_host_submit` 19706–19718 and 19741–19743, `host_propose_wait_idx` 7806–7811, `host_propose_wait_idx_impl` 7781–7803 and `host_lease_submission_result` 18188–18206. That supports one required open-state record. The first mirror may have arrived on either side of the return.

## 2e · Application time and throughput without tracing

| Pair | Threads | Mean ms per pair seen by caller | Elapsed ms / pairs | Pairs/s |
| --- | --- | --- | --- | --- |
| Exclusive create | 1 | 6.6755 | 6.6774 | 149.76 |
| Read-only | 1 | 2.6154 | 2.6165 | 382.19 |
| Write-only | 1 | 2.5858 | 2.5869 | 386.56 |
| Exclusive create | 8 | 50.9727 | 6.3836 | 156.65 |
| Read-only | 8 | 3.2795 | 0.4305 | 2322.98 |
| Write-only | 8 | 3.2563 | 0.4235 | 2361.27 |

The caller mean is the sum of individual open-through-close durations divided by 2,000. Elapsed time per pair uses the shared wall clock, including thread setup and join. The last column is 2,000 divided by wall seconds. At eight threads, operations overlap.
