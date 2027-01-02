# Releases and packages

The releases are buckets of scope, not a sequence ([D174](decisions.md), [release roadmap](release-roadmap.md)). A package is work on a branch. The release each row ends in is Mike's decision ([D251](decisions.md)).

## Released

### Alpha 1.0

The first alpha. It runs 2+1 (two data fragments and one parity fragment) on 3 to 16 servers. Released Dec 21, 2026. [Release notes](../release-notes/alpha-1.0.md).

### Alpha 1.0.1

Fixes of defects in 1.0. It takes over the stores of 1.0. Released Dec 28, 2026. [Release notes](../release-notes/alpha-1.0.1.md).

### Alpha 1.0.2

Repairs after 1.0.1. Released Dec 29, 2026. [Release notes](../release-notes/alpha-1.0.2.md).

### Alpha 1.0.3

A speed release with two changes in the mount's reading: K668 and the first part of K424 (1,024 remembered views). Released Dec 29, 2026. [Release notes](../release-notes/alpha-1.0.3.md).

### Alpha 1.0.4

A repair release: see the notes for what it repairs and what is left. K593 is not in it. Released Dec 30, 2026. [Release notes](../release-notes/alpha-1.0.4.md).

### Alpha 1.0.5.0

The isolated metadata engine, faster reads and writes on a mount, and repairs. It does not open the stores of 1.0.4. Released Jan 2, 2027. [Release notes](../release-notes/alpha-1.0.5.0.md).

## Packages

| Package | What it is for | State | Page |
| --- | --- | --- | --- |
| 1.0.5.1 (was 1.0.5, [D264](decisions.md)) | Astra's reviewed commits after 1.0.5.0 and the repair of K694 ([D270](decisions.md)). Five small speed changes ([D273](decisions.md)) and two server repairs ([D274](decisions.md)). RDMA speed: K671 is left; three rows were dropped by the 5 % rule, one was not reproduced. | In work since Jan 2, 2027. | [Closing page](2026-12/astra-105-closed-20261229.md) |
| 1.0.6 | Speed on names: a second try of K608, and the unit test of K637. | None now; stays open ([D250](decisions.md)). | [Closing page](2026-12/grok-106-closed-20261229.md) |
| 1.0.7 | Error numbers and time stamps as Linux gives them: K478, K517, K526, K412, K693 ([D269](decisions.md)), and K695 and K696 ([D272](decisions.md)). | Branch `astra/107`, beside 1.0.4. | [Closing page](2026-12/astra-107-closed-20261229.md) |
| 1.0.8 | Many readers on one mount: K604, K607, K665, K667; K322 measured only. | Closed Dec 30, 2026; no change kept. Joined after 1.0.4. | [Closing page](2026-12/grok-108-closed-20261230.md) |
| 1.0.9 | Repairs in the mount (K676, K439, K466) and test tools (K534, K530). | Closed Dec 30, 2026; some changes kept. Joined after 1.0.7. | [Closing page](2026-12/astra-109-closed-20261230.md) |
| 1.0.10 | `open()` while a server is silent (K554), and speed rows kept only from 5 %. | Closed Dec 30, 2026; no product file changes. | [Closing page](2026-12/grok-110-closed-20261230.md) |
| 1.0.11 | Mount repairs (K467, K408) and tests (K213, K479); K644 measured. | Closed Dec 30, 2026; some changes kept. | [Closing page](2026-12/astra-111-closed-20261230.md) |
| 1.0.12 | Continues the mount work of 1.0.10: K554, K277, K669. | Named on the Track lines of those rows; after 1.0.4. | [K554](k/K554.md) |
| 1.0.13 | Continues the mount work of 1.0.11: K439, K467. | Named on the Track lines of those rows; after 1.0.4. | [K439](k/K439.md) |
| 1.0.14 | Continues rows measured in 1.0.9: K380, K435. | Named on the Track lines of those rows; after 1.0.4. | [K380](k/K380.md) |
| 1.0.15 | No row page and no page under `docs/` names it yet. | Not recorded in `docs/`. | none |

The rows of each package are listed by release in [K rows by release](index/k-by-release.md).

## Later releases

### Alpha 1.1

Consolidation and requalification, the storage engine, payload-only fragments with file-name headers, and client throughput work. Design and qualification open. The metadata database isolation work is with Astra ([D231](decisions.md)). [Consolidation](alpha-1.1-consolidation.md), [performance design](alpha-1.1-performance-design.md).

### Alpha 1.2

Closes deferred correctness fixes and verification, including published 1.0 limits. Review draft. [Checklist](alpha-1.2-checklist.md).

### Alpha 1.3

Packed fragment containers, FUSE io_uring qualification, observability and deferred performance investigations. Review draft. [Checklist](alpha-1.3-checklist.md).

### Alpha 1.4

The metadata database by itself, filled to 2^32 items per node and measured there, and call latency. Investigation scheduled; qualification NOTRUN. [Proposal](alpha-1.4-metadata-replication.md).

Alpha 1.5 and later are listed in the [release roadmap](release-roadmap.md).
