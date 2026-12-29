# Alpha release roadmap

**The releases below are buckets of scope, not a sequence ([D174](decisions.md)).** Two tracks proceed in parallel: the
FUSE client with its data path, and the metadata database. Neither waits for the other.

| Release | Purpose | Governing decisions | Page | State |
|---|---|---|---|---|
| Alpha 1.0 | 2+1 on 3 to 16 servers | [D170](decisions.md) | [Release notes](../release-notes/alpha-1.0.md) · [Gate report](2026-12/release-gate-d6c2a095ec2a-20261221.md) | Released Dec 21, 2026 at d6c2a095ec2a |
| Alpha 1.0.1 | Fixes of defects in 1.0; 1.0 stores are taken over | [D191, D198–D222, D224, D225](decisions.md) | [Release notes](../release-notes/alpha-1.0.1.md) · [Gate run](2026-12/gate101-final-run-20261225.md) | Released Dec 28, 2026 at 156e831bb7bd (tag `v1.0.1-alpha`). Final run Dec 27-28 at e94194048dd9: every part ran, parts 4 and 7c red, kept as known limits ([D224](decisions.md)) |
| Alpha 1.0.2 | Repairs after 1.0.1 | [D211, D219, D220, D224, D227, D228, D229, D233, D236 ([K121](k/K121.md)), D237, D238, D241 ([K631](k/K631.md), client repair)](decisions.md) | [Plan](2026-12/alpha-1.0.2-plan-20261224.md) | Released Dec 29, 2026 at 4cdd730c418f (tag `v1.0.2-alpha`) |
| Alpha 1.0.3 | Speed, two changes in the mount's reading: [K668](k/K668.md) and [K424](k/K424.md) part A (1,024 remembered views) | [D243](decisions.md) | The rows | In its release run; not tagged |
| Alpha 1.0.4 | Repairs, also those that need long tests. The former 1.0.3 bucket, what of 1.0.2 had not started: [K567](k/K567.md), [K550](k/K550.md), [K547](k/K547.md)'s grant 0 rule, [K593](k/K593.md) c1 and c5, two parts of [K584](k/K584.md), [K601](k/K601.md); the fourteen of D232: [K522](k/K522.md), [K535](k/K535.md), [K536](k/K536.md), [K541](k/K541.md), [K578](k/K578.md), [K579](k/K579.md), [K580](k/K580.md), [K583](k/K583.md), [K585](k/K585.md), [K587](k/K587.md), [K588](k/K588.md), [K589](k/K589.md), [K590](k/K590.md), [K591](k/K591.md); [K614](k/K614.md); [K625](k/K625.md), [K626](k/K626.md), a growing `fallocate()`'s 8 s limit ([K541](k/K541.md)), [K629](k/K629.md), [K631](k/K631.md)'s server repair; the rows split off Dec 29 ([K660](k/K660.md), [K662](k/K662.md), [K663](k/K663.md), [K664](k/K664.md)) | [D227, D230, D233, D235, D238, D241, D243](decisions.md) | The rows | Proposed by D243; Grok, branch `grok/104` |
| Alpha 1.0.5 | RDMA speed: [K646](k/K646.md), [K279](k/K279.md) (wake-ups), [K321](k/K321.md) (since closed), [K671](k/K671.md), [K300](k/K300.md) | [D244](decisions.md) | [Step 0 review](2026-12/astra-105-step0-review-20261229.md) | Astra, branch `astra/105`; `read.c` waits for tag `v1.0.3-alpha` |
| Alpha 1.0.6 | Speed on names, mount program only: [K654](k/K654.md), [K608](k/K608.md), [K359](k/K359.md), [K637](k/K637.md) (conditional) | [D245](decisions.md) | [Proposal](2026-12/release-106-107-proposal-20261229.md) | Grok, branch `grok/106` from b1e8ac72db; beside 1.0.4, not after it |
| Alpha 1.0.7 | Error numbers and time stamps as Linux gives them: [K517](k/K517.md), [K478](k/K478.md), [K526](k/K526.md), [K412](k/K412.md), [K481](k/K481.md) | [D245](decisions.md) | [Proposal](2026-12/release-106-107-proposal-20261229.md) | After 1.0.3's tag and 1.0.4 |
| Alpha 1.1 | Consolidation and requalification, storage engine, payload-only fragments with file-name headers, and client throughput work, including K260 measured first. D169 excludes A11-G compact span payloads from 1.1. | [D123, D157–D162, D166, D169](decisions.md) | [Consolidation](alpha-1.1-consolidation.md) · [Performance design](alpha-1.1-performance-design.md) | Design and qualification open. Dec 28 ([D231](decisions.md)): the metadata database isolation work ([D184](decisions.md), landing 2 first) is with Astra; its standalone start ([D173](decisions.md)) lands first and separately ([D239](decisions.md)) |
| Alpha 1.2 | Close deferred correctness fixes and verification, including published 1.0 limits | [D95, D123, D129, D154–D158, D164–D166](decisions.md) | [Checklist](alpha-1.2-checklist.md) | Review draft |
| Alpha 1.3 | Packed fragment containers, FUSE io_uring qualification, observability and deferred performance investigations | [D89, D95, D110, D115, D118, D124, D166, D169](decisions.md) | [Checklist](alpha-1.3-checklist.md) | Review draft |
| Alpha 1.4 | The metadata database by itself, filled to 2^32 items per node and measured there (K354, K361); call latency (K275, K276, K279, K334, K357). Metadata isolation and Raft replication investigation informed by namespace and transport traces and metadata log placement | [D167](decisions.md#d167--metadata-replication-investigation-in-alpha-14), [D184, D192](decisions.md), D110, D113 | [Investigation proposal](alpha-1.4-metadata-replication.md) · [Observability dependencies](alpha-1.3-checklist.md#observability-needed-by-alpha-14) | Investigation scheduled. Dedicated AppendEntries connection proposed. Qualification NOTRUN. |
| Alpha 1.5 | Optimise the full metadata store, after the fill: [K360](k/K360.md), [K362](k/K362.md), [K364](k/K364.md), [K368](k/K368.md), [K463](k/K463.md), [K244](k/K244.md) | [D184, D192](decisions.md) | The rows | Not started |

## Alpha 1.1 rows named here

| Row | Scope | Decision |
|---|---|---|
| [K278](k/K278.md) | Investigate client read-map latency and extra range requests. | D158 |
| [K332](k/K332.md) | Run one 16-writer regression workload shared with K333 and record a separate verdict for extra fragment PUTs. | D158 |
| [K333](k/K333.md) | Use the same 16-writer regression workload as K332 and record a separate verdict for buffer admission. | D158 |
| [K365](k/K365.md) | `write()` in 64 or 100 KiB pieces; a next design starts from the wait for the REPORT. | D237 |
| [K506](k/K506.md) | A checksum over the metadata store's rows; design first, a change of the stored format. | D233 |
| [K356](k/K356.md) reclaim-rate part | Measure reclaim rate at 4 and 14 stores. | D158, D113 |

| Gate | Scope | Decision |
|---|---|---|
| Beta | Hh, long ior runs, soaks, fuzzing and repetition batches, including K342’s 36-run series. See [K018](k/K018.md), [K183](k/K183.md), [K198](k/K198.md), [K029](k/K029.md) and [K255](k/K255.md). | [D168](decisions.md) · [Test plan](../testing/test-plan.md) |
| ior member-count scaling | Check scaling across 3, 6 and 9 members after Alpha 1.1 and 1.2 are implemented. Short Hi remains in the alpha gates under D168. | [D48, D122, D168](decisions.md) |

| Later release | Metadata placement under [D38](decisions.md) |
|---|---|
| Alpha 2.0 | Add 2+2 groups across at most four nodes. |
| Alpha 3.0 | Add configurable 2+1 placement across N − M nodes. |
| Alpha 4.0 | Add configurable 2+2 placement across N − M nodes. |

## Open owner decisions

| Decision | Needed for |
|---|---|
| Is the 2^32-items-per-node target metadata-only in 1.1? | D166 item 10 and the scale gate. **Answered: the fill is 1.4, [D192](decisions.md).** |
| Does engine work need to finish before client speed work within 1.1? | D123 ordering under the amended scope in D158. **Answered: no ordering, [D174](decisions.md).** |
| Set the transport decision threshold after the 1.4 baseline. | K275/K279 joined trace and K357 log-placement evidence. |
