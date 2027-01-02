# Alpha release roadmap

**The releases below are buckets of scope, not a sequence ([D174](decisions.md)).** Two tracks proceed in parallel: the
FUSE client with its data path, and the metadata database. Neither waits for the other.

| Release | Purpose | Governing decisions | Page | State |
|---|---|---|---|---|
| Alpha 1.0 | 2+1 on 3 to 16 servers | [D170](decisions.md) | [Release notes](../release-notes/alpha-1.0.md) · [Gate report](2026-12/release-gate-d6c2a095ec2a-20261221.md) | Released Dec 21, 2026 at d6c2a095ec2a |
| Alpha 1.0.1 | Fixes of defects in 1.0; 1.0 stores are taken over | [D191, D198–D222, D224, D225](decisions.md) | [Release notes](../release-notes/alpha-1.0.1.md) · [Gate run](2026-12/gate101-final-run-20261225.md) | Released Dec 28, 2026 at 156e831bb7bd (tag `v1.0.1-alpha`). Final run Dec 27-28 at e94194048dd9: every part ran, parts 4 and 7c red, kept as known limits ([D224](decisions.md)) |
| Alpha 1.0.2 | Repairs after 1.0.1 | [D211, D219, D220, D224, D227, D228, D229, D233, D236 ([K121](k/K121.md)), D237, D238, D241 ([K631](k/K631.md), client repair)](decisions.md) | [Release notes](../release-notes/alpha-1.0.2.md) · [Plan](2026-12/alpha-1.0.2-plan-20261224.md) | Released Dec 29, 2026 at 4cdd730c418f (tag `v1.0.2-alpha`) |
| Alpha 1.0.3 | Speed, two changes in the mount's reading: [K668](k/K668.md) and [K424](k/K424.md) part A (1,024 remembered views) | [D243](decisions.md) | [Release notes](../release-notes/alpha-1.0.3.md) · [Release run](2026-12/gate103-run-20261229.md) | Released Dec 29, 2026 at cb0b11071875 (tag `v1.0.3-alpha`) |
| Alpha 1.0.4 | Repairs, also those that need long tests: the 33 rows whose Track line names 1.0.4 (D243, D249, D252, D257, D258, [K679](k/K679.md)); and metadata database code from `astra/meta-102`, first the part that changes nothing for a normal server ([D253](decisions.md)) | [D227, D230, D233, D235, D238, D241, D243](decisions.md) | [Release notes](../release-notes/alpha-1.0.4.md) · [Release run](2026-12/release-run-104-20261230.md) · [Level 2 run](2026-12/level2-104-20261230.md) | Released Dec 30, 2026 at eb7441bb28df (tag `v1.0.4-alpha`). K593 is not in it. Its rows still read OPEN |
| Alpha 1.0.5.0 | Start using the isolated metadata engine: the metadata database work of `astra/meta-102` | [D264, D265, D266, D267, D269](decisions.md) | [Release notes](../release-notes/alpha-1.0.5.0.md) · [Level 2 run](2027-01/level2-105-results.md) · [IOR run](2027-01/ior-confirm-105.md) | Released Jan 2, 2027 (tag `v1.0.5.0-alpha`); source of 5b7c4a916bc1 |
| Alpha 1.0.5.1 | Astra's reviewed commits after 1.0.5.0, and the repair of [K694](k/K694.md) ([D270](decisions.md)). Five small speed changes: [K697](k/K697.md), [K698](k/K698.md), and one part each of [K596](k/K596.md), [K599](k/K599.md) and [K612](k/K612.md) ([D273](decisions.md)). Two server repairs: [K699](k/K699.md) and [K700](k/K700.md) ([D274](decisions.md)). RDMA speed: [K671](k/K671.md) is left; [K646](k/K646.md), [K279](k/K279.md) and [K321](k/K321.md) dropped by the 5 % rule, [K300](k/K300.md) not reproduced | [D244, D250, D270](decisions.md) | [Closing page of Astra's package](2026-12/astra-105-closed-20261229.md) | In work since Jan 2, 2027: the join's group test and K694's repair |
| Alpha 1.0.6 | Speed on names: a second try of [K608](k/K608.md), and [K637](k/K637.md)'s unit test ([K359](k/K359.md) and [K654](k/K654.md) stopped Dec 29) | [D245, D250](decisions.md) | [Closing page of Grok's package](2026-12/grok-106-closed-20261229.md) | None now; stays open |
| Alpha 1.0.7 | Error numbers and time stamps as Linux gives them: [K478](k/K478.md), [K517](k/K517.md), [K526](k/K526.md), [K412](k/K412.md) (only with an existing request), [K693](k/K693.md), [K695](k/K695.md), [K696](k/K696.md) | [D245, D269, D272](decisions.md) | [Closing page of Astra's package](2026-12/astra-107-closed-20261229.md) | Astra, branch `astra/107` from b1e8ac72db; beside 1.0.4 and 1.0.6 |
| Alpha 1.0.8 | Many readers on one mount: [K604](k/K604.md), [K607](k/K607.md), [K665](k/K665.md), [K667](k/K667.md); [K322](k/K322.md) measured only | [D251](decisions.md) | [Packages 1.0.8 and 1.0.9](2026-12/packages-108-109-20261230.md) | Closed Dec 30: Grok, branch `grok/108`, measured, no change kept ([closing page](2026-12/grok-108-closed-20261230.md)) |
| Alpha 1.0.9 | Repairs in the mount: [K676](k/K676.md), [K439](k/K439.md), [K466](k/K466.md); test tools [K534](k/K534.md), [K530](k/K530.md); [K435](k/K435.md), [K380](k/K380.md) measured, red tests only | [D251](decisions.md) | [Packages 1.0.8 and 1.0.9](2026-12/packages-108-109-20261230.md) | Closed Dec 30: Astra, branch `astra/109` on `astra/107`; K676, K466 (needs a bound on its log lines first), K534 and K530 are joined after 1.0.4 ([closing page](2026-12/astra-109-closed-20261230.md)) |
| Alpha 1.0.10 | Mount: open() while a server is silent ([K554](k/K554.md)); speed, kept only from 5 %: [K277](k/K277.md), [K669](k/K669.md), [K315](k/K315.md) | [D254](decisions.md) | [Packages 1.0.10 and 1.0.11](2026-12/packages-110-111-20261230.md) | Closed Dec 30: Grok, branch `grok/110`, no change kept, a red unit for K554 ([closing page](2026-12/grok-110-closed-20261230.md)) |
| Alpha 1.0.11 | Mount: [K467](k/K467.md), [K408](k/K408.md); tests [K213](k/K213.md), [K479](k/K479.md); [K644](k/K644.md) measured | [D254](decisions.md) | [Packages 1.0.10 and 1.0.11](2026-12/packages-110-111-20261230.md) | Closed Dec 30: Astra, branch `astra/111`; K408 and the test of K213 are joined after 1.0.4 ([closing page](2026-12/astra-111-closed-20261230.md)) |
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
