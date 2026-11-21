# Creation phase attribution and LOOKUP parent-authority candidate

Verdict: **creation phase attributed; product candidate NOTRUN**. This does not
prove an RPC or syscall root cause, or close the original 15-second gate.
The coordinator's full ordered diagnostic suite on unchanged normal product
`52c5c54a6d3d9b84e8f4557a9b8bc8eb1b80c87e`, harness
`38829deffbe66d4df3014bd59f57e4aab017a49e`, returned 214 PASS, seven FAIL,
two SKIP / 223. Base deep timed out at 15 seconds; beyond-64 passed. Same fixed
three-VM/two-group/four-buffered-mount/eight-worker topology and guards; no
fixture changes or new campaign were performed by this investigation.

Receipt inspected in
`/Users/mike/Documents/Codex/efs-soak-continuous-diagnostic-deep-phase-20261121-01/latest.json`,
`hosts.efs1.coverage-state.json.last_receipt.deep_phase` (mutable snapshot;
coordinator owns final evidence preservation and closure). Joined worker 1395261:
setup 0.079781165 s, create→leaf-write 14.246104879 s,
leaf-write→leaf-read 0.522512838 s. Post-Popen parent marker→entry gap
0.052955649 s. Child phases ordered; no collector error, overflow or receive cap.
Seven accepted phase records among 18 received. No cleanup/completion events;
absence does not identify an outstanding syscall. Creation includes Python's
recursive `os.makedirs`, path traversal, parent authorization and ordered MKDIR,
not just MKDIR RPC service time.

## Collector classification correction

Source `4e486074b347ff4d20f91e72781ab2cbb0b1af30` counts well-framed other-case
datagrams separately as `ignored_other_case_datagrams`; malformed framing,
invalid identity/time and unknown target-case phases remain invalid. Both
counters remain bounded by the existing 4096-receive ceiling; other cases consume
no phase record slots. The full suite also emits `dir_many_files` and
`names_crazy_dirs` events, which the former collector labelled invalid solely
because they named another case. The historical eleven remain **unclassified**:
their discarded bytes cannot now establish that every rejection was another case.

Four parser/startup tests PASS locally (macOS arm64/Python3.15.2), including
valid foreign phases, malformed foreign frames, unknown target phases, worker
join and bounded ordering. Negative control loads the previous committed Summary
and executes `test_full_suite_other_case_phases_are_ignored_not_malformed`:
it fails with invalid count three versus expected zero; the corrected Summary
passes. Reproduce by loading `fc44a709:scripts/soak/deep_phase_only.py` into that
test's Summary global. No socket or live fixture is needed for this control.
Existing production FUSE LOOKUP errno, committed MKDIR reply and namespace
admission-round regressions also PASS. Diagnostic correction is separate from
any product optimization.

## Production ownership and proposed change

The inspected product paths are unchanged between frozen `52c5c54a6` and
investigation base `fc44a70969391b88fbba339bc316bf94fea297f7`:

- `efs_fuse_lookup_at` in `src/client/efs_fuse/lookup.c` refreshes the parent via
  `efs_client_stat_refresh` → GETATTR, checks directory/search permission, then
  calls `efs_client_rpc_lookup` → LOOKUP. Both are fresh metadata requests.
- LOOKUP server `server_raft_host_lookup` already fences the parent group and
  reads its row to discover dentry placement, then resolves the child with its
  required groups. Request-local proof reuse does not span the separate GETATTR.
- `efs_fuse_mkdir_at` separately refreshes/checks parent write/search permission
  and derives setgid credentials before CREATE. The server's existing single-group
  admission co-commit and exact committed reply remain intact.
- Growing full paths cause repeated ancestor callbacks. This identifies a concrete
  repeated-authority opportunity, but current phase data does not measure how much
  of 14.246 seconds belongs to those callbacks versus the 60 ordered mutations.

Candidate: a **LOOKUP-only response** carries fresh same-request parent permission
attributes alongside the existing inode-reply prefix. Do not enlarge every inode
reply, reuse a TTL/memo as authority, add a second hidden parent request, or
change MKDIR/session/receipt behavior. Keep the existing LOOKUP opcode with one
new exact response frame on a freshly deployed revision; no mixed-version fallback.

Authority contract:

1. Parent evidence is emitted only after this request's successful parent quorum
   boundary and transaction-aware parent-row read. Include requested parent inode,
   mode/uid/gid and explicit evidence state. Missing parent after fresh authority
   is a distinct explicit parent-absent state, not an unexplained child NOT_FOUND.
2. Preserve parent-present evidence for negative child lookup and child errors so
   the client can enforce parent directory/search permission before interpreting
   the child verdict. A parent proof is not derived from child attributes.
3. Missing, wrong-parent or malformed evidence on a successful/negative child
   response fails closed. Pre-parent quorum/transport errors remain errors, never
   absence. Exact frame length and identity checks must precede adoption.
4. FUSE uses the bundled fresh permission row, then interprets child status. A
   denied parent returns EACCES even when the child is absent. No child row,
   lookup memo or victim-cache observation is adopted before authorization.
   Same-request proof is discarded at return; independent calls revalidate.
5. Ordinary root lookup preserves existing root permission policy. Dot/dotdot and
   virtual namespace paths retain their existing separate behavior. Do not redirect
   those paths through a name lookup merely to simplify the implementation.
6. Full LOOKUP forwarding carries the complete evidence frame. Forwarding only a
   child GETATTR preserves this request's already-authoritative parent evidence.
   Unhosted parent/dentry/child/coordinator groups retain bounce/fail-closed paths.
   A stale hint may schedule reads, but cannot establish parent evidence.

Expected touched areas: LOOKUP response definition, server lookup/forwarding and
handler dispatch, client lookup frame validation plus deferred victim observation,
FUSE ordinary lookup, and focused tests. Other inode reply layouts and protocols
remain unchanged. Parent permission attributes alone do not require collecting
unrelated directory counts/timestamp lanes, but their base row must have fresh
transaction-aware authority. This distinction must be tested, not assumed.

## Implementation gate and negative controls

First add a production-callback test that compiles the existing FUSE function
with counted metadata RPC boundaries. Baseline successful ordinary lookup must
fail the target **one RPC, zero separate parent GETATTR** assertion; baseline
still exercises real callback control flow. Implement only after that control
identifies the current extra request. Preserve these independent checks:

- Fresh parent denial beats child NOT_FOUND and child IO; no child/memo/victim
  adoption. A subsequent independent call observes permission revocation.
- Missing/mismatched evidence, invalid frame/identity and failed parent quorum
  cannot return an inode or turn uncertain authority into ENOENT.
- Authoritative parent absence, non-directory parent, child absence and replacement
  retain the existing errno/identity behavior. Successful adoption occurs once.
- Root, dot, dotdot and virtual paths preserve their own permission/routing rules.
- Server tests execute parent authority/read and reply-population code, including
  child-negative results, transaction coordinator refusals, full forwards and
  child-only GETATTR forwards. No leader/replica stale row may mint evidence.
- Client frame tests distinguish parent evidence from child status, preserve
  route learning and defer victim observation until the FUSE authorization point.

Semantic negative controls should remove proof validation or move authorization
behind child status/adoption and fail the corresponding test. Do not claim a
performance fix from RPC-count tests: a reviewed Linux build and normal full-suite
loaded acceptance remain owed. No active fixture modification, VM build, extra
campaign, TTL extension, deadline change or speculative rollback is authorized
by this design. Any broader protocol scope must be sent to the coordinator before
implementation.
