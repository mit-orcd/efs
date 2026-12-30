# 1.0.18 status

Worktree /Users/mike/git/efs-wt-grok-118, branch grok/118, from v1.0.4-alpha (eb7441bb28). Session grok-118,
ports 26100 to 26199, run names g118-. Nothing pushed, nothing joined into devel.

| Note | State | What a program saw before and after | Commits | Host, transport |
|---|---|---|---|---|
| K670 | stopped with its output, at step 1 | efs-bench <port> --time 3 --workers 1 against a port where nothing listens: exit 1, "Failed to discover cluster", no BENCH line, so no BENCH_FAIL. After: unchanged, no source change. Against a live cluster whose data path fails, the last line is BENCH_OK kind=net bytes=0 and exit is 1 (diagnostic run). | ebc5ee48fb, 2a8feefa75 (test only) | node9900, TCP; diagnostic TCP and RDMA |
| K568 | test added; red on the tag, a finding, stopped | overwrite and fsync() of a 9 MiB file while one fragment holder is stopped: fsync() returns, the new bytes read back; all 54 old fragments on the stopped server still there while it is stopped; after it returned, not all gone within 120 s, 1 old fragment file left. No source change. | 55423a22ed, 142f1800c5, 53bc716d64 (test only) | node9900, TCP |
| K075 | stopped with its output, at step 1, by reading | efs-mgmt raft-readdir prints status, count, src, done, cookie and names, no group. The reply (struct efs_msg_inode_readdir_reply) carries no group of the lane. Unchanged. | none | none, reading only |
| K674 | changed | removing one of two hard links on a table with shard_bits above 0, keep_last 1: returned EFS_ERR_NOT_FOUND (-3) before; EFS_OK after, for keep_last 1 and 0 (test_hardlink_alias ok). | 009bf5c21f, 902e7ae66c, 97e55979d7 (test), b4a2d02672 (change), a621ddbae8 (test) | node9900, unit tests |
| K581 | stopped | umount after 2 unsaved parts with two of three servers stopped: the mount process had not ended about 12 minutes later; no seconds printed; run stopped by me, exit 143. The log line was not added: the per-part line cannot be printed inside efs_dcache_flush_all alone. | c566fcfcb5, d0ca254319 (script only) | node9900, TCP |

## Commits on grok/118, in order

1. ebc5ee48fb test(K670): efs-bench network mode against a port where nothing listens must not print BENCH_OK
2. 2a8feefa75 test(K670): start the production efsd, not tests/faults/efsd which the first run did not find
3. 55423a22ed test(K568): overwrite and fsync while one fragment holder is stopped; old fragment and record reclaimed after it returns
4. 142f1800c5 test(K568): overwrite with a body as long as the first write, so the read-back compares the whole file
5. 53bc716d64 test(K568): the overwrite body is 9 MiB, the length create() writes
6. 009bf5c21f test(K674): removing one of two hard links on a sharded table returns EFS_OK, keep_last 1 and 0
7. 902e7ae66c test(K674): close the message string of the new case
8. 97e55979d7 test(K674): create the file's row on its own shard table, as a server stores it
9. b4a2d02672 meta(K674): give the bodiless if (ptab != dtab) its own statement, so unlink of a hard link returns EFS_OK when both tables are the same
10. c566fcfcb5 test(K581): mounted script, umount with two of three servers stopped after 2 unsaved parts, prints the seconds until the mount ended
11. a621ddbae8 test(K674): assert only the return of the unlink, as the note asks
12. d0ca254319 test(K581): start the production efsd, not tests/faults/efsd which the first run did not find

The only source change is b4a2d02672 (src/meta/metadata.c, one line). Code graph rebuilt after it, and
python3 tests/test_code_graph.py: OK (15 tests).

## Paths left on hosts (node9900), nothing deleted

Stores and runs under /data1/efs/runs, because /data1 has only /data1/efs on node9900 and no /data1/NN:

- /data1/efs/runs/g118-k670-red
- /data1/efs/runs/g118-k670-red2
- /data1/efs/runs/g118-k670-diag
- /data1/efs/runs/g118-k568
- /data1/efs/runs/g118-k568b
- /data1/efs/runs/g118-k568c
- /data1/efs/runs/g118-k568d
- /data1/efs/runs/g118-k674-red
- /data1/efs/runs/g118-k674-red2
- /data1/efs/runs/g118-k674-red3
- /data1/efs/runs/g118-k674-after
- /data1/efs/runs/g118-k674-after2
- /data1/efs/runs/g118-k674-diag
- /data1/efs/runs/g118-k581
- /data1/efs/runs/g118-k581b
- /data1/efs/mounts/g118-k568
- /data1/efs/mounts/g118-k568b
- /data1/efs/mounts/g118-k568c
- /data1/efs/mounts/g118-k568d
- /data1/efs/mounts/g118-k581
- /data1/efs/mounts/g118-k581b
- /data1/efs/mounts/g118-k674-after
- /data1/efs/mounts/g118-k674-after2

- /data1/efs/runs/g118-maketest-branch
- /data1/efs/runs/g118-maketest-base
- /data1/efs/runs/g118-posix-tcp
- /data1/efs/runs/g118-posix-rdma
- /data1/efs/mounts/g118-maketest-branch
- /data1/efs/mounts/g118-maketest-base
- /data1/efs/mounts/g118-posix-tcp
- /data1/efs/mounts/g118-posix-rdma
- /data1/efs/mounts/efs-fuse-g118-posix-tcp.log
- /data1/efs/mounts/efs-fuse-g118-posix-rdma.log
- /data1/efs/mounts/.efs-g118-posix-tcp.lock
- /data1/efs/mounts/.efs-g118-posix-rdma.lock

No run of this session is still going on node9900, and no g118 mount is left (checked Dec 30, 6:19 PM UTC-5).

## Section 6 (Dec 30, node9900, under the grok-118 hold)

The tracker answered again: GET /api/held returned HTTP 200 at 5:42 PM UTC-5, and grok-118 still held node9900
(activity build, since 20:26 UTC = 3:26 PM UTC-5). The hold was kept for section 6 and released afterwards (see Holds).

make -i test, branch head d0ca254319 against v1.0.4-alpha (eb7441bb28), both built first (build exit 0):

| | branch d0ca254319 | tag v1.0.4-alpha |
|---|---|---|
| commands in the test target of the Makefile | 687 | 687 |
| make -i test exit | 0 | 0 |
| failures make ignored | 1 | 1 |
| lines starting with FAIL | 1 | 1 |
| NOTRUN lines | 5 | 5 |
| lines with PASS | 1423 | 1423 |
| log lines | 16583 | 16594 |

The 687 commands are the same list on both. The K670 test is in test-long, not in test, so make -i test does not
run it. The one ignored failure is the same on both, at Makefile line 784:
"FAIL K register: missing K655, K657, K658, K659, K661, K665, K666, K667, K669, K670, K671, K673, K676, K677, K678, K679, K680, K683".
The 5 NOTRUN lines are the same on both: "NOTRUN: independent ASan/LSan runtime probe: host refuses LeakSanitizer
thread attachment" (3 times), "NOTRUN: cluster stop/remount scripts: /home/erbmi1/git/cluster is absent", and
"NOTRUN: RDMA Memcheck gate: valgrind is not installed". Both logs also have one Traceback, the same on both:
test_k05_mount_gate looks for fusermount3 under its temporary bin directory and does not find it
("FileNotFoundError: ... bin/fusermount3"); the test still prints its PASS line.
tests/test_hardlink_alias prints "test_hardlink_alias: ok" on both.

Tests whose output differs, with their lines. Most differences are timings, temporary directory names, salts,
addresses and the order of lines printed by threads. After dropping those, and comparing each test's lines as a
set, 4 tests still differ, and none of them differs in its result:

- python3 tests/test_storage_fence_members.py: the tag printed 8 more "storage-fence: floor=2 check=0 sealed 2 of 3
  members, unreached mask ..." lines (2039 storage-fence lines on the tag, 2031 on the branch). Both end with the
  same line, "storage revocation: a member holds at most HOST_FENCE_MAX_INFLIGHT workers ...".
- ./tests/test_snap_cut_unsynced: the tag printed 2 more kv-compact lines, "kv-compact: start l0=94 inputs=1
  range=262 l0only=0" and "kv-compact: end bytes=17 ms=1 l0=94 l1=7 rc=0", between the snapshot lines. Both end "PASS".
- ./tests/test_wal_failed_halt: the tag printed one more line, "query-revisions: rc=-1", in the WAL EIO arm.
  Both end "PASS arm unreadable segment: ...".
- python3 tests/test_nuc_controller_timeout.py: "START timeout-cleanup 2026-12-30T22:59:25Z" on the branch,
  "...T22:59:26Z" on the tag. Both end "loaded controller timeout requests cleanup and preserves nonzero verdict PASS".

POSIX suite, core, on the branch head d0ca254319, node9900, three production efsd, jobs 4, timeout 30 s:

| Transport | Mount log | Result |
|---|---|---|
| TCP, ports 26100-26102 | "efs-fuse: transport tcp (EFS_TRANSPORT=tcp)" | exit 0, pass=218 fail=0 skip=0 notrun=0 total=218, 13.7 s |
| RDMA, ports 26150-26152 | "efs-fuse: transport rdma: rdma on mlx5_0 (TCP carries setup)" | exit 0, pass=218 fail=0 skip=0 notrun=0 total=218, 19.6 s |

Both mounts were stopped with scripts/client.sh stop (unmount rc 0).

## Not done

- K670 steps 2 to 4, K581 steps 2 and 3: not done, the notes stopped earlier.
- K674 thread and address checker entries: NOTRUN, no entry of tests/sanitizer_check.sh names metadata.c or
  test_hardlink_alias.
- The two POSIX runs were started with screen -dmS, but afterwards screen -ls showed no screen for them while the
  runs were going (they ran detached through setsid nohup). The two make -i test runs were in screens.
- Holds: node9900 was held by grok-118 from 3:26 PM UTC-5 and kept for section 6. After the runs ended, POST /api/release returned HTTP 200 at 6:19 PM UTC-5 and released it. GET /api/held right after showed no grok-118 hold.

## Earlier stop line

The earlier stop line in this file ("git -C /Users/mike/git/efs tag -l v1.0.4-alpha printed nothing", Dec 30,
12:10 PM UTC-5) was written before the tag appeared. It is replaced by this status.
