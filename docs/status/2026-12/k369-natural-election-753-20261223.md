# K369 natural-election verification, December 23

**Mounted workload PASS, individual KV-wait timing NOTRUN.** Three seven-mount trials completed on stock devel `e3ce6ae8aba848e20eb4b5d9ec0f2320711715bf`. The observed maximum drain was 10.610 ms, and the retained member logs showed no read timeout or natural leader acquisition during the workloads. Stock telemetry lacks the diagnostic branch's individual KV mutex and reader-view wait records, so the series does not measure the K369 wait bound.

All 21 full POSIX suites and normal stops exited 0. The only reported errno was the expected `mmap()` skip on each mount, `ENODEV` (19). There were no unexpected caller errors or `reply-eio` log lines. The client ran on ORCD fcstor004 with members on fcstor005, fcstor010 and fcstor011. The earlier intel1 trials colocated the client and members. Member telemetry overflow limits the retained event counts and the sampled maxima.

See the [K341 companion page](k341-natural-election-753-20261223.md) for the per-run results, binary identifiers, reproduction command and retained paths. All host grants were released.
