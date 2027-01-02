R1 — Neither 45-minute run produced ENOMEM (963,751 files in A and 970,277 in B). Cleanup cost was NOTRUN because neither retry site fired.
R2 — With two leaders, 32 data and 32 status slots reached 3,533.19 creates/s, 27.49% above 32/2 and 13.81% below the same binary with one leader.
R3 — Throughput rose from 191.25 unlinks/s in one directory to 900.18 in 12. The median odd-lane apply wait rose from 1.320 to 4.066 ms, with the two groups spending 37.88% of wall time in host_apply combined at 12.
