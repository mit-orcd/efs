# grok-7 #652: CLI drive baseline and read cells, and the stored-data rerun (Dec 18)

Historical record written by Grok on December 28, 2026 from kept run data; not rerun. Source: grok-7's own posts kept on the Mac under
`/Users/mike/grok7-cli/` (removed after this page was committed) (posts/652.txt, posts/652b.txt, stored-rerun/posts/*.txt). Board #652.
Belongs to K339 (one-writer throughput) and K263 (read side). Raw data: `grok7-cli/vm-aefs-archive/` (removed after this page was committed),
`grok7-cli/fcstor-drive/` (removed after this page was committed), `grok7-cli/fcstor-cells/` (removed after this page was committed), `grok7-cli/stored-rerun/` (removed after this page was committed), and the host copies
under `grok7-cli/copied-from-host/*/tmp/efs/grok7-stored/` (removed after this page was committed) and `grok7-c3269/` (removed after this page was committed).

What is already committed: K263 records only the stored-data read rates ("about 1,750 MiB/s over TCP and
2,400 to 2,480 over RDMA, against 3,014 MiB/s for one drive"). The drive baselines, the write rates, the
zero-file withdrawal and the reader-program correction are not in efs. The later Astra baseline
(`docs/status/2026-12/k339-physical-drive-baseline.md`, Dec 22, board #689) is a different run.

## 1. First baseline, CLI-DRIVE-BASELINE and #3071 read cells (posts/652.txt)

Method: client fcstor003, servers fcstor010-012 (KIOXIA KCD6XLUL7T68, /data1/01 NVMe XFS each), plain
devel 1c52ade33. dd bs=1M, 8 GiB, 5 reps; read cells 512 MiB per arm, fresh mount per read, 3 reps.
All verified, 0 member I/O errors. Rates are from the plain efs-fuse; diag binaries gave only GET counts.

| Arm | Write MiB/s median [min,max] | Read MiB/s median [min,max] |
| --- | ---: | ---: |
| drive, 1 store, O_DIRECT | 3801.8 [3507.0,3849.4] | 3035.1 [2758.9,3046.6] |
| drive, 3 stores at once (sum) | 10815.3 [10574.8,11551.6] | 8686.5 [8220.0,9039.0] |
| EFS dd via mount, TCP | 613.3 [602.1,662.0] (5.4 CPU s/GiB) | 2451.8 [2349.7,2697.0] (0.45) |
| EFS dd via mount, RDMA | 649.1 [645.4,700.6] (4.0) | 2449.8 [2426.0,2469.4] (0.48) |

Read cells, plain MiB/s median [min,max]: TCP 128KiB x1 459.0, x8 1379.4; TCP 1MiB x1 692.7, x8 2033.6;
RDMA 128KiB x1 489.4, x8 1403.7; RDMA 1MiB x1 733.6, x8 2470.0.

Withdrawn later (posts/652b.txt and stored-rerun/posts/652-cells-correction.txt):
- The dd file was written with `dd if=/dev/zero`. An all-zero chunk is never stored, so the members
  served 0 GET bytes during all 10 dd reads. The 2450 MiB/s dd read is not a read-from-members figure.
- The #3071 cell rates were limited by the cell reader (os.readv plus a Python sha256 per block), not by
  EFS, so they are withdrawn as EFS read rates. The diag GET counts and in-flight figures stand.

## 2. Stored-data baseline rerun (stored-rerun/posts/652-baseline.txt, #3111 items 1-2)

Method: client fcstor004, servers fcstor007-009 (physical), plain devel 1c52ade33, plain efs-fuse
f34f3ae97ffd. One 8 GiB random source file (sha256 2e67e8c9...), copied to each server drive with matching
sha256. Drive baseline with the same bytes, O_DIRECT. EFS dd bs=1M 8 GiB, conv=fsync (final fsync inside
the timed span); reads of the stored seed file, fresh mount per read. Median [min,max] of 5 reps.

| Arm | Write MiB/s | Read MiB/s |
| --- | ---: | ---: |
| drive, one store | 3238.3 [2949.0,3414.0] | 3013.9 [2658.3,3612.1] |
| drive, three stores at once (sum) | 9700.3 [8998.8,9996.4] | 9041.0 [8486.4,9574.5] |
| EFS TCP | 626.2 [601.0,644.9] (5.58 CPU s/GiB) | 1751.3 [1740.8,1779.4] (1.47 CPU s/GiB) |
| EFS RDMA | 498.1 [452.8,538.6] (4.25 CPU s/GiB) | 2390.2 [2317.8,2460.5] (1.25 CPU s/GiB) |

- Writes stored 12 GiB in total, 4 GiB on each member (1.5x the file, 2+1). Reads fetched 1.000x the file
  per timed dd read; the 2.000x GET count came from the runner's second verify pass in the same mount
  (652-3143-answers.txt). Every read sha256 equalled the source.
- 64 MiB slices: steady slices (5th on) median 1759.3 [1715.5,1766.6] TCP and 2483.0 [2474.4,2616.9] RDMA.
- Reader check, same hosts, 3 reps, 8 GiB: dd 1730.9/1754.6/1727.7 TCP and 2534.6/2501.4/2481.3 RDMA;
  cell reader 689.1/684.8/690.9 TCP and 792.4/798.5/809.3 RDMA.
- Plain largest-piece arm, 5 reps: LP TCP write 569.1 [558.9,589.4] vs plain 626.2 (-9%); LP RDMA write
  412.2 [396.6,417.5] vs plain 498.1 (-17%). LP reads 1736.4 TCP, 2356.4 RDMA.
- Later window: plain writes ran TCP 480-571 and RDMA 535-566 MiB/s, so the RDMA 498 vs TCP 626 gap did
  not repeat; cause not established (652-3143-answers.txt).
