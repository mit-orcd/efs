# Repair branch integration into devel

Verdict: merge regression gates PASS; continuous acceptance remains OPEN.
Parents: devel 489f892b560790dc4228dc4eb71d8f4ff110c7a5 and repair
e9b9dc5d53bcd7edca2470d422eb180fb5046a09. Exact tested staged tree:
4ab5e812264ecccdfdad39824b352710364f9107 (subsequent changes only graph/evidence).

Resolved nine conflicting files. Retained devel's newer XATTR receipt implementation,
ACK refresh and retry policy; ported the repair replay/wire tests to its xattr_op API.
Retained both open-interface helper sets and both test registries; regenerated settings
counts from the merged inventory. Other repair changes merged with devel's newer work.

Validation on Darwin arm64: 48 selected portable scripts (test_soak_*,
test_lookup_parent*, test_u4_*, test_pressure_*, append-lock, PUT phase, symlink,
MKDIR admission, recipe registration, K122 flush-direct, U1 owned-write/refusal).
46 initially passed; phase-only passed all 12 tests with socket permission; MKDIR
requires libefs.a and passed on Linux. XATTR RPC/wire checks passed separately.
Environment inventory PASS (146 variables, 15 modes); generated settings PASS.
Canonical graph rebuilt with sh scripts/rebuild-code-graph.sh; python3
tests/test_code_graph.py: 13 PASS in 73.903s. Extractor gaps remain documented
in GRAPH_REPORT.md; graph edges are not runtime proof.

Linux: existing efs3 aarch64 VM, isolated source directory
/data1/efs/evidence/merge-soak-devel-20261121. No cluster created, mounts used,
or live soak units changed; no network/transport acceptance claim. Source copied
with git archive of the exact tree above. make -j1 efsd efs-fuse efs-mgmt
 tests/test_meta_apply tests/test_open_interface passed under systemd MemoryMax=512M,
MemorySwapMax=0, RuntimeMaxSec=600. The archive lacks Git metadata, so embedded
build/version are unknown (EFS_BUILD_ID make argument did not override EFS_GIT_ID);
these binaries are validation-only, never deployed. SHA256:
- efsd b5250227a9e50b68b02a2b17b43a2fad51985503ff61f87c107c4ee521591e84
- efs-fuse 31589c6923ffbc3361f7d2a2a367c7d0732357a9d0664908526a780159407e50
- efs-mgmt bde7fd1b93c41c61aebcb0d6558e06183f9fa8d03420d7b8e793a467783fa821

Under MemoryMax=250M, MemorySwapMax=0, RuntimeMaxSec=180, sequential commands:
```
./tests/test_meta_apply
./tests/test_open_interface
python3 tests/test_mkdir_admission_apply.py
python3 tests/test_xattr_wire.py
python3 tests/test_xattr_rpc_identity.py
python3 tests/test_u4_xattr_receipt.py
python3 tests/test_lookup_parent_wire.py
python3 tests/test_lookup_parent_authority.py
python3 tests/test_lookup_parent_boundary.py
```
All PASS. Prerequisites: GCC, make, fuse3 and ibverbs development libraries, Python3.
Tests use bounded local fixtures/mocks and temporary storage, not mounted cluster I/O.
The full build on Darwin is NOTRUN to completion because log_ts uses Linux fopencookie.
Full make test and merged-revision continuous soak are NOTRUN. Existing deep-directory,
many-files and other intermittent timeout findings remain OPEN; this merge does not
change their verdicts. Original and normal09 run evidence/revision remain separate.
Owned temporary build/source is removed after unit exit and absence of processes/mounts
are verified; compact external build/test logs remain, no raw payloads committed.
