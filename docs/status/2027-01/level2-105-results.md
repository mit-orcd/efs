# Level 2 result for 1.0.5.0

One full run, January 1 and 2, 2027 (UTC-5), at the joined head `43eac116e879534960188d9a68ce58ce1ae5e3a6`: the consolidated
metadata engine with the performance code. Protocol 35, RDMA segment version 2, identity version 19. No result blocks the
merge. Two commands of `make test-all` failed; both are named below. Scripts and lists: [level2-105-scripts.md](level2-105-scripts.md).

The head to merge is `38db0513c81618a4fd2c8a11a85ebfaf71d643dd`. It differs from the tested one only in
`tests/test_k102_join_rebuild_refused.py` (2 lines); `src`, `include` and the `Makefile` are equal.

| Part | Host | Start to end | Result |
|---|---|---|---|
| `make test-all` | node9900 | 23:09 to 23:34 | 1,435 commands: 2 failed, 27 NOTRUN, 15 over their time budget and green |
| K102 with the repaired test | node9900 | 23:40 | PASS, every arm |
| 26 of the 27 NOTRUN commands | fstor007 | 00:13 to 00:19 | PASS: 21 by `p1x.sh`, `test_efs_build.py` alone, 4 in the AddressSanitizer list |
| ThreadSanitizer list | fstor007 | 23:10 to 23:38 | 205 PASS, `tsan_tsd_destructor` NOTRUN (allowed: gcc 11.5 does not show the case) |
| AddressSanitizer list | fstor007 | 23:44 to 00:01 | 213 of 213 PASS |
| POSIX suites, TCP | node9900 | 23:36 to 23:38 | PASS: core 218, two clients 72, durability 27, identity, extras 5 and 1 skip |
| POSIX suites, RDMA on mlx5_0 | node9900 | 23:38 to 23:40 | PASS, the same counts |
| Mounted rows, TCP (11) | node9900 | 23:11 to 23:22 | 11 PASS |
| Mounted rows, RDMA on mlx5_0 (11) | fstor007 | 00:02 to 00:12 | 11 PASS |
| `unmount-term`, `unmount-hup` (TCP) | fstor007 | 00:12 | PASS: a second signal does not end the mount, session revoked with rc=0 |
| K106, one member stopped, TCP | node9900 | 23:35 to 23:53 | 30 of 30 rounds, 0 errors; longest `fsync()` of a round 5.08 to 6.46 s |
| K109, members stalled at unmount, TCP | node9900 | 23:53 to 23:54 | PASS |
| `commit_hold` | node9900 | 23:41 | PASS: `fsync()` returned 0 after 5.0 s, bytes equal on both mounts |
| `tsan_unmount` | node9900 | 23:41 to 23:42 | PASS: 4,910 uploads parked, high mark 94, 0 left; 174 acknowledged files complete; no report |

## The two failures

- **`test_k211_turn_content.py` is K388.** `('past', 'bad file', ['f0: 96912 bytes of B for 98304, 0 unknown'])`: the appending
  mount's records are 1,392 bytes short beside another mount's split `write()`. It is the shape on the page of
  [K388](../k/K388.md), a stated limit (D155). Not run again on devel.
- **`test_k102_join_rebuild_refused.py` was outdated, and red on devel `6377d8f6ec` too.** With an unreadable `identity.bin`,
  `efsd --rebuild-kv` refuses and renames nothing. Since D173 the identity check of the start answers first, without an
  errno number, which the test looked for. The test ended there, so its three refusals of a further rebuild had not run since.
  With the repaired expectation all arms pass: member 3 does not answer; members 2 and 3 do not answer; member 3 has not
  caught up (applied 331 of 369).

## Named cases

PASS over TCP and over RDMA: `peer_overlap_pwrite_chunk_straddle`, `dir_nlink`, `dir_nlink_after_rmdir_child`, the seven `dir_times_*`
cases, `ctime_on_link_rename`, `peer_dir_mtime_bump_visible`, `peer_mtime_no_regress`, `size_and_mtime`. `paths_io` also found
the link count, mtime and ctime of its 26 directories unchanged after a remount, over both.

## What the run does not show

- `test_cluster_stop.py` is NOTRUN: it needs cluster scripts that are not copied to the hosts. The POSIX case
  `mmap_write_read` is skipped on both transports (`mmap()` gives ENODEV).
- No sanitizer entry runs the new RDMA chain and credit code on a hardware device: the ThreadSanitizer list runs over TCP. That
  code rests on the ten modes of `tests/test_rdma_segmented` and on the RDMA rows.
- RDMA sends that are split inside a mount are not shown by a mounted row. They rest on the ten modes of
  `tests/test_rdma_segmented`, which passed on mlx5_0.
- K106 and K109 ran over TCP only. One member stopped with an upload pending passed over both transports.
- Nothing here is a performance figure. The mounted TCP rows ran beside `make test-all` on one host.

## Changes to the lists during the run

- The TCP rows moved from node9901 to node9900: node9901's disk was 80 % full and `efsd` refused every store. All rows are NOTRUN
  there. The two unmount rows moved to fstor007, because node9900 does not let gdb attach.
- `park-tcp` and `park-rdma` gave their driver no arguments and no fault build; repaired. `park-rdma` and `create-rdma` ran changed
  copies of their drivers, since both set TCP themselves: `env.setdefault('EFS_TRANSPORT', 'tcp')` in
  `tests/test_k249_slot_put_mounted.py`, and no `EFS_TRANSPORT` in `scripts/evidence/rename-over-dir/window.py`. All 11 RDMA rows logged
  `transport rdma: rdma on mlx5_0` for every member and mount, and no TCP. `diff` of each copy against its original on fstor007
  shows one changed line and nothing else:

  ```diff
  # park-rdma: tests/test_k249_slot_put_mounted.py, line 203
  -    env['EFS_TRANSPORT'] = 'tcp'
  +    env.setdefault('EFS_TRANSPORT', 'tcp')
  # create-rdma: scripts/evidence/rename-over-dir/window.py, line 48
  -    env.update(EFS_TRANSPORT='tcp', **{RH: str(rg)})
  +    env.update(**{RH: str(rg)})
  ```
- `test_efs_build.py` passed alone after a repair of `p1x.sh`'s clone step; the repaired script did not run whole.

## Release run

The two parts level 2 does not hold, on devel `5b7c4a916bc1e65c0bca1541dd390b4140358b6f` (source equal to the tested head):

- **Old stores are refused (D265): PASS**, node9900, January 2, 00:25, TCP. Three members of `v1.0.4-alpha` (`eb7441bb28df`) formed a
  cluster, wrote 3 files and stopped. `efsd` of 1.0.5.0 exited 1 on each store with "identity.bin is of another version (16, this
  build reads 19)". Every file of the three stores (63, 63 and 56 entries) kept its mode, size, SHA-256 and mtime. The 1.0.4
  servers then started again on them and wrote.
  `EFS_OLD_DIR=<built 1.0.4 tree> python3 scripts/evidence/k398/refuse_old_store.py`; log `/data1/efs/runs/105-r2.out`.
- **`make docs-check`:** run on the commit that is tagged.

## Logs and how to repeat

Commands: the plan page named in [level2-105-scripts.md](level2-105-scripts.md), with the full commit id above.

- node9900: `/data1/efs/runs/gp1-43eac1-230845`, `l2-tcp-43eac1`, `l2-tcp-43eac1-k106`, `l2b-ptcp`, `l2b-prdma`, `l2b-cells`
- fstor007: `/data1/efs/runs/l2a-rdma`, `l2a-p1x`
- Shared home: `~/orcd/scratch/efs/gate101/43eac116e879/p1/230845`, `p2/234244`, `p3/231004`

## Metadata-only cluster (Jan 2, after the merge)

Asked for by the reviewer, because the mode is new in 1.0.5.0 (D264). One run at `5b7c4a916bc1` on node9900, three
`efsd --metadata-only` members on 127.0.0.1, TCP, 7 s: **PASS**.

- Start, create 4 names, stop all, start again, stop member 3, create 4 more, start member 3. All 8 names kept their inode number.
- At the end both groups had equal rows on all three members (group 0: 42, group 2: 24). One row added to a copy was detected.
- All seven stops: `outcome=orderly`, `metadata_persist=done`.
- Not run: the other cases of `make test-meta-live` (kill, transfer, image, spread, membership, inspect) and the `efsd-meta` binary.
- Repeat, in a built tree: `EFS_STORE_ROOT=DIR TMPDIR=DIR2 EFS_TRANSPORT=tcp EFS_EVIDENCE_PORTS=24345-24347 python3 -E -B -u tests/test_d173_cycle.py --binary efsd --base 24345`.
  Kept on node9900: `/data1/efs/runs/105-meta`, output `/data1/efs/runs/105-meta.out`.
