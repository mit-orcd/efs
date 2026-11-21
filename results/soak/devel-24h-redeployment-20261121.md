# Devel 24-hour soak restart

Build/regression/startup gates: PASS. 24-hour acceptance: RUNNING, not PASS.
All repair commits through e9b9dc5d53bcd7edca2470d422eb180fb5046a09 are
ancestors of devel (merge c327e6fc59b997cfe3f49cba215d342d70c9570e).
Deployed product and harness: 5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15.
Later documentation-only changes do not change that deployment boundary.
User explicitly authorized replacing the active run and restarting the 24h test.

Existing three Tart ARM64 Linux VMs efs1/efs2/efs3; TCP, default direct fragment
I/O, two writer groups, 2GiB/member quota, four FUSE mounts, eight bounded workers,
100 reused slots/client host, 256KiB transaction payload. Full POSIX suite all,
jobs=1, original per-case limits, outer 1200s, every 80 minutes. Normal binaries;
PUT observer disabled. No snapshots, disk enlargement, push or unrelated services.

New identity: mac-continuous-devel-24h-20261121-01.
Local receipts: /Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01.
Remote owned root: /data1/efs/evidence/mac-continuous-devel-24h-20261121-01.
Start epoch: 1795286913.712553. 24h review epoch: 1795373313.712553.
November 21 13:48:33 to November 22 13:48:33 America/Bogota.
The continuous deleting/reusing run continues after the separately recorded 24h
review, under the user's ongoing monitoring instruction.

Reproduce with prerequisites GCC/make, fuse3 and ibverbs development libraries,
Python3, SSH aliases and existing efs user/VM infrastructure. Export the exact
commit with git archive into a fresh owned build directory. Build command:
```
make -j1 EFS_GIT_ID=5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15 EFS_GIT_DESCRIBE=devel-5a0ecccca0db efsd efs-fuse efs-mgmt tests/test_meta_apply tests/test_open_interface
```
Build ran on efs3 with MemoryMax=512M, MemorySwapMax=0, RuntimeMaxSec=600.
Initial shell failed before build because external log path was not writable;
retry logged inside the owned tree and passed. Correct embedded revision and
version supplied (unlike the earlier validation-only merge build).
Regression unit: MemoryMax=250M, MemorySwapMax=0, RuntimeMaxSec=180; sequential:
```
./tests/test_meta_apply
./tests/test_open_interface
for t in test_mkdir_admission_apply test_xattr_wire test_xattr_rpc_identity test_u4_xattr_receipt test_lookup_parent_wire test_lookup_parent_authority test_lookup_parent_boundary test_soak_start_continuous test_soak_prepare_continuous; do python3 tests/$t.py; done
```
All commands PASS. Full make test NOTRUN; original intermittent timeout findings
remain OPEN. Build and regression logs are bounded in the local receipt directory.

Binary SHA256:
- efsd: 36d6084e86a56cf76860d7e3a25c194f20890356f838259ce823a1a324922b52
- efs-fuse: b7a10cb820068b33598bef26144659163a61a6bb20d4459841daf39eb9c6eb36
- efs-mgmt: 5bc9e4d6fd6c6647e38973f146b378f6c0cbcb9a765ef643d3245584ee5b7163

Populate LOCAL/build.json with the exact source, hashes and fault_scope
"none; normal binaries". Copy verified binaries to the same owned staging path
on efs1; then use committed scripts:
```
python3 scripts/soak/prepare_continuous.py LOCAL mac-continuous-devel-24h-20261121-01 /data1/efs/evidence/devel-soak-build-20261121
python3 scripts/soak/start_continuous.py LOCAL
```
Fresh identities are exclusive; never rerun a launched identity. Check startup.json,
latest.json, all ten owned units and progressing workload counters. Guards unchanged:
Mac free100GiB, guest data5GiB/OS1GiB, memory200MiB, store6GiB, lease90s;
node cap512M, client/workload/coverage250M. Monitor retains bounded summaries/logs.

Prior normal09 closed normally and PRUNED, separate source48300a2bc.
Final workers: 98079 PASS / 1 FAIL / 98080 transactions; exact attributes retry
passed but cause remains unproven. Coverage12 rounds:2590 PASS/52 FAIL/34 SKIP.
Run ended early for authorized redeployment, not a 24-hour qualification PASS.
Use closure_gate.py LOCAL, then close_continuous.py LOCAL until CLOSED; only then
close_continuous.py LOCAL --prune. Those steps preserved normal09 final receipts,
verified owned process/mount exit and removed raw stores. No forced unmount.
New build/staging trees on efs1/efs3 also removed after deployed hashes were
verified, build/tests inactive, and process cwd/exe/fd and mount absence checked;
PRUNED.txt and compact logs retained. New active fixture remains owned/live.
