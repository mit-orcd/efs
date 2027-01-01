# O1 · Where stat and rename can return ENOMEM

| Call | File and line | Condition in the source | Kind | Grows with files present? |
| --- | --- | --- | --- | --- |
| stat and rename path lookup | delegation.c:136–159, 2000–2002 | No matching inode and generation and calloc for the file delegation returns NULL. | memory request not met | Unclear, live or retained objects count. Unreferenced, unretained objects are released at 162–178. |
| stat and rename path lookup | delegation.c:2011–2013 | efs_metadata_begin cannot allocate its barrier_cleanup. See the two allocator outcomes below. | a fixed limit of the mount reached or memory request not met | Yes, indirectly through the shared metadata charge. |
| stat and rename path lookup | delegation.c:1856–1858 | park_attr cannot allocate pending_attr while a metadata read must wait. Same two allocator outcomes. | a fixed limit of the mount reached or memory request not met | Yes, indirectly through that same charge. |
| stat and rename path lookup | delegation.c:1958–1961, 1984–1988 | Admission on a shard not yet established returns −2 through the session channel. | answer code from a member | Unclear, the transport preserves a signed return but does not identify its cause |
| stat and rename path lookup | delegation.c:1351–1355 | metadata_step gets −2 on a delegation view and it is not an election wait. | answer code from a member | Unclear, the transport preserves a signed return but does not identify its cause |
| stat and rename path lookup | delegation.c:1376–1385 | During a pause the owner requests attributes and the reply is −2. | answer code from a member | No, requires an active quota recall. |
| stat and rename path lookup | delegation.c:1389–1390 | The view carries a saved error of −2 and a barrier is present on this read. | answer code from a member | Unclear, depends on an earlier failed flush. |
| stat and rename path lookup | delegation.c:1401–1404 | Recovery of a fenced owner or barrier returns −2. | answer code from a member | No, depends on fencing. |
| stat and rename path lookup | delegation.c:1410–1417 | BARRIER_BEGIN returns −2 rather than a wait or stale result. | answer code from a member | Unclear, the transport preserves a signed return but does not identify its cause |
| stat and rename path lookup | delegation.c:2106–2108 | The closing view of a shared observation returns −2 and the preceding step succeeded. | answer code from a member | Unclear, the transport preserves a signed return but does not identify its cause |
| Both · shared allocator | ../bufpool.c:723–740 | Size less usable thread credit exceeds 8,388,608 bytes, or live + reserved exceeds 8,388,608 − (size − credit). No heap call is made. | a fixed limit of the mount reached | Yes, collision records and write reservations compete with barriers. |
| Both · shared allocator | ../bufpool.c:731–739 | The budget test passed but calloc(1, size) returned NULL. | memory request not met | Unclear, system allocation pressure is not a file counter. |
| Both · translation | support.c:1205–1223, 1278–1283 | fuse_stat_errno maps only EFS_ERR_NOMEM (−2) to −ENOMEM. The create diagnostic wrapper preserves it. | other | No, pure conversion. |
| Both · translation | namespace.c:519–550 | efs_rc_to_errno maps exactly −2 to −ENOMEM at 525. Used at release.c:163 for rename and in virtual paths. | other | No, pure conversion. |
| Both · inode replies | ../inode_rpc.c:258–288 | No INODE_LOOKUP, INODE_GETATTR or INODE_RENAME_AT status decodes to −2. The byte 12 means NODATA. | answer code from a member | No, fixed status mapping. |
| stat · virtual only | support.c:535, 567 | vq_intern finds a matching entry with nreserve equal to UINT32_MAX (4,294,967,295). | a fixed limit of the mount reached | No, concurrent reservations on one virtual node. |
| stat · virtual only | support.c:578–579 | No free or reclaimable entry in EFS_VQ_N = 64. A zero ID becomes −ENOMEM at lookup.c:336 or find_res.c:187. | a fixed limit of the mount reached | No, virtual nodes held by lookups, opens or reservations. |
| stat · virtual only | find_res.c:120–125 | Adding one page still exceeds 64 MiB and no eligible cached page remains. EFS_FIND_RES_N is 16. A valid single page is capped at 16 MiB. | a fixed limit of the mount reached | No, defensive guard on rendered pages. |
| stat · virtual only | ../inode_rpc.c:5451–5452 | Allocation of text_len + 1 for a query or stats snapshot fails. | memory request not met | Unclear, query output is bounded. |
| stat · virtual only | ../inode_rpc.c:5446, 5460 | Snapshot status is −2, passed through find_res.c:93–96 or support.c:187–188. See server/raft_host.c:17119–17126, 17203. | answer code from a member | Unclear, query work depends on the request. |

**For ordinary names I count ten error exits available to stat and to the lookup phase of rename, three local failures and seven conditional returns of member data, with zero additional ENOMEM origins in the rename callback itself. Two local exits use the same 8 MiB metadata budget as write-cache collision records and reservations, so accumulated cache state can matter even though no branch compares the number of files.**

## Counting and source path

Paths in the table start at `src/client/efs_fuse/` except where noted. The first ten rows count distinct source exits once. The following rows document shared implementation, translations and five virtual-only conditions outside this workload. A raw return path means the client would propagate −2 if supplied. It does not establish that a member sent it. The source alone cannot identify which condition N3 hit.

- `ll_run.c:47–68, 96–117` sends the errors from `lookup.c:376–405` and `getattr.c:124–152`. On a regular file without a proof, `lookup_regular_barrier` at `lookup.c:264–313` can enter the same metadata path as GETATTR. A positive proof or usable local ownership can bypass allocation. The parked path resumes or replies via `delegation.c:1486–1541`. Interruptions can supersede errors. The conversion at `support.c:1216` returns a negative errno, and libfuse receives its positive value.
- `ll_run.c:286–301` calls `release.c:127–166`. Parent refreshes at 139 and 151 use `src/client/ops.c:1686–1696`. The source lookup at 145, optional sticky check at `support.c:1074–1085` and destination observation at `ops.c:2305–2321, 2351–2357` use inode RPCs. `inode_rpc.c:1994–2006, 2022–2084, 2464–2485, 4045–4064` shows how replies are read. Exhausting the operation slot returns BUSY. `ops.c:2374–2385` returns a failed RPC result before the local updates. A failed preliminary LOOKUP can prevent RENAME reaching EFS altogether.
- `include/efs/common.h:118–119` defines the internal codes. `src/server/handler.c:1474, 1521, 1608` dispatches the three inode operations. `src/server/raft_host.c:22840, 22873–22882, 21895, 32017` routes final results through `set_inode_rc` at 9751–9757. `rc_to_inode_status` at 9699–9741 maps an internal −2 to generic ERROR (3), decoded as EFS_ERR_IO, then EIO. Thus **no member answer code on these three inode RPCs** maps to ENOMEM. Even the transaction-buffer failures at 24716 and 24729 and directory-only allocation failures at 31660 and 31847 do not send an ENOMEM status. `include/efs/protocol.h:1359–1376` defines the wire values.
- The separate session and delegation protocols carry signed return values. See `inode_rpc.c:2231–2254, 2985, 3105–3107, 3223–3270, 5544, 5685, 5730–5740, 5770–5772, 5800–5811`. The member exports a delegation result at `raft_host.c:20035–20081`. A distinct path stores a reported flush failure at `src/meta/delegation.c:610–625`, encodes it at `raft_host.c:20069–20071` and decodes it at `inode_rpc.c:5740`. A failed cancel alone is retained for cleanup at `delegation.c:2112–2119`.
- `src/client/write.c:8852–8877, 11615` charges collision nodes. Reuse keeps their charge. `src/client/efs_fuse/write.c:73, 108, 145` and `src/client/client_internal.h:25` reserve 1,024 bytes per budgeted chunk. Live and reserved bytes share the allocator test under the mutex. Charge can also be released, so this is neither a permanent file ceiling nor a process RSS ceiling.

## Method and commands

I read the pinned source locally. No host holds were needed. I followed the return values in both directions and excluded readdir storage (`getattr.c:241–399`), open handles (`support.c:414–469`), create-only staging (`ops.c:1963`), read-only epoch checks (`ops.c:489`), and the unlink-only mapper (`namespace.c:34–35`). Virtual query terms are separate from ordinary names. The table includes their guards to distinguish them from the load being measured.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto"
git -C /Users/mike/git/efs archive 7a1711b8fcea src include | tar -x -C orig
git -C /Users/mike/git/efs grep -n efs_rc_to_errno 7a1711b8fcea -- src/ >o1/conversions.txt
git -C /Users/mike/git/efs grep -nE 'EFS_ERR_NOMEM|\bENOMEM\b|EFS_INODE_RPC_NODATA' 7a1711b8fcea -- src/client/ src/server/raft_host.c src/meta/ include/efs/ >o1/search.txt
python3 -B report1.py --publish
```
