# P3-A/P3-B: startup serialization, local investigation (2026-11-22)

Purpose: [alpha 1.0 section P](../docs/status/alpha-1.0-2plus1-checklist.md#p-stage-3-performance), P3-A writes and P3-B reads. **PASS for the bounded control-flow observations and eight selected local test programs; NOTRUN for live phase profiling, optimization A/B and Stage 3 acceptance.** These remain historical optimization candidates, not reproduced correctness defects.

## Identity and environment

- Recorded devel/product source: `620c46c37f0cb21aaaa39c6f842ff569ec81ca70`.
- Reproducer commit: `5039660882f32c9e9561bb0f942d6096e434e6a2`; no product source changes. Private branch `p3-ab-local`, isolated no-hardlinks clone at `/Users/mike/Documents/Codex/2026-11-22/efs-alpha-stage3-data-20261122/outputs/efs-p3-ab`.
- Darwin arm64, Apple clang 21.0.0 (`clang-2100.3.34.2`), Python 3.15.2. Extracted C functions compiled with `-O2 -std=gnu11 -Wall -Wextra -Werror`, excluding unused fixture helpers/variables. No efsd/FUSE binary built or deployed.
- One test process at a time. Phase fixture: two GET owners or three PUT owners, fixed arrays, fake monotonic clock and I/O. GET nominal fragment length 65536; PUT nominal length 1, no body materialized. No storage fixture, disk quota, direct/buffered I/O, or physical TCP/RDMA performance claim applies. PUT scenario 4 follows the TCP preflight branch; other PUT scenarios use an RDMA-shaped stub to bypass that check. This is not RDMA validation.
- At the original investigation handoff, the 24/7 soak was reported running; this chat made no soak changes. This is historical context, superseded by the disposition update below. Read only ledger fields `updated_at=2026-11-22T19:39:38.489880+00:00`, `phase=investigate_and_fix`, `active_run=/Users/mike/Documents/Codex/efs-soak-devel-24h-20261121-01` (plus top-level key names). No host access, source transfer, deployment, remote benchmark, mount/process/settings changes, or merge/push.

## Current implementation and evidence

Graph navigation began with `graphify explain client/read` and `client/write`, then private-clone `reflect --if-stale`, `explain client/node_cache` and `explain 'efs_conn_send_msg_parts()'`. The graph links are navigation, not runtime proof. Initial explains ran at the canonical repository and the CLI updated query bookkeeping under graphify-out/cache; no canonical product source was edited. Further graph work was confined to the clone. No baseline of those cache files was captured, so they were not restored over concurrent activity.

Source inspection confirms:

- `read.c::get_pair_start` still checks out/sends serially but temporarily halves the remaining pair budget when another peer or an outstanding reply needs time. `get_two_parallel` spans startup and receive with the original parent-capped five-second bound. The readiness loop already handles control-only wakeups without blindly blocking on the first peer.
- `write.c::put_fragments_parallel_once` checks out up to three missing slots before serial sending. Existing acknowledgements skip resend and count once. TCP POLLOUT preflight waits up to 100 ms per peer under the remaining deadline; a timeout returns an unsent connection and marks backpressure. Replies and bounded drain preserve ticket/ack accounting.
- `node_cache.c::efs_client_conn_get` is a blocking API, including pool wait, cold establishment and declaration, with caller deadline propagation. `protocol.c::efs_conn_send_msg_parts` completes a framed send via the selected TCP/RDMA path; it exposes no incremental offset/resume API to this caller. A preliminary POLLOUT does not prove an entire fragment can be sent without blocking.
- The existing compile-off PUT phase observer has BODY/ADMIT/RUN/ATTEMPT/PAUSE/STRIPE phases, not checkout/send/reply subdivisions. Its whole-attempt timing cannot settle A/B's causal question. Existing pools, admission bounds, deadline fixes, readiness handling and identity checks must not be proposed as missing features.

Relevant current contracts: [client guide](../src/client/README.md), [PUT lifecycle](../docs/how-it-works/put-lifecycle.md), [PUT diagnostic](../docs/how-it-works/put-phase-diagnostic.md). The section P shared acceptance rules remain unchanged.

## Reproduction and results

Prerequisites: local `python3`, C compiler and repository headers; no cluster or library build for the selected lane. From this clone:

```sh
sh scripts/evidence/p3-ab/run_local.sh
```

This runs the new fixture three times, then eight existing programs once. Every generated source and binary is inside a Python TemporaryDirectory and removed on exit. Each phase executable has a five-second subprocess deadline. Existing test programs retain their own bounds. No generated payloads or raw logs are committed. The temporary summary log was inspected and removed after recording these results.

The fixture executes extracted production GET/PUT functions with modeled checkout/send/reply clocks. Numbers below are injected virtual milliseconds, **not measured hardware latency or profiler samples**. Three repetitions produced identical results:

| Operation and first-peer condition | Checkout | Send | Reply | Backpressure | Healthy second send starts | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GET or PUT, warm/ready model | 0 | 0 | 0 | 0 | 0 | 0 |
| GET or PUT, checkout stalls | 40 | 0 | 0 | 0 | 40 | 40 |
| GET or PUT, sending stalls | 0 | 30 | 0 | 0 | 30 | 30 |
| GET or PUT, reply service stalls | 0 | 0 | 20 | 0 | 0 | 20 |
| PUT, TCP preflight expires | 0 | 0 | 0 | 100 | 100 | 100 |

Assertions check shared deadline restoration, GET length/status, bounded request counts, connection releases/drops, PUT acknowledgement epochs and accounting. The TCP backpressure case sends only the two healthy peers, returns the first unsent connection, and records slot 0 as retryable. Digest computation, actual partial sends, cold networking and fallback decode are not implemented by this fixture.

PASS: `test_get_pair_budget.py`, `test_get_pair_readiness.py`, `test_put_reply_deadline.py`, `test_conn_checkout_budget.py`, `test_put_tcp_frame.py`, `test_get_pool_budget.py`, `test_get_pool_startup.py`, `test_read_recorded_nodes.py`. These cover their selected deadline, pool pressure, startup failure, readiness, negative-reply, acknowledgement, cancellation/ownership and identity scenarios; they do not fill whole Stage 2 gates.

Setup failure retained as a limitation: `python3 tests/test_get_integrity.py` exited 1 at compile/link because `libefs.a` is absent. Its command also requires `-libverbs`. Verdict **NOTRUN** for its integrity assertions; no product failure inferred. A first development run of the new PUT fixture failed because its real `clock_gettime` was inconsistent with the virtual report clock; both now use the virtual clock. That was a fixture defect, not a product defect.

## Bounded overlap decision and handoff

**Decision: retain the evidence fixture; defer product overlap implementation. No optimization is proposed for keep, and no measured speedup is claimed.** A 40 ms delay in the current scheduling is proven only under the specified stub. It does not establish that this delay dominates frozen workloads or that paying worker/queue overhead improves them.

Two possible implementation routes remain:

1. A bounded existing-worker dispatch of at most two GET or three PUT starts, with explicit ownership until every accepted start completes. Carry the exact absolute deadline and operation cancellation/silent-peer state into workers; never detach outstanding jobs or release caller buffers early. Admission must not deadlock by enqueueing onto the same exhausted pool whose workers await completion. Per-operation thread creation is not justified by this evidence.
2. A nonblocking checkout/send state machine: requires explicit ownership of partial frames, transport credit/SQ state, pool reservations, deadline expiration and connection teardown. Simply polling all sockets before calling the existing blocking send is insufficient; it leaves checkout and partial-frame serialization intact. No such cross-transport API change is justified yet.

Dependencies and remaining gates:

- Baseline coordinator freezes source/build/profile and grants a resource window after the ongoing `efs-coding - graphify` cgroup/timeout and full-catalogue work on fcstor013. No remote resources requested or used here.
- Attribute real checkout, startup/send/backpressure, quorum reply and drain costs separately, initially via private compile-time diagnostics. Avoid per-operation logs and payload capture; count outstanding requests and bytes. Distinguish cold/warm sequential/random reads, pool pressure, slow peer, healthy writes and congestion. Profiler attribution and formal timings must be separate.
- Only select overlap if those measurements justify it. Preserve immutable tickets, distinct recorded node identities, hashes, reply/buffer ownership, fallback decode, cancellation, original deadlines and current global queue/memory limits.
- Qualified TCP and RDMA tests: exact payloads/digests, partial sends, pool exhaustion, stale mappings, peer failure, cancellation and fallback; applicable sanitizer/concurrency gates and affected Stage 2 gates on the new candidate.
- Three comparable runs per baseline/candidate build with throughput, p50/p95/p99, CPU, allocation/copy counts, lock/queue wait, requests, memory and per-node/all-user activity. End-to-end regression checks plus an explicit P4 keep/revert decision. The three deterministic fixture repeats do not satisfy this requirement.

No reproducible new correctness issue was found in this scoped investigation. P3-A/P3-B and release acceptance remain OPEN; live profiling, candidate selection and end-to-end validation are still owed.


## Disposition update — November 22, 2026

The coordinator relayed restored `ssh orcd-login` access and an **INTERRUPTED** Mac soak: efs1/2/3 VMs and the monitor stopped at 21:49 UTC (16:49 America/Bogota). This chat has not independently probed or restarted either environment. Connectivity does not grant host ownership or a benchmark reservation.

The local investigation is complete and **evidence-only, ready for review/integration as evidence**, not a product optimization ready for merge. Commits `5039660882f32c9e9561bb0f942d6096e434e6a2` (fixture) and `498ff10fa392a73673145cf40077e33c976fd011` (original handoff) remain private and unmerged. No tests were rerun for this disposition-only update. The eight PASS results, three deterministic fixture repeats, integrity setup failure and remaining NOTRUN gates above remain unchanged.

This chat can be archived with this clone and committed handoff retained. P3-A/P3-B themselves remain OPEN and transfer to the baseline coordinator for reserved live profiling, justified candidate selection, qualified TCP/RDMA and affected Stage 2 validation, three comparable runs per build and explicit keep/revert. No correctness issue was discovered to transfer to a defect owner. Private uncommitted graph query metadata is incidental and is not part of the integration set. No resources need stopping or remote cleanup from this chat.
