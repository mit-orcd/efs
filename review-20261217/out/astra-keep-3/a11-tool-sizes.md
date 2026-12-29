# Application I/O sizes, December 18

The application name alone is a poor predictor of FUSE request size.
This control measured local regular-file system calls, with no EFS
daemon, mount or client build. It complements the mounted trials in
[the A11 tools report](../../../results/stage3/a11-tools-20261218.md).

On aefs5, Fedora 42, kernel 6.19.14-108.fc42.x86_64, use strace 7.0
with descriptor paths and return values. Select one exactly 1 GiB file
on XFS on vdb. Run GNU coreutils 9.6 cat with redirection, cp, cp with
`--reflink=never`, and dd with default and explicit `bs=1M`.
Repeat cat and default cp with the destination on the other XFS
device, vda3. Trace read, write, ioctl and copy_file_range. Count
only the selected regular-file descriptors and record EOF separately.
Verify hashes. The reported transfers passed content checks.

| Case | Observed transfer, excluding EOF |
| --- | --- |
| Same-device cat | One 1 GiB copy_file_range |
| Same-device default cp | FICLONE succeeded |
| Cross-device cat or default cp | Offload returned EXDEV, 4,096 reads and writes of 256 KiB each |
| cp with reflink disabled | 4,096 reads and writes of 256 KiB each |
| Default dd | 2,097,152 reads and writes of 512 bytes each |
| dd with 1 MiB blocks | 1,024 reads and writes of 1 MiB each |
| Local rsync 3.4.1 | 4,096 reads and writes of 256 KiB each |

The exact syscall census is in the December archive under
`2026-12-18/you-are-sol-frag-assigned-a11/outputs/a11-sizes-20261218.md`.
The local trial establishes no EFS speed or offload result.
