# October container experiments and Intel pressure archive

The October 8 VM experiment passed its content checks. Durable overwrite throughput was lower with containers. The later Intel concurrency gate failed. These historical trials concern a backend removed from devel in `06db13c9cf`. They give no release verdict for the current engine. No new run was made for the disk inventory.

## Files and containers on the xorinox VMs, October 8

The eight sustained cases in `2026-10-07/do-x20/outputs/engine-ab-sustained/results.json` used three Fedora x86-64 server VMs and one gateway. Each storage VM had two vCPUs and XFS on a virtio qcow2 disk. They shared the host NVMe. TCP and FUSE client settings stayed fixed. Each new server root had 2 GiB of quota, two writers and the selected data I/O mode. Metadata I/O stayed buffered.

| Backend | Server mode | Read MiB/s, measured range | Durable overwrite MiB/s, measured range | Overwrite p99 ms, measured range |
| --- | --- | ---: | ---: | ---: |
| Files | Buffered | 5.4–5.9 | 25.1–25.1 | 39.5–39.6 |
| Files | Direct | 78.2–139.2 | 25.4–25.4 | 39.2–40.2 |
| Containers | Buffered | 136.3–141.7 | 22.5–22.6 | 47.9–50.3 |
| Containers | Direct | 136.1–137.9 | 22.4–22.6 | 49.1–49.5 |

The eight short cases also passed. All 16 cases verified the file hashes before and after restarting the three servers. All three members reached zero data records and zero allocated container blocks after deletion. An inventory scan raced an unlink in the fifth sustained case. The observer was corrected and that case finished reclamation checks. Two samples per combination do not establish a reliable read advantage.

The matching original daemon SHA-256 is `d5eb6ef0ec65d1efec63162d97e424715af82766457be5911e891da0eafd4153`. This matches the original binary recorded for the profiling baseline `175fcf98d23cedcfa8dcd97cff984bd47b5021f1`. Its startup log has no embedded commit. The follow-up to round six starts at `73b402cddf27719bafc8c421dffaec613d47d909`. The round eight daemon SHA-256 is `f556c1d47a0213da87a81c6cd01d21961a3d9e58107011eb072d69e412ff4b5d`.

To reproduce on an isolated matching lab, use the historical build instructions and driver in tag `archive/packing-containers-20261016` at `2bdd3803f4ed8d1372124cff1289a9e70e715974`. The full historical methods are in `docs/status/container-engine-20261008.md`, `docs/status/container-profiling-20261008.md` and `docs/status/container-profiling-rounds7-8-20261008.md` there. For each source, stage its own binaries on the private guests. Use the driver only with a fresh private base and otherwise unused endpoints. The original sustained arguments were equivalent to

```sh
python3 scripts/ab_storage_engines.py --ssh-key "$LAB_KEY" --base "$PRIVATE_BASE" \
  --output "$RESULTS" --engines files containers --repeat 2 --seconds 30 --profile none
```

The gateway creates 256 files of 512 KiB with four workers. Run the read and durable 128 KiB overwrite phases for 30 seconds each, with 32 worker-disjoint hot files. Verify, restart, verify, delete test files and check allocation. For the short arm use zero seconds, which selects fixed steps. For the diagnostic rounds use containers alone, one repeat and 15 seconds. Use strace for round one and perf at 199 Hz for rounds two through eight. The round-one traced direct read and churn rates were 47.76 and 10.14 MiB/s. Keep traced rates separate. With profiling off, direct overwrite ranged from 22.68 to 22.69 MiB/s originally and 22.50 to 22.53 after six rounds. Stop the private group and check its mounts and listeners before any reuse.

The separate W114 simulator used an older `w90` path. It exercised four workers, 1 GiB containers, 64 KiB payloads plus 4 KiB checksum tails, 95% occupancy, batch 32 and equal reads and replacements. Two unprofiled 20-second samples per version gave mean rates of 16,165 operations/s originally and 21,504 after round five. See the same tag's `docs/status/bench-perf-five-rounds-20261008.md` for the generator and accounting changes. They do not establish a daemon gain.

## W100 on Intel, October 12–13

The separate two-host test ran two servers per host, 4 GiB per node, TCP with direct I/O, 64 FUSE workers, 20 ms idle GC, no command service, packing or expiry. The historical build was `9145b7a3c8cd3d1bd3bbb96ef02627ea620361ce`. The local gate receipt is under `2026-10-10/n-x20/artifacts/container-20261012/late9145b7a3-workers64-qualification`.

| Gate | Recorded result |
| --- | --- |
| Concurrent, seven clients × 216 cases | FAIL, 1,510 of 1,512 passed. Two deep-directory cases timed out. |
| Quiet core and peer | PASS, 432 of 432 core and 134 of 134 peer |
| Cold and lifecycle checks | PASS for hashes, tiny files, deletion and reclamation. Shared mmap skipped with ENODEV. |

Use the archived `docs/status/container-intel-sprint.md` deployment recipe on four fresh private roots with seven opposite-host mounts, original deadlines and 16 jobs per client. The normal gate was `python3 scripts/intel_container_qualification.py concurrent --client-max-threads 64 --run-id NEW_ID --base PRIVATE_BASE --output NEW_DIR`. Keep diagnostic profiling off. Earlier deep-step observation changed Python cleanup behavior, so its timings cannot replace normal results. Stop only private members and detach the test mounts.

## Recovering the October 14 pressure build

The method and figures are on devel in `docs/status/2026-10/intel-pressure-drain-20261014.md`. The historical `intel-pressure-drain-20261014/work.tar` identifies base `668ce344bf2cf983c4c494ba9b08b5a1514f2d93`. Of 28,593 file and link entries, four differed from this tree. All four matched the corresponding blobs in `843c1e2aeaa3e54691e9ac04edd0afdc40817275`. To recover its source, use the base tree and take `src/client/write.c`, `src/client/efs_fuse.c`, `tests/test_pressure_index.py` and `tests/test_pressure_background.py` from the latter commit. This recovers file contents. Tar order and headers were not verified as reproducible.
