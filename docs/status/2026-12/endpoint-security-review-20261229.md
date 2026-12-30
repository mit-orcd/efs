# Endpoint authentication design (F12 / K656), reviewed (fable, Dec 29, 2026)

Reviewed: a design written outside this repository by a Codex session, baseline devel `80425f3a71`, copied as
written to `review-20261217/out/endpoint-security-20261229/` (`efs-endpoint-security.md`, 352 lines;
`efs-request-policy.json`, 860 lines). It is a proposal: no source changed, nothing run. This page is my reading;
I ran no test either. Rows, release bucket and the open decisions stay with the tech lead and Mike.

## Verdict

A sound design for the first beta item (D45 item 3: no authentication in any alpha release; limitation L22). It is
not ready to be built from as it stands: it was written against devel alone and does not know the metadata work
(D173), three of its numbers are taken there, it covers message types but not the commands inside the message it
retires, and four of its choices are Mike's and not made. Its first stage (the request policy table) is the part
that could be used soon, for K656.

## What I checked and found right

| Claim | Check | Result |
| --- | --- | --- |
| 65 existing request types, all in the policy file | enum of `include/efs/protocol.h` at `80425f3a71` against the JSON by script | 130 enum names, 65 non-reply; 65 policy entries; no name missing or extra; every id equal |
| Proposed message ids 187 to 199 are free | devel, astra/meta-102, landing-3b, c3-land-prep-2, k585-join, astra/107, grok/106 | free on all seven |
| Proposed log tag 119 is free | same seven | free on all (devel has 66 command defines, highest 250) |
| Cited tests and files exist | 30 tests, 55 files, `git cat-file -e` at the baseline | all exist except the ones the design marks as new (8 files, `tools/efs-pki/`, `tests/test_endpoint_policy.py`) |
| D45, D46, K656, L22 say what the design says | read | yes: F12 is "the first beta item"; K656 is the member allowance's unlisted request types |
| Policy file denies by default | read | 54 keep, 4 revise, 6 disabled, 1 retired; 7 types with no eligible actor |

## Findings (in order of weight)

1. **Three numbers are taken on the lines this must join.** Free on devel, used on `astra/meta-102` and
   `claude/c3-land-prep-2`: stored key kind 70 (`EFS_KV_KIND_DIR_LANE`), error −39 (`EFS_ERR_METADATA_ONLY`), and
   protocol version 29 (the metadata branch is at 31, c3-land-prep-2 at 30). Identity version 17 lies under the 18
   both branches use. Feedback: the design names no numbers; they are assigned at landing, in the order of landing.
2. **The design does not know D173.** Zero mentions of the metadata-only member, its member mode in HELLO and
   LIST_NODES, message 251 (`MODE_REFUSED`), `efsd-meta` or `efs-bench`. It removes the caller-supplied role bits
   from the declaration while D173 adds a mode there. Needed: an actor or a purpose for a metadata-only member, a
   rule for 251, and where the load program's identity comes from. If the metadata database is to stand alone
   (Mike, Dec 22), its endpoint rules are part of this design, not an afterthought.
3. **The inventory stops one level too high.** The policy file covers the 65 message types. `RAFT_MKFS` (95/96),
   which the design retires, carries 66 log commands today from mounts, the management tool and members; the
   design's table gives about ten families for them and says itself that "nested-operation completeness" is not
   established. Needed before stage 5: one row per command (who sends it today, by file and function; who may
   send it afterwards). Without it "omission denies" will stop a sender nobody listed.
4. **The files it rewrites are the ones in motion.** `handler.c`, `efsd.c`, `protocol.c`, `network.c`,
   `inode_rpc.c`, `raft_host.c`, `session.c`, `session.h` are changed by `astra/meta-102` (4 of them, +804 −247),
   `claude/k585-join` (5, +1,165 −156), `claude/c3-land-prep-2` (3, +591 −262) and `claude/landing-3b` (2). Every
   line reference in the design is to `80425f3a71` and goes stale with each landing. Stages 3 to 5 cannot start
   before the 1.1 landings and the metadata join are in; stage 1 can.
5. **No native RDMA in the first protected build.** The design's own decision, argued well (protecting the TCP
   setup does not protect the queue pair). It collides with the alpha scope "over tcp and rdma" and with 1.0.5.
   Mike's.
6. **Speed has no bar.** The goal is faster than NFS with three servers. Encryption on every connection costs on
   the upload path and on every small metadata request; the design asks for a comparison only at the end (stage 6)
   and sets no bar. Feedback: measure first, as a throwaway: one PUT stream and one small-request loop through
   OpenSSL against plain TCP on a physical host, before stage 3 is planned. Kernel TLS is not discussed; it should
   be, since it keeps the present socket I/O shape (polling, partial replies, the PUT quorum read) that the design
   otherwise has to rework by hand in every dial path.
7. **Two things in it are not about authentication and should not wait for it.**
   (a) The first-mount readiness: a mount accepts `kv_has_root` from one member (`efs_fuse/main.c` 834) before the
   second metadata group has finished. If that is a real window it is a defect today; the completion record is
   its repair and stands alone. Search the register first (K498, K33, K414 are near).
   (b) Stage 1: a compile-time table of which connection class may send which request type, with a test that
   fails when a request has no entry. That is K656's owed inventory ("the closing commit that refuses unlisted
   types"). It changes no stored format and no protocol number.
8. **Operations are heavy for a first build.** Two mechanisms to end a credential (30-day certificates and
   revocation lists refreshed every minute with a 72-hour limit). One is enough to start: the cluster already
   replicates its membership in group 0; a mount or operator list there needs no file distribution. A question
   for the author, not a ruling.
9. **A mount credential is the whole export.** The design says so plainly (servers do not check POSIX rights;
   `support.c` 914-918). Correct and honest; it must reach the release notes in those words, because "TLS" will
   be read as more.
10. **Naming.** `efs_tls_conn_member` exists and means thread-local. A new `src/common/tls.c` beside it will be
    misread; `secure_conn.c` or similar.
11. **New dependency.** OpenSSL 3 in every link (daemon, mount, tools, tests). Whether the gate hosts have the
    development files is not checked; installing is Mike's yes.

## Open decisions (Mike's; on the approvals list)

- Which release: D45 says first beta; K656 has "release not decided".
- A first protected build without native RDMA: acceptable or not.
- OpenSSL as a dependency, and whether the speed cost is measured before the design is accepted.
- Who builds it and when; nothing starts before the 1.1 landings by the present order.

## For the tech lead

- K656 names the K329 split session as owner of a proposal. This design may be that proposal or a second one;
  yours to say.
- Finding 7a wants a register search and, if new, a row. Finding 7b is a candidate repair for K656.
- No row or decision was written by me.

## Feedback for the author (short form)

1. Re-base the design on devel after the metadata join; until then name no numbers.
2. Add D173: metadata-only members, message 251, the load program.
3. Add the per-command inventory for what `RAFT_MKFS` carries (66 commands).
4. Split out stage 1 and the completion record as two pieces that stand without TLS.
5. Add a measured cost and a bar before stage 3; discuss kernel TLS.
6. One credential-ending mechanism for the first build.

## Not checked

The line ranges it cites (only that the files exist); the "64 request cases in server_handle_conn"; the session row
sizes beyond `EFS_SESSION_VAL 1032`; every OpenSSL and RFC statement; whether the formation states it describes
match `raft_host.c` and `member_store.c`; whether OpenSSL 3 is on the hosts. Nothing was run.
