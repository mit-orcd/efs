# K386 multi8 wrapper exit handling · tracker 352

Offline PASS on 32adfb1e4a41e1a88a18cd533771c32e8bf0303a.
Base 164e82ee9f16118315dde659b02fdcb7b23ae99d with regression alone
936bc9fa58966c6dc7fec029223918af1d0ccd76 reproduced two false successes.
The first parallel child exited 7 or the solo child exited 11 while printing
successful checks. Both times the original wrapper returned 0.

From scripts/evidence/k386 at the regression revision run

    python3 -B test_eight.py ParallelWrapper.test_early ParallelWrapper.test_solo

Both assertions should fail there. At the fixed revision run

    sh -n eight.sh
    python3 -B test_eight.py -v

macOS 27.2.1 arm64, system sh and awk, Python 3.15.2, no build.
Syntax passed and 8/8 cases passed. Each invokes eight concurrent stand-ins
then a solo stand-in in a private temporary tree with a 20-second test bound.
Only all-green returns zero. Early, multiple and solo failures, empty output,
NOTRUN, truncated checks and failed replica text return one. Each case checks
all nine exit files and captured outputs including solo stderr where emitted.
Temporary directories are automatically removed. No raw captures retained.

The wrapper records c1 through c8 and solo in .out and .rc files under the
work directory. Use a fresh directory per invocation. It expects one passing
timing, content and replica line per child from the current check mode.
This verifies exit propagation and report shape only. The real writer,
cluster, mounts, storage, transport, durability, timing and Linux integration
gates were NOTRUN. No historical run verdict changes.
