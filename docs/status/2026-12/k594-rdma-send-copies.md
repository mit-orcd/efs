# K594: what is copied on the sending side over RDMA, and the smallest way to stop

Dec 28, 2026. The two tables below are the state before the repair, by source at `c3f36b83fa`; the sections from "An abandoned send" on are the repaired tree (A `634ea3b191`, B the commit after it). **No speed gain is claimed**; that comes from the K594 series.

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
- Zero-copy only if `p2` is inside a registered region, the whole message is one segment and above the inline limit. Else copy as today: heap chunk when the pool is out, the slab not registered yet or refused (said once), anything segmented. A 64 KiB fragment is one segment (65,7xx B against 86,016).
- The wait is in `conn_rdma_frame` (`protocol.c:456`), where every reply is taken: a reply of a held send is handed over only after `efs_rdma_send_quiesce` (exists, `rdma.c:1604`, bounded by the call's budget and the 5 s send bound; no new timer). On failure the caller drops the connection, which destroys the QP.

This covers every exit of the PUT: each sent connection either delivers its reply (CQE reaped first) or is dropped (QP destroyed). It does **not** wait after each send, so the three sends still overlap and a silent member is not waited for before the quorum.

### A, the server
`efs_rdma_send_buf` takes a free slot and a credit (the wait loop of `send_frame`), marks the slot busy without a post time, returns the address behind envelope and header; `efs_rdma_send_commit` writes both and posts. NULL (today's path) for a reply over one segment or a broken connection.

## An abandoned send: when may the memory be reused

**Rule (tech lead):** no snapshot is released and the PUT does not return before every held send has its send completion, or its queue pair is destroyed, meaning `ibv_destroy_qp` has returned. The quarantine and error-state drain proposed at `7c5332a119` are **withdrawn**: not needed under this rule, not implemented.

| Way out | What ends the send | Line |
|---|---|---|
| Reply taken (normal) | `conn_rdma_frame` waits for the completion before handing the reply over | `protocol.c:489` |
| Completion fails or does not come in the send bound | same line returns `EFS_ERR_NET`; `put_recv_reply` drops | `protocol.c:489`, `write.c:5163` |
| Cut, deadline, early end, lost connection, after the quorum | drop → `efs_conn_destroy` → `efs_rdma_conn_destroy` → `ibv_destroy_qp`, same thread, no reference count | `write.c:5755`, `5786`, `5847`, `5876`, `5892`/`5894`; `network.c:614`; `rdma.c:1321` |
| `efs-fuse` killed | the MR keeps the pages until the kernel tears the context down | the pin |
| GET reply slot (A) | slot of the connection, reused after its CQE, freed after the QP | as before |

A connection goes back to the pool only unsent (`write.c:5515`, `5535`, `5560`) or after a taken reply (`put_recv_reply`, `5125`-`5160`). No connection and no third ticket is handed to another thread or owner (`put_ticket_owner.c` uses no connection).

**Quorum with the third member silent:** the PUT drains for at most min(2000 ms, budget left) (`write.c:5824`-`5826`, K393, unchanged), then drops that connection (`5892`/`5894`) before it returns. The rule adds nothing there; an idle QP destroy measured 226-606 µs on fcstor008.

**A destroy that fails** (nonzero `ibv_destroy_qp`, not seen): one log line with the device and errno, and every later send on that device is copied (`qp_destroy` in `rdma.c`, read by `zc_mr`). No retry and no quarantine: bytes that change under a send of the surviving queue pair are refused by the member before it stores them, because the ticket checksum was computed before the send, so nothing wrong is stored. The snapshot is not held back. The per-device off switch and its one log line are the second reader's two requirements for the withdrawn quarantine, now tied to the only event left.

**Second net:** the server refuses a PUT whose bytes do not match the ticket checksum (`put_upload.c:121`-`122`, before the store at `182`). The checksums are computed from the snapshot before the send (`write.c:7410`, send inside `7424`). The member answers `EFS_PUT_CHUNK_ERROR` (`put_upload.h:35`); the client drops the connection and marks the slot failed. It is a net, not the rule.

**Re-read on `claude/102-decided` (`f6cfa91a19`):** the line numbers in this section are of that base rebased. The exits are the same kinds: unsent releases, a taken reply, or a drop. **One unanswered PUT per connection:** the only held send is `write.c:5567`, one per checked-out connection per attempt, and that connection is pooled only unsent or after its reply; the client sends `EFS_MSG_PUT_CHUNK` nowhere else.

**Rebase conflicts, resolved by hand:** `tests/budgets.tsv` (rows of tests this base does not have left out); `tests/test_put_reply_deadline.py` (`put_answered_err` not on this base); the edits to `test_k457_answered_error.py`, `test_k536_put_states.py` and `test_k541_early_ends.py` dropped with those files. Product code merged without a conflict.

## Questions answered

- **Every send completes:** `sq_sig_all = 1` and `IBV_SEND_SIGNALED` (`rdma.c:1155`, `1616`). On the usual path the completion is already reaped while the reply is waited for, so the gate polls 0 extra times. No new timer.
- **Pinned memory:** whole slabs, 32 MiB each, at most 64 per device (`bufpool.c:16`-`17`): 2 GiB; default budgets about 384 MiB. Untouched pages of a slab become resident. Slabs are never freed (`bufpool.c:643`), so a registration cannot outlive its memory.
- **Registration refused** on a later slab: that slab's sends are copied, one log line per device however many slabs are refused; earlier slabs stay zero-copy. `ulimit -l` as a normal user: unlimited on fcstor008 and node9900; fstor007 not read (ssh closed, rc 255).
- **Not inside a `write()`:** `ibv_reg_mr` of 32 MiB took 7.0-8.3 ms untouched, 0.6 ms touched (fcstor008, mlx5_2). The first send of a slab starts a detached thread that registers it (`rdma.c:226`, `240`) and is itself copied.
- **Fork:** `efs-fuse` forks once, before any connection (`efs_fuse/main.c:1392`); fcstor008's kernel copies pinned pages on fork.
- **Wire:** header and 5-byte frame stay in the slot, the payload is the second scatter entry; the receiver gets identical bytes.

## Hazards

| Hazard | Answer |
|---|---|
| Call cut, or the application killed, during a send | the source is the daemon's snapshot, not application memory; the PUT thread still ends by reply or drop |
| `efs-fuse` or `efsd` killed | pages stay pinned until the kernel tears the QP down; the receiver dispatches only a complete message |
| Broken QP, error CQE | the gate fails → drop → destroy; nothing is reused before that |
| Same bytes to three members, resends | different fragments per member; several WRs may read one buffer, nobody writes it |
| Chunk rewritten during the send | `write()` changes `e->data`, never the snapshot; the snapshot changes only after PUT returns, when every send is over. Second net: the server refuses a PUT whose bytes do not match the ticket's checksum |
| Peer replies before our CQE | the gate waits for the CQE. A retransmit after the reply would be dropped by PSN anyway |
| Segmented message | copy |
| Credits | unchanged: one per data segment, taken before the post |
| Inline (≤ 256 B) | copy (the NIC takes the bytes at post) |
| Server reply slot held over a disk read | one of 63 slots, owner thread only; a read error commits the error byte in the same slot |

## Proof

1. `tests/test_k594_send_copy.py` (ASan+UBSan and TSan; real `rdma.c` and `conn_rdma_frame` over a fake card that reads its scatter entries only at completion). Red before: 65,536 bytes copied per PUT send; no slot for a GET reply; registration on the sending thread. Further arms: bytes changed under an open send are refused by the member's own check (sliced from `put_upload.c`); a failed destroy makes the next send copy; two refused slabs give one line (both red with the change taken out). Arms: reply before the CQE with the source then changed and freed (`lifetime`), no reply and the QP destroyed (`abandon`), failed completion (`failed-send`), two segments (copied). With the gate taken out, and with `quiesce` returning at once, `lifetime` and `failed-send` are red.
2. `tests/test_put_reply_deadline.py` (real `put_fragments_parallel_once`): no connection is pooled with a send open, and none is open when the PUT returns. Its stubs stand for the rule: the reply stub for the gate (proven by `lifetime`, `failed-send`), the drop stub for a returned `ibv_destroy_qp` (proven by `abandon`, which asserts destroy ends the QP first). Red with the leftover drop (third member silent) turned into a release, and with the drain's lost-connection drop turned into one.
3. A real retransmit on a mounted pair needs a failing link, which needs root: NOTRUN; the fake card is the proof. Shown by source only, therefore: that a real card, retransmitting, rereads the registered fragment no later than the send's success completion or the return of `ibv_destroy_qp` (the verbs contract; the fake card is built to it and cannot test it).
4. Linux, fcstor008, mlx5_2: `make` clean of new warnings, `test_rdma_xprt` and every `test_rdma_segmented` mode, and the units of the changed files pass at the tree of `06445a5daf`; plain and `EFS_FAULTS=1` builds and this unit pass at `ea79888ee5`.
5. Mounted, fcstor003, mlx5_2, `EFS_FAULTS=1`, three members and two mounts on the one host, tree of `520d25dd67` (`run.sh src/<ref> <card address> /data1/NN`): 64 MiB write, fsync, read on the second mount; 256 MiB with member 3 SIGSTOPped after 32 MiB, read while stopped and after; writer SIGKILLed after 48 MiB, the 50,331,648 bytes kept equal what it wrote, then rewritten. PASS over RDMA and over TCP. Writer mount over RDMA: `without copy=7774 copied=59`; over TCP and in the tree without the held send: `0 / 0`. No speed figure is taken from these. Repeated across hosts (mounts on fcstor006, member 1 on fcstor009, members 2 and 3 on fcstor011; `scripts/evidence/k594/members.sh` and `scripts/evidence/k594/client-remote.sh`, the writer paused at 32 MiB until member 3 is stopped): PASS over RDMA and TCP, `without copy=7778 copied=57`; `0 / 0` over TCP and without the held send.
6. `tests/sanitizer_check.sh` with `EFS_SAN_ONLY`, fcstor003, tree of `520d25dd67`: the PUT, K536, K541, K585, failed-flush and RDMA-alignment entries that touch the changed files: TSan `VERDICT: PASS (26 run, 0 failed)`, ASan `VERDICT: PASS (28 run, 0 failed)`. Whole lists not run.

**The test's name.** `scripts/make_test_summary.sh` runs alone (exclusive phase) any command whose text matches its `EXCLUSIVE` list, `rdma` among them, because such a test uses the card; `test-slow` may hold none (`tests/test_make_test_recipe.py` asserts it). This unit uses a fake card and no RDMA device, so it needs no exclusive slot and is not named for one. A test that opens a device keeps `rdma` in its name.

**Held sends in the mounted cells** are counted by the fault build (`EFS_FAULTS=1`; compiled out of the product): at unmount `efs-fuse` prints `RDMA fragment sends without copy=N copied=M`. Without ASan or TSan on a host the unit prints `NOTRUN:` for the missing one.

The mounted cells are `scripts/evidence/k594/mounted_cell.py` (three members and two mounts on one mount host), run for the tree and for the tree without the held send by `scripts/evidence/k594/run.sh`.

**On `claude/102-decided` (tree of `8a3ec34ac6`):** plain and `EFS_FAULTS=1` builds, the card units on fcstor008, the units and slicers of the changed files: PASS; `sanitizer_check.sh` entries of the changed files: TSan `PASS (21 run, 0 failed)`, ASan `PASS (23 run, 0 failed)`. Mounted across fcstor006/009/011: the three cells PASS over RDMA (`without copy=7762 copied=75`) and TCP (`0 / 0`), transport lines of the mount and the three members. Whole lists: not run here.

## Edits next to K595 and K598
`write.c:5575` is the send call only (K595 owns the TCP wait above it). `handler.c:643-708` is the GET reply only (K598 owns the PUT receive path and `rdma_message.c`, `store.c`).
