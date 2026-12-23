# Compatibility: 1.0 cluster and devel (2026-12-23)

Status: source review done; cell NOT RUN. Branch `claude/compat-101` from devel (a3cb44c19). Nothing pushed, nothing merged.

## Source review: stored rows, member file names, raft commands, messages without a new number

Diff `d6c2a095ec2a` (v1.0.0-alpha) to `5d9f52c40` (devel src as the tech lead named it), `src` and `include`: 57 files.
Devel has moved on since: `5d9f52c40..devel` changes `src/client/efs_fuse/delegation.c` and `src/client/inode_rpc.c` (client only).

`include/efs/protocol.h` is unchanged; `EFS_PROTOCOL_VERSION` is 26 in both trees (`protocol.h:493`). No wire struct changed.

| # | Change | Place (5d9f52c40) | Stored or on the wire? | Old (1.0) reader of new data | New reader of old data | Number bumped? |
|---|---|---|---|---|---|---|
| 1 | KV group image: 24-byte header `EFSKVX02` + row count + FNV-1a header checksum, replacing the 4-byte count. Used by raft InstallSnapshot blobs and by group export/import files. | `src/kv/kv_lsm_internal.h:681-714` (KV_IMG_*), `src/kv/kv_snap.c:100-116` (img_hdr_get), `:209` export, `:337-352` import; `src/kv/kv_lsm.c` view export | wire (snapshot) and file | Not tested. 1.0 reads the first 4 bytes as a count; `n > (len-4)/9` refuses most images, but not proven. | Refused with a line: "header is not EFSKVX02 (old or foreign format)", `EFS_ERR_PROTO`. Fail-closed by source. | no |
| 2 | Relayed HELLO on each band change of local `used` (5%-step bands from 50% to 80% of quota): a message type 1.0 already has, sent at new times and relayed with `server_gossip_membership`. | `src/server/cluster.c:688-694`, `:668-672` (band), `src/server/pack_band.h` (new) | wire (existing type) | Not tested: a 1.0 receiver of a relayed HELLO from a peer is unverified. | n/a | no |
| 3 | Fragment placement: `path_spread_hash` now mixes the inode through `efs_ino_lock_slot` (K462). Changes the home root of new fragments; reads still walk every root with `access()` (`server_find_fragment_root`). | `src/server/server_internal.h:294-305`, `src/server/store.c:3121`, `src/server/writer.c:181` | on members (path of new fragments) | A 1.0 server reads fragments placed by devel by the same walk; a 1.0 first-write proof (`EFS_PATH_HINT_SKIP`) could leave a copy on another root. Not tested. | Same for devel reading 1.0 placement. | no |
| 4 | REBUILD_PUT_REPLY now decoded through `efs_put_reply_decode` (fixed length check replaced). | `src/server/raft_host.c:14304-14308` | wire (same type number) | Not tested. | Not tested. | no |
| 5 | Raft inbox duplicate check now compares the frame (length, first 28 bytes, then fields at +44, +60, +68) differently. | `src/server/raft_host.c:16700-16710` | wire (raft frame read on receipt) | Not tested. | Not tested. | no |
| 6 | Import image path opened by `/proc/self/fd/N`, not by name (K468). | `src/server/raft_host.c` (h->g[gi].import_path) | local only | n/a | n/a | no |
| 7 | Segment open: errno mapping (EMFILE busy, ENFILE nomem, else IO); only ENOENT is absence (K353). | `src/kv/kv_seg.c` ~428-440 | local, runtime | n/a | n/a | no |
| 8 | Root probe: a root whose access() fails with anything but ENOENT is left out of this PUT's placement (K457). | `src/server/store.c:447-505` | local | n/a | n/a | no |
| 9 | `fragment_layout.{h,c}` (new): fragment name encode/decode with 8-byte checksum, split. Not called anywhere in devel src yet. | `include/efs/fragment_layout.h`, `src/common/fragment_layout.c` | none yet | n/a | n/a | no |
| 10 | Client wb error state (errseq-like sample): client only. | `include/efs/wb_recovery.h`, `src/client/write.c` | none | n/a | n/a | no |
| 11 | Settings count `FAULT_HOOKS` 152 to 151. | `include/efs/settings.h:12` | none | n/a | n/a | no |

Not changed, checked: fragment file name format (`path_append_frag`, store.c), segment file names, the LSM segment and MANIFEST format (`kv_seg.c` only changed the open path), protocol and CLIENT_HELLO version.

Verdict from source, before any run: no change silently misreads a 1.0 row; #1 is a refusal by design in devel and a probable refusal in 1.0. #2, #3 and #4 are the places a run can show a difference: a relayed HELLO a 1.0 member did not expect, placement of new fragments across roots, and the rebuild reply length.

## Run

NOT RUN. Blocked before any host was taken: the `orcd` helper is not present in this session (no copy under the cluster checkout or the scratchpads), and the coordinator rules allow ORCD only through it. Tracker reached at 127.0.0.1:8765; the ORCD socket is up. No checkout, no store, no mount, no screen was started.

Planned cell (unchanged from the brief): 1.0 tree `d6c2a095ec2a`, devel src `5d9f52c40`, each built by one script with the commit printed on every line; three-member private cluster on one host, freshly formatted, stores in `/data1/NN/compat101`; the workload of the brief; then (a) to (d).

## Open

- The run (a) to (d), once the orcd helper is available and the tracker grants a host with ACTIVITY `cluster`.
- Items 2, 3 and 4 above need a cell that exercises them.
