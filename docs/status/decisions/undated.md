# Decisions without a date 2026

[Back to decisions](../decisions.md)

## D167 — Metadata replication investigation in alpha 1.4

Dec 20, 2026 · Mike’s release decision, recorded by Astra.

Confirmed by the user in fable's session on Dec 21: "Yes, D167 is mine". Committed in wave 1240 on the user's yes in the tech lead's session.

Move the [metadata isolation and Raft replication investigation](../alpha-1.4-metadata-replication.md)
to Alpha 1.4. The proposal calls for measuring the bottleneck before deciding
whether to build a dedicated AppendEntries connection. Transport selection,
performance thresholds and any change to the default remain open. The Alpha 1.3
schedule for packed containers (D166) and [FUSE io_uring](../k/K254.md) is unchanged.

## D25–D27 — accepted, implementation separately gated

The [full accepted contracts and gates](../../backlog/decision-contracts.md) remain
active; they are moved out of this running register, not archived or revoked.
Read the relevant contract before changing its component.

| ID | Accepted choice | Current state / gates |
| --- | --- | --- |
| D25 / W43 | Logical truncate with per-part epoch histories; deferred versioned reclamation, safe history retirement and bounded apply | Branch `d25-logical-truncate` (Oct 22, not yet merged): one 86 B inode-group TRUNCATE with opid receipts, lazy lane adoption, `TRUNC_SWEEP`/`SWEEP_DONE`/`RETIRE` with metadata clips and masked packing; the eager path, `LANE_FENCE`, tail stubs, the client tail rewrite and the switch are removed (step 5). Gates g0–g8 PASS on private node9901 and node9900 clusters (TCP and RDMA); multi-host placement, a sweep scheduler without both groups local, and >2 GiB sweep throughput remain. [Contract](../../backlog/decision-contracts.md#d25--logical-truncate), [protocol](../2026-10/d25-logical-truncate-design-20261021.md), [step 5 evidence](../2026-10/d25-step5-gates-20261022.md), [routing](../archive/d25-admission-routing.md) |
| D26 / W44 | Pending-GC watermark plus bounded resumable scan | Historical development gate recorded; current reclamation correctness/diagnostics are W61–W63. [Contract](../../backlog/decision-contracts.md#d26--bounded-gc-scan) |
| D27 / 0a | Bound recovery attempts, retain unresolved bytes, sticky inode errors and refuse ordinary teardown before unresolved drain | Runtime foundations present; strict timing, contention/fault/recovery/RSS gates remain. [Contract](../../backlog/decision-contracts.md#d27--retained-failed-writeback), [handoff](../archive/in-flight.md) |

## D31 — recorded abandoned-upload policy

The Oct 7 [GC implementation checkpoint](../2026-10/gc-implementation-20261007.md#approved-unpublished-body-policy)
records user approval: unpublished uploaded fragments may be discarded only
after their client's session is durably revoked, using durable PUT tickets.
This review assigns the missing register identity to that recorded policy; it
does not create a new approval or independently recover the approving exchange.

**Implementation:** [W86](../../backlog/work-items.md#w86), pure metadata
state machine committed in `b3a11877`, staged for integration; production integration and distributed fault gates remain open. Oct 24: dead clients' unsettled tickets are drained into the orphan ledger after revocation, and a clean unmount revokes its own session ([evidence](../2026-10/k13-d31-drain-20261024.md)).
Completed global revocation, durable lane/storage rejection floors, all-member
deletion acknowledgements and replay-floor retirement are required. Age,
disconnect and missing receipt are not authority. D28 accepts loss of unpublished buffered writes after client death and defers
automatic salvage; it does not relax these collection-authority requirements.

## D32–D35 — accepted namespace, scratch and command policies

**Accepted Oct 8, 2026:** the user accepted all four recommendations after the
W84 sizing and W91 command/script clarifications.

| ID / work item | Accepted choice | Contract / remaining gates |
| --- | --- | --- |
| D32 / W84 | Current 144-participant limit, no hardcoded directory depth; prompt atomic refusal with diagnostics; larger-operation protocol deferred. | [Contract](../2026-10/accepted-namespace-scratch-20261008.md#d32--w84-bounded-namespace-transactions) |
| D33 / W90 | Opt-in fixed deadlines, owner renewal within operator limits, singly linked regular files, clock-safe conditional namespace deletion. No universal TTL. | [Contract](../2026-10/accepted-namespace-scratch-20261008.md#d33--w90-opt-in-fixed-scratch-expiry) |
| D34 / W91 | Opt-in `.efs/` commands, initially readable Python 3 scripts using bounded versioned query paths and immutable results; real names win collisions. User revision: `.efs/find` and `.efs/stats` replace legacy `.find`/`.stats` under W92. | [Contract](../2026-10/accepted-namespace-scratch-20261008.md#d34--w91-directory-local-efs-commands) |
| D35 / W81 | Sustained directory-local contention plus activity triggers spread, with hysteresis, bounded migration and measured configurable thresholds. | [Contract](../2026-10/accepted-namespace-scratch-20261008.md#d35--w81-sustained-contention-directory-spreading) |

Accepted policy does not establish deployment acceptance. Numeric W81 settings,
query encoding and other implementation details must satisfy the linked gates;
configured expiry TTL is an operator choice, not a selected global default.


