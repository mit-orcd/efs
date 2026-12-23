# FUSE over io_uring for K254

[Tracker #775](http://127.0.0.1:8765/ui/board/775) · [K254](../k/K254.md) · **NOTRUN** · EFS base `5cdaecb5aa5b2f74cd0535502a64509720239142`

**Kernel.** Linux **6.14** is the first mainline release with the FUSE
transport. Build with `CONFIG_FUSE_IO_URING=y`, which defaults to yes when
`FUSE_FS` and `IO_URING` are enabled. The boolean FUSE parameter
`enable_uring` starts false. Enable it with `fuse.enable_uring=1` for a
built-in driver at boot, `enable_uring=1` at module load, or a privileged
write of `1` to `/sys/module/fuse/parameters/enable_uring` before mounting.
[6.14 pull request](https://lkml.indiana.edu/hypermail/linux/kernel/2501.3/05151.html) ·
[6.13 Kconfig](https://github.com/torvalds/linux/blob/v6.13/fs/fuse/Kconfig) ·
[6.14 Kconfig](https://github.com/torvalds/linux/blob/v6.14/fs/fuse/Kconfig#L67-L77) ·
[Parameter source](https://github.com/torvalds/linux/blob/v6.14/fs/fuse/dev_uring.c#L14-L24) ·
[Kernel parameter syntax](https://docs.kernel.org/admin-guide/kernel-parameters.html)

**Enterprise Linux.** RHEL 9 ships a 5.14 kernel and RHEL 10 ships a 6.12
kernel. Red Hat documents generic io_uring as a Technology Preview, off by
default, in the 9.4/9.8 and 10.1 notes. Those entries describe the
io_uring interface and command passthrough. They give no FUSE transport
backport commitment. D1 found `CONFIG_IO_URING=y`, `CONFIG_FUSE_FS=m`,
no `enable_uring`, sysctl `2`, and `io_uring=no` in the deployed libfuse on
all 12 inspected el9 hosts (5.14.0-503 and -687 builds). K254 records no
FUSE switch on its Rocky 10.3 6.12.0-264 example. For another EL kernel,
check its exact build for the FUSE configuration and switch.
[Red Hat kernel versions](https://access.redhat.com/kb/red-hat-enterprise-linux-release-dates) ·
[RHEL 9.4 notes](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/9.4_release_notes/technology-previews) ·
[RHEL 9.8 notes](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/9/html/9.8_release_notes/technology-previews) ·
[RHEL 10.1 notes](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/10/html/10.1_release_notes/technology-preview-features) ·
[D1 inventory](d1-fuse-iouring.md) · [K254 host observations](../k/K254.md)

**Ring policy and userspace.** `kernel.io_uring_disabled` controls new rings.
`0` allows normal creation (upstream default), `1` requires
`CAP_SYS_ADMIN` or membership in the configured `kernel.io_uring_group`,
and `2` denies creation even to root. Existing rings keep working.
libfuse **3.18.0** is the first release with the transport. In EFS's pinned
3.18.3, Meson `-Denable-io-uring=true` defaults to true and needs liburing,
libnuma and a successful `IORING_SETUP_SQE128` link probe. Mount with
`-o io_uring` to request the negotiated transport.
[Kernel sysctl](https://docs.kernel.org/6.14/admin-guide/sysctl/kernel.html#io-uring-disabled) ·
[3.18.0 changelog](https://github.com/libfuse/libfuse/blob/fuse-3.18.0/ChangeLog.rst) ·
[Meson option](https://github.com/libfuse/libfuse/blob/fuse-3.18.3/meson_options.txt#L28-L29) ·
[Build checks](https://github.com/libfuse/libfuse/blob/fuse-3.18.3/meson.build#L159-L181) ·
[Mount option](https://github.com/libfuse/libfuse/blob/fuse-3.18.3/doc/README.fuse-io-uring) ·
[EFS pin](../../../scripts/deps/libfuse.version)

**Published figures.** Schubert's RFC v1 on a Xeon E5-2650, reported as
32 cores with HyperThreading, used patched `passthrough_hp` that skipped
backing reads/writes for paged and direct I/O. At 16 jobs, 128 KiB paged
reads gained 1.78× and 1 MiB direct reads 3.27×. Creates went from 3,944 to
10,121/s at one thread and from 46,746 to 56,716/s at eight. Schubert's
cover letter also reports Axboe's v3 result of roughly 25% higher
performance and half the CPU time, with fewer optimizations and no
workload details given there. These are prototype measurements. The v9
cover letter expected lower gains with some optimizations omitted.
[Schubert's RFC results](https://lwn.net/Articles/994485/) ·
[v9 cover letter](https://lwn.net/Articles/1004358/)

**Scope.** Read the tagged upstream source, release notes, patch-author
reports, and committed D1/K254 summaries. Unread: D1 raw logs, vendor
SRPMs/configs for other builds, and unpublished benchmark data. No host
probes, installs, mounts, or qualification runs were performed.

## Smallest change to one test host, for Mike

1. Use **amd** if the recorded kernel and switch still match. Enable
   `fuse.enable_uring` through the module's sysfs parameter and check ring
   creation under the mount account. If policy blocks it, authorize
   `io_uring_disabled=1` and a dedicated allowed group where supported.
   This candidate already had the FUSE switch. The inspected ORCD clients
   would also need a transport-capable kernel. [K254](../k/K254.md) ·
   [D1](d1-fuse-iouring.md) · [Ring policy](https://docs.kernel.org/6.14/admin-guide/sysctl/kernel.html#io-uring-disabled)
2. Authorize `liburing-dev` and `libnuma-dev` on amd where absent and
   rebuild EFS's private 3.18.3 with the transport. Check the actual
   client reports `libfuse 3.18.3 io_uring=yes`. [K254](../k/K254.md) ·
   [EFS deployment guide](../../how-it-works/libfuse.md)
3. Run K254's mounted suites and rate comparison on the same client host
   and build, with and without `-o io_uring`. Capture `cqe unique:` for
   eligible requests on the ring run. Compare bytes, errno, disk state,
   and rates. [K254 gate](../k/K254.md) ·
   [libfuse CQE logging](https://github.com/libfuse/libfuse/blob/fuse-3.18.3/lib/fuse_lowlevel.c#L3773-L3785)
