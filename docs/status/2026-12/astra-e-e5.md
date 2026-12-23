# Astra E5 · Extended attributes and special names

On 2026-12-23, the same Python 3.9.25 probe called the stock E0 EFS mount and local XFS on fstor007.
Base `f3ef950d96c3d615e9942f61d5509883f5839c8d`, existing build
`/home/erbmi1/efs/src/f3ef950d96c3-astra`, private libfuse 3.18.3.
E0 tracker reply #5409 listed TCP members `10.1.223.66:23840`, `:23841` and `:23842`.
The client was started with `10.1.223.66:23840`.

1075 paired calls agreed and 8 differed. The table groups repeated calls by identical pairs of results.
Each result cell gives the returned value and errno. Success uses errno 0. Python calls returning
`None` on success are shown as 0 and exceptions are shown as -1 with their errno.
Paths are relative to the fresh EFS `/e5` and local `/data1/efs/runs/astra-e-e5/local/e5` roots.
`V(n)` is the first n bytes of repeated 0 through 255. The xattr calls use libc and a 65,536-byte read buffer.
For `listxattr`, the value contains the raw returned byte count followed by sorted names, or by the name count and
SHA-256 of the sorted, NUL-terminated name sequence. The `readlink` value is in hex.
Name listings reopened the directory and compared complete sorted byte names. Dot and dot-dot were
checked with exclusive file creation. The byte sweep uses standalone one-byte filenames.

| Check | Exact call | EFS (value, errno) | Local XFS (value, errno) | Comparison |
|---|---|---|---|---|
| Setup | `mkdir(r, 0700)` | `0`, `0` | `0`, `0` | Same |
| Value 0 | `open(value-0, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Value 0 | `setxattr(value-0, user.value, V(0), 0, 0)` | `0`, `0` | `0`, `0` | Same |
| Value 0 | `getxattr(value-0, user.value, buf, 65536)` | `[0, "payload matched"]`, `0` | `[0, "payload matched"]`, `0` | Same |
| Value 0 | `listxattr(value-0, buf, 65536)` | `[11, ["user.value"]]`, `0` | `[11, ["user.value"]]`, `0` | Same |
| Value 0 | `removexattr(value-0, user.value)` | `0`, `0` | `0`, `0` | Same |
| Value 0 | `getxattr(value-0, user.value, buf, 65536) after remove` | `-1`, `ENODATA` | `-1`, `ENODATA` | Same |
| Value 1 | `open(value-1, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Value 1 | `setxattr(value-1, user.value, V(1), 1, 0)` | `0`, `0` | `0`, `0` | Same |
| Value 1 | `getxattr(value-1, user.value, buf, 65536)` | `[1, "payload matched"]`, `0` | `[1, "payload matched"]`, `0` | Same |
| Value 1 | `listxattr(value-1, buf, 65536)` | `[11, ["user.value"]]`, `0` | `[11, ["user.value"]]`, `0` | Same |
| Value 1 | `removexattr(value-1, user.value)` | `0`, `0` | `0`, `0` | Same |
| Value 1 | `getxattr(value-1, user.value, buf, 65536) after remove` | `-1`, `ENODATA` | `-1`, `ENODATA` | Same |
| Value 255 | `open(value-255, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Value 255 | `setxattr(value-255, user.value, V(255), 255, 0)` | `0`, `0` | `0`, `0` | Same |
| Value 255 | `getxattr(value-255, user.value, buf, 65536)` | `[255, "payload matched"]`, `0` | `[255, "payload matched"]`, `0` | Same |
| Value 255 | `listxattr(value-255, buf, 65536)` | `[11, ["user.value"]]`, `0` | `[11, ["user.value"]]`, `0` | Same |
| Value 255 | `removexattr(value-255, user.value)` | `0`, `0` | `0`, `0` | Same |
| Value 255 | `getxattr(value-255, user.value, buf, 65536) after remove` | `-1`, `ENODATA` | `-1`, `ENODATA` | Same |
| Value 4096 | `open(value-4096, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Value 4096 | `setxattr(value-4096, user.value, V(4096), 4096, 0)` | `0`, `0` | `0`, `0` | Same |
| Value 4096 | `getxattr(value-4096, user.value, buf, 65536)` | `[4096, "payload matched"]`, `0` | `[4096, "payload matched"]`, `0` | Same |
| Value 4096 | `listxattr(value-4096, buf, 65536)` | `[11, ["user.value"]]`, `0` | `[11, ["user.value"]]`, `0` | Same |
| Value 4096 | `removexattr(value-4096, user.value)` | `0`, `0` | `0`, `0` | Same |
| Value 4096 | `getxattr(value-4096, user.value, buf, 65536) after remove` | `-1`, `ENODATA` | `-1`, `ENODATA` | Same |
| Value 65536 | `open(value-65536, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Value 65536 | `setxattr(value-65536, user.value, V(65536), 65536, 0)` | `-1`, `ERANGE` | `0`, `0` | Different |
| Value 65536 | `getxattr(value-65536, user.value, buf, 65536)` | `-1`, `ENODATA` | `[65536, "payload matched"]`, `0` | Different |
| Value 65536 | `listxattr(value-65536, buf, 65536)` | `[0, []]`, `0` | `[11, ["user.value"]]`, `0` | Different |
| Value 65536 | `removexattr(value-65536, user.value)` | `-1`, `ENODATA` | `0`, `0` | Different |
| Value 65536 | `getxattr(value-65536, user.value, buf, 65536) after remove` | `-1`, `ENODATA` | `-1`, `ENODATA` | Same |
| Flags | `open(flags, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Flags absent | `setxattr(flags, user.flag, b'r', 1, 2)` | `-1`, `ENODATA` | `-1`, `ENODATA` | Same |
| Flags first create | `setxattr(flags, user.flag, b'a', 1, 1)` | `0`, `0` | `0`, `0` | Same |
| Flags duplicate create | `setxattr(flags, user.flag, b'b', 1, 1)` | `-1`, `EEXIST` | `-1`, `EEXIST` | Same |
| Flags replace after create | `setxattr(flags, user.flag, b'c', 1, 2)` | `0`, `0` | `0`, `0` | Same |
| Flags final | `getxattr(flags, user.flag, buf, 65536)` | `[1, "payload matched"]`, `0` | `[1, "payload matched"]`, `0` | Same |
| Count setup | `open(count, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Count 1–256 | `setxattr(count, user.n%03d, b'x', 1, XATTR_CREATE)` | `0`, `0` | `0`, `0` | Same |
| Count after insertion 1 | `listxattr(count, buf, 65536)` | `[10, ["user.n001"]]`, `0` | `[10, ["user.n001"]]`, `0` | Same |
| Count after insertion 2 | `listxattr(count, buf, 65536)` | `[20, ["user.n001", "user.n002"]]`, `0` | `[20, ["user.n001", "user.n002"]]`, `0` | Same |
| Count after insertion 4 | `listxattr(count, buf, 65536)` | `[40, 4, "29a36f23884a77adb4066b9b5871ccea941d664c7ce973693d3f5571044d901d"]`, `0` | `[40, 4, "29a36f23884a77adb4066b9b5871ccea941d664c7ce973693d3f5571044d901d"]`, `0` | Same |
| Count after insertion 8 | `listxattr(count, buf, 65536)` | `[80, 8, "6dc085760906d92e367af9258875509e29be5475e4c0ad2746ef73b5ded9db20"]`, `0` | `[80, 8, "6dc085760906d92e367af9258875509e29be5475e4c0ad2746ef73b5ded9db20"]`, `0` | Same |
| Count after insertion 16 | `listxattr(count, buf, 65536)` | `[160, 16, "1b680a60571f5af722f53ec5120c1b8f1f00722066f7ccf12895ae9c38de046a"]`, `0` | `[160, 16, "1b680a60571f5af722f53ec5120c1b8f1f00722066f7ccf12895ae9c38de046a"]`, `0` | Same |
| Count after insertion 32 | `listxattr(count, buf, 65536)` | `[320, 32, "4a181871ba9869d55edffe3b7e9ef3229004c9b5fd98840c1394917f11ee62b0"]`, `0` | `[320, 32, "4a181871ba9869d55edffe3b7e9ef3229004c9b5fd98840c1394917f11ee62b0"]`, `0` | Same |
| Count after insertion 64 | `listxattr(count, buf, 65536)` | `[640, 64, "5b587297a1084c46c76dac1db364f272983829257200db1a9352085d6ec9ac26"]`, `0` | `[640, 64, "5b587297a1084c46c76dac1db364f272983829257200db1a9352085d6ec9ac26"]`, `0` | Same |
| Count after insertion 128 | `listxattr(count, buf, 65536)` | `[1280, 128, "deba98331e73d706e3b706a776742fc2de593942c55916bca17e6a59edc658e5"]`, `0` | `[1280, 128, "deba98331e73d706e3b706a776742fc2de593942c55916bca17e6a59edc658e5"]`, `0` | Same |
| Count after insertion 256 | `listxattr(count, buf, 65536)` | `[2560, 256, "f3d5968b833b76848213d3069189d9c1b004885479fdfeeb4cabe0c9dba4a294"]`, `0` | `[2560, 256, "f3d5968b833b76848213d3069189d9c1b004885479fdfeeb4cabe0c9dba4a294"]`, `0` | Same |
| Count 1–256 | `getxattr(count, user.n%03d, buf, 65536)` | `[1, "payload matched"]`, `0` | `[1, "payload matched"]`, `0` | Same |
| Count 1–256 | `removexattr(count, user.n%03d)` | `0`, `0` | `0`, `0` | Same |
| Count after removals | `listxattr(count, buf, 65536)` | `[0, []]`, `0` | `[0, []]`, `0` | Same |
| Byte setup | `mkdir(bytes, 0700)` | `0`, `0` | `0`, `0` | Same |
| Single-byte filename 0x01–0x2d, 0x30–0xff | `open(bytes/<one raw byte>, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Single-byte filename 0x2e | `open(bytes/<one raw byte>, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `-1`, `EEXIST` | `-1`, `EEXIST` | Same |
| Byte listing | `listdir(bytes)` | `[253, "names matched"]`, `0` | `[253, "names matched"]`, `0` | Same |
| Unicode setup | `mkdir(unicode, 0700)` | `0`, `0` | `0`, `0` | Same |
| NFC | `open(unicode/<hex c3a9>, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| NFD | `open(unicode/<hex 65cc81>, O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `fd >= 0`, `0` | `fd >= 0`, `0` | Same |
| Unicode listing | `listdir(unicode)` | `[2, "names matched"]`, `0` | `[2, "names matched"]`, `0` | Same |
| Dot-dot | `open(bytes/.., O_WRONLY\|O_CREAT\|O_EXCL, 0600)` | `-1`, `EEXIST` | `-1`, `EEXIST` | Same |
| fifo | `mknod(fifo, 0o10600, 0)` | `-1`, `EPERM` | `0`, `0` | Different |
| fifo | `S_IFMT(lstat(fifo).st_mode)` | `-1`, `ENOENT` | `0o10000`, `0` | Different |
| socket | `mknod(socket, 0o140600, 0)` | `-1`, `EPERM` | `0`, `0` | Different |
| socket | `S_IFMT(lstat(socket).st_mode)` | `-1`, `ENOENT` | `0o140000`, `0` | Different |
| Symlink | `symlink(b'value-0', link)` | `0`, `0` | `0`, `0` | Same |
| Symlink | `readlink(link)` | `76616c75652d30`, `0` | `76616c75652d30`, `0` | Same |

## Retained evidence

- Mount directory `/data1/efs/mounts/astra-e-e5` retained after `scripts/client.sh stop` exited 0
  and a mountpoint check confirmed detachment. The two E5 host grants were released.
- EFS `/e5`, run directory `/data1/efs/runs/astra-e-e5`, local comparison directory
  `/data1/efs/runs/astra-e-e5/local/e5`, and TMPDIR `/home/erbmi1/efs/astra-e-e5-tmp` retained.
- The probe exited 0. Its source is `/data1/efs/runs/astra-e-e5/probe.py`.
  Logs are under `/home/erbmi1/orcd/scratch/efs/astra-e-e5`.

SHA-256 on fstor007

```text
fa220bebae7e34129554ba3b3af5d8e90229b547d5fc17159cd76a2ae5645e61  calls.jsonl
fbfbdf66670f87c2cad13570d25596a69b7aa655a0cfeaa77a274dc808f05a04  client-screen.log
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  probe.stderr
9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa  probe.exit
60ace927ae857d33762982da92872680852645abee0b8dc4f49f3ec71f7cf424  stop.log
9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa  stop.exit
0dbb1f7236f6731f4efda34c5e6905f50292c2739055f6ad18628341b208d36d  /data1/efs/runs/astra-e-e5/probe.py
c900549ef871435c542d1a25b87645e7ff46f6b47eb10ed2ae8388aa6e9fe232  client.log
```
