# D1 · FUSE transport inventory and baseline, 23 December 2026

[Tracker #766](http://127.0.0.1:8765/ui/board/766) · [K254](../k/K254.md) · alpha 1.3

The stock `/dev/fuse` baseline completed all 48 fio passes (PASS). An EFS
io_uring run was outside D1 (NOTRUN). None of the 12 inspected ORCD test
hosts exposed a usable FUSE io_uring path.
All had /dev/fuse and fio 3.35. Each kernel reported CONFIG_IO_URING=y
and CONFIG_FUSE_FS=m, but no enable_uring module parameter in modinfo
or readable switch in /sys/module/fuse/parameters. The separate
/proc/sys/kernel/io_uring_disabled value was 2 on each. No settings
changed.

| Hosts | Measured kernel (x86_64) | Private libfuse 3.18.3 io_uring marker |
|---|---|---|
| fcstor003, fcstor004, fcstor005 | 5.14.0-687.39.1.el9_8 | no |
| fcstor007, fcstor008, fcstor009, fcstor010, fcstor011, fcstor012 | 5.14.0-687.39.1.el9_8 | no |
| fstor007 | 5.14.0-687.66.1.el9_8 | no |
| node9900, node9901 | 5.14.0-503.38.1.el9_5 | no |
| fcstor006 | Exclusive reservation, inspection declined | unchecked |
| fcstor013, fcstor014, fcstor015 | Tracker down | unchecked |

node9900 differed from the tracker kernel entry. The login relay is
outside the test fleet. Inventory logs are under ~/efs/d1-766-HOST on
each inspected host, replacing HOST with its name. The retained local
copy, including tracker grants and releases, is under
`/Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/outputs/d1-766`.

## What would have to be present

A kernel with the FUSE io_uring transport exposes
`/sys/module/fuse/parameters/enable_uring`. Enabling that module parameter
requires root. Generic io_uring kernel support alone does not show
FUSE support. The [private build](../../../scripts/deps/build_libfuse.sh)
uses Meson autodetection. The [deployment guide](../../how-it-works/libfuse.md)
names liburing-devel and numactl-devel. The build records whether the resulting library links
liburing in `.efs-libfuse`. The [client](../../../src/client/efs_fuse/main.c)
reads the loaded library's marker. It rejects -o io_uring when the
marker says no. The client version probe on fstor007 printed
`libfuse 3.18.3 io_uring=no`. The [3.18.3 source review](../k/K254.md) records the
Meson option `enable-io-uring`, enabled by default, and the checks for
liburing, libnuma and `IORING_SETUP_SQE128`. It also records the mount
options `-o io_uring` and `-o io_uring_q_depth=N`. Their presence in the
library help or strings does not establish build support. Neither option
was exercised on these hosts.

## Measured /dev/fuse baseline

Stock devel `136d3f1874b2d2ee4f81a9e5f4ba2017e0cffe50`.
One mount on fstor007, TCP to fcstor007, fcstor011 and fcstor009,
one drive per member. Exclusive tracker holds 7871–7874.
The daemon had /dev/fuse open. fio 3.35 used psync, direct I/O,
depth one per job, separate files and end_fsync on writes. Each
read followed its matching write without clearing server caches.
Each pass transferred 256 MiB for 4 KiB blocks or 1 GiB for 1 MiB
blocks, divided evenly among jobs.

Each cell is the median and range of three runs. Latency is the
mean per operation in each fio run. CPU is the change in efs-fuse
user plus system ticks around fio, converted to seconds per GiB.
It excludes fio and server CPU. Short runs have coarse CPU samples.

| Block | Jobs | Operation | MiB/s | Mean latency (µs) | Client CPU s/GiB |
|---|---:|---|---:|---:|---:|
| 4 KiB | 1 | write | 149.18 (143.74–150.23) | 24.00 (22.89–25.15) | 6.24 (6.08–6.32) |
| 4 KiB | 1 | read | 18.57 (9.70–18.95) | 210.15 (205.88–402.32) | 6.40 (5.00–9.12) |
| 4 KiB | 1 | randwrite | 7.09 (6.78–7.44) | 540.95 (514.33–565.81) | 132.24 (106.40–148.84) |
| 4 KiB | 1 | randread | 10.34 (7.03–10.74) | 377.34 (363.53–555.27) | 17.84 (15.88–19.00) |
| 4 KiB | 16 | write | 153.02 (149.71–153.66) | 345.81 (337.27–355.80) | 24.68 (24.24–24.76) |
| 4 KiB | 16 | read | 58.86 (58.70–58.97) | 1055.01 (1051.18–1055.91) | 11.36 (11.04–11.48) |
| 4 KiB | 16 | randwrite | 70.06 (69.64–80.66) | 707.37 (582.23–725.89) | 50.28 (47.00–61.28) |
| 4 KiB | 16 | randread | 49.16 (47.59–49.74) | 1233.63 (1212.13–1285.04) | 24.68 (24.36–25.16) |
| 1 MiB | 1 | write | 540.65 (531.40–561.71) | 1514.07 (1512.44–1635.34) | 7.59 (7.37–8.06) |
| 1 MiB | 1 | read | 1326.42 (1187.94–1338.56) | 750.56 (743.28–839.03) | 1.13 (1.12–1.17) |
| 1 MiB | 1 | randwrite | 537.53 (536.97–554.11) | 1587.59 (1503.49–1665.68) | 7.38 (7.34–7.49) |
| 1 MiB | 1 | randread | 429.89 (429.71–433.53) | 2321.48 (2302.58–2322.50) | 3.00 (2.77–3.01) |
| 1 MiB | 16 | write | 508.19 (505.43–535.85) | 23162.65 (21351.32–24697.81) | 7.50 (7.42–7.93) |
| 1 MiB | 16 | read | 1175.66 (1167.62–1211.83) | 11238.12 (10317.18–11420.80) | 2.05 (2.00–2.11) |
| 1 MiB | 16 | randwrite | 538.38 (527.02–558.65) | 21793.66 (21489.56–21821.53) | 7.78 (7.45–8.02) |
| 1 MiB | 16 | randread | 783.47 (769.35–785.88) | 19690.16 (19635.67–19818.77) | 2.85 (2.74–2.86) |


### Reproduction and limits

Use the topology and mount path in the retained `cluster.json`, with a
stock build from the recorded commit and fresh private stores. The run
used `private766.py` for screened daemon startup and teardown and
`fio766.py` for the workload. The mount was
`fstor007:/data1/efs/mounts/d1-766-a/mnt-0`. In member order above, the
stores were `/data1/11/d1-766-a/n1`, `/data1/11/d1-766-a/n2` and
`/data1/11/d1-766-a/n3`, each with a 64 GiB quota.

For each repetition, block size, job count and access pattern, use a
fresh workload name. Use the same workload name for its write and
subsequent read so fio reuses the files.

```sh
fio --name="$group" --directory="$mount" --ioengine=psync --iodepth=1 \
    --direct=1 --group_reporting=1 --unlink=0 --fallocate=none \
    --rw="$operation" --size="$bytes_per_job" --bs="$block_bytes" \
    --numjobs="$jobs" --output-format=json --output="$json" "$@"
```

Set the final arguments to `--end_fsync=1` for writes and
`--readonly --allow_file_create=0` for reads. The runner verified the
mount and the daemon's `/dev/fuse` descriptor. For each pass it required
a zero fio exit status, a zero group error, the expected byte count,
and zero short or dropped I/Os. It did not verify payload contents.
Bandwidth is fio's `bw_bytes` converted to MiB/s. Latency is fio's
`lat_ns.mean`, converted to microseconds. The CPU delta uses the mount
daemon's `utime + stime` from `/proc/<pid>/stat` divided by
`CLK_TCK` and by the transferred GiB.

The ranges describe three repetitions in one fixed workload order on
one cluster. Reads immediately followed writes on the same files, so
the results include effects of warm caches. The client log also records
EFS cache pressure during the run. These figures establish a baseline
for this setup. A transport comparison on the same hardware remains
outstanding.

The retained local evidence is under
`/Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/outputs/d1-766-a` and includes `workload.log`, `results.md`, `version.log`,
`setup.live`, `stop.live`, `cluster.json`, `run.py`, `fio766.py`,
`private766.py` and `client.log`. The `workload.log` SHA-256 is
`4e571d38df3dd6b1f0e3b7ea7d1c038a6a9d150ff545eedfbe095d4e127acbf4`.
All 16 table rows were checked against its 48 observations. Preserve
the run directories pending review. The client and all three members
stopped with status zero, and Astra released the four holds.

The retained build is under
`~/orcd/scratch/efs/136d3f1874b2-astra766`. Server screen logs are
under `/tmp/efs/logs/d1-766-a` on the three members. Client logs and
raw fio JSON are under `fstor007:/data1/efs/logs/136d3f1874b2/d1-766-a`.
