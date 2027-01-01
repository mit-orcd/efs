M1 — Cross-directory rename gained the least at 24 threads (1.04×), followed by 4 KiB reads (3.76×) and rmdir (6.28×). Some worker requests lacked a FUSE ID for attribution.
M2 — From 1,000 to 1,000,000 names, create rate fell 45.7% and unlink rate fell 80.9%. I resumed on the same stores after a logging error without repeating a cell.
M3 — Per-file cost dominated through 64 KiB, and bytes mattered by 1 MiB. All 45,298 SHA-256 checks matched.
M4 — One leader peaked at 4,942 creates/s with eight mounts and two leaders at 2,682 with four. Member 1 averaged 279.14% CPU, including a partial idle interval.
M5 — Creates/s fell 21.6% with 24 stat errors and gaps in writer activity. The counters imply 2,110,370 files. Recount and post-restart Raft agreement NOTRUN — my 15-second status check timed out.
