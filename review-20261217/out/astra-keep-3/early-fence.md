# K132 fence timing check, November 13

[The K132 row](../../../docs/status/k/K132.md) records an unexplained fence delay with 64 writers. The follow-up showed that the ordinary log timestamp cannot establish when apply occurred. No new 64-writer timing was collected.

| Check | Recorded observation | Verdict |
| --- | --- | --- |
| Earlier Intel1 comparison, `6290ca516` and `307278f2fc93b0391955423b43090bf358f03370` | Fence took 23.1 s and 23.4 s respectively | Historical measurements. Cause open. |
| Intel2, `8b619076a3915529a91e7e89ab91a55fadd51440` | Build and diagnostic links succeeded. The supervisor found another test and exited 1 before launch in about 0.114 s. | Build PASS, live measurement NOTRUN |
| Mac local timestamp probe, one observation | Emitted prefix was 204.325 ms after creation with a controlled monotonic interval of 203.588 ms. | PASS for the timestamp counterexample only |

## Reproduction

The probe and instructions are in the first external `efs-outside-tips-20261228.bundle` under branch `keep/efs-fence-latency-efs/962a3ff1ec`. Use the test added at `496e5a8aca986bbf59d6d8e8ee6ed45819903263` with the pinned base above. Darwin 25.6.0 arm64, Apple clang 21.0.0, regular-file stderr. In a fresh private output directory run

```sh
cc -D_GNU_SOURCE -std=c11 -O2 -Iinclude \
  scripts/evidence/fence-latency/telemetry_timestamp_probe.c \
  src/common/telemetry.c -lpthread -o "$OUT/probe"
"$OUT/probe" "$OUT/sink.log" > "$OUT/result.json"
```

Compare producer time and the emitted prefix while holding the stderr lock for 200 ms. This local check uses no cluster or network. A delayed log line alone cannot place the session event after the end of the writer loops.

Intel2 had GCC 14.3.1 and FUSE 3.16.2. The fault-enabled build used `timeout 300 make -j2 EFS_GIT_ID=8b619076a391 EFS_GIT_DESCRIBE=8b619076a391 EFS_GIT_BRANCH=investigation/fence-latency-20261113 tests/faults/efsd efs-fuse efs-mgmt`. For the separate live workload, use a free private host and the historical driver `scripts/evidence/task-gh/k132_load.py`. Three TCP daemons on loopback, discovery off, 1 GiB each, two server writers. Run 64 writers on one mount for 30 s, one O_APPEND file each, 4 KiB tagged records. Request the fence after 10 s and check the records through the other mount. Data I/O mode was not independently confirmed. Stop only the private servers and detach the test mounts. The refused attempt started no daemon or mount.

The local source report and compact probe receipts were under `2026-11-13/efs-fence-latency`. The probe manifest SHA-256 was `53b16e5aab2b7c4fa24eba66d416cf14de96271e0e40ed8791daddc89f3c3074`.
