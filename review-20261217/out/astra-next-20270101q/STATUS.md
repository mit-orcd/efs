Q1 — At ENOMEM, 17,452 of 17,454 linked records were eligible in the first scan. The 64 MiB write triggered three trims and left 81.
Q2 — Four mounts gave 2,772.79, 2,837.06 and 2,817.45 creates/s with 32, 64 and 128 slots. MIRROR acquisition fell from 37.516 to 0.001 ms.
Q3 — Throughput rose from 187.32 unlinks/s with one directory to 794.80 with 12 (4.24×). The final apply wait grew most, by 3.5215 ms.
