# Alpha release roadmap

| Release | Purpose | Governing decisions | Page | State |
|---|---|---|---|---|
| Alpha 1.1 | Consolidation and requalification, storage engine, payload-only fragments with file-name headers, and client throughput work | [D123, D157–D162, D166](decisions.md) | [Consolidation](alpha-1.1-consolidation.md) · [Performance design](alpha-1.1-performance-design.md) | Design and qualification open |
| Alpha 1.2 | Close deferred correctness fixes and verification, including published 1.0 limits | [D95, D123, D129, D154–D158, D164–D166](decisions.md) | [Checklist](alpha-1.2-checklist.md) | Review draft |
| Alpha 1.3 | Packed fragment containers, FUSE io_uring qualification, observability and deferred performance investigations | [D89, D95, D110, D115, D118, D122, D124, D166](decisions.md) | [Checklist](alpha-1.3-checklist.md) | Review draft |
| Alpha 1.4 | Metadata isolation and Raft replication investigation informed by namespace and transport traces and metadata log placement | [D167](decisions.md#d167--metadata-replication-investigation-in-alpha-14), D110, D113 | [Investigation proposal](alpha-1.4-metadata-replication.md) · [Observability dependencies](alpha-1.3-checklist.md#observability-needed-by-alpha-14) | Investigation scheduled. Dedicated AppendEntries connection proposed. Qualification NOTRUN. |

| Later release | Metadata placement under [D38](decisions.md) |
|---|---|
| Alpha 2.0 | Add 2+2 groups across at most four nodes. |
| Alpha 3.0 | Add configurable 2+1 placement across N − M nodes. |
| Alpha 4.0 | Add configurable 2+2 placement across N − M nodes. |

## Open owner decisions

| Decision | Needed for |
|---|---|
| Is the 2^32-items-per-node target metadata-only in 1.1? | D166 item 10 and the scale gate. |
| Does engine work need to finish before client speed work within 1.1? | D123 ordering under the amended scope in D158. |
| Set the transport decision threshold after the 1.4 baseline. | K275/K279 joined trace and K357 log-placement evidence. |
