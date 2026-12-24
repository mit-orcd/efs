# D5 reference filesystem measurements

## IOR fsync writes

All 12 pairs completed on the physical client fstor007. Every pair had matching tracker hold snapshots at its start and end, so no repeats were triggered. Results are for this shared-host configuration.

| Reference filesystem | File per process | Shared file |
| --- | ---: | ---: |
| Local XFS | 13.38× (12.09–15.64×) | 1.92× (1.63–2.08×) |
| Site NFSv4.2 over RDMA | 7.32× (7.04–7.64×) | 1.15× (0.76–1.32×) |

Values are the median reference/E0 fsync-write throughput ratio and the minimum and maximum of three paired observations. The NFS shared-file ratio was below 1 in the first pair and above 1 in the next two.

## Configuration

- **E0** used stock `f3ef950d96c3d615e9942f61d5509883f5839c8d`, one FUSE client on fstor007, and TCP to three members on fcstor012, with one NVMe store per member. The cluster ID was `8b64b225e412d5af`.
- **XFS** was on fstor007, source `/dev/xi_dev00` at `/data1`, with `rw,noatime,nodiratime,attr2,inode64,logbufs=8,logbsize=64k,sunit=32,swidth=384,noquota`.
- **NFS** used `fstor004.ib:/` at `/orcd/scratch/orcd/001`, with `rw,relatime,vers=4.2,rsize=1048576,wsize=1048576,namlen=255,hard,proto=rdma,port=20049,timeo=600,retrans=2,sec=sys,clientaddr=172.16.4.150,local_lock=none,addr=172.16.4.124`. Its server and transport differ from E0, so the ratio describes the site configurations tested.

IOR 4.0.0 ran with Open MPI 5.0.11rc1. All 16 ranks were mapped and bound to physical cores on fstor007. Each arm used a fresh target, POSIX buffered I/O, one 16 MiB segment per rank, 1 MiB transfers, and 256 MiB total. IOR flags were `-a POSIX -b 16m -t 1m -s 1 -i 1 -w -r -e -k --warningAsErrors`, plus `-F` for file per process. Each layout ran in AB, BA, AB order, with A as E0 and B as the reference. The write included fsync. Reads followed the writes immediately, with cache state uncontrolled on all arms. Only writes were used for ratios.

## Paired observations

Throughput is in MiB/s. The last column is the reference/E0 write ratio.

| Reference | Layout | Pair | Order | E0 fsync write | Reference fsync write | E0 read, cache state not controlled | Reference read, cache state not controlled | Write ratio |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| XFS | File per process | 1 | AB | 513.69 | 8032.66 | 1172.44 | 104145.67 | 15.6372× |
| XFS | File per process | 2 | BA | 549.36 | 7350.62 | 1155.26 | 81171.89 | 13.3803× |
| XFS | File per process | 3 | AB | 523.41 | 6326.92 | 1037.53 | 94786.53 | 12.0879× |
| XFS | Shared file | 1 | AB | 478.54 | 919.30 | 1347.12 | 107331.25 | 1.9211× |
| XFS | Shared file | 2 | BA | 476.77 | 991.27 | 1370.45 | 83010.58 | 2.0791× |
| XFS | Shared file | 3 | AB | 494.05 | 803.87 | 1395.77 | 85387.02 | 1.6271× |
| NFS | File per process | 1 | AB | 509.72 | 3894.36 | 613.01 | 8591.79 | 7.6402× |
| NFS | File per process | 2 | BA | 538.06 | 3939.98 | 1225.27 | 10023.92 | 7.3226× |
| NFS | File per process | 3 | AB | 550.11 | 3871.70 | 1179.19 | 8924.57 | 7.0380× |
| NFS | Shared file | 1 | AB | 440.42 | 332.84 | 1403.72 | 1576.67 | 0.7557× |
| NFS | Shared file | 2 | BA | 503.09 | 580.48 | 1382.35 | 1549.08 | 1.1538× |
| NFS | Shared file | 3 | AB | 478.19 | 629.60 | 1400.06 | 1577.28 | 1.3166× |

## Retained evidence

The D5 client drained and unmounted with `scripts/client.sh stop` and its original screen TMPDIR. Both D5 tracker holds were released, and the tracker returned no holds for this session. The E0 servers stayed running.

- XFS payloads at `/data1/efs/runs/d5-805-a` on fstor007.
- NFS payloads at `/home/erbmi1/orcd/scratch/efs/d5-805-a/nfs` on fstor007.
- E0 payloads in the `d5-805-a` directory of the E0 default export.
- Host logs at `/home/erbmi1/orcd/scratch/efs/d5-805-a/evidence` on fstor007. Local copies of the 24 IOR logs, hold snapshots, and preflight are in the session's `work/` directory.
- Tracker #805 replies #5663, #5681, #5683 and #5687 record preflight, startup recovery, results and verification.

A launcher log-name collision stopped setup after the client mounted. The run resumed on that verified mount with no restart, before any measured arm. Some MPI starts printed PMIx compression advisories and completed successfully.

## IOR write timings by arm

IOR reports elapsed write total and close phase separately. The write used fsync, and close time includes work beyond fsync. Per-phase maxima can occur on different ranks and are not additive.

| Pair | E0 write total (s) | E0 close (s) | Reference write total (s) | Reference close (s) |
| --- | ---: | ---: | ---: | ---: |
| xfs-fpp-1-1 | 0.498358 | 0.206619 | 0.031870 | 0.005722 |
| xfs-fpp-2-1 | 0.465998 | 0.233423 | 0.034827 | 0.004397 |
| xfs-fpp-3-1 | 0.489098 | 0.313261 | 0.040462 | 0.000253 |
| xfs-shared-1-1 | 0.534956 | 0.149324 | 0.278472 | 0.107382 |
| xfs-shared-2-1 | 0.536942 | 0.284043 | 0.258254 | 0.122724 |
| xfs-shared-3-1 | 0.518163 | 0.143282 | 0.318461 | 0.169830 |
| nfs-fpp-1-1 | 0.502233 | 0.339791 | 0.065736 | 0.020369 |
| nfs-fpp-2-1 | 0.475786 | 0.356360 | 0.064975 | 0.018473 |
| nfs-fpp-3-1 | 0.465359 | 0.325128 | 0.066121 | 0.018577 |
| nfs-shared-1-1 | 0.581265 | 0.177730 | 0.769132 | 0.000211 |
| nfs-shared-2-1 | 0.508855 | 0.082708 | 0.441014 | 0.000142 |
| nfs-shared-3-1 | 0.535348 | 0.155493 | 0.406608 | 0.000134 |

## Mdtest create, stat and read

Both reference filesystems used the same client, paths, backing filesystems, and E0 configuration described above. Mdtest 4.0.0 ran with Open MPI 5.0.11rc1. Shapes used 1, 8 or 48 ranks pinned to distinct physical cores and 64 ranks pinned to distinct hardware threads. Each rank handled 64 files, distributed over 1 or 64 file-bearing directories, with 0-byte or 4096-byte payloads. I/O ran through POSIX with the D4 phase selection, excluding remove. A 4 KiB create includes the write. Reads were measured only for 4 KiB files.

All 96 pairs completed, with matching start and end hold snapshots and no triggered repeats. Each reference and E0 shape ran back to back in AB, BA, AB order, with A as E0 and B as the reference. Tracker holds were recorded at each pair boundary. The table shows the median reference/E0 operation rate ratio, min–max, and count of accepted pairs. File sizes and counts were checked against exact retained path manifests. Remove, readdir and rename are **NOTRUN**.

| Reference | Ranks | Directories | Bytes per file | Create ratio | Stat ratio | Read ratio |
| --- | ---: | ---: | ---: | --- | --- | --- |
| XFS | 1 | 1 | 0 | 177.69× (172.65–181.18, n=3) | 459.39× (433.32–466.66, n=3) | NOTRUN |
| XFS | 1 | 1 | 4096 | 203.07× (147.66–205.45, n=3) | 464.26× (295.29–470.86, n=3) | 735.85× (505.39–841.09, n=3) |
| XFS | 1 | 64 | 0 | 305.63× (292.75–313.13, n=3) | 410.68× (401.90–431.46, n=3) | NOTRUN |
| XFS | 1 | 64 | 4096 | 261.91× (176.95–384.88, n=3) | 281.34× (259.29–574.79, n=3) | 466.63× (446.66–845.19, n=3) |
| XFS | 8 | 1 | 0 | 144.35× (135.98–148.68, n=3) | 585.33× (369.01–585.88, n=3) | NOTRUN |
| XFS | 8 | 1 | 4096 | 148.24× (144.59–157.51, n=3) | 439.06× (365.69–580.20, n=3) | 970.86× (913.07–1029.95, n=3) |
| XFS | 8 | 64 | 0 | 117.50× (107.45–118.81, n=3) | 448.03× (406.08–662.05, n=3) | NOTRUN |
| XFS | 8 | 64 | 4096 | 176.43× (139.19–199.14, n=3) | 326.46× (302.44–348.71, n=3) | 803.09× (759.33–813.65, n=3) |
| XFS | 48 | 1 | 0 | 101.91× (94.55–111.46, n=3) | 692.79× (629.93–790.77, n=3) | NOTRUN |
| XFS | 48 | 1 | 4096 | 113.32× (111.43–117.02, n=3) | 724.80× (662.86–733.22, n=3) | 2367.44× (2323.08–2970.17, n=3) |
| XFS | 48 | 64 | 0 | 264.69× (249.25–273.74, n=3) | 665.89× (591.85–889.07, n=3) | NOTRUN |
| XFS | 48 | 64 | 4096 | 275.06× (269.60–278.10, n=3) | 746.77× (647.57–912.40, n=3) | 2314.21× (2025.66–2337.51, n=3) |
| XFS | 64 | 1 | 0 | 111.65× (109.80–112.60, n=3) | 1069.22× (591.23–1078.88, n=3) | NOTRUN |
| XFS | 64 | 1 | 4096 | 103.33× (89.07–118.65, n=3) | 656.64× (632.61–954.01, n=3) | 2393.11× (2312.37–2540.61, n=3) |
| XFS | 64 | 64 | 0 | 259.98× (92.54–273.23, n=3) | 695.93× (432.27–890.48, n=3) | NOTRUN |
| XFS | 64 | 64 | 4096 | 310.87× (233.75–318.61, n=3) | 568.63× (288.47–730.24, n=3) | 2359.50× (2121.35–2463.18, n=3) |
| NFS | 1 | 1 | 0 | 6.92× (6.58–7.23, n=3) | 77.06× (74.49–78.62, n=3) | NOTRUN |
| NFS | 1 | 1 | 4096 | 8.10× (7.75–8.35, n=3) | 73.88× (72.86–81.40, n=3) | 15.86× (14.40–15.99, n=3) |
| NFS | 1 | 64 | 0 | 7.79× (7.58–8.32, n=3) | 76.12× (75.19–76.94, n=3) | NOTRUN |
| NFS | 1 | 64 | 4096 | 7.01× (6.79–7.36, n=3) | 71.06× (70.67–73.71, n=3) | 14.35× (13.89–14.72, n=3) |
| NFS | 8 | 1 | 0 | 8.64× (7.61–8.66, n=3) | 57.83× (57.66–61.88, n=3) | NOTRUN |
| NFS | 8 | 1 | 4096 | 8.67× (7.93–9.41, n=3) | 55.62× (51.11–59.51, n=3) | 22.99× (21.73–23.04, n=3) |
| NFS | 8 | 64 | 0 | 9.66× (9.49–9.90, n=3) | 55.42× (54.34–56.77, n=3) | NOTRUN |
| NFS | 8 | 64 | 4096 | 9.97× (9.71–10.26, n=3) | 58.14× (57.20–63.57, n=3) | 22.45× (20.03–23.93, n=3) |
| NFS | 48 | 1 | 0 | 8.34× (8.28–8.90, n=3) | 28.42× (20.06–28.53, n=3) | NOTRUN |
| NFS | 48 | 1 | 4096 | 8.47× (8.30–8.50, n=3) | 25.23× (18.12–25.93, n=3) | 16.02× (14.61–16.53, n=3) |
| NFS | 48 | 64 | 0 | 14.17× (13.91–14.55, n=3) | 29.36× (27.90–30.01, n=3) | NOTRUN |
| NFS | 48 | 64 | 4096 | 10.27× (10.19–10.80, n=3) | 28.52× (26.58–36.98, n=3) | 15.60× (14.62–16.10, n=3) |
| NFS | 64 | 1 | 0 | 8.47× (8.42–8.52, n=3) | 25.33× (23.78–26.20, n=3) | NOTRUN |
| NFS | 64 | 1 | 4096 | 8.61× (8.55–9.35, n=3) | 27.40× (25.36–30.57, n=3) | 14.95× (14.32–15.29, n=3) |
| NFS | 64 | 64 | 0 | 15.32× (13.99–16.29, n=3) | 36.49× (33.19–39.59, n=3) | NOTRUN |
| NFS | 64 | 64 | 4096 | 9.98× (9.27–10.44, n=3) | 39.41× (37.89–40.41, n=3) | 13.89× (13.13–15.19, n=3) |

- Retained files in verified arm manifests: {'efs': 185856, 'nfs': 92928, 'xfs': 92928}
- Measured phase rows: 240
- Affected phase rows: 0

Mdtest payloads and manifests remain in the D5 namespaces above. Each manifest under `/home/erbmi1/orcd/scratch/efs/d5-805-a/evidence` names the paths and payload sizes for one timed arm. Raw rate logs, exact per-arm manifests and tracker hold snapshots are retained in the local D5 session work directory. The NFS figures describe this site deployment, with its own server and RDMA path.

The D5 client drained and unmounted after mdtest using the same screen TMPDIR for the stop command. E0 remained healthy with three members up, full protection, and 28,318,445,568 bytes available per member. Both D5 holds were released. All measured files remain in place pending the owner's decision on the remove phase.
