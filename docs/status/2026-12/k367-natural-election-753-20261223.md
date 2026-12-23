# K367 natural-election verification, December 23

**NOTRUN.** Zero mounted trials started, so there is no election count per run, old-leader drain measurement, or POSIX result. The K342 predecessor on intel1 observed six elections in about 111 trials, each beside a 0.73 to 2.52 s old-leader drain pass. The proposed ORCD rerun uses the stock devel candidate `46c6abdc098a69d0cc48cd376e5d79028b056a2d` and the same seven-mount workload on different hardware.

The launch awaits a mount grant consistent with the tracker rules. The shared fcstor004 grant listed three active holders and the host's client rule requires a plain client checkout. Astra has the host question in #753, reply 5103. All readiness and build holds were released.

See the [K341 companion page](k341-natural-election-753-20261223.md) for the candidate digests, build result, retained paths and reproduction command. For each trial, count distinct group and term leader acquisitions in the window after intentional split placement and before member shutdown. Report the number of bounded member logs, any telemetry gaps, and the old leader's drain pass if the logs identify it. A sample of the largest per-member drain without hold timestamps does not establish the drain that preceded an election.
