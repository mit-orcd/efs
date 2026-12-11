# K239: SIGSEGV in pthread_detach() on a storage-fence helper thread (Dec 10 to 11 2026)

Item: [K239](../k/K239.md), blocks alpha: no. Branch `claude/k239-fence-detach`. State asked for: VERIFY.

## Verdict

PASS for the rule stated before the run (at least 3,000 runs of eight copies with no crash, same host and glibc as the red count):

| Tree | Runs (8 copies × 3,000) | Crashes |
| --- | --- | --- |
| before: devel `168d066d0` | 24,000 | 44, all SIGSEGV at `pthread_detach+27` |
| after: `26fd0b4dc` | 24,000 | 0 (no new core either) |

## What happens

A storage fence round creates one helper thread per remote member with `pthread_create()` and then calls `pthread_detach()` on it. When the helper ends at the same moment, the process dies with SIGSEGV inside `pthread_detach()`. POSIX allows detaching a thread that is ending or has ended, so the call should return 0.

## Cause: a race inside the C library

`pthread_detach()` in glibc 2.39 (`glibc-2.39-147.el10_3`), disassembled from the first core:

```
+4   mov  0x2d0(%rdi),%eax      read the descriptor: mapped
+16  lock cmpxchg %rdi,0x620(%rdi)   mark it detached: succeeds
+27  testb $0x10,0x308(%rdi)    "has the thread ended already?"  <- SIGSEGV, unmapped
```

From `+16` on, the thread counts as detached, so on its way out it releases its own stack, which holds the descriptor. If the stack cache is over its limit the stack is unmapped, and the read at `+27` faults.

Seen in the first core (pid 562746):

- The compare-and-exchange had succeeded (ZF set, `rax` 0): the thread was joinable until this call, so nothing had detached or joined it before. There is no double release in the fence code or the harness; the other `pthread_detach()` in `raft_host.c` (the `EFS_FAULTS` deferred resolve) is not in the sliced harness.
- `tid` in `host_storage_fence_members` equals the faulting address, `0x7f31517fa6c0`; no thread with that descriptor is left in the process and the memory is not mapped.
- The helper had run to its end (its member state was SEALED).
- Another thread (descriptor `0x7f3135ffb6c0`, not the helper) was exiting and was in `munmap()` under `__nptl_free_stacks`, on a range that does not hold the faulting address: the stack cache was being trimmed at that moment.

All 44 cores fault at the same instruction (`libc.so.6 + 0x96b7b`). That the exiting thread frees its stack between `+16` and `+27` is inferred from the instructions and the state above; it was not traced live. Not checked: which glibc versions have this window.

This answers the review's objection that a joinable thread's descriptor stays mapped until it is joined or detached: the detach itself is what releases it, halfway through the call.

## Fix

`efsd_pthread_create_detached()` (`src/server/thread.c`) creates the thread with `PTHREAD_CREATE_DETACHED`; `host_storage_fence_members` uses it and no longer calls `pthread_detach()`. The stub in `tests/test_storage_fence_members.py` does the same. `efsd_pthread_create` behaves as before.

The loop shows that the crash goes away when the helper is created detached and `pthread_detach()` is not called; it runs the harness's stub, not `thread.c`. The new function in `thread.c` was run only by a scratch program on the Mac (2,000 threads, all ran); no daemon run exercised the fence round.

## Environment and reproduction

intel1: 8 cores, glibc 2.39, gcc 14.4.1, Python 3.12, no other user's work running (the core reading overlapped the second loop, whose SSH session also dropped once; the loop itself ran on to its end); trees under `$HOME`. No daemons, no FUSE, no network. The harness was built by the test itself with `CC="gcc -g"`. About 20 minutes per tree. The task named fcstor hosts; the coordinator moved the runs to intel1 when ORCD was unreachable.

From a copy of the tree (`git archive <commit> src include tests`):

```bash
ulimit -c unlimited
export CC="gcc -g"
for w in 1 2 3 4 5 6 7 8; do
  ( for i in $(seq 3000); do
      python3 tests/test_storage_fence_members.py >log.$w 2>&1 || echo "fail $w $i" >>fails
    done ) &
done
wait
cat fails | wc -l
```

Cores go to systemd-coredump on that host (`coredumpctl dump <pid> -o core`); a binary for gdb is the same compile with the output kept.

SHA-256 of what was read: first core `efc0e14cba8e71bc372a73368e371ae5040f85175f35d0cd692d2482d76b314f`, debug binary `e79d54dee4528eec598b0bc871d7b12847e91b871611a41a2662cb52cd3f3330`, `libc.so.6` `b1ef26189592779ea06d10cfcaebfc7f5fac80b24c0dbe4eeb982d51d4e33bb9`. Neither core nor binary is kept.

## Other checks

- Mac: `tests/test_storage_fence_members.py`, the only test that slices `host_storage_fence_members`: PASS. Of the tests that name `efsd_pthread_create` (none compiles `thread.c`), `host_pending_entries`, `txn_recover_thread`, `checkpoint_worker`, `shutdown_bounded` and `kv_prefix_worker` PASS; `heartbeat_shutdown` does not compile on the Mac, on devel `168d066d0` too.
- amd (glibc 2.43), `make -i test EFS_FUSE_PREFIX=` on `26fd0b4dc` and on devel `168d066d0`: the same 14 `Error 1` lines in both (Makefile lines 492 to 494, 559 to 561, 675, 696, 701, 703, 704, 874, 925, 953); none new.
- amd, `EFS_SAN_ONLY=storage_fence_members bash tests/sanitizer_check.sh tsan` on `26fd0b4dc`: PASS.
- `make docs-check` on the branch: PASS.

## Can efsd hit it, and what is left

The fence round in `efsd` ran the same two calls, so it could. Its threads have 1 MiB stacks (the harness: the default 8 MiB), so the stack cache fills less often; no mounted crash was seen and none was attempted.

Not changed here, same create-then-detach pattern on a thread that can end at once (a follow-up for the coordinator):

- `src/server/efsd.c:1737`: the accept loop's connection thread. The most exposed: one per connection.
- `src/server/efsd.c:357`, `:565`, `:569`: shutdown reporting threads.

`src/server/discovery.c:262`, `src/common/rdma.c:989` and `src/client/write.c:12937` detach long-running threads, which do not end during the call.

## Follow-up: the other sites (Dec 11, branch `claude/k239-efsd-detach`)

PASS, VERIFY asked. Source `9edafb944` on devel `7f5ef1531`. Replaces the "not changed here" list above.

Now created detached with `efsd_pthread_create_detached`: the accept loop's connection thread, the shutdown line thread and the two shutdown report threads in `efsd.c`, and the `EFS_FAULTS` deferred resolve in `raft_host.c` (its stack goes from the default to efsd's 1 MiB). None of them used the thread id.

Still calling `pthread_detach()`, all on threads that run for the life of their owner and so do not end during the call: `src/server/discovery.c:262` (discovery responder; the file is also linked without `thread.c`), `src/common/rdma.c:989` (receive poller) and `src/client/write.c:12937` (cache reclaim threads).

Checks, on amd (glibc 2.43) with `EFS_FUSE_PREFIX=`, head against devel:

- `make -i test`: the same 14 `Error` lines in both.
- Real daemons, stores under `EFS_STORE_ROOT`: `tests/test_k33_autoid.py`, `tests/test_k33_join_retry.py`, `tests/test_w153_formation.py` (connections through the accept loop), `tests/test_shutdown_blocked_io.py` and `tests/test_shutdown_stuck_worker.py` (the shutdown report threads; need `make tests/faults/efsd`): all five PASS on both.
- Mac: `shutdown_bounded` (two source assertions updated to the new call), `peer_pool_deadline`, `k106_accept_starved`, `recorder_stop`, `address_parser`, `k161_fault_hooks`, `txn_recover_thread` PASS. `heartbeat_shutdown` and `faults_env_ignored` fail on the Mac on devel too (compile error; no `libefs.a`).

No crash count was taken for these sites; the mechanism is the one shown above.
