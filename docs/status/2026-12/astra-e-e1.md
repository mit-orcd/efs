# Astra E1 directory operations

The paired probe ran on `fstor007` against the stock E0 TCP cluster through
`10.1.223.66:23840` and on local XFS. The mount used the client’s default
automatic transport selection. Its startup log records TCP fallback for all
three members. The existing build was
`/home/erbmi1/efs/src/f3ef950d96c3-astra` at
`f3ef950d96c3d615e9942f61d5509883f5839c8d`. EFS calls used the fresh `/e1`
directory on the mount at `/data1/efs/mounts/astra-e-e1`. Local calls used
`/data1/efs/runs/astra-e-e1/local`.

For successful Python calls, 0 denotes success and errno 0 denotes no reported
error. File descriptors are shown as successful allocations. The C directory
stream calls used glibc through Python ctypes. Each size used a fresh stream
and the same ascending file creation sequence on both filesystems. Completeness
excludes `.` and `..` and counts them separately. Order hashes include those
entries and cover the raw sequence, one name per line with a trailing newline.
The rewind checks exhausted the stream before modifying its directory and
reused that same stream. The table displays rewind contents sorted.

| Check | Exact call | EFS value and errno | Local value and errno | Comparison |
| --- | --- | --- | --- | --- |
| mkdir fresh | `mkdir("empty",0755)` | 0, errno=0 | 0, errno=0 | Same |
| mkdir existing | `mkdir("empty",0755)` | -1, errno=17 (EEXIST) | -1, errno=17 (EEXIST) | Same |
| rmdir empty | `rmdir("empty")` | 0, errno=0 | 0, errno=0 | Same |
| rmdir nonempty | `rmdir("full")` | -1, errno=39 (ENOTEMPTY) | -1, errno=39 (ENOTEMPTY) | Same |
| file rename same parent | `rename("file-file-same-src","file-same")` | 0, source present=False, destination=source, errno=0 | 0, source present=False, destination=source, errno=0 | Same |
| file rename other parent | `rename("file-file-cross-src","other/file-cross")` | 0, source present=False, destination=source, errno=0 | 0, source present=False, destination=source, errno=0 | Same |
| file rename replace existing | `rename("file-file-existing-src","other/file-existing")` | 0, source present=False, destination=source, errno=0 | 0, source present=False, destination=source, errno=0 | Same |
| dir rename same parent | `rename("dir-dir-same-src","dir-same")` | 0, source present=False, destination=['source-marker'], errno=0 | 0, source present=False, destination=['source-marker'], errno=0 | Same |
| dir rename other parent | `rename("dir-dir-cross-src","other/dir-cross")` | 0, source present=False, destination=['source-marker'], errno=0 | 0, source present=False, destination=['source-marker'], errno=0 | Same |
| dir rename replace existing | `rename("dir-dir-existing-src","other/dir-existing")` | 0, source present=False, destination=['source-marker'], errno=0 | 0, source present=False, destination=['source-marker'], errno=0 | Same |
| directory rename onto nonempty directory | `rename("dir-block-src","full")` | -1, errno=39 (ENOTEMPTY) | -1, errno=17 (EEXIST) | Different |
| file rename onto nonempty directory | `rename("file-block-src","full")` | -1, errno=21 (EISDIR) | -1, errno=21 (EISDIR) | Same |
| initial count | `fstat(fd).st_nlink` | 1, errno=0 | 1, errno=0 | Same |
| add hard link | `link("linked","alias")` | 0, errno=0 | 0, errno=0 | Same |
| count after link linked | `stat("linked").st_nlink` | 2, errno=0 | 2, errno=0 | Same |
| count after link alias | `stat("alias").st_nlink` | 2, errno=0 | 2, errno=0 | Same |
| unlink original | `unlink("linked")` | 0, errno=0 | 0, errno=0 | Same |
| count on remaining name | `stat("alias").st_nlink` | 1, errno=0 | 1, errno=0 | Same |
| unlink last name | `unlink("alias")` | 0, errno=0 | 0, errno=0 | Same |
| count on open file | `fstat(fd).st_nlink` | 0, errno=0 | 0, errno=0 | Same |
| mkdirat relative | `mkdirat(dfd,"sub",0755)` | 0, errno=0 | 0, errno=0 | Same |
| openat relative | `openat(dfd,"regular",O_RDONLY)` | fd >= 0, errno=0 | fd >= 0, errno=0 | Same |
| regular with O_DIRECTORY | `openat(dfd,"regular",O_RDONLY + O_DIRECTORY)` | -1, errno=20 (ENOTDIR) | -1, errno=20 (ENOTDIR) | Same |
| regular with O_NOFOLLOW | `openat(dfd,"regular",O_RDONLY + O_NOFOLLOW)` | fd >= 0, errno=0 | fd >= 0, errno=0 | Same |
| regular with O_DIRECTORY + O_NOFOLLOW | `openat(dfd,"regular",O_RDONLY + O_DIRECTORY + O_NOFOLLOW)` | -1, errno=20 (ENOTDIR) | -1, errno=20 (ENOTDIR) | Same |
| sub with O_DIRECTORY | `openat(dfd,"sub",O_RDONLY + O_DIRECTORY)` | fd >= 0, errno=0 | fd >= 0, errno=0 | Same |
| sub with O_NOFOLLOW | `openat(dfd,"sub",O_RDONLY + O_NOFOLLOW)` | fd >= 0, errno=0 | fd >= 0, errno=0 | Same |
| sub with O_DIRECTORY + O_NOFOLLOW | `openat(dfd,"sub",O_RDONLY + O_DIRECTORY + O_NOFOLLOW)` | fd >= 0, errno=0 | fd >= 0, errno=0 | Same |
| file-link with O_DIRECTORY | `openat(dfd,"file-link",O_RDONLY + O_DIRECTORY)` | -1, errno=20 (ENOTDIR) | -1, errno=20 (ENOTDIR) | Same |
| file-link with O_NOFOLLOW | `openat(dfd,"file-link",O_RDONLY + O_NOFOLLOW)` | -1, errno=40 (ELOOP) | -1, errno=40 (ELOOP) | Same |
| file-link with O_DIRECTORY + O_NOFOLLOW | `openat(dfd,"file-link",O_RDONLY + O_DIRECTORY + O_NOFOLLOW)` | -1, errno=20 (ENOTDIR) | -1, errno=20 (ENOTDIR) | Same |
| dir-link with O_DIRECTORY | `openat(dfd,"dir-link",O_RDONLY + O_DIRECTORY)` | fd >= 0, errno=0 | fd >= 0, errno=0 | Same |
| dir-link with O_NOFOLLOW | `openat(dfd,"dir-link",O_RDONLY + O_NOFOLLOW)` | -1, errno=40 (ELOOP) | -1, errno=40 (ELOOP) | Same |
| dir-link with O_DIRECTORY + O_NOFOLLOW | `openat(dfd,"dir-link",O_RDONLY + O_DIRECTORY + O_NOFOLLOW)` | -1, errno=20 (ENOTDIR) | -1, errno=20 (ENOTDIR) | Same |
| dangling with O_DIRECTORY | `openat(dfd,"dangling",O_RDONLY + O_DIRECTORY)` | -1, errno=2 (ENOENT) | -1, errno=2 (ENOENT) | Same |
| dangling with O_NOFOLLOW | `openat(dfd,"dangling",O_RDONLY + O_NOFOLLOW)` | -1, errno=40 (ELOOP) | -1, errno=40 (ELOOP) | Same |
| dangling with O_DIRECTORY + O_NOFOLLOW | `openat(dfd,"dangling",O_RDONLY + O_DIRECTORY + O_NOFOLLOW)` | -1, errno=20 (ENOTDIR) | -1, errno=20 (ENOTDIR) | Same |
| missing with O_DIRECTORY | `openat(dfd,"missing",O_RDONLY + O_DIRECTORY)` | -1, errno=2 (ENOENT) | -1, errno=2 (ENOENT) | Same |
| missing with O_NOFOLLOW | `openat(dfd,"missing",O_RDONLY + O_NOFOLLOW)` | -1, errno=2 (ENOENT) | -1, errno=2 (ENOENT) | Same |
| missing with O_DIRECTORY + O_NOFOLLOW | `openat(dfd,"missing",O_RDONLY + O_DIRECTORY + O_NOFOLLOW)` | -1, errno=2 (ENOENT) | -1, errno=2 (ENOENT) | Same |
| readdir 10 completeness | `opendir("n10"); readdir(d) until NULL` | EOF, names=10, missing=0, extra=0, duplicates=0, dot/dotdot=1/1, errno=0 | EOF, names=10, missing=0, extra=0, duplicates=0, dot/dotdot=1/1, errno=0 | Same |
| readdir 10 order | `opendir("n10"); readdir(d) sequence from same traversal` | EOF, first six=['.', '..', 'f00000', 'f00001', 'f00002', 'f00003'], SHA-256=505f2b7ca23237ee3359f8690ae2cb4d0029098d212a1eab7cfc0d6fae9452fe, errno=0 | EOF, first six=['.', '..', 'f00000', 'f00001', 'f00002', 'f00003'], SHA-256=505f2b7ca23237ee3359f8690ae2cb4d0029098d212a1eab7cfc0d6fae9452fe, errno=0 | Same |
| readdir 1000 completeness | `opendir("n1000"); readdir(d) until NULL` | EOF, names=1000, missing=0, extra=0, duplicates=0, dot/dotdot=1/1, errno=0 | EOF, names=1000, missing=0, extra=0, duplicates=0, dot/dotdot=1/1, errno=0 | Same |
| readdir 1000 order | `opendir("n1000"); readdir(d) sequence from same traversal` | EOF, first six=['.', '..', 'f00000', 'f00001', 'f00002', 'f00003'], SHA-256=04b9fc767c6c38be05e621d23fd3c9d72e0ccf8549dfb59de997a1780fffcdb3, errno=0 | EOF, first six=['.', '..', 'f00000', 'f00001', 'f00002', 'f00003'], SHA-256=04b9fc767c6c38be05e621d23fd3c9d72e0ccf8549dfb59de997a1780fffcdb3, errno=0 | Same |
| readdir 50000 completeness | `opendir("n50000"); readdir(d) until NULL` | EOF, names=50000, missing=0, extra=0, duplicates=0, dot/dotdot=1/1, errno=0 | EOF, names=50000, missing=0, extra=0, duplicates=0, dot/dotdot=1/1, errno=0 | Same |
| readdir 50000 order | `opendir("n50000"); readdir(d) sequence from same traversal` | EOF, first six=['.', '..', 'f00000', 'f00001', 'f00002', 'f00003'], SHA-256=c63f92bf0d811303787f5fd691c0085d11f0a7e170a45975746f7133bd2d6dce, errno=0 | EOF, first six=['.', '..', 'f00000', 'f00001', 'f00002', 'f00003'], SHA-256=c63f92bf0d811303787f5fd691c0085d11f0a7e170a45975746f7133bd2d6dce, errno=0 | Same |
| telldir cookie | `telldir(d) after 3 successful readdir calls` | 3, errno=0 | 15, errno=0 | Different opaque cookies |
| seekdir replay | `seekdir(d,cookie); readdir(d)` | next='f00001', replay='f00001', errno=0 | next='f00001', replay='f00001', errno=0 | Same |
| rewind after adding | `rewinddir(d); readdir(d) until NULL after creating "added"` | ['.', '..', 'keep', 'remove'], errno=0 | ['.', '..', 'added', 'keep', 'remove'], errno=0 | Different |
| rewind after removing | `rewinddir(d); readdir(d) until NULL after unlinking "remove"` | ['.', '..', 'keep', 'remove'], errno=0 | ['.', '..', 'added', 'keep'], errno=0 | Different |

The probe and local tree remain in `/data1/efs/runs/astra-e-e1`.
The mountpoint directory and `~/efs/astra-e-e1-tmp` were retained.
The EFS data remains at `/e1` on the shared cluster.

Logs remain in `~/orcd/scratch/efs/astra-e-e1` on `fstor007`, including
`mount.log`, `fuse.log`, `stop.log`, and each side’s `results.jsonl`,
`stderr`, `exit`, and raw `order-*.txt`.

Evidence hashes (SHA-256)

```text
76d7abb93243322f4500b1d9c15ca0450a358af489fc88079c99016a4c642c19  /data1/efs/runs/astra-e-e1/probe.py
c45ffb8cf7b686f0e5272e2134432d4cbc11b2bc385793234edc5219a385edb7  fuse.log
b4ee201032dfbedece5818ab3c1dc7718da58463f6cccedb20fd29f94168fbf5  mount.log
5796334b9e69baab3c35b4aab8cb5b4f0d068484c8d005c7b0688e46279710ed  stop.log
f2dc0fe2fc12be71b6eee4c2257a76bc06dfc17ae81cb3c11246f9733608839a  efs/results.jsonl
6f9fc5d5c2521a2f8a091a014f4a1bb4de0d2126ad8b9ec36a22fa8ba3e478d3  local/results.jsonl
505f2b7ca23237ee3359f8690ae2cb4d0029098d212a1eab7cfc0d6fae9452fe  efs/order-10.txt
04b9fc767c6c38be05e621d23fd3c9d72e0ccf8549dfb59de997a1780fffcdb3  efs/order-1000.txt
c63f92bf0d811303787f5fd691c0085d11f0a7e170a45975746f7133bd2d6dce  efs/order-50000.txt
505f2b7ca23237ee3359f8690ae2cb4d0029098d212a1eab7cfc0d6fae9452fe  local/order-10.txt
04b9fc767c6c38be05e621d23fd3c9d72e0ccf8549dfb59de997a1780fffcdb3  local/order-1000.txt
c63f92bf0d811303787f5fd691c0085d11f0a7e170a45975746f7133bd2d6dce  local/order-50000.txt
```
