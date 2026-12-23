# K369 natural-election verification, December 23

**NOTRUN.** Zero seven-mount trials started. No POSIX read, write, fsync or close result, caller errno, or observed drain maximum was collected. The candidate stock devel build `46c6abdc098a69d0cc48cd376e5d79028b056a2d` completed on fcstor004. Its shared cluster grant did not establish room or permission for seven mounts under the host's client rule. Astra has the host question in #753, reply 5103. All readiness and build holds were released.

See the [K341 companion page](k341-natural-election-753-20261223.md) for the tested-build provenance, proposed ORCD workload and command, and retained paths. Compare observed pump and drain maxima and caller outcomes across trials. The stock head has sampled maxima but lacks the diagnostic branch's individual KV mutex and reader-view waits. A stock rerun can report the drain maxima it observes and caller outcomes. It cannot resolve individual KV waits from those maxima.
