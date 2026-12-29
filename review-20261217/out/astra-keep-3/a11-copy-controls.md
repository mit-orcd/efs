# Alpha 1.1 copy and mixed I/O, December 18

The combination helped simultaneous reads and overwrites but slowed
copies. The copy penalty occurred on both halves of a 128 KiB chunk.
The measurements do not isolate the resource behind it.

## K365 and K401 matrix

Use the fcstor004 client and private 2+1 members on fcstor011 through
fcstor013. Build `726b3f233cc21228e7f8fa3ff27774fadfc81d08` with
libfuse 3.18.3. Compare plain, the round 7 per-open read cursor (A),
early publication restricted to completing writes of at least 16 KiB
(Gate16), and both changes. For each transport run five alternating
rounds of each build with 1 GiB files and 64 KiB calls. Copy between
files, then test simultaneous same-file overwrite and read separately.
Check old-or-new data for the mixed case. Check EOF and bytes independently.

| Job | Plain GiB/s | A | Gate16 | Both | Median paired gain |
| --- | ---: | ---: | ---: | ---: | ---: |
| RDMA copy | 0.090 | 0.117 | 0.064 | 0.070 | −21.9% |
| RDMA mixed | 0.130 | 0.157 | 0.193 | 0.288 | +116.7% |
| TCP copy | 0.111 | 0.154 | 0.072 | 0.092 | −17.5% |
| TCP mixed | 0.112 | 0.146 | 0.148 | 0.240 | +112.7% |

All 80 arms passed. Three GET errors in the first fixture remain
unexplained. In the five-round eight-writer 4 KiB repeat all 144 file
checks passed. Gate16 (+2.54%) and largest-piece (+0.65%) were inside
plain spread.

## TCP copy controls

Use the same members and client with `7255fc82bc37` clients and
`726b3f233cc2` daemons. Apply the K365 alternatives separately to
plain. For #637 compare same-mount copy, split-mount copy and writer
alone, with the four variants. All 60 uninstrumented arms passed.
An auxiliary wait probe stalled and a subsequent destination lookup
returned EIO after 30,002 ms. That destination was never verified.

For #642 compare 16, 64 and 128 KiB requests, time individual pwrite
calls, divide 64 KiB calls by chunk half and compare with sum-only
controls. Verify source, destination and EOF. All 55 arms passed and
member I/O error counters did not increase.

| 64 KiB TCP copy | First-half excess s | Second-half excess s | Settled PUTs/GiB |
| --- | ---: | ---: | ---: |
| Plain | reference | reference | 24,576 |
| Largest piece | 2.410 | 0.934 | 24,699 |
| Ungated | 2.651 | 0.918 | 24,696 |

Plain p95 was 62 µs. Both candidates reached about 2.94 ms. Largest
piece changed copy speed by −37.3%, −37.2% and +1.5% at the three
sizes in order. Writer-only at 64 KiB improved 227.4% for largest and
259.1% for ungated. Use settled counters. Early samples missed batched
updates on some connections.

The saved checksum worker directory is
`2026-12-18/you-are-sol-csum-assigned-a11/work`. Use
`a11-combined-matrix/a11_combined_build.sh`, the two diffs and
Gate16 generator in `a11-combined`, and the largest variant from
`scripts/evidence/a11_proof_write/variants.py` at `da5f3a16018c`.
For #642 use `a11-copy-calls/build.sh`, `a11_copy_per_call.c`,
`fixture.sh`, `runner.py`, `analyze.py` and `effects.py`. Collect
logs before stopping private processes. Avoid the historical launcher
mode that deletes its store.
