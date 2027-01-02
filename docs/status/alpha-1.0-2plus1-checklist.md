# Phase 1 — alpha 1.0: finish 2+1 on 3, 4 and larger clusters

**User-directed release scope, October 22, 2026. Status: RELEASED
Dec 21, 2026 at d6c2a095ec2a ([D170](decisions.md), [gate report](2026-12/release-gate-d6c2a095ec2a-20261221.md)).**

**State at the Nov 12 documentation review (devel `01b5591dc`), kept as history:** OPEN.
The former candidate `9bb50fe79` is superseded; scoped results remain tied to
the source that ran. Use the generated K register below for current states
and blocking flags, and the [acceptance matrix](archive/stage1-acceptance-matrix-20261030.md)
for required reruns. No active process is asserted by this checklist.

Phase 1 finishes and qualifies the existing **two data fragments plus one parity
fragment** architecture at every supported cluster size. Completion is the
**alpha 1.0** milestone. Afterwards comes [alpha 1.1 architectural
consolidation](alpha-1.1-consolidation.md), followed by the remaining
[distributed-cluster roadmap](2026-10/distributed-cluster-roadmap-20261022.md).
Alpha 1.1 does not move or waive any task or release gate in this checklist.
The Stage 1 cross-path due-diligence tasks AY–BB below are correctness audits,
not a requirement to complete alpha 1.1 restructuring before alpha 1.0.
This is release sequencing, not a claim that the final D36 design is implemented.
No tag, merge, push, deployment or data deletion is performed by this document.

**Decision (October 22):** the user keeps >4-node clusters in alpha 1.0;
2+2 and broader metadata distribution follow alpha 1.0. The former four-node cap was removed by K28/W151; acceptance of the
supported topologies remains required by A3.

**Historical review (October 22, devel `165689c06`):**
[plan and code review](2026-10/alpha-1.0-plan-review-20261022.md). Main finding: the
code caps a cluster at four nodes (`EFS_MAX_NODES`, voter sets, placement,
client hint checks), so the >4-node column needs an implementation item or a
narrower claim; also a K27 for the ior write regression, the four-node
packing/metadata placement facts for F4, and `EFS_MD_RAFT_N` as a derived
fact under A8.

Moved to [archive](archive/alpha-1.0-checklist-history.md#order-of-work-user-direction-october-22)

## Scope and meaning of done

| Cluster | Phase-1 stripe | What extra nodes must do | Explicit limitation |
| --- | --- | --- | --- |
| 3 nodes | D1, D2, P on three distinct nodes | All three participate in data placement | No spare node is implied; code tolerates one missing fragment for reconstruction |
| 4 nodes | Still D1, D2, P on three distinct nodes per stripe | Placement rotates across all four; the fourth is not a fixed idle spare | **Not 2+2; no two-node-loss protection claim** |
| More than 4 | Still three distinct nodes per stripe | Independent stripes use different subsets across the supported node set | More capacity/work distribution, not stronger per-stripe protection |

Metadata placement follows [D38](decisions.md): in alpha 1.0 every metadata
group has three voters (one loss). For three nodes, both groups use nodes
1–3; for four or more, the default groups use 1–3 and 2–4 (amended Oct 22,
T3). Data placement uses all nodes. Later alphas widen metadata
placement (2.0: 2+2 on four nodes; 3.0/4.0: N − M configurable). Packed
segments are data and follow the data ring across all N nodes in alpha 1.0
(D38, decided Oct 22; W151 sub-item).

This milestone completes current-path correctness, durability and bounded
progress. It does not require the later many-group metadata architecture, a new
2+2 codec, linear throughput scaling or elimination of all local serialization.
Current metadata placement and packed-segment voter restrictions must be measured
and disclosed. A placement restriction must not silently strand capacity or
misreport usable space; correct it or explicitly narrow the alpha support claim.

Unplanned power-loss recovery and automatic repair/rebuild remain deferred under
the existing scope. Controlled missing-fragment decode tests below establish
2+1 reconstruction only; they do not establish whole-system D36 preservation,
metadata quorum availability, or automatic repair. Keep those later gates open.

## K. Stage 1: known defects in the alpha scope

The register is built from the [work queue](work-queue.md) and this session's
findings, as of October 22. Status text there may be older than devel. Each
row is checked again on current devel before work starts.

Current canonical states (Task Y, reviewed devel `9e4d66a8c`):

- **FIXED:** merged implementation and scoped regression evidence; not full alpha acceptance.
- **VERIFIED:** the row's required gate recorded on the frozen candidate; none is newly awarded here.
- **VERIFY:** implementation/safeguards recorded, with the named live recheck or acceptance still owed. For historical incidents such as K11/K12/K21, this does not assert a proven original root cause.
- **DECIDED:** user scope decision, with its D number and limitation.
- **CLOSED:** explicit closure with its reason; not necessarily a code fix.
- **OPEN:** unresolved issue, with `blocks alpha: yes/no` and owner.

Each status cell starts with one plain canonical word, then current evidence,
then its unmodified prior history. A historical FIX/NOTRUN/not-merged phrase
is not the current verdict. Contradictions and scopes are explicitly listed in
[Task Y's reconciliation](2026-10/k-register-reconciled-20261028.md); that report does
not override an evidence-page verdict. **FIXED is not VERIFIED**, and a
structurally reconciled register does not close Stage 1.

Historical October 22 legend (retained):

- **FIX:** an open bug. Fix it, add a regression test, and pass the item's
  gate.
- **VERIFY:** the fix is in devel, but its gate is not recorded on the alpha
  profile (RDMA, direct I/O, `.efs` and packing on, distinct hosts). Run the
  gate on the candidate.
- **DECIDE:** a scope question for the user. Either fix it, or record it as
  an alpha limitation (F4).
- **TEST:** a harness or reporting defect. Fix it before relying on that
  test's verdict.

<!-- K-REGISTER:BEGIN (generated by scripts/check_k_register.py --write) -->
| ID | Title | Kind | State | Blocks alpha | Row |
| --- | --- | --- | --- | --- | --- |
| K1 | efsd stop is unbounded and reports a forced exit as success (W145) | Raft safety / liveness | VERIFIED | yes | [K001](k/K001.md) |
| K2 | Proposal RPC accepts metadata tags this build cannot apply | safety | VERIFIED | yes | [K002](k/K002.md) |
| K3 | W132 `NODE_LEFT` from any connection drops a node | safety | VERIFIED | yes | [K003](k/K003.md) |
| K4 | Client protocol declaration gate accepts undeclared clients | correctness | VERIFIED | yes | [K004](k/K004.md) |
| K5 | Unregistered session identities bypass fencing | correctness | VERIFIED | no | [K005](k/K005.md) |
| K6 | Metadata apply is not fail-closed (W127-W131) | correctness | VERIFIED | yes | [K006](k/K006.md) |
| K7 | W83 transaction decision records are never retired | lifecycle / growth | VERIFIED | yes | [K007](k/K007.md) |
| K8 | W148 modify-under-load returned wrong bytes, correct size, on a never-packed 3.6 MB file | data correctness | VERIFIED | yes | [K008](k/K008.md) |
| K9 | W87 buffered concurrent append loses records under load | data correctness | CLOSED | no | [K009](k/K009.md) |
| K10 | a program that calls fork() while another of its threads is in read() can find old bytes in its read buffer (a limit of the Linux kernel with FUSE; accepted, not repaired) | data correctness | DECIDED | no | [K010](k/K010.md) |
| K11 | Span committed but fragment PUTs never landed (W55) | data correctness | VERIFIED | yes | [K011](k/K011.md) |
| K12 | open() with O_CREAT and O_EXCL on a new name returned EEXIST, long ago and not reproduced since | correctness | CLOSED | no | [K012](k/K012.md) |
| K13 | Folded span retry resurrects after history eviction (W88, W86) | publication correctness | VERIFIED | yes | [K013](k/K013.md) |
| K14 | Multi-chunk publication is not atomic (torn reads, W77) | integration gap | VERIFIED | yes | [K014](k/K014.md) |
| K15 | Append reservation replay across leader changes; slow REPORT (W64, W52) | correctness | FIXED | no | [K015](k/K015.md) |
| K16 | Fragment integrity is not bound to identity (W75) | integrity | VERIFIED | yes | [K016](k/K016.md) |
| K17 | STALE replay convergence: C1 passed, pub-stale criterion open (0a, D27) | correctness | VERIFIED | yes | [K017](k/K017.md) |
| K18 | Fold/GC data loss (W54, W38): distinct-host RDMA gate not run | correctness | VERIFIED | yes | [K018](k/K018.md) |
| K19 | GC final drain and lost-ledger reconciliation (W61, W62, W63) | reclaim correctness | VERIFIED | yes | [K019](k/K019.md) |
| K20 | the capacity that df and the status show must be right for any number of servers; open: a full server makes fsync() wait 30 s and return EIO instead of ENOSPC | correctness | VERIFY | no | [K020](k/K020.md) |
| K21 | Concurrent RDMA failures and blocked clean stop (W119, W65) | correctness / liveness | VERIFIED | yes | [K021](k/K021.md) |
| K22 | Raft follower memory and lag are not bounded (W23) | resource bound | VERIFIED | yes | [K022](k/K022.md) |
| K23 | not in the alpha by decision: a test with real power cuts and automatic repair | durability scope | DECIDED | no | [K023](k/K023.md) |
| K24 | W149 `EFS_KV_COMPACT_DIE` exits the daemon in normal builds | build hygiene / safety | VERIFIED | yes | [K024](k/K024.md) |
| K25 | W135–W139, W141, W120, W150 test harness and reporting defects | test correctness | VERIFIED | no | [K025](k/K025.md) |
| K26 | LeakSanitizer aborts on node9900/node9901; F1 needs a working leak check | environment | VERIFIED | no | [K026](k/K026.md) |
| K27 | ior easy write on `d94ca85bf` is 710–863 MiB/s against 1,329 MiB/s on `08cc16af4`, same cluster, thr | regression, unattributed | CLOSED | no | [K027](k/K027.md) |
| K28 | clusters larger than four members (cap raised to 16) | implementation gap / scope | VERIFIED | yes | [K028](k/K028.md) |
| K29 | Append path stalls near zero for minutes without a leader change | availability / performance | CLOSED | no | [K029](k/K029.md) |
| K30 | Intermittent `make test` failures on devel on amd (32 CPU; Oct 23, merged `9b38af915`, full suite 1, | test correctness | VERIFIED | no | [K030](k/K030.md) |
| K31 | RDMA clients lost larger replies when the mount session started before the daemon fork | correctness / transport, alpha blocker | VERIFIED | no | [K031](k/K031.md) |
| K32 | ior easy write fell from ~1.3 GiB/s to ~0.36–0.5 GiB/s after the fourth wave; reads unchanged | performance regression (Stage 3 by D50) | DECIDED | no | [K032](k/K032.md) |
| K33 | Simple startup and safe online node addition incomplete (W157) | scope / implementation gap, alpha blocker | VERIFIED | yes | [K033](k/K033.md) |
| K34 | Acknowledged files unreadable (EIO) while one member stops in order | single-loss availability, alpha blocker | VERIFIED | yes | [K034](k/K034.md) |
| K35 | fsync returns EIO while any storage member is down (F22) | availability / durability contract, alpha blocker | VERIFIED | yes | [K035](k/K035.md) |
| K36 | Store stays recovery uncertain after an unclean stop; fsync EIO (F23) | durability / availability, alpha blocker | VERIFIED | no | [K036](k/K036.md) |
| K37 | Packed segment with a missing fragment is never re-protected | durability, alpha blocker | VERIFIED | yes | [K037](k/K037.md) |
| K38 | ior hard shared-file write returns EIO after a STALE REPORT (W161) | data correctness / error resolution, alpha blocker | VERIFIED | yes | [K038](k/K038.md) |
| K39 | write and fsync return EIO with one member down on a 4-member cluster | data path / availability with one member down, alpha blocker | VERIFIED | yes | [K039](k/K039.md) |
| K40 | Two FUSE clients writing one shared file get EIO from unit BUSY (W162) | data path / publication unit ABORT, alpha blocker | VERIFIED | yes | [K040](k/K040.md) |
| K41 | Packer writes a segment degraded to a member stopped 27 s earlier | single-loss durability of acknowledged small files, alpha blocker candidate | VERIFIED | yes | [K041](k/K041.md) |
| K42 | Clean unmount fails its session revoke with BUSY (append-reap-owed) | clean client stop (E2), alpha blocker | VERIFIED | no | [K042](k/K042.md) |
| K43 | write returns EBUSY and close EIO when one of six members is SIGKILLed | data path / availability with one member down | VERIFIED | yes | [K043](k/K043.md) |
| K44 | Retired-seed MKFS answers BUSY after online addition (W167) | membership / management routing (K33), liveness | VERIFIED | yes | [K044](k/K044.md) |
| K45 | a delayed AppendEntries below an installed snapshot fenced the follower's storage | Raft safety / availability | VERIFIED | yes | [K045](k/K045.md) |
| K46 | a replica with raft-resync pending could still become leader | Raft safety | VERIFIED | yes | [K046](k/K046.md) |
| K47 | a packed read with a returned holder, one valid fragment and one absent fragment returned EIO | single-loss availability (packed files) | VERIFIED | yes | [K047](k/K047.md) |
| K48 | Healthy-quorum listing misses a name with one replica halted (W130) | directory enumeration / availability with one replica halted | VERIFIED | no | [K048](k/K048.md) |
| K49 | RDMA request dispatch uses misaligned casts and UBSan stops the daemon | RDMA request safety / availability | VERIFIED | yes | [K049](k/K049.md) |
| K50 | RMDIR returns EBUSY after a fixed sixteen-attempt admission BUSY cap | namespace availability under pressure | VERIFIED | yes | [K050](k/K050.md) |
| K51 | Task L | shutdown lifetime safety | VERIFIED | yes | [K051](k/K051.md) |
| K52 | eight read-backs right after write(), fsync() and close() differed once, with eight writers on four hosts; exact later checks of all files matched (counted under K10) | read-after-write correctness | DECIDED | no | [K052](k/K052.md) |
| K53 | ORCD dd-profile full gate (fcstor007, `3769f44bb`) | quota admission correctness | CLOSED | yes | [K053](k/K053.md) |
| K54 | a clean unmount failed at the session revoke while one member was down | clean stop with one member down | VERIFIED | yes | [K054](k/K054.md) |
| K55 | (Task AI) fsync() returned EIO with one slow COMMIT although two fragments were durable | slow-member fsync availability / bounded durable marking | VERIFIED | no | [K055](k/K055.md) |
| K56 | `make asan-check` fails five tests at startup (`env_removed`, `k36_recovery`, `k36_segment_recovery` | sanitizer tooling / startup | VERIFIED | no | [K056](k/K056.md) |
| K57 | Task AY audit | upload completion / segment placement | VERIFIED | no | [K057](k/K057.md) |
| K58 | Task AZ audit | durability / destructive action on unproven evidence | VERIFIED | no | [K058](k/K058.md) |
| K59 | Task BA audit | deletion non-resurrection / packed storage | VERIFIED | no | [K059](k/K059.md) |
| K60 | Task BA audit | quota accounting / recovery and reclaim | VERIFIED | no | [K060](k/K060.md) |
| K61 | Task BA audit | deletion non-resurrection / ordinary objects | VERIFIED | no | [K061](k/K061.md) |
| K62 | (Task BB) stale cached metadata hid a peer's chmod/chown/truncate and exposed discarded bytes after shrink and regrow | client metadata / data visibility | VERIFIED | yes | [K062](k/K062.md) |
| K63 | (Task BB) a same-value chmod/chown/truncate skipped the owner, and the cached type could refuse unlink/rmdir | client mutation authority | VERIFIED | yes | [K063](k/K063.md) |
| K64 | (Task BB) access() was granted from a stale writable cached row | permission / namespace authority | VERIFIED | yes | [K064](k/K064.md) |
| K65 | Task AN | storage PUT / correctness | VERIFIED | no | [K065](k/K065.md) |
| K66 | (Task EIO) an accepted O_APPEND write could fail after its reservation committed | append / correctness | VERIFIED | yes | [K066](k/K066.md) |
| K67 | Task EIO | truncate / latency | VERIFIED | no | [K067](k/K067.md) |
| K68 | Task EIO | read cache / performance | VERIFIED | no | [K068](k/K068.md) |
| K69 | (Task EIO) close() returned EIO after open because the cached row could be evicted during OPEN | client OPEN / correctness | VERIFIED | yes | [K069](k/K069.md) |
| K70 | (Task EIO) open(O_CREAT) that raced an existing file skipped the normal open path | client CREATE / correctness | VERIFIED | yes | [K070](k/K070.md) |
| K71 | Task EIO | client lease cleanup / liveness | VERIFIED | no | [K071](k/K071.md) |
| K72 | Task AE | availability / logging | VERIFIED | no | [K072](k/K072.md) |
| K73 | Pre-existing reclaim-journal `rj.recovered` increment raced its status reader (TSan). | diagnostic counter data race | VERIFIED | no | [K073](k/K073.md) |
| K74 | (Task AO) readdir() missed a name during a committed cross-group directory migration | directory visibility / correctness | VERIFIED | yes | [K074](k/K074.md) |
| K75 | moving a large directory to another metadata group: two server steps handed the work to each other until the server's memory pool was used up | metadata migration / availability | VERIFY | no | [K075](k/K075.md) |
| K76 | Task AO | metadata migration / correctness | VERIFIED | no | [K076](k/K076.md) |
| K77 | Task AO | locks / correctness | VERIFIED | no | [K077](k/K077.md) |
| K78 | Task AO | namespace admission / availability | VERIFIED | no | [K078](k/K078.md) |
| K79 | Task BI/AE | availability / logging | VERIFIED | no | [K079](k/K079.md) |
| K80 | Task BI/AB | availability / logging | VERIFIED | no | [K080](k/K080.md) |
| K81 | Task BL | availability / logging | VERIFIED | no | [K081](k/K081.md) |
| K82 | Task BR (batch F rehearsal, TSan lane) | recovery / data race | VERIFIED | no | [K082](k/K082.md) |
| K83 | Task BR | client / data race | VERIFIED | no | [K083](k/K083.md) |
| K84 | Task BR | kv / undefined behaviour | VERIFIED | no | [K084](k/K084.md) |
| K85 | Task BM | observability / segment rebuild | VERIFIED | no | [K085](k/K085.md) |
| K86 | Task CE | session admission / namespace create under load | VERIFIED | no | [K086](k/K086.md) |
| K87 | Task CI | durability / PUT syncer | VERIFIED | no | [K087](k/K087.md) |
| K88 | Task CJ | client write publication / single-writer data loss, alpha blocker | VERIFIED | no | [K088](k/K088.md) |
| K89 | Task DA | raft / commit propagation latency | VERIFIED | no | [K089](k/K089.md) |
| K90 | Task DA | client unmount / drain after a refused write | VERIFIED | no | [K090](k/K090.md) |
| K91 | Task DH | membership / HELLO relay, stop latency | VERIFIED | no | [K091](k/K091.md) |
| K92 | Task DH | client read / stale-map retry latency | FIXED | no | [K092](k/K092.md) |
| K93 | Task DH, TSan on `tests/test_member_limit.py` (node9900, base `104eb5e10` and fixed tree alike) | server membership store / data race | VERIFIED | no | [K093](k/K093.md) |
| K94 | Task DH | daemon peer pool / RDMA setup under a spent read-proof budget | VERIFIED | no | [K094](k/K094.md) |
| K95 | Task DJ | mgmt status / metadata group leader | VERIFIED | no | [K095](k/K095.md) |
| K96 | Task DQ (follow-up of Task DK's `efs-bench` measurement) | peer pool / PUT authority / availability | VERIFIED | no | [K096](k/K096.md) |
| K97 | Task DR (follow-up of Task DQ) | client / data race | VERIFIED | no | [K097](k/K097.md) |
| K98 | Task DS (follow-up of Task DR) | server / data race | VERIFIED | no | [K098](k/K098.md) |
| K99 | Follow-up of Task DS | server / data race | VERIFIED | no | [K099](k/K099.md) |
| K100 | Task DX (follow-up of Task DU, K94 "Limits") | server, client / transport | VERIFIED | no | [K100](k/K100.md) |
| K101 | Task EC (found by the before-reading of the `.find` result cache ownership pilot) | client / FUSE `.find` | VERIFIED | no | [K101](k/K101.md) |
| K102 | Failed write of a removed inode is retried forever; clean stop refused | client write-back / clean stop, alpha blocker | VERIFIED | yes | [K102](k/K102.md) |
| K103 | Task FB (found while diagnosing K38, Nov 10) | performance / Raft read path | VERIFIED | no | [K103](k/K103.md) |
| K104 | Wave 70 merge gate (Nov 10, node9900, `b4bafedae`) | availability with one member unresponsive | VERIFIED | no | [K104](k/K104.md) |
| K105 | Packer read error on a fresh small file fails D4 (cause inferred) | packer / small-file read, possibly data availability | VERIFIED | no | [K105](k/K105.md) |
| K106 | Request in flight to a halted member waits the 30 s transport timeout | availability with one member unresponsive | VERIFIED | yes | [K106](k/K106.md) |
| K107 | Wave 72 merge (Nov 10, amd, TSan lane) | server / Raft host view, TSan lane | VERIFIED | no | [K107](k/K107.md) |
| K108 | Snapshot import holds the whole key diff in memory (13.41 GiB peak) | server / resource bound | VERIFIED | yes | [K108](k/K108.md) |
| K109 | with one server of three running but stalled, every clean unmount failed after 15 s although the other two servers finished their part (repaired; wider check owed) | server, client / clean stop with one member slow | VERIFY | no | [K109](k/K109.md) |
| K110 | fsync returns EIO after sequential SIGKILLs of members | durability proof / fsync availability across member restarts | VERIFIED | yes | [K110](k/K110.md) |
| K111 | fsync stays EIO for good after a second kill inside a barrier window | durability proof / fsync availability across member restarts | VERIFIED | yes | [K111](k/K111.md) |
| K112 | One of three RDMA stop loops refused 20 of 20 clean stops (20 s budget) | clean stop on a healthy cluster / transaction retry | VERIFIED | yes | [K112](k/K112.md) |
| K113 | Snapshot rejoin never completes under sustained load (import restarts) | server / Raft snapshot rejoin under load | VERIFIED | no | [K113](k/K113.md) |
| K114 | Reply waits outside the K106 (a) cut still last the 30 s timeout | availability with one member unresponsive | VERIFIED | yes | [K114](k/K114.md) |
| K115 | TCP receive ignores its receive timeout under an RPC deadline | client / transport bounds | VERIFIED | no | [K115](k/K115.md) |
| K116 | After a restart older folded L0 values win over a newer flush | kv / LSM manifest order at load | VERIFIED | no | [K116](k/K116.md) |
| K117 | Recovery ledger sweep removed the temp file of a seal in progress | server / recovery sweep (K36) | VERIFIED | no | [K117](k/K117.md) |
| K118 | Local fragment rebuild skipped the degraded-mark check and retire mark | server / rebuild onto the rebuilding node (rest of K61) | VERIFIED | no | [K118](k/K118.md) |
| K119 | A failed snapshot import blocks the member until a leader sends an image | server / Raft snapshot import, failed state | VERIFIED | no | [K119](k/K119.md) |
| K120 | A blocking FLOCK that is sent again queues a second waiter | client, metadata / file locks under retry | VERIFIED | no | [K120](k/K120.md) |
| K121 | a later, confirmed write could be lost when a truncate() its caller had given up was applied afterwards | client, metadata / late execution after a failed retry | VERIFIED | yes | [K121](k/K121.md) |
| K122 | a late repeat of a write's metadata report can put an older version of a 128 KiB part over a newer one (repaired) | client, metadata / publication under retry | VERIFY | no | [K122](k/K122.md) |
| K123 | TSan lane: packer moves none of the refused files after a member returns | test lane / packer after a member returns (TSan only) | VERIFIED | no | [K123](k/K123.md) |
| K124 | TSan: unsynchronized retire counters (finisher against recovery thread) | data race on statistics counters (TSan lane) | VERIFIED | no | [K124](k/K124.md) |
| K125 | fsync in a member outage is EIO although the missing slot was rebuilt | durability proof / fsync availability across member restarts | VERIFIED | yes | [K125](k/K125.md) |
| K126 | on a file with a second hard link, an unlink() that returned EBUSY to the program is carried out later, when the stalled server wakes up: it removes the name although the program wrote the file since | client, metadata / late execution after a failed retry | OPEN | no | [K126](k/K126.md) |
| K127 | A dirty member at the image's own index is not repaired by that image | server / Raft snapshot import, failed state | VERIFIED | no | [K127](k/K127.md) |
| K128 | utimens on a file under write returns EIO and stalls the writer | metadata / transaction under concurrent publication | VERIFIED | yes | [K128](k/K128.md) |
| K129 | An idle appender with its file open makes other clients' appends fail | client, metadata / append reservation across clients | CLOSED | no | [K129](k/K129.md) |
| K130 | A whole-chunk rewrite after a small write of the chunk fails fsync | client, metadata / publication of a rewrite over a span | VERIFIED | no | [K130](k/K130.md) |
| K131 | open() fails ENOENT while another mount renames over the name | client, namespace / rename atomicity across mounts | VERIFIED | no | [K131](k/K131.md) |
| K132 | A session's own append and REPORT transactions block each other | server, metadata / transaction intents on the session row | VERIFIED | yes | [K132](k/K132.md) |
| K133 | Stores grow without bound while mounted clients rewrite one chunk | server, storage / collection of rejected and replaced objects | VERIFIED | yes | [K133](k/K133.md) |
| K134 | A writer is starved beside a continuous utimens loop on its file | client, metadata / fairness between a publication and a metadata transaction | VERIFIED | no | [K134](k/K134.md) |
| K135 | A refused full-chunk PUT leaves its cache entry clean, never retried | client, data safety / write-back cache | VERIFIED | yes | [K135](k/K135.md) |
| K136 | An apply reads the other Raft group: members diverge at one index | server, metadata / replicated state machine determinism | VERIFIED | no | [K136](k/K136.md) |
| K137 | Two mounts appending to shared files stall and fail with EIO | client, metadata / append reservation between two sessions | VERIFIED | yes | [K137](k/K137.md) |
| K138 | Unlink or rmdir racing the start of a directory split returns EIO once | server, metadata / directory split | VERIFIED | no | [K138](k/K138.md) |
| K139 | A member deletes a fragment for any well-formed ticket from any peer | server, storage / trust of orphan delete requests | VERIFIED | yes | [K139](k/K139.md) |
| K140 | K133 stream certificate files are never removed | server, storage / metadata files of the stream floor | VERIFIED | no | [K140](k/K140.md) |
| K141 | TSan lane cannot build test_apply_ring on amd: metrics.c unused result | tests, sanitizer lane build / compiler warning | CLOSED | no | [K141](k/K141.md) |
| K142 | Appenders waiting on a shared file are served in no order | client and server, append fairness / shared-file appends | VERIFIED | no | [K142](k/K142.md) |
| K143 | Ordered appends hand a shared file over after one or two records | client, append throughput / shared-file appends under the K142 queue | VERIFIED | no | [K143](k/K143.md) |
| K144 | A returning member served wrong bytes for an acknowledged file shortly after restart | server, member catch-up / read readiness after restart (E3) | VERIFIED | yes | [K144](k/K144.md) |
| K145 | qualify.py loopback stop gates refuse the stop when the caller's TMPDIR differs | harness, `scripts/qualify.py` loopback gates / client stop control socket | VERIFIED | yes | [K145](k/K145.md) |
| K146 | The K5 fence gate's POSIX step fails flock_unlock_on_close with EAGAIN | client, flock release on close / the K5 session fence gate | VERIFIED | yes | [K146](k/K146.md) |
| K147 | The D4 gate gets ENOSPC on five loopback members far below quota | server, space admission under create load / the D4 progress gate | VERIFIED | yes | [K147](k/K147.md) |
| K148 | A REPORT retried after its coordinator was SIGKILLed answers BUSY for 7 s | server, metadata / transaction recovery after a coordinator kill | VERIFIED | yes | [K148](k/K148.md) |
| K149 | A rename reads the victim's inode row before its group's ReadIndex | server, metadata / late execution guard (K121, K126) | VERIFIED | yes | [K149](k/K149.md) |
| K150 | Receipt windows on inode shards are never collected | server, metadata / per-session receipt state growth (K114) | VERIFIED | no | [K150](k/K150.md) |
| K151 | The packer runs about 50 s behind on files it may already pack | server, packing throughput under a small-file create load (D4) | DECIDED | no | [K151](k/K151.md) |
| K152 | fsync returns EIO when two forwarded batches of one REPORT are answered STALE after applying | client, metadata / REPORT retry loop under lost replies (K122 family) | VERIFIED | no | [K152](k/K152.md) |
| K153 | A write under capacity pressure polls with 100 ms sleeps for up to 30 s | client, write admission under pressure (rule: no sleep-poll loops) | VERIFIED | no | [K153](k/K153.md) |
| K154 | A remove retried after a split to another group can delete a re-created name | server, metadata / op-id receipts across groups after a directory split | VERIFIED | no | [K154](k/K154.md) |
| K155 | No server-side way to find the session that holds an append reservation | operations, mgmt / the operator fence of a dead appender (K129) | VERIFIED | no | [K155](k/K155.md) |
| K156 | A LOOKUP of an existing directory can return EIO with no cause logged | server, metadata / LOOKUP during a directory split under load | VERIFIED | yes | [K156](k/K156.md) |
| K157 | Client stop returns while the old efs-fuse still holds the mount lock | operations, client stop and restart (E2) | VERIFIED | yes | [K157](k/K157.md) |
| K158 | link() on a symbolic link made a link to the target instead of the symbolic link, once in the POSIX suite; not seen in 2,000 further runs | client or metadata, POSIX link semantics for symlinks | OPEN | no | [K158](k/K158.md) |
| K159 | An open that meets a second replacement of the name returns ESTALE | client, namespace / open under repeated rename over the name (residue of K131) | VERIFIED | no | [K159](k/K159.md) |
| K160 | TSan data race between host_hosts and attach_replica | server, membership learning against request routing (TSan) | VERIFIED | no | [K160](k/K160.md) |
| K161 | A create returns ENOENT right after a successful mkdir of its parent, under load | client or metadata, namespace / read-your-writes after mkdir | VERIFIED | yes | [K161](k/K161.md) |
| K162 | An unlock while the same descriptor's lock request waits later releases the granted lock | client, flock / mutual exclusion across descriptors | VERIFIED | no | [K162](k/K162.md) |
| K163 | A session fence right after a member is killed can end incomplete with NOT_PRIMARY | operations, mgmt / session fence with one member down (K54 gate) | VERIFIED | yes | [K163](k/K163.md) |
| K164 | A create during rmdir's emptiness check can outlive the directory | namespace, create against the rmdir handler's emptiness check (reproduced Nov 23) | VERIFIED | yes | [K164](k/K164.md) |
| K165 | Rename over a file truncated in a loop is retried about six times | metadata, rename against concurrent writes to the replaced file (cost, not correctness) | VERIFIED | no | [K165](k/K165.md) |
| K166 | A rename into a hashed directory can slip past its rmdir's guard | namespace, rename into a HASHED directory against its rmdir (reproduced Nov 23) | VERIFIED | yes | [K166](k/K166.md) |
| K167 | A write to a file that another client renames over can return EIO | client or metadata, write against a rename over the same name on another mount | VERIFIED | no | [K167](k/K167.md) |
| K168 | A NOT_PRIMARY hint can name a member that is down | server, leader hints with one member down | VERIFIED | no | [K168](k/K168.md) |
| K169 | A finished `.efs` query can leak its server stream; new queries stall 8 to 24 s | client and server, `.efs` query export sessions under concurrent queries | VERIFIED | no | [K169](k/K169.md) |
| K170 | A write under client cache pressure fails with ENOMEM instead of waiting | client, write admission under dcache pressure (16 parallel writers on one mount) | VERIFIED | no | [K170](k/K170.md) |
| K171 | close() returns EIO after a PUT stays BUSY for the 8 s flush deadline (seen over RDMA) | client, put-ticket admission and the synchronous flush at close | VERIFIED | yes | [K171](k/K171.md) |
| K172 | write() returns EAGAIN or a partial write when the store is slow | client, write admission deadline against a slow store (4 tasks per mount) | VERIFIED | yes | [K172](k/K172.md) |
| K173 | The `d4-progress` drain passes or fails on a race between the index and idle pack compaction | live gate criterion (qualify `d4-progress`), with one unexplained packer figure | VERIFIED | yes | [K173](k/K173.md) |
| K174 | A mount that renamed a file keeps its old size after another mount truncates it, and its next write puts the old length back | client, attribute overlay after a rename (two mounts) | VERIFIED | yes | [K174](k/K174.md) |
| K175 | A LOOKUP waits for a read-index inside a KV scan while apply needs that scan's lock; the member stalls 400 ms per wait | server, metadata read path against apply (member-wide stall) | VERIFIED | yes | [K175](k/K175.md) |
| K176 | A write to a full store returns EAGAIN or a short count, not ENOSPC | client, write admission on a full cluster | VERIFIED | yes | [K176](k/K176.md) |
| K177 | A lazily detached client outlives its members, and `client.sh stop` reports success without reaching it | client teardown and the stop tool | VERIFIED | no | [K177](k/K177.md) |
| K178 | The soak gate inside the RDMA qualify cells runs over TCP | live gate coverage (qualify matrix, RDMA cells) | VERIFIED | no | [K178](k/K178.md) |
| K179 | Pack compaction starves behind 64 candidates it cannot move | server, pack compaction scheduling | VERIFIED | no | [K179](k/K179.md) |
| K180 | A pack admission reported failed but committed stays pending until the leader changes | server, pack ledger | VERIFIED | no | [K180](k/K180.md) |
| K181 | Pack compaction copies sources in part, so dead bytes rise before they fall | server, pack compaction (space during compaction) | VERIFIED | no | [K181](k/K181.md) |
| K182 | Five functions exceed their stack-frame limits when built with gcc 15.2 | build, stack frame sizes across compilers | VERIFIED | no | [K182](k/K182.md) |
| K183 | The 4 hour endurance soak fails its memory plateau rule (18 of 97 windows) | endurance soak, member memory over time (rule or leak not separated) | VERIFY | no | [K183](k/K183.md) |
| K184 | A create answered STALE is not retried and reaches the application as EIO | client, create under concurrent directory changes | VERIFIED | yes | [K184](k/K184.md) |
| K185 | A read that races another client's truncate returns the old length with zeros past the new end | client, read path against a concurrent truncate or shrink from another mount | VERIFIED | yes | [K185](k/K185.md) |
| K186 | One read() split into several requests returns old data cut short while another client truncates the file | client, read path: one application read against a concurrent truncate, shrink or rewrite from another mount | DECIDED | no | [K186](k/K186.md) |
| K187 | A descriptor held open does not see another client's append until the next fstat or open | client, read path: the cached file size of an open descriptor | VERIFIED | no | [K187](k/K187.md) |
| K188 | A client's unflushed write puts a file's old length back after another client truncated it | client, size of a file with unpublished data (two clients) | VERIFIED | yes | [K188](k/K188.md) |
| K189 | Two calls that create the same name can both succeed (mkdir, create, symlink, link) | server, mkdir transaction (two clients, mount root or a spreading directory) | VERIFIED | yes | [K189](k/K189.md) |
| K190 | A read during another client's rewrite can return the new length with blocks of zeros inside | client, what a report publishes while a write is in flight (two clients) | VERIFIED | yes | [K190](k/K190.md) |
| K191 | A failed O_APPEND write leaves NUL bytes of its full length in the file | client and server, append reservation sent at the end of the write deadline | VERIFIED | yes | [K191](k/K191.md) |
| K192 | mknod() of a new regular file returns ENOMEM after about 130 calls in a burst | client, create slots held by mknod (one thread, healthy cluster) | VERIFIED | yes | [K192](k/K192.md) |
| K193 | rename(), rmdir() and unlink() against a concurrent change of kind: EINVAL, and unlink() could remove a new directory | server and client, errno of rename against a concurrent mkdir of the target name | VERIFIED | no | [K193](k/K193.md) |
| K194 | Another client's O_APPEND write fails with EIO while an append sits half-finished on the server | server and client, completion of an O_APPEND write (two clients on one file) | VERIFIED | yes | [K194](k/K194.md) |
| K195 | A client with unflushed data reads a file's old length after another client truncated it | client, read path of a client that holds unpublished data for the file (two clients) | VERIFIED | no | [K195](k/K195.md) |
| K196 | A metadata group stops applying under 32 concurrent appenders on one mount | server, metadata transaction commit (one mount, three members on one host) | VERIFIED | yes | [K196](k/K196.md) |
| K197 | A background efs-fuse mount over software RDMA fails at once | client start-up over RDMA (the RDMA device is opened before the process forks) | VERIFIED | no | [K197](k/K197.md) |
| K198 | The client process efs-fuse grows to about 480 MiB under steady load; what bounds it is not known | client memory (one mount under a create, write, fsync, rename, read, unlink loop) | VERIFY | no | [K198](k/K198.md) |
| K199 | A committed entry that cannot be applied is retried silently for ever | server, apply of a committed log entry (fail-closed rule) | VERIFIED | yes | [K199](k/K199.md) |
| K200 | An earlier buffered write() replaces another client's later, fsynced pwrite() of the same bytes | client write buffering, two clients writing one byte range without a lock | CLOSED | no | [K200](k/K200.md) |
| K201 | After a forced unmount of a full mount, bytes write() accepted read back as zeros with no error | client, the file size a flush publishes (a size claim past bytes that are not stored yet) | VERIFIED | yes | [K201](k/K201.md) |
| K202 | With one member hung, a background mount fails after 30 s and a foreground mount takes 104 s | client start-up (discovery, bootstrap and view waits against a member that accepts connections and does not answer) | VERIFIED | yes | [K202](k/K202.md) |
| K203 | A read returns another client's bytes over this client's own unflushed pwrite() | client read path, a read-cache hit against this client's unflushed data (two clients) | VERIFIED | yes | [K203](k/K203.md) |
| K204 | ftruncate() returned EBUSY while a metadata group changed its leader | client, the errno of a truncate during a leader change (one client) | VERIFIED | yes | [K204](k/K204.md) |
| K205 | write() returns EIO, EAGAIN or a short count after 30 s while one of three members is stopped | availability with one member unresponsive (client write path, one mount) | VERIFIED | no | [K205](k/K205.md) |
| K206 | rename() or link() cuts unflushed write()s off an open file: fsync() returns 0 and the bytes are gone | client, namespace call against buffered writes (data loss, one mount with a second mount changing the name) | VERIFIED | yes | [K206](k/K206.md) |
| K207 | open(O_TRUNC) beside a writer on the same mount lets cut bytes come back after an extend | client, truncate at open against writes in flight (one mount; shown by a second mount extending the file) | VERIFIED | yes | [K207](k/K207.md) |
| K208 | write() blocks up to 30 s and returns EIO on a healthy cluster while another client shrinks the file again and again | client, a flush made stale by another client's truncate (two mounts, no fault) | VERIFIED | yes | [K208](k/K208.md) |
| K209 | A committed write is refused by one server for as long as watched: read() returns EBUSY, fsync() EIO, beside ftruncate() | server, a publication against a shrink of the same file (two clients) | VERIFIED | yes | [K209](k/K209.md) |
| K210 | link() sent a second time while the first copy is still served returns EEXIST for the link it made | server, a repeated namespace request across a leader change (one client) | VERIFIED | no | [K210](k/K210.md) |
| K211 | pwrite() beside another mount's O_APPEND write() on one file: fsync() returns EIO (at the end: both mounts; below the size or past the end: the pwrite() mount) | client and server, publication beside an open append reservation of another client | VERIFIED | yes | [K211](k/K211.md) |
| K212 | read() in 4 KiB steps of a file written by O_APPEND writers takes about 5 ms per call | client, read path over append records (performance) | VERIFIED | no | [K212](k/K212.md) |
| K213 | Five tests failed once or a few times under load with no error returned to an application | tests under load; member and daemon behaviour, causes unknown | OPEN | no | [K213](k/K213.md) |
| K214 | read() can leave old bytes in a partial page (first or last) of the caller's buffer when the process forks during the call (every open uses direct I/O) | client and kernel: FUSE direct I/O with fork() in the reading process (limit for applications) | CLOSED | no | [K214](k/K214.md) |
| K215 | a late repeat of one step of committing a write, arriving after the write was committed, can leave a file answering EBUSY (by reading and server-level probes, not seen on a mount) | server, a delayed first copy of a transaction step (three orders, apply level) | OPEN | no | [K215](k/K215.md) |
| K216 | test_pump_logging fails when a member serves its first data request in the last 5 s before the test reads the logs | test, a known window of its own check (member I/O statistics line) | VERIFIED | no | [K216](k/K216.md) |
| K217 | After fsync() fails with EIO, the writer's mount keeps returning the dropped bytes from read(), also over another mount's later write | client, read cache after a given-up publication (one mount shows bytes that are not in the file) | VERIFY | no | [K217](k/K217.md) |
| K218 | utimens() returns EBUSY on a healthy cluster when eight processes set times on eight files through one mount | server answers busy on the mount's own operation-id record; the mount's window of 16 operation ids then refuses other calls | VERIFIED | yes | [K218](k/K218.md) |
| K219 | O_APPEND write() and fsync() return EIO or a short count with no member down when a server step of the append comes more than 5 s after the one before | server, the 5 s transaction scan against a transaction its own member still drives (forced with a hold) | VERIFIED | yes | [K219](k/K219.md) |
| K220 | Every write() by a non-root process waits for one attribute read from the metadata member first: 4 KiB writes run at one eighth of the earlier rate | client, write path: set-ID clearing before a write asks the metadata member each time (performance; by reading also availability) | VERIFY | no | [K220](k/K220.md) |
| K221 | rename() onto a name that another mount unlinks during the call fails with ENOENT and leaves the source in place | server, rename against a concurrent unlink of its destination (wrong errno, the rename has no effect) | VERIFIED | yes | [K221](k/K221.md) |
| K222 | fsync() after every small write() uploads the whole 128 KiB chunk again: 48 times the data for 4 KiB writes | client, write path cost of a durable small write (performance) | OPEN | no | [K222](k/K222.md) |
| K223 | SIGTERM to efsd while another member is frozen ends as a forced stop, exit status 3 after 50 s, in about 1 stop of 30 | server, shutdown: a peer dial that the stop cannot cut (operator-visible; no data effect seen) | VERIFIED | no | [K223](k/K223.md) |
| K224 | The client process efs-fuse died with SIGSEGV in a truncate (inode table read): every later call on the mount returns ENOTCONN | client, local inode table: a reader without the lock that covers a slab being freed or replaced (by the backtrace; not shown) | VERIFIED | no | [K224](k/K224.md) |
| K225 | fsync() returns 0 but a whole-chunk write() that was patched before it is not stored: older bytes or zeros come back | client, write cache: replay of a refused publication (stored data loss, one mount, healthy cluster) | VERIFIED | yes | [K225](k/K225.md) |
| K226 | fcntl() record locks are not released when the holder closes the file, exits or is killed: another process waits in F_SETLKW without end | client and server, advisory record locks (POSIX lock release at close and at process end) | VERIFIED | yes | [K226](k/K226.md) |
| K227 | fcntl(F_UNLCK) on part of a locked range returns 0 but frees nothing: the whole range stays locked | server, advisory record locks: no range splitting on a partial unlock | VERIFIED | yes | [K227](k/K227.md) |
| K228 | open() returns EBUSY after 30 s on a mount where a process waits in fcntl(F_SETLKW) for a lock held on another mount | client, advisory record locks: a waiting lock request holds up an open of the same file on that mount | VERIFIED | yes | [K228](k/K228.md) |
| K229 | After a damaged reclaim journal is rebuilt, the space of plainly created and deleted files is never given back; a stop inside the rebuild leaves renamed and hard-linked deleted files too | server, store: reclaim journal rebuild not resumed at the next start (space; found by a store-level harness) | VERIFIED | no | [K229](k/K229.md) |
| K230 | Flushing many small multi-chunk files in one report exceeds the 8 s send budget; at 1,300 files a report fails inside the unmount drain and unmount takes 16 to 27 s | client and server, publication of many files in one report (time; no errno reached an application in the runs) | VERIFIED | no | [K230](k/K230.md) |
| K231 | open() with O_CREAT and O_TRUNC returns EIO on one mount while it renames over two names and other threads open and write them: the member refuses the mount's metadata reports | client and server, metadata report after rename beside open and write on one mount (errno on a healthy cluster) | VERIFIED | yes | [K231](k/K231.md) |
| K232 | On a mount made within about 1 s of a new cluster's formation the first fsync() of a new file takes 0.8 or 1.6 s: the client paces its retries while one metadata group has no leader, and pauses before following a leader hint | client, session commands: paced retries on "not the leader" (time; no errno) | VERIFIED | no | [K232](k/K232.md) |
| K233 | `raft-session fence` exits 0 while leases or append reservations of the killed session's earlier epoch remain: another mount's O_APPEND write() keeps failing until a per-shard command | operator tool, session revoke: a later fence does not resume a failed cleanup (operator-visible; a per-shard command ends it) | VERIFIED | no | [K233](k/K233.md) |
| K234 | An orderly unmount can return before files written without fsync() are stored: on the next mount they are short or missing, with no error | client, unmount drain (stored data loss, one mount, healthy cluster) | VERIFIED | yes | [K234](k/K234.md) |
| K235 | A lock taken with fcntl(F_OFD_SETLK) is not released when its open file description is closed: other processes stay refused | client, open file description locks: release at close (one mount and two mounts) | VERIFIED | yes | [K235](k/K235.md) |
| K236 | A pwrite() that one mount has not flushed is stored over another mount's later, fsync()ed write to the same chunk; a write() is not seen by another mount until fsync(), close() or memory pressure | client, write cache across mounts: order and visibility of write() between two mounts (wrong data stored on a healthy cluster) | VERIFIED | yes | [K236](k/K236.md) |
| K237 | fsync() returns -1 within tens of milliseconds on a healthy cluster while another mount rewrites the same file: the mount gives a REPORT up at its retry stage after one busy answer | client, metadata REPORT retry loop: a busy answer returned to the caller without a wait (errno on a healthy cluster, seen once) | VERIFIED | yes | [K237](k/K237.md) |
| K238 | writing a new file or appending in 1 MiB write() calls was 17 to 28 % slower than before a later-added atomic publication step, because each flush costs two more round trips to the metadata servers; a later fix gained 14.5 to 21 % | server and client, publication of a file's records past its size as one atomic set (speed; no errno, no wrong byte) | OPEN | no | [K238](k/K238.md) |
| K239 | A unit test of the storage fence crashes once in about 500 runs under load: SIGSEGV in pthread_detach() right after the fence code created a helper thread | server, thread creation in the storage fence round (a crash in the unit harness; not seen in a mounted run) | FIXED | no | [K239](k/K239.md) |
| K240 | A REPORT sent without a publication id kills the member that serves it, and the client's retry kills the next: one request takes down every member | server, input a client controls: the metadata REPORT in its wire form without a publication id (crash of every member; nothing stored is damaged) | VERIFIED | yes | [K240](k/K240.md) |
| K241 | fsync() waits for the sum of a storage node's root syncs, not for the slowest one | server, speed: `fsync()` and `fdatasync()` latency on a storage node with more than one storage root (no stored data at risk) | VERIFIED | no | [K241](k/K241.md) |
| K242 | unlink() that runs as a transaction waits for each of its 4 to 5 PREPARE entries in turn | server, speed: `unlink()` latency when the removal runs as a transaction, for example a file with a second link (no stored data at risk) | VERIFIED | no | [K242](k/K242.md) |
| K243 | rename() waits for each of its 6 to 54 PREPARE entries in turn | server, speed: `rename()` latency; every rename runs as a transaction of 6 or more PREPARE entries (no stored data at risk) | VERIFIED | no | [K243](k/K243.md) |
| K244 | rename() of one name gets slower with every rename since the member started: about 5 ms more after 3,800 calls | server, speed: `rename()` latency under repeated renames of one name (no errno, no wrong result); alpha 1.5 since Dec 23 (D192), before that 1.4 | OPEN | no | [K244](k/K244.md) |
| K245 | link() waits for each of its 6 to 8 PREPARE entries in turn | server, speed: `link()` latency; every link runs as a transaction of 6 to 8 PREPARE entries (no stored data at risk) | VERIFIED | no | [K245](k/K245.md) |
| K246 | open(O_CREAT) that runs as a transaction waits for each of its 6 to 130 PREPARE entries in turn | server, speed: latency of `open(O_CREAT)`, `mknod()` and `symlink()` when the create runs as a transaction (no stored data at risk) | VERIFIED | no | [K246](k/K246.md) |
| K247 | read() waits for the same client's uploads of other chunks of the file, up to 8 s, then EBUSY | client, speed and an errno: `read()` of a file while the same mount uploads other chunks of it (no stored data at risk) | VERIFIED | no | [K247](k/K247.md) |
| K248 | fsync() and close() of a file wait for an unrelated file's flush when both inodes share one of 64 append-lock slots | client, speed: `fsync()` and `close()` of one file beside the flush of another file on the same mount (no stored data at risk) | VERIFIED | no | [K248](k/K248.md) |
| K249 | fsync() and close() return 0 while a whole chunk written before the call is not stored, after another uploader's upload of it failed | client, durability: the flush of `fsync()` and `close()` beside the mount's background uploads (stored data at risk only if the client dies) | VERIFIED | yes | [K249](k/K249.md) |
| K250 | After a failed background upload a chunk can be left marked clean: fsync() and close() return 0 from then on while its bytes are on no storage node | client, durability: the slot flush beside a drop of a neighbouring cache entry (accepted bytes lost on a running client) | VERIFIED | yes | [K250](k/K250.md) |
| K251 | After a failed background upload an older copy of a chunk can be put back over a newer write that fsync() already confirmed | client, durability: the slot flush beside the commit of a newer upload of the same chunk (a confirmed write undone on storage) | VERIFIED | yes | [K251](k/K251.md) |
| K252 | write() returns an error or a short count for a piece whose upload failed, and the next flush stores that piece's bytes | client, POSIX: a failed `write()` on the write-back route takes effect later (the caller's own bytes at the caller's own offset) | VERIFIED | yes | [K252](k/K252.md) |
| K253 | utimensat() by a caller who is not the file's owner succeeds: explicit times are stored, and a touch needs no write permission | client, POSIX permissions: the mount did not authorize time changes (it does not use `default_permissions`, so the kernel checks nothing) | VERIFIED | yes | [K253](k/K253.md) |
| K254 | the mount has never been run over the kernel's newer FUSE transport (io_uring): a test planned for alpha 1.3 | Alpha 1.3 (D115; moved by the user, Dec 13 (wave 532)), gate owed, client transport: `efs-fuse` over the io_uring transport of libfuse 3.18 (no defect known) | DECIDED | no | [K254](k/K254.md) |
| K255 | close() of a new small file blocks about 26 s at a full member quota | server and client, space admission at a full quota under a fast small-file create load (packer pause, client wait on a full member) | VERIFIED | yes | [K255](k/K255.md) |
| K256 | Create rate about halves when one member leads both metadata groups | server, performance: placement of the two metadata groups' leaders after a new cluster's elections (speed; no errno, no long call) | VERIFIED | yes | [K256](k/K256.md) |
| K257 | fsync() and close() waited for the slowest upload of a batch of 128 KiB parts before starting the next (rolling uploads merged, checks owed) | Alpha 1.1, client speed (D158, D161); client write/publication performance and qualification | OPEN | no | [K257](k/K257.md) |
| K258 | fsync() and close() of one file look through the unsaved data of all other files on the mount (measured: under 0.2 % of fsync() at default cache sizes) | Alpha 1.3 (moved Dec 13); was Alpha 1.1 blocker; client write/publication performance and qualification | CLOSED | no | [K258](k/K258.md) |
| K259 | preparing one file's fsync() can delay cached reads and writes of another file on the same mount (measured: the locks are held under 1 % of the time, no gain to be had) | Alpha 1.3 (moved Dec 13); was Alpha 1.1 blocker; client write/publication performance and qualification | CLOSED | no | [K259](k/K259.md) |
| K260 | a sequential write of 10 GiB stalls in the mount's own write cache: 847 slow write() calls took 10.9 s, 96.5 % of it putting data into the cache | Alpha 1.1, measured first (D169, Dec 21); was 1.3 (Dec 13) and before that a 1.1 blocker (D95), foreground client write latency | OPEN | no | [K260](k/K260.md) |
| K261 | PUT ticket admission dominates the write drain | client PUT admission throughput; one proof per batch owed (1.1) | OPEN | no | [K261](k/K261.md) |
| K262 | a read() on the mount that is writing can return part of a write() that spans several 128 KiB parts and is still under way | client, read and write atomicity on one mount (two processes, one file) | OPEN | yes | [K262](k/K262.md) |
| K263 | one sequential reader was held to about 1 GiB/s by two metadata checks made for every 1 MiB read(), about 0.75 ms of each 0.94 ms call (partly repaired: later runs read 1.6 to 1.8 GiB/s; still open) | Alpha 1.1, client speed (D158, D161) read performance, single-stream latency | OPEN | no | [K263](k/K263.md) |
| K264 | Aligned readers collide in the same decoded-cache buckets | Alpha 1.1, client speed (D158, D161) read performance, decoded-cache placement | CLOSED | no | [K264](k/K264.md) |
| K265 | reads that must fetch data from the servers take longer as more readers share one mount: 32 sequential readers are slower than 16 | Alpha 1.3 (moved Dec 13); was Alpha 1.0 Stage 3 read performance, demand-fetch latency | VERIFIED | no | [K265](k/K265.md) |
| K266 | a read() answered from the mount's cache spends about 9 % of the mount's CPU in the kernel's one copy into the program's buffer | Alpha 1.3 (moved Dec 13); was Alpha 1.0 Stage 3 read performance, client reply CPU | OPEN | no | [K266](k/K266.md) |
| K267 | checking the checksum of every data copy it reads costs a server 8 to 21 % of its CPU during a sequential read | Alpha 1.1, engine and fragment (D158, D161) read performance, server fragment I/O and verification | OPEN | no | [K267](k/K267.md) |
| K268 | A member stopped with SIGTERM takes about 30 s to exit when it forwarded a change to a hung metadata leader | server, member stop (availability of operator actions), regression from the K236 merge | FIXED | no | [K268](k/K268.md) |
| K269 | a read() waits for one attribute request to a server, of which about 0.2 of 0.3 ms is spent in the server's metadata store; an unchanged file is now answered from a cache | Alpha 1.1 performance investigation (D157 names it), server metadata reads | OPEN | no | [K269](k/K269.md) |
| K270 | over RDMA, copying and checking the data of a read() cost the mount about 30 % of its CPU, measured before one copy was removed | Alpha 1.1 performance investigation (client speed, D158, D161), client read CPU | OPEN | no | [K270](k/K270.md) |
| K271 | during a streaming write that extends a file, the slowest write() calls wait for a write's metadata report to the server; in one 10 GiB write, 990 calls took 5 ms or longer, 13.8 s together | Alpha 1.3 (moved Dec 13); was Alpha 1.1 performance investigation, server publication and durability | OPEN | no | [K271](k/K271.md) |
| K272 | An O_APPEND write() on a second descriptor makes the file hold only the appended bytes | client, POSIX: data loss after a successful write() and fsync() on one mount (O_APPEND beside another descriptor) | VERIFIED | yes | [K272](k/K272.md) |
| K273 | An extending pwrite() after an unpublished O_APPEND write() makes a later append or fsync() fail with EIO after about 122 s, or lose bytes | client and metadata, POSIX: append beside an extending pwrite() on one mount (the reverse order of K272) | VERIFY | no | [K273](k/K273.md) |
| K274 | A chunk rewritten completely in two or more pieces before its flush reads the old chunk from the members | Alpha 1.1 (D95), done, client write path performance (read before a full overwrite) | VERIFIED | no | [K274](k/K274.md) |
| K275 | rename() inside one directory spends most of its milliseconds waiting for one answer from the metadata servers | Alpha 1.4 (D192, Dec 23), before that 1.3 (Dec 13); was Alpha 1.1 performance investigation — Distributed namespace mutation latency | OPEN | no | [K275](k/K275.md) |
| K276 | finishing a rename or other two-part change scans rows of unrelated files in the same part of the metadata store: 12 µs with none, 31 µs with 1,024 | Alpha 1.4 (D192, Dec 23), before that 1.3 (Dec 13); was Alpha 1.1 performance investigation — Replicated metadata apply CPU | OPEN | no | [K276](k/K276.md) |
| K277 | setting a file's modification time takes 6.1 ms where chmod() takes 3.9 ms and setting the access time 3.4 ms, on a file with no unsaved data | Alpha 1.3 (moved Dec 13); was Alpha 1.1 performance investigation — Attribute mutation latency | OPEN | no | [K277](k/K277.md) |
| K278 | a sequential read() waits about 0.5 ms for the list of where its data is stored, although the attribute check already runs beside it | Alpha 1.1 performance investigation (client read speed, D158; fable's ruling, Dec 21, wave 1245; the earlier 1.2 label predates the D123 swap) — Read map latency and extra range requests | OPEN | no | [K278](k/K278.md) |
| K279 | over RDMA, during rename() the sending and receiving threads appear in 12 % and 11 % of the servers' CPU samples; how much of that is waking them is not measured | Alpha 1.4 (D192, Dec 23), before that 1.3 (Dec 13); was Alpha 1.1 performance investigation — Transport CPU and unmeasured wakeup latency | OPEN | no | [K279](k/K279.md) |
| K280 | ftruncate() to the size the file already has returns EIO after 8 s under load | client, truncate path (efs_fuse_truncate_ino deadline); application-visible errno on a call that changes nothing | VERIFIED | yes | [K280](k/K280.md) |
| K281 | read() returns EIO although a good copy exists: an old copy of the same piece on another drive of the same server is found first | member fragment read (src/server/store.c root scan); needs a duplicate fragment file | OPEN | no | [K281](k/K281.md) |
| K282 | Repeated shrinking ftruncate() between appends returns EBUSY after 8 s and the file keeps its size | member truncate history (32 entries) and its sweep; application-visible errno, one mount; needs a loaded host (not reproduced on an idle one) | VERIFIED | yes | [K282](k/K282.md) |
| K283 | Metadata calls fail with EIO behind an unresolved publication when commits are slow | member SURRENDER handler drives a publication's RESOLVEs serially; several drivers repeat them; application-visible errno | VERIFIED | yes | [K283](k/K283.md) |
| K284 | After a flush refused with ENOSPC, another mount's read() of the file fails with EIO, also after space is freed | client read of a file with a refused flush on another mount; application-visible errno | VERIFIED | yes | [K284](k/K284.md) |
| K285 | open() returns EIO while a mount holds bytes whose flush was refused with ENOSPC | client open of a file with retained refused bytes; application-visible errno | VERIFIED | yes | [K285](k/K285.md) |
| K286 | stat() on another mount reports a size that read() does not return for a file whose first flush was refused | client attributes served from a refused owner's rights row; size without bytes | VERIFIED | yes | [K286](k/K286.md) |
| K287 | The owner's read() returns ENOSPC after another mount only read a file whose flush was refused | owner read admission during a recall of a file with retained refused bytes; application-visible errno | VERIFIED | yes | [K287](k/K287.md) |
| K288 | truncate() and chmod() on another mount return EIO after 8 s and 30 s beside a refused flush | mutating metadata calls during a recall of a file with retained refused bytes; application-visible errno and wait | VERIFIED | yes | [K288](k/K288.md) |
| K289 | The first mount of a newly formed cluster fails with "cluster not formed" in about 1 of 70 starts | client mount start-up against a member that has not recorded formation yet | VERIFIED | yes | [K289](k/K289.md) |
| K290 | A rename() across directories waits for each forwarded PREPARE in turn when its member does not lead both groups | server, speed: cross-group `rename()` latency (no stored data at risk) | FIXED | no | [K290](k/K290.md) |
| K291 | A stop during start-up leaves every root not clean, so the next start verifies every fragment file | server start-up and stop; alpha 1.2 verification (correctness coverage, D157; fable's ruling, Dec 21, wave 1245): candidate group, journal replay, stop during join or after admission (another agent's row, found on ORCD; fixed on devel from its hand-off) | FIXED | no | [K291](k/K291.md) |
| K292 | Parallel verified recovery | Alpha 1.1, another agent's row (Codex, worktree `alpha11-hot-path-register`, `docs/status/k/alpha-1.1/`) | CLOSED | no | [K292](k/K292.md) |
| K293 | unlink() of a symlink returns ENOENT while another mount's rename() onto that name is in progress, and the name stays | server, namespace: unlink() beside a decided but unresolved rename (a name lstat() shows is reported absent) | VERIFIED | yes | [K293](k/K293.md) |
| K294 | After close() returned ENOSPC and the writing mount was killed, stat() and read() from another mount return EIO | client and server, a file whose only writer died with unstored bytes (availability of an existing name) | DECIDED | no | [K294](k/K294.md) |
| K295 | Recovery reads each fragment payload twice | Alpha 1.1, another agent's row (Codex, `efs-stage3-review-20261125` worktrees, verified on Windows WSL) | CLOSED | no | [K295](k/K295.md) |
| K296 | No server-side way to find the session that holds a file's cache rights | operations, mgmt / the operator fence of a dead mount under P25 (K236, K294) | FIXED | no | [K296](k/K296.md) |
| K297 | Reclaim removes a chunk or a packed segment while a recovery proof guards it | server, store: reclaim against recovery (reported by another agent, Codex; not yet reproduced on this workstream) | VERIFIED | yes | [K297](k/K297.md) |
| K298 | ftruncate() returned EBUSY within 0.9 s across a clean leader stop in the soak | client, the errno of a truncate during a leader change (two mounts; candidate 3 soak SK) | VERIFIED | yes | [K298](k/K298.md) |
| K299 | Recovery forgets every root's barrier history when a published fragment is unlinked during its metadata phase | server, recovery against a concurrent unlink (found by fable's K297 session) | FIXED | no | [K299](k/K299.md) |
| K300 | Directory tests stall past their limits on one of seven RDMA mounts | client or server, liveness of create/unlink and mkdir/rmdir under seven concurrent mounts over RDMA (candidate 3 group OR) | OPEN | no | [K300](k/K300.md) |
| K301 | a path call on a file this mount closed within about 13 ms waits a 20 ms retry (chmod, utimensat, rename, unlink: 33-44 ms against about 9) | Metadata latency after the mount's own close() (blocks alpha by D107) | VERIFIED | yes | [K301](k/K301.md) |
| K302 | telemetry to build: no count per kind of system call of calls, time, requests to the servers and commits | Alpha 1.3 observability (D110; moved by the user, Dec 13 (wave 532)): always-on totals per kind of call | OPEN | no | [K302](k/K302.md) |
| K303 | telemetry to build: one system call cannot be followed from the mount to the servers by a common ID | Alpha 1.3 observability (D110; moved by the user, Dec 13 (wave 532)): a call ID on the wire | OPEN | no | [K303](k/K303.md) |
| K304 | telemetry to build: 22 separate trace switches, each with its own output format, where one record format is wanted | Alpha 1.3 observability (D110; moved by the user, Dec 13 (wave 532)): one span record | OPEN | no | [K304](k/K304.md) |
| K305 | telemetry to build: the places where a call waits have no names, so a trace shows a gap and not a reason | Alpha 1.3 observability (D110; moved by the user, Dec 13 (wave 532)): fixed stages and named waits | OPEN | no | [K305](k/K305.md) |
| K306 | telemetry to build: the old trace switches are to be removed once the new record exists | Alpha 1.3 observability (D110; moved by the user, Dec 13 (wave 532)): retiring the old trace switches | OPEN | no | [K306](k/K306.md) |
| K307 | telemetry to build: no tool joins the records of a mount and the servers; every investigation writes its own | Alpha 1.3 observability (D110; moved by the user, Dec 13 (wave 532)): one exporter and join tool | OPEN | no | [K307](k/K307.md) |
| K308 | telemetry rule to enforce: nothing stops a counter or lock shared by all threads from being added to a path every call takes | Alpha 1.3 observability (D110; moved by the user, Dec 13 (wave 532)): the gate for no global atomic collectors | OPEN | no | [K308](k/K308.md) |
| K309 | speed, not measured: uploads of new data running at the same time take one lock for the whole server to charge the quota | Alpha 1.1, storage engine and fragments (moved Dec 13); was Alpha 1.1 hot-path shared state (speed; no wrong result) | OPEN | no | [K309](k/K309.md) |
| K310 | speed, not measured: every read() answered from the cache writes one counter shared by all reading threads | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | CLOSED | no | [K310](k/K310.md) |
| K311 | speed, not measured: every write() updates the mount's total of unsaved bytes and up to three more counters shared by all writers | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K311](k/K311.md) |
| K312 | speed, not measured: every answer from a server rewrites notes on its health and on the leader that all threads share | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K312](k/K312.md) |
| K313 | speed, not measured: creates, unlinks and uploads running at the same time wait on one lock that hands out operation numbers | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K313](k/K313.md) |
| K314 | every stat() and lookup on a mount takes one mutex for the lookup memo | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | FIXED | no | [K314](k/K314.md) |
| K315 | speed, not measured: every 128 KiB buffer the mount takes or gives back goes through one lock | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K315](k/K315.md) |
| K316 | speed, not measured: every write() increments one counter shared by all writers, used to wake whoever waits on a held write unit | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K316](k/K316.md) |
| K317 | speed, not measured: every upload a server stores updates a position and per-drive counters shared by all its threads | Alpha 1.1, storage engine and fragments (moved Dec 13); was Alpha 1.1 hot-path shared state (speed; no wrong result) | OPEN | no | [K317](k/K317.md) |
| K318 | speed, not measured: every metadata change updates one counter of waiting changes twice | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K318](k/K318.md) |
| K319 | speed, not measured: fsync() calls running at the same time write shared statistics next to a progress value that all metadata threads read | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K319](k/K319.md) |
| K320 | speed, not measured: every attribute request a server answers writes a shared counter of cache hits or misses | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K320](k/K320.md) |
| K321 | speed, not measured: all RDMA connections of a process count their receive memory in one shared counter | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | CLOSED | no | [K321](k/K321.md) |
| K322 | speed, not measured: most read() calls update one shared counter of running requests twice | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K322](k/K322.md) |
| K323 | speed, not measured: threads that send out data take their sequence numbers from counters shared by all of them | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K323](k/K323.md) |
| K324 | speed, not measured: read and write jobs choose their worker thread through shared position counters | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K324](k/K324.md) |
| K325 | speed, not measured: freeing the space of deleted data updates about a dozen shared counters for every deleted piece | Alpha 1.1, storage engine and fragments (moved Dec 13); was Alpha 1.1 hot-path shared state (speed; no wrong result) | OPEN | no | [K325](k/K325.md) |
| K326 | speed, not measured: every rename(), link() or rmdir() takes its number from one shared counter | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K326](k/K326.md) |
| K327 | speed, not measured: open(), appends and flushes update small totals shared by all threads | Alpha 1.1 hot-path shared state (speed; no wrong result); back from 1.3 by the user, Dec 18 (D162) | OPEN | no | [K327](k/K327.md) |
| K328 | a failed write of the forgotten barrier history is ignored, and the drop or recovery mark that depends on it goes ahead | server, recovery: barrier history (K110) forgotten in memory but possibly not on disk | FIXED | no | [K328](k/K328.md) |
| K329 | stat() of a file another mount holds open returns EIO or EBUSY, or the right size after up to 17 s, beside a create load on a loaded host | client or server, stat() beside another mount's open writer and a create load (three members on one host, TCP loopback) | VERIFY | no | [K329](k/K329.md) |
| K330 | a rebuilt fragment lost within 2 s of its mark being retired is forgotten, leaving the stripe with 2 of 3 fragments and no mark | server, recovery: the watch pass after a rebuild counts a failed or vanished copy as superseded (redundancy lost silently; bytes stay right) | FIXED | no | [K330](k/K330.md) |
| K331 | 16 threads writing 16 files on one mount are slower than 4 (588 against 866 MB/s); one candidate cause is that a server stores the data of one mount one piece at a time, and lifting that alone gains nothing | Alpha 1.1, after C3, together with K261: a member's per-session storage guard stores one mount's fragments one at a time (speed; no wrong result) | OPEN | no | [K331](k/K331.md) |
| K332 | 16 writers on one mount send about 10% more fragment PUTs than the data needs | Alpha 1.1 hot-path (speed, D158; fable's ruling, Dec 21, wave 1245; FIXED, one regression check on one 16-writer workload, verdict apart from K333; no wrong result): extra fragment PUTs from one mount under many writers | FIXED | no | [K332](k/K332.md) |
| K333 | with 16 writers on one mount, write() spends 99% of its time queued for a buffer-pool turn while the pool has room | Alpha 1.1 hot-path (speed, D158; fable's ruling, Dec 21, wave 1245; FIXED, one regression check on one 16-writer workload, verdict apart from K332; no wrong result): the client buffer pool's first-come admission queue serialises writers | FIXED | no | [K333](k/K333.md) |
| K334 | chmod(), utimensat(), rename() or unlink() right after close() of a written file takes 18 ms instead of 10.5 ms: it waits for three metadata commits of the close, made one after another | Alpha 1.4 (D192, Dec 23), before that 1.3 (Dec 13); was Alpha 1.1 metadata latency (speed; no wrong result): the cache-rights give-back after close() commits three times in series | OPEN | no | [K334](k/K334.md) |
| K335 | ftruncate() into a file with a pinned staged set returns EBUSY after 8 s while another mount writes | client or server, a shrink beside another mount's staged publication (K190 set pinned; two mounts, no fault) | VERIFIED | yes | [K335](k/K335.md) |
| K336 | a pwrite() and fsync() beside another mount's repeated ftruncate() of the same file takes up to 1.6 s | Alpha 1.3 (moved Dec 13); was Alpha 1.1 client latency (speed; no wrong result): the publication sleeps on a busy answer while a shrink's lane intent stands | OPEN | no | [K336](k/K336.md) |
| K337 | rename() returned EIO once while the servers were restarted one at a time with a majority always up | Server or client, metadata forward during a member restart (rare; seen once, not reproduced) | OPEN | no | [K337](k/K337.md) |
| K338 | pwrite() past another mount's open append reservation returns 0 from fsync() but reads back short when the chunk's metadata is in the other group | server, publication past the append watermark on a lane in the other metadata group (by reading; not yet measured) | VERIFIED | yes | [K338](k/K338.md) |
| K339 | one writer, one file: write() plus fsync() of 1 GiB runs at about 0.6 GB/s; the user requires 1.5 to 2 GiB/s | client and server, single-stream sequential write throughput; alpha 1.1 (D158, D161) | OPEN | no | [K339](k/K339.md) |
| K340 | a member's per-fragment store cost grows with its number of stores, so one writer is slower with 14 stores than with 4 | Alpha 1.1, storage engine and fragments (moved Dec 13); server, fragment store path (before the writer hand-off), against D113 | VERIFY | no | [K340](k/K340.md) |
| K341 | when the server leading a file's metadata group stalls, stat() on another mount waits as long as the stall (first case, EIO after 30 s from a slow drive, repaired) | server, ReadIndex on the leader, under a disk stall | VERIFY | no | [K341](k/K341.md) |
| K342 | fsync() returns EIO after 35 s when one server takes 32 s to store a large metadata report (1,296 records), seven mounts on one overloaded drive | server, metadata transaction commit (one host, seven mounts, single NVMe saturated) | OPEN | no | [K342](k/K342.md) |
| K343 | TSan reports a race on the always-locked reserved count in a cancelled fuse worker's thread-exit destructor (false report, suppressed) | client, TSan false report in the buffer pool (TSan lane; no wrong result, every access holds the lock) | VERIFY | no | [K343](k/K343.md) |
| K344 | fsync() on a fresh descriptor returns EIO after members are SIGKILLed in turn, with every write intact (K110 sigkill-8k, 5 of 5 on devel) | client and server, durability proof after member restarts (K110 test, three members, TCP) | VERIFIED | yes | [K344](k/K344.md) |
| K345 | stat() of a file another mount holds open returns the right size only after 6 to 32 s beside a create load on a slow disk | client and server, `stat()` beside another mount's open writer under a disk stall (three members on one host, TCP) | DECIDED | no | [K345](k/K345.md) |
| K346 | truncate() returned EIO or EBUSY once while the file was shrunk all the same | Client or server, a shrink under a seven-mount load (rare; seen once, on an unlanded patch) | OPEN | no | [K346](k/K346.md) |
| K347 | fsync() returns EIO after 30 s without progress on a cluster with every server up; the data becomes visible 32 to 39 s later | Client, data upload under a seven-mount load (4 of 55 runs, Dec 13) | OPEN | no | [K347](k/K347.md) |
| K348 | fsync() returned EIO after 30 s without progress although the data is stored, seven mounts on one overloaded drive (4 times in about 60 runs) | Client, `fsync()` waiting behind another call on the same file under a seven-mount load (rare; 4 sightings in about 60 runs) | OPEN | no | [K348](k/K348.md) |
| K349 | a test suite with seven mounts on one host misses its time limits over TCP in 10 of 12 runs, creating many files in one directory in 7 of them; cause not known | Test or server, seven mounts and three members on one host (intel1, one NVMe, load 12-17 on 8 CPUs) | OPEN | no | [K349](k/K349.md) |
| K350 | a store on XFS: the first write of each new fragment file takes milliseconds of CPU in the allocator once free space is fragmented (node9900, Dec 12) | Server store on XFS, speed: every fragment PUT creates and first-writes a new file (no stored data at risk) | CLOSED | no | [K350](k/K350.md) |
| K351 | fragment files are written without regard to the store filesystem's geometry (stripe unit and width, allocation alignment) | Server store layout, speed (alpha 1.1, by the user's word) | OPEN | no | [K351](k/K351.md) |
| K352 | a metadata group with more than 4,294,967,295 live rows cannot write a snapshot, so a new or lagging member never catches up | Server metadata store (kv_lsm snapshot export), scale limit, alpha 1.1 by the user's word (found by reading code, not reproduced) | FIXED | no | [K352](k/K352.md) |
| K353 | the metadata store holds one open file per segment, and a failed open is reported as NOT_FOUND, so running out of descriptors looks like a missing segment | Server metadata store (kv_seg), error mapping and descriptor use (EMFILE mapping reproduced on one valid segment); the EMFILE mapping fix alpha 1.2, the descriptor bound alpha 1.1 with the storage engine (D158; first set 1.1 by the user, Dec 13, wave 532) | FIXED | no | [K353](k/K353.md) |
| K354 | every member rewrites its whole metadata group's image every 512 MiB of commands, whether or not any member needs it | Server metadata snapshots, cost growing with store size (source reading; scale derived, not measured in a cluster); alpha 1.4 since Dec 23 (D192), before that 1.1 | OPEN | no | [K354](k/K354.md) |
| K355 | a member deletes a fragment by opening it on every store root, so reclaim after overwrite or truncate slows as stores are added | Server reclaim, cost growing with store count (D113; source reading, not measured); alpha 1.1, storage engine and fragments (the user, Dec 13 (wave 532)) | OPEN | no | [K355](k/K355.md) |
| K356 | reclaim deletes with a fixed four threads per member, and one file by one thread, whatever the store count or backlog, so more drives do not free space faster | Server reclaim, fixed rate per member (D113; source reading, not measured). Split (fable's ruling, Dec 21, wave 1245): reclaim rate at 4 and 14 stores is alpha 1.1 (storage engine, D158 names the row); the write-after-unlink ENOSPC fix (L43) is alpha 1.2 (D141) | OPEN | no | [K356](k/K356.md) |
| K357 | all of a member's metadata sits on one store root, so a member with many drives keeps its key store, Raft log and snapshots on one | Server metadata placement, a cap per member (D113; source reading); alpha 1.4 since Dec 23 (D192), before that 1.3 | OPEN | no | [K357](k/K357.md) |
| K358 | degraded stripes are rebuilt one at a time by the group leader, so the time to full protection grows with data and not shorter with more members | Server rebuild, a serial cap (source reading; rate measured on one host in K36); alpha 1.1, storage engine and fragments (the user, Dec 13 (wave 532)) | OPEN | no | [K358](k/K358.md) |
| K359 | statvfs() asks every member for its usage one after another, so df costs the sum of the members' replies | Client statfs, cost growing with member count (source reading) | OPEN | no | [K359](k/K359.md) |
| K360 | the metadata store writes most of its bytes merging small new files with each other: 689 GB written to store 20 GB of rows at 100M files | Server metadata store (kv_compact), write amplification growing with store size; alpha 1.5 since Dec 23 (D192), before that 1.1 (D121) | OPEN | no | [K360](k/K360.md) |
| K361 | study, not a repair: how the metadata store behaves from 100 million to 4 billion files, where loading and running it spend time and space, and whether its design holds at 2^32 | Server metadata store (`src/kv`), scale analysis and verdict (alpha 1.4 since Dec 23 (D192), before that 1.1) | OPEN | no | [K361](k/K361.md) |
| K362 | metadata rows are stored larger than they need to be: a file with data costs about 540-640 bytes of rows on each voter, one 213-byte row per 128 KiB chunk | Server metadata store format, space and write volume (alpha 1.5 since Dec 23 (D192), before that 1.1; a store-format change is accepted) | OPEN | no | [K362](k/K362.md) |
| K363 | each chunk row stores three 256-bit fragment hashes (96 of its 180 value bytes); the user decided 64 bits per fragment, built now | Server metadata store format, data path and wire, data integrity (in the current sequence of KV work, by the user's word; landed before candidate 4) | VERIFIED | yes | [K363](k/K363.md) |
| K364 | metadata store blocks are written uncompressed; general block compression would shrink every row kind except the hashes | Server metadata store format, space (alpha 1.5 since Dec 23 (D192), before that 1.1) | OPEN | no | [K364](k/K364.md) |
| K365 | write() in 64 or 100 KiB pieces runs at a third of the 128 KiB rate: chunks completed in pieces leave the client only when the 256 MiB buffer limit forces them out | Client write path, throughput (alpha 1.1, with K339; D158) | OPEN | no | [K365](k/K365.md) |
| K366 | write() of 4 KiB runs at about 0.17 GiB/s: the kernel sends one FUSE WRITE per call and each costs about 21 us | Client write path, per-request cost (alpha 1.1, with K339; D158) | OPEN | no | [K366](k/K366.md) |
| K367 | a metadata leader whose apply pass outlasts the election timeout sends no heartbeats and is deposed while healthy: fsync() and close() return EIO or wait 24-34 s | Server Raft pump, leader liveness under apply load (the leader side of the K342 follower stall) | VERIFY | no | [K367](k/K367.md) |
| K368 | one create in the metadata apply path does 17 key reads and 7 key writes, submitting 457 bytes to the store for 202 bytes of lasting rows | Server metadata apply path (`meta_apply`), store traffic per operation (with the KV work, K361); alpha 1.5 since Dec 23 (D192), before that 1.1 | OPEN | no | [K368](k/K368.md) |
| K369 | while a server wrote its metadata store's memory buffer to disk, every create, mkdir, rename, unlink and fsync of that metadata group waited: up to 0.3 s with a 4 MiB buffer, 0.5 s with 64 MiB (repaired, confirmation owed) | Server metadata store (kv flush) on the raft host's apply path; blocks alpha 1.0 (wave 519); gate for K360 step 1 | VERIFY | no | [K369](k/K369.md) |
| K370 | fsync() returns EIO for data that is stored, because the client's report lookup is skipped once the send has used the whole 30 s | Client publication (report resolve after a slow send); found under K342; alpha 1.3 (the user, Dec 13) | OPEN | no | [K370](k/K370.md) |
| K371 | a metadata leader under memory pressure steps down and no member campaigns: the group has no leader for 35-46 s | Server Raft leadership under store back-pressure; blocks alpha 1.0 only if the K342 rerun shows memory pressure without an injected fault; found by the K369 forced storm (Dec 13); alpha 1.1 with the storage engine's overload behaviour unless the rerun makes it a 1.0 blocker | OPEN | no | [K371](k/K371.md) |
| K372 | open(O_CREAT/O_EXCL) returns EBUSY after 30 s and the file may appear later | Client errno mapping for a create refused under store back-pressure; blocks alpha 1.0 with K371 if the rerun shows it; found by the K369 forced storm (Dec 13); alpha 1.0 if the mapping is a one-line change | VERIFIED | yes | [K372](k/K372.md) |
| K373 | efs_meta_apply_epoch_fence writes a 66th batch item into a 65-entry stack array (simulator and unit tests only) | Server metadata apply, memory safety; reached only by the simulator and unit tests, not by efsd; found by ASan on the K369 branch's KV unit set (Dec 13), present on devel | VERIFIED | no | [K373](k/K373.md) |
| K374 | st_mtime of a file written on one mount moves to the time another mount first looks at it, with no write in between | Client write path, file times; found by the partial-chunk visibility probe on xefs2, devel 5cf6f7df4 (Dec 13) | OPEN | no | [K374](k/K374.md) |
| K375 | unlink() returned EIO once in a test under load, on its second try after the server refused the first as out of date; the stored names stayed correct | Server namespace, unlink retry; seen once under test-long load | OPEN | no | [K375](k/K375.md) |
| K376 | truncate() stores the client's wall clock as st_mtime, so a client whose clock runs ahead makes later writes leave st_mtime unchanged | Client setattr and member apply, file times; from source by the K374 session (Dec 13), not run | OPEN | no | [K376](k/K376.md) |
| K377 | a write() after utimensat() set a future st_mtime leaves st_mtime in the future | Member apply, file times; from source by the K374 session (Dec 13), not run | OPEN | no | [K377](k/K377.md) |
| K378 | after a write was accepted with one copy short, the repair uploads failed for a time: 12 parts stayed without a spare copy for 4 to 33 s longer | Server rebuild after a degraded acknowledgement; seen in the K256 leader-cost fix run 6 on intel1 (Dec 11) | OPEN | no | [K378](k/K378.md) |
| K379 | after ftruncate() the dropped data is never deleted while the inode group's leader does not host both metadata groups (space never returns; ENOSPC) | Server GC: truncate sweep scheduling (`host_gc_trunc_pass`, `src/server/raft_host.c`); found by codex-2 on fcstor007-010, confirmed from source | VERIFIED | yes | [K379](k/K379.md) |
| K380 | after a lost or damaged reclaim journal, a member leaves dead fragments of inodes whose metadata group it does not host (space of deleted files never returns) | Server reclaim journal recovery (`recover_walk`, `src/server/reclaim.c` 1123-1133; raft_host.c:19664); 4+ member clusters; residual of K229 | OPEN | no | [K380](k/K380.md) |
| K381 | with 4 or more servers, when a mount dies in the middle of saving a file, write() and fsync() of that file on another mount wait until a server's periodic clean-up removes the unfinished save; fsync() can return EIO if the dead mount's clock was about 20 to 30 s ahead (by reading) | Server publication stage abort hint (`host_stage_hint_one`, `host_txn_coord`, `src/server/raft_host.c` 8782, 8668); 4+ member clusters; found by the K379 forwarder audit | OPEN | no | [K381](k/K381.md) |
| K382 | when a mount whose clock runs 20 to 30 s ahead dies in the middle of saving a file, the clean-up waits that much longer, and another mount's fsync() of the file can return EIO (by reading, not reproduced) | Server publication stage recovery: the age test reads the time from the publication id (the mount's wall clock); found on the K381 page | OPEN | no | [K382](k/K382.md) |
| K383 | a member whose store recovery never finishes (endless retry or FAILED) refuses COMMIT with no bound; stripes written meanwhile stay one fragment short while fsync() returns 0 | Server store recovery (`recovery.c` 416 retry, `rv_fail`; `store.c` 2019 `recovery_uncertain`); found on the K382 page, section 3 | VERIFIED | no | [K383](k/K383.md) |
| K384 | fsync() or close() returns 0 while the file's chunk mapping is still in an uncommitted background REPORT; a client death then loses the bytes with no error | Client publication slot (`client/write.c` 1919 `dirty_snap_take_record`, 1364 slot, 418 `report_retry_without_identity`, 7265/7272 marks); found by the K374 session while sizing K382 commit 2 | VERIFIED | yes | [K384](k/K384.md) |
| K385 | after a member restart, a stripe with all three fragments acknowledged is recorded as degraded and rebuilt needlessly | Client data path after a member restart; found by the K369 session in the k36 series, forced on devel | VERIFIED | no | [K385](k/K385.md) |
| K386 | with eight writers on the same 128 KiB part of a file, one write(), fsync() or close() takes 10.9 to 13.4 s and returns success; the test allows 8 s | Client call latency under eight writers on one chunk; seen in the test-long room gate | OPEN | no | [K386](k/K386.md) |
| K387 | with members at their connection cap, mounts that were working get fsync() EIO and store writes two of three on a healthy cluster | Client connection pool against the member's connection cap; the client half of K106 | FIXED | yes | [K387](k/K387.md) |
| K388 | a write() the kernel splits into several requests can mix with another mount's O_APPEND write() to the same file: bytes are lost or records torn, and every call returns success | Data content; client publication beside an open append reservation of another mount (K211's content case) | OPEN | no | [K388](k/K388.md) |
| K389 | bytes of a write that returned EIO can appear in the file later, when a server holding the write's metadata report was frozen for more than 30 to 60 s and nothing newer covers the range | Server publication; the K382 residual after its commit 2 (aborted publication with no staged unit) | OPEN | no | [K389](k/K389.md) |
| K390 | fstat() after a mount's own fsync() returned a size 1,728 bytes short of its write's end, once, while another mount appended to the file | Client size after fsync; seen once in the K388 probes | OPEN | no | [K390](k/K390.md) |
| K391 | after a server restart, uploads take 4.4 ms instead of 2.0 ms with 14 drives, not with 4 (the per-drive lookup before each new piece is a small part; the rest is not known) | Server fragment placement after reopen; store-count scaling (D113) | OPEN | no | [K391](k/K391.md) |
| K392 | write() by the owner returns EIO, and every later write() on that descriptor, after the same mount set set-ID bits on the open file (chmod or fchmod); nothing is stored and the bits stay set | Client and member setattr; set-ID clearing on the owner's write | VERIFIED | yes | [K392](k/K392.md) |
| K393 | under load on a healthy cluster, write() and fsync() succeed with the data on two of three servers: the third upload runs out of time although no server is stopped | Client fragment upload; redundancy on a healthy cluster (D113, D64) | OPEN | no | [K393](k/K393.md) |
| K394 | fsync() returned EBUSY after 64 s for a 300 MiB file whose data was stored (seven-mount suite, once; corrected from EIO) | Client fsync wait; seen once in the K342 diag series | CLOSED | no | [K394](k/K394.md) |
| K395 | a server that restarts while another is at its limit of 4,096 connections cannot reach it; if it becomes leader, the full server has no leader for 22 to 61 s and open() can return EIO (repaired in 1.0.2) | member connection cap and leadership (src/server/efsd.c accept path) | FIXED | no | [K395](k/K395.md) |
| K396 | write(), fsync() or close() can return EIO although the file made progress less than 30 s before: the 30 s limit of a call is not restarted by progress the call depends on | Client no-progress clock (D64); by source, not seen | OPEN | no | [K396](k/K396.md) |
| K397 | fsync() does not return for minutes on a cluster with a working majority: the request for permission to upload is repeated up to 50 times, each try running its full 30 s | Client no-progress rule (D64) on retry loops; member's leader lookup | OPEN | no | [K397](k/K397.md) |
| K398 | inode numbers are kept from reuse only by the allocator watermark; every create writes generation 1, so a watermark that ever goes back gives an old descriptor another file's data | Metadata inode allocation; identity of a file across its lifetime | FIXED | yes | [K398](k/K398.md) |
| K399 | a raft leader whose followers cannot reach it stays leader and commits nothing; there is no check-quorum step-down | Metadata raft leadership; liveness of a group when links are one-way | VERIFY | yes | [K399](k/K399.md) |
| K400 | several asynchronous O_DIRECT requests per thread at once (io_submit() with a queue depth above 1) are switched off; to be restored without breaking the order of writes (alpha 1.2) | Client FUSE capability FUSE_CAP_ASYNC_DIO and the K388 order model; alpha 1.2 (the user, Dec 14, D129; D123) | OPEN | no | [K400](k/K400.md) |
| K401 | random reads of 128 KiB or more start a sequential prefetch every time and fetch about 15 times the fragments they need (alpha 1.2) | Client read path, prefetch size trigger; part A alpha 1.1 (D157, D158), the rest alpha 1.2 | FIXED | no | [K401](k/K401.md) |
| K402 | a client that was killed or lost power blocks other clients' appends and truncates of its open files until an operator shuts its session out by hand; sessions do not expire by themselves (alpha 1.2) | Server sessions and leases, fencing; alpha 1.2 (the user, Dec 14, D133) | OPEN | no | [K402](k/K402.md) |
| K403 | after one fsync() or close() returned EIO for bytes the servers refused, every later write() and fsync() on that file from that mount returns EIO until the file system is mounted again (the give-up below the published size; a growing file is K459) | client, write-back error state after a give-up | FIXED | no | [K403](k/K403.md) |
| K404 | when the device that owns a connection's address cannot do RDMA, the transport silently uses the first usable device, on another network than the one configured | Transport, RDMA device choice; alpha 1.2 (fable, Dec 14) | FIXED | no | [K404](k/K404.md) |
| K405 | after an unclean stop a returning member checks every local fragment before repair can start, so the time to the first repair grows with the data on the member | Storage engine, member start-up; alpha 1.1 (fable, Dec 14) | OPEN | no | [K405](k/K405.md) |
| K406 | open() with O_CREAT and without O_EXCL can return EEXIST when the existing name cannot be looked up in eight tries | client namespace, create path (efs_fuse/namespace.c) | FIXED | no | [K406](k/K406.md) |
| K407 | a member that cannot open or read its metadata store's MANIFEST starts as an empty store and unlinks every segment file | metadata store start-up (src/kv/kv_lsm.c), stored data | VERIFIED | yes | [K407](k/K407.md) |
| K408 | 24 timed waits build their deadline from CLOCK_REALTIME, so a wall-clock step shortens or lengthens them | member and client timed waits (pthread_cond_timedwait on default condition variables), timeouts | OPEN | no | [K408](k/K408.md) |
| K409 | while one server stays down, the copies owed to a server that came back can be repaired late: the repair scan first passes everything waiting for the down server | Server rebuild, scan order (raft_host.c host_rebuild_pass/dg_one); related to K358 (rate) and K378 (retry on return) | OPEN | no | [K409](k/K409.md) |
| K410 | utimensat() on a file under write can wait 76.7 s with no deadline and then return EBUSY (K128's forced worst case) | client, utimens beside a writer; wait without a deadline | FIXED | no | [K410](k/K410.md) |
| K411 | efs-kv-bench's efsd-model phase fails efs_kv_lsm_view_pin with -13 (busy) in about half of the smoke runs, on devel and train 1 | metadata key-value store; view pin under contention; make test flake | VERIFIED | no | [K411](k/K411.md) |
| K412 | ftruncate() to the file's current size returns 0 but leaves st_mtime and st_ctime unchanged (Linux advances both) | client truncate; file times; member-stamped times (K376, times-fix) | OPEN | no | [K412](k/K412.md) |
| K413 | write() or fsync() returns ENOSPC after three servers answered "full", while a server that was not asked still has room | client placement; capacity | VERIFY | no | [K413](k/K413.md) |
| K414 | with one member that answered and then stalls, a background mount exits 1 after 30 s and a foreground mount waits 30 s per attempt | client start-up (metadata bootstrap status request) | VERIFIED | yes | [K414](k/K414.md) |
| K415 | stat() of a file no other mount holds returns EIO after 30 s: the leader answers the mount's session registration BUSY at a 2 s cap, then applies it | server own-proposal wait (2 s cap) and the client's session registration re-send | OPEN | no | [K415](k/K415.md) |
| K416 | Unit cases and harnesses that need a fault build (EFS_FAULTS) never run in any gate, so a fix's guard can be removed with every gate green | test infrastructure (gate recipe) | VERIFIED | yes | [K416](k/K416.md) |
| K417 | calls that cannot finish return their error later than the 30 s limit: stat() after 37 to 60 s, fsync() after 33.5 to 36.7 s | client call bounds (D64) | OPEN | no | [K417](k/K417.md) |
| K418 | a MANIFEST cut at a line boundary or with a damaged sequence number opens as a shorter list, and the member unlinks the omitted segment files | metadata store start-up (src/kv/kv_lsm.c), stored data | VERIFIED | yes | [K418](k/K418.md) |
| K419 | efs-bench in network mode is refused by every member: it sends BENCH_PUT without a connection declaration | tools (src/bench/efs_bench.c), protocol declaration gate | CLOSED | no | [K419](k/K419.md) |
| K420 | the peer pool refuses a peer in cooldown before looking at connections already open to it | server forwarding, connection pool (src/common/peer_pool.c) | FIXED | no | [K420](k/K420.md) |
| K421 | the client follows a NOT_PRIMARY hint with no pause for chunk-map reads and session commands, up to 15 times in a call, so two servers that name each other get a burst of requests | client routing (src/client/inode_rpc.c rpc_send_recv_shard) | OPEN | no | [K421](k/K421.md) |
| K422 | a file of 16 KiB + 1 B to 64 KiB takes three 69,632 B fragment files, 3.19 to 12.7 times its size; the second data fragment is all zeros | data layout, small files above the packing threshold | OPEN | no | [K422](k/K422.md) |
| K423 | a burst of small files takes up to 26 times its settled space until the packer catches up, so write() or close() can meet ENOSPC or a quota that the settled data would fit | space accounting, small-file packing lag | FIXED | no | [K423](k/K423.md) |
| K424 | a mount remembered only 64 files it had read, so two files could collide and each read() asked the servers again | client read path, many files | FIXED | no | [K424](k/K424.md) |
| K425 | a mount started right after umount of the same mount point returned can fail with 'cannot establish safe-stop control channel' while the old efs-fuse is still exiting | client mount lifecycle | FIXED | no | [K425](k/K425.md) |
| K426 | posix_fallocate() past the room claimed by another mount returned 0 on devel where ENOSPC was expected (test_b6_room_claimant, once) | space accounting, cross-mount room claims | FIXED | no | [K426](k/K426.md) |
| K427 | unlink(), rmdir(), rename(), mkdir() and the first stat() of a file, and read() during a copy, sometimes take one heartbeat (about 50 ms) instead of about 1 ms | metadata and read latency, commit propagation | FIXED | no | [K427](k/K427.md) |
| K428 | a write ticket the server admitted stays "putting" for good when the client loses the admit answer: 8 to 12 tickets per 4 lost answers outstanding at unmount, never settled | put ticket ledger, client admit path | CLOSED | no | [K428](k/K428.md) |
| K429 | after the servers refuse an upload for good, the mount retries the failed flush without end and without pause, about 1,260 times a second in the test; the program is correctly told EIO | client flush retry, put admission | VERIFIED | no | [K429](k/K429.md) |
| K430 | test_bench_cli fails on a slow disk: its 50 ms data window must hold more than one read | test, timing assumption | FIXED | no | [K430](k/K430.md) |
| K431 | after its session is fenced, a mount cannot be stopped with client.sh stop or --force-discard; only SIGTERM to efs-fuse ends it | client teardown and the stop tool, after an operator fence | FIXED | no | [K431](k/K431.md) |
| K432 | efs-fuse refuses to mount with 'cannot establish safe-stop control channel' when $TMPDIR is too long for its control socket path | client mount start, stop-control endpoint | FIXED | no | [K432](k/K432.md) |
| K433 | make_test_summary.sh cannot pass test-long's fault-unit lines: it runs make -n lines outside make, so test-fault-units' exports and prerequisites are lost | test runner (G part 1) | FIXED | no | [K433](k/K433.md) |
| K434 | metadata_route_smoke aborts on its first LOOKUP reply: it expects the size of a smaller reply structure | test tool, wire structure size | FIXED | no | [K434](k/K434.md) |
| K435 | a server keeps one small file for every client session that ever ended and never removes it, and reads them all when it starts after a crash | storage member, session seal files, space and start-up work | OPEN | no | [K435](k/K435.md) |
| K436 | EFS_RAFT_OBS prints rtt_avg as if it were a round trip; it is the time of a whole batch divided by its frames | diagnostics, Raft sender statistics | FIXED | no | [K436](k/K436.md) |
| K437 | test_bench_cli --smoke fails on Linux: a failing fsync stops efs-bench at store open, before the BENCH_FAIL line the test expects | test, benchmark failure report | FIXED | no | [K437](k/K437.md) |
| K438 | a chunk retained under put quota backpressure is dropped: close() and unmount report nothing, the bytes are in no store and no line names them (1 round in 263) | client write path, data loss without an error | CLOSED | no | [K438](k/K438.md) |
| K439 | write() that meets data the mount is still discarding after a failed save can fail with EIO or EAGAIN instead of waiting for it (from source, not reproduced) | client, errno | OPEN | no | [K439](k/K439.md) |
| K440 | unmount waits up to 100 ms for the open-retry worker's sleep before the mount process exits | client, latency | FIXED | no | [K440](k/K440.md) |
| K441 | close() of a read-only descriptor waits for an in-flight fsync() of the same file on the same mount (the kernel's fuse_flush takes the inode lock) | client, latency | CLOSED | no | [K441](k/K441.md) |
| K442 | CLOSED, not a defect: a mount killed by the test fixture during a leaderless unmount wait left its session active (D150/K402) | client, unmount, session | CLOSED | no | [K442](k/K442.md) |
| K443 | near a full backing file system statfs() (df) reports the quota's remainder as free while fsync() and close() return ENOSPC | client, statfs, capacity | VERIFIED | no | [K443](k/K443.md) |
| K444 | an unmount waiting for a metadata leader prints nothing: an operator cannot tell a wait from a hang | client, unmount, diagnostics | FIXED | no | [K444](k/K444.md) |
| K445 | sequential write speed appears limited by the metadata log, not by the drives (not shown): one mount reaches 530 to 620 MiB/s on three drives and four writers add almost nothing, with about 3.6 synced log entries for each MiB | client and server, sequential write throughput, ticket admission; alpha 1.1 | OPEN | no | [K445](k/K445.md) |
| K446 | read() on a mount that knows it is fenced still returns data (the other mount's current bytes) instead of EIO, on descriptors opened before the fence | client, fencing, read path | FIXED | no | [K446](k/K446.md) |
| K447 | role and term change records can be dropped by the telemetry queue (trylock, full queue), leaving a member's log without them | server, telemetry, diagnostics | FIXED | no | [K447](k/K447.md) |
| K448 | four test-long cells run about three times their budget rows on fcstor hosts, on devel and branches alike | tests, gate timing | CLOSED | no | [K448](k/K448.md) |
| K449 | with one member hung but connected, the first call per mount that reaches it takes about 5 s (5.0-6.1 s); a killed member costs only the election (about 1.3 s) | client, connection admission, latency | FIXED | no | [K449](k/K449.md) |
| K450 | a process that is not UID 0 but holds CAP_FOWNER gets EPERM from utimensat() with explicit times and from chmod() on a file it does not own; Linux returns 0 | client, permissions, POSIX | FIXED | no | [K450](k/K450.md) |
| K451 | any user may set the times of the mount's top directory to now without write permission on it; Linux returns -1 EACCES | client, permissions, POSIX | CLOSED | no | [K451](k/K451.md) |
| K452 | client.sh stop does not reach the mount when the members have no metadata leader (efs-fuse --stop itself does) | client, stop control | FIXED | no | [K452](k/K452.md) |
| K453 | when the session end gives up at unmount, the mount prints no line naming the session uuid and the fence command | client, unmount, operator output | FIXED | no | [K453](k/K453.md) |
| K454 | rmdir() of a directory that once held more than 65,536 names leaves 64 rows and its inode number in the metadata store for good; so does a rename() that replaces one | metadata leak | OPEN | no | [K454](k/K454.md) |
| K455 | listing the mount's top directory does not check read permission on it; Linux returns -1 EACCES | client, permissions, POSIX | FIXED | no | [K455](k/K455.md) |
| K456 | a leader starts a snapshot transfer again from its first part whenever it takes a newer image, so a member that fell behind may never catch up under load | Raft snapshot transfer | OPEN | no | [K456](k/K456.md) |
| K457 | a member that cannot look at one of its store roots takes the fragment for absent, so a PUT can create a second copy on another root | member fragment write (src/server/store.c root lookup) | FIXED | no | [K457](k/K457.md) |
| K458 | stat() on one mount can return the old mode for up to 50 ms after another mount's chmod() returned | client attribute memo (src/client/efs_fuse/getattr.c) | FIXED | no | [K458](k/K458.md) |
| K459 | after a give-up past the published size of a growing file, fsync() goes on returning EIO after the kept bytes were stored | client, write-back error state after a give-up | FIXED | no | [K459](k/K459.md) |
| K460 | one mount keeps 14 to 62 connections to each member, so 66 to 290 mounts fill a member's 4,096 | client connection pool (src/client/node_cache.c) | OPEN | no | [K460](k/K460.md) |
| K461 | a new leader without a file for its snapshot point can prepare a full image again and again while writes go on, and send none | Raft snapshot export | OPEN | no | [K461](k/K461.md) |
| K462 | new files of one directory use only some of a member's drives (one of 4, 7 of 14) until those are 64 MiB ahead | storage engine, choice of the drive for a new fragment | FIXED | no | [K462](k/K462.md) |
| K463 | a server's memory for metadata blocks has no overall limit, only one per store file: about 27 GB at 2^32 files (derived), and the server can be ended for lack of memory | metadata store, memory; alpha 1.5 since Dec 23 (D192), before that 1.4 | OPEN | no | [K463](k/K463.md) |
| K464 | the degraded total printed at unmount leaves out the chunks that fsync() marked, so it can say 0 while data is on two of three members | client diagnostics, unmount line | OPEN | no | [K464](k/K464.md) |
| K465 | open() returns EIO after 16 tries of the name lookup while the metadata group only answers BUSY; the end is a number of tries, not 30 s without progress | client, metadata read retries | FIXED | no | [K465](k/K465.md) |
| K466 | on slow drives the mount's last step for a closed file fails with EIO about 52 s after the last flush; no program is told by that step, and in the runs checked 33 of 33 files were whole | client, giving cache rights back at the last close | OPEN | unstated | [K466](k/K466.md) |
| K467 | a change of mode and owner that arrives as one request is stored as two changes; a kill or an error between them leaves only the first | client and metadata, attribute changes | OPEN | no | [K467](k/K467.md) |
| K468 | a member that receives the last part of a metadata image answers nothing in any group while it runs fsync() on the whole file: 4.8 s at 3.49 GB | Raft snapshot import | FIXED | no | [K468](k/K468.md) |
| K469 | a metadata snapshot image has no checksum over its rows: a changed bit in a value is installed on the receiving member without an error | Raft snapshot transfer and import | OPEN | no | [K469](k/K469.md) |
| K470 | open(O_CREAT/O_EXCL) creates the file and then returns EBUSY without a log line when a later step of the open gets no answer | FUSE client, create and open | FIXED | no | [K470](k/K470.md) |
| K471 | two packer jobs write the pause after a failed copy without an atomic | Member daemon, packer | FIXED | no | [K471](k/K471.md) |
| K472 | stat() or open() that waits for another mount returns EINTR when the program gets an ordinary signal | FUSE client, metadata reads and open | FIXED | no | [K472](k/K472.md) |
| K473 | read() can return EIO beside a write to the same bytes, although both copies are whole | FUSE client, read path | FIXED | yes | [K473](k/K473.md) |
| K474 | after a failed read of the old chunk, 33 small separate write() calls can store zeros over its other bytes; fsync() returns 0 | FUSE client, write cache; silent loss | FIXED | yes | [K474](k/K474.md) |
| K475 | a member whose drive hangs is not reported: no log line on it or on the leader, only a rising number in raft-status | Server, operator's view | VERIFIED | yes | [K475](k/K475.md) |
| K476 | a read that finds a damaged fragment is served from the other copies, but the damaged one is not repaired and not shown | Storage server and client read path, durability | OPEN | no | [K476](k/K476.md) |
| K477 | small changes of a file that stays open are never written out by time; a client crash loses them however old they are | client, write cache, durability | OPEN | no | [K477](k/K477.md) |
| K478 | truncate(), ftruncate(), fallocate() and utimensat() return EBUSY where Linux returns EIO, after a flush that makes no progress for 30 s | client, error numbers, POSIX | OPEN | no | [K478](k/K478.md) |
| K479 | fsync() returns 0 with one good copy left when one copy is known to be missing and a second was damaged afterwards without anything reporting it; a later read() returns EIO | metadata and client, durability | OPEN | no | [K479](k/K479.md) |
| K480 | a member's limit of 4,096 connections is a constant: an operator can neither raise it nor see that it is near | Server, operator's view, scale | OPEN | no | [K480](k/K480.md) |
| K481 | fsync() on a full store waits 30 s and returns EIO to most callers, where ENOSPC is owed at once | client, error numbers and waits at a full quota | VERIFIED | no | [K481](k/K481.md) |
| K482 | after ftruncate(), read() of a part this mount has just written again returns zeros for up to about 100 ms, with no error | client, read path; read after write | FIXED | yes | [K482](k/K482.md) |
| K483 | a mount that gets SIGTERM while calls are in flight prints nothing until they have ended, for a minute and more | client, unmount, diagnostics | VERIFIED | no | [K483](k/K483.md) |
| K484 | a new mount fails at once when the members are at their connection limit, and may tell the operator to upgrade | client, mount start-up, operator's view | FIXED | no | [K484](k/K484.md) |
| K485 | read() returns the version before a write() that had returned 30 and 77 ms earlier on the same mount | client, read path; read after write | FIXED | yes | [K485](k/K485.md) |
| K486 | after a member has found one of its copies missing, nothing checks its other copies | server, durability, operator's view | OPEN | no | [K486](k/K486.md) |
| K487 | with every member near its connection limit, the metadata leaders are handed on hundreds of times within minutes | server, leadership under overload | OPEN | no | [K487](k/K487.md) |
| K488 | one stat() takes 14 to 15 s while a member is frozen; the others take at most 7 s | client or metadata leader change; latency with a member down | FIXED | no | [K488](k/K488.md) |
| K489 | with every upload refused while buffer room comes and goes, write(), fsync() and close() end with EIO only after 81 to 270 s | client, waits on a full or refusing store (D64) | OPEN | no | [K489](k/K489.md) |
| K490 | fsync() returns 0 with a copy counted that its member already knows is lost, when the copy was stored and lost in the member's present run | server, durability after a run-time find | FIXED | no | [K490](k/K490.md) |
| K491 | after a write that was given up, a new write() to the same file can be dropped, and the next fsync() returns 0 | client, lost data without an error | FIXED | no | [K491](k/K491.md) |
| K492 | every file or name that is removed leaves small records in the metadata store for good | metadata leak | OPEN | no | [K492](k/K492.md) |
| K493 | after a drive's mount goes away under a running efsd, new data is written to the system disk and acknowledged | durability | OPEN | no | [K493](k/K493.md) |
| K494 | a server whose storage directories are all empty after a boot starts as the same member with an empty store, if its metadata is on another disk | durability | FIXED | no | [K494](k/K494.md) |
| K495 | a server whose data drive has failed cannot come back with a new, empty drive: there is no way to replace a drive or a server | operations | OPEN | no | [K495](k/K495.md) |
| K496 | fsync() after a write of a few bytes takes about twice as long since an earlier repair, because the flush reads that part of the file again | performance | OPEN | no | [K496](k/K496.md) |
| K497 | fsync() and close() return EIO after 30 s while the cluster's first server runs with an empty data directory, although the other two are healthy | client, publication of a write | FIXED | yes | [K497](k/K497.md) |
| K498 | a server that lost its log votes in the old cluster: the first server, started on an empty data directory, grants a pre-vote under its old number | metadata, raft | FIXED | yes | [K498](k/K498.md) |
| K499 | every file that is removed leaves two rows, about 180 bytes, in the metadata store of each server for good | metadata leak | OPEN | no | [K499](k/K499.md) |
| K500 | a flush moves the cached part's base before its upload: read() can return old bytes after another mount's close(), and a report can name a base its object was not built on | wrong data | FIXED | yes | [K500](k/K500.md) |
| K501 | a mount stores bytes it already had accepted once more, over another mount's newer write; every call returns 0 | wrong data, silent loss | FIXED | yes | [K501](k/K501.md) |
| K502 | new mounts are refused for as long as busy mounts hold all of a member's connections; nothing gives any back | client connection pool, scale | OPEN | no | [K502](k/K502.md) |
| K503 | writing a metadata image takes about 1 MiB of memory per metadata segment at once, so it grows with the store | metadata store, memory | FIXED | no | [K503](k/K503.md) |
| K504 | an I/O error on a server's first data drive makes that server refuse every upload, though its other drives are healthy | storage member, drive failure | OPEN | no | [K504](k/K504.md) |
| K505 | a read looks for a fragment on one drive after the other when its first guess is wrong: the cost grows with the number of drives | storage engine, read path, performance | OPEN | no | [K505](k/K505.md) |
| K506 | the metadata store's files have no checksum over their rows: a bit that changes on the drive is read back as metadata without an error | metadata store, data integrity | OPEN | no | [K506](k/K506.md) |
| K507 | a member with a damaged metadata block records a committed change as refused while the other members carry it out | metadata store, data integrity; also the efsd SIGSEGV on a damaged segment (kv_seg.c) | VERIFIED | no | [K507](k/K507.md) |
| K508 | a full-chunk write() over existing data leaves zeros in the file when an earlier write() of the same file was given up | client, write-back after an error | FIXED | no | [K508](k/K508.md) |
| K509 | with two members bad at once and a third free, an upload never tries the free one: fsync() returns EIO after about 60 s | client, error although a good member is free | OPEN | no | [K509](k/K509.md) |
| K510 | truncate() and open() with O_TRUNC returned EIO after 8 s although the members were alive and answering | client, false error under load | VERIFIED | no | [K510](k/K510.md) |
| K511 | after a failed upload retry, a given-up older write leaves no mark: fsync() returns EIO once, later calls 0, although older bytes stand there | client, lost write reported only once | FIXED | no | [K511](k/K511.md) |
| K512 | an upload that ends while a retry of the same part is under way is thrown away; if the retry fails and an older upload is given up, bytes are lost with one EIO | client, lost write reported only once, several faults at once | OPEN | no | [K512](k/K512.md) |
| K513 | two thread races reported by ThreadSanitizer: the transaction finisher's stop flag in the server, the member count in the client | server and client, thread safety | OPEN | no | [K513](k/K513.md) |
| K514 | fsync() returns EIO for a write() that a retry would have stored, when another mount writes the same 128 KiB part | client, write-back after a refusal | FIXED | no | [K514](k/K514.md) |
| K515 | a group's leader sends the same data again every 50 ms, without end, to a member that takes it and never answers | server, Raft replication; network load | OPEN | no | [K515](k/K515.md) |
| K516 | with one slow drive on one member, 12 mounts fill all 4,096 connections of that member | client connections and server accept loop; one slow drive | OPEN | no | [K516](k/K516.md) |
| K517 | many calls hand the client's internal "no answer in time" to the program as EBUSY, where Linux has no EBUSY | client, error numbers, POSIX (D180) | VERIFIED | no | [K517](k/K517.md) |
| K518 | truncate(), utimensat() and setxattr() fail after exactly 1 s when one older operation of the mount is still waiting for its answer | client, operation identities; a member that hangs | FIXED | no | [K518](k/K518.md) |
| K519 | a server that runs but has no room for another connection is listed as DOWN, and a new mount calls it an older daemon or down | operator status and mount message | OPEN | no | [K519](k/K519.md) |
| K520 | flock(): the holder's unlock could be refused while 16 lock requests of the same mount waited, and the lock stayed held for minutes | client lock waits; healthy cluster | VERIFIED | no | [K520](k/K520.md) |
| K521 | 4 KiB random write() from one process runs at 7.09 MiB/s and costs the mount 132 CPU seconds per GiB | performance; client CPU | OPEN | no | [K521](k/K521.md) |
| K522 | rewinddir() on an open directory gives the first listing again: names removed since are still returned | client; directory listing | OPEN | no | [K522](k/K522.md) |
| K523 | a mount refused because its version differs says only that it could not discover the cluster | client; error text at mount | OPEN | no | [K523](k/K523.md) |
| K524 | a member that resets a connection while it restarts is taken for one at its connection limit, and fsync() stores two of three | client connection pool | OPEN | no | [K524](k/K524.md) |
| K525 | read() can fail with EIO in the instant a silent member answers again | client read path | OPEN | no | [K525](k/K525.md) |
| K526 | truncate() to a size beyond the largest file returns EIO instead of EFBIG | client; error code of a call | OPEN | no | [K526](k/K526.md) |
| K527 | two uploads of one part outstanding, the later one refused: the mount's older bytes can go over another mount's newer ones | wrong data, silent loss; the rest of K501 | OPEN | no | [K527](k/K527.md) |
| K528 | (by reading and a unit test; needs writes under 128 KiB and is not shown to occur) after one upload's metadata answer never arrives and 4,096 later uploads follow, the mount can start no further uploads for the parts that use that upload stream: fsync() and close() return EIO after 30 s | hang or honest error after 30 s; no wrong data seen | OPEN | no | [K528](k/K528.md) |
| K529 | one request to start an upload that arrives after 4,096 later ones and is refused stops one of the mount's 64 upload streams until the mount is restarted: write(), fsync() and close() that need it return EIO | EIO until the mount is restarted; no wrong data seen | OPEN | no | [K529](k/K529.md) |
| K530 | test tool only: two options of the release test driver call functions that do not exist and end with an error | test only | VERIFIED | no | [K530](k/K530.md) |
| K531 | after a program rewrote the same part of a file without a pause, a mount may no longer be able to store it: close() returns EIO, and calls on another file can stand | accepted write()s not stored, reported by EIO at close(); what the file holds then is not read yet | VERIFIED | no | [K531](k/K531.md) |
| K532 | client, by reading: two locks are taken in both orders (the unmount gate and the control lock), one order only trying the lock; whether this can end in a standstill is not shown | possible hang; by reading only | OPEN | no | [K532](k/K532.md) |
| K533 | one close() can store a copy of its own that is a piece, and two pieces seen at one moment carry the same number | client, order of a mount's own uploads; by source | OPEN | no | [K533](k/K533.md) |
| K534 | the unit test of telemetry events fails when the reporter pauses: it sends more than there is room for | test only | OPEN | no | [K534](k/K534.md) |
| K535 | two efs-fuse starts on one mount point at the same moment: the one that is refused can unmount the other's mount | client, start and unmount | OPEN | no | [K535](k/K535.md) |
| K536 | one call can use several waits of its own in a row: write() and fsync() of up to 103 s with a refusing store | client, waits on a full or refusing store (D64) | OPEN | no | [K536](k/K536.md) |
| K537 | efs-fuse --stop with a path through a symlink does not find the mount and blames TMPDIR | command refused with a wrong reason; or, under a second mount on the same path, the hidden mount stopped; no loss shown | OPEN | no | [K537](k/K537.md) |
| K538 | a mount marks a server as down while that server is answering it on open connections, because one new connection to it stayed unanswered for 5 s | fsync() returns EIO though the member answers | OPEN | no | [K538](k/K538.md) |
| K539 | fsync() returns EIO after 30 s though two of three copies are stored, when the third member stays up and answers BUSY all that time | one member's trouble fails a save | OPEN | no | [K539](k/K539.md) |
| K540 | one write() of 128 KiB and fsync() sometimes uploads the same part twice | extra write traffic; no wrong bytes seen | OPEN | no | [K540](k/K540.md) |
| K541 | fsync() can return EIO before 30 s without progress: four attempts that fail at once end it | error returned earlier than the stated wait; the error is reported, no wrong bytes seen | OPEN | no | [K541](k/K541.md) |
| K542 | two tests take about twice their time limits on one test host, on 1.0 and on 1.0.1 alike, so a real slowdown could hide in them | tests, time; every run passes | OPEN | no | [K542](k/K542.md) |
| K543 | in 1.0 (repaired in 1.0.1, one mounted check owed): a server that cannot read one sector of its metadata drive reported success from its next clean-up of the store and brought removed files back, on that server only | metadata store, data integrity; a read error on one member's drive | FIXED | no | [K543](k/K543.md) |
| K544 | a branch of the stale replay stores the published bytes in place of the mount's own and answers success; no way to it is known | client, possible silent loss of an accepted write; by source | OPEN | no | [K544](k/K544.md) |
| K545 | a member whose metadata compaction failed stops applying but keeps leading: every change returns EIO after 30 s until it is stopped, in 1.0 too | availability; a read error on one member's metadata drive | VERIFIED | no | [K545](k/K545.md) |
| K546 | a member takes a row missing from its own store as proof that a file is dead (by source) | metadata store, possible data loss; by source, not run | VERIFIED | no | [K546](k/K546.md) |
| K547 | a server accepted ACTIVATE_LANE without a client session | metadata, missing second line of defence; needs a wrong inode number first | VERIFIED | no | [K547](k/K547.md) |
| K548 | a server with a damaged metadata store had no command that rebuilds it from the other servers | operations, recovery of a damaged member | FIXED | no | [K548](k/K548.md) |
| K549 | when two files of a server's metadata store cover the same keys, the next clean-up keeps the older values without any message: 100 of 100 newer rows were lost in the test | metadata store, silent wrong data; needs K543's damage first | VERIFIED | no | [K549](k/K549.md) |
| K550 | a member whose listen backlog is full is never marked silent: a waiting request is held the whole 30 s instead of about 6 s | availability, client waits | OPEN | no | [K550](k/K550.md) |
| K551 | log line only: fsync-split always prints report_ms 0 or 1, the whole time appears under flush_ms | diagnostics, a wrong figure; no call affected | OPEN | no | [K551](k/K551.md) |
| K552 | a chunk-mapping request waits behind a data fetch because both use the same fetch workers | client, read path; speed, no errno, no wrong byte | OPEN | no | [K552](k/K552.md) |
| K553 | setting the modification time of a directory with 65,536 or more names can fail after a mkdir, rmdir, link, rename or unlink in it | metadata, spread directory; errno; an old limit, in 1.0 by source | OPEN | no | [K553](k/K553.md) |
| K554 | while servers do not answer, a close() or an unlock by flock() of one file can make open() of another, unrelated file fail with EIO after 30 s (about 1 file in 64) | client, open path; errno on an unrelated file while members are silent | OPEN | no | [K554](k/K554.md) |
| K555 | after a create that was given up, a file stays marked as held by one mount; this is put right only when another mount asks for the file, and that call then waits or gets EIO after 30 s if the holder is dead | delegation state; no errno and no hidden bytes seen; work left undone until asked for | OPEN | no | [K555](k/K555.md) |
| K556 | a create, unlink or rename of a name waits behind a parked lookup of another name in its directory | client, namespace calls beside a dead holder's lookup | OPEN | no | [K556](k/K556.md) |
| K557 | a file lock handed to a waiting program whose mount has since been killed blocks other mounts' lock requests (EAGAIN) until an operator shuts that mount's session out | limit, lock; not a crash; the fence releases it | OPEN | no | [K557](k/K557.md) |
| K558 | fsync() returns EIO within seconds when a replayed record meets one BUSY answer | client, false error; the later close() stored the bytes (by a unit on a model of the path, not on a mount) | FIXED | yes | [K558](k/K558.md) |
| K559 | read() returns EIO after about 11 s when two of three fragments cannot be fetched in time | client, false error on read(); no wrong byte | OPEN | no | [K559](k/K559.md) |
| K560 | read() can return old bytes after another client rewrote them in place and closed the file | wrong data returned with success; reachable by source, never seen on a mount | FIXED | no | [K560](k/K560.md) |
| K561 | the client crashes when a late chunk map answer is refused during a flush, and the whole mount is gone | client crash, possible silent memory overwrite; new in 1.0.1 | FIXED | yes | [K561](k/K561.md) |
| K562 | a Raft log cut is durable before the rows it covers: after a power loss a server lacks metadata it had applied and does not notice | silent loss of metadata on one member at a power loss or kernel crash; also in 1.0 | FIXED | yes | [K562](k/K562.md) |
| K563 | a snapshot image offered to a server that has applied past it can hide unsaved metadata, and a start does not check for it | silent loss of metadata on one member at a power loss or kernel crash; also in 1.0 | OPEN | no | [K563](k/K563.md) |
| K564 | a late answer about a file's size, asked before this mount's own ftruncate(), puts the old size back into the mount's internal table until the next answer; no wrong stat() or read() seen | client cache order; also in 1.0 | OPEN | no | [K564](k/K564.md) |
| K565 | while every server's metadata store has no room, no server leads, and calls wait or fail | availability at a full memtable; also in 1.0 | OPEN | no | [K565](k/K565.md) |
| K566 | an efs-fuse process can stay for ever after its unmount, and other mounts then get EIO on the files it had open | client hang at exit; also in 1.0 | FIXED | yes | [K566](k/K566.md) |
| K567 | after a power loss a server can refuse to start, because its metadata store is ahead of its own log | a server does not start after a power loss or kernel crash; also in 1.0 | OPEN | no | [K567](k/K567.md) |
| K568 | no test shows that the record of an overwritten object outlives a server that is down, and is retired after it returns | test, space reclamation with one server down | OPEN | no | [K568](k/K568.md) |
| K569 | truncate() to a size can lose to a steady writer on another mount for as long as that writer runs | client and server, fairness of truncate() between mounts | OPEN | no | [K569](k/K569.md) |
| K570 | near the mount's limit for unsaved data, every write() searches the whole write cache: up to 2 processor cores with 24 writers | client hot path (speed): a search whose cost grows with the data waiting in the client's cache | OPEN | no | [K570](k/K570.md) |
| K571 | fsync() waits for data of other programs written to the same drive as a member's store | server, durability barrier (speed): the wait depends on data that is not EFS's | OPEN | no | [K571](k/K571.md) |
| K572 | (by reading) after a client's session is shut out, a server can confirm the shut-out from a file it never synced to its drive; a power cut could undo it | server, storage fence durability (fragments); by reading, not reproduced | OPEN | no | [K572](k/K572.md) |
| K573 | a file created and unlinked by a mount that is then killed keeps its metadata for good | metadata store, space never freed; no file data lost or held; shown on a mount with a test hold (`99b14b1145`) | OPEN | no | [K573](k/K573.md) |
| K574 | an O_APPEND write() that was acknowledged is lost when it comes right after a write() into the same part returned EIO while an upload of it was out | client, append path; acknowledged bytes lost (write() returned its count, fsync() 0) | FIXED | unstated | [K574](k/K574.md) |
| K575 | bytes of a write() that returned EIO, on a file open on several mounts, can still become visible when a background upload of that part finishes just after the failure | client, shared write path; bytes of a failed write() can become visible; red in a sliced unit, not seen on a mount | OPEN | no | [K575](k/K575.md) |
| K576 | a member that cannot import a snapshot is sent the whole image again at once, back to back, for as long as it fails | server, raft snapshot send; wasted traffic while a member cannot import | OPEN | no | [K576](k/K576.md) |
| K577 | the test runner rebuilds built targets while tests use them, so binaries of one tree can carry different build ids | test harness; a unit can start or link a file being rewritten, and ids can differ within one run | OPEN | no | [K577](k/K577.md) |
| K578 | efs-bench ends with an I/O error on a healthy cluster when more than 256 MiB is unsaved | tool defect (`efs-bench`), false error; mounts are not affected; 1.0 and 1.0.1 (bucket page, "seen") | OPEN | unstated | [K578](k/K578.md) |
| K579 | thread checker finding at server start: one thread reads an internal pointer while another sets it; no effect on a program seen | data race at server start (ThreadSanitizer); 1.0.1 by reading; 1.0 not confirmed | OPEN | unstated | [K579](k/K579.md) |
| K580 | an entry whose apply was refused memory after its batch was logged is applied again, and members then differ | metadata divergence after a memory refusal; also in 1.0 by reading | VERIFIED | unstated | [K580](k/K580.md) |
| K581 | an unmount while the metadata servers have no quorum keeps efs-fuse running about 30 s for each unsaved 128 KiB, with no total limit | client / unmount, availability; also in 1.0 by reading | OPEN | unstated | [K581](k/K581.md) |
| K582 | one server whose drive stops answering, while a client's session is being shut out there, freezes that server's metadata work: other mounts' calls fail with EIO after 30 to 90 s | availability, false error for other sessions; 1.0 by reading; forced with a test hook, not a failing drive | OPEN | unstated | [K582](k/K582.md) |
| K583 | two members behind on a metadata group forward a refused request to each other: stat(), lookups and open(O_CREAT) fail EIO after about 30 s | availability, false error with a live leader; forced on a mount; 1.0 by reading | OPEN | no | [K583](k/K583.md) |
| K584 | a metadata server restarted without a reboot can lose, at a later power loss, what it had synced since: KV log and Raft log | loss of acknowledged metadata, votes or terms; also in 1.0 | VERIFIED | no | [K584](k/K584.md) |
| K585 | write() returns EIO when the servers first chosen for a new chunk include two that are down, although others are up | false error with enough healthy members (four or more); 1.0 by reading | OPEN | unstated | [K585](k/K585.md) |
| K586 | when the leader and every possible successor are out of memory or file descriptors at once, a server that cannot reach the new leader answers "busy": open() and fsync() return EIO after 30 to 42 s | availability, EIO with a live leader; forced by a test shim; 1.0.1 by reading | OPEN | no | [K586](k/K586.md) |
| K587 | write() succeeds and fsync() or close() of a new file returns EIO, the file staying empty, when another mount looks the name up as it is created | false error and unstored write; forced on a mount of 1.0 and 1.0.1; seen once in 17 runs (bucket page) | OPEN | unstated | [K587](k/K587.md) |
| K588 | (by reading) over RDMA a server's idle connection can miss its wake-up: a call waits until the client's limit of 8 or 30 s and fails with EIO or EBUSY | availability, lost wakeup; also in 1.0; not seen on a mount | OPEN | no | [K588](k/K588.md) |
| K589 | fsync() returns EIO after 0.1 s when a stopping server's refusal of the write permission is not retried; other calls cut the same way return EIO though done | false error with data still in the mount; forced on a mount of 1.0.1; 1.0 by reading; seen once in about 50 restart rounds | OPEN | unstated | [K589](k/K589.md) |
| K590 | a resent unlink() or rename() can answer EIO although made (four or more servers, or three with one part-stopped) | error for a change that was made; 1.0 and 1.0.1 by reading; not forced on a mount | OPEN | no | [K590](k/K590.md) |
| K591 | (by reading) after a server's recovery step and a two-part change cross and the change is then given up, a name can stay EBUSY: open(O_CREAT), mkdir(), truncate() and unlink() on it are refused every time | server, stranded-transaction recovery; 1.0 by reading; never seen in a running cluster | OPEN | no | [K591](k/K591.md) |
| K592 | a fragment file with extra bytes after its right content is served by read() and not reported | damage on disk not noticed; read() returns the right bytes; 1.0 and 1.0.1 by reading | VERIFIED | unstated | [K592](k/K592.md) |
| K593 | a member does not keep its own drive from filling: by source it can then fail to start after a stop; what its calls then return has not been measured | resource exhaustion; by source, not run; 1.0.1 (`156e831bb7bd`) | OPEN | no | [K593](k/K593.md) |
| K594 | write() over RDMA copied each piece of data once more than needed before sending it | performance, copies on write() | VERIFIED | unstated | [K594](k/K594.md) |
| K595 | over TCP a chunk's fragments are sent one member after another, and a socket that is not writable delays the later ones by up to 100 ms | latency under a fault or back-pressure; by source, not run | VERIFIED | unstated | [K595](k/K595.md) |
| K596 | the mount checks up to seven times for the answers to an upload before it sleeps, and reads one fetched fragment's TCP answer with five recv() calls (cost not measured) | CPU and syscall cost per operation; by source, not run | OPEN | unstated | [K596](k/K596.md) |
| K597 | test tool: xprt_bench labels 251 bytes as the last inline payload (a mount's is at most 219) and runs with 64 receive buffers where a mount has 6 | test tool; figures from it are read as a mount's; by source | OPEN | unstated | [K597](k/K597.md) |
| K598 | over RDMA a server copied each 64 KiB upload three times before writing it to the drive, where one copy is enough | performance, CPU per PUT | VERIFIED | unstated | [K598](k/K598.md) |
| K599 | a server does fixed work for every upload and every fetch, whatever the size: allocations, copies, locks and wake-ups (not measured) | performance, member CPU per operation; to be profiled | OPEN | unstated | [K599](k/K599.md) |
| K600 | the zero-payload write path of a member is never taken at 1.0.1; C3 makes it reachable again, so nothing is deleted | dead code on the write path; by source, not run | CLOSED | unstated | [K600](k/K600.md) |
| K601 | a member that lost and regained leadership counts its own copy before it is synced; a power cut of two members can then lose a confirmed change | loss of a confirmed change at a power cut; by source and a unit, never seen in a run | OPEN | unstated | [K601](k/K601.md) |
| K602 | readdir() fetched the whole directory before it returned the first entry, and every later reply walked the list again from entry 0 | client, work done for nothing; measured before the release (listing page) | VERIFIED | unstated | [K602](k/K602.md) |
| K603 | write() of 4 KiB with O_APPEND allocates and zeroes two whole chunk buffers before it reserves its place | client, work done for nothing; nothing measured for this row | VERIFIED | unstated | [K603](k/K603.md) |
| K604 | read(): each batch of chunk fetches starts one worker after the previous batch, so 8 batches of 8 use 15 of 64 workers | client, work done for nothing; nothing measured for this row | OPEN | unstated | [K604](k/K604.md) |
| K605 | near its cache limit, the mount's background sender starts every search for data to send at the same place and takes 64 locks one after another | client, work done for nothing; nothing measured for this row | OPEN | unstated | [K605](k/K605.md) |
| K606 | (from a code review, not checked) a write() of an aligned 1 MiB copies the data twice before sending, three times over cached data | client, work done for nothing; nothing measured for this row | OPEN | unstated | [K606](k/K606.md) |
| K607 | (from a code review, not checked) read() of a 256 KiB file with holes asks the metadata servers three times for the same two answers | client, work done for nothing; nothing measured for this row | OPEN | unstated | [K607](k/K607.md) |
| K608 | rename() in one directory makes several requests one after another and asks the server for the parent directory twice | client, work done for nothing; requests counted on 1.0.1 and 1.0.2, no time saved measured | OPEN | unstated | [K608](k/K608.md) |
| K609 | create() waits for seconds while the metadata store's first level is at its cap and one merge runs | metadata database, waiting for room; measured on the store alone, at 134 million files and more | OPEN | unstated | [K609](k/K609.md) |
| K610 | above the find and statistics catalogue's limit (16 GiB a generation by default) its queries answer from an older snapshot | metadata database, the .efs query catalogue; limit read in source, coverage figure by the review | OPEN | unstated | [K610](k/K610.md) |
| K611 | after a start a metadata server reads its whole store again in the background; until then lookups cannot skip files of the store that do not hold their key | metadata database, start-up cost growing with the store; read in source | OPEN | unstated | [K611](k/K611.md) |
| K612 | readdir() on a server: after the range scan each name of a page is read again from the store, 512 reads for 256 names | metadata database, work per listing; read in source | OPEN | unstated | [K612](k/K612.md) |
| K613 | one deep project tree may load one metadata group: a nested directory goes to its parent's group (to be measured) | metadata database, a measurement row; placement read in source, load not measured | OPEN | unstated | [K613](k/K613.md) |
| K614 | a mount that gets a second SIGTERM or SIGHUP during its unmount dies without giving up its session; other mounts get EIO on its files until an operator shuts the session out | client, unmount; seen once, the cause inferred from logs and source, not reproduced | OPEN | no | [K614](k/K614.md) |
| K615 | a leader sends a follower one batch of log entries and sends the next only after its reply | performance, server Raft; read in source, no cost measured | OPEN | no | [K615](k/K615.md) |
| K616 | one thread and one mutex serve both metadata groups, so applying one group's backlog holds up the other's proposals and reads | performance, server Raft; read in source, no cost measured | OPEN | no | [K616](k/K616.md) |
| K617 | the member-to-member sender sends up to its depth of frames to a peer and then waits for every transport reply before it sends anything else | performance, server Raft; read in source, no cost measured | OPEN | no | [K617](k/K617.md) |
| K618 | (time only, not measured) when a metadata server starts a new image of its state, it syncs twice while holding two locks that every metadata call needs | performance, server Raft; read in source, no cost measured | OPEN | no | [K618](k/K618.md) |
| K619 | a log rotation copies the tail, syncs, renames and syncs the directory while every group's appends wait | performance, server Raft; read in source, no cost measured | OPEN | no | [K619](k/K619.md) |
| K620 | each log record is its own write() call, also when the sync is deferred | performance, server Raft; read in source, no cost measured | OPEN | no | [K620](k/K620.md) |
| K621 | a proposal waits for the whole shared log tail to be durable, also records appended after its own for another group | performance, server Raft; read in source, no cost measured | OPEN | no | [K621](k/K621.md) |
| K622 | a follower that imports a snapshot gets one chunk per round trip, and the last chunk again about every heartbeat while it imports | performance, server Raft; read in source, the resend seen once, no rate measured | OPEN | no | [K622](k/K622.md) |
| K623 | a pending read's index is moved forward by every later commit, so the read waits for writes that arrived after it | performance, server Raft; read in source, no cost measured | OPEN | no | [K623](k/K623.md) |
| K624 | a pread() of 4 KiB at a random place fetches the whole 128 KiB chunk: about 31 bytes from the members for each byte returned | client read path, performance; counted on a mount, one run per build | OPEN | no | [K624](k/K624.md) |
| K625 | on a full store an append is refused at close() and its bytes come later; meanwhile another mount sees the new size without the bytes | client, full store, what another mount reads; seen in two of three runs | OPEN | no | [K625](k/K625.md) |
| K626 | unlink() of a last link on the transaction path can delete the row under a descriptor another client opens meanwhile | metadata, unlink beside open(); shown on a mount with a test hook, and without a hold for files moved across groups | OPEN | no | [K626](k/K626.md) |
| K627 | every write() with O_APPEND of 4 KiB costs about 14 to 17 ms | performance, client and metadata; measured on 1.0.1 and on the 1.0.2 trial | OPEN | no | [K627](k/K627.md) |
| K628 | stat() or read() beside a truncate() on another mount can see a size smaller than both the old and the new one | server, what another mount reads during truncate(); shown by a unit on 1.0.1's code | VERIFIED | unstated | [K628](k/K628.md) |
| K629 | efs-mgmt raft-mkfs that arrives while the cluster forms by itself is refused after 20 s as "not formed" | server, administration; a false refusal; seen once, cause by source | OPEN | unstated | [K629](k/K629.md) |
| K630 | efsd started by server.sh ends by SIGHUP when the terminal ends, if server.sh was the terminal's first program | server start script; the server ends uncleanly; shown with `script -qec` | OPEN | unstated | [K630](k/K630.md) |
| K631 | a mount could store zeros over confirmed bytes, with fsync() returning 0, after a server answered that a part of a file does not exist | server, metadata read beside snapshot import, and lost data; both red in units, never seen on a mount | VERIFIED | unstated | [K631](k/K631.md) |
| K632 | a write() waits seconds while the client's write memory is full, with many readers and writers on one mount | client, write() latency; measured over TCP on a shared host; in 1.0.1 too | OPEN | unstated | [K632](k/K632.md) |
| K633 | creating files in one directory drops in one step at about 65,536 entries, where the directory is split, and stays slower | performance, create rate; measured on shared hosts | OPEN | unstated | [K633](k/K633.md) |
| K634 | a path lookup on a server does not use the attribute cache, and an attribute request that misses it reads each of a file's write records twice (time only, not measured) | performance by reading, not measured | OPEN | no | [K634](k/K634.md) |
| K635 | readdir on a member reads every name twice from the store and clears 128 KiB per scan | performance by reading, not measured | CLOSED | no | [K635](k/K635.md) |
| K636 | saving a write reads the same upload permission 7 to 11 times and computes the record's checksum 3 to 4 times on the metadata server (time only, not measured) | performance by reading, not measured | OPEN | no | [K636](k/K636.md) |
| K637 | `unlink()` and rename into another directory make the client rescan every entry of the directory and of each ancestor | performance; the cause by reading, one rate measured | OPEN | no | [K637](k/K637.md) |
| K638 | on a metadata server, a path lookup, a create and a batch of changes read the same rows several times within one request (time only, not measured) | performance by reading, not measured | OPEN | no | [K638](k/K638.md) |
| K639 | the kernel caches no attributes, names or file data of a mount: every stat(), path lookup and read() reaches the mount process | performance by reading, not measured | OPEN | no | [K639](k/K639.md) |
| K640 | a write() to a file open on several mounts drops cached data, fetches the storage list again and saves before it returns, one write per file per mount at a time (time only, not measured) | performance by reading, not measured | OPEN | no | [K640](k/K640.md) |
| K641 | a read() in shared mode makes three metadata requests although its data is cached, and reads mappings again for every group it crosses | performance by reading, not measured | OPEN | no | [K641](k/K641.md) |
| K642 | lookup and stat() of a regular file ask the servers twice, also on the mount that holds the file exclusively; truncate asks for attributes 3 to 5 times | performance by reading, not measured | OPEN | no | [K642](k/K642.md) |
| K643 | the first open() of a file makes four requests after the lookup, and a create asks for its parent again | performance by reading, not measured | OPEN | no | [K643](k/K643.md) |
| K644 | fsync() starts one thread per member on every call and shares no COMMIT between calls; a mapping pull over several groups starts up to 15 threads per call | performance by reading, not measured | OPEN | no | [K644](k/K644.md) |
| K645 | a scan of a server's metadata store holds a lock during its disk reads, so every metadata change and reader behind it waits for the scan's disk (time only, not measured) | performance by reading, not measured | OPEN | no | [K645](k/K645.md) |
| K646 | over RDMA, every message except an upload and a one-segment read reply is copied into a send buffer; a received one is allocated and copied, and moved by 5 bytes where the caller takes it | performance by reading, not measured | OPEN | no | [K646](k/K646.md) |
| K647 | a flush of the metadata store writes and syncs one file for every key range it touched, up to 512 | performance by reading, not measured | OPEN | no | [K647](k/K647.md) |
| K648 | the packer's paged scans sleep 1 ms after every page of 128 or 4,096 keys, whether or not a writer waits | performance by reading, not measured | OPEN | no | [K648](k/K648.md) |
| K649 | every time a server's metadata store publishes new files it rewrites its whole list of files with 3 syncs, and one of the three results is thrown away (time only, not measured) | performance by reading, not measured | OPEN | no | [K649](k/K649.md) |
| K650 | a member starts a thread for every accepted connection and one per peer in every heartbeat round | performance by reading, not measured | OPEN | no | [K650](k/K650.md) |
| K651 | every metadata read on a member waits for a round with a majority of the members, because leader leases based on clocks are not allowed | performance, a design choice on record; read in source, not measured | OPEN | no | [K651](k/K651.md) |
| K652 | a rename(), link() or unlink() that was applied and is sent again returns ENOENT when another process removed the parent directory in between | error for a change that was made; in 1.0.1 by reading; by source, not run | OPEN | no | [K652](k/K652.md) |
| K653 | the leader logs "voter node N answers again" for a member that is not running, when it begins to send that member a metadata image | server log, a wrong line; no call of a program is affected; also in 1.0.1 | OPEN | no | [K653](k/K653.md) |
| K654 | ls -l sends two LOOKUP and one GETATTR per entry, and readdirplus with validity 0 would remove none | performance; counted Dec 29 | OPEN | no | [K654](k/K654.md) |
| K655 | a truncate() that returned EIO can still cut the file later | a failed call takes effect afterwards | OPEN | unstated | [K655](k/K655.md) |
| K656 | a member-marked connection may send any request type: an unlisted type is logged, not refused | hardening; a declaration is not authenticated | OPEN | unstated | [K656](k/K656.md) |
| K657 | a leader with an unreadable block under a file's row answers chmod() and open() with EIO and keeps leading | calls fail while two sound members could serve | OPEN | unstated | [K657](k/K657.md) |
| K658 | with 16 processes of one mount waiting in flock(), the next blocking flock() fails with EAGAIN at once, even on a free lock | error where the call should wait | OPEN | unstated | [K658](k/K658.md) |
| K659 | close() or fsync() can return EIO when the oldest upload of a rewritten part is stored but not reported | error reported, bytes kept | OPEN | unstated | [K659](k/K659.md) |
| K660 | a server applies a write from a client that holds no right to the file: publish with grant 0 is accepted, setattr asks no grant | missing check; needs a damaged server first | OPEN | unstated | [K660](k/K660.md) |
| K661 | a plain raft-resync merges into a damaged store and keeps what it wrongly shows, and nothing says why the store could not be read | operator procedure leaves wrong rows | OPEN | unstated | [K661](k/K661.md) |
| K662 | a refused allocation in the metadata store can still make servers differ or crash one | metadata divergence after a memory refusal | OPEN | unstated | [K662](k/K662.md) |
| K663 | at start a metadata server does not name a read error of its Raft log, takes a failed fstat() for a new log and removes a KV log part whose header reads zeros | loss of metadata, or an unnamed refusal, after a drive error | OPEN | unstated | [K663](k/K663.md) |
| K664 | a server answers reads from a snapshot image it is still importing: zeros or earlier bytes for confirmed data | wrong bytes while a server takes over metadata | OPEN | unstated | [K664](k/K664.md) |
| K665 | 32 sequential readers on one mount are slower than 16 and fetch 1.16 bytes for each byte read | performance, measured | OPEN | unstated | [K665](k/K665.md) |
| K666 | raft-status does not count the REPORT records a server refused | diagnostic missing | OPEN | unstated | [K666](k/K666.md) |
| K667 | one program reading a file in order waits for most reads while twenty other reads on the same open file come between them | performance, a cost the repair brought | OPEN | unstated | [K667](k/K667.md) |
| K668 | a read() answered from the mount's own cache still asks a server for the file's attributes first: about 100 of 103 µs for 4 KiB | performance, measured | VERIFIED | no | [K668](k/K668.md) |
| K669 | creating a file sends the create request to the server twice, first only to ask whether it is already known | performance, measured | OPEN | no | [K669](k/K669.md) |
| K670 | efs-bench ends with the line BENCH_OK after a run that moved no data | benchmark tool; no mount is affected | VERIFY | no | [K670](k/K670.md) |
| K671 | eight readers are slower on eight files of one directory than on one shared file: 0.764 against 1.404 GiB/s (RDMA, 64 KiB reads) | client read path, many files | OPEN | no | [K671](k/K671.md) |
| K672 | open() or stat() of a name that is already waiting when the mount learns it is shut out returns EIO only after its full 30 s | client, time to an error on a fenced mount | OPEN | no | [K672](k/K672.md) |
| K673 | two 2,000-call windows in a directory past 65,536 entries had a server writing about 360 to 400 KB of its find and statistics catalogue per call; three later windows of creates wrote none | metadata database, the .efs query catalogue; drive bytes | OPEN | no | [K673](k/K673.md) |
| K674 | in efs_export_unlink_name_ex() an `if (ptab != dtab)` has lost its body, so removing a name whose rows share one table runs on into the flat-table path | client metadata table, dead or misleading control flow | VERIFIED | no | [K674](k/K674.md) |
| K675 | read() on a file the mount has to itself rests on a proof up to 1 s old: a mount shut out while it runs can return older bytes that long, and the mount asks again every second | client and metadata, a better design wanted | OPEN | no | [K675](k/K675.md) |
| K676 | fallocate() and posix_fallocate() can grow a file one byte past the size at which ftruncate() gives EFBIG | client; error code of a call at the size limit | VERIFIED | no | [K676](k/K676.md) |
| K677 | a member that fails to read a fragment from its own drive logs nothing and counts it as a plain miss | server; a failed drive read is reported as a missing fragment | VERIFIED | no | [K677](k/K677.md) |
| K678 | many programs that create files through one mount wait for one of the mount's 16 places for operations in progress | performance; creates from one mount into many directories | OPEN | no | [K678](k/K678.md) |
| K679 | mkdir() in a directory another process has just removed answers ENOENT, but the server first writes entries to its log, built from a row it never read | server; useless log entries with undefined content; by source and one unit | OPEN | no | [K679](k/K679.md) |
| K680 | read() calls that wait for silent servers hold the mount's fetch workers and request threads: other calls on that mount wait too | client, read path; waiting time of unrelated calls | OPEN | no | [K680](k/K680.md) |
| K681 | rename() of a directory over an empty directory can remove a file another process has just created there: create() returned a descriptor, the file is gone | server, namespace; loss of a file whose creation was answered with success; narrow window | OPEN | no | [K681](k/K681.md) |
| K682 | link() of a symbolic link while its only name is being removed: both calls return 0, and the new name answers EIO | server, namespace; loss of a symbolic link and a name that points at nothing; narrow window | OPEN | no | [K682](k/K682.md) |
| K683 | fsync() takes 60 s when a server takes no connection any more and stops while it holds the call's COMMIT | client, fsync(); waiting time beside one failed server | VERIFIED | no | [K683](k/K683.md) |
| K684 | read() returns EIO after 16 s when a metadata server takes longer than that to answer the request for the file's size | client, false error on read(); no wrong byte | OPEN | no | [K684](k/K684.md) |
| K685 | the rate of stat() falls into two groups between runs of one build: about 33,000 or 23,000 calls a second with 16 programs | speed of stat(); spread between equal runs | OPEN | no | [K685](k/K685.md) |
| K686 | after a last close() that failed with EIO, appended bytes stay unstored: other mounts see the grown size without them until the writing mount can store them | client last close(), append reservation | OPEN | no | [K686](k/K686.md) |
| K687 | chown() of a set-user-ID or set-group-ID file by a process that holds CAP_CHOWN but neither owns the file nor holds CAP_FOWNER returns EPERM; Linux returns 0 | client, chown() permission | OPEN | no | [K687](k/K687.md) |
| K688 | a metadata leader sends log entries a second time when a late reply confirms only part of the batch it is waiting for | metadata, Raft replication, speed | OPEN | no | [K688](k/K688.md) |
| K689 | where the time of the test runs goes cannot be reviewed: mounted tests record no phases, and no table of a run's parts is kept | tests and tools; run time | OPEN | no | [K689](k/K689.md) |
| K690 | test_k208_shrink_beside_fsync can report "tested nothing" by chance, so a release run can turn red with no defect | test; engagement guard depends on timing | OPEN | no | [K690](k/K690.md) |
| K691 | test_d173_start_order fails: a killed joiner leaves no durability record where the cell expects one | start of a server after an interrupted join; cause unknown, test or product | VERIFIED | yes | [K691](k/K691.md) |
| K692 | the take-over of a 1.0.1 store's durability record cannot be reached any more and is still in the source | dead code | OPEN | no | [K692](k/K692.md) |
| K693 | stat() and rename() return ENOMEM on a mount that has written many files, with memory free: an 8 MiB client metadata budget is full | client, error numbers, resource limit that fills with files written on the mount | OPEN | no | [K693](k/K693.md) |
| K694 | after a failed append to the Raft log a proposing thread can wait for good instead of getting EIO | metadata server, Raft log, missing wake-up after a write error | VERIFY | no | [K694](k/K694.md) |
| K695 | efs-bench's network mode over RDMA sets up no connection to a formed cluster | benchmark tool; no mount is affected | OPEN | no | [K695](k/K695.md) |
| K696 | a member whose drive fails to read a fragment answers the client "not found", as if the fragment were not stored | server and client; the answer to a failed drive read | OPEN | no | [K696](k/K696.md) |
| K697 | a member whose fragment-location table is full takes the table's write lock on every read of a fragment that is not in it | performance, server read path; lock | OPEN | no | [K697](k/K697.md) |
| K698 | the mount grows two lists by one element at a time while it prepares a REPORT, one of them under the lock all writers take | performance, client write-back; allocation under a lock | OPEN | no | [K698](k/K698.md) |
| K699 | a server makes room for a message of up to 3 GiB from a connection that has not yet said who it is | server, TCP receive path; limit before the declaration | OPEN | no | [K699](k/K699.md) |
| K700 | an error or a stop while a server saves its list of nodes leaves that file short, and an error is not reported | server; saving a state file | OPEN | no | [K700](k/K700.md) |
| K701 | any user on a server host can read the server's state, log and snapshot files, and temporary files are opened through a link if one is there | server and metadata store; file modes and temporary names | OPEN | no | [K701](k/K701.md) |
| K702 | the release build does not use the compiler's and linker's protections against memory errors | build; compiler and linker flags | OPEN | no | [K702](k/K702.md) |
| K703 | three test programs put a file path into a shell command, so a path with a quote character runs as a command | test tools only; not efsd, efs-mgmt or the mount | OPEN | no | [K703](k/K703.md) |

Current counts: 80 FIXED / 285 VERIFIED / 19 VERIFY / 27 CLOSED / 9 DECIDED / 283 OPEN (703 rows).
<!-- K-REGISTER:END -->


**BB branch scope:** K57/K58 rows and their linked summaries are copied
unchanged from devel `126ba81d4` for numbering continuity. Their upstream
server fixes are not included or revalidated in this pre-wave-37 BB candidate.

## Archived checklist history

Moved to [archive](archive/alpha-1.0-checklist-history.md#recheck-candidate-register-reconciliation-october-28)

## F. Release evidence and alpha 1.0 exit

- [ ] **F1** Unit/integration, enabled-feature and applicable memory/concurrency
  checks have explicit PASS/FAIL/NOTRUN results. Docs and code tests both report;
  an unavailable diagnostic is disclosed, never silently counted as passed.
  **Task I reviewed Oct 28 UTC ([evidence](2026-10/task-i-20261026.md)):**
  `47ca08eaf` xorinox gate 518 / 0 FAIL / 13 NOTRUN, hour FAIL stored
  data +~56.8%; RSS PASS, 2080 exact and zero packer errors. Historical
  xorinox measurements were shared-client, not proven quiet. Node9900
  `47ca08eaf` RDMA FAIL RSS; TCP FAIL load RSS +14.05%, 2080 exact,
  pack errors 0/0, drain 81.3 s. Reclaim-fairness `6550b678d` and
  allocator lifetime `d7e265746` have native unit evidence, new full gates/
  hours owed (`d7e265746` hardware gate FAIL: four LSan runtime
  failures, independently reproduced; corrected `00ccd12f3` gate 524 total /
  0 FAIL / 18 NOTRUN, native RDMA 9/9 PASS; hour FAIL foreground RSS
  +13.04% and drain, 2080 exact, pack errors 0/0; TCP hour PASS with
  all RSS <=1.63%, drain 92.9 s, 2080 exact; overall pair FAIL).
  AMD native default RoCE PASS 9/9; full gate FAIL 3/520, hour NOTRUN;
  fixed-harness/cleanup continuation `d7e265746` timed out waiting for W123;
  no store touched. Fresh `14010248c` preservation/cleanup succeeded: six
  synthetic lines exact, peer/three daemons stopped cleanly; native RDMA 9/9
  PASS, gate FAIL 1/526 on observer compilation, corrected unit PASS; fresh
  small-page candidate `a083dcbf3` live protocol now PASS (scoped): node9900
  RDMA/TCP and AMD TCP hours, each 2080 exact/pack errors 0/0, independent
  RSS within bounds; drains 77.8/147.0/78.9 s. Hardware is shared-client;
  AMD interval quiet. Gates 527/0 FAIL with 18/14 NOTRUN; native RDMA 9/9
  each. Task I protocol complete, F1 remains unchecked for missing release
  coverage. Original failures, narrow TCP drain margin and unproven prior
  intermittent cause remain recorded.
  **Memory and concurrency gates run on the candidate Oct 25 (xorinox, branch
  `claude/devel-f1-gates-46ff64` on `merge-wave7`;
  [evidence](2026-10/f1-memory-concurrency-gates-20261025.md)):** `make leak-check`
  PASS 41/41 (25 + 16 new unit binaries and harnesses), `make asan-check`
  (new: ASan + UBSan + LeakSanitizer over the sanitizer-switch harnesses, the
  new parsers and decoders, and the daemons) PASS 47/47, `make tsan-check` (new:
  ThreadSanitizer over KV, Raft store, client data commit, member view, the
  K36 recovery thread, K37 rebuild, E2 revoke, W155 receipts and the D4 load)
  PASS 18/18 on the last code commit, `make test-all` PASS (exit 0, 861 commands, host NOTRUN lines only). 15 findings fixed: UB in the recovery
  thread, a cookie leak at daemon exit, a misaligned read in `test_wire`, and
  twelve data races (shutdown flags stored plainly and polled atomically, a
  HELLO reading the member store while the member thread rewrote it, the
  startup banner racing the rejoin thread, counters and lazy env flags written
  under different locks or none; 21 W143 lazy flags made atomic), each with
  the gate entry that found it as regression test. 20-minute D4 RSS: bounded
  (client peak 247 MiB of 1 GiB, servers 134 MiB of 2 GiB), not flat while the
  namespace grows; LSan at daemon exits finds no leak. NOTRUN: RDMA memcheck
  (no device on xorinox). **Oct 25 follow-ups, branch
  `claude/devel-f1-followups-ae2deb` ([evidence](2026-10/f1-followups-20261025.md)):**
  `test_k36_recovery.py` under TSan PASS 10 of 10 (was 7 of 10). The causes
  were the crash hooks' `_exit` (libtsan finalised for a second, so a
  "crashed" daemon took a rebuild PUT; hooks now `exit_group`), a race in the
  `EFS_FAULT_PUT_BUSY_FILE` hook and a case-11 test defect. The RSS plateau
  is measured on a fixed working set (`tests/test_d4_plateau.py`: rewrites
  only, no net creation). **Plateau FAIL, bounded not flat:** the clients
  plateau. efsd's live heap is flat, but glibc arenas held freed memory.
  efsd now caps arenas at 8, fixes the mmap threshold at 256 KiB and trims
  every 15 s, which cuts its 60-minute peak by about a third (101.8 MiB).
  It still grows 8–13 % over minutes 40–60 with throughput, tracking the
  connection-thread high-water mark (open). The packer put errors were
  `NOT_PRIMARY` from a follower's authority read and are covered by the
  flake-sweep fix (`fc79fe086`) on the 20-minute load (3 before, 0 after),
  but not at the highest rewrite rate (5 in 60 minutes; the refusal outlasts
  its 200 ms retry; open). The fixed working set also found rewrite EIOs: a
  W77 publication unit skipped its ABORT when its forwarded PREPARE batch
  was refused. Fixed, with a regression test that fails 5 of 5 without the
  fix. Gates: `make test-all` 480 commands, 0 FAIL, 14 NOTRUN host limits (`04408a3e4`); `make tsan-check` PASS 18/18 and `make asan-check` PASS 47/47 (`758dd144c`, the same code). Also open, each seen
  once: a late finisher abort (one EIO in 33 748 rewrites on a doubly loaded
  host) and one foreground EBUSY after five failed SETATTR receives.
- [ ] **F2** Triage each failure on the selected candidate and repeat affected
  acceptance after fixes. Retain failed evidence and explain harness corrections.
  No unresolved enabled-path corruption, lost acknowledged state, indefinite
  progress failure or unexplained mounted-I/O failure may be called PASS.
- [ ] **F3** Complete the topology ledger below, link exact reproduction commands
  or committed drivers and evidence summaries. Raw captures stay outside Git.
  **Oct 25 Task A rehearsal complete with findings:** [three- and five-member AMD loopback](2026-10/task-a-20261025.md)
  both full runs completed (21 PASS / 1 harness FAIL / 1 NOTRUN); the GC
  sequencing correction passes affected coverage, with a separate product
  revoke failure retained. Code gate: 479 commands, 11 FAIL (base's subset),
  6 NOTRUN. This remains one-host regression evidence; the physical-topology
  ledger and product findings stay open.
  **Oct 28 Task P second rehearsal:** [intel2 three-/five-member matrices](2026-10/stage2-rehearsal-2-20261027.md)
  completed at `b8f232f40`: 23 PASS / 1 driver FAIL / 1 NOTRUN and
  24 PASS / 0 FAIL / 1 NOTRUN. Both rehearsal soaks PASS. The three-member
  D5 port collision is fixed at `dac2361ba`; targeted identity/D5/end-identity
  PASS (3/0/0), including 218/218 expiry-enabled POSIX cases. Historical
  full-run FAIL remains; the corrected final driver has not had another full
  matrix run. Earlier code gate 516 / 0 FAIL / 14 NOTRUN (858 s); final
  `dbebab983` code gate 516 / 0 FAIL / 14 NOTRUN (739 s). Three driver
  fixes have negative controls, including plan mode with no lifecycle
  effects; raw manifests verified and owned scratch pruned. Both F3
  rehearsal columns and timing findings are on the page. This does not fill distinct-host cells or
  endurance RSS/power-loss qualification; F3 stays unchecked.
- [ ] **F4** Publish alpha limitations: fixed metadata-group count and
  default placement of two three-voter groups (both on 1–3 for N = 3; on
  1–3 and 2–4 for N ≥ 4, D38 as amended), actual packing placement, supported
  node range, Linux FUSE client only, deferred unplanned repair, degraded
  state shown only to the operator (`efs-mgmt status` has shown it since
  W154; the mount does not, finding F10), and lack of 2+2/two-loss
  protection on 4+ nodes.
  **DRAFT Oct 24 ([release notes](../release-notes/alpha-1.0.md)):**
  limitations L1–L28 with trigger, what the user sees and reference, and
  the open K rows that must close or be added before release.
  **Revised Oct 25 ([audit](2026-10/docs-audit-20261025.md)):** checked against
  D40–D42 and the K rows at `ec3e09306`: L6, L7, L8 and L28 now describe
  verified recovery and segment rebuild (K36, K37) instead of "deferred";
  the open-items paragraph lists K34–K37 as fixed on loopback with live
  runs NOTRUN; L22 and L24 are marked as open user decisions (F12, W122).
  Release-notes entries decided so far (D40, Oct 23), one each:
  - **K10/W121 fork/read race:** a fork while another thread has a
    FUSE direct-I/O read in flight can leave stale bytes in the caller's
    buffer on affected kernels. Fsync is not the trigger; no client
    workaround in alpha ([diagnosis](2026-10/orcd-w121-fork-read-20261016.md)).
  - **Erasure profile:** 2+1 only, on 3, 4 and more than 4 nodes.
  - **Membership:** online addition required; online removal deferred (A13).
  - **Clients:** Linux FUSE client only (no NFS re-export, no macOS; W152).
  - **Repair:** automatic repair is deferred except W154 rebuild-on-return of
    stripes acknowledged with two fragments.
  - **Power loss:** no power-loss (sudden host power-off) qualification.
- [ ] **F5** Review the integrated candidate and approve alpha 1.0 only when all
  mandatory in-scope gates pass. Identify any excluded platform/feature explicitly;
  a required gate left NOTRUN blocks that support claim. Then perform the
  separately authorized tag/main merge/push workflow.

**Task Y register snapshot, devel `9e4d66a8c` (Oct 28): 52 rows;
FIXED 11, VERIFIED 0, VERIFY 35, DECIDED 2, CLOSED 2, OPEN 2.**
The three Stage 1 cells below share these counts, not three independent
qualification results. OPEN: **K48** (Task S/coordinator historical
attribution), **K52** (Task X readback classification). VERIFY:
**K1, K2, K4, K5, K6, K8, K11–K22, K29, K32–K44, K49–K51**
(35 rows; each names its owed gate/owner in K and in the
[remaining-work table](2026-10/k-register-reconciled-20261028.md#remaining-verify-work)).
K9/K27 are CLOSED with their different reasons; K10/K23 are DECIDED with
D40/D42 scope limits. No K row is promoted to VERIFIED without a
frozen-candidate gate. Functional decisions and the flag audit remain
Task Z work; A4 topology, S4/W122, F12 and power-loss scope are not decided
by this count reconciliation (they are decided in D45 and D46).

| Evidence | 3 physical nodes | 4 physical nodes | >4 physical nodes (record N) |
| --- | --- | --- | --- |
| Known-defect register K (Stage 1; once per candidate) | OPEN — rows through K88 after wave 51: 46 FIXED / 0 VERIFIED / 35 VERIFY / 3 DECIDED / 3 CLOSED / 1 OPEN (K38, reopened by Task CV Nov 4); K88 (a single writer loses a chunk to its own async REPORT, `report-stuck`; the `rc=-4` and `stage=3 rc=-13` seen in `test_bench_published` are not the cause) found by Task CJ, FIXED by Task CK, blocks alpha: no: the slot-less `efs-bench` write path kept `base=0` after a background REPORT committed the chunk's first image, the committed image is now the CAS base and `efs-bench` fails on a recorded writeback error; loaded reproducer 12 of 3360 runs before, 0 of 2960 after (2880 at 24 copies and 80 at 8, against the 3000 at 24 copies the row asked), intel1 gate 0 FAIL, no deterministic interleaving check yet (Task CM); acceptance: `test_bench_published` in F1 on the candidate; K87 (failed root `syncfs` retried in a tight loop by the PUT syncer) FIXED by Task CI, blocks alpha: no; K79's TSan stop-bound miss from wave 49's lane F2 (`stop_blocked_stderr`) FIXED by Task CH, `shutdown_leave` exits with `exit_group`, K79 stays FIXED; wave 49 acceptance on devel 8e53122cd: K82-K84 lane F2 PASS (Task CA, xorinox), K16, K19, K42 lane F4 PASS and the K11 put-barrier case repaired and PASS (Tasks CB and CG, intel1), K2 lane F5 26 of 26 PASS (Task CC, amd); K86 (valid session refused `UNREGISTERED` on a concurrent first mkdir under load; rc=-28 was not ENOSPC) found by Task CE, FIXED by Task CF, blocks alpha: no (acceptance: loaded reproducer and `test_bench_published` in F1); K82-K84 (TSan races in `k36_recovery`, TSan race on `rpc_prof_enabled`, UBSan null member access in `lsm_slot_in`, from Task BR's batch F rehearsal) FIXED by Tasks BV, BX and BW in wave 48, blocks alpha: no (acceptance: batch F lane F2 on the candidate); K85 (`UNRECOVERABLE` report window) FIXED by Task BM in wave 48, its one-line fix already on devel from wave 47, blocks alpha: no; K79 (daemon exit with blocked stderr) FIXED by Task BP in wave 47, blocks alpha: no; K48 moved to VERIFY by Task BG (blocks alpha: yes until the storm gate on the frozen candidate and the K74 live listing); K61 FIXED by Task BH; K81 (REPORT reply held behind the blocked stderr sink) FIXED by Task BL in wave 46; K54 and K55 are FIXED (K54's orcd-mini real-host stage PASSed 24/24 on devel in the [Task BQ rehearsal](2026-10/orcd-mini-k54-batch-o-20261031.md)); per-row owed acceptance in the [Stage 1 acceptance matrix](archive/stage1-acceptance-matrix-20261030.md) | Same register/counts; distinct-host gates owed | Same register/counts; acceptance remains OPEN ([Task Y](2026-10/k-register-reconciled-20261028.md)) |
| Functional scope S decided (once per candidate) | PARTLY DECIDED — D45 + D46 (user, Oct 28); W122, the K54 fix and the 33-tunable audit are required work; S1 command dispositions and `--writers` remain open | (same) | (same) |
| Candidate and profile | NOTRUN — reviewed devel `9e4d66a8c`, not a frozen release candidate; K counts above (0 VERIFIED), A1/A2/A5 profile owed | NOTRUN — same counts; A4 decision and frozen profile owed | NOTRUN — K28 cap/layout is implemented (16-node cap); same counts, concrete N/failure domains/profile unqualified; prior “UNSUPPORTED until K28” was historical |
| Flag audit and A/B removal (A6–A10, A12; once per candidate) | PASS scoped static/startup audit at `9e4d66a8c`, driver `1164b55a4` ([Task Z](2026-10/stage1-decision-sheet-20261028.md)); A8/A9/A10 and frozen-candidate obligations remain; K register counts above are not an audit verdict (11 FIXED / 0 VERIFIED / 35 VERIFY / 3 DECIDED / 2 CLOSED / 3 OPEN) | Same audit/decision owner; named K live gates remain | Same audit/decision owner; no new A/B selector or user decision approved by Task Y |
| Reduced-matrix qualification (A11) | NOTRUN | NOTRUN | NOTRUN |
| Placement/capacity and decode | NOTRUN | NOTRUN | NOTRUN |
| POSIX and concurrent I/O | NOTRUN | NOTRUN | NOTRUN |
| Packing/shared-fragment GC | NOTRUN | NOTRUN | NOTRUN |
| Enabled `.efs` under load | NOTRUN | NOTRUN | NOTRUN |
| Full payloads + orderly restart | NOTRUN | NOTRUN | NOTRUN |
| Scale/progress evidence (E4, D4) | NOTRUN | NOTRUN | NOTRUN |
| Performance baseline and targets (P1–P2, Stage 3) | NOTRUN | NOTRUN | NOTRUN |
| Alpha topology acceptance | OPEN — topology decided (D45, Oct 28): the orcd-test cluster in 3/4/5/13-storage-host shapes, clients on the remaining fcstor hosts; campaign order fixed, starts after K48 and K52 | OPEN | OPEN |

These are candidate-specific release cells, not an assertion that no earlier
tests passed. For example, [the October 22 orcd-mini report](2026-10/orcd-mini-deploy-08cc16af4-20261022.md)
contains useful RDMA/direct-I/O POSIX, D25 and reclaim results, but its three
daemons share node9901; it also records harness revisions, a docs failure and
unavailable diagnostics. It does not fill this multi-host 3/4/>4 matrix wholesale.

## After alpha 1.0

The [D38 ladder](decisions.md): alpha 2.0 adds 2+2 metadata protection on at
most four nodes (the D36 four-node protocol, W66/W74); alpha 3.0 adds
configurable 2+1 metadata placement on N − M nodes; alpha 4.0 the same at 2+2.
More metadata groups and distributed ownership (W66/W98/W81), 2+2 data
stripes, broader background-work efficiency and integrated scale acceptance
follow the same path. D36 remains the final protection contract; alpha 1.0 is
explicitly the 2+1 milestone: default three-voter metadata groups both on
1–3 for N = 3, on 1–3 and 2–4 for N ≥ 4, and data placement across all nodes.
