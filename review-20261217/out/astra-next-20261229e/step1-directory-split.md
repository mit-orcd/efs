# E1 · The directory split advances while idle

**The first SPLITTING read was create 65,538. The same directory was still SPLITTING at 200,000.** During 30 minutes without application calls the parent group logged 4,441 MIGRATE records. During 30 minutes of stat it logged 4,425. The split works in the background. It did not finish in either watch.

All figures use EFS `v1.0.2-alpha`, commit `4cdd730c418fd956f6159bcb3577854b9510a452`. Three private members on fcstor012, one private efs-fuse mount at a time on fstor007, TCP, normal user `erbmi1`. Both hosts shared under tracker activity `cluster`. Paths and binary identities are in [paths.md](paths.md). One application thread, one fresh directory, one store per member with a 16 GiB quota, member ports 24200–24202. The leaders of groups 0/2 were members 1/2 at all interval endpoints. No external tracer. The members ran the tag's `tests/faults/efsd` target (`Makefile` 1832–1845, 1896–1897). The mount and management tools were the normal release binaries.

## 1a · Trailing windows of 2,000 exclusive creates and closes

| Entries | Direct creates | Transaction creates | Layout printed | Lanes used (count) | Records/create | MIGRATE/create | Files/s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 60,000 | 2,000 | 0 | 0 LOCAL × 2000 | 0 (0 calls) | 7.9940 | 0.0000 | 167.60 |
| 66,000 | 1,768 | 232 | 0 LOCAL × 1537, 1 SPLITTING × 463 | 64 (403 calls) | 8.9555 | 0.0070 | 131.55 |
| 70,000 | 1,001 | 999 | 1 SPLITTING × 2000 | 64 (2,000 calls) | 11.9165 | 0.0270 | 84.62 |
| 100,000 | 1,000 | 1,000 | 1 SPLITTING × 2000 | 64 (2,000 calls) | 11.9555 | 0.0300 | 77.57 |
| 200,000 | 1,000 | 1,000 | 1 SPLITTING × 2000 | 64 (2,000 calls) | 11.9580 | 0.0305 | 77.67 |

Each row ends at the stated count. The 66,000 window includes the transition. I stopped at 70,000 for both watches. The probe after each watch adds one name. The remaining windows include neither probe. Records include concurrent maintenance, including MIGRATE. Rates use only application elapsed time.

The hook reports a single **prior-use bit** for the selected lane. The lane count is the number of distinct calculated lanes for which I saw that bit set at least once in the window. Parentheses count creates that saw it set. It is not a direct bitmap read. Each window sampled all 64 calculated lanes. In LOCAL the actual destination is the parent shard. Layout constants are in `include/efs/meta_apply.h` 330–332. The route test, prior-use bit and log are in `src/server/raft_host.c` `host_create_ex` 22746–22750, 22783–22800 and 22876–22879.

**Pace check.** On a separate fresh normal cluster on ports 24204–24206 the first five 1,000-create batches averaged 155.27 (142.86–171.32) files/s, with the batch range in parentheses. The hook run's first five averaged 157.92 (148.52–169.14). The ranges overlap. Leader placements were 1/1 and 1/2, so this comparison cannot isolate a small logging cost. I kept rates and records from the same hook windows. The variable `EFS_FAULT_CREATE_HOLD_PROPOSE_FILE` pointed to an absent file in this run. No hold was logged. See `src/server/raft_host.c` `host_create_ex` 22828–22835 and 22876–22879 and `host_fault_hold_file` 23874–23890.

I counted one copy of the physical Raft entries in each group between applied-index snapshots, including concurrent maintenance. A record in a batch counts once. The reader checks frame lengths, group, index continuity and file identity. See `src/raft/raft_disk_internal.h` lines 29–37, `src/raft/raft_log.c` `raft_log_read_command` 35–52 and `rec_encode` 57–87, 116–120. I read the command tag at byte 33 of each entry and the subtype or flags at 34 when applicable. Tag definitions are in `include/efs/meta_cmd.h` lines 70, 111–116, 232–239, 271 and 296–299. Member 1 supplied the counts. The 200,000 unique successful hook rows covered all names. In every reported window the direct count matched the independent CREATE count.

### Why the final count differs from D

Both 2,000-create windows had 1,000 direct CREATE records. In E the 200,000 window had **2,000 PREPARE batches carrying 8,000 commands**. Expanding just these batches would add 6,000 entries, or 3.0000 per create, taking 11.9580 to 14.9580. D's initial large-directory count was 15.0675 with no PREPARE batches. This accounts for most of the count gap. The expanded number is an accounting comparison, not an observed physical rate.

D's retained `large-base-count` was a one-thread, 2,000-create window on the same hosts, TCP and commit, normal members with a server syscall trace, leaders 2/2. E had leaders 1/2. Leader placement is a plausible explanation for the batching. A remote leader selects the grouping path for eligible same-group prepares of the same transaction. See `src/server/raft_host.c` `host_command_cohort_flush` 23343–23363 and `host_cohort_group_prepare` 24053–24090. The subtype and count are written by `host_txn_batch_add` 23828–23833 and `host_txn_batch_close` 23783–23790, with tag 88 in `include/efs/meta_cmd.h` 177. These windows did not isolate leadership from the other setup differences.

## 1b · No application calls

The writer slept for 1800.096 s with the directory open. I sent no management request within the watch. The next name, `f0070001`, printed layout 1 SPLITTING and path `hashed-txn`.

| Minute | MIGRATE records, group 0 | MIGRATE records, group 2 |
| --- | --- | --- |
| 1 | 150 | 0 |
| 2 | 148 | 0 |
| 3 | 148 | 0 |
| 4 | 146 | 0 |
| 5 | 150 | 0 |
| 6 | 148 | 0 |
| 7 | 146 | 0 |
| 8 | 148 | 0 |
| 9 | 150 | 0 |
| 10 | 145 | 0 |
| 11 | 151 | 0 |
| 12 | 148 | 0 |
| 13 | 146 | 0 |
| 14 | 148 | 0 |
| 15 | 146 | 0 |
| 16 | 148 | 0 |
| 17 | 149 | 0 |
| 18 | 149 | 0 |
| 19 | 148 | 0 |
| 20 | 147 | 0 |
| 21 | 149 | 0 |
| 22 | 147 | 0 |
| 23 | 149 | 0 |
| 24 | 150 | 0 |
| 25 | 148 | 0 |
| 26 | 146 | 0 |
| 27 | 150 | 0 |
| 28 | 148 | 0 |
| 29 | 146 | 0 |
| 30 | 149 | 0 |
| Total | 4441 | 0 |

### One thread issuing stat at 100 calls/s

The caller issued 180,000 successful stat calls in 1800.000 s, cycling through the original 70,000 names on a 10 ms monotonic schedule. The range was 6,000–6,000 starts per minute. This is application traffic. Cache hits need not reach the server. The next create, `f0070002`, printed layout 1 SPLITTING and path `one-group`.

| Minute | MIGRATE records, group 0 | MIGRATE records, group 2 |
| --- | --- | --- |
| 1 | 150 | 0 |
| 2 | 146 | 0 |
| 3 | 149 | 0 |
| 4 | 149 | 0 |
| 5 | 147 | 0 |
| 6 | 147 | 0 |
| 7 | 146 | 0 |
| 8 | 149 | 0 |
| 9 | 147 | 0 |
| 10 | 150 | 0 |
| 11 | 150 | 0 |
| 12 | 150 | 0 |
| 13 | 146 | 0 |
| 14 | 149 | 0 |
| 15 | 147 | 0 |
| 16 | 150 | 0 |
| 17 | 146 | 0 |
| 18 | 146 | 0 |
| 19 | 151 | 0 |
| 20 | 147 | 0 |
| 21 | 144 | 0 |
| 22 | 149 | 0 |
| 23 | 146 | 0 |
| 24 | 146 | 0 |
| 25 | 146 | 0 |
| 26 | 149 | 0 |
| 27 | 146 | 0 |
| 28 | 146 | 0 |
| 29 | 145 | 0 |
| 30 | 146 | 0 |
| Total | 4425 | 0 |

The observer sampled the local member log's last visible index per group each minute and classified the entries after the watch against its applied-index bounds. The longest local sample took 7.69 ms. A record close to a boundary may land in the adjacent minute. The final minute ends at the closing snapshot. Both minute sums reconcile to their 30-minute counts.

## 1c · Remaining work at 200,000 names

The first 65,537 creates printed LOCAL. Of those original names, 1,022 hash to lane 0 and stay put, 31,747 move within group 0 and 32,768 cross groups. Later names already go to their hashed destinations. Counting every entry in a 200,000-name directory as outstanding would overstate the work.

* **About 18,885 explicit MIGRATE records remain.** I counted 12,862 through the 200,000 endpoint, including gaps between workload windows. At 147.77 per minute across both watches, that is **127.8 minutes** more if the mix and pace hold.
* The cross-group estimate is 65,536 visits initially, less 26,546 observed parent value prepares, leaving about 38,990 visits. During idle and stat I counted 9,167 and 9,143 such prepares. Combining visits and explicit MIGRATEs gives 452.93 units of work per minute and **127.8 minutes** remaining on the combined estimate. The two time estimates cover the same interval and should not be added.
* These projections assume successful moves, an ordinary copy then cleanup for each crossing and a similar remaining name mix. Retry, scan cost and scheduling can change the pace. There is no direct backlog gauge in these measurements. The estimate excludes the final FINISH.

### What starts a pass and what it moves

* The default threshold is 65,536. A successful increment **above** the threshold changes LOCAL to SPLITTING and queues the inode. The create that crosses it has already chosen its shard. Later creates use their hashed destinations. See `include/efs/common.h` line 41, `src/meta/dir_layout.c` `efs_dir_spread_min` lines 10–25 and `efs_meta_dir_note_entry` 27–42, `src/meta/meta_apply/create.c` `create_file_batch` 166–194 and 286, `src/server/raft_host.c` `host_create_ex` 22699–22709 and `src/kv/kv_key.c` `efs_kv_dentry_shard` 53–58.
* The GC thread runs the spread pass when maintenance is due. It normally sets the next deadline one second after the work, with an exception for a full orphan batch. This is a scheduling interval, not a guarantee of eight moves each second. See `src/server/raft_host.c` `GC_LOOP_MS` 11569, `host_gc_thread` 15405–15413 and 15505–15512. The queue deduplicates inodes. The parent group's leader takes up to eight queue entries per pass, checks the layout and queues an unfinished directory again. A single directory can reappear within the same pass. See `src/meta/dir_spread.c` `efs_dir_spread_note` 11–27 and `efs_dir_spread_pop` 29–44, `src/server/raft_host.c` `HOST_SPREAD_MAX` 163 and `host_dir_spread_pass` 25722–25750, 25765–25814.
* The scan skips lane 0. A successful ordinary DIR/MIGRATE moves **one** same-group name off the parent shard. It may instead record the lane-zero bit with no move. A busy key can prevent progress. See `src/meta/dir_layout.c` `first_cb` 54–81, `efs_meta_dir_migrate_peek` 130–170, `efs_meta_dir_migrate_one` 173–274, and `src/server/raft_host.c` `apply_dir_cmd` 3358–3365, `host_dir_migrate_local` 3307–3318 and `host_dir_migrate` 25660–25718.
* A cross-group name takes a different route. The first transaction puts the hashed copy and retains the local value. Seeing the destination on a subsequent visit selects cleanup, which deletes the local key. Neither transaction emits a DIR/MIGRATE. See `src/server/raft_host.c` `host_dir_migrate_txn` 25569–25600 and 25624–25656. For this create-only workload I use one parent-group EXCL_VALUE prepare as evidence of one such visit. The migration prepares a value on each side. The concurrent ordinary split create uses a parent inode delta and an old-key check, with its name-value intent on the destination. See the same file, `host_prep_value` 24307–24321, `host_old_key_prep` 26067–26079, `host_create_txn_prepare` 26210–26257, and `include/efs/txn.h` 44–45, 54. This is an estimate of work, since a prepare alone cannot prove a commit.
* When no movable key remains, the leader proposes FINISH. The apply checks again, including pending PUT intents for movable names, then writes HASHED and registers lane 0 if present. A directory still SPLITTING goes back on the queue. See `src/server/raft_host.c` `host_dir_spread_pass` 25795–25814 and `apply_dir_cmd` 3360–3365, `src/meta/dir_layout.c` `moved_put_cb` 276–297 and `efs_meta_dir_finish_hashed` 299–341.

## 1d · After completion

**NOTRUN.** The directory did not reach HASHED in the 60 minutes of watches or during growth to 200,000. No FINISH appeared. The first 2,000 creates after the second probe still measured SPLITTING.

| Entries | Direct creates | Transaction creates | Layout printed | Lanes used (count) | Records/create | MIGRATE/create | Files/s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 72,002 | 1,000 | 1,000 | 1 SPLITTING × 2000 | 64 (2,000 calls) | 11.9365 | 0.0290 | 81.33 |

## 1e · Consecutive creates 69,801–70,000

**Yes.** All 100 names in the other group took the transaction path. The 100 in the parent group went direct. There were 0 exceptions. The parent inode was 2593, group 0. This result describes the SPLITTING sample.

The lane is the low six bits of the 32-bit FNV-1a hash over the filename bytes. I applied the inode-derived odd stride, masked to 12 bits, and mapped odd shards to group 0 and even shards to group 2. See `src/kv/kv_key.c` `efs_kv_dir_lane` 41–51 and `efs_kv_lane_shard` 32–39, `include/efs/kv_key.h` 11–12 and `efs_kv_inode_shard` 96–99, and `include/efs/raft.h` `efs_raft_shard_group` 82–87. Path is the observed field, independent of the calculation.

| Name | Lane | Group of lane | Path taken |
| --- | --- | --- | --- |
| f0069801 | 39 | 2 | hashed-txn |
| f0069802 | 58 | 0 | one-group |
| f0069803 | 13 | 2 | hashed-txn |
| f0069804 | 8 | 0 | one-group |
| f0069805 | 27 | 2 | hashed-txn |
| f0069806 | 46 | 0 | one-group |
| f0069807 | 1 | 2 | hashed-txn |
| f0069808 | 60 | 0 | one-group |
| f0069809 | 15 | 2 | hashed-txn |
| f0069810 | 29 | 2 | hashed-txn |
| f0069811 | 10 | 0 | one-group |
| f0069812 | 55 | 2 | hashed-txn |
| f0069813 | 36 | 0 | one-group |
| f0069814 | 17 | 2 | hashed-txn |
| f0069815 | 62 | 0 | one-group |
| f0069816 | 43 | 2 | hashed-txn |
| f0069817 | 24 | 0 | one-group |
| f0069818 | 5 | 2 | hashed-txn |
| f0069819 | 50 | 0 | one-group |
| f0069820 | 6 | 0 | one-group |
| f0069821 | 25 | 2 | hashed-txn |
| f0069822 | 32 | 0 | one-group |
| f0069823 | 51 | 2 | hashed-txn |
| f0069824 | 18 | 0 | one-group |
| f0069825 | 37 | 2 | hashed-txn |
| f0069826 | 44 | 0 | one-group |
| f0069827 | 63 | 2 | hashed-txn |
| f0069828 | 30 | 0 | one-group |
| f0069829 | 49 | 2 | hashed-txn |
| f0069830 | 15 | 2 | hashed-txn |
| f0069831 | 60 | 0 | one-group |
| f0069832 | 53 | 2 | hashed-txn |
| f0069833 | 34 | 0 | one-group |
| f0069834 | 3 | 2 | hashed-txn |
| f0069835 | 48 | 0 | one-group |
| f0069836 | 41 | 2 | hashed-txn |
| f0069837 | 22 | 0 | one-group |
| f0069838 | 39 | 2 | hashed-txn |
| f0069839 | 20 | 0 | one-group |
| f0069840 | 48 | 0 | one-group |
| f0069841 | 3 | 2 | hashed-txn |
| f0069842 | 22 | 0 | one-group |
| f0069843 | 41 | 2 | hashed-txn |
| f0069844 | 60 | 0 | one-group |
| f0069845 | 15 | 2 | hashed-txn |
| f0069846 | 34 | 0 | one-group |
| f0069847 | 53 | 2 | hashed-txn |
| f0069848 | 8 | 0 | one-group |
| f0069849 | 27 | 2 | hashed-txn |
| f0069850 | 57 | 2 | hashed-txn |
| f0069851 | 38 | 0 | one-group |
| f0069852 | 19 | 2 | hashed-txn |
| f0069853 | 0 | 0 | one-group |
| f0069854 | 5 | 2 | hashed-txn |
| f0069855 | 50 | 0 | one-group |
| f0069856 | 31 | 2 | hashed-txn |
| f0069857 | 12 | 0 | one-group |
| f0069858 | 17 | 2 | hashed-txn |
| f0069859 | 62 | 0 | one-group |
| f0069860 | 2 | 0 | one-group |
| f0069861 | 21 | 2 | hashed-txn |
| f0069862 | 28 | 0 | one-group |
| f0069863 | 47 | 2 | hashed-txn |
| f0069864 | 54 | 0 | one-group |
| f0069865 | 9 | 2 | hashed-txn |
| f0069866 | 16 | 0 | one-group |
| f0069867 | 35 | 2 | hashed-txn |
| f0069868 | 26 | 0 | one-group |
| f0069869 | 45 | 2 | hashed-txn |
| f0069870 | 11 | 2 | hashed-txn |
| f0069871 | 56 | 0 | one-group |
| f0069872 | 49 | 2 | hashed-txn |
| f0069873 | 30 | 0 | one-group |
| f0069874 | 23 | 2 | hashed-txn |
| f0069875 | 4 | 0 | one-group |
| f0069876 | 61 | 2 | hashed-txn |
| f0069877 | 42 | 0 | one-group |
| f0069878 | 51 | 2 | hashed-txn |
| f0069879 | 32 | 0 | one-group |
| f0069880 | 28 | 0 | one-group |
| f0069881 | 47 | 2 | hashed-txn |
| f0069882 | 2 | 0 | one-group |
| f0069883 | 21 | 2 | hashed-txn |
| f0069884 | 16 | 0 | one-group |
| f0069885 | 35 | 2 | hashed-txn |
| f0069886 | 54 | 0 | one-group |
| f0069887 | 9 | 2 | hashed-txn |
| f0069888 | 52 | 0 | one-group |
| f0069889 | 7 | 2 | hashed-txn |
| f0069890 | 37 | 2 | hashed-txn |
| f0069891 | 18 | 0 | one-group |
| f0069892 | 63 | 2 | hashed-txn |
| f0069893 | 44 | 0 | one-group |
| f0069894 | 25 | 2 | hashed-txn |
| f0069895 | 6 | 0 | one-group |
| f0069896 | 51 | 2 | hashed-txn |
| f0069897 | 32 | 0 | one-group |
| f0069898 | 61 | 2 | hashed-txn |
| f0069899 | 42 | 0 | one-group |
| f0069900 | 31 | 2 | hashed-txn |
| f0069901 | 12 | 0 | one-group |
| f0069902 | 5 | 2 | hashed-txn |
| f0069903 | 50 | 0 | one-group |
| f0069904 | 19 | 2 | hashed-txn |
| f0069905 | 0 | 0 | one-group |
| f0069906 | 57 | 2 | hashed-txn |
| f0069907 | 38 | 0 | one-group |
| f0069908 | 55 | 2 | hashed-txn |
| f0069909 | 36 | 0 | one-group |
| f0069910 | 22 | 0 | one-group |
| f0069911 | 41 | 2 | hashed-txn |
| f0069912 | 48 | 0 | one-group |
| f0069913 | 3 | 2 | hashed-txn |
| f0069914 | 34 | 0 | one-group |
| f0069915 | 53 | 2 | hashed-txn |
| f0069916 | 60 | 0 | one-group |
| f0069917 | 15 | 2 | hashed-txn |
| f0069918 | 46 | 0 | one-group |
| f0069919 | 1 | 2 | hashed-txn |
| f0069920 | 45 | 2 | hashed-txn |
| f0069921 | 26 | 0 | one-group |
| f0069922 | 7 | 2 | hashed-txn |
| f0069923 | 52 | 0 | one-group |
| f0069924 | 33 | 2 | hashed-txn |
| f0069925 | 14 | 0 | one-group |
| f0069926 | 59 | 2 | hashed-txn |
| f0069927 | 40 | 0 | one-group |
| f0069928 | 21 | 2 | hashed-txn |
| f0069929 | 2 | 0 | one-group |
| f0069930 | 36 | 0 | one-group |
| f0069931 | 55 | 2 | hashed-txn |
| f0069932 | 10 | 0 | one-group |
| f0069933 | 29 | 2 | hashed-txn |
| f0069934 | 24 | 0 | one-group |
| f0069935 | 43 | 2 | hashed-txn |
| f0069936 | 62 | 0 | one-group |
| f0069937 | 17 | 2 | hashed-txn |
| f0069938 | 12 | 0 | one-group |
| f0069939 | 31 | 2 | hashed-txn |
| f0069940 | 27 | 2 | hashed-txn |
| f0069941 | 8 | 0 | one-group |
| f0069942 | 1 | 2 | hashed-txn |
| f0069943 | 46 | 0 | one-group |
| f0069944 | 39 | 2 | hashed-txn |
| f0069945 | 20 | 0 | one-group |
| f0069946 | 13 | 2 | hashed-txn |
| f0069947 | 58 | 0 | one-group |
| f0069948 | 3 | 2 | hashed-txn |
| f0069949 | 48 | 0 | one-group |
| f0069950 | 18 | 0 | one-group |
| f0069951 | 37 | 2 | hashed-txn |
| f0069952 | 44 | 0 | one-group |
| f0069953 | 63 | 2 | hashed-txn |
| f0069954 | 6 | 0 | one-group |
| f0069955 | 25 | 2 | hashed-txn |
| f0069956 | 32 | 0 | one-group |
| f0069957 | 51 | 2 | hashed-txn |
| f0069958 | 42 | 0 | one-group |
| f0069959 | 61 | 2 | hashed-txn |
| f0069960 | 9 | 2 | hashed-txn |
| f0069961 | 54 | 0 | one-group |
| f0069962 | 35 | 2 | hashed-txn |
| f0069963 | 16 | 0 | one-group |
| f0069964 | 21 | 2 | hashed-txn |
| f0069965 | 2 | 0 | one-group |
| f0069966 | 47 | 2 | hashed-txn |
| f0069967 | 28 | 0 | one-group |
| f0069968 | 33 | 2 | hashed-txn |
| f0069969 | 14 | 0 | one-group |
| f0069970 | 0 | 0 | one-group |
| f0069971 | 19 | 2 | hashed-txn |
| f0069972 | 38 | 0 | one-group |
| f0069973 | 57 | 2 | hashed-txn |
| f0069974 | 12 | 0 | one-group |
| f0069975 | 31 | 2 | hashed-txn |
| f0069976 | 50 | 0 | one-group |
| f0069977 | 5 | 2 | hashed-txn |
| f0069978 | 24 | 0 | one-group |
| f0069979 | 43 | 2 | hashed-txn |
| f0069980 | 7 | 2 | hashed-txn |
| f0069981 | 52 | 0 | one-group |
| f0069982 | 45 | 2 | hashed-txn |
| f0069983 | 26 | 0 | one-group |
| f0069984 | 59 | 2 | hashed-txn |
| f0069985 | 40 | 0 | one-group |
| f0069986 | 33 | 2 | hashed-txn |
| f0069987 | 14 | 0 | one-group |
| f0069988 | 47 | 2 | hashed-txn |
| f0069989 | 28 | 0 | one-group |
| f0069990 | 62 | 0 | one-group |
| f0069991 | 17 | 2 | hashed-txn |
| f0069992 | 24 | 0 | one-group |
| f0069993 | 43 | 2 | hashed-txn |
| f0069994 | 10 | 0 | one-group |
| f0069995 | 29 | 2 | hashed-txn |
| f0069996 | 36 | 0 | one-group |
| f0069997 | 55 | 2 | hashed-txn |
| f0069998 | 38 | 0 | one-group |
| f0069999 | 57 | 2 | hashed-txn |
| f0070000 | 2 | 0 | one-group |
