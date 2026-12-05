# AMD privileged POSIX qualification, December 4, 2026

**Verdict: FAIL for Linux POSIX timestamp authorization on the AMD EFS mount.** This extends the privileged identity qualification to ownership, DAC, timestamp authorization and persistence across FUSE clients and a remount. It establishes a single-run correctness result.

| Inventory | Selected | PASS | FAIL | SKIP | NOTRUN |
|---|---:|---:|---:|---:|---:|
| Existing identity cases | 29 | 27 | 0 | 2 | 0 |
| Additional privileged cases | 17 | 14 | 1 | 2 | 0 |
| AMD EFS total | 46 | 41 | 1 | 4 | 0 |
| Same-host XFS control | 46 | 43 | 0 | 1 | 2 |

## Findings

- `timestamp_now_and_omit_permissions` failed at its first authorization assertion. UID and GID 65533 (real, effective and saved), with no supplementary groups and zero effective, permitted, inheritable and ambient capabilities, submitted explicit `os.utime(..., ns=...)` on a mode-0666 regular file owned by UID/GID 65534. EFS returned 0. On the same AMD Linux kernel, the same XFS fixture returned `EPERM` (1). The request supplied the fixture's existing atime and mtime, so this establishes incorrect authorization of the request. The later `UTIME_NOW` and `UTIME_OMIT` assertions in this case were unreached on EFS and passed on XFS. Root explicit path/FD timestamps and symlink no-follow timestamps passed on EFS.
- Four ACL cases skipped on EFS when `acl_set_file` reported `EOPNOTSUPP` (95). All four passed on the XFS control. The XFS report skips the persistence preparation and marks its two dependent EFS mount checks NOTRUN.
- Independent mount B and the post-restart mount C both saw the prepared directory as UID 65534, GID 65532, mode 02775, and its 16-byte file as UID 65533, GID 65532, mode 0640. A supplementary-group actor read the exact payload and received `EACCES` for write. The unrelated actor received `EACCES` for read. The existing writable FD remained usable after root changed ownership and permissions, while a new open was denied.
- The first attempt at mounting again used the original path. The client drained and unmounted, but Linux recycled its mount ID, so the guard stopped before executing the remount case. Recovery mounted a distinct path after a clean restart of the three retained stores, verified all original binary hashes, and ran only the pending case. The original result remains intact. The first two provisioning attempts admitted zero cases. The first used obsolete daemon options, and the second stopped after mkfs returned `-15` before the leader admitted it. The qualified run waited for that documented startup condition.

Linux references for the syscall expectations: [utimensat(2)](https://man7.org/linux/man-pages/man2/utimensat.2.html), [chown(2)](https://man7.org/linux/man-pages/man2/chown.2.html), and [capabilities(7)](https://man7.org/linux/man-pages/man7/capabilities.7.html).

## Environment and identity

- Canonical devel at freeze was `c79a587b9d1277228535e0a55b9de24cf09cb69f`. The fresh campaign binaries were compiled from test-only commit `286a8fc285becc1a9d73fced3ecc60e73c9645e7`. The case implementations are from `0f98036889da31e86e7d01c26dac00ee338a5a8b`. The remount controller guard and recovery launcher are from `e5fb18ffe698a3d38e0761b0e42dca4b24dac0d8`. Production source is identical to the frozen devel.
- `amd_efs` / amd-395, AMD Ryzen AI Max+ 395, Linux `7.0.0-44-generic`, GCC 15.2.0, XFS backing stores and a private XFS bind mount for the semantic control. Normal optimized build with no profiling or fault instrumentation.
- EFS cluster `8bd3cadcfa0c873c` had three committed root-owned voters, TCP on loopback ports 24191–24193, discovery disabled, 2 GiB/member, and a newly formatted export. Server fragments used the required direct I/O path. FUSE used its normal buffered path. At most one test case ran at a time.
- Effective EFS mount options included `rw,nosuid,nodev,relatime,user_id=0,group_id=0,allow_other,max_read=524288`. EFS enforced permissions in userspace. XFS control used `rw,nosuid,nodev,noatime`. Root had real/effective/saved UID/GID 0 and initial effective mask `000001ffffffffff`. The runner requires CHOWN, DAC_OVERRIDE, FOWNER, FSETID, SETGID and SETUID. Actors took numeric IDs 65534, 65533 and 65532 with explicit primary and supplementary groups. Positive create/read probes passed as all three actors on both EFS clients. The native helper only printed identity fields.
- Each case had 15 seconds, with the existing 10-second actor and eight-second native-exec budgets. The XFS negative control fed a successful unprivileged read to the denial oracle and confirmed an assertion failure. The four identity-oracle unit tests and 15 repository graph tests passed. Graph extraction reported a parse warning in `include/efs/protocol.h` and incomplete graph coverage.

### SHA-256

| Artifact | SHA-256 |
|---|---|
| Source manifest | `0d9000900d3dc019b5d2bae064404f1408bafda2bfdbdfc320f82c991869f99f` |
| efsd | `c1e91d31d5d1f12043173327415a24d2669169c1d84817c4df4b9cc22a0066da` |
| efs-fuse | `11c919a77844776a7c858320f232ac2d0c7dbe767c35d3ef2aa7e89d02d36b4a` |
| efs-mgmt | `d89d73fb37551120527a70d0e31561ebe24ea1a1c015312241b4348a05c87985` |
| identity_probe | `9a52fccd51bcecf17ed3a428f298d1cd9e4bbfe22af51465349e7e725195056f` |

## Reproduction

Run from the private checkout containing the test commits. The remote prerequisites are AMD SSH access, the approved `sudo -n su` path, Linux FUSE and libfuse build headers, GCC/make, libibverbs development libraries, libacl, XFS evidence storage, and free loopback ports. Choose a fresh stamp and an unused three-port block if these example values are occupied. The launcher starts the daemons, records manifests, runs both inventories and performs scoped cleanup even when the suite returns a failure.

```bash
set -o pipefail
rev=e5fb18ffe698a3d38e0761b0e42dca4b24dac0d8
stamp=20261204-root-posix-repro
port=24210
scratch=/tmp/efs-root-posix-$stamp
evidence=/data1/efs/evidence/amd-root-posix-$stamp

git archive --format=tar.gz "$rev" |
  ssh -o BatchMode=yes -o ConnectTimeout=8 amd_efs \
    "sudo -n su -s /bin/bash root -c 'set -e; umask 022;
        mkdir -m 755 $scratch $evidence; mkdir $scratch/src;
        cd $scratch/src; tar -xzf -;
        bash scripts/evidence/amd-root-posix/run.sh $rev $scratch $evidence $port'"
```

The recorded run used the same transfer command with `rev=286a8fc285becc1a9d73fced3ecc60e73c9645e7`, `stamp=20261204-286a8fc`, and `port=24190`. Its separate recovery used this command from the private checkout after the initial run had closed.

```bash
scratch=/tmp/efs-root-posix-20261204-286a8fc
evidence=/data1/efs/evidence/amd-root-posix-20261204-286a8fc
rev=286a8fc285becc1a9d73fced3ecc60e73c9645e7
git archive --format=tar.gz e5fb18ffe698a3d38e0761b0e42dca4b24dac0d8 -- \
  scripts/evidence/amd-root-posix/run.sh tests/posix/posix_root.py \
  tests/posix/posix_identity.py |
  ssh -o BatchMode=yes -o ConnectTimeout=8 amd_efs \
    "sudo -n su -s /bin/bash root -c 'set -e;
        mkdir $scratch/recovery-source;
        tar --strip-components=2 -xzf - -C $scratch/recovery-source;
        cd $scratch/src;
        bash $scratch/recovery-source/amd-root-posix/run.sh $rev $scratch $evidence 24190 remount-only'"
```

For a same-kernel control, run the following in a root shell on AMD from the exported source used above, with `scratch` and `evidence` set to the same absolute paths. The control uses a private mount namespace and a new XFS-backed fixture directory.

```bash
mkdir "$evidence/xfs-control" "$evidence/xfs-control/fixtures" "$scratch/xfs"
unshare --mount --propagation private bash -s -- "$scratch" "$evidence" <<'XFS'
set -e
scratch=$1
evidence=$2
mount --bind "$evidence/xfs-control/fixtures" "$scratch/xfs"
trap 'umount "$scratch/xfs"' EXIT
mount -o remount,bind,nosuid,nodev "$scratch/xfs"
python3 tests/posix/posix_root.py "$scratch/xfs" "$scratch/identity_probe" \
    --tag xfs --evidence "$evidence/xfs-control" --xfs-control
XFS
```

Read `efs/results.json`, `efs/cases/`, `efs/owned.tsv` and `efs/closure.txt`. Verify the exact PID/start-time pairs in `owned.tsv`, the owned binary paths, the three mount paths and the private listening ports. On the recorded run, the independent scan found no owned processes, mounts or listeners. All three FUSE clients drained and exited cleanly across the two campaign phases. No systemd units were launched.

## Retained evidence

- `/data1/efs/evidence/amd-root-posix-20261204-286a8fc/efs/` contains the original run, failure trace, build and source manifests, three retained node stores and closure receipt.
- `/data1/efs/evidence/amd-root-posix-20261204-286a8fc/efs-remount-recovery/` contains the completed combined result, pending case trace, binary re-verification and its independent closure receipt.
- `/data1/efs/evidence/amd-root-posix-20261204-c79a587b/control/` contains the XFS result and negative oracle receipt. The two initial provisioning failures are under `amd-root-posix-20261204-c79a587b/efs/` and `amd-root-posix-20261204-45b57a7/efs/` in the same evidence directory.
- `/tmp/efs-root-posix-20261204-286a8fc/` holds the pinned AMD source, built binaries and recovery test source. Raw evidence and retained stores are kept for the open investigation.

## Exact inventory

### Existing

| Case | AMD EFS |
|---|---|
| `sticky_foreign_unlink_denied` | PASS |
| `sticky_foreign_rename_denied` | PASS |
| `sticky_directory_owner_can_remove_foreign` | PASS |
| `nonsticky_parent_allows_foreign_unlink` | PASS |
| `foreign_chmod_denied` | PASS |
| `sticky_foreign_rename_replacement_denied` | PASS |
| `sticky_foreign_rmdir_denied` | PASS |
| `sticky_root_can_remove_foreign` | PASS |
| `foreign_fchmod_denied` | PASS |
| `setid_cleared_on_owner_truncate` | PASS |
| `setid_cleared_on_foreign_truncate` | PASS |
| `setid_cleared_on_foreign_ftruncate` | PASS |
| `failed_foreign_truncate_preserves_setid` | PASS |
| `setgid_cleared_on_owner_write` | PASS |
| `setid_cleared_on_foreign_authorized_write` | PASS |
| `nonexecutable_sgid_preserved_on_owner_write` | PASS |
| `zero_write_preserves_setid` | PASS |
| `privileged_root_write_preserves_setid` | PASS |
| `failed_write_preserves_setid` | PASS |
| `primary_group_permission_matrix` | PASS |
| `supplementary_group_permission_matrix` | PASS |
| `setgid_foreign_group_inheritance` | PASS |
| `native_exec_without_x_denied` | PASS |
| `native_exec_x_only_and_owner_precedence` | PASS |
| `nosuid_prevents_setuid_setgid_transition` | PASS |
| `setuid_cleared_on_owner_write` | PASS |
| `setid_cleared_on_chown` | PASS |
| `acl_named_user_access_and_mask` | SKIP |
| `default_acl_inheritance` | SKIP |

### Additional

| Case | AMD EFS |
|---|---|
| `chown_path_unchanged_ids` | PASS |
| `chown_at_and_symlink` | PASS |
| `fchown_renamed_and_unlinked` | PASS |
| `owner_chgrp_and_chown_denials` | PASS |
| `chown_hardlink_ctime_and_setid` | PASS |
| `root_dac_mode_zero` | PASS |
| `root_sticky_rename_foreign` | PASS |
| `root_exec_requires_execute_bit` | PASS |
| `root_explicit_timestamps` | PASS |
| `timestamp_now_and_omit_permissions` | FAIL |
| `symlink_nofollow_timestamps` | PASS |
| `authorized_fd_survives_chown_and_chmod` | PASS |
| `persistence_prepare` | PASS |
| `independent_client_metadata` | PASS |
| `remounted_client_metadata` | PASS |
| `acl_named_group_and_chmod_mask` | SKIP |
| `acl_default_named_group` | SKIP |
