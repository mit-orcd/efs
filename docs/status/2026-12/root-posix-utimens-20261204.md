# Privileged POSIX run: utimensat() authorization fixed, retested on windows (Dec 4, 2026)

**Result: 42 PASS, 0 FAIL, 4 SKIP of 46 cases with the fix on the windows host (WSL2), as root. The unfixed tree on the same host: 41 PASS, 1 FAIL, 4 SKIP, the failure being `timestamp_now_and_omit_permissions`, as on AMD.**

## The defect, in POSIX terms

A process with UID 65533, no supplementary group and no capability calls `utimensat()` with explicit times on a mode-0666 file owned by UID 65534. Linux requires the caller to own the file or hold `CAP_FOWNER` and answers `EPERM`; XFS on the AMD kernel did. EFS returned 0 and stored the times. The same held for one time set to `UTIME_NOW` and the other `UTIME_OMIT`. For both times `UTIME_NOW` (or `times == NULL`, as `touch` sends) Linux allows the owner or a caller with write permission, else `EACCES`; EFS allowed anyone. The mount runs without `default_permissions`, so the kernel checks nothing and the FUSE client must; its setattr path checked mode and owner changes but not times.

## The fix

`check_utimens_perm` in `src/client/efs_fuse/lookup.c`, called by `efs_fuse_setattr_ino` before the times are sent:

| Request (non-root caller) | Owner | Non-owner |
| --- | --- | --- |
| explicit time, or one time with the other `UTIME_OMIT` | allowed | `EPERM` |
| both `UTIME_NOW` | allowed | allowed with write permission, else `EACCES` |
| both `UTIME_NOW` on the export root | allowed | allowed (no write check there, as `check_dir_wx`) |
| the times that come with a truncate (`SIZE`) | authorized by the truncate | authorized by the truncate |

Root (UID 0) passes, as in chmod and chown. Cost: one permission read per time change by a non-root caller; root unchanged.

## Evidence

- Unit: `tests/test_k167_setattr_estale.py` (in `make test`) compiles the real `efs_fuse_setattr_ino` with the check: 14 new assertions, 11 mutants killed (6 new). Against devel `c79a587b9`'s source it fails (Mac, clang).
- Full privileged suite on windows (WSL2, kernel 6.18.58.1, 8 CPUs, gcc 14.4.1, Python 3.12; three loopback members, TCP, two clients and a remount), runner `scripts/evidence/amd-root-posix/run.sh` with only its evidence-path guard pointed at the windows directory (diff kept as `run-win.diff`):

| Tree | PASS | FAIL | SKIP | Evidence (`windows:/home/mike/efs-artifacts/`) | SHA256SUMS sha256 |
| --- | ---: | ---: | ---: | --- | --- |
| fix `eac22f599` | 42 | 0 | 4 | `root-posix-win-eac22f599-20261204` | `e9737d91438cc52778ee4b18c7e6ad62f4185fe9fb4bda640be884ba55a117ff` |
| fix + export root `1422cd0a7` | 42 | 0 | 4 | `root-posix-win-1422cd0a7-20261204` | `32ca3f3356bdd6eaff638a31603881888b6a06b1bc5f07f33081572feeb09913` |
| unfixed `1a4dbcca2` (devel source) | 41 | 1 | 4 | `root-posix-win-1a4dbcca2-20261204` | `0a688037e4ef4c61d89e908811d510f061e35c550eb63d225e9b9c87167e708c` |

The four skips are the ACL cases: `acl_set_file` returns `EOPNOTSUPP` (95) on EFS, as on AMD. Every run ended with `cleanup_failed=0`.

- Non-root mount (UID 1000, fixed binaries, export root UID 0 mode 0755): `utime(root, NULL)` 0; explicit times on the root `EPERM`; explicit times on an own file 0; create in the root 0.

## Changed behaviour to know

Explicit times on a file the caller does not own now fail with `EPERM` (Linux behaviour). On a non-root mount this includes the export root, which belongs to root: `rsync -t` into the mount's top directory would report that it cannot set the times of `.`. No script in this repository does that.

## Not covered

ACLs (unsupported). No run on AMD or a gate host with the fix. The case sets explicit times through Python's `os.utime(ns=...)` and `utimensat`; `futimens` takes the same SETATTR path (unit case only).
