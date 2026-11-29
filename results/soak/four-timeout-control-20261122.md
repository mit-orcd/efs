# Four timeout controls — 2026-11-22

Verdict: **NOT REPRODUCED in two isolated controls; original soak failures OPEN.**
No product fix, deployment, timeout change or durability change. The active
`mac-continuous-devel-24h-20261121-01` run was untouched.

Both controls rebuilt exact product and suite source
`5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`, independently of the active binaries.
Host fcstor013: AMD EPYC 7402P, 24 CPUs, x86_64 Linux, XFS `/dev/md0`,
three loopback TCP daemons with 2G quotas, 512MiB daemon caps and 250MiB
client/suite caps. Discovery disabled; product defaults otherwise unchanged.
No profiler. The suite SHA256 was
`1dad29933d47cbf06678f640a1075fb5c6f1ba557c722b2001dab522c604a9cd`.
Binaries SHA256: daemon `2c1e95b06b7b76ad296615fa491fbafad4cb7c42842135e1e016cadd63d8fa10`,
client `563a9471aa226d9060911d61b3c49917e548c4c20de6c02ea00a91c233e1f5fb`,
management `cab7ca7fbe69bc8ab5f48f64ee7491e47c4f734ac57801cc7e59be47ae633ab8`.
Build uses GCC, public libfuse 3.16.2, Meson 1.3.2 and Ninja 1.11.1.1.

| Original case | Deadline | Unloaded | Loaded |
| --- | ---: | ---: | ---: |
| concurrent_creates_same_dir | 15s | PASS, 0.490s | PASS, 0.450s |
| dir_many_files | 75s | PASS, 1.053s | PASS, 1.140s |
| mtime_monotonic_many_writes | 15s | PASS, 0.690s | PASS, 0.693s |
| names_crazy_dirs | 15s | PASS, 0.490s | PASS, 0.490s |

Times include per-case service/runner overhead; TSVs contain PASS for every
selected case, zero FAIL/SKIP/NOTRUN, and completion markers. Workload and
original case budgets were unchanged. Unloaded uses one mount. Loaded uses
two mounts, 20s warmup and the original four-worker deleting/reusing soak
workload; 32/32 background transactions passed and cleaned up (8MiB written).
It drained after the case checks, about 24s total, rather than running its
150s maximum. This is a short loaded control, not a soak or long-term pressure
test. Its raw result retains an incorrect copied `topology` description;
`background_load`, peer admission receipt and controller source establish
actual topology. The committed loaded reproducer corrects only that description.

## What this establishes

The four workloads do not unconditionally time out on the deployed source.
Neither loopback control recreates distributed VM storage latency, prolonged
client memory/swap pressure or the active workload's four mounts/eight workers.
Previous close/open latency observations came from other revisions and do not
prove current causality. No candidate optimization is justified by this control
alone; keep close durability, ReadIndex and publication checks intact.

Next useful comparison is a separately owned replica of the distributed VM
conditions, with bounded phase attribution and client memory counters, or a
controlled aged/loaded fixture on the approved host. Passing here cannot close
the original failures. Do not restart, attach collectors to, or load the active
soak to obtain that comparison.

## Reproduction and retention

Run only on an approved idle private host. Build the exact source above in
`/tmp/efs-four-timeouts-20261122/source`, with a private libfuse prefix, using
`EFS_FUSE_PREFIX=../fuse-prefix make -j2 efsd efs-fuse efs-mgmt` and the exact build-ID
environment in the committed [build script](../../scripts/evidence/four-timeout-control/build.sh).
Create the private source, FUSE prefix, tmp/output directories and an exclusively
owned `/tmp/efs-four-timeouts-20261122.lock/owner` containing
`four-timeouts-20261122-5a0` before using that script. The lock is an admission
prerequisite, not permission to reuse an existing fixture. The helper verifies
clean exact source and all directories before creating output. It atomically
reserves a new `build-reproduction/` output directory and uses noclobber;
existing or interrupted output refuses reuse. Historical build-resume receipts
are never its output destination. The original build script remains externally
preserved as `build-resume.sh`, SHA256
`c9b442393f6e4163c95af08de26d1fcd5cdddce71eadaccee63cbf30adfc990e`.
The committed reproducer differs from that historical script only in admission
checks and output preservation handling; it is not the script run in 2026-11-22. The system libfuse 3.10.2 is too old.
Use the committed [normal control](../../scripts/evidence/four-timeout-control/normal.py)
or [loaded control](../../scripts/evidence/four-timeout-control/loaded.py).
Their fixed root and exclusive output creation intentionally refuse reuse;
never delete an existing run to retry. Choose a new root/label consistently for
another experiment and retain the changed script.

The original invocations were `python3 probe-v2.py baseline-normal` and
`python3 probe-loaded.py baseline-loaded`. Each runs under an owned user service
with `RuntimeMaxSec=600`, `MemoryMax=250M`, `KillMode=control-group` and
`TimeoutStopSec=45`. Keep the controlling SSH connection alive. Before launch
and every 20s, atomically refresh `ROOT/lease.json` with `allow_write: true`,
`valid_until: current_epoch+90` only while Mac free space exceeds100GiB.
The controller additionally checks host data5GiB/OS1GiB/MemAvailable200MiB
floors and a6GiB fixture bound. Per-daemon/client/test services retain their
own limits; admission receipts verify memory limits and cgroup ownership.
No test timeout override is passed. Cleanup unmounts the owned mounts and
stops only recorded services. Verify exact argv and mount absence afterwards.

Evidence on host: `/home/erbmi1/efs-artifacts/four-timeouts-20261122/`,
including original build interruption, resumed build, admissions, TSVs,
progress, final results and `control-closure-v2.json`.
Normal result SHA256 `6b88b998d143465ce373c4b5ec44b1b905e343140b45329255c13996a5c23225`;
loaded result SHA256 `363673013ff633a474648425ef777e3888e1f5034495643346289a44edf122cc`.
Local scripts, transport receipts and compact results:
`/Users/mike/Documents/Codex/artifacts/four-timeouts-20261122/`.
No payloads were exported. Stores/build staging remain on fcstor013 for this
OPEN investigation; both controls ended without guard failure and with no
remaining owned mount. Final exact-argv closure verifies process absence.

The first build stopped with `make: Terminated`, no binaries, yet a zero exit
receipt. It remains INCOMPLETE, not PASS. The resumed bounded build kept its
connection alive, added a TERM exit trap and produced all hashed binaries.
The initial closure collector matched its own shell command; its receipt is
preserved, and the second collector uses exact argv matching. Neither setup
error is a product failure. Source transfer timeouts are retained locally;
the final smaller archive hash was verified before extraction.

Local validation: both committed control scripts compile. `git diff --check`
passes. Architecture regeneration is current; `make docs-check` stops on one
inherited missing link in `docs/evidence/concurrent-create-provenance-20261122.md`
to `docs/status/2026-11/ledger/20261122-001-wave-113.md`, absent from this branch's
base `6ca43e2bc6adf4566baba899c607639e8e250944`. The other five architecture checks
pass; later docs-check commands were NOTRUN after that stop. This is not a fully
passing documentation gate; resolve the inherited link at integration.


## Integration review — 2026-11-28

Restored from unique evidence commit `65a9c6fdc869c2876e3311ef9f13065e22dbdb0b`
onto devel `5e3a28fbe39eacce3d7370d13b084ce15ba5240b`. The two local result
files still match the SHA256 values above. This is a historical baseline;
no product binaries were rebuilt or cases rerun in this review. The earlier
INCOMPLETE build and original distributed failures retain their identities.
The remote retention/process state above records the 2026-11-22 observation,
not a fresh host inspection or permission to use fcstor013.

Later [cgroup integration evidence](cgroup-integration-20261122.md) and
[close profiling](mtime-close-profile-20261122.md) describe distinct sources
and controls; neither upgrades these loopback results to distributed-soak
acceptance. A current-source distributed reproduction remains NOTRUN in this
baseline's scope and requires separately scheduled capacity. Current devel's
broader gate results must retain their own source identities.

The original documentation failure above is historical. Current integration
checks are recorded in the handback; they do not change that original result.
