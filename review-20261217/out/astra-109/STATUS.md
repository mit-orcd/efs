| Row | State | Call and errno before and after | Test commit | Change commit | Tests run and result | Left on hosts (full paths) |
| --- | --- | --- | --- | --- | --- | --- |
| [K676](K676.md) | repaired | Oversized fallocate and posix_fallocate succeed → EFBIG in the callback | c73612d23a8f | a678dc6db5c3, ab98b98e3ab9 | Unit and mounted RED → PASS. Original extra byte read EINVAL, write EFBIG, unlink 0. Final inventory correction passed locally. | fcstor004 `/data1/11/astra109-k676-red-c73612` `/tmp/efs/mounts/astra109-k676-red-c73612`<br>fcstor005 `/data1/11/astra109-k676-fixed-a678dc` `/tmp/efs/mounts/astra109-k676-fixed-a678dc` |
| [K439](K439.md) | stopped | Blocking rewrite gets EIO before its own wait. Unchanged. | efcd7aef2ca9 | — | Manual held-PUT regression RED. Member-down control PASS. Client-side wait needed. | fcstor005 `/data1/11/astra109-k439-stop-efcd7a` `/tmp/efs/mounts/astra109-k439-stop-efcd7a` |
| [K466](K466.md) | shown | Four RELEASE EIO after surrender waits. No errno change. | 566c179d34b7 | 566c179d34b7 logs only | RED → PASS. 34 checker PASS. Slow-case readback 1 match, 2 open EIO. One abnormal client exit. | fcstor003 `/data1/11/astra109-k466-slow-ac55e7` `/tmp/efs/mounts/astra109-k466-slow-ac55e7`<br>fcstor004 `/data1/11/astra109-k466-checkers-ac55e7`<br>fcstor005 `/data1/11/astra109-k466-mount-ac55e7` `/tmp/efs/mounts/astra109-k466-mount-ac55e7`<br>fcstor006 `/data1/11/astra109-k466-k668-ac55e7` `/tmp/efs/mounts/astra109-k466-k668-ac55e7` |
| [K534](K534.md) | taken over | Telemetry unit abort → PASS. No program errno. | Existing test at 566c179d34b7 | a7ebbe3bc06b from 2e34ca094d | Paused 66/200 → 200/200. Normal PASS. Four related units PASS. | fcstor005 `/data1/11/astra109-k534-red-566c17`<br>fcstor006 `/data1/11/astra109-k534-green-a7ebbe`<br>fcstor004 `/data1/11/astra109-k534-units-a7ebbe` |
| [K530](K530.md) | repaired | Invalid test modes → usage, exit 2 | d3f5f89baf2c | 3cf4a4105dd3 | Option check RED → PASS. Linux default path PASS on both heads. Darwin lacks /proc. | — |
| [K435](K435.md) | measured | Unmount succeeds. No seals reclaimed on restart. | 75ed1e6255e5 | — | 10,000 sessions, 10,000 files per member. One-session restart RED. | fcstor005 `/data1/11/astra109-k435-measure-3cf4a4` `/tmp/efs/mounts/astra109-k435-measure-3cf4a4`<br>fcstor004 `/data1/11/astra109-k435-red-75ed1e` `/tmp/efs/mounts/astra109-k435-red-75ed1e` |
| [K380](K380.md) | shown | unlink 0 then ENOENT. Rebuild kept removed data. | 6fadb4227479 | — | Rebuilt 9,052,160 B vs replay 0 B. Live control PASS. Manual test RED. | fcstor003 `/data1/11/astra109-k380-measure-75ed1e` `/tmp/efs/mounts/astra109-k380-measure-75ed1e`<br>fcstor006 `/data1/11/astra109-k380-red-6fadb4` `/tmp/efs/mounts/astra109-k380-red-6fadb4` |

## Waiting for Mike

K466 requires the generated diagnostics.md update at integration. Section 2 excludes that page. [The report](K466.md#pending-documentation-update) includes the exact diff. Two readbacks remain unresolved, and one mount process did not exit normally.
**Tracker release needed.** The fcstor003 measurement ended normally at 04:27:12 UTC on Dec 30 with `END astra109-k380-measure-75ed1e exit=0`. Automatic approval review denied the immediate release because it believed the run was active. The tracker still showed an astra-109 hold after the denial. Mike's follow-up requested another suitable host. I did not retry or reuse the fcstor003 hold. The regression ran on fcstor006, the comparison on fcstor004 and the POSIX suites on fcstor005. The fcstor003 hold needs release by Mike if still listed.

## Declined or skipped steps

- K676 host preparation on fcstor004 initially lacked `tests/faults/efsd`. No daemon started and no call was sampled during setup.
- The selector accepts catalogue names such as `client/efs_fuse/ll_run`. The literal `src/client/efs_fuse/ll_run.c` argument failed with ‘unknown component’. Used the corresponding component for the unit list.
- K439 repair and after-change tests NOTRUN. The mount cannot distinguish or wait on the dead span without an out-of-scope change to src/client/write.c.
- K439 docs-check failed on K466 catalogue counts because K466 registration was already in this worktree. Corrected that tag in the K466 commit. The graph and recipe checks passed. No repeat of the K439 run.
- K466 test selection by literal source path returned unknown component. Used the slash and dotted catalogue entries. K235 OFD release and K236 --parked-open NOTRUN because each deliberately sends signal 9 to a child and this package requires normal stops.
- K466 make docs-check FAIL. The three new delegation-error entries require regeneration of docs/how-it-works/diagnostics.md, outside section 2. No edit to that file. Exact diff in K466.md. Subsequent docs-check results are subject to this same mismatch.
- K466 semantic repair stopped at the RPC boundary. Two separate peer opens of inode 4097 returned EIO before any data was read, despite successful writer close. Run 3 m0 exited −9 during k33_daemons teardown, although the path was unmounted. No rerun.
- K534 and K530 test-source paths were not accepted as production selectors. The telemetry catalogue was checked separately. K530 default Linux process fixture cannot read /proc/PID/stat on Darwin. In the pre-change sandbox --a13-fifth-only reached an access refusal on the default path.
- K435 unclean-stop timing NOTRUN under the normal-stop rule. All three starts measured after clean stops.
- NOTRUN — release of the astra-109 cluster hold on fcstor003 after K380. Automatic approval review did not see the END marker when it assessed the request and considered it premature. No second attempt.
- The single fcstor004 comparison failed on the branch inventory check. The isolated correction passed that check. No second full unit or POSIX run on ab98b98e3ab9 under the once-only rule. See the same-host comparison for the shared exclusions.
- Q3T and Q3R each skipped mmap_write_read. mmap returned ENODEV on the private FUSE mounts. Other POSIX cases passed.

## Commits on astra/109 in order

Base `edb984d547401cf232a4cea7ecc61cabdd2b9c6a` on astra/107. No changes to that branch.

1. `1bc07d3e29a82387b179f2f197c3893f6e128f77` Merge v1.0.3-alpha (`cb0b11071875`).
2. `c73612d23a8f8d8b0b1fb3469c8619294959b582` test(K676): require fallocate to honor both file size limits
3. `a678dc6db5c36941b21f528ce0d84dea1ae8927c` fix(K676): reject fallocate beyond the write and truncate ceilings
4. `efcd7aef2ca9eae1dccb8ee918d337668a5b49cd` test(K439): hold a discarded unit through the blocking rewrite path
5. `566c179d34b73c9ab35b15e78000902d21aa4c68` diagnostics(K466): identify failed drain, recall and RELEASE steps with a log unit
6. `a7ebbe3bc06b38f7e99c116e7e4bf89e5fe2cf2f` test(K534): events_contended waits for the reporter before each batch of events (cherry-pick of 2e34ca094d)
7. `d3f5f89baf2c4c02cce772e4f012fcb2933a1d5f` test(K530): run every advertised qualification test driver option
8. `3cf4a4105dd31b519e66f8d12513d12b100998db` fix(K530): retire two unsupported test-only modes before driver dispatch
9. `75ed1e6255e51d35cef370c0419bf6506d40144a` test(K435): check for collection of a finished session on clean restart
10. `6fadb422747925c87b8e98ec2389211427941241` test(K380): compare a six-member reclaim rebuild with intact replay
11. `ab98b98e3ab9c3d70b2d8a47b4551619fac6cd8b` fix(K676): select negotiated limits by the FUSE API marker, not a header guard

## Run directories

All paths are private to astra-109. No host cleanup requested. The source, run script, logs, temporary work and stores for each run are under the indicated /data1 directory. Each screen used the run name except the K676 measurement after the fixture build, which added `-probe`. For K466, the on-host tree ac55e7880fb2 precedes the catalogue-only adjustment to 566c179d34b7.

- **k676-red** fcstor004 `/data1/11/astra109-k676-red-c73612`, source `/data1/11/astra109-k676-red-c73612/c73612d23a8f`, mount directory `/tmp/efs/mounts/astra109-k676-red-c73612`. END astra109-k676-red-c73612 exit=1. `/data1/11/astra109-k676-red-c73612/k676-8lc5tk9c`
- **k676-fixed** fcstor005 `/data1/11/astra109-k676-fixed-a678dc`, source `/data1/11/astra109-k676-fixed-a678dc/a678dc6db5c3`, mount directory `/tmp/efs/mounts/astra109-k676-fixed-a678dc`. END astra109-k676-fixed-a678dc exit=0. `/data1/11/astra109-k676-fixed-a678dc/k676-8v83v66m` `/tmp/efs/mounts/astra109-k676-fixed-a678dc/.m/k676/mnt`
- **k676-probe** fcstor004 `/data1/11/astra109-k676-red-c73612`, source `/data1/11/astra109-k676-red-c73612/c73612d23a8f`, mount directory `/tmp/efs/mounts/astra109-k676-red-c73612`. END astra109-k676-red-c73612 exit=0. `/data1/11/astra109-k676-red-c73612/k676-ge1ppmsv` `/tmp/efs/mounts/astra109-k676-red-c73612/probe/.m/k676/mnt` `/data1/11/astra109-k676-red-c73612/probe` `/tmp/efs/mounts/astra109-k676-red-c73612/probe`
- **k439-stop** fcstor005 `/data1/11/astra109-k439-stop-efcd7a`, source `/data1/11/astra109-k439-stop-efcd7a/efcd7aef2ca9`, mount directory `/tmp/efs/mounts/astra109-k439-stop-efcd7a`. END astra109-k439-stop-efcd7a exit=0. `/data1/11/astra109-k439-stop-efcd7a/k439-kpex91ud` `/tmp/efs/mounts/astra109-k439-stop-efcd7a/.m/k439/writer`
- **k466-slow** fcstor003 `/data1/11/astra109-k466-slow-ac55e7`, source `/data1/11/astra109-k466-slow-ac55e7/ac55e7880fb2`, mount directory `/tmp/efs/mounts/astra109-k466-slow-ac55e7`. END astra109-k466-slow-ac55e7 exit=0. `/data1/11/astra109-k466-slow-ac55e7/slow3-zu6oy3nn` `/data1/11/astra109-k466-slow-ac55e7/slow2-akvuun98` `/data1/11/astra109-k466-slow-ac55e7/slow1-afsj07tr` `/tmp/efs/mounts/astra109-k466-slow-ac55e7/.m/slow1` `/tmp/efs/mounts/astra109-k466-slow-ac55e7/.m/slow2` `/tmp/efs/mounts/astra109-k466-slow-ac55e7/.m/slow3`
- **k466-checkers** fcstor004 `/data1/11/astra109-k466-checkers-ac55e7`, source `/data1/11/astra109-k466-checkers-ac55e7/ac55e7880fb2`. END astra109-k466-checkers-ac55e7 exit=0.  `/data1/11/astra109-k466-checkers-ac55e7/tsan` `/data1/11/astra109-k466-checkers-ac55e7/asan`
- **k466-mount** fcstor005 `/data1/11/astra109-k466-mount-ac55e7`, source `/data1/11/astra109-k466-mount-ac55e7/ac55e7880fb2`, mount directory `/tmp/efs/mounts/astra109-k466-mount-ac55e7`. END astra109-k466-mount-ac55e7 exit=0. `/data1/11/astra109-k466-mount-ac55e7/k102-mg_ip1kb` `/data1/11/astra109-k466-mount-ac55e7/efs-k236-delegation-20261202-jtyho7g2` `/data1/11/astra109-k466-mount-ac55e7/efs-k236-delegation-20261202-p1wgawvc`
- **k466-k668** fcstor006 `/data1/11/astra109-k466-k668-ac55e7`, source `/data1/11/astra109-k466-k668-ac55e7/ac55e7880fb2`, mount directory `/tmp/efs/mounts/astra109-k466-k668-ac55e7`. END astra109-k466-k668-ac55e7 exit=0. `/data1/11/astra109-k466-k668-ac55e7/c-g2_eqxr3`
- **k534-red** fcstor005 `/data1/11/astra109-k534-red-566c17`, source `/data1/11/astra109-k534-red-566c17/566c179d34b7`. END astra109-k534-red-566c17 exit=134.
- **k534-green** fcstor006 `/data1/11/astra109-k534-green-a7ebbe`, source `/data1/11/astra109-k534-green-a7ebbe/a7ebbe3bc06b`. END astra109-k534-green-a7ebbe exit=0.
- **k534-units** fcstor004 `/data1/11/astra109-k534-units-a7ebbe`, source `/data1/11/astra109-k534-units-a7ebbe/a7ebbe3bc06b`. END astra109-k534-units-a7ebbe exit=0.
- **k435-measure** fcstor005 `/data1/11/astra109-k435-measure-3cf4a4`, source `/data1/11/astra109-k435-measure-3cf4a4/3cf4a4105dd3`, mount directory `/tmp/efs/mounts/astra109-k435-measure-3cf4a4`. END astra109-k435-measure-3cf4a4 exit=0. `/data1/11/astra109-k435-measure-3cf4a4/sessions-v33kfqb9` `/tmp/efs/mounts/astra109-k435-measure-3cf4a4/.m0` `/tmp/efs/mounts/astra109-k435-measure-3cf4a4/.m1` `/tmp/efs/mounts/astra109-k435-measure-3cf4a4/.m2` `/tmp/efs/mounts/astra109-k435-measure-3cf4a4/.m3` `/tmp/efs/mounts/astra109-k435-measure-3cf4a4/.m4`
- **k435-red** fcstor004 `/data1/11/astra109-k435-red-75ed1e`, source `/data1/11/astra109-k435-red-75ed1e/75ed1e6255e5`, mount directory `/tmp/efs/mounts/astra109-k435-red-75ed1e`. END astra109-k435-red-75ed1e exit=2. `/data1/11/astra109-k435-red-75ed1e/k435-597ex98x` `/tmp/efs/mounts/astra109-k435-red-75ed1e/.m/k435/client`
- **k380-measure** fcstor003 `/data1/11/astra109-k380-measure-75ed1e`, source `/data1/11/astra109-k380-measure-75ed1e/75ed1e6255e5`, mount directory `/tmp/efs/mounts/astra109-k380-measure-75ed1e`. END astra109-k380-measure-75ed1e exit=0. `/data1/11/astra109-k380-measure-75ed1e/k380-854ou4ln` `/data1/11/astra109-k380-measure-75ed1e/k380-854ou4ln/saved-journal-5` `/data1/11/astra109-k380-measure-75ed1e/k380-854ou4ln/before-unlink` `/tmp/efs/mounts/astra109-k380-measure-75ed1e/.m/k380/client`
- **k380-red** fcstor006 `/data1/11/astra109-k380-red-6fadb4`, source `/data1/11/astra109-k380-red-6fadb4/6fadb4227479`, mount directory `/tmp/efs/mounts/astra109-k380-red-6fadb4`. END astra109-k380-red-6fadb4 exit=2. `/data1/11/astra109-k380-red-6fadb4/k380-jlzntwj8` `/data1/11/astra109-k380-red-6fadb4/k380-jlzntwj8/saved-journal-5` `/data1/11/astra109-k380-red-6fadb4/k380-jlzntwj8/before-unlink` `/tmp/efs/mounts/astra109-k380-red-6fadb4/.m/k380/client`
- **units** fcstor004 `/data1/11/astra109-units-6fadb4`, source `/data1/11/astra109-units-6fadb4/6fadb4227479`, mount directory `/tmp/efs/mounts/astra109-units-6fadb4`. END astra109-units-6fadb4 exit=1. `/data1/11/astra109-units-6fadb4/base/stores/k90-g80zhdxj` `/data1/11/astra109-units-6fadb4/base/stores/k102-45mnxkry` `/data1/11/astra109-units-6fadb4/base/stores/room-xorxtbx1` `/data1/11/astra109-units-6fadb4/branch/stores/k90-o_sq_b6h` `/data1/11/astra109-units-6fadb4/branch/stores/k102-n02kcvx7` `/data1/11/astra109-units-6fadb4/branch/stores/room-wjuqdmk_` `/data1/11/astra109-units-6fadb4/edb984d54740` `/data1/11/astra109-units-6fadb4/base/tmp` `/data1/11/astra109-units-6fadb4/base/stores` `/tmp/efs/mounts/astra109-units-6fadb4/base/tmp` `/data1/11/astra109-units-6fadb4/branch/tmp` `/data1/11/astra109-units-6fadb4/branch/stores` `/tmp/efs/mounts/astra109-units-6fadb4/branch/tmp`
- **posix** fcstor005 `/data1/11/astra109-posix-6fadb4`, source `/data1/11/astra109-posix-6fadb4/6fadb4227479`, mount directory `/tmp/efs/mounts/astra109-posix-6fadb4`. END astra109-posix-6fadb4 exit=0.  `/data1/11/astra109-posix-6fadb4/q3t/w` `/data1/11/astra109-posix-6fadb4/q3t/o` `/tmp/efs/mounts/astra109-posix-6fadb4/q3t/w` `/data1/11/astra109-posix-6fadb4/q3r/w` `/data1/11/astra109-posix-6fadb4/q3r/o` `/tmp/efs/mounts/astra109-posix-6fadb4/q3r/w` `/tmp/efs/mounts/astra109-posix-6fadb4/q3t/w/loopback/mnt-a` `/tmp/efs/mounts/astra109-posix-6fadb4/q3t/w/loopback/mnt-b` `/tmp/efs/mounts/astra109-posix-6fadb4/q3r/w/loopback/mnt-a` `/tmp/efs/mounts/astra109-posix-6fadb4/q3r/w/loopback/mnt-b`

## Other observations

In the K466 slow-drive experiment on fcstor003, TCP, `ac55e7880fb2`, the 4,097-byte pwrite and close succeeded in all three runs. In two runs the second mount's read-only open returned EIO after waiting, before read could run. With an accessible, unchanged file on a healthy local filesystem that open should return a descriptor. The third run also had an abnormal client exit during unmount. The helper's signal 9 fallback means the final state of that session is uncertain. The devel register search found related work on waits in K470, errno mapping in K517 and unmount in K054 and K090. The observed open was of an existing file, with neither member loss nor an out-of-space setup. The evidence does not establish a new cause, a failed close or any data loss. See [K466](K466.md#slow-drive-result).

## Row checks

Graph rebuilds and all 15 graph tests passed on Mikes-MacBook-Pro-4.local, Darwin arm64, once per row and once on the K676 inventory correction, no transport. The row reports give the individual test commands, their hosts and commit IDs. K676 docs-check passed. K439's check saw the in-progress K466 catalogue entry. K466, K534, K530, K435, K380 and the K676 inventory correction reached the stale generated diagnostic index. The unedited page and its proposed diff are recorded in [K466](K466.md#pending-documentation-update). The manual regressions are `make test-k439-manual`, `make test-k435-manual` and `make test-k380-manual`. All three are intentionally red, kept out of the timed recipes and listed as manual in tests/budgets.tsv.

## Same-host comparison

**One new red line in the recorded comparison, repaired separately.** fcstor004 x86-64, TCP environment, 30 Dec 2026 UTC. One `make -i test` per build on plain `edb984d54740` and `6fadb4227479`. Both make commands returned 0. The comparison returned 1.

| Measure | astra/107 | astra/109 before inventory correction |
| --- | ---: | ---: |
| Commands | 979 | 982 |
| Shared NOTRUN | 10 | 10 |
| Failed | 0 | 1 |
| Unexplained count difference | | 0 |

All three added default commands passed, K676, K466 and K530. The regular Linux test_qualify_driver.py passed on both. The common NOTRUNs were test_cluster_stop (cluster scripts absent), test_rdma_memcheck (no valgrind/memcheck.h), test_rdma_xprt and the seven test_rdma_segmented modes (normal, interrupt, tcp-violation, deadline, burst, burst-asym, churn) because no IB device was selected for these TCP runs. Both archived source trees also skipped the efs-build.sh test requiring .git.

The only added failure was tests/test_env_inventory.py. A read of the stored log under a subsequent inspect grant on fcstor004 found `compile-time mode EFS_WRITE_EXTENT_H (src/client/efs_fuse/ll_run.c:630) has no entry in settings.md`. The header check in K676 had become an apparent build setting. In `ab98b98e3ab9` the callback instead selects the mounted path using the existing FUSE API marker and the K676 fixture supplies it too. The inventory regression passed including negative controls on the new head. The callback preprocessing comparison matched in both modes. See [K676](K676.md#inventory-correction). No second full comparison or POSIX series was run. The checks on the correction do not change the recorded result of scripts/test_compare.py.

Use the [host template](#host-commands) with `id=6fadb4227479`. Send `edb984d54740` separately with the same sender under the same cluster grant, then insert this block.

```sh
mkdir "$root/edb984d54740"
git -C "$HOME/orcd/scratch/efs/efs-src.git" archive src/edb984d54740-tree | tar -x -C "$root/edb984d54740"
for arm in base branch; do
  if [ "$arm" = base ]; then
    export EFS_GIT_ID=edb984d54740 EFS_GIT_BRANCH=astra/107
  else
    export EFS_GIT_ID="$id" EFS_GIT_BRANCH=astra/109
  fi
  export EFS_GIT_DESCRIBE="$EFS_GIT_ID" TMPDIR="$root/$arm/tmp" EFS_STORE_ROOT="$root/$arm/stores"
  mkdir -p "$TMPDIR" "$EFS_STORE_ROOT"
  cd "$root/$EFS_GIT_ID"
  echo "$arm $EFS_GIT_ID"; date -u
  PYTHONPATH=tests python3 -c 'import os,store_root as s; from pathlib import Path; print(s.store_root(),s.mount_path(Path(os.environ["TMPDIR"])));assert str(s.mount_path(Path(os.environ["TMPDIR"]))).startswith(os.environ["mnt"]+"/")'
  if make -j8 test-bins > "$root/$arm/build.log" 2>&1; then
    rc=0
    make -i test > "$root/$arm.test" 2>&1 || rc=$?
    echo "$arm make -i test exit $rc"; date -u
    grep -E 'Error [0-9]+ \(ignored\)|^NOTRUN|^SKIP[: ]|kept store /data1/|^make: .*Aborted' "$root/$arm.test" | tail -28 || true
    grep -E -A1 '^python3 tests/test_(k676_fallocate_size|k466_release_log|k530_driver_options|qualify_driver)\.py' "$root/$arm.test" | cut -c1-180 || true
    tail -3 "$root/$arm.test"
  else
    echo "NOTRUN $arm test-bins failed"
    tail -10 "$root/$arm/build.log"
  fi
done
test -s "$root/base.test" && test -s "$root/branch.test" || exit 77
python3 scripts/test_compare.py "$root/base.test" "$root/branch.test" --host fcstor004
```

## POSIX qualification

fcstor005 x86-64, `6fadb4227479`, 30 December 2026 UTC. The tracker granted cluster use and supplied mlx5_2 and 172.16.223.59. Once per transport using the four POSIX gates of Q3T and Q3R in release-gate-101.md, three local members and two private clients. Both qualification commands returned 0. Both starting and ending identities passed. The RDMA evidence check found no missing proof for any member or mount. All four mount paths were unmounted when the commands ended.

| Transport | Core | Extras | Two clients | Durability | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| TCP | 218 PASS | 5 PASS, 1 SKIP | 72 PASS | 27 PASS | 322 PASS, 1 SKIP |
| RDMA mlx5_2 | 218 PASS | 5 PASS, 1 SKIP | 72 PASS | 27 PASS | 322 PASS, 1 SKIP |

Both exclusions were mmap_write_read, ENODEV, as seen in the earlier release work. The durability gate used an ordinary stop and fresh mount of the test's own private FUSE client as clarified in [the 1.0.7 review](../astra-107/STATUS.md). No host filesystem remount. These are the four requested suites on the branch carrying the 1.0.7 work. The base ran the unit comparison only. No other release gates or cross-host claims.

For a repeat, insert this block into the [template](#host-commands) after preflight. The device and address below apply to fcstor005.

```sh
make -j8 all efsd efs-fuse efs-mgmt tests/faults/efsd > "$root/build.log" 2>&1 || { tail -14 "$root/build.log"; exit 2; }
echo 'PASS build'
for q in q3t q3r; do
  if [ "$q" = q3t ]; then
    export EFS_TRANSPORT=tcp
    set -- --port-base 25000 --private-port-base 25010
  else
    export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
    set -- --port-base 25050 --private-port-base 25060 --rdma-dev mlx5_2 --rdma-ip 172.16.223.59
  fi
  echo "$q $EFS_TRANSPORT $id"; date -u
  rc=0
  python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate "$id" \
    --work "$root/$q/w" --out "$root/$q/o" --keep-work --allow remount \
    --gates identity,posix-core,posix-extras,posix-2client,posix-durability "$@" > "$root/$q.log" 2>&1 || rc=$?
  echo "$q exit=$rc"; date -u
  tail -10 "$root/$q.log"
  PYTHONPATH=scripts python3 - "$root" "$q" <<'PY'
from candidate_run import cell_unshown
from pathlib import Path
import json, sys
d, q = Path(sys.argv[1]), sys.argv[2]
gates = d/q/'o/gates'
why = cell_unshown(d, 'Q3R', 'mlx5_2') if q=='q3r' else lambda g:''
for p in sorted(gates.glob('*/result.json')):
    data = json.loads(p.read_text())
    g = p.parent.name
    print(q,g,data.get('verdict'),str(data.get('reason'))[:220],data.get('fixture',{}).get('cases'),why(g) or 'transport OK')
for p in sorted(gates.rglob('*.tsv')):
    for line in p.read_text(errors='replace').splitlines():
        if any(mark in line for mark in ('NOTRUN','SKIP','FAIL')):
            print(p.name,line[:210])
config = d/q/'o/cluster.json'
if config.is_file():
    for mount in json.loads(config.read_text()).get('mounts',[]):
        path = str(mount['path'])
        print(path, 'STILL MOUNTED' if any(x.split()[1] == path for x in Path('/proc/self/mounts').read_text().splitlines()) else 'unmounted')
PY
done
```

## Tracker closeout

Every screen emitted its END marker. The inventory above includes setup, the red tests and comparison failures. fcstor004 also had a brief read-only inspect grant for the unit log, released after that read. The final /api/held query after releasing fcstor005 listed just one astra-109 hold, the finished K380 measurement on fcstor003. No further activity on that host after the denied release.

## Host commands

For each experiment use a fresh run name under an HTTP 200 tracker grant for astra-109 with the activity listed for the row. Use the existing ORCD connection only. Supply the commit in `id` (12 digits), the ref printed by send-src.sh in `ref`, and the recorded host and a fresh astra109- name in `host` and `run`. The helper is the only source transfer. For a host-local run the following is the common template. Substitute the command block in the relevant row in the indicated location. The mount preflight is only required for mounted tests. The loopback test helper checks individual ports in the interval, starts the test-build daemon and performs normal teardown. Leave the run intact and release that grant once the screen has exited.

```sh
base=/Users/mike/git/efs/.claude/coord-scripts
EFS_SRC_HOST="$host" "$base/send-src.sh" "$id"
# Set ref from the printed archive instruction.
"$base/orcd" "$host" "export id=$id run=$run ref=$ref; bash -s" <<'REMOTE'
set -euo pipefail
test "$(id -un)" = erbmi1
slot=/data1/11
if ! test -d "$slot" || ! test -w "$slot" || ! test "$(findmnt -T "$slot" -n -o TARGET)" = "$slot" || ! test "$(findmnt -T "$slot" -n -o FSTYPE)" = xfs; then echo "NOTRUN $slot missing, unwritable or not mounted XFS"; exit 77; fi
root="$slot/$run"
mkdir "$root" && test -w "$root" || exit 77
export root run id
cat > "$root/run.sh" <<'ASTRAINNER'
set -euo pipefail
exec > "$root/summary" 2>&1
trap 'rc=$?; date -u; echo "$rc" > "$root/exit"' EXIT
date -u; hostname; uname -m
export TMPDIR="$root" EFS_STORE_ROOT="$root" EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_TEST_NORMAL_UNMOUNT=1 EFS_EVIDENCE_PORTS=25000-25099 EFS_TRANSPORT=tcp PYTHONDONTWRITEBYTECODE=1
export EFS_GIT_ID="$id" EFS_GIT_BRANCH=astra/109 EFS_GIT_DESCRIBE="$id"
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" LD_LIBRARY_PATH="$HOME/efs/libfuse/3.18.3/lib"
export mnt="$EFS_MOUNT_ROOT/$run"
src="$root/$id"
mkdir "$src"
git -C "$HOME/orcd/scratch/efs/efs-src.git" archive "$ref" | tar -x -C "$src"
cd "$src"
ss -ltn > "$root/ports"
if grep -Eq ':250[0-9][0-9][[:space:]]' "$root/ports"; then echo 'NOTRUN occupied ports'; exit 77; fi
test -r /dev/fuse && test -w /dev/fuse && command -v fusermount3 || { echo "NOTRUN /dev/fuse or fusermount3"; exit 77; }
mkdir -p /tmp/efs/mounts && mkdir "$mnt"
test -w "$root" && test -w "$mnt" && test "$(readlink -f "$mnt")" = "$mnt" || { echo "NOTRUN $root or $mnt"; exit 77; }
PYTHONPATH=tests python3 -c 'import os,store_root as s; from pathlib import Path; print(s.store_root(),s.mount_path(Path(os.environ["TMPDIR"])));assert str(s.mount_path(Path(os.environ["TMPDIR"])))==os.environ["mnt"]'
# INSERT ROW COMMANDS HERE

ASTRAINNER
cd "$root"
screen -D -m -S "$run" bash "$root/run.sh" || true
tail -120 "$root/summary"
test -s "$root/exit" && echo "END $run exit=$(cat "$root/exit")" || exit 78
REMOTE
```

1.0.9 would carry the K676 size check, K466 error diagnostics, the supplied K534 telemetry test repair and the K530 driver cleanup, plus manual regressions for K439, K435 and K380. The K439 wait needs client work outside scope, K466 confirmation needs investigation beyond the mount, and K435 and K380 were measurement only. The slow-drive peer reads remain inconclusive in two runs. Deliberate signal 9 cases, unclean startup, a real power-loss trigger, mmap and the shared unit exclusions were not tested. Both POSIX transports passed the selected gates on 6fadb4227479. The final K676 inventory correction passed targeted checks without another full run. The generated diagnostics page remains for integration and the completed fcstor003 grant remains for Mike. No push, integration into devel or main, or host cleanup.
