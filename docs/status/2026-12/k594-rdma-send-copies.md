# K594: what is copied on the sending side over RDMA, and the smallest way to stop

Dec 28, 2026, by source at `c3f36b83fa` (`claude/102-trial-with-new`). Nothing built, run or measured. **No speed gain is claimed**; that comes from the K594 series.

## Callers that send a payload over RDMA

All message sends go `efs_conn_send_msg_parts` (`protocol.c:415`) → `efs_rdma_send_frame` (`rdma.c:1616`), which copies header, `part1` and `part2` into a registered send slot (`rdma.c:1644`). `efs_rdma_send_buf` returns NULL (`rdma.c:1658`), so `handler.c:645` never gets a slot.

| Sender | Payload lives in | Registered | Freed or changed by |
|---|---|---|---|
| Client PUT, `write.c:5575`, fragments 0, 1 | a private snapshot of the chunk (`write.c:9808`/`9823`, `13255`), a bufpool slab element | region recorded (`bufpool.c:650`); no MR today | after PUT returns: overlaid (`write.c:9497`), installed, freed, reused |
| Client PUT, fragment 2 (parity) | `efs_buf_alloc` element (`write.c:7517`) | same | freed right after PUT returns (`write.c:7547`) |
| Server GET reply, `handler.c:643-708` | thread-local `tls_reply`; the store reads into its own aligned page and copies (`store.c:1510-1516`) | no | the same thread's next request |
| Rebuild PUT, requests, control replies | heap or stack | no | caller; not changed here |

Copies per fragment in user space, from the snapshot on: client PUT 1 (into the slot); server GET reply 2 (aligned page → `tls_reply` → slot).

**When a send is over:** at its send CQE (`reap_sends`), not at the return of `ibv_post_send`. Return of `efs_rdma_send_frame` today is safe only because of the copy. A posted WR also ends when its QP is destroyed (`ibv_destroy_qp` first in `efs_rdma_conn_destroy`, reached synchronously from `efs_conn_destroy`, `network.c:614`).

## Forms

| Form | Client PUT | Server GET reply |
|---|---|---|
| A. `send_buf`/`send_commit` revived: fill the slot directly | no gain: the source already exists, filling the slot is the copy | 2 → 1. No lifetime question: the slot is the connection's, reused only after its CQE |
| B. Second scatter entry at the registered source, held to the CQE (`max_send_sge = 2` already, `rdma.c:1116`) | 1 → 0 | needs a registered per-thread reply buffer: more code, saves the same one copy as A |

**Recommended: B for the client PUT, A for the server reply.** 0 copies on the server would need `store.c` to read straight into the slot (aligned); that is K598's file and is not proposed here.

### B, the client
- A new call `efs_conn_send_msg_held(c, type, p1, p2)`, used only by `write.c:5575`. Contract: `p2` stays unchanged until a reply is taken from `c` or `c` is destroyed. Every other sender keeps the copy.
- Zero-copy only if `p2` is inside a registered region, the whole message is one segment and above the inline limit. Else copy as today: heap chunk when the pool is out, `ibv_reg_mr` refused (memlock; 32 MiB pinned per slab per device; flag it, say it once), anything segmented. A 64 KiB fragment is one segment (65,7xx B against 86,016).
- The wait is in `conn_rdma_frame` (`protocol.c:456`), where every reply is taken: a reply of a held send is handed over only after `efs_rdma_send_quiesce` (exists, `rdma.c:1604`, bounded by the call's budget and the 5 s send bound; no new timer). On failure the caller drops the connection, which destroys the QP.

This covers every exit of the PUT: each sent connection either delivers its reply (CQE reaped first) or is dropped (QP destroyed). It does **not** wait after each send, so the three sends still overlap and a silent member is not waited for before the quorum.

### A, the server
`efs_rdma_send_buf` takes a free slot and a credit (the wait loop of `send_frame`), marks the slot busy without a post time, returns the address behind envelope and header; `efs_rdma_send_commit` writes both and posts. NULL (today's path) for a reply over one segment or a broken connection.

## An abandoned send: when may the memory be reused

**Rule:** a buffer goes back to use only after the completion of its own WR, success or error. The connection counts them (`n_posted`, `n_reaped`).

| Buffer | How the send is abandoned | What happens | Proof the card no longer reads it |
|---|---|---|---|
| Client chunk snapshot and parity (B) | reply taken (normal) | the gate reaps first | success CQE |
| same | deadline, cut call, early end, failed `quiesce` | every such exit drops the connection (`put_recv_reply` releases only after a taken reply; the other releases are for unsent connections) → `efs_rdma_conn_destroy`, which first moves the QP to the error state and reaps until `n_reaped == n_posted` | a success or flush CQE for that WR |
| same | error CQE, broken QP | same path; `reap_sends` must count error completions too (today it returns at the first one, uncounted) | flush CQE |
| same | the card refuses the state change, or no CQE within the 5 s send bound | **not provable by a CQE**: the element the WR points into is never handed out again (bufpool quarantine, 128 KiB per event) | the memory is not reused at all |
| same | `efs-fuse` killed | no user code runs; the MR pins the pages until the kernel tears the context down, so they go to nobody else | the pin |
| Server GET reply slot (A) | any of these | the slot belongs to the connection, reused only after its CQE; freed with the arena after the QP is destroyed | as today |

The quarantine covers reuse by the pool. One owner keeps the buffer instead: a failed flush can adopt the snapshot as the dirty body (`write.c:10505`), and `write()` then changes it. In that one case (dead card, no CQE) the card could still read changed bytes. What holds then: the QP refused to work, and **the server checks every PUT's payload against the ticket's checksum** (`put_upload.c`, `efs_sum` then `EFS_ERR_PROTO`), computed before the send, so changed bytes are refused, not stored under a matching checksum. If proof by CQE is required even there, the client PUT **stays copied**, and A alone is the result.

Today's code already relies on `ibv_destroy_qp` for memory the card *writes*: `efs_rdma_conn_destroy` unmaps the arena with receives still posted. That is not used as the proof here.

## Hazards

| Hazard | Answer |
|---|---|
| Call cut, or the application killed, during a send | the source is the daemon's snapshot, not application memory; the PUT thread still ends by reply or drop |
| `efs-fuse` or `efsd` killed | pages stay pinned until the kernel tears the QP down; the receiver dispatches only a complete message |
| Broken QP, error CQE | `quiesce` fails → drop → destroy; nothing is reused before that |
| Same bytes to three members, resends | different fragments per member; several WRs may read one buffer, nobody writes it |
| Chunk rewritten during the send | `write()` changes `e->data`, never the snapshot; the snapshot changes only after PUT returns, when every send is over. Second net: the server refuses a PUT whose bytes do not match the ticket's checksum |
| Peer replies before our CQE | the gate waits for the CQE. A retransmit after the reply would be dropped by PSN anyway |
| Segmented message | copy |
| Credits | unchanged: one per data segment, taken before the post |
| Inline (≤ 256 B) | copy (the NIC takes the bytes at post) |
| Server reply slot held over a disk read | one of 63 slots, owner thread only; a read error commits the error byte in the same slot |

## Proof

1. Red, real `rdma.c` functions over a fake verbs layer: payload bytes copied into send slots per PUT send (65,536 today, 0 after) and copies per GET reply (2 today, 1 after; the reply posted is the pointer `send_buf` gave).
2. Lifetime unit (`tests/test_k594_rdma_send.py`, ASan+UBSan and TSan in the same run): the fake NIC reads the scatter entries on its own thread only when the completion is due. Arms: reply offered before the CQE, source then changed and freed, receiver gets the originals; connection given up with no reply, then the source reused; a failed send hands over no reply. Checked red with an ungated reference send (ASan heap-use-after-free, TSan).
3. Mounted over RDMA: write, read back, compare, with a member stopped and with a writer killed mid-write. TCP unchanged.

## Edits next to K595 and K598
`write.c:5575` is the send call only (K595 owns the TCP wait above it). `handler.c:643-708` is the GET reply only (K598 owns the PUT receive path and `rdma_message.c`, `store.c`).
