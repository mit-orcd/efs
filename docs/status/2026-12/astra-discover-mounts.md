# Astra D7 — client cost per mount

Measured on 23 December 2026 using shared client host `fstor007` and the existing E0 cluster on shared member host `fcstor012`. E0 ran TCP, three members and one drive per member in slots 02, 03 and 07. The pinned build was stock `f3ef950d96c3d615e9942f61d5509883f5839c8d` with private libfuse 3.18.3. D7 made no E0 service or configuration changes. Tracker #800 authorized the run under #5629 and granted clearance for the corrected harness under #5638, following the request in #5636. Both cluster grants were present at every measured round boundary.

Three rounds used IDs r2–r4. Each started a fresh mount, sampled 30 seconds of idle, wrote and read a fresh 1 GiB file, then added 11 fresh mounts and sampled 30 seconds of idle at 12 with the loaded mount still present. Python `open(..., 'xb')` used exclusive creation (`O_CREAT | O_EXCL`). The workload wrote 1,024 random 1 MiB blocks, flushed the Python buffer and called `fsync`, then reopened the same file and read to EOF. The read immediately followed the write and may have used caches. Each call sequence completed successfully and the readback CRC32 matched the written CRC32. The workload wall times include random generation or checksum work. **Shared host, not a rate.**

Client memory is the sum across the mounts listed for the phase. Summed RSS can count shared pages more than once. `VmSize` is virtual memory and `VmRSS` is resident memory. CPU values are summed user+system CPU seconds from `/proc/PID/stat`, with one-second samples and phase boundary deltas. Member values align one-second server snapshots to client samples by host wall clock. Start and post-stop use the first snapshot at or after the client marker. Other phases use the nearest snapshot. The alignment column gives the largest observed timestamp separation for the round. The per-member connection counts are all established TCP sockets on the corresponding E0 listen port. The parenthesized counts are the subset with the fstor007 peer address and can include other traffic from that host. These are observed counts on the standing service.

| Round | Bytes written | Bytes read | CRC32 | Write seconds | Read seconds | Max alignment gap, seconds |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| r2 | 1,073,741,824 | 1,073,741,824 | `6d14aa24` | 4.418 | 2.003 | 0.700 |
| r3 | 1,073,741,824 | 1,073,741,824 | `2ac802ed` | 4.518 | 2.217 | 0.916 |
| r4 | 1,073,741,824 | 1,073,741,824 | `20b6cc42` | 4.768 | 2.067 | 0.503 |

Across the three rounds, one idle mount used 5036–5080 KiB RSS. Twelve idle mounts used 254880–255228 KiB total. During the 1 GiB write the single client used 5180–111564 KiB RSS, and during readback it used 106652–199416 KiB.
Client CPU seconds per round were 0.00–0.01 at one idle mount and 0.01–0.03 at 12. They were 2.62–2.73 during the write and 2.01–2.26 during readback.

### Round r2

| Phase | Mounts | Client RSS KiB | Client VmSize KiB | Client CPU seconds | Member RSS KiB, 02 / 03 / 07 | TCP established (fstor007 subset), 02 / 03 / 07 |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| pre-mount | 0 | 0 | 0 | — | 125704 / 78968 / 84624 | 6 (0) / 6 (0) / 6 (0) |
| start | 1 | 5036 | 281696 | — | 125904 / 79056 / 84664 | 7 (1) / 6 (0) / 6 (0) |
| idle-1 | 1 | 5036–5052 | 281696–347232 | 0.01 | 125444–127880 / 78968–82460 / 83972–92168 | 6–8 (0–1) / 6–7 (0–1) / 6–8 (0–1) |
| write | 1 | 5180–111564 | 347232–1156992 | 2.73 | 130960–141488 / 82700–88736 / 88232–94848 | 69–82 (34–40) / 37–43 (31–37) / 40–50 (29–38) |
| after-write | 1 | 113408 | 1181492 | — | 141488 / 88184 / 94340 | 82 (40) / 43 (37) / 50 (38) |
| read | 1 | 113408–198892 | 1181492–1760332 | 2.01 | 141488–143356 / 88184–91020 / 94340–96864 | 82 (40) / 43 (37) / 50 (38) |
| after-read | 1 | 199232 | 1760332 | — | 143408 / 91024 / 97092 | 82 (40) / 43 (37) / 50 (38) |
| idle-12 | 12 | 254880–254976 | 5317740–5579884 | 0.01 | 103728–144196 / 84160–91428 / 88984–97596 | 19–93 (12–51) / 18–54 (12–48) / 25–61 (18–49) |
| end | 12 | 254976 | 5579884 | — | 105092 / 86904 / 91208 | 19 (12) / 18 (12) / 19 (12) |
| post-stop | 0 | 0 | 0 | — | 99324 / 86640 / 90944 | 11 (0) / 6 (0) / 7 (0) |

### Round r3

| Phase | Mounts | Client RSS KiB | Client VmSize KiB | Client CPU seconds | Member RSS KiB, 02 / 03 / 07 | TCP established (fstor007 subset), 02 / 03 / 07 |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| pre-mount | 0 | 0 | 0 | — | 99064 / 80448 / 84788 | 12 (1) / 6 (0) / 7 (0) |
| start | 1 | 5060 | 281696 | — | 99160 / 80452 / 84792 | 12 (1) / 6 (0) / 7 (0) |
| idle-1 | 1 | 5060–5080 | 281696–347232 | 0.00 | 98952–99416 / 80304–80584 / 83612–84888 | 7–12 (1) / 6–7 (0–1) / 7–8 (0–1) |
| write | 1 | 5208–103860 | 347232–1156556 | 2.62 | 104380–110420 / 84028–86396 / 88652–91504 | 62–66 (40) / 40–41 (34–35) / 46–49 (35–38) |
| after-write | 1 | 106652 | 1181564 | — | 111188 / 81020 / 86472 | 66 (40) / 41 (35) / 49 (38) |
| read | 1 | 106652–199156 | 1181564–1760332 | 2.15 | 111188–114492 / 81020–91272 / 86472–96364 | 66–67 (40) / 41 (35) / 49–50 (38) |
| after-read | 1 | 199156 | 1760332 | — | 114492 / 91272 / 96364 | 67 (40) / 41 (35) / 50 (38) |
| idle-12 | 12 | 254896–254976 | 5317740–5579884 | 0.02 | 99084–115640 / 78900–87844 / 82960–92984 | 22–78 (13–51) / 18–52 (12–46) / 27–61 (18–49) |
| end | 12 | 254976 | 5579884 | — | 99172 / 78916 / 83764 | 22 (13) / 18 (12) / 21 (12) |
| post-stop | 0 | 0 | 0 | — | 98432 / 78408 / 83316 | 12 (0) / 6 (0) / 7 (0) |

### Round r4

| Phase | Mounts | Client RSS KiB | Client VmSize KiB | Client CPU seconds | Member RSS KiB, 02 / 03 / 07 | TCP established (fstor007 subset), 02 / 03 / 07 |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| pre-mount | 0 | 0 | 0 | — | 94528 / 77672 / 81936 | 13 (1) / 6 (0) / 7 (0) |
| start | 1 | 5052 | 281696 | — | 94528 / 77672 / 81936 | 13 (1) / 6 (0) / 7 (0) |
| idle-1 | 1 | 5052–5072 | 281696–347232 | 0.00 | 94264–97404 / 77584–81592 / 80892–84992 | 8–13 (1) / 6–7 (0–1) / 7–8 (0–1) |
| write | 1 | 5200–104160 | 347232–1156084 | 2.67 | 94544–109164 / 77800–84796 / 82340–89504 | 8–75 (1–38) / 7–43 (1–37) / 8–49 (1–38) |
| after-write | 1 | 108076 | 1181188 | — | 100420 / 88148 / 92080 | 77 (38) / 43 (37) / 49 (38) |
| read | 1 | 108076–199416 | 1181188–1759956 | 2.26 | 100420–101120 / 88148–88180 / 92080–92416 | 77–78 (38–39) / 43 (37) / 49 (38) |
| after-read | 1 | 199416 | 1759956 | — | 101120 / 88180 / 92416 | 78 (39) / 43 (37) / 49 (38) |
| idle-12 | 12 | 255156–255228 | 5317364–5579508 | 0.03 | 96380–102268 / 80016–83816 / 84232–88388 | 20–88 (13–49) / 18–54 (12–48) / 25–60 (18–49) |
| end | 12 | 255228 | 5579508 | — | 96540 / 83556 / 87160 | 20 (13) / 18 (12) / 19 (12) |
| post-stop | 0 | 0 | 0 | — | 95700 / 76180 / 80816 | 12 (0) / 6 (0) / 7 (0) |

### Kept evidence

- `/home/erbmi1/orcd/scratch/efs/astra-d7` holds the original and corrected harness, mount logs, member snapshots, round logs and exit markers.
- `/home/erbmi1/efs/astra-d7-tmp` holds the per-mount TMPDIRs. Each recorded stop used its matching path with `scripts/client.sh stop`.
- `/data1/efs/mounts/astra-d7` holds the unmounted mountpoint directories. `/data1/efs/runs/astra-d7/local` is the reserved local directory.
- E0 files `/d7/round-2.bin`, `/d7/round-3.bin`, and `/d7/round-4.bin` are retained.
- Attempt r1 is preserved separately in `round-1.log`, `member-1.log` and the r1 mount logs. It reached one-mount idle, then host `dd` rejected `oflag=excl` before data transfer. It contributes no result above. The mount stopped cleanly.
- 96 mounts were outside the released scope.
