# EFS FUSE reply errno at 7c4f50cab

Source pin `7c4f50cab06a43e30888eedeaf47200aed014581`.
The callbacks are registered in `src/client/efs_fuse/main.c:466–505`.
A session can disable `write_buf` at `main.c:1411`. Paths without a
directory are relative to `src/client/efs_fuse/`. The callbacks send
positive errno values. The conversion functions return negative values
for errors. In the helper rows, OK denotes EFS_OK and other named results
have the EFS_ERR_ prefix.

Kernel path walking, kernel-generated errors and libc fallback can alter
what a program sees. The rows cover the identified daemon reply paths.
Shared mappers describe how producer results are converted. End-to-end
reachability through all shared producers remains unverified. RELEASE
carries a daemon status. The close status comes from FLUSH.

The POSIX column uses named entries in the Issue 8 ERRORS sections,
including optional entries. For a callback with several representative
calls, a parenthetical names the applicable calls when the lists differ.
LOOKUP uses stat as its representative path operation. SETATTR covers
mode, owner, size and time changes, plus attribute retrieval for the
reply. SETLK covers F_SETLK and F_SETLKW. FUSE fallocate is compared with
posix_fallocate. “No” for flock and xattr means Issue 8 defines no such
call. A dash means no POSIX comparison applies. The write buffer's
external copy result has no closed set in the pinned source. The comparison
uses the exact POSIX spelling. posix_fallocate lists ENOTSUP. The FUSE branch sends EOPNOTSUPP.

Path and namespace — [stat](https://pubs.opengroup.org/onlinepubs/9799919799/functions/stat.html), [access](https://pubs.opengroup.org/onlinepubs/9799919799/functions/access.html), [open](https://pubs.opengroup.org/onlinepubs/9799919799/functions/open.html), [mknod](https://pubs.opengroup.org/onlinepubs/9799919799/functions/mknod.html), [mkdir](https://pubs.opengroup.org/onlinepubs/9799919799/functions/mkdir.html), [unlink](https://pubs.opengroup.org/onlinepubs/9799919799/functions/unlink.html), [rmdir](https://pubs.opengroup.org/onlinepubs/9799919799/functions/rmdir.html), [symlink](https://pubs.opengroup.org/onlinepubs/9799919799/functions/symlink.html), [rename](https://pubs.opengroup.org/onlinepubs/9799919799/functions/rename.html), [link](https://pubs.opengroup.org/onlinepubs/9799919799/functions/link.html), [readlink](https://pubs.opengroup.org/onlinepubs/9799919799/functions/readlink.html).

Attributes and allocation — [chmod](https://pubs.opengroup.org/onlinepubs/9799919799/functions/chmod.html), [chown](https://pubs.opengroup.org/onlinepubs/9799919799/functions/chown.html), [truncate](https://pubs.opengroup.org/onlinepubs/9799919799/functions/truncate.html), [ftruncate](https://pubs.opengroup.org/onlinepubs/9799919799/functions/ftruncate.html), [futimens](https://pubs.opengroup.org/onlinepubs/9799919799/functions/futimens.html), [posix_fallocate](https://pubs.opengroup.org/onlinepubs/9799919799/functions/posix_fallocate.html), [statvfs](https://pubs.opengroup.org/onlinepubs/9799919799/functions/statvfs.html).

I/O, directories and locks — [read](https://pubs.opengroup.org/onlinepubs/9799919799/functions/read.html), [write](https://pubs.opengroup.org/onlinepubs/9799919799/functions/write.html), [close](https://pubs.opengroup.org/onlinepubs/9799919799/functions/close.html), [fsync](https://pubs.opengroup.org/onlinepubs/9799919799/functions/fsync.html), [fdatasync](https://pubs.opengroup.org/onlinepubs/9799919799/functions/fdatasync.html), [lseek](https://pubs.opengroup.org/onlinepubs/9799919799/functions/lseek.html), [opendir](https://pubs.opengroup.org/onlinepubs/9799919799/functions/opendir.html), [readdir](https://pubs.opengroup.org/onlinepubs/9799919799/functions/readdir.html), [closedir](https://pubs.opengroup.org/onlinepubs/9799919799/functions/closedir.html), [fcntl](https://pubs.opengroup.org/onlinepubs/9799919799/functions/fcntl.html).

Function coverage follows the [Issue 8 function index](https://pubs.opengroup.org/onlinepubs/9799919799/functions/contents.html).

| Handler or mapper | Reply or return | Condition or internal result | Source | POSIX lists it |
| --- | --- | --- | --- | --- |
| `init` | `—` | session setup has no errno reply | `plock_init.c:823` | — |
| `destroy` | `—` | session teardown has no errno reply | `main.c:86` | — |
| `lookup` | `EACCES` | access refused | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | Yes |
| `lookup` | `EBUSY` | authority busy or not primary | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | No |
| `lookup` | `ENOENT` | entry or inode absent | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | Yes |
| `lookup` | `EIO` | unclassified metadata failure | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | Yes |
| `lookup` | `EINVAL` | invalid virtual query | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | Yes |
| `lookup` | `ENOMEM` | virtual query allocation or cache capacity exhausted | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | No |
| `lookup` | `EOVERFLOW` | virtual output or credentials exceed bounds | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | Yes |
| `lookup` | `ENAMETOOLONG` | virtual output contains an oversized name | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | Yes |
| `lookup` | `EILSEQ` | virtual output contains an unrepresentable name | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | No |
| `lookup` | `ENOTDIR` | parent is a non-directory | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | Yes |
| `lookup` | `EINTR` | metadata wait interrupted | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | No |
| `lookup` | `ESTALE` | lookup identity changed while waiting | `ll_run.c:39–47, lookup.c:264–405, delegation.c:1490–1493` | No |
| `forget / forget_multi` | `—` | fuse_reply_none | `ll_run.c:57–73` | — |
| `getattr` | `EACCES` | access refused | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | Yes |
| `getattr` | `EBUSY` | authority busy or not primary | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | No |
| `getattr` | `ENOENT` | entry or inode absent | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | Yes |
| `getattr` | `EIO` | unclassified metadata failure | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | Yes |
| `getattr` | `EINVAL` | invalid virtual query | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | Yes |
| `getattr` | `ENOMEM` | virtual query allocation or cache capacity exhausted | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | No |
| `getattr` | `EOVERFLOW` | virtual output or credentials exceed bounds | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | Yes |
| `getattr` | `ENAMETOOLONG` | virtual output contains an oversized name | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | Yes |
| `getattr` | `EILSEQ` | virtual output contains an unrepresentable name | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | No |
| `getattr` | `EINTR` | metadata wait interrupted | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | No |
| `getattr` | `ESTALE` | resumed barrier no longer matches inode | `ll_run.c:84–92, getattr.c:20–150, delegation.c:1490–1493` | No |
| `setattr` | `EACCES` | write permission denied or virtual file | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (chmod, chown, truncate, futimens, stat) |
| `setattr` | `EAGAIN` | truncate deadline already reached | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | No |
| `setattr` | `EBUSY` | size change or metadata barrier busy | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | No |
| `setattr` | `EINVAL` | negative size or truncate refused as invalid | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes |
| `setattr` | `EIO` | flush, barrier or size update failed | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (chown, truncate, ftruncate, stat) |
| `setattr` | `EISDIR` | directory size refused | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (truncate) |
| `setattr` | `ENOENT` | handled inode absent | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (chmod, chown, truncate, futimens, stat) |
| `setattr` | `ENOSPC` | flush or truncate quota exhausted | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | No |
| `setattr` | `ESTALE` | path inode disappeared during truncate | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | No |
| `setattr` | `EPERM` | mode, ownership or explicit timestamps refused | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (chmod, chown, futimens) |
| `setattr` | `EINTR` | metadata mutation or attribute wait interrupted | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (chmod, chown, truncate, ftruncate) |
| `setattr` | `ENOMEM` | reply attribute query allocation failed | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | No |
| `setattr` | `EOVERFLOW` | reply attribute output or metadata exceeds bound | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (stat) |
| `setattr` | `ENAMETOOLONG` | reply attribute query name exceeds bound | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | Yes (chmod, chown, truncate, futimens, stat) |
| `setattr` | `EILSEQ` | reply attribute query name is unrepresentable | `main.c:257, ll_run.c:110–115, lookup.c:440–588, namespace.c:550–904` | No |
| `readlink` | `EINVAL` | invalid inode or target is not a symlink | `ll_run.c:138–143, namespace.c:685–698, src/client/inode_rpc.c:2362–2379` | Yes |
| `readlink` | `ENOENT` | symlink inode absent | `ll_run.c:138–143, namespace.c:685–698, src/client/inode_rpc.c:2362–2379` | Yes |
| `readlink` | `EIO` | read authority, transport or malformed target | `ll_run.c:138–143, namespace.c:685–698, src/client/inode_rpc.c:2362–2379` | Yes |
| `readlink` | `EBUSY` | read authority or transport busy | `ll_run.c:138–143, namespace.c:685–698, src/client/inode_rpc.c:2362–2379` | No |
| `readlink` | `EOVERFLOW` | metadata target exceeds supplied capacity | `ll_run.c:138–143, namespace.c:685–698, src/client/inode_rpc.c:2362–2379, src/meta/meta_apply/create.c:547` | No |
| `mknod` | `EACCES` | parent write or search denied | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mknod` | `EBUSY` | stopping or parent authority busy | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | No |
| `mknod` | `EEXIST` | name already taken | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mknod` | `ENAMETOOLONG` | name exceeds limit | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mknod` | `ENOENT` | parent or name absent | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mknod` | `ENOMEM` | allocation refused | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | No |
| `mknod` | `ENOSPC` | create quota or space exhausted | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mknod` | `ENOTDIR` | parent is a non-directory | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mknod` | `EOVERFLOW` | ancestor guards exceed transaction capacity | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | No |
| `mknod` | `EIO` | unclassified metadata/create failure | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mknod` | `EPERM` | requested node is not a regular file | `main.c:422, ll_run.c:736–748, namespace.c:38–58,108–291, lookup.c:238–261` | Yes |
| `mkdir` | `EACCES` | parent write or search denied | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | Yes |
| `mkdir` | `EBUSY` | stopping or parent authority busy | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | No |
| `mkdir` | `EEXIST` | name already taken | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | Yes |
| `mkdir` | `ENAMETOOLONG` | name exceeds limit | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | Yes |
| `mkdir` | `ENOENT` | parent or name absent | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | Yes |
| `mkdir` | `ENOMEM` | allocation refused | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | No |
| `mkdir` | `ENOSPC` | create quota or space exhausted | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | Yes |
| `mkdir` | `ENOTDIR` | parent is a non-directory | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | Yes |
| `mkdir` | `EOVERFLOW` | ancestor guards exceed transaction capacity | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | No |
| `mkdir` | `EIO` | unclassified metadata/create failure | `main.c:268, ll_run.c:160–177, namespace.c:38–51,293–320` | No |
| `unlink` | `EACCES` | directory access refused | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | Yes |
| `unlink` | `EBUSY` | stopping or removal authority busy | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | Yes |
| `unlink` | `EINVAL` | invalid removal | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | Yes |
| `unlink` | `ENOENT` | entry or parent absent | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | Yes |
| `unlink` | `ENOMEM` | allocation refused | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | No |
| `unlink` | `ENOTDIR` | reported type mismatch | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | Yes |
| `unlink` | `EOVERFLOW` | removal metadata exceeds capacity | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | No |
| `unlink` | `EPERM` | sticky-directory rule refused removal | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | Yes |
| `unlink` | `EIO` | unclassified removal or metadata failure | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | No |
| `unlink` | `EISDIR` | target is a directory | `main.c:278, ll_run.c:186–188, namespace.c:12–35,324–337, support.c:1061–1085` | No |
| `rmdir` | `EACCES` | directory access refused | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | Yes |
| `rmdir` | `EBUSY` | stopping or removal authority busy | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | Yes |
| `rmdir` | `EINVAL` | invalid removal | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | Yes |
| `rmdir` | `ENOENT` | entry or parent absent | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | Yes |
| `rmdir` | `ENOMEM` | allocation refused | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | No |
| `rmdir` | `ENOTDIR` | reported type mismatch | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | Yes |
| `rmdir` | `EOVERFLOW` | removal metadata exceeds capacity | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | No |
| `rmdir` | `EPERM` | sticky-directory rule refused removal | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | Yes |
| `rmdir` | `EIO` | unclassified removal or metadata failure | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | Yes |
| `rmdir` | `ENOTEMPTY` | directory remains nonempty after retries | `main.c:288, ll_run.c:203–207, namespace.c:12–35,340–362, support.c:1061–1085` | No |
| `symlink` | `EACCES` | parent write or search denied | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | Yes |
| `symlink` | `EBUSY` | stopping, authority busy or fault marker consumed | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | No |
| `symlink` | `EEXIST` | name already taken | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | Yes |
| `symlink` | `ENAMETOOLONG` | name exceeds limit | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | Yes |
| `symlink` | `ENOENT` | target is empty or parent absent | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | Yes |
| `symlink` | `ENOMEM` | allocation refused | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | No |
| `symlink` | `ENOSPC` | create quota or space exhausted | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | Yes |
| `symlink` | `ENOTDIR` | parent is a non-directory | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | Yes |
| `symlink` | `EOVERFLOW` | ancestor guards exceed transaction capacity | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | No |
| `symlink` | `EIO` | unclassified metadata/create failure | `main.c:299, ll_run.c:219–227, namespace.c:38–51,648–682, lookup.c:238–261` | Yes |
| `rename` | `EACCES` | directory access refused | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `EBUSY` | stopping or removal authority busy | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `EINVAL` | invalid removal | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `ENOENT` | entry or parent absent | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `ENOMEM` | allocation refused | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | No |
| `rename` | `ENOTDIR` | reported type mismatch | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `EOVERFLOW` | removal metadata exceeds capacity | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | No |
| `rename` | `EPERM` | sticky-directory rule refused removal | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `EIO` | unclassified removal or metadata failure | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `EOPNOTSUPP` | nonzero rename flags | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | No |
| `rename` | `EISDIR` | directory victim for a non-directory replacement | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `ENOTEMPTY` | destination directory is nonempty | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | No |
| `rename` | `ENAMETOOLONG` | name exceeds limit | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `rename` | `EEXIST` | destination conflict | `main.c:316, ll_run.c:238–241, release.c:123–159, src/client/ops.c:2156–2266` | Yes |
| `link` | `EACCES` | parent write or search denied | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `link` | `EBUSY` | stopping or parent authority busy | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | No |
| `link` | `EEXIST` | name already taken | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `link` | `ENAMETOOLONG` | name exceeds limit | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `link` | `ENOENT` | parent or name absent | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `link` | `ENOMEM` | allocation refused | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | No |
| `link` | `ENOSPC` | create quota or space exhausted | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `link` | `ENOTDIR` | parent is a non-directory | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `link` | `EOVERFLOW` | ancestor guards exceed transaction capacity | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | No |
| `link` | `EIO` | unclassified metadata/create failure | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | No |
| `link` | `EPERM` | source inode is a directory | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `link` | `EINVAL` | invalid hard-link request | `main.c:327, ll_run.c:251–258, namespace.c:701–720, lookup.c:238–261` | Yes |
| `open` | `EACCES` | write permission denied or virtual file | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `EAGAIN` | truncate deadline already reached | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `EBUSY` | size change or metadata barrier busy | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | No |
| `open` | `EINVAL` | negative size or truncate refused as invalid | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `EIO` | flush, barrier or size update failed | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | No |
| `open` | `EISDIR` | directory size refused | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `ENOENT` | virtual file disabled or virtual query missing | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `ENOSPC` | flush or truncate quota exhausted | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `ESTALE` | path inode disappeared during truncate | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | No |
| `open` | `EINTR` | parked open interrupted | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `ENOMEM` | open handle or virtual snapshot allocation failed | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | No |
| `open` | `EOVERFLOW` | virtual output or query credentials exceed bounds | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `ENAMETOOLONG` | virtual result contains an oversized name | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `open` | `EILSEQ` | virtual result name cannot be encoded | `main.c:342, ll_run.c:268–284, open.c:1668–1765, delegation.c:1674–1689` | Yes |
| `read` | `EBUSY` | virtual query admission refused | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | No |
| `read` | `ENOMEM` | virtual query allocation or cache capacity exhausted | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | Yes |
| `read` | `ENAMETOOLONG` | virtual output contains an oversized name | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | No |
| `read` | `EILSEQ` | virtual output contains an unrepresentable name | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | No |
| `read` | `EBADF` | virtual file has no snapshot handle | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | Yes |
| `read` | `EACCES` | query authentication or access refused | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | No |
| `read` | `EINVAL` | invalid virtual query, negative virtual offset or misaligned direct I/O | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | Yes |
| `read` | `EIO` | fenced, read deadline, delegation or storage failure | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | Yes |
| `read` | `EISDIR` | virtual directory read as file | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | Yes |
| `read` | `ENOENT` | virtual result or backing inode absent | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173` | No |
| `read` | `EOVERFLOW` | read plan, virtual output or query credentials exceed bounds | `ll_run.c:312–398, open.c:1786–1838, find_res.c:52–125,157–173, src/client/read.c:3102–3118` | Yes |
| `write` | `EACCES` | virtual file is read-only or privilege change denied | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | Yes |
| `write` | `EAGAIN` | non-blocking write admission or append refused temporarily | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | Yes |
| `write` | `EFBIG` | write range or append reservation too large | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | Yes |
| `write` | `EINTR` | negative result while request wait cancelled | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | Yes |
| `write` | `EINVAL` | invalid extent, direct-I/O alignment or mutation argument | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | Yes |
| `write` | `EIO` | stopping, fenced, stalled blocking write or unclassified failure | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | Yes |
| `write` | `EISDIR` | write targets a virtual directory | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | No |
| `write` | `ENOENT` | virtual query missing or backing inode absent | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | No |
| `write` | `ENOMEM` | buffer, patch or handle allocation failed | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | No |
| `write` | `ENOSPC` | quota, storage or admission space exhausted | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | Yes |
| `write` | `EOVERFLOW` | shared write extent exceeds range representation | `main.c:357, ll_run.c:409–414, write.c:18–315,414–472,640–779` | No |
| `write_buf` | `EACCES` | virtual file is read-only or privilege change denied | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | Yes |
| `write_buf` | `EAGAIN` | non-blocking write admission or append refused temporarily | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | Yes |
| `write_buf` | `EFBIG` | write range or append reservation too large | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | Yes |
| `write_buf` | `EINTR` | negative result while request wait cancelled | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | Yes |
| `write_buf` | `EINVAL` | invalid extent, direct-I/O alignment or mutation argument | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | Yes |
| `write_buf` | `EIO` | stopping, fenced, stalled blocking write or unclassified failure | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | Yes |
| `write_buf` | `EISDIR` | write targets a virtual directory | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | No |
| `write_buf` | `ENOENT` | virtual query missing or backing inode absent | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | No |
| `write_buf` | `ENOMEM` | buffer, patch or handle allocation failed | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | No |
| `write_buf` | `ENOSPC` | quota, storage or admission space exhausted | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | Yes |
| `write_buf` | `EOVERFLOW` | shared write extent exceeds range representation | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068` | No |
| `write_buf` | `passthrough` | negative libfuse append-copy result, subject to write normalization | `main.c:371, ll_run.c:423–428, write.c:18–315,807–969,1024–1068, write.c:830–836,562–566,640–646` | — |
| `flush` | `EIO` | publication, writeback or POSIX lock release failed | `main.c:386, ll_run.c:436–441, write.c:1141–1181, plock_init.c:690–703` | Yes |
| `flush` | `ENOSPC` | quota refusal on a writing descriptor | `main.c:386, ll_run.c:436–441, write.c:1141–1181, plock_init.c:690–703` | No |
| `release` | `EIO` | delegation detach or flock cleanup failed | `ll_run.c:451–455, release.c:12–55, delegation.c:957–1011, open.c:355–373` | — |
| `release` | `EBUSY` | flock release or delegation cleanup still busy | `ll_run.c:451–455, release.c:12–55, delegation.c:957–1011, open.c:355–373` | — |
| `release` | `ENOSPC` | detach flush returned quota refusal | `ll_run.c:451–455, release.c:12–55, delegation.c:957–1011, open.c:355–373` | — |
| `release` | `passthrough` | detach status takes precedence over flock release status through efs_rc_to_errno | `ll_run.c:451–455, release.c:12–55, delegation.c:957–1011, open.c:355–373, release.c:55` | — |
| `fsync` | `EIO` | stopping, flush or durability proof failed | `main.c:399, ll_run.c:464–466, write.c:640–646,1075–1138` | Yes |
| `fsync` | `EINTR` | negative result while request wait cancelled | `main.c:399, ll_run.c:464–466, write.c:640–646,1075–1138` | Yes |
| `fsync` | `ENOSPC` | quota refusal during flush or durability proof | `main.c:399, ll_run.c:464–466, write.c:640–646,1075–1138` | Yes (fdatasync) |
| `fallocate` | `EACCES` | virtual non-directory or metadata access denied | `main.c:411, ll_run.c:493–546` | No |
| `fallocate` | `EBUSY` | append flush, authority or metadata barrier busy | `main.c:411, ll_run.c:493–546` | No |
| `fallocate` | `EINVAL` | negative offset, nonpositive length or range overflow | `main.c:411, ll_run.c:493–546` | Yes |
| `fallocate` | `EIO` | flush, barrier or size update failed | `main.c:411, ll_run.c:493–546` | Yes |
| `fallocate` | `EISDIR` | directory size refused | `main.c:411, ll_run.c:493–546` | No |
| `fallocate` | `ENOENT` | inode absent during append flush or attribute read | `main.c:411, ll_run.c:493–546` | No |
| `fallocate` | `ENOSPC` | append flush or extension quota exhausted | `main.c:411, ll_run.c:493–546` | Yes |
| `fallocate` | `EFBIG` | end offset exceeds INT64_MAX | `main.c:411, ll_run.c:493–546` | Yes |
| `fallocate` | `EOPNOTSUPP` | unsupported mode or KEEP_SIZE past EOF | `main.c:411, ll_run.c:493–546` | No |
| `opendir` | `EACCES` | access refused | `ll_run.c:555–594, src/client/ops.c:1506–1524` | Yes |
| `opendir` | `EBUSY` | authority busy or not primary | `ll_run.c:555–594, src/client/ops.c:1506–1524` | No |
| `opendir` | `ENOENT` | entry or inode absent | `ll_run.c:555–594, src/client/ops.c:1506–1524` | Yes |
| `opendir` | `EIO` | unclassified metadata failure | `ll_run.c:555–594, src/client/ops.c:1506–1524` | No |
| `opendir` | `ENOTDIR` | inode is a non-directory | `ll_run.c:555–594, src/client/ops.c:1506–1524` | Yes |
| `opendir` | `ENOMEM` | directory handle allocation failed | `ll_run.c:555–594, src/client/ops.c:1506–1524` | No |
| `readdir` | `EACCES` | access refused | `ll_run.c:634–650, getattr.c:180–222,304–356` | No |
| `readdir` | `EBUSY` | authority busy or not primary | `ll_run.c:634–650, getattr.c:180–222,304–356` | No |
| `readdir` | `ENOENT` | entry or inode absent | `ll_run.c:634–650, getattr.c:180–222,304–356` | Yes |
| `readdir` | `EIO` | unclassified metadata failure | `ll_run.c:634–650, getattr.c:180–222,304–356` | No |
| `readdir` | `ENOTDIR` | inode is a non-directory | `ll_run.c:634–650, getattr.c:180–222,304–356` | No |
| `readdir` | `ENOMEM` | entries or reply buffer allocation failed | `ll_run.c:634–650, getattr.c:180–222,304–356` | Yes |
| `readdir` | `EINVAL` | virtual parent inode invalid | `ll_run.c:634–650, getattr.c:180–222,304–356` | No |
| `releasedir` | `—` | success reply only | `ll_run.c:685–691` | — |
| `statfs` | `—` | statistics helper returns zero | `ll_run.c:701–706, namespace.c:466–513` | — |
| `access` | `EACCES` | access refused | `ll_run.c:715–718, getattr.c:363–388, support.c:886–892` | Yes |
| `access` | `EBUSY` | authority busy or not primary | `ll_run.c:715–718, getattr.c:363–388, support.c:886–892` | No |
| `access` | `ENOENT` | entry or inode absent | `ll_run.c:715–718, getattr.c:363–388, support.c:886–892` | Yes |
| `access` | `EIO` | unclassified metadata failure | `ll_run.c:715–718, getattr.c:363–388, support.c:886–892` | No |
| `access` | `EINVAL` | invalid virtual parent inode | `ll_run.c:715–718, getattr.c:363–388, support.c:886–892` | Yes |
| `create` | `EACCES` | parent write or search denied | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `EBUSY` | stopping or parent authority busy | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | No |
| `create` | `EEXIST` | name already taken | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `ENAMETOOLONG` | name exceeds limit | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `ENOENT` | parent or name absent | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `ENOMEM` | allocation refused | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | No |
| `create` | `ENOSPC` | create quota or space exhausted | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `ENOTDIR` | parent is a non-directory | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `EOVERFLOW` | ancestor guards exceed transaction capacity | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `EIO` | unclassified metadata/create failure | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | No |
| `create` | `EINTR` | parked create interrupted | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `ESTALE` | existing file or lease identity changed | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | No |
| `create` | `EISDIR` | existing target is a directory on truncate | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `EINVAL` | existing-file open/truncate refused as invalid | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `create` | `EAGAIN` | existing-file truncate append lock unavailable | `main.c:433, ll_run.c:759–793, namespace.c:38–58,108–291, delegation.c:1674–1689` | Yes |
| `getlk` | `ENOENT` | lock inode absent | `ll_run.c:807–812, plock_init.c:243–251, src/client/inode_rpc.c:262–290` | No |
| `getlk` | `EINVAL` | lock request invalid | `ll_run.c:807–812, plock_init.c:243–251, src/client/inode_rpc.c:262–290` | Yes |
| `getlk` | `EBUSY` | lock authority or transport busy | `ll_run.c:807–812, plock_init.c:243–251, src/client/inode_rpc.c:262–290` | No |
| `getlk` | `EIO` | unclassified lock RPC failure | `ll_run.c:807–812, plock_init.c:243–251, src/client/inode_rpc.c:262–290` | No |
| `setlk` | `EAGAIN` | non-blocking lock conflicts or admission refused | `ll_run.c:821–823, plock_init.c:286–450` | Yes |
| `setlk` | `EINTR` | blocking lock wait interrupted | `ll_run.c:821–823, plock_init.c:286–450` | Yes |
| `setlk` | `ENOMEM` | local lock row allocation failed | `ll_run.c:821–823, plock_init.c:286–450` | No |
| `setlk` | `ENOLCK` | owner mark, wait ledger or server lock capacity exhausted | `ll_run.c:821–823, plock_init.c:286–450` | Yes |
| `setlk` | `EINVAL` | lock range or request invalid | `ll_run.c:821–823, plock_init.c:286–450` | Yes |
| `setlk` | `ENOENT` | lock inode absent | `ll_run.c:821–823, plock_init.c:286–450` | No |
| `setlk` | `EBUSY` | unlock returned busy | `ll_run.c:821–823, plock_init.c:286–450` | No |
| `setlk` | `EIO` | deadline or unclassified lock RPC failure | `ll_run.c:821–823, plock_init.c:286–450` | No |
| `flock` | `EBADF` | file info absent | `ll_run.c:832–834, plock_init.c:735–768` | No |
| `flock` | `EAGAIN` | lock contention or admission refusal | `ll_run.c:832–834, plock_init.c:735–768` | No |
| `flock` | `ENOLCK` | server lock capacity exhausted | `ll_run.c:832–834, plock_init.c:735–768` | No |
| `flock` | `EINVAL` | lock request invalid | `ll_run.c:832–834, plock_init.c:735–768` | No |
| `flock` | `ENOENT` | lock inode absent | `ll_run.c:832–834, plock_init.c:735–768` | No |
| `flock` | `EIO` | unclassified lock RPC failure | `ll_run.c:832–834, plock_init.c:735–768` | No |
| `lseek` | `EINVAL` | negative offset or unsupported whence | `ll_run.c:844–851, release.c:177–267` | Yes |
| `lseek` | `ENXIO` | offset at or beyond EOF or no data ahead | `ll_run.c:844–851, release.c:177–267` | Yes |
| `lseek` | `EIO` | deadline, unstable layout or delegation failure | `ll_run.c:844–851, release.c:177–267` | No |
| `lseek` | `EBUSY` | delegation reconciliation busy | `ll_run.c:844–851, release.c:177–267` | No |
| `lseek` | `ENOENT` | delegated inode missing | `ll_run.c:844–851, release.c:177–267` | No |
| `lseek` | `ENOMEM` | delegation reconciliation allocation failed | `ll_run.c:844–851, release.c:177–267` | No |
| `setxattr` | `EINVAL` | invalid inode or attribute arguments | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `EIO` | authority, storage or protocol failure | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `EBUSY` | stopping mutation, identity admission or busy RPC | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `EOPNOTSUPP` | virtual inode or unsupported namespace | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `ERANGE` | attribute name, value or reply size exceeds bound | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `EEXIST` | create-only attribute already exists | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `ENODATA` | replace-only attribute is absent | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `ENOENT` | inode absent | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248` | No |
| `setxattr` | `EINVAL` | attribute blob capacity exhausted | `main.c:449, ll_run.c:854–900, src/meta/meta_apply/xattr.c:142–248, src/meta/meta_apply/xattr.c:61–67` | No |
| `getxattr` | `EINVAL` | invalid inode or attribute arguments | `ll_run.c:854–869,903–930, src/meta/meta_apply/xattr.c:260–299` | No |
| `getxattr` | `EIO` | authority, storage or protocol failure | `ll_run.c:854–869,903–930, src/meta/meta_apply/xattr.c:260–299` | No |
| `getxattr` | `EBUSY` | read authority or transport busy | `ll_run.c:854–869,903–930, src/meta/meta_apply/xattr.c:260–299` | No |
| `getxattr` | `EOPNOTSUPP` | virtual inode or unsupported namespace | `ll_run.c:854–869,903–930, src/meta/meta_apply/xattr.c:260–299` | No |
| `getxattr` | `ERANGE` | attribute name, value or reply size exceeds bound | `ll_run.c:854–869,903–930, src/meta/meta_apply/xattr.c:260–299` | No |
| `getxattr` | `ENODATA` | attribute absent | `ll_run.c:854–869,903–930, src/meta/meta_apply/xattr.c:260–299` | No |
| `getxattr` | `ENOENT` | inode absent | `ll_run.c:854–869,903–930, src/meta/meta_apply/xattr.c:260–299` | No |
| `listxattr` | `EINVAL` | invalid inode or internal bounds | `ll_run.c:933–957, src/meta/meta_apply/xattr.c:302–341` | No |
| `listxattr` | `EBUSY` | read authority or transport busy | `ll_run.c:933–957, src/meta/meta_apply/xattr.c:302–341` | No |
| `listxattr` | `EIO` | authority, storage or protocol failed | `ll_run.c:933–957, src/meta/meta_apply/xattr.c:302–341` | No |
| `listxattr` | `EOPNOTSUPP` | virtual inode | `ll_run.c:933–957, src/meta/meta_apply/xattr.c:302–341` | No |
| `listxattr` | `ERANGE` | reply buffer too small | `ll_run.c:933–957, src/meta/meta_apply/xattr.c:302–341` | No |
| `listxattr` | `ENOENT` | inode absent | `ll_run.c:933–957, src/meta/meta_apply/xattr.c:302–341` | No |
| `removexattr` | `EINVAL` | invalid inode or attribute arguments | `main.c:459, ll_run.c:854–869,960–977, src/meta/meta_apply/xattr.c:142–248` | No |
| `removexattr` | `EIO` | authority, storage or protocol failure | `main.c:459, ll_run.c:854–869,960–977, src/meta/meta_apply/xattr.c:142–248` | No |
| `removexattr` | `EBUSY` | stopping mutation, identity admission or busy RPC | `main.c:459, ll_run.c:854–869,960–977, src/meta/meta_apply/xattr.c:142–248` | No |
| `removexattr` | `EOPNOTSUPP` | virtual inode or unsupported namespace | `main.c:459, ll_run.c:854–869,960–977, src/meta/meta_apply/xattr.c:142–248` | No |
| `removexattr` | `ERANGE` | attribute name, value or reply size exceeds bound | `main.c:459, ll_run.c:854–869,960–977, src/meta/meta_apply/xattr.c:142–248` | No |
| `removexattr` | `ENODATA` | attribute absent | `main.c:459, ll_run.c:854–869,960–977, src/meta/meta_apply/xattr.c:142–248` | No |
| `removexattr` | `ENOENT` | inode absent | `main.c:459, ll_run.c:854–869,960–977, src/meta/meta_apply/xattr.c:142–248` | No |
| `fuse_stat_errno` | `0` | OK | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-EACCES` | ACCES | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-EBUSY` | BUSY / NOT_PRIMARY | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-ENOENT` | NOT_FOUND | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-ENOMEM` | NOMEM | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-EEXIST` | EXIST | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-ENAMETOOLONG` | NAMETOOLONG | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-ENOSPC` | QUOTA | `support.c:1202–1220` | — |
| `fuse_stat_errno` | `-EIO` | all other codes | `support.c:1202–1220` | — |
| `fuse_unlink_errno` | `0` | OK | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-ENOENT` | NOT_FOUND | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-ENOTEMPTY` | NOT_EMPTY | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-EISDIR` | ISDIR | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-ENOTDIR` | NOTDIR | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-EBUSY` | BUSY / AGAIN / NOT_PRIMARY | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-EINVAL` | INVAL | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-EOVERFLOW` | OVERFLOW | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-EACCES` | ACCES | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-ENOMEM` | NOMEM | `namespace.c:12–35` | — |
| `fuse_unlink_errno` | `-EIO` | all other codes | `namespace.c:12–35` | — |
| `fuse_create_errno` | `-ENOSPC` | QUOTA | `namespace.c:38–51` | — |
| `fuse_create_errno` | `-EEXIST` | EXIST | `namespace.c:38–51` | — |
| `fuse_create_errno` | `-EOVERFLOW` | OVERFLOW | `namespace.c:38–51` | — |
| `fuse_create_errno` | `-EIO` | OK without a valid creation result | `namespace.c:38–51` | — |
| `fuse_create_errno` | `fuse_stat_errno` | all other codes | `namespace.c:38–51` | — |
| `fuse_create_wait_errno` | `-EIO` | BUSY | `namespace.c:56–58` | — |
| `fuse_create_wait_errno` | `fuse_create_errno` | all other codes | `namespace.c:56–58` | — |
| `efs_rc_to_errno` | `0` | `EFS_OK` (0) | `namespace.c:519, include/efs/common.h:112` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_IO` (-1) | `namespace.c:546, include/efs/common.h:113` | — |
| `efs_rc_to_errno` | `-ENOMEM` | `EFS_ERR_NOMEM` (-2) | `namespace.c:522, include/efs/common.h:114` | — |
| `efs_rc_to_errno` | `-ENOENT` | `EFS_ERR_NOT_FOUND` (-3) | `namespace.c:520, include/efs/common.h:115` | — |
| `efs_rc_to_errno` | `-EEXIST` | `EFS_ERR_EXIST` (-4) | `namespace.c:521, include/efs/common.h:116` | — |
| `efs_rc_to_errno` | `-EINVAL` | `EFS_ERR_INVAL` (-5) | `namespace.c:523, include/efs/common.h:117` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_NET` (-6) | `namespace.c:545, include/efs/common.h:118` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_PROTO` (-7) | `namespace.c:546, include/efs/common.h:119` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_NO_QUORUM` (-8) | `namespace.c:544, include/efs/common.h:120` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_DECODE` (-9) | `namespace.c:546, include/efs/common.h:121` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_CHECKSUM` (-10) | `namespace.c:546, include/efs/common.h:122` | — |
| `efs_rc_to_errno` | `-ENOSPC` | `EFS_ERR_QUOTA` (-11) | `namespace.c:524, include/efs/common.h:123` | — |
| `efs_rc_to_errno` | `-ENOTEMPTY` | `EFS_ERR_NOT_EMPTY` (-12) | `namespace.c:525, include/efs/common.h:124` | — |
| `efs_rc_to_errno` | `-EBUSY` | `EFS_ERR_BUSY` (-13) | `namespace.c:538, include/efs/common.h:125` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_STALE` (-14) | `namespace.c:546, include/efs/common.h:126` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_NOT_PRIMARY` (-15) | `namespace.c:546, include/efs/common.h:129` | — |
| `efs_rc_to_errno` | `-EACCES` | `EFS_ERR_ACCES` (-16) | `namespace.c:528, include/efs/common.h:130` | — |
| `efs_rc_to_errno` | `-ENAMETOOLONG` | `EFS_ERR_NAMETOOLONG` (-17) | `namespace.c:529, include/efs/common.h:131` | — |
| `efs_rc_to_errno` | `-EAGAIN` | `EFS_ERR_AGAIN` (-18) | `namespace.c:540, include/efs/common.h:132` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_DEADLK` (-19) | `namespace.c:546, include/efs/common.h:133` | — |
| `efs_rc_to_errno` | `-ENOLCK` | `EFS_ERR_NOLCK` (-20) | `namespace.c:542, include/efs/common.h:134` | — |
| `efs_rc_to_errno` | `-EOVERFLOW` | `EFS_ERR_OVERFLOW` (-22) | `namespace.c:531, include/efs/common.h:135` | — |
| `efs_rc_to_errno` | `-EILSEQ` | `EFS_ERR_ILSEQ` (-23) | `namespace.c:532, include/efs/common.h:136` | — |
| `efs_rc_to_errno` | `-ENODATA` | `EFS_ERR_NODATA` (-21) | `namespace.c:530, include/efs/common.h:137` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_UNSUPPORTED` (-24) | `namespace.c:533, include/efs/common.h:141` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_FRAG_FORMAT` (-25) | `namespace.c:534, include/efs/common.h:146` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_FRAG_IDENTITY` (-26) | `namespace.c:535, include/efs/common.h:147` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_FENCED` (-27) | `namespace.c:536, include/efs/common.h:153` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_UNREGISTERED` (-28) | `namespace.c:537, include/efs/common.h:154` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_UNFORMED` (-29) | `namespace.c:546, include/efs/common.h:157` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_FOREIGN_OPEN` (-30) | `namespace.c:546, include/efs/common.h:161` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_TXN_FULL` (-31) | `namespace.c:546, include/efs/common.h:164` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_TXN_VALUE` (-32) | `namespace.c:546, include/efs/common.h:165` | — |
| `efs_rc_to_errno` | `-EISDIR` | `EFS_ERR_ISDIR` (-33) | `namespace.c:526, include/efs/common.h:167` | — |
| `efs_rc_to_errno` | `-ENOTDIR` | `EFS_ERR_NOTDIR` (-34) | `namespace.c:527, include/efs/common.h:168` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_DELEGATION` (-36) | `namespace.c:546, include/efs/common.h:170` | — |
| `efs_rc_to_errno` | `-EIO` | `EFS_ERR_REPORT_ABORTED` (-35) | `namespace.c:546, include/efs/common.h:171` | — |
| `efs_rc_to_errno` | `-EIO` | Any other input (including client-private EFS_ERR_DRAIN_BUDGET) | `namespace.c:546, src/client/client_internal.h:64` | — |
