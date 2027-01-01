# Comparing slot 09 before and after TRIM

D48 / H6 follow-up, 1 January 2027 UTC. All tests used fcstor007, fcstor008 and fcstor005 with exclusive performance reservations on each storage member. The direct tests did not use an EFS client. Both EFS suites used the separate shared mount host fcstor003. The tracker also listed K380, a six-member TCP private reclaim journal loss and replay measurement. This describes the reservation, not actual CPU use.

## Storage checks

The pre-TRIM direct writes ran at 16:46–16:49 UTC. The administrator also ran a separate manual TRIM and write on fcstor007 slot 09. That manual write is excluded from the comparisons. The post-TRIM measurements followed the system service runs on all three machines. The service completed at 17:18:31 on fcstor007, 17:19:32 on fcstor008 and 17:20:21 on fcstor005. All returned success and exit status 0. The timers were enabled for 03:00 UTC daily. No administrative action was taken by the benchmark driver.

Compare the same XFS mounts and devices on the same boot. Before writing, check that the service has a nonempty exit time after the requested TRIM, is inactive and succeeded. Read the discard counter in field 12 of the block statistics. [trim.csv](trim.csv) records the changes since the audit at 16:58–16:59 UTC, after the separate manual trim on fcstor007. One invocation of fstrim can generate many block discard requests.

~~~sh
systemctl show fstrim.service -p ActiveState -p Result -p ExecMainStartTimestamp -p ExecMainExitTimestamp -p ExecMainStatus
systemctl list-timers --all fstrim.timer
for n in 09 07 06; do
    findmnt -rn -o TARGET,SOURCE,FSTYPE -T "/data1/$n"
    disk=$(findmnt -rn -o SOURCE -T "/data1/$n")
    awk '{print $12}' "/sys/class/block/${disk##*/}/stat"
done
~~~

With the required tracker reservation, use a fresh anonymous regular file under each numbered mount in the existing astra2-f3-20261231 directory. Run the following as the normal account in a screen. The helper checks available space, mount and device, writes 10 GiB with one 1 MiB stream and closes the file. Its contents disappear on close. The device counters count all writes on that NVMe during the sample. The copy rate uses the exact byte count divided by the copy time from dd. Process launch and the final fdatasync are excluded.

~~~sh
host=$(hostname -s | cut -d- -f1)
for n in 09 07 06; do
    LC_ALL=C python3 -B direct.py "$host" "$n" || exit 1
done
~~~

Both series ran one copy per drive. The first series ran all three 09 tests first, followed by 07 and 06 on each host. The repeat ran 09, 07 and 06 on each host before moving to the next. All copies were serial. The command inside the helper is `dd if=/dev/zero bs=1M count=10240 oflag=direct` with standard output attached to the temporary file. The result measures a short sequential workload with zero data.

## Matched EFS suite

Use source `15c3066e45ef5a2ca0432aed5d53b48970ea057b` and the a04 default recipe in `review-20261217/out/astra2-full-efs-three-20261231/ior-slot09/methods.md` on branch `astra/ior-write-path-20261231`. Use its plain production driver with RSS sampling, no tuning, no profiling, 128 KiB chunks, 2+1 protection, one direct I/O store per member, eight storage writers per member and 128/256 MiB soft/hard mount limits. The actual repeat reused the original binaries from `~/orcd/scratch/efs/astra2-f3-rsm-prod3-0101-build`. See [binary.sha256](binary.sha256). Use fresh run names on replay.

The mount was `/tmp/efs/mounts/astra2-f3` on fcstor003. Ports 26351–26353 in member order. Both group leaders were assigned to fcstor007. Run native RDMA on mlx5_2 followed by TCP over InfiniBand on ibs1f0, with a fresh cluster for each. Execute one 128 MiB efs-bench write/read pair per worker count (1 and 8, 4 MiB I/O), three full 16-rank IOR repetitions and one mixed workload per transport. The IOR write phases use sync on close, and each read uses a fresh mount with a subsequent byte scan. Easy uses 512 MiB per rank at 2 MiB per transfer. Hard uses a shared file with 4,000 segments of 47,008 bytes per rank. The mixed workload includes concurrent readers, writers, a copy and a synchronized overwrite/read check, with verification after remount.

The original evidence is a04 and the repeat is a07. On shared scratch the paths are `~/orcd/scratch/efs/astra2-f3-rsm-<round>-0101`. The private stores remain at `/data1/09/astra2-f3-20261231/astra2-f3-rsm-<round>-0101/<leg>` with legs `128-rdma-alt857` and `128-tcp-alt857-ib`. The post-TRIM dd logs and small script are under `~/orcd/scratch/efs/astra2-f3-ddpost-0101-<host>`. Do not reuse existing store paths. Unmount and stop each private cluster normally. Confirm client unmount and all six orderly member exits before returning the hosts.
