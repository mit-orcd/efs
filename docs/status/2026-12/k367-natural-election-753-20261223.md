# K367 natural-election verification, December 23

**Mounted workload PASS, old-leader drain at an election NOTRUN.** In three completed trials on stock devel `e3ce6ae8aba848e20eb4b5d9ec0f2320711715bf`, the retained logs showed zero natural leader acquisitions in group 0 and zero in group 2 in each workload window. The maximum sampled drain across the three trials was 10.610 ms. The series did not yield an observed natural election with an old-leader pass to measure.

K342's comparison on intel1 observed six elections across about 111 trials, each beside an old-leader drain of 0.73 to 2.52 s. Here the seven mounts ran on ORCD fcstor004 and three remote members ran on fcstor005, fcstor010 and fcstor011. Three trials covered one rotation of split leader placements. The smaller series, changed topology, and dropped telemetry limit comparison to the retained observations.

All 21 POSIX suites and normal stops exited 0. The suite recorded the expected unsupported-mmap skip as `ENODEV` (19) on each mount. It reported no unexpected caller errno, and member logs showed no read-timeout line. See the [K341 companion page](k341-natural-election-753-20261223.md) for the per-run results, binary identifiers, reproduction command and retained paths. All host grants were released.
