# K127: equal-index snapshot leaves a dirty member unmodified

**Verdict: FAIL (baseline defect reproduced).** This is evidence for [K127](../k/K127.md), not a repair. The exact tested source is commit `de86bdbb27fd576344de72c5a163f909451425ad` (pinned `devel` `8a70eb7c8ddf42ed7c576f344baa26117e5da78b` plus the 50-line `test_resync_same_index_snapshot` addition to `tests/test_raft.c`, SHA-256 `e51747961e61e760cacf706b05cef18fa0eca9699c0a6d173e05338956b0f5f9`). The resulting native test binary has SHA-256 `8690a8815e962f651c581b872aa754065c3123b6f29c8a53494d47f5bd4978a8`. No production source changed.

## Reproduce

Environment: macOS arm64 (Darwin 25.6.0), Apple clang 21.0.0, one in-memory Raft follower in a three-voter configuration, direct in-process messages, no sockets or transport, no buffered/direct disk I/O, no quota. The fixture is a 5-byte application image plus 8 membership bytes at index/term 4/1. No server or VM is needed.

From this branch's repository root, use the production Raft core and memory store. The one-line stub replaces only the unrelated glibc-specific timestamp wrapper, which macOS cannot compile:

```sh
printf 'int efs_log_timestamps_enabled(void) { return 0; }\n' > /tmp/efs-k127-log-ts-stub.c
cc -std=c99 -D_GNU_SOURCE -Wall -Wextra -pthread -Iinclude \
  tests/test_raft.c src/raft/raft.c src/raft/raft_mem.c \
  src/common/batch_obs.c src/common/telemetry.c \
  /tmp/efs-k127-log-ts-stub.c -o /tmp/efs-k127-test-raft
/tmp/efs-k127-test-raft test_resync_same_index_snapshot
/tmp/efs-k127-test-raft test_resync_fences_elections test_install_snapshot test_snapshot_imported_without_retry
rm -f /tmp/efs-k127-log-ts-stub.c /tmp/efs-k127-test-raft
```

The first test installs an image at index 4, changes the application state to model a marked, mixed store, calls `efs_raft_request_resync`, and delivers the same image again. Expected: the callback imports the image and the member becomes clean only after import. Observed: the callback is skipped, the dirty bytes remain, and resync remains pending. Both Raft policy modes fail two checks each (four failures total; exit 1). The three existing control cases return 0. There is no concurrency or deadline. The test is intentionally red until K127 is repaired.

Raw local captures are outside Git at `/tmp/efs-k127-20261113/`: `baseline.log` SHA-256 `57678f422301042ac0cdf0bc9305907ae67abde08f117f94852c550cdecfc5b5`, `control.log` SHA-256 `04c876de187622817cddfba58cda257ed52df2a6b58fe4bc628b4e238943696a`. (Regenerate rather than relying on these temporary files.)

## Repair dependency

`on_snap_req` in `src/raft/raft.c` acknowledges an image at `incl <= snap_idx` when `incl <= last_applied`, even with `resync_requested`. A core-only bypass of that acknowledgement is insufficient for the production host: `host_snap_chunk` queues an asynchronous import and `efs_raft_snap_imported` currently refuses `incl <= last_applied`. Moreover, the retry completion path in `snap_import_settle` treats `efs_raft_snap_index(r) >= incl` as proof of this import; for an equal-index retry that predicate was already true before any new import. It must not clear the durable dirty mark based only on that index. These paths require coordinated work in `src/server/raft_host.c` and `src/raft/raft.c`, plus a host test that distinguishes the new import from an old snapshot record. `src/server/raft_host.c` is reserved by K128/K132, so this branch makes no production change. The current member remains fail closed.

Remaining gates: coordinated host/core repair, green regression and host import tests, and a live failed or interrupted import with the leader's image index unchanged. None ran here.

Graph check: `sh scripts/rebuild-code-graph.sh` passed with 20,189 nodes and 85,411 edges; `python3 tests/test_code_graph.py` passed 13 tests. The pre-existing parser warning for `include/efs/protocol.h` remains. A normal `make tests/test_raft` is not a macOS build path because `src/common/log_ts.c` requires glibc's `fopencookie`; the direct build above changes only that unrelated wrapper.
