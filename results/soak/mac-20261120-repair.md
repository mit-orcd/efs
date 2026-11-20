# Mac deleting-soak repair: harness groundwork

Gate: original Mac 24-hour functional/deletion soak. Overall verdict remains
FAIL (19 observed workload failures); product fixes and replacement continuous
run are NOTRUN. This page records harness changes, not a qualification pass.

Original tested source: fadaf1bc80103b4dbd2712e5a2304ba238e13cc7.
Repair base: 02c3c2f02 (devel), separate branch codex/mac-soak-repair-20261120.
No new EFS binary has been built or deployed by these changes. Exact original
binary hashes and original start/end are in the compact local run.json and
binaries.json under /Users/mike/Documents/Codex/efs-soak-20261119.

Environment: three existing Fedora 42 ARM64 Tart VMs, about 2 GiB RAM each;
TCP, direct fragment I/O, three members, 2 GiB per-daemon quota. Two client
VMs, two FUSE mounts each, four workers each, 100 fixed reused slots per VM,
256 KiB payload, six profiles, 45 s child deadline. POSIX serial suite every
80 minutes, original per-case limits, 1200 s outer limit. Successful and failed
transactions clean their fixed names. No raw payload is retained here.

## Changes and checks

`scripts/soak/workload.py` derives from the original error-observed harness.
RetryTracker counts the exact seed/slot/profile retry once and clears it on
completion; future reuse of a failed slot no longer increments a misleading
reproduction count. An in-workload retry is explicitly not isolated reproduction.
The original harness counted later slot reuse; original results are not rewritten.

`scripts/soak/store_usage.py` retries one failed du walk, accepting only a wholly
successful walk. It never uses a failed walk's partial total. Persistent errors,
timeouts and malformed totals still deny admission. The future monitor integrates
this helper and reads its owned remote root from its manifest. Thresholds remain
Mac >100 GiB free, guests >5 GiB data, >1 GiB OS, >200 MiB available RAM,
store <6 GiB; workload's independent >4 GiB guard remains.

Reproduce locally from this checkout (Python 3; no VMs needed):

```
python3 tests/test_soak_store_usage.py
python3 tests/test_soak_retry_tracker.py
python3 tests/test_soak_workload_accounting.py
python3 tests/test_soak_lease_writer.py
```

PASS: 4 measurement tests, 4 retry identity tests, 1 real-scheduler mocked-child
integration test (>200 transactions, four injected failures, four exact retries,
subsequent slot reuse). Tests use temporary directories and delete them on exit.
One additional injected-replace-failure test passes for atomic lease publication: failed publication preserves the old lease and its original expiration, and removes its temporary file. The future monitor invokes lease_writer.py; deploy that helper alongside workload.py, retry_tracker.py and store_usage.py. No production latency/performance claim follows from these tests.

Compact original observations: du can lose `.efs-reclaim-state.tmp` during
reclamation; successful subsequent walks restore admission. One traced xattr
ENODATA is at removexattr after successful peer GET. Two attributes-profile
errors occur at initial fsync; nearby report logs show unknown-outcome deadlines.
Two publish-profile assertions occur at initial write result checks near cache
pressure. Isolated replay of those five seeds passed. Earlier namespace, sparse,
unlink-open, POSIX timeouts and hardlink count findings remain open. No cause is
inferred solely from temporal correlation. The actual xattr return path still
needs a deterministic lost-reply regression and replay-safe mutation design.

## Remaining gates

Original run remains untouched. These scripts are not yet a deployed 24/7
lifecycle: bounded continuous summary rotation, restart identity,
service lifetime handling, binary identity and real-VM integration remain gates.
Do not launch them against the original fixture. Before the replacement run,
close the original owned services/mounts, verify closure, preserve compact final
results, then remove owned raw stores/builds/temp. Never delete a mounted tree.
All product findings require individual fixes/validation or explicit unresolved
status. No disks enlarged, snapshots created, unrelated processes changed or push.
