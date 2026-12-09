# Committed rename visibility after process recovery

**PASS for the reported dual-name defect.** On stock, a directory entry already present in the KV store could win over its committed deletion. A fresh mount could open and list the same inode under both names after all three servers restarted. The fix makes transaction-aware lookup and listing read the committed decision while either participant still has an intent. It also preserves a migrated name when a splitting directory has yet to record its destination lane. A listing that needs another Raft group's authority must obtain it before returning a successful page. The Raft log, commit acknowledgment, sync policy and on-disk format are unchanged. [K275 investigation](../../docs/status/k/K275.md)

## Results

| Check | Stock | Candidate |
|---|---|---|
| Deterministic lookup and readdir, after commit and before participant cleanup | Both new tests failed on the immediate parent | Both passed, including rename over an existing destination with a different inode |
| Four crashes triggered on observing a Raft decision entry | Both names in all four cases on prior stock | Destination only in all four cases and all 16 fresh views |
| Two crashes triggered on observing the KV commit record | Destination only in both prior stock cases | Destination only in both cases and all eight fresh views |
| Fourteen timing and client-return controls | Fourteen consistent single-name recoveries | Seven source-only and seven destination-only. All 56 fresh views agreed |
| Linux metadata, transaction, pagination and authority checks | Extended migration test also failed on the immediate parent | All 20 selected invocations passed, including the complete metadata apply binary |
| Mounted POSIX filters, original per-case deadlines, one worker | Candidate-only check | Rename 24 passed, one permission case skipped under namespace root. Readdir four passed. One test occurs in both filters |

The first four candidate journal cases retained the decisive state on **all three recovered replicas**. The COMMIT decision, original physical source entry, source delete intent and destination put intent were present together. There was no materialized destination entry. Point lookup and directory listing exposed the destination only, still containing the original 65,536 bytes under the original inode and SHA-256. The two KV-triggered cases had already physically removed the source by the final snapshot. All six journal crashes interrupted the caller before a return was recorded.

In the timed controls, four success returns preceded the requested cut, and one return preceded teardown but was recorded 217 µs after the controller recorded its cut intent. All five recovered the destination. Nine had no recorded return and recovered seven sources and two destinations. The late success was retained for manual review. The trace does not timestamp actual process death. Every run recovered full protection and closed with zero owned processes and mounts. These are process crashes on one Linux host with its OS cache intact. They do not qualify power loss or measure performance. Extra intent lookups and the second-group proof during directory splitting have an unmeasured cost.

## Reproduction

Code commit `a71d689b09acd7a48923450bc95b4a910d225b66` on alpha-1.1 parent `5bfd6c018b9808f9df9e0344f742331d26ca46db`. The earlier mounted stock matrix used `513795127bcbc2da89a2e657cc7def9ab7886815`. The three production files touched here are identical between those two stock revisions. For a matched negative control, use the candidate's test source on the immediate parent while building the parent's production code.

Run the in-tree regression on Linux with the standard build prerequisites. Both transaction participants are deliberately left unresolved and their underlying bytes and intents are rechecked after the lookups. The migration test exercises registered and unregistered lanes with one-entry pages.

```sh
make -j6 tests/test_meta_apply tests/test_txn tests/test_txn_resolve_faults tests/test_txn_retire
./tests/test_meta_apply test_lookup_committed_unresolved_rename
./tests/test_meta_apply test_readdir_committed_unresolved_rename
./tests/test_meta_apply test_readdir_migration_participant_cuts
./tests/test_meta_apply
./tests/test_txn
./tests/test_txn_resolve_faults
./tests/test_txn_retire
python3 tests/test_readdir_source_cursor.py
python3 tests/test_readdir_migration_race.py
```

For the mounted checks, build `make -j8 efsd efs-fuse efs-mgmt`. The run used GCC 14.4.1, a Ryzen 9 7940HS, EL10 Linux 6.12, NVMe/XFS and normal FUSE buffered I/O. The fixture used three independent server processes, TCP loopback, default durable 2+1, two Raft groups led on different members and 16 GiB quota per member. Use fresh writable local stores under the designated data-volume run root and a private PID, network and mount namespace. Use the stock binaries. Wait for all three members to report full protection before starting a case. On a separate fresh mount run `python3 tests/posix/posix_suite.py "$MOUNT" --filter rename --jobs 1` and repeat with `--filter readdir`. The auxiliary POSIX controller's first attempt sampled protection during formation and exited before starting any POSIX case. Its closure and original status are preserved. The completed fixture used the bounded readiness check already used by the crash runs.

For the six journal cases, create two directories in opposite metadata groups, write and fsync a 64 KiB file and verify it on a fresh mount. Issue one cross-directory rename while observing its transaction ID. End the private server/client namespace on the first observed matching Raft DECIDE entry, on entries observed on two members, or on the first matching KV COMMIT row. Repeat each trigger twice on a fresh fixture. For the other fourteen cases use an orderly control, a crash after observed client success and two repetitions at each of 500, 1,250, 2,500, 4,000, 6,000 and 9,000 µs after the client starts the call. Preserve its syscall return separately. The trigger is an observation threshold. Verify actual recovered state from the journals.

Copy and hash each original store before reopening. Restart the original three stores under the same identities, wait for quorum and full protection, and mount from two members immediately and again two seconds later. On each fresh mount list both parent directories, open both paths, and compare each successful open's inode, size and SHA-256 to the initial peer's copy. Require one name and exact content in all four views. A witnessed success requires the destination. Compare matching transaction records before and after recovery and stop the owned fixture.

The retained kit is `orcd-parallel-hotpaths-20261208/rename/pass15`, with launch scripts in `qualification/{journal/stage-kit,timed/kit}`, full unit results in `regression/focused`, and two independent review methods in `audit/{timed,journal}`. Linux receipts are under `/data1/efs/evidence/rename-p15-visibility-01`. Each namespace had a 185-second outer bound. The 72 supplied pre-reopen metadata files matched the seals. The decoder also recorded digests for the 72 post-reopen files. The decoded journal result SHA-256 is `f8426054152534c76c3191c0f5409388257465d43b78d4459b3f6044dccea7a4`. The server SHA-256 is `8bbea289f97b43eaba135b2f041e7c89568182d54d0a617f2633c8f89a968810`, FUSE `f591db766b2db78ca4bd0f3df322f1bddbb6a2fe25772cd9dad670c0e74205a2` and management tool `75e327b42370af01e36cad0921532100b9c99616c4ee197526e9f54abe91eef8`.
