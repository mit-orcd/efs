| Row | State | Test commit | Repair commit | Tests run and result | Left on hosts (full paths) |
| --- | --- | --- | --- | --- | --- |
| K478 | repaired | a3e79b3385 | efa5fdaf5a | 3 red, 20 green. 3 mounted xattr calls EIO. | Shared K517 run on fcstor003 `/data1/11/astra107-517-f7cf4e`, `/tmp/efs/mounts/astra107-517-f7cf4e` |
| K517 | repaired | e2ee06571d, af87abffc0 | 4301c9a101, 12b5d45943 | 44 wrong → 0. B1 PASS including readdir and the find exception. B2 range 104 wrong → 0. | fcstor003 `/data1/11/astra107-517-f7cf4e`, `/data1/11/astra107-517-f7cf4e/src`, `/data1/11/astra107-517-f7cf4e/astra107-k517-0r8kpq9v`, `/data1/11/astra107-517-f7cf4e/c-wdr8l3ln`, `/tmp/efs/mounts/astra107-517-f7cf4e`, `/tmp/efs/mounts/astra107-517-f7cf4e/astra107-k517-0r8kpq9v`. See B1 under [retained directories](#shared-checks-and-retained-directories). |
| K526 | repaired | 697b68c454 | 916baed8cb | Size and O_TRUNC checks PASS. B4 measured an allocation discrepancy. | fcstor003 `/data1/11/astra107-526-916bae`, `/data1/11/astra107-526-916bae/src`, `/tmp/efs/mounts/astra107-526-916bae`, `/data1/11/astra107-526-916bae/k526-oxh61lvo`, `/tmp/efs/mounts/astra107-526-916bae/.m/k526`. See B4 under [retained directories](#shared-checks-and-retained-directories). |
| K412 | stopped | existing on base | — | FAIL on base, fd success with both times unchanged. Needs member change. | fcstor003 `/data1/12/astra107-412-b1e8ac`, `/data1/12/astra107-412-b1e8ac/src`, `/data1/12/astra107-412-b1e8ac/c-ib2qv7oy`, `/data1/12/astra107-412-b1e8ac/efs-k280-j6ie88wk`, `/tmp/efs/mounts/astra107-412-b1e8ac`, `/tmp/efs/mounts/astra107-412-b1e8ac/efs-k280-j6ie88wk` |
| K481 | tests only | 6ff201f90f, edb984d547 | — | Unit A and C red. B3 reached full, four fsync EIO. B5 ordinary K106 PASS. | fcstor003 `/data1/13/astra107-481-b1e8ac`, `/data1/13/astra107-481-b1e8ac/src`, `/data1/13/astra107-481-b1e8ac/efs-k106-whv56i92`, `/data1/13/astra107-481-b1e8ac/c-26v__f8v`, `/tmp/efs/mounts/astra107-481-b1e8ac`, `/tmp/efs/mounts/astra107-481-b1e8ac/efs-k106-whv56i92`. See B3 and B5 under [retained directories](#shared-checks-and-retained-directories). |

## Waiting for Mike

None.

## Declined or skipped steps

- K478 Linux build on fstor007 NOTRUN. My preflight tested /data1 and /data1/efs for parent write access as well as checking the mount. The combined check failed before screen started and did not disambiguate which check failed. Source tree src/aac1071c0a60-tree sent by send-src.sh. No run directory. Hold returned.
- K517 ll_readdir outage NOTRUN in the body. Listing stopped in ll_getattr. The mounted run was on f7cf4e3bc462 before the diagnostic amendment.
- K478 docs-check failed during the initial K517 integration. The amended K517 tree passed. No generated docs changed.
- K517 two allocator controls and rename-open NOTRUN on Darwin (need glibc or FUSE). Both allocators passed in the Linux suite. K131 is a separate live workload outside the fast suite.
- The original K526 allocation measurement was NOTRUN in the first pass. B4 resolves the question below.
- K412 path arm NOTRUN because the fd assertion ends --times. No green, second mount or repair checks because a one-request member stamp is outside mount-only scope.
- K481 initial full_store NOTRUN, no quota failure. One TCP run on fcstor003, b1e8ac72db00 with 6ff201f90f9d tests. 1,405,353,984 bytes still available after the writer interval, zero failed fsync calls. B3 subsequently reproduced it. No write-path repair.
- The first qualification omitted durability because I interpreted the host rule too broadly. Mike clarified that our own normal test remounts are allowed. Durability, mmap and identity were expressly excluded from this follow-up, as was the K412 path arm.
- Both make test runs, 10 NOTRUN plus one SKIP. No selected IB device for test_rdma_xprt and seven test_rdma_segmented cases under TCP, no external cluster scripts for test_cluster_stop, no valgrind/memcheck.h for test_rdma_memcheck, and no .git for test_efs_build. No install or rerun.
- K517 genuine kernel busy mount point and umount conditions NOTRUN. No attempt to disturb the mount hierarchy. The .find capacity exception was tested.
- Q3T and Q3R extras mmap_write_read NOTRUN, mmap returned ENODEV on both mounts as recorded for K005.
- Q3T and Q3R overall NOTRUN, exit 3. I selected POSIX gates without the initial identity step. The ending identity check lacked a starting measurement. No repeat.

- B7 fcstor004 sanitizer checkout returned HTTP 409. No host access followed. The tracker granted fstor007 for the sanitizer run.

## New findings

- K481, previously documented on devel. With all three members full, fsync returned −1 EIO to all four writers after about 30 s each. Linux should report ENOSPC for this condition. The four closes returned −1 ENOSPC. See K481.md for the calls and per-piece counts. Only the test changed in K481.
- B4, fcstor003 x86_64, edb984d54740, one TCP EFS run and a local XFS control. At 562,949,953,290,241 bytes, ftruncate returned −1 EFBIG on EFS and 0 on XFS. On both, fallocate(mode 0) and posix_fallocate with offset 562,949,953,290,240 and length 1 returned 0 and grew separate files to that size. XFS has a different maximum. EFS permits growth via allocation beyond its own ftruncate cap. The devel search found K526's statement about fallocate but no separate row for this range. No row opened and no fix attempted.

## astra/107 in order

Base b1e8ac72db002c8d025c6a0a4e583329edfc920e

- a3e79b338581c552a201a6db0900e9138f8bb5e1 test(k478): reproduce BUSY escaping truncate, fallocate, times and xattr
- efa5fdaf5af16f937e4d0784ed295c2536605cb2 fix(k478): report member and flush BUSY as EIO for times, xattr, truncate and fallocate
- e2ee06571dbef0397dedf3095b186a292405fbd3 test(k517): expose exhausted and stopping replies at the FUSE boundary
- 4301c9a1014c82d9b9bad918b1503f195cd28d24 fix(k517): translate EBUSY at FUSE replies except the .find fetch limit
- 697b68c454e93df4d3d267bbba39c605a669f151 test(k526): expose oversized SETATTR before path and fd truncation
- 916baed8cb0d682d3b98055c96e4d10422c7c85b fix(k526): check both size limits before the first SETATTR lookup
- 6ff201f90f9df1356db50584cc04062481dfbcd7 test(k481): expose quota wait errors and duplicate PUTs on a full store
- af87abffc0eb7464d119ccd1808545f45980c0d1 test(k517): bound the FUSE errno reply for inputs 1 through 4200
- 12b5d459432b5f21ebde5686fb4c4ef2f7397ac6 fix(k517): keep unknown out-of-range errors out of FUSE replies
- edb984d547401cf232a4cea7ecc61cabdd2b9c6a test(k481): drive full_store to a failed fsync or zero available bytes

Worktree `/Users/mike/git/efs-wt-astra-107`. No v1.0.3-alpha tag was present at the final check.

Reports for [K478](K478.md), [K517](K517.md), [K526](K526.md), [K412](K412.md) and [K481](K481.md).

## Follow-up review

- B1 PASS at 6ff201f90f9d. All ten calls succeeded. After recovery the find limit returned EBUSY to ten of twelve simultaneous callers. The earlier two-member outage did not reach the readdir body. This one-member test did.
- B2 PASS after a red test. The marker already mapped correctly. The other 104 inputs above 4095 escaped the old boundary. The new check leaves zero incorrect replies across 1 through 4200.
- B3 FAIL as expected, edb984d54740 on fcstor003 TCP, one run. 2,148,532,224 bytes written and zero available. Four failed fsync calls returned EIO after 30 seconds each. Four closes returned ENOSPC.
- B4 measured on fcstor003 x86_64 at edb984d54740, one TCP EFS run and one local XFS control. Only EFS ftruncate failed at the next byte. Both allocation calls crossed the EFS truncation limit.
- B5 PASS, fcstor004 TCP, edb984d54740, one ordinary K106 run. 11,020 operations, no errors, longest fsync 5.5992 s.
- B6 recorded the K478 helper and reply overlap in K478.md. No edit to the accepted pair.
- B7 PASS with unchanged exclusions. Six local unit and registry checks, 15 graph tests, docs, settings, 8 TSan entries and 7 ASan entries passed. No new nonpasses in 975 base vs 979 head commands.

## Independent joins

On Mikes-MacBook-Pro-4.local, Darwin arm64, no transport. Applied the per-commit binary diffs to temporary indexes initialized at b1e8ac72db00. All 16 selections of the K478, K517, K526 pairs and K481 test applied in order. Taking all reproduced 6ff201f90f9d exactly. This checks patch independence. Repeated once at edb984d54740 with both follow-up K517 commits assigned to K517 and the new K481 commit assigned to K481. All 16 combinations applied again. The full selection reproduced edb984d54740. K412 has no delta.

## Shared checks and retained directories

- Sanitizers, fcstor003 x86_64, no transport, 6ff201f90f9d, one run each. TSan 18 PASS, ASan 17 PASS. Kept `/data1/14/astra107-san-6ff201`, `/data1/14/astra107-san-6ff201/src`, `/data1/14/astra107-san-6ff201/tsan`, `/data1/14/astra107-san-6ff201/tsan/build`, `/data1/14/astra107-san-6ff201/asan`, `/data1/14/astra107-san-6ff201/asan/build`.
- Unit comparison, fcstor003 x86_64, TCP environment, one run each, b1e8ac72db00 and 6ff201f90f9d. No new failures. Kept `/data1/10/astra107-test-6ff201` and `/tmp/efs/mounts/astra107-test-6ff201`.
  - Base `/data1/10/astra107-test-6ff201/base`, `/data1/10/astra107-test-6ff201/base/src`, `/data1/10/astra107-test-6ff201/base/tmp`, `/data1/10/astra107-test-6ff201/base/stores`, `/data1/10/astra107-test-6ff201/base/stores/k90-xf0r4bme`, `/data1/10/astra107-test-6ff201/base/stores/k102-pnuhwb0w`, `/data1/10/astra107-test-6ff201/base/stores/room-9_5g_73p`.
  - Branch `/data1/10/astra107-test-6ff201/branch`, `/data1/10/astra107-test-6ff201/branch/src`, `/data1/10/astra107-test-6ff201/branch/tmp`, `/data1/10/astra107-test-6ff201/branch/stores`, `/data1/10/astra107-test-6ff201/branch/stores/k90-c1y1j4l5`, `/data1/10/astra107-test-6ff201/branch/stores/k102-fjo807w5`, `/data1/10/astra107-test-6ff201/branch/stores/room-_0pq80rz`.
- POSIX, fcstor003 x86_64, 6ff201f90f9d, one run per transport. Kept `/data1/09/astra107-q-6ff201`, `/data1/09/astra107-q-6ff201/src` and `/tmp/efs/mounts/astra107-q-6ff201`.
  - TCP `/data1/09/astra107-q-6ff201/q3t`, `/data1/09/astra107-q-6ff201/q3t/o`, `/data1/09/astra107-q-6ff201/q3t/w`, `/data1/09/astra107-q-6ff201/q3t/w/loopback`, `/data1/09/astra107-q-6ff201/q3t/w/loopback/n1`, `/data1/09/astra107-q-6ff201/q3t/w/loopback/n2`, `/data1/09/astra107-q-6ff201/q3t/w/loopback/n3`, `/tmp/efs/mounts/astra107-q-6ff201/q3t/w/loopback`, `/tmp/efs/mounts/astra107-q-6ff201/q3t/w/loopback/mnt-a`, `/tmp/efs/mounts/astra107-q-6ff201/q3t/w/loopback/mnt-b`.
  - RDMA `/data1/09/astra107-q-6ff201/q3r`, `/data1/09/astra107-q-6ff201/q3r/o`, `/data1/09/astra107-q-6ff201/q3r/w`, `/data1/09/astra107-q-6ff201/q3r/w/loopback`, `/data1/09/astra107-q-6ff201/q3r/w/loopback/n1`, `/data1/09/astra107-q-6ff201/q3r/w/loopback/n2`, `/data1/09/astra107-q-6ff201/q3r/w/loopback/n3`, `/tmp/efs/mounts/astra107-q-6ff201/q3r/w/loopback`, `/tmp/efs/mounts/astra107-q-6ff201/q3r/w/loopback/mnt-a`, `/tmp/efs/mounts/astra107-q-6ff201/q3r/w/loopback/mnt-b`.

- B1 fcstor003 `/data1/11/astra107-b1-6ff201`, `/data1/11/astra107-b1-6ff201/src`, `/data1/11/astra107-b1-6ff201/b1-h3_5u1n1`, `/tmp/efs/mounts/astra107-b1-6ff201`, `/tmp/efs/mounts/astra107-b1-6ff201/.m/b1/mnt`
- B3 fcstor003 `/data1/12/astra107-b3-edb984`, `/data1/12/astra107-b3-edb984/src`, `/data1/12/astra107-b3-edb984/c-8e1z_qp2`, `/data1/12/astra107-b3-edb984/efs-k106-crg80_q2`, `/tmp/efs/mounts/astra107-b3-edb984`, `/tmp/efs/mounts/astra107-b3-edb984/efs-k106-crg80_q2/.m/c/mnt`
- B4 fcstor003 `/data1/13/astra107-b4-edb984`, `/data1/13/astra107-b4-edb984/src`, `/data1/13/astra107-b4-edb984/b4-kej_ga4x`, `/data1/13/astra107-b4-edb984/xfs`, `/tmp/efs/mounts/astra107-b4-edb984`, `/tmp/efs/mounts/astra107-b4-edb984/.m/b4/mnt`
- B5 fcstor004 `/data1/11/astra107-b5-edb984`, `/data1/11/astra107-b5-edb984/src`, `/data1/11/astra107-b5-edb984/c-qz48qhye`, `/data1/11/astra107-b5-edb984/efs-k106-fqv4mwxc`, `/tmp/efs/mounts/astra107-b5-edb984`, `/tmp/efs/mounts/astra107-b5-edb984/efs-k106-fqv4mwxc/.m/c/mnt`
- B7 sanitizers on fstor007 (hostname fstor007-mgmt), x86_64, no transport, edb984d54740. Kept `/data1/efs/src/edb984d54740`, `/data1/efs/bin/edb984d54740`, `/data1/efs/bin/edb984d54740/tsan`, `/data1/efs/bin/edb984d54740/asan`, `/data1/efs/logs/edb984d54740`, `/data1/efs/logs/edb984d54740/astra107-b7-san-edb984`, `/data1/efs/logs/edb984d54740/astra107-b7-san-edb984/tsan`, `/data1/efs/logs/edb984d54740/astra107-b7-san-edb984/asan`, `/data1/efs/runs/astra107-b7-san-edb984`.
- B7 comparison on fcstor003 x86_64, TCP environment. Kept `/data1/10/astra107-b7-test-edb984` and `/tmp/efs/mounts/astra107-b7-test-edb984`.
  - Base `/data1/10/astra107-b7-test-edb984/base`, `/data1/10/astra107-b7-test-edb984/base/src`, `/data1/10/astra107-b7-test-edb984/base/tmp`, `/data1/10/astra107-b7-test-edb984/base/stores`, `/data1/10/astra107-b7-test-edb984/base/stores/k90-xvvq1po6`, `/data1/10/astra107-b7-test-edb984/base/stores/k102-7sqcqqkf`, `/data1/10/astra107-b7-test-edb984/base/stores/room-z0dk46ci`.
  - Head `/data1/10/astra107-b7-test-edb984/branch`, `/data1/10/astra107-b7-test-edb984/branch/src`, `/data1/10/astra107-b7-test-edb984/branch/tmp`, `/data1/10/astra107-b7-test-edb984/branch/stores`, `/data1/10/astra107-b7-test-edb984/branch/stores/k90-ymkqv_bc`, `/data1/10/astra107-b7-test-edb984/branch/stores/k102-exzvr9l4`, `/data1/10/astra107-b7-test-edb984/branch/stores/room-yrxyhe7m`.

All screen runs ended. No astra-107 hold remained in the tracker after the last release. Run trees were left for Mike.

## End-of-branch checks

The checks in this section are the accepted first pass. B7 records the new head. Tracker session astra-107, agent astra. Each run used HTTP 200 before the first ORCD action, the approved orcd and send-src.sh tools, a new screen session, a writable local XFS slot and a separate directory. All remote figures below are one run per command per build on fcstor003 x86_64. Branch is 6ff201f90f9d and base is b1e8ac72db00. Source trees were unpacked from src/6ff201f90f9d-tree and src/b1e8ac72db00-tree. The final transfer reported tree 1970b6930d70. The reports describe the recorded directories. For a repeat choose fresh run names beginning astra107- and confirm the port range, mount path and tracker allocation first. No release commit, branch push or integration into another branch.

### Same-host unit comparison

PASS for the comparison, with the same exclusions in both arms. scripts/test_compare.py counted 975 base vs 978 branch commands. Zero failures, zero differences in nonpasses, zero unexplained differences in counts. K478, K517 and K526 were the three additions and passed. K481 was intentionally manual. The two allocator controls that needed glibc ran on Linux and passed, as did test_wb_interface, test_open_interface, test_address_parser.py, test_fuse_worker_options.py and test_k566_perror_export.py.

Each arm reported ten NOTRUN entries. tests/test_cluster_stop.py lacked the external cluster scripts. tests/test_rdma_memcheck.py lacked valgrind/memcheck.h. The TCP environment for make test did not select an IB device for tests/test_rdma_xprt or tests/test_rdma_segmented in normal, interrupt, tcp-violation, deadline, burst, burst-asym and churn. An additional SKIP for tests/test_efs_build.py in both arms is also NOTRUN because the sent source trees contain no .git directory.

Used make -i test and scripts/test_compare.py as in docs/how-it-works/testing.md. The -i option keeps running after an error so both entire command lists can be compared. No PASS inferred from make's own exit code. The unit suite ran in a TCP environment. Inside the allocated screen with id=6ff201f90f9d, root set to the fresh data directory and mnt to /tmp/efs/mounts followed by the same run name

```sh
export EFS_STORE_ROOT="$root" TMPDIR="$root" EFS_MOUNT_ROOT=/tmp/efs/mounts
export EFS_EVIDENCE_PORTS=24800-24899 EFS_TEST_NORMAL_UNMOUNT=1 EFS_TRANSPORT=tcp
export PYTHONDONTWRITEBYTECODE=1 LD_LIBRARY_PATH="$HOME/efs/libfuse/3.18.3/lib"
ss -ltn > "$root/ports"
if grep -Eq ':248[0-9][0-9]\s' "$root/ports"; then echo 'NOTRUN occupied ports'; exit 2; fi
test -r /dev/fuse && test -w /dev/fuse && command -v fusermount3 || { echo "NOTRUN /dev/fuse or fusermount3"; exit 2; }
mkdir -p /tmp/efs/mounts && mkdir "$mnt"
test -w "$root" && test -w "$mnt" && test "$(readlink -f "$mnt")" = "$mnt" || { echo "NOTRUN $root or $mnt"; exit 2; }
for arm in base branch; do
  if [ "$arm" = base ]; then
    export EFS_GIT_ID=b1e8ac72db00 EFS_GIT_BRANCH=base
  else
    export EFS_GIT_ID="$id" EFS_GIT_BRANCH=astra/107
  fi
  export EFS_GIT_DESCRIBE="$EFS_GIT_ID" TMPDIR="$root/$arm/tmp" EFS_STORE_ROOT="$root/$arm/stores"
  mkdir -p "$root/$arm/src" "$TMPDIR" "$EFS_STORE_ROOT"
  git -C ~/orcd/scratch/efs/efs-src.git archive "src/$EFS_GIT_ID-tree" | tar -x -C "$root/$arm/src"
  cd "$root/$arm/src"
  echo "$arm $EFS_GIT_ID"
  PYTHONPATH=tests python3 -c 'import os,store_root as s; from pathlib import Path; print(s.store_root(),s.mount_path(Path(os.environ["TMPDIR"])));assert str(s.mount_path(Path(os.environ["TMPDIR"]))).startswith(os.environ["mnt"]+"/")'
  if make -j8 test-bins > "$root/$arm/build.log" 2>&1; then
    rc=0
    make -i test > "$root/$arm.test" 2>&1 || rc=$?
    echo "make -i test exit $rc"
    grep -E 'Error [0-9]+ \(ignored\)|^NOTRUN|^SKIP[: ]|kept store /data1/' "$root/$arm.test" | tail -35 || true
    grep -E '^python3 tests/test_(client_allocator|client_large_alloc|k478_errno|k517_reply_errno|k526_size|fuse_worker_options|k566_perror_export|address_parser)\.py|^\./tests/test_(wb|open)_interface' "$root/$arm.test" || true
    tail -3 "$root/$arm.test"
  else
    echo "NOTRUN $arm test-bins failed"
    tail -10 "$root/$arm/build.log"
  fi
done
python3 scripts/test_compare.py "$root/base.test" "$root/branch.test" --host fcstor003
```

### POSIX suites

One run per transport, 6ff201f90f9d on fcstor003 x86_64, three loopback members and two mounts per run. Both sets of selected POSIX suites passed with one explicit exclusion per transport. The driver returned 3 (NOTRUN) for each overall qualification. I selected the POSIX suites without the starting identity gate. The final identity check therefore could not compare starting and ending binaries. Only the individual suite results are established.

| Transport | Core | Extras | Two clients | Durability | End identity |
| --- | --- | --- | --- | --- | --- |
| TCP | 218 PASS | 5 PASS, 1 NOTRUN | 72 PASS | NOTRUN | NOTRUN |
| RDMA, mlx5_2 | 218 PASS | 5 PASS, 1 NOTRUN | 72 PASS | NOTRUN | NOTRUN |

mmap_write_read skipped because mmap returned ENODEV, a known limitation recorded in K005. The RDMA proof checked logs for all three members and both mounts on mlx5_2. TCP carried RDMA setup. No data transport fallback reported. The client paths for all four mounts were unmounted at the end.

Commands follow docs/how-it-works/release-gate-101.md Q3T and Q3R, scripts/evidence/gate101/p4.sh and p5.sh, selecting the POSIX gates only. The durability gate declares a remount requirement in scripts/qualify.py. The initial run omitted it. The review clarified that our own private remounts are allowed and assigned this suite to the release run. Both durability cells are NOTRUN. The loopback fixtures use normal teardown and --keep-work. The RDMA check uses candidate_run.cell_unshown as in gate_rdma. Inside a separate fresh screen session with id, root, mnt and the same environment as above and src set to a new directory name under root

```sh
export EFS_GIT_ID="$id" EFS_GIT_DESCRIBE="$id" EFS_GIT_BRANCH=astra/107
ref="src/$id-tree"
mkdir "$src"
git -C ~/orcd/scratch/efs/efs-src.git archive "$ref" | tar -x -C "$src"
cd "$src"
make -j8 all efsd efs-fuse efs-mgmt tests/faults/efsd > "$root/build.log" 2>&1 || { tail -14 "$root/build.log"; exit 2; }
echo 'PASS build'
ss -ltn > "$root/ports"
if grep -Eq ':248[0-9][0-9]\s' "$root/ports"; then echo 'NOTRUN occupied ports'; exit 2; fi
test -r /dev/fuse && test -w /dev/fuse && command -v fusermount3 || { echo "NOTRUN /dev/fuse or fusermount3"; exit 2; }
mkdir -p /tmp/efs/mounts && mkdir "$mnt"
test -w "$root" && test -w "$mnt" && test "$(readlink -f "$mnt")" = "$mnt" || { echo "NOTRUN $root or $mnt"; exit 2; }
PYTHONPATH=tests python3 -c 'import os,store_root as s; from pathlib import Path; print(s.store_root(), s.mount_path(Path(os.environ["TMPDIR"]))); assert str(s.mount_path(Path(os.environ["TMPDIR"])))==os.environ["mnt"]'
for q in q3t q3r; do
  if [ "$q" = q3t ]; then
    export EFS_TRANSPORT=tcp
    set -- --port-base 24800 --private-port-base 24810
  else
    export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
    set -- --port-base 24850 --private-port-base 24860 --rdma-dev mlx5_2 --rdma-ip 172.16.223.57
  fi
  rc=0
  python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate "$id" --work "$root/$q/w" --out "$root/$q/o" --keep-work --gates posix-core,posix-extras,posix-2client "$@" > "$root/$q.log" 2>&1 || rc=$?
  echo "$q exit=$rc"
  tail -10 "$root/$q.log"
  PYTHONPATH=scripts python3 - "$root" "$q" <<'PY'
import sys, json
from pathlib import Path
from candidate_run import cell_unshown
d, q = Path(sys.argv[1]), sys.argv[2]
why=cell_unshown(d, 'Q3R', 'mlx5_2') if q=='q3r' else lambda g:''
for p in sorted((d/q/'o/gates').glob('*/result.json')):
    data=json.loads(p.read_text())
    g=p.parent.name
    print(q,g,data.get('verdict'),str(data.get('reason'))[:220],data.get('fixture',{}).get('cases'),why(g) or 'transport OK')
PY
done
```

## B7 verification at edb984d54740

One local run per command on Mikes-MacBook-Pro-4.local, Darwin arm64, no network transport. Compared with 6ff201f90f9d, the sole product file changed is src/client/efs_fuse/ll_run.c. The other paths are the Makefile, tests/budgets.tsv, tests/test_k517_reply_range.py and tests/test_k106_halt_fsync_live.py.

scripts/tests_for.py expects a subsystem identifier. It listed no catalogue row for Makefile and reported unknown components for the other four literal paths. Its client/efs_fuse/ll_run tag selected the three row units, the B2 range unit and K518. Ran the union once and added the test registry and budget check for the non-source changes. All six passed. The K517 table reported zero wrong replies. The interval check preserved every valid positive errno except EBUSY, which maps to EIO. The find marker 4112 became EBUSY.

```sh
for f in Makefile src/client/efs_fuse/ll_run.c tests/budgets.tsv tests/test_k106_halt_fsync_live.py tests/test_k517_reply_range.py client/efs_fuse/ll_run
do
    python3 scripts/tests_for.py "$f"
done
python3 tests/test_k478_errno.py
python3 tests/test_k517_reply_errno.py
python3 tests/test_k526_size.py
python3 tests/test_k517_reply_range.py
python3 tests/test_k518_lock_window.py
python3 tests/test_make_test_recipe.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
make docs-check
python3 scripts/gen_settings.py --check
```

The graph rebuild, all 15 code graph tests, docs-check and the settings check passed. Unresolved graph edges remain, so the caller table uses direct source inspection as well.

### Sanitizers for ll_run.c

One run per entry on fstor007 (hostname fstor007-mgmt), x86_64, no network transport, edb984d54740. ThreadSanitizer PASS, 8 run and 0 failed. AddressSanitizer with undefined-behavior checks PASS, 7 run and 0 failed. The seven common entries below include K170's extracted ll_fallocate_run. The thread list also names k263_read_pair. No selected entry skipped.

The tracker returned 409 for fcstor004 and 200 for fstor007. Set id to the candidate, run to a fresh astra107- name, src to /data1/efs/src/$id, bin to /data1/efs/bin/$id and root to /data1/efs/logs/$id/$run. Use the approved ORCD screen with the source tree sent by send-src.sh. Keep new source, build and log directories separate.

```sh
export PYTHONDONTWRITEBYTECODE=1 EFS_GIT_ID="$id" EFS_GIT_BRANCH=astra/107 EFS_GIT_DESCRIBE="$id"
export TMPDIR="$bin" EFS_STORE_ROOT="/data1/efs/runs/$run" EFS_EVIDENCE_PORTS=24800-24899 EFS_TRANSPORT=tcp EFS_TEST_NORMAL_UNMOUNT=1
export LD_LIBRARY_PATH="/data1/efs/libfuse/3.18.3/lib:$HOME/efs/libfuse/3.18.3/lib"
mkdir "$bin" "$EFS_STORE_ROOT"
ss -ltn > "$root/ports"
if grep -Eq ':248[0-9][0-9]\s' "$root/ports"; then exit 2; fi
ref="src/$id-tree"
mkdir "$src"
git -C ~/orcd/scratch/efs/efs-src.git archive "$ref" | tar -x -C "$src"
cd "$src"
export EFS_SAN_JOBS=8
for mode in tsan asan; do
  export EFS_SAN_ONLY="k170_open_flush k226_record_lock_release k410_setattr_busy k510_open_trunc k510_truncate_caller k518_lock_window readdir_large"
  if [ "$mode" = tsan ]; then export EFS_SAN_ONLY="$EFS_SAN_ONLY k263_read_pair"; fi
  export EFS_SAN_LOGDIR="$root/$mode"
  mkdir "$EFS_SAN_LOGDIR" "$bin/$mode"
  ln -s "$bin/$mode" "$EFS_SAN_LOGDIR/build"
  rc=0
  make "$mode-check" > "$root/$mode.log" 2>&1 || rc=$?
  echo "$mode exit=$rc"
  tail -25 "$root/$mode.log"
done
```

### Repeat comparison after the reply change

PASS on fcstor003 x86_64 in the TCP unit environment. One run per build. Plain b1e8ac72db00 had 975 commands and edb984d54740 had 979. scripts/test_compare.py reported “0 only in head (0 unknown), 0 only in base” and “+0 unexplained”. All four added commands passed, namely test_k478_errno, test_k517_reply_errno, test_k517_reply_range and test_k526_size. The K481 cases stayed manual.

Both sides had the same ten NOTRUN entries and one further SKIP. The cluster scripts and valgrind/memcheck.h were unavailable. The TCP environment did not select an IB device for test_rdma_xprt and seven test_rdma_segmented modes. test_efs_build needs .git and was also NOTRUN in these archived trees. These exclusions match the first comparison. No new failures.

To repeat, use the same-host commands in the first comparison above in a fresh run directory at id=edb984d54740, with base still b1e8ac72db00. The descriptive grep additionally named k517_reply_range. The two make commands and the comparison command were unchanged. The source transfer reported tree 6df34f823912.

## Release scope

1.0.7 would include the K478 and K517 mount errno changes, the K517 check against invalid positive reply values and the K526 truncation size check. K412 remains out because a synchronous member-clock stamp needs member work. K481 supplies tests only because the upload repair belongs to the write-path work. The allocation discrepancy is measurement only. The earlier TCP and RDMA POSIX results stand at 6ff201f90f9d. The review excluded durability, mmap, release identity and the K412 path arm from this follow-up. The identical unavailable fast-suite controls, a live kernel busy mount point and cross-mount K412 visibility remain untested. All runs ended and all holds were released. No release, push or branch integration was made.
