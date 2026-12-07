# Held-descriptor visibility and export-root timestamp authorization

The private branch `investigation/held-descriptor` incorporated canonical `devel` at `855de3e29ded10006884a018aba6cfae3b6c8d03`. The full run used committed source `53c21d4578a50858571ac957b13d99f47b8e9e5b`. This investigation made no change to canonical `devel`.

- `3a8e9efc6` integrates the current branch with one existing timestamp permission guard. The generic authorization rule applies to the export root; both-NOW for nonowners needs actual write access. The permissions-only GETATTR path, implicit truncate times and original directory DAC fixes remain.
- `cfd89fd9d` makes mounted descriptor reads query the owner for size and reload the requested layout before reuse of cached bodies. The read keeps the existing unpublished-range overlay and bounded read-round checks. Missing read authority reports EIO, with the explicitly known unlink-open fallback after a definitive reply. This deliberately changes the mounted K187 EOF-on-failed-refresh policy; the lower-level read benchmark API retains its existing cache behavior. `50dd14987` preserves the lower-level reader's staged lookup behavior.
- The same product commit makes sparse seek consult the owner by FileID, honor accepted local writes, and check the owner's revision and size before using its layout. Its finite scan can use the POSIX all-data layout for a large region. Failed layout authority is EIO. It performs no forced flush, REPORT or PUT.
- `1a32b73ad` separates immediate held-read and held-seek fixtures, retains past-EOF/negative/boundary checks and makes the root remount worker own its result detail. `7d6f2046f` adds export-root path and fd DAC checks through peer mode changes, including real credentials, NULL/NOW/OMIT, group class and denied mutation. The existing UID-zero behavior does not establish other Linux capability configurations.

## Before and after

The retained baseline normal binaries from `2011acb7` failed the isolated first read after peer growth and isolated seek after peer shrink. A separate libfuse diagnostic showed the READ reaching FUSE and an empty successful reply (request 50, response length 16 bytes, header only). A LSEEK request also reached FUSE; the syscall returned 4096 at the new 128-byte EOF. Neither observation establishes that the old read hit the TTL branch, although the previous code made that branch possible. The first runner attempt ended before starting a cluster because its test helper defaulted to the fault daemon. Its receipt remains alongside the normal baseline and diagnostic receipts at `/home/mike/efs-artifacts/held-descriptor-baseline-20261205`.

The first normal candidate at `1a32b73a` passed both held-descriptor cases. Its separate timestamp case used a fixture under the host owner's 0700 home and failed with EACCES before reaching the expected timestamp authorization. That failure and its fixture remain in `/home/mike/efs-artifacts/efs-held-candidate-1a32b73a`. The complete run uses the gate's accessible owned `/tmp` fixtures. The local K167 harness killed the export-root bypass restoration mutant plus 13 other permission and stale-path mutants.

## Exact normal build

The WSL2 source tar SHA-256 is `e4d46bb7d91673331e424b0c233e280be663f4787b7e338743adda4ea642934b`. The build used the normal targets `efsd efs-fuse efs-mgmt` with the full commit for both build-ID flags. The build tree validated 5,641 source archive entries.

| Binary | SHA-256 |
| --- | --- |
| `efsd` | `aa5983b8c5747ab49db9c8732478aa55b8f13ebb7dd384bae61fa2e61881687d` |
| `efs-fuse` | `77277e813fc569085c1ed2468a5cdf2c1d084d0efb3cad91d7149982bb6b780c` |
| `efs-mgmt` | `8e9053c8fa158f4c4518d86d3fd16757d690349023346f771073a9dadcc7f826` |

Each profile exercises the full POSIX inventory, including both 224-case basic lanes, 29 identity, 72 peer, 27 persistence prepare, 27 persistence verify and 62 extended root cases (665 cases per profile). The previous 662 inventory grew by one landed timestamp group case and two independent descriptor cases. Old case deadlines, 80 writes/15 seconds for mtime, the 75-second directory override, the 60-second persistence limit and the original 1,200-second stage bounds apply. Each profile starts four main FUSE clients and two groups of four background workers. The stock persistence remount reuses the original absolute path while the extended root suite independently cold-remounts at a distinct path.

The local sparse seek helper, export DAC, K167, K185, K188/K194, metadata authority, fence-read and six C7 harness tests passed. The canonical project graph rebuilt with eight known-defect checks and passed all 15 graph tests. Docs checks and Git whitespace checks passed.

## Full Windows WSL2 results

The integration ran on `DESKTOP-JCOFGQ9`, kernel `6.18.58.1-microsoft-standard-WSL2`, with three-member private TCP clusters, 2 GiB quota per member. The ordinary actor ran as UID/GID 1000 with no supplemental groups. The root suites checked dropped credentials and checked mounts for `allow_other,nosuid,nodev` without kernel `default_permissions`. The host started with a load average of 0.62 / 0.61 / 0.57 and no existing EFS test or profiling process.

**C7 remains open and FAIL.** Each row reports **PASS / FAIL / SKIP / NOTRUN**.

| Suite | Default | Metadata-low | Buffers-low | Combined-low |
| --- | ---: | ---: | ---: | ---: |
| basic-a | 219 / 2 / 3 / 0 | 219 / 2 / 3 / 0 | 221 / 1 / 2 / 0 | 220 / 1 / 3 / 0 |
| basic-b | 221 / 1 / 2 / 0 | 221 / 1 / 2 / 0 | 220 / 1 / 3 / 0 | 220 / 1 / 3 / 0 |
| identity | 27 / 0 / 0 / 2 | 27 / 0 / 0 / 2 | 27 / 0 / 0 / 2 | 27 / 0 / 0 / 2 |
| peer | 72 / 0 / 0 / 0 | 72 / 0 / 0 / 0 | 72 / 0 / 0 / 0 | 72 / 0 / 0 / 0 |
| prepare | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 |
| verify | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 | 27 / 0 / 0 / 0 |
| root | 58 / 0 / 4 / 0 | 58 / 0 / 4 / 0 | 58 / 0 / 4 / 0 | 58 / 0 / 4 / 0 |
| total | 651 / 3 / 9 / 2 | 651 / 3 / 9 / 2 | 652 / 2 / 9 / 2 | 651 / 2 / 10 / 2 |

All four profiles passed both immediate descriptor cases, export-root timestamp authorization, the directory DAC regression, and the independent root metadata cold-remount case. All eight basic lanes passed the local sparse EOF boundary case. Persistence verified 27/27 after each clean remount including the absolute symlink. The retained Linux `pwrite` with `O_APPEND` mismatch failed twice in every profile. The unchanged 80-write mtime case timed out at 15 seconds in basic lane A for default and metadata-low. All eight `dir_many_files` cases passed. Identity contained two ACL NOTRUNs and root contained four ACL SKIPs per profile because setting ACLs returned EOPNOTSUPP. The base suites additionally recorded mmap ENODEV and catalog-indexing skips. No ordinary failures canceled another profile.

| Profile | Effective metadata / soft body / hard / drain / read (MiB) | Evicted rows | Dropped tabs | Buffer-pressure records | Background pass / fail |
| --- | --- | ---: | ---: | ---: | ---: |
| Default | 256 / 128 / 256 / 64 / 64 | 0 | 0 | 0 | 797 / 0 |
| Metadata-low | 16 / 128 / 256 / 64 / 64 | 6,169 | 1,152 | 0 | 856 / 0 |
| Buffers-low | 256 / 1 / 32 / 32 / 32 | 0 | 0 | 23 | 677 / 0 |
| Combined-low | 16 / 1 / 32 / 32 / 32 | 6,185 | 1,152 | 94 | 735 / 0 |

Each profile recorded 28 matching before/after settings samples for 14 mounts, tied to PID, process start time and mount identity. The 1 MiB body target is soft. The three 32 MiB buffer budgets total 96 MiB and the fixture's body-pressure lines used that limit. Pressure was joined to the owned writer lifetime. The separate cold fixture passed exact bytes and metadata in every profile. The settings describe client caches. Every profile closed its owned three nodes and 14 mount processes cleanly. Independently, at 01:16:14 EST there were zero owned mounts and product PIDs, the service reached MainPID 0, and all binary hashes and the source inventory matched before and after.

## Supplemental mounted regressions

These tests ran after the four complete gate profiles, on the exact same normal source and binary hashes and fresh, separate clusters. The existing K187 and K195 scenarios selected the normal FUSE binary at its production TTL. Their fault-binary TTL-zero versions were not rerun.

| Test | Result |
| --- | --- |
| K187 held read after growth | PASS, including empty-to-grown, multichunk reads, sequential following and an unpublished local write |
| K195 read with unflushed data after peer truncate | PASS, all eight shrink/rewrite and dirty-offset cases before and after fsync |
| K188 delayed flush after peer truncate | PASS, six files including cold readback |
| One member stopped | PASS, the held read and seek saw the committed peer byte |
| Metadata quorum unavailable | PASS against the strict mounted policy, with read and seek each returning EIO in 15.970 s |
| Independent supplemental closure | PASS, MainPID 0 and zero remaining owned mounts or EFS processes |

The FUSE diagnostic distinguishes a successful empty EFS reply from a kernel that omitted READ. It does not establish the precise TTL decision in that old execution. The full workload ran without CPU profiling, so the timing results do not give causal attribution. These runs did not qualify other capability configurations, RDMA, or newer libfuse. Canonical `devel` advanced during the run to `d5339b8c1f7498c7368e3c2a45050708fc748e03`, which includes a private libfuse build recipe. The integrated candidate used the existing WSL2 libfuse 3.16.2 and remains unmerged.

## Reproduction and evidence

Run the normal build in the frozen source tree on the owned WSL2 host. The qualified run used the repository's original stage limits and an outer service limit of 21,600 seconds, a 90-second stop budget, 16 GiB and 1,000 tasks. Execute the C7 command as root with fresh work and output paths and the real local unprivileged actor.

```sh
revision=53c21d4578a50858571ac957b13d99f47b8e9e5b
make -j8 EFS_GIT_ID="$revision" EFS_GIT_DESCRIBE="$revision" \
  EFS_GIT_BRANCH=investigation-held-descriptor efsd efs-fuse efs-mgmt
sha256sum efsd efs-fuse efs-mgmt
python3 scripts/qualify.py low-cache-posix --candidate "$revision" \
  --work /tmp/efs-held-gate-NEW-runs --out /owned-evidence/NEW-gate --as-user LOCAL_USER
```

The compact archive contains the full case receipts, baseline and supplemental receipts and launchers. Its full gate manifest SHA-256 is `1e0e9c3ba7dbce2d6cbc9af55616c1109ec337279b612127fc875c9954819bfe`. All 38 packed manifest files matched independently. Full raw evidence is retained on WSL2 at `/home/mike/efs-artifacts/efs-held-gate-53c21d45-wsl2`, with fixtures in `/tmp/efs-held-gate-53c21d45-runs` and `/tmp/efs-held-extras-53c21d45`. The earlier 662-case runs and their remount harness failures remain under their original evidence and fixture paths.
