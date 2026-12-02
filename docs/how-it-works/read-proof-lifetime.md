# Read-proof publication and lifetime

Start here for "can shutdown free a read request?". The request algorithm is
in [read_proof.h](../../src/server/read_proof.h); the short ownership chain is:

| Boundary | Owner and obligation |
|---|---|
| Admission to return | `read_proof_read`, `read_proof_prove`, `read_proof_read_pair` borrow the host, group views and member fields. Caller retains all of them until return. |
| Publish to wake | `host_publish_view` copies core state. `host_waiters_wake` evaluates predicates after publication. Registration re-reads the view inside `group_view_wait_lock`, so a publish before registration cannot lose a wake. A publish alone is not a wake. |
| Parked request | `host_waiter_sleep` owns its slot until its wait returns; it unregisters under the wait lock. Slot condition variables live until group-view destruction, including signals issued after releasing the scan lock. |
| Follower remote call | The coalescer links a caller-stack waiter under its leaf lock. Success/error freezes that caller's first sufficient reply. Return and timeout unlink before releasing the lock. A timed-out waiter does not cancel the issuing RPC. |
| Pair helper | `host_read_pair_begin` borrows a stack task for the remote pair or the first-leader/second-follower pair. `host_read_pair_finish` waits for `worker->done` even when the first proof fails, then releases the worker and preserves the first proof's error/hint. Idle persistent workers retain no usable host/task reference. |
| Handler drain | `shutdown_bounded` closes admission and wakes idle connection readers, then `shutdown_drain` waits for handlers **and their TLS cleanup**. Exceeding the bound exits without tearing down shared state. |
| Background users | The efsd teardown phases join rejoin, recovery, packer, writers and reclaim before `sd_raft`; it stops heartbeat before `server_raft_host_stop`. Host stop drains fence workers and joins query, membership, GC, recovery and finalizer threads before stopping the pump. |
| Destruction | Host stop joins the pump and sender threads before core/group-view destruction and host free. It is not an operation that cancels arbitrary concurrent callers. Startup packer failure stops heartbeat and the host before the accept loop begins. |

There is no pthread cancellation path in the server/common sources. Disconnect
or shutdown is not permission to unwind a read's stack: the synchronous call
must return, including its pair helper. Do not add `pthread_cancel` to this path
without cleanup for the coalescer node, wait mutex/slot and pair task.

Publication sites remain in the final paragraph of `read_proof.h`. In particular,
`host_stop_leading` publishes a demotion while the pump is still alive during
handler drain; that cycle's `host_publish_hosted_and_wake` wakes readers.
`server_raft_host_stop` itself does not wake read-proof slots. The host-owned
mode-0 follower applied wait is separate from read-proof's mode-3 proof wait.

## Deterministic checks and limits

`make tests/test_read_proof && ./tests/test_read_proof` runs the complete
production `read_proof.c` and `group_view.c`, with fake core getters and host
calls. Only this binary force-includes `tests/read_proof_wait_probe.h` to observe
pthread waits. The probe uses the actual pthread operations except the explicit
timeout case and delayed re-acquisition schedule; it does not name owner fields
or extract source text. Five-second harness barriers fail a missing transition.
The product's 400 ms deadlines still apply; severe scheduler starvation can fail
these tests and is not automatically retried.

| Case selector | Obligation checked |
|---|---|
| `publication_before_registration` | Publish and wake at request kick, before registration: no condition wait occurs. |
| `pair_failure_drains_helper` | First proof fails while second RPC is blocked: caller reaches its join, cannot complete, then completes once and frees the fixture only after release. |
| `coalescer_freezes_first_reply` | Two next-round readers register behind the first call; delay delivery until a third round completes. Each applies its first fresh index, once. |
| `coalescer_timeout_detaches` | Force wait timeout while issuer remains blocked, join the expired caller, then complete the issuer. Sanitizers check the expired stack is not touched. |
| `follower_redirect_and_failure_matrix` | Remote failure never starts apply; validate remote hints and preserve transport/apply errors through the public read interface. |

The first four tests detect intentional removal of the registration re-check,
first-reply guard, helper join and timeout unlink, respectively. The redirect
Python entry point now compiles this interface test instead of slicing source.
The older coalescer/pair splices remain for private overflow, frozen-error and
pool-init/saturation branches; these cannot all be driven through the current
public interface without broadening it solely for tests.

The interface tests prove local borrowing and publication obligations under
selected schedules. `python3 tests/test_read_proof_shutdown.py` adds three real
daemon schedules: hold an admitted proof through leadership publication and
handler drain; hold a pair helper through handler drain and release it for an
orderly stop; hold the helper until the forced deadline and require exit 3 before
shared-state teardown. The caller checks one typed response followed by EOF, or
connection loss on the forced exit. The hold is an `EFS_FAULTS`-only file barrier
with a 20-second failsafe, armed only after a private three-member TCP cluster
forms. These cases now pass on Linux under ASan/UBSan and TSan. They do not cover
every shutdown phase or distributed/RDMA faults. See the
[live evidence](../status/2026-11/read-proof-live-shutdown-20261113.md) and the
[earlier interface evidence](../status/2026-11/read-proof-lifecycle-20261112.md).
