# Decisions — taken and pending (register)

**October 15 reconciliation:** [Review of stale claims and remaining gates](2026-10/open-item-reconciliation-20261015.md). Read these annotations before treating dated implementation descriptions as current tasks. No new global acceptance or deployment is implied.

**Decided means the design was accepted; it does not mean implementation or
acceptance is complete. Preserve accepted choices and check their current work
items before implementation. ASK rows remain unresolved design choices.**

[Work queue + status](README.md) · [In flight](archive/in-flight.md) ·
[Architecture](../how-it-works/architecture.md)

---

#### Decisions — taken and pending (register)

Each row is a choice the spec did not make. A row marked **decided**
was accepted by the user and is now part of the design; implement it
per the item it points at. A row marked **done** is history. Nothing
in an ASK row authorizes implementation; explicit user instructions govern work. D14 was never
assigned. D15/D16 (closed Oct 2) and the Sep 28/29 ordering tables are
in project-history.md "START-HERE closed items". **D28, D29 and D30 were
accepted Oct 8, 2026.** Their current contracts and remaining gates are below;
former ASK descriptions are historical.

## Release scope — v0.3.0-pre-alpha (accepted October12)

The user limits this release to TCP/direct I/O/files and defers containers and
repair/recovery qualification. This is a release scheduling decision, not a
change to the numbered architectural protection contracts. [Exact decision,
remaining gates and limits](2026-10/v030-release-scope-20261012.md). Execution stays stopped.

## D265 (Dec 30, 2026): 1.0.5.0 does not open 1.0.4 stores

Mike, typed to the tech lead: "Yes, refuse them" to "Should 1.0.5.0 refuse to open 1.0.4 stores?"

- The full-mode identity version goes from 16 to 19. A store of 16 (1.0.0 to 1.0.4) is declined at open with a message
  and nothing in it is changed. There is no take-over path.
- This changes D253's rule that normal servers keep the old key kind: all servers use kind 70 for directory lanes.
- [D219](#d219-dec-26-2026-102-takes-over-the-stores-of-101-servers)'s take-over of 1.0.1 stores cannot happen any more: they are 16.
- The 1.0.5.0 release notes must say that 1.0.4 stores are not opened.

## D264 (Dec 30, 2026): release 1.0.5.0 starts using the isolated metadata engine; 1.0.5 becomes 1.0.5.1

Mike, typed in the reviewer's session and relayed to the tech lead: "tech lead should merge what can be into devel from"
(Astra's metadata work, branch `astra/meta-102`), "1.0.5.0 will be about start using the isolated metadata engine" and "whats
in 1.0.5 now goes to 1.0.5.1". He had told the tech lead to stay put; asked there "Lift \"stay put\" and start joining Astra's
metadata work into devel?", Mike answered "Yes, start".

- Joined by commit (6b699e800b1d) on a branch of its own; devel moves only after the reviewer's read of the source resolution.
- [K671](k/K671.md), what was left in 1.0.5, is in 1.0.5.1. Pages of the packages named 1.0.5 keep their names.
- Nothing is pushed or released by this decision. Level 2 on the joined commit is owed before a release is cut from it.

## D263 (Dec 30, 2026): the 1.0.4 test runs drop what only re-checks repairs of earlier releases

Mike, typed in the tech lead's session: "1.0.4 gate and release run: yes, drop the tests that only re-check repairs of earlier
releases."

- Dropped from the release run: the cells that qualified repairs of 1.0.0 to 1.0.2 (K22 admission and image import, the K106,
  K109 and K111 groups, the row cells of 1.0.1 and 1.0.2, K121's arms, K465, K475, the take-over of 1.0.1 stores, K508 on the
  VM), the two whole qualification cells beyond their POSIX suites, and the unit lists a second time on another host.
- Dropped from level 2: 51 lines of the fault-build part that run list commands a second time, and 13 mounted member-fault
  rows that qualify no row of 1.0.4.
- What runs, once, on the final commit: the unit lists; one mounted run of each path 1.0.4 changed, over TCP and RDMA where
  both forms exist; the four POSIX suites over TCP and RDMA; the address checker and thread checker lists (decided Dec 19);
  the cell that opens a 1.0.3 store (D261).
- The sorting of every part is on the pages of the two run sessions, and the reasons are in
  [the level 2 table](../../review-20261217/in/104-level2-against-chart-20261230.md).

## D262 (Dec 30, 2026): K258, K259 and K12 are closed; the window of 64 for K678 on a condition

Mike, typed in the tech lead's session: "Close K258: yes. Close K259: yes. Close K12: yes. K678 window of 64: yes, if a run on
real servers shows a speed gain before it is merged."

- [K258](k/K258.md) and [K259](k/K259.md): closed as not worth a change. Both were measured (under 0.2 % of fsync(); locks held
  under 1 % of the time). The code is unchanged and still as the rows describe.
- [K12](k/K012.md): closed. Never reproduced; the later sightings were errors of the tests.
- [K678](k/K678.md): a mount's 16 places for operations in progress become 64 only after one run on physical servers shows a
  gain. Without a gain the change is not merged and the row comes back to Mike.

## D261 (Dec 30, 2026): what goes beyond the test process is dropped

Mike, typed in the reviewer's session and relayed to the tech lead, asked what else of the remaining steps of 1.0.4 can go:
"what goes beyond the test process is to be dropped". The test process is the tracker chart "How code changes are tested"
(agreed Dec 29). General, not only for 1.0.4.

- A change gets level 1 only: its red test, the tests of the files and functions it touched, the checker entries of those. No
  whole round (the mounted lists, every address and thread checker entry) on a commit that is not final: that is a rehearsal.
- The group commit gets level 2 once; the release gets the alpha set once over TCP and RDMA, with every part level 2 ran on
  the same commit cited and not run again.
- One review per change and the reviewer's go for the group commit. A second read of a joined head covers only lines the
  join adds over what was read.
- A test beyond the chart that a session holds necessary is neither run nor dropped quietly: it is named to the reviewer with
  its reason and duration, and Mike decides.
- First case, the same day: asked "Should the 10-minute test that opens a 1.0.3 store with 1.0.4 stay in the 1.0.4 release
  run?", Mike answered "ok". It stays, once, for this release only.

## D260 (Dec 30, 2026): no speed comparison in the release test of 1.0.4; the test process is the one in the tracker

Mike, typed in the reviewer's session and relayed to the tech lead: "drop this speed comparison for 1.0.4 we stick to the test
process in efs tracker".

- The release run of 1.0.4 has no comparison with 1.0.3. Level 3 is the alpha set on the final commit over TCP and RDMA, with
  level 2 parts on the same commit cited, as the chart "How code changes are tested" (agreed Dec 29) says.
- The sentence on a speed comparison in level 3 of [the test plan](../testing/test-plan.md) came in on Dec 28 with the tech
  lead's six points and was not part of the agreed chart; it is taken out. Whether a release about speed gets a comparison is
  asked of Mike at that release.
- The notes of 1.0.4 carry no comparison figures. [K671](k/K671.md) and [K424](k/K424.md)'s figure keep their state (changes D250's
  note); [K685](k/K685.md) keeps the trial of Dec 30 (1.0.3 against itself) as its newest data.

## D259 (Dec 30, 2026): 25 old status pages move to docs/status/archive after 1.0.4

Mike, typed in the reviewer's session and relayed to the tech lead: "Move after 1.0.4", to the question on the 27 old pages
listed in Grok's documentation package.

- One wave of the tech lead after 1.0.4 is tagged moves them to `docs/status/archive` and updates every link to them in the
  same wave. Nothing moves before. It is a move, not a deletion.
- Two of the 27 do not move: [posix-expiry-suite](posix-expiry-suite.md) is a set of instructions, and the old text of
  README.md is already [under index/](index/entry-page-until-20261230.md).
- The pages:
[work-queue](work-queue.md), [in-flight](archive/in-flight.md), [catalog](archive/catalog.md),
[spec-implementation](archive/spec-implementation.md),
[stage1-acceptance-matrix-20261030](archive/stage1-acceptance-matrix-20261030.md), [v020-amd-release](archive/v020-amd-release.md),
[v030-pre-alpha-release](archive/v030-pre-alpha-release.md),
[mac-common-candidate-c2bfb9e9](archive/mac-common-candidate-c2bfb9e9.md),
[mac-create-fault-duplicate-review](archive/mac-create-fault-duplicate-review.md),
[roce-rdma-integration](archive/roce-rdma-integration.md), [amd-link-symlink](archive/amd-link-symlink.md),
[d25-admission-routing](archive/d25-admission-routing.md), [fuse-memory](archive/fuse-memory.md),
[gc-reclamation-review](archive/gc-reclamation-review.md), [metadata-scaling](archive/metadata-scaling.md),
[scratch-expiry-interface](archive/scratch-expiry-interface.md), [virtual-find-stats](archive/virtual-find-stats.md),
[w123-current](archive/w123-current.md), [current-design-performance](archive/current-design-performance.md),
[astra-docs-slice](archive/astra-docs-slice.md), [astra-src-table](archive/astra-src-table.md),
[astra-tests-slice](archive/astra-tests-slice.md),
[mtime-raft-durability-wsl2-20261206](archive/mtime-raft-durability-wsl2-20261206.md),
[mtime-write-persistence-rerun-wsl2-20261206](archive/mtime-write-persistence-rerun-wsl2-20261206.md),
[mtime-write-persistence-trace-wsl2-20261206](archive/mtime-write-persistence-trace-wsl2-20261206.md)

## D258 (Dec 30, 2026): the repair of K684 goes into alpha 1.0.4

Mike, typed in the tech lead's session: "Yes, into 1.0.4", to the question whether the repair of [K684](k/K684.md) goes into 1.0.4.

- `read()` fails with `EIO` after 16 s when a server answers the request for the file's size later than that; 1.0.3 does the same.
- Told to Mike with the question: a server that needs more than 16 s for every single answer still ends in `EIO`, at 30 s.

## D257 (Dec 30, 2026): the repairs of K681 and K682 go into alpha 1.0.4

Mike, typed in the tech lead's session: "Yes, both", "Yes, K681 and K682 both go into 1.0.4."

- [K681](k/K681.md): `rename()` of a directory over an empty directory can remove a file just created there.
- [K682](k/K682.md): `link()` of a symbolic link whose only name is being removed; the new name answers `EIO`.
- The notes of 1.0.4 name both as errors of the releases before it; the notes of 1.0.0 to 1.0.3 stay as they are.

## D256 (Dec 29, 2026): on a full store the last close() drops the appended bytes that did not fit

Mike, typed in the tech lead's session: "Yes, drop it", to the question whether, at the last `close()`, the mount drops the
appended data that did not fit ([K625](k/K625.md), alpha 1.0.4). The alternative was to state today's behaviour as a limit.

- Only for `ENOSPC` (full store or quota), only at the last `close()` of the file on that mount. If the bytes fit by then, they
  are stored and `close()` returns 0. After an `fsync()` or `close()` that answered `ENOSPC` with another descriptor still open,
  the mount keeps them.
- Dropped is everything not stored at or past the start of the append that did not fit; for these bytes this replaces
  [K285](k/K285.md)'s "bytes stay". Bytes before that point stay kept. The file keeps its stored length on every mount.
- `EIO` with servers away stays as [K397](k/K397.md) and D131 say.
- Told to Mike with the question: a last `close()` of a read-only descriptor returns 0 although bytes are dropped there; the
  writer had its `ENOSPC` before.
- By source reading so far; no code before the rules are read by the tech lead and fable.

## D255 (Dec 29, 2026): the rule on clocks is amended; K675 keeps 1.0.3's speed

Mike, typed in the tech lead's session: "K675: (2). Amend the rule to "a clock never makes a right; it may bound how long a limit
lasts that the release notes state"." This amends [D247](decisions.md); its "no" to a fence that waits on the mount's clock stands.

- [K675](k/K675.md) is built as way (e) of [its page](2026-12/k675-design-20261229.md), in 1.0.4: the request per second and file goes, a mount
  that can be reached is stopped as soon as the fence is applied, a mount that is cut off can return older bytes for up to 1 s,
  as in 1.0.3. The release notes of 1.0.4 state that limit.
- Not covered by the amendment: leases of a leader by the clock (still forbidden), and any limit the release notes do not state.

## D254 (Dec 30, 2026): two more packages, 1.0.10 for Grok and 1.0.11 for Astra

Mike, relayed by fable: "make one more package for grok 1.0.10", then "one more paclkage for astra 1.0.11". Rows, files, ports and
clashes: [the package page](2026-12/packages-110-111-20261230.md). Both start from `v1.0.3-alpha` and are joined after 1.0.4 to 1.0.9.
The release a row ends in stays Mike's decision.

## D253 (Dec 29, 2026): as much of the metadata database code as possible goes into 1.0.4

Mike, typed in the tech lead's session: "merge as much as possible of the astra metadata db code changes into 1.0.4, does't have to
be all". Changes [D239](decisions.md) and D240 in the release only; the source is Astra's branch `astra/meta-102`, which stays as it is.

The tech lead's cut, by reading the difference between the branch at `778daed32181` and devel `75f2276dbc` (nothing run):

1. **First, on `claude/104-meta`:** what leaves a normal server, its stores and its messages as they are: the server functions shared
   by both kinds of server in files and a library of their own (`libefs-meta.a`), the list of calls into file storage, the check
   whether forming the cluster has finished (`efs-mgmt`), reading a stopped store without changing it, and the metadata
   measurements of `efs-bench`.
2. **Then, if it is ready and read before 1.0.4's release run:** the server that holds metadata only ([D173](decisions.md)). It
   needs a new protocol number and a changed start and stop of every server. One thing has to change in it first: the branch
   stores the time stamps of a large directory under a new kind of key (70). A normal server of 1.0.4 would then not find
   those a 1.0.3 store already has. A normal server keeps the old kind; only a metadata-only server uses the new one.

Rule for both: 1.0.4 opens the stores of 1.0.3, and the release is not held up for the second part.

## D252 (Dec 29, 2026): K536 and K541 leave 1.0.4 for a later release

Mike, typed in the tech lead's session: "Yes, move K536 and K541 from 1.0.4 to a later release." Which one is not named. Changes
[D233](decisions.md) and D243 for these two rows.

Why: their repair is one rework of the client's upload waits, about 50 commits on `claude/102-trial-with-new` (kept), which had
regressions of its own there. Both errors are in 1.0 and are reported to the caller; no wrong bytes were seen. The growing
`fallocate()` (D238, under [K541](k/K541.md)) stays in 1.0.4 if it can be repaired without that rework.

## D251 (Dec 30, 2026): 1.0.8 and 1.0.9 start as packages with code changes

Mike's words, typed to the reviewer and relayed: "produce for grok and astra each the 1.0.8 and 1.0.9 packages with a handful of
fizes, let them fix the code", without clashing with running work. This ends the wait on 1.0.8 of Dec 29 and replaces the shrunk
draft of 1.0.9. Rows, files and texts: [packages](2026-12/packages-108-109-20261230.md).

Order of joining: 1.0.4, then 1.0.5 to 1.0.7, then 1.0.8 and 1.0.9. A package is work on a branch; the release each row ends in
is Mike's when it is joined.

## D250 (Dec 29, 2026): 1.0.5 and 1.0.6 stay open

Asked "Close 1.0.5 and 1.0.6 without a release?", Mike answered, typed in the tech lead's session: "Keep them open".

- State: the packages of Astra ([1.0.5](2026-12/astra-105-closed-20261229.md)) and Grok ([1.0.6](2026-12/grok-106-closed-20261229.md))
  have ended without a change to ship. Neither release has a builder now.
- 1.0.5 (D244) still holds [K671](k/K671.md), and [K424](k/K424.md)'s figure on 1.0.3's code. Neither is measured in the release test of
  1.0.4: its comparison with 1.0.3 was dropped ([D260](#d260-dec-30-2026-no-speed-comparison-in-the-release-test-of-104-the-test-process-is-the-one-in-the-tracker)).
- 1.0.6 (D245) still holds [K608](k/K608.md): the change taken back is tried again with a same-build pair on hosts held alone.
- Further rows for either are Mike's; none is named yet.

## D249 (Dec 29, 2026): what stays out of 1.0.4

Asked "Add K559 and K630 to 1.0.4 and leave the other 23 for later?", Mike answered, typed in the tech lead's session: "Yes, do that".

- Into 1.0.4: [K559](k/K559.md), its client part (the server part becomes a row of its own), and [K630](k/K630.md).
- After 1.0.4, release not named, never part of Grok's assignment: [K481](k/K481.md) (its tests stay in 1.0.7, D245),
  [K552](k/K552.md), [K553](k/K553.md), [K554](k/K554.md), [K555](k/K555.md), [K556](k/K556.md), [K557](k/K557.md), [K564](k/K564.md), [K565](k/K565.md), [K568](k/K568.md),
  [K569](k/K569.md), [K570](k/K570.md), [K571](k/K571.md), [K572](k/K572.md), [K573](k/K573.md), [K581](k/K581.md), [K582](k/K582.md), [K592](k/K592.md), [K670](k/K670.md).
- After 1.0.4, each waits for a larger decision: [K576](k/K576.md), [K660](k/K660.md), [K563](k/K563.md) and the full repair of
  [K461](k/K461.md); K461's small part is in 1.0.4.

## D248 (Dec 29, 2026): the tech lead finishes 1.0.4 from Grok's state

Mike's words, typed to the reviewer and relayed: "the tech lead can finish the 1.0.4, grok has already done a lot of work, so
continue where it stopped including a redesign of K675". This changes D243 in who builds 1.0.4.

Taken over: branch `grok/104` at `7f06a1b9b1`, 79 commits on `v1.0.2-alpha`. It is joined with `v1.0.3-alpha` on `claude/104`; its
repairs count as accepted only row by row, after a first and a second reading.

## D247 (Dec 29, 2026): K675 is not built on a clock; the rule on clocks stays

**The rule's wording is amended by [D255](decisions.md).**

Asked whether to build [K675](k/K675.md) as designed (a fence that waits 3.5 s, a proof of 3 s on the mount's clock), Mike
answered, typed in the tech lead's session: "No, do not build K675 as designed; keep the rule that clocks are never used for
correctness of fencing or reads."

So that way is rejected and a design without a clock is written; K675 stays in 1.0.4 (D246). No code before the review and
Mike's choice.

A fact beside the rule, not part of the answer: the 1 s of 1.0.3 (`EFS_READ_KEPT_ATTR_MS`) and the 30 s of
D92's addendum use the mount's clock today to bound how long a fenced mount may answer. Whether they change was not asked.

## D246 (Dec 29, 2026): 1.0.3 is released with its limit of 1 s; a better way (K675) goes to 1.0.4

Mike's words of Dec 29, typed to the reviewer and relayed (not typed in the session that records them): "i dont like this once
per second thing, make a new "K" to find a better solution, but we release 1.0.3 as is", then "K675 goes to 1.0.4".

So the section "One new limit" of the 1.0.3 notes stays as written, and [K675](k/K675.md) joins 1.0.4 ([D243](#d243-dec-29-2026-103-is-a-performance-release-104-the-bug-fix-release)).

Not decided: who builds it, and what holds for a mount that is shut out while it is cut off (a longer fence, a request per
`read()`, or older bytes for a short time). That choice touches D92 and D64 and is Mike's, after a design.

## D245 (Dec 29, 2026): releases 1.0.6 (speed on names) and 1.0.7 (error numbers and time stamps)

Mike, Dec 29, typed in the reviewer's session and relayed by the reviewer to the tech lead (not typed in the session that
records it): asked "Do you take the corrected scope for 1.0.6 and 1.0.7?", Mike answered "Yes, both". The scope is that of
[the proposal page](2026-12/release-106-107-proposal-20261229.md), in its corrected form.

- **1.0.6, speed on names, mount program only:** [K654](k/K654.md), [K608](k/K608.md), [K359](k/K359.md), and
  [K637](k/K637.md) only if it can be repaired on the client's side or with the metadata track's word. Each starts with a
  count of requests per call; one under 5 % of its call is dropped.
- **1.0.7, error numbers and time stamps as Linux gives them:** [K517](k/K517.md) with [K478](k/K478.md) (a port of
  `claude/fix-k517-2`), [K526](k/K526.md), [K412](k/K412.md) (after the choice of clock) and [K481](k/K481.md) (after 1.0.4,
  which works in the same file).

Both start after 1.0.3 is tagged and 1.0.4 has ended (changed for both, later paragraphs). The yes is for the scope, not for
starting or for who does the work.

Not decided: [K639](k/K639.md) (a release of its own, after a design and Mike's decision) and [K672](k/K672.md) (a candidate
for 1.0.7, named after the question was asked; its release stays not named).

Not in it: [K451](k/K451.md) (nothing to repair; its mounted case passed on Dec 22, the row waits for its closing) and [K439](k/K439.md), which the page left out
until the row was rewritten. It is rewritten since: a program never gets `EBUSY` there; its
release is not decided.

Changed by this: [D229](#d229-dec-28-2026-seven-client-rows-go-into-12-the-five-most-severe-client-findings-go-into-102)
put [K608](k/K608.md) into 1.2; it is now 1.0.6. [K517](k/K517.md), [K526](k/K526.md), [K478](k/K478.md),
[K481](k/K481.md) (fable, Dec 22 and 23) and [K412](k/K412.md) (D164) leave 1.2, and [K359](k/K359.md) leaves 1.3 (the user,
Dec 13). The 1.2 and 1.3 checklists still list them. The [roadmap](release-roadmap.md) calls its releases buckets, not a
sequence (D174); these two have the start condition above (for both see the later paragraphs).

Dec 29, later: Mike asked the reviewer for a work package so that Grok does 1.0.6 in parallel and independently, as 1.0.4
(relayed by the reviewer to the tech lead). **1.0.6 no longer waits for 1.0.4**: Grok works on branch `grok/106` from
1.0.3's head `b1e8ac72db`, by the brief `review-20261217/in/grok-106-brief-20261229.md` (outside Git). Grok owns
[K608](k/K608.md), [K359](k/K359.md), [K654](k/K654.md) and, for a unit test only, [K637](k/K637.md). The proposal page let both releases wait for 1.0.4 because of shared files; the
brief's file list answers that for 1.0.6 (`main.c` the operations table only, `ops.c` the rename path only). 1.0.7's start
condition stays (it falls in the next paragraph).

Dec 29, later still: 1.0.7's start condition falls too (Mike to the reviewer, relayed to the tech lead). **Astra works on
1.0.7 in parallel**, on branch `astra/107` from `b1e8ac72db`, by the brief `review-20261217/in/astra-107-brief-20261229.md`
(outside Git): [K478](k/K478.md), [K517](k/K517.md), [K526](k/K526.md), [K412](k/K412.md) and [K481](k/K481.md), in that
order. [K481](k/K481.md) is tests only until 1.0.4 has ended (`write.c`). [K412](k/K412.md) is changed only if a request
that exists today can make the member stamp both times; if not, the row stops with its options. The clock itself was chosen
on Dec 22 (the member's, K412's wave 1410), so "after the choice of clock" above no longer applies. The brief changes
`namespace.c`, `lookup.c`, `ll_run.c` and `main.c`, which `grok/106` changes too; the tech lead joins the two branches.
[K672](k/K672.md) is not in the brief.

Dec 29, after Grok's first report ([review](2026-12/grok-106-review-20261229.md)): **1.0.6 now consists of [K608](k/K608.md)
and [K637](k/K637.md)'s unit test.** K608 goes on with its allowed files widened. [K359](k/K359.md) is stopped with no code
(release not named) and [K654](k/K654.md) goes with [K639](k/K639.md), both by the reviewer's rulings on that page, relayed
by the tech lead. K637's repair is the metadata track's.

## D244 (Dec 29, 2026): release 1.0.5, RDMA performance

Mike's words of Dec 29, relayed by the reviewer (not typed in the session that records them): "place the most severe handful
of performance related defects that aren't conflicting with ongoing work, maybe it's an rdma focused release into 1.0.5".

Rows: [K646](k/K646.md), [K279](k/K279.md) (the wake-ups only; its other part keeps the 1.4 placement), [K321](k/K321.md),
[K671](k/K671.md) (what 1.0.3 leaves of [K424](k/K424.md)) and [K300](k/K300.md) (first reproduce; in or out by that). Each is measured first
and dropped if its cost is below 5 % of the call.

1.0.5 is built by Astra alone (Mike, Dec 29, relayed: "i like astra to work on it until it's finished"), on branch `astra/105`
from `v1.0.2-alpha` with K588's two commits. The measurement and `src/common/rdma.c`, `rdma_message.c` may start now, because
1.0.3 does not touch them; `read.c` (K424's rest) waits for the tag `v1.0.3-alpha`. The text for Astra is
`review-20261217/in/astra-105-brief-20261229.md`.
It may touch `rdma.c`, `rdma_message.c`, `read.c`, their headers under `include/efs/` and `tests/`. K279 is limited to the
receive poller in `rdma.c`; the client's wait is a patch file only.

Step 0's result ([review](2026-12/astra-105-step0-review-20261229.md)): no row has qualified yet.

Not in it: K339, K365, K445 (1.1); K627, K633 (cause not known); K599, K650 and the TCP part of K598 (Astra's files);
K596 (1.4, Mike's word of Dec 28); K639 (needs a design).

## D243 (Dec 29, 2026): 1.0.3 is a performance release, 1.0.4 the bug fix release

Mike's words of Dec 29, relayed by the reviewer (not typed in the session that records them): 1.0.3 is a performance release
of about five items that do not touch the files Astra works on; 1.0.4 is the bug fix release, also for items that need long
tests.

It replaces the 1.0.3 bucket of D227, D230, D233, D235, D238 and of D241's server half: those repairs are proposed for 1.0.4.
The 1.0.3 list is Mike's, typed on Dec 29 ("Yes, the new list"):

1. Reads of files a mount has to itself without the attribute request ([K668](k/K668.md), [K424](k/K424.md)'s candidate B,
   only if its stale-read test holds).
2. 1,024 remembered views (K424, candidate A).
3. Create without the first question ([K669](k/K669.md)).
4. Repeated requests in `truncate()` ([K642](k/K642.md), only those inside one request).

Dropped after [the measurement on 1.0.2](2026-12/client-calls-102-20261229.md): [K310](k/K310.md) is closed, no cost found under its
own condition (the counter's line holds 0.01 / 0.02 % of the client's samples at 32 reading threads, TCP / RDMA);
[K644](k/K644.md) stays open, below the bar (threads 1.5 to 2.6 % of `pwrite()` + `fsync()`), no release planned;
[K641](k/K641.md) (closing GETATTR 25 % of a shared read) and [K643](k/K643.md) (attributes of the parent 4.98 % of
`creat()`; its `open()` part 10 %) are not planned.

Items 3 and 4 fall out by the 5 % rule after the list was approved, and Mike is told on Dec 29: [K669](k/K669.md) (the first
request is 4.1 % of `creat()` over TCP, 2.9 % over RDMA) and [K642](k/K642.md) (`truncate()` by path has one GETATTR of four
that can go, 4.1 % / 3.5 %; `ftruncate()` none). Both stay open, no release planned. The 1.0.3 list is now K668 and K424's
1,024 remembered views.

The split, 1.0.3 for speed and 1.0.4 for repairs, is the relayed word; the list is the typed one.

Rows split off on Dec 29 and proposed for 1.0.4: [K660](k/K660.md), [K662](k/K662.md), [K663](k/K663.md) (its errno and
`fstat()` items) and [K664](k/K664.md).

## D242 (Dec 29, 2026): 1.0.2 is released with K461 as a stated known problem

The user, typed in the tech lead's session, answering "Release 1.0.2 with K461 listed as a known problem?": "Yes, list it".
The release of K461's repair was not part of the answer.

## D241 (Dec 28, 2026): K631's client repair goes into 1.0.2, its server repair into 1.0.3

Later: D243. The 1.0.3 bucket named here is now proposed 1.0.4.

The user, typed in the tech lead's session, answering the tech lead's question: "do as you recommend".

[K631](k/K631.md): the client repair (no stored zeros from a "no row" answer) is 1.0.2 work; the server repair (a member does
not answer reads from an image it is importing) is 1.0.3 work.

## D240 (Dec 28, 2026): K615 to K623 go to the metadata track, 1.2 at the earliest

The user, typed in the tech lead's session: "K615 to K623 go to the metadata track, 1.2 at the earliest."

[K615](k/K615.md), [K616](k/K616.md), [K617](k/K617.md), [K618](k/K618.md), [K619](k/K619.md), [K620](k/K620.md),
[K621](k/K621.md), [K622](k/K622.md) and [K623](k/K623.md). No work starts on these rows by this decision; it can be changed
later.

## D239 (Dec 28, 2026): the standalone start of the metadata servers lands first and separately

The user, typed in the tech lead's session: "Yes, the standalone start of the metadata servers (D173) lands first and
separately, built by Astra. This changes D231."

- [D173](#d173--the-metadata-cluster-is-to-be-startable-without-fuse-and-fragment-storage-with-the-code-organized-that-way-user-dec-21)
  leaves C3 (the fragment redesign) and does not wait for it.
- From fable's order to Astra, not the user's words: Astra builds it in the four pieces of its extraction page on
  `astra/meta-base`; each piece goes to fable for the check and the tech lead merges; the seed code follows pieces 1 to 3.
- Numbers as assigned: protocol 31, `IDENT_VERSION` 18, error -39, message 251 and refusal code 6, lane kind 70, query
  cache format 8.
- 1.0.2 is not touched.

## D238 (Dec 28, 2026): four repairs go into 1.0.3

Later: D243. The 1.0.3 bucket named here is now proposed 1.0.4.

The user, typed in the tech lead's session, asked "Should I put the repairs for K625, K626, the growing `fallocate()` and K629
into 1.0.3?": "Yes, put K625, K626, the fallocate() repair and K629 into 1.0.3."

- 1.0.3 work: [K625](k/K625.md), [K626](k/K626.md), [K629](k/K629.md), and the 8 s limit of a growing `fallocate()` while
  the servers do not answer (left out of [K510](k/K510.md) on purpose, kept under [K541](k/K541.md), which D233 already has
  in 1.0.3).
- 1.0.2 has the four as known problems.
- [K627](k/K627.md) and [K628](k/K628.md) are not part of it: K628's cure comes with [K121](k/K121.md) in 1.0.2; K627's
  release is open.

## D237 (Dec 28, 2026): K365 moves from 1.0.2 to 1.1

The user, typed in the tech lead's session, asked "Move K365 (faster writes in small pieces) from 1.0.2 to 1.1?": "Move to
1.1". It changes D229 for [K365](k/K365.md) only; [K401](k/K401.md), [K265](k/K265.md), [K602](k/K602.md) and
[K603](k/K603.md) stay in 1.0.2.

## D236 (Dec 28, 2026): K121's data loss is repaired in 1.0.2

The user, typed in the tech lead's session, asked "Should the repair for this data loss (K121) go into 1.0.2?": "Yes, into
1.0.2". It goes with [D53](#d53--k121-and-k126-do-not-break-posix-close-the-remaining-window-user-nov-12): the window is to
be closed.

- [K121](k/K121.md) is OPEN again and is 1.0.2 work: after a `truncate()` that returned an error, a later `pwrite()` and
  `fsync()` can succeed and the bytes be gone.

## D235 (Dec 28, 2026): K614's repair goes into 1.0.3

Later: D243. The 1.0.3 bucket named here is now proposed 1.0.4.

The user, typed in the tech lead's session: "Yes, put the K614 repair into 1.0.3."

- [K614](k/K614.md) is 1.0.3 work. It still owes a red with the second signal first, then the repair.

## D234 (Dec 28, 2026): Claude work unrelated to 1.0.2 is wound down

The user, typed in the tech lead's session: "wind down all work unrelated to 1.0.2". Typed to fable, by its report: "wind
down is only for claude work that's unrelated to 1.0.2", so Astra's and Grok's work goes on.

Paused states. Nothing is dropped and no release of these pieces changes:

- Landing 3b: `claude/landing-3b` `f77f63a34bff`. Its page at `c6a76c4c76` (on `claude/client-roundtrips`,
  `k261-k331-land3b-speed-design-20261228.md`): static pass 152 of 152; `test` 940 and `test-slow` 21 without a failure
  (2 NOTRUN in `test`); `test-long`, asan and tsan NOTRUN; no speed cell.
- C3: `claude/c3-land-prep-2` `12c363aeb097`.
- K424: `claude/k424-check` `5bca58344ec9`; the series was cut at round 3, no verdict (by the tech lead).
- K585: `claude/k585-join` `9cc91a9799db` (code `5be87a3a09`; page
  `docs/status/2026-12/k585-silent-holders-20261228.md` there, not merged): stopped Dec 28, not finished, not to be landed as it
  is. The mounted arm with silent holders fails (`fsync()` `EIO` after 30 s) 4 of 5 rounds plain and 3 of 6 on a tree with
  trace lines, both at `7e69364533`; the second reader's finding (an answering member can be read as nobody there; by reading)
  is not repaired.

## D233 (Dec 28, 2026): the fourteen repairs go into 1.0.3, K506 into 1.1, and K527 leaves 1.0.2

Later: D243. The 1.0.3 bucket named here is now proposed 1.0.4.

The user, typed in the tech lead's session: "1: yes, the 14 repairs go into 1.0.3. 2: K506 goes to 1.1. 3: yes, drop K527 from
1.0.2."

- The fourteen rows of D232 are 1.0.3 work: [K522](k/K522.md), [K535](k/K535.md), [K536](k/K536.md), [K541](k/K541.md),
  [K578](k/K578.md), [K579](k/K579.md), [K580](k/K580.md), [K583](k/K583.md), [K585](k/K585.md), [K587](k/K587.md),
  [K588](k/K588.md), [K589](k/K589.md), [K590](k/K590.md) and [K591](k/K591.md).
- [K506](k/K506.md) goes to 1.1, a design first: it changes the stored format, which 1.1's new layout does anyway.
- [K527](k/K527.md) leaves 1.0.2, where D211 had put it. Its row stays 1.2, with the owed run on two computers.

## D232 (Dec 28, 2026): fourteen errors are not repaired in 1.0.2

The user, typed in the tech lead's session, asked "Should 1.0.2 fix these 14 errors too (the 13 from before, plus K522)?",
answered "No, later". The fourteen: [K522](k/K522.md), [K535](k/K535.md), [K536](k/K536.md), [K541](k/K541.md),
[K578](k/K578.md), [K579](k/K579.md), [K580](k/K580.md), [K583](k/K583.md), [K585](k/K585.md), [K587](k/K587.md),
[K588](k/K588.md), [K589](k/K589.md), [K590](k/K590.md) and [K591](k/K591.md). Which later release is not decided. The repairs
exist on branches and are kept; each row names its branch. This answers questions A and B1 of the bucket page
(`claude/bucket-k578-k591`); K506 (B2), K527 (B3), K129 and C stay open.

Dec 28: its 14 rows went into 1.0.3 by D233.

## D231 (Dec 28, 2026): the metadata database isolation work is handed to Astra

The user, typed in fable's session and relayed by fable: "i want to handover the matadata database isolation work to astra.
stop the ongoing work and produce a handover summary with instructons for astra to continue". It changes
[D197](#d197-dec-23-2026-astra-does-discovery-and-measurement-for-future-features-no-verify-work) for this track only.
Landing 2 (D184 P2 and P3, `b268fe138a74`) does not land with landing 3. The user, in fable's session, relayed: first "yes
land it", and minutes later "ok, so we dont land it....... astra takes over the local branch"; the second counts. Astra brings
`b268fe138a74` onto devel as its first piece through the usual check. K261 and K331 (D226) go in without it, as
`claude/landing-3b` on devel. [K601](k/K601.md) and the 1.0.2 store repairs are not handed over.

**Addendum (Dec 28).** The user, relayed by fable: "Yes, that track", to "Put the six new metadata rows on the metadata database
track, repaired once the store is filled?" Five became rows ([K609](k/K609.md) to [K613](k/K613.md)); the sixth, the image
export, is a line on [K354](k/K354.md). D173 stays in C3 and lands with it, by us; the user was told this and did not ask for it
to be pulled out. (Changed by D239.)

## D230 (Dec 28, 2026): K601's repair goes into 1.0.3

Later: D243. The 1.0.3 bucket named here is now proposed 1.0.4.

The user, typed in the tech lead's session: "Yes, put the K601 repair into 1.0.3". So [K601](k/K601.md) is 1.0.3 work, the
sixth item beside D227's. The tech lead had recommended 1.0.2; the user's decision stands.

## D229 (Dec 28, 2026): seven client rows go into 1.2; the five most severe client findings go into 1.0.2

The user, in the "fable questions" session: "Yes, 1.2" to "Put the seven new client rows into 1.2, with measurement first?",
and then "i want all 5 fixed in 1.0.2" to the five most severe client findings: [K401](k/K401.md), [K365](k/K365.md),
[K602](k/K602.md), [K265](k/K265.md) and [K603](k/K603.md). So those five are 1.0.2, and D211's list grows by them;
[K604](k/K604.md) to [K608](k/K608.md) are 1.2 client, measurement first. K401's part A and K265's demand fix are already in
local devel with landing 1 and are carried over to 1.0.2.

Dec 28: K365 went to 1.1 by D237.

## D228 (Dec 28, 2026): K594, K595 and K598 go into 1.0.2

The user, typed in the tech lead's session: "i want these in 1.0.2 / Three whole copies per write over RDMA Yes K598, 1.1 /
Outgoing RDMA payloads are always copied (direct send disabled) Yes K594 / TCP client waits for each server's socket in turn,
up to 100 ms each Yes K595 / start working on them with new workers".

So [K594](k/K594.md), [K595](k/K595.md) and [K598](k/K598.md) are 1.0.2 work, and D211's list grows by these three. For them
this replaces what the user had said earlier the same day through fable: K598 in 1.1, K595 in 1.1 or 1.2, and K594's copies to
be asked again. K596, K597 and K599 are unchanged. No speed gain is claimed.

## D227 (Dec 28, 2026): what of 1.0.2 has not started moves to 1.0.3

Later: D243. The 1.0.3 bucket named here is now proposed 1.0.4.

The user, typed in the tech lead's session: "Yes, move K567, K550, K547's rule, K584's two small parts and K593's two parts to
1.0.3, after 1.0.2 and beside 1.1." Before it, in the "fable questions" session: "i want items of 1.0.2 that have not started
yet, be moved to 1.0.3", and to the list that followed: "do as Proposed for 1.0.3 (no repair code yet)". So 1.0.3 comes after
1.0.2 and beside 1.1. The five:

- [K567](k/K567.md) (changes the release named in D218, not its rest);
- [K550](k/K550.md) (changes D211);
- [K547](k/K547.md)'s rule for grant 0 (changes D211); what stays in 1.0.2 of K547 is only the refusal of a sessionless
  `ACTIVATE_LANE`;
- [K593](k/K593.md)'s parts c1 and c5;
- [K584](k/K584.md)'s two small parts: errno and offset in the message of a read error at the Raft log's open, and a failed
  `fstat()` there taken for a new log.

Not decided: the release of [K506](k/K506.md) and [K527](k/K527.md).

## D225 (Dec 28, 2026): the K386 limit of D159 also stands for 1.0.1

The user was asked whether the limit of Dec 18 (D159: a slow tail of many writers on one range, "no call fails") stands for 1.0.1, although a
`write()` can fail there with `EIO` after 30 seconds. Answer: "yes, the Dec 18 K386 limit stands for 1.0.1." The release notes of
1.0.1 name the error. D159's order stands: the repair is 1.1 work ([K386](k/K386.md)).

## D224 (Dec 28, 2026): 1.0.1 is released with the known problems in its notes; repairs go on in 1.0.2

The user was asked whether to release 1.0.1 now with the known problems in the notes, or to repair first and do a whole new final run.
Answer: "1:yes, because we continue working on 1.0.2 and keep fixing known problems". That is the first of the two. The final run at `e94194048dd9` did not
pass as a whole: every part ran, parts 4 and 7c are red ([gate run](2026-12/gate101-final-run-20261225.md)), and what they showed
stands in the [release notes](../release-notes/alpha-1.0.1.md) as known limits. It is no pass of these parts and no rule for a later release.

Not answered with it: whether D159, the [K386](k/K386.md) limit, stands now that one `write()` was seen to return `EIO` after 30 s. The notes of 1.0.1 say so.

D223 (the fragment layout of 1.1) follows with its code.

## D222 (Dec 27, 2026): the K584 repair joins 1.0.1; K583 and K585 are known limits; the whole final run starts over

The user, asked whether the 1.0.1 tag waits for the K584 repair: "Yes, repair first". On the finished repair: "Yes, merge
e94194048dd9 into local devel for 1.0.1 and start the whole final run. K543 entry: yes." Before that they were shown the
release-notes entries of K584 (fixed), K583 and K585 (known limits, no repair in 1.0.1). Which release repairs K583 and
K585 is open. The run at `f5568dc35f30` is withdrawn; the K543 repair is named in the notes' fixed list.

## D221 (Dec 26, 2026): the K580 repair joins 1.0.1; the whole final run starts over

The user: "yes, add f5568dc35f30 to local devel for 1.0.1 and start the whole final run over." K580: a server that is refused memory at one
moment can apply a metadata change twice. The repair is one line with its test. Nothing of the unfinished run at `24adeffd6e5c` is carried
over, and nothing more joins 1.0.1.

## D220 (Dec 26, 2026): local branch release/1.0.2; devel takes 1.1

The user: "yes, create the local branch release/1.0.2, devel takes 1.1." Work for 1.0.2 lands on that branch and is merged forward into devel.

## D219 (Dec 26, 2026): 1.0.2 takes over the stores of 1.0.1 servers

The user: "yes, 1.0.2 takes over 1.0.1 stores." The rule against compatibility work is lifted for this one step only.

## D218 (Dec 25, 2026): the repair of the client that never ends joins 1.0.1; the refused start after a power loss is a known limit

The user: "K566: yes, repair in 1.0.1. K567: known limit in 1.0.1, repair in 1.0.2." The repair of [K566](k/K566.md) (an `efs-fuse` process that
stays after its unmount) moves the tested head, so every part of the final gate run is run again. [K567](k/K567.md) (a server refuses to
start because its metadata store is ahead of its own log) stands in 1.0.1's known limits.

## D217 (Dec 25, 2026): the power-loss repair joins 1.0.1; its rarer second case is 1.0.2 work

Asked whether the power-loss repair may go into 1.0.1 with the rarer second case left for 1.0.2, the user: "Yes, into 1.0.1". The
repair of [K562](k/K562.md) (the Raft log is cut before the metadata rows it covers are on the drive) lands before the final gate
run. [K563](k/K563.md) (an image offered to a server that has applied past it, and the start that does not check) is 1.0.2 work and
stands in 1.0.1's known limits.

## D216 (Dec 24, 2026): K510 and K395 are known limits in the final gate run of 1.0.1

The user: "K510 and K395: yes, accept as known limits." In the `K387C` cell (parts 10a and 7c) a red in exactly the shape of
[K510](k/K510.md) or [K395](k/K395.md) is named, is not counted as a pass and does not stop the run; any other failure, a longer wait or
more than four failed calls in a run does. The rule is in the header of `scripts/evidence/gate101/k510_judge.py`. Both are to be
repaired in 1.0.2.

## D215 (Dec 24, 2026): the client crash repair joins 1.0.1

The user: "K561: yes, into 1.0.1." The repair of [K561](k/K561.md) (the client ends with SIGSEGV when a late chunk map answer is refused
during a flush) lands together with those of [K558](k/K558.md) and [K560](k/K560.md).

## D214 (Dec 24, 2026): the stale-read repair joins 1.0.1 if it is ready in time

The user: "Yes, if ready", to the question whether the repair of [K560](k/K560.md) (`read()` can return old bytes after another client's
in-place rewrite) goes into 1.0.1 as well. It joins if it has passed review when [K558](k/K558.md)'s repair has. If not, 1.0.1 does not
wait and its notes get a line.

## D213 (Dec 24, 2026): the K475 stall and K558 are repaired in 1.0.1 before the final gate run

The user: "Both repairs first: the K475 stall repair and the K558 fsync() repair go into 1.0.1 before the final gate run." The stall repair
([K475](k/K475.md)) is merged at fc76d414e1eb. After [K558](k/K558.md)'s repair every gate part that builds the product runs again; part 10a accepts no
known failure.

## D212 (Dec 24, 2026): the startup line for stores damaged by K543 enters 1.0.1

The user: "Yes, into 1.0.1". A server whose store carries [K543](k/K543.md)'s damage says so at its start. The line repairs nothing.

## D211 (Dec 24, 2026): a 1.0.2 release; K507 is fixed there, without a warning in the 1.0.1 notes

The user: "Yes to a 1.0.2 release with K543's open parts, K507, K550, K531, K527 and K490, with a design for K506 first. K507 is
fixed in 1.0.2; 1.0.1's notes keep no warning." So after 1.0.1 there is a 1.0.2 with [K543](k/K543.md)'s open parts
([K545](k/K545.md) to [K549](k/K549.md)), [K507](k/K507.md), [K550](k/K550.md), [K531](k/K531.md), [K527](k/K527.md) and
[K490](k/K490.md); [K506](k/K506.md) gets a design first. This replaces D209 for K507: the fix is 1.0.2 work and the 1.0.1 notes
get no K507 line. 1.0.1 stays frozen (D198), its gate has the hosts first, and nothing of 1.0.2 lands on devel before the cut.
Plan: [alpha-1.0.2-plan-20261224.md](2026-12/alpha-1.0.2-plan-20261224.md).

Dec 28: K527 left 1.0.2 and K506 went to 1.1 by D233.

## D210 (Dec 24, 2026): the final gate run is without parts 10b and 10c

The user: "Yes, drop gate parts 10b and 10c". The 1.0.1 final run has no part 10b (the project's own runs) and no part 10c
(the six- and nine-member suites); no trial of either is owed. The release is gated with three members, and its notes say so.

## D209 (Dec 24, 2026; replaced the same day by D211): K507 goes to 1.2, with a warning in the 1.0.1 notes

The user: "Yes, leave K507 for 1.2 with a warning in 1.0.1's notes". The [K507](k/K507.md) fix stays out of 1.0.1; its notes
get a line: a server with a damaged metadata block may stop, again at every start, or go on and differ from the others; stop
that server.

## D208 (Dec 24, 2026): the K543 repair enters 1.0.1

The user: "Yes, into 1.0.1", to the question whether the [K543](k/K543.md) repair enters the frozen release once its last two
tests pass. They passed; the repair is merged at 6e0485a101bd. It prevents new damage and heals nothing already damaged. The
startup line for damaged stores is a separate question. No K543 warning is added to the 1.0 notes afterwards (the user's word,
relayed by the reviewer, Dec 24); what an operator must know goes into the 1.0.1 notes entry.

## D207 (Dec 24, 2026): K531 and K527 stay out of 1.0.1

The user: "Yes, leave both out", to the question whether the [K531](k/K531.md) and [K527](k/K527.md) repairs stay out of 1.0.1 and
both problems are described in its notes. This ends D201's condition for K531. Both repairs are 1.2 work.

## D206 (Dec 24, 2026): merges into local devel on fable's go

The user, typed in the coordinator's session: "Yes, always", to the question "May I merge what fable approves into local devel without asking you each time, starting with K520?"

The coordinator's reading of the limits, not the user's words: local devel only, at a commit that has fable's go. Pushes, deletions, installs, the tag and questions of scope (what enters a frozen release) stay with the user.

## D205 (Dec 23, 2026): K512 goes to 1.2, with a line in the 1.0.1 notes

The user, typed in the coordinator's session: "yes for both", with a list of two questions. This one: "move K512 to 1.2, with a line in the 1.0.1 notes instead of a fix?" The other: publish the [K531](k/K531.md) warning on the v1.0.0-alpha release page, with the wording of L104 (D204).

## D204 (Dec 23, 2026): users of 1.0 are warned about K531

The user, typed in the coordinator's session: "yes to all", with a list of three questions. This one: "add a K531 warning to the published 1.0 notes? The bug has now been shown on 1.0". The coordinator and fable had recommended no separate warning. The text is L104 of the [1.0 notes](../release-notes/alpha-1.0.md); it is published only after the user has seen it. [D190](#d190-dec-23-2026-the-10-warning-is-not-published-the-defects-are-fixed) stays as it is for the other points.

## D203 (Dec 23, 2026): K501's smaller fix goes into 1.0.1

The user, typed in the coordinator's session: "yes to all four", with a list of four items. This one: "Smaller K501 fix in 1.0.1." The rest is [K527](k/K527.md), 1.2, with a line in the notes ([D200](#d200-dec-23-2026-101-ships-with-the-narrow-window-that-k501s-fix-leaves-and-its-notes-say-so)).

## D202 (Dec 23, 2026): K489 moves to 1.2

The user, typed in the coordinator's session: "yes to all four", with a list of four items. This one: "Move K489 to 1.2." 1.0.1 gets a line in its notes with the measured times; [K489](k/K489.md) with [K536](k/K536.md) is the first client piece of 1.2.

## D201 (Dec 23, 2026): the bounded fix for K531 goes into 1.0.1

The user, typed in the coordinator's session: "yes to all four", with a list of four items. This one: "K531 fix into 1.0.1." The question named the condition: it lands only if its remaining tests pass; otherwise 1.0.1 gets a line in the notes and the user is told. A second way into the same state stays for 1.2 ([K531](k/K531.md)). Whether users of 1.0 are warned is a question of its own, asked after a run on a 1.0 build.

## D200 (Dec 23, 2026): 1.0.1 ships with the narrow window that K501's fix leaves, and its notes say so

The user, typed in the coordinator's session: "Yes, note it", to the question "Ship 1.0.1 with this gap, and describe it in the release notes?" The gap is [K527](k/K527.md): older bytes of one mount over another mount's newer saved bytes, only with two uploads of the same 128 KiB part under way. Not seen on a mount; the released 1.0 has the wider form. The full fix is 1.2.

## D199 (Dec 23, 2026): a refused file unlock is fixed in 1.0.1 if the change is small

The user, typed in the coordinator's session: "yes for 1 and 2 below", with the question "add the file unlock fix (K520) to 1.0.1 if it turns out small?" It is the one exception to [D198](#d198-dec-23-2026-the-scope-of-alpha-101-is-frozen). Small, as asked: the change stays within one function and its mounted cell is green; no message and no stored record changes. Otherwise [K520](k/K520.md) goes to 1.2 and 1.0.1 gets a line in its notes.

## D198 (Dec 23, 2026): the scope of alpha 1.0.1 is frozen

The user, typed in fable's session and passed on by fable: "i like to freeze alpha 1.0.1 and work towards finishing all currently ongoing tasks to it and then start gating that release". In 1.0.1 is what is on devel for it and what had a session and a branch working toward it on Dec 23. A new finding gets a row and a later release, or a line in the notes; one that loses data goes to the user as a question. Hosts, landing places and reviews go to 1.0.1 first. The list, the order and the gate: [page](2026-12/alpha-1.0.1-freeze-20261223.md). The tag, the push and the wording of the notes stay the user's.

## D197 (Dec 23, 2026): Astra does discovery and measurement for future features, no verify work

The user, typed in fable's session and passed on by fable: "make sure astra has handed over the verify work. it seems its always running into these safety issues. find for astra lots more discovery and measurement work for future features, that aren't already under development". It replaces [D193](#d193-dec-23-2026-astra-does-verify-work-again-and-only-that). All open verify work is with the coordinator's sessions. Astra gets nine tasks from fable (stock devel, no source change, no defect work): the io_uring inventory, ior by member count, the cost of one file per fragment, mdtest on a mount, the same shapes on other file systems, TCP beside RDMA, the client's cost per mount, where the code assumes three fragments, and tracing formats. Its performance holds come after the landing gates of 1.0.1.

## D196 (Dec 23, 2026): K508 is fixed in 1.0.1

The user, typed in the coordinator's session: "Yes, fix in 1.0.1", to the question whether [K508](k/K508.md) (zeros over another mount's saved bytes) is fixed in 1.0.1 instead of 1.2. It replaces [D194](#d194-dec-23-2026-k508-moves-to-12). The new facts: it happens on plain builds with a really full disk and a stalled server while a mount is stopped, on the released 1.0 too, and the bytes cannot be recovered. The fix has two parts: nothing is put back or stored after the stop's discard, and a cut whole image never goes out unconditionally. It lands after [K500](k/K500.md) and before [K501](k/K501.md), which builds on it. 1.0.1 is not cut without it.

## D195 (Dec 23, 2026): a save asks a busy server once more, then accepts two copies

The user, typed in the coordinator's session: "yes & yes", the second yes to the question whether a save should ask a busy server once more and then accept two copies until the third is rebuilt ([K509](k/K509.md), form C). It holds where one server acknowledged, one answers BUSY, one does not answer and another is free. The busy server is asked again on the same ticket; on a second BUSY its slot moves to the free one. If the second question gets no answer the call ends in EIO as today. 1.2.

## D194 (Dec 23, 2026): K508 moves to 1.2

The user, typed in the coordinator's session: "yes, move to 1.2", after the coordinator's report that [K508](k/K508.md) (zeros over another mount's bytes after a given-up write) looks unlikely in normal use. It no longer holds 1.0.1; it stays a defect to be fixed. Two source questions are still being answered; if one shows a real event that leads there, it is put to the user again before 1.0.1 is cut. The second is a yes by source (wave 1782): [K501](k/K501.md)'s planned give-up would lead there as designed. K501 does not land without the proof that it does not; the user is asked whether K508 stays in 1.2 on that condition.

## D193 (Dec 23, 2026): Astra does verify work again, and only that

The user, typed in fable's session and passed on by fable: "yes, verify work for astra, astra is started, it will pick up the work once it's in the efs tracker. lets make sure, we aren't blocking testing by blocking 4 nodes for medium orcd clusters, that we may not need at this moment", then "maybe the tracker needs some fine tuning around hosts... medium clusters we only need sometimes". It lifts [D185](#d185--astra-is-wound-down-the-tech-lead-builds-the-client-improvements-and-extracts-the-metadata-database-user-dec-22) for verify work; the client and metadata work stays with the tech lead.

Terms, by fable and the coordinator: devel as it is, no source change, one page per row on a branch, the state of a row is set by the coordinator, no exclusive hold on a host the 1.0.1 lists use. Amended Dec 23 (wave 1811): the user, typed in fable's session and passed on by fable: "migrate over to tech lead since astra is saftey blocked". The tasks whose workers were stopped ([K5](k/K005.md), [K224](k/K224.md) and the slow-leader comparison of [K341](k/K341.md)) are done by the coordinator's sessions; Astra's running lanes stay. The queue: [K20](k/K020.md); [K341](k/K341.md), [K367](k/K367.md) and [K369](k/K369.md) by one series; [K5](k/K005.md); [K224](k/K224.md); the wiring of [K31](k/K031.md)'s cell into a suite.

## D192 (Dec 23, 2026): the metadata rows are regrouped into 1.4 and a new 1.5

The user, typed in fable's session and passed on by fable. Asked: "Do you want the metadata items regrouped into 1.4 and a new 1.5 as proposed?" Answer: "yes regroup". It follows [D184](#d184--the-metadata-database-runs-by-itself-first-then-it-is-filled-then-optimized-user-dec-22).

- **1.4**, the metadata database by itself, filled and measured: [K354](k/K354.md), [K361](k/K361.md) (from 1.1), [K275](k/K275.md), [K276](k/K276.md), [K279](k/K279.md), [K334](k/K334.md), [K357](k/K357.md) (from 1.3).
- **1.5**, new, optimising the full metadata store after the fill: [K360](k/K360.md), [K362](k/K362.md), [K364](k/K364.md), [K368](k/K368.md) (from 1.1), [K463](k/K463.md), [K244](k/K244.md).

The fill to 2^32 items per node is therefore 1.4, not 1.1. The answer covers no other row. Older texts on these rows name the earlier release.

## D191 (Dec 23, 2026): an early 1.0.1 with the fixes of the 1.0 defects

The user, typed in the coordinator's session: "Yes: 1.0 defect fixes: an early 1.0.1". It is cut from devel once the points of
[the page of Dec 23](2026-12/alpha-1.0-warning-fixes-20261223.md) are on it and does not wait for the rest of 1.2. The coordinator's working
rule, recommended by fable too and not part of the user's words: 1.0.1 opens a cluster made by 1.0. So C1b (D166), D173 and
[K506](k/K506.md), which refuse a 1.0 store, land after the cut. Devel `a3cb44c19` opens a 1.0 cluster's stores after a full stop (session K395, fcstor003, TCP, claude/compat-101 b88daa02b): 8,051 to 20,052 old entries compared, no difference; after `kill -9` of all servers under load 4,559 and 4,930 calls whose `fsync()` had returned 0, none lost; a half-received 1.0 group image does not stop the start. The two builds do not run in one cluster: a member asks for the group image without end. fable, Dec 23: enough as the working basis, with its limits (one host, TCP, no power loss or host failure). Two conditions of the cut, on the head that becomes 1.0.1, because [K475](k/K475.md) and [K398](k/K398.md) still change messages: (a) the take-over once more on distinct hosts and over hardware RDMA; (b) a 1.0 mount on a 1.0.1 server, the reverse, and a 1.0 server among 1.0.1 members are each refused at the declaration, nothing written. The texts first written here were wrong; as run on devel (`5b909410181d`, Dec 23): the server's log names both protocol numbers but not the peer's address; a mount against servers that are all the other version, released 1.0 and 1.0.1 alike, says only `Could not discover cluster from any bootstrap node` (K523, 1.2; with K398 a 1.0.1 mount also says why), so the notes of 1.0.1 quote that line and say that the server's log has the reason ([page](2026-12/compat-1.0-to-1.0.1-20261223.md), [draft notes](../release-notes/alpha-1.0.1.md)). For the notes of 1.0.1: after a crash the operator fences the dead mount's session first; never both builds in one cluster; `statvfs()` free space can differ on the same data ([K443](k/K443.md)); going back to 1.0 is no promise.

## D190 (Dec 23, 2026): the 1.0 warning is not published; the defects are fixed

The user, relayed by fable: "we dont publish this, tech lead needs to start a session to fix it". The text for the release page v1.0.0-alpha
stays in the repository's release notes only. Points, rows and what each lacks: [the page of Dec 23](2026-12/alpha-1.0-warning-fixes-20261223.md).

## D189 (Dec 23, 2026): a defect that shows as a rate is VERIFIED only on a count

fable, after [K262](k/K262.md) was found violated in 13 of 60 runs although VERIFIED on 0 of 6: a row whose defect shows only in a part of the runs is VERIFIED only on a count that would have shown the old rate with 95 % certainty, and the row states that count. In a merge gate such a test is compared with the base, not passed or ignored: same host, alternating, 30 runs each, the count on the row. The VERIFIED blocking rows of this kind are being listed with their run counts.

fable, the same day: a unit counts in place of the series when (a) it forces the interleaving in the production function, and a stub holds what production holds there; (b) it is red on the commit before the fix and green after, both shown; (c) the row says "mechanism M proven by unit U; the symptom's rate was X before, N clean runs after". The unit closes the mechanism, not the symptom: such a row is "VERIFIED (mechanism)". A row with neither owes its count, with the number of runs. Only a failure reopens a row.

## D188 (Dec 22, 2026): small unsaved changes are written out after about 30 seconds, as Linux does

The user, typed in the coordinator's session as the answer to "Should EFS save small unsaved changes after about 30 seconds, as Linux does?": "Yes, like Linux". This changes the behaviour described under D28: a mount writes dirty data out by time as well, not only on `fsync()`, `close()`, a complete part, memory shortage or another mount's look. What D28 guarantees stays: only a successful `fsync()` protects a write against the death of the client. Row [K477](k/K477.md), 1.2, behind the [K474](k/K474.md) fix.

## D187 (Dec 22, 2026): fcstor010 may be used again

The user, typed in the coordinator's session as the answer to "Can we use fcstor010 again?": "Yes, use it again". The coordinator's order to keep off that host ends. It is a server host only, with no mounts, and is taken through the tracker like any other. The question named three leftovers of the [K458](k/K458.md) test that its session may remove there: `/data1/10/k458t/store`, `/tmp/efs/bin/k458/efsd` and `/tmp/efs/logs/k458d.log`. Every other deletion on the host needs a yes of its own.

## D186 (Dec 22, 2026): network rules on efs4 for the K234 test

The user allows tc/netem on the loopback interface (lo) of efs4, for the [K234](k/K234.md) test only, with the rule removed on every exit of its script. The user's words, in the coordinator's session: "Yes, all three", as the answer to a question that named this permission (L) and two merges. Runs had already been made there without permission; the user had been told so before the answer. Every other network rule on efs4 needs a new yes; D149 stays as it is for the hosts it names.

## D185 — Astra is wound down; the tech lead builds the client improvements and extracts the metadata database (user, Dec 22)

The user, Dec 22, to fable, passed on to the coordinator: "we need to wind down astra. i need he tech lead to take over building the client improvements and extraction of metadata database".

fable's reading and steps, marked as such:

- Astra gets no new work. Runs already started (the K264 pairs of 30 s, the ASan sweep on fcstor006, the M2 repeat) finish and report; the rest is withdrawn. A final hand-over names each worker's outputs, everything not on devel with its hash and every kept path on the hosts. Nothing is deleted; kept paths wait for the user, by exact path.
- Metadata track (D173, [D184](#d184--the-metadata-database-runs-by-itself-first-then-it-is-filled-then-optimized-user-dec-22)): the standalone start, then the seed operation, the 64-bit census and [K352](k/K352.md); the fills too.
- Client track (D161, D166): payload-only 64 KiB fragments with the header in the file name, the smaller checksum, and the [K462](k/K462.md) placement fix that belongs with the layout.
- Measurements that Astra did become work of the tech lead's sessions. This replaces D183's division of work.

## D184 — The metadata database runs by itself first, then it is filled, then optimized (user, Dec 22)

The user, Dec 22, to fable, passed on to the coordinator, on whether the 2^32 planning figures become gates: "i think we first need to extract the database so it can run by itself and then we can optimized it that includes checking wehtehr it can handle 2^32 elements. in fact, optimzing it and profiling we should do when it's really full".

fable's reading, marked as such:

- Dec 28 ([D231](#d231-dec-28-2026-the-metadata-database-isolation-work-is-handed-to-astra)): the isolation work is held by Astra; its first piece is `b268fe138a74` (P2 and P3) onto devel.
- Order of the metadata track: the standalone start (D173), then filling the store up to 2^32 items per node (D178), then profiling and optimizing the full store.
- The figures in section 6 of the [metadata database design](2026-12/metadata-database-design-20261222.md) stay planning targets, not gates.
- No metadata performance fix is chosen from runs on an empty store. [K360](k/K360.md), [K368](k/K368.md), [K362](k/K362.md) and [K463](k/K463.md) wait for the filled store. [K352](k/K352.md) does not wait: it is a correctness limit on the way to a full store.
- Defects keep their order; D173 takes the place after [K456](k/K456.md).
- Code on the way to a full store (fable, from Astra's fill plan; metadata lane, after D173, in this order): (a) a supported seed operation that binds a bulk-built store to each member's identity, Raft log and applied position, checked first on a small store by restart and by equality across the members; (b) a read-only census by group and row kind with 64-bit counts, independent of the snapshot format; (c) K352, before any image above 2^31 files. Until then only the bulk tool is calibrated, at 100 million files on one physical host.
- Tracing overhead for alpha 1.3 (K302 to K308): the user answered later the same day, at the approvals desk: "it's a goal". So at most 1% slower with the totals always on, and at most 3% with 1 call in 100 traced, are goals, not gates.

## D183 — Astra finds evidence and measures; code changes go to the tech lead (user, Dec 22)

The user, Dec 22, to fable, passed on to the coordinator: "i changed my mind, i want astra to continue finding evidence and do measurements or graphify analysis, but code changes, pass them on to tech lead."

- Astra's sessions deliver source studies, reproductions, measurements and designs; a red is delivered as a described case. Code they already have is handed over as branches or bundles with a note each: K456, D173's checkpoints, gate part 2, the sanitizer sweep; K457's is reference only.
- The metadata files Astra had reserved (D179) pass to the tech lead's sessions with the hand-over.
- fable's sorted list of all open rows by next step: [k-sort-20261222](2026-12/k-sort-20261222.md).

## D182 — A session cleans only its own earlier runs on a host; anything else needs the owner's approval by exact path (user, Dec 22)

Through the approvals desk, relayed by fable. To item 12 the user typed, verbatim: "12: yes", and added: "an agent should clean their own run, sharing a host doesn't mean sharing a run".

Tracker rule CLEAN-IN now reads: "After check-out, clean nothing that is not your own: remove only stores, mounts, logs and binaries that this same session created in an earlier run on this host. Remove nothing at release; keep and reuse source trees. Anything else is removed only on the owner's approval by exact path."

Effect: it replaces "clean earlier runs" in briefs and gate templates, and the next holder no longer removes another commit's stage directories.

## D181 — A branch is deleted once the code, evidence or decisions it holds are committed on devel (user, Dec 22)

Through the approvals desk, relayed by fable. On item 8, groups A to E (48 unmerged branches, list in `review-20261217/out/unmerged-branches-20261222.md`), the user typed, verbatim: "we delete when evidence or code or decisions related are commited to git", and to the desk's restatement: "yes, that is the general rule".

Effect: no per-branch question to the user. Until its content is on devel, a branch stays. Fable's application, marked as fable's: the branch that served a row goes in the same wave that closes the row or records its finding; a branch whose content is not on devel is never deleted to tidy up; branches of Astra, Grok, Codex and the two the user named (lucid-raman, tracker-style) are not covered. The 8F yes (17 named branches) stands as given.

## D180 — EFS follows POSIX strictly, except where Linux implements a feature less strictly; P23 is not a limit (user, Dec 22)

Through the approvals desk, relayed by fable. To item 10 (P23 of the [POSIX page](../using/alpha-1.0-posix.md), "Limitation (proposed)") the user typed, verbatim: "10: if posix is stricter than linux, then we design how linux has implemented it", and then: "efs is strictly posix compliant unless linux has implemented the related feature weaker, does that make sense?"

The rule in fable's words, marked as fable's until the user confirms the wording: EFS follows POSIX strictly; where Linux implements a feature less strictly than POSIX, EFS follows Linux. It never applies in the other direction: EFS being laxer or stricter than Linux is a defect.

Effect: P23 is not accepted as a limit; its two gaps are defects [K450](k/K450.md) (CAP_FOWNER) and [K451](k/K451.md) (export-root times), 1.2, not blocking.

## D179 — The six files reserved for Astra's four stopped workers are released (user, Dec 22)

Through the approvals desk, relayed by fable. Asked "Release the files reserved by the four stopped workers (src/client/write.c, client_internal.h, put_ticket_owner.c, src/server/handler.c, metadata_reply.h, src/server/raft_host.c)?", the user typed, verbatim: "9: yes".

Unchanged: the four workers stay stopped; their checkouts are not touched; none of their uncommitted work is taken or merged.

Ownership (fable's ruling, one owner per file at a time):

- `src/client/write.c`, `src/client/client_internal.h`, `src/client/put_ticket_owner.c`: the tech lead's, first for K403 (branch claude/k403-latch-2), then K439 and the pwrite -14 case of K446, in one fixer session; Astra's 1.1 client work (K445 admission, payload-only fragment files) codes on them only after K403 lands. K213 and the times fixes do not start in them yet.
- `src/server/handler.c`, `src/common/metadata_reply.h`, `src/server/raft_host.c`: Astra's metadata track (standalone metadata start). The tech lead's rows that need them (K126, K342, K436) wait; private never-landed diagnostics in them stay allowed.

## D178 — 2^32 items per node is a metadata-only target in alpha 1.1 (user, Dec 22)

Through the approvals desk (session "Approvals: what waits on Mike"), relayed by fable. Asked "Is 2^32 items per node a metadata-only target in 1.1?" (D166 item 10), the user typed, verbatim: "yes: Is 2^32 items per node a metadata-only target in 1.1?"

Effect (fable's reading, marked as such): the scale target is measured in 1.1 on the metadata database alone (the standalone metadata cluster of D173, no FUSE client, no fragment stores); it adds no data-path obligation to 1.1. No run is owed now; the measurement plan belongs to the metadata track after the standalone start and the M2/M3 benchmark figures. Narrows D161.

## D177 — ORCD home for small things; everything else on ORCD scratch (user, Dec 21)

Relayed by fable. The user's words, typed in fable's session: "for smallish amounts we use ~/efs/ for everything else ~/orcd/scratch/efs/"

Effect (amends D114's "source and compiling" row for fcstor):

- The ORCD home (`~`, nfs001, about 1,125k files hard limit per user) holds small things only, under `~/efs/`.
- Source trees, build trees, reference trees and other large data go under `~/orcd/scratch/efs/` (a symlink to /orcd/scratch/orcd/001/erbmi1, served by fstor004.ib). It is mounted on node9900 and fstor007 and, since Dec 22, on fcstor003-009 and fcstor011-013 (checked on each; NFS over RDMA). The user's words, Dec 22, relayed: "fcstor003-013 again have access to ~/orcd/scratch/efs that should answer a lot of questions".
- On fcstor hosts the same rule holds since Dec 22: trees, archives and large logs go under `~/orcd/scratch/efs/`, in a directory tagged with the session. Stores and mounts do not move there, and no timing is taken through it (a shared NFS file system).
- The reference tree of devel 901f874c5af7 is at `~/orcd/scratch/efs/src/901f874c5af7-ref` (read-only, with MANIFEST; copy it, check with `md5sum -c MANIFEST`, then apply the patch).

## D176 — Hosts are tagged good for I/O; efs1-3 take only work light on I/O (user, Dec 21)

Relayed by fable. The user's words, typed in fable's session, answering the full VM disks: "across fstor007, node9900, node9901 and fcstor003-015 there must be a different node available, use efs1-3 only for stuff thats not io heavy (volume and thriughput), maybe something to tag also to efs tracker hosts, whch are good for io or not".

Effect:

- The tracker gives each host `io`: 1 for fstor007, node9900, node9901, fcstor003-015, amd, intel1 and intel2; 0 for efs1-3, xefs1-6, aefs1-6, nuc, xorinox and windows. `GET /api/free?io=1` lists only I/O hosts.
- The activities performance and fill are marked I/O and are refused on a host with `io` 0.
- Work that writes volume (store fills, many-mount loops, mount loops with data, large source builds kept around) goes to an I/O host, shared by activity (D175).
- efs1-3 keep light work: netem cases with small stores, errno cells, sanitizer builds that fit. Freeing their disks is not asked for now; removal there still needs the user's yes by path.

## D175 — Hosts are shared by activity: only performance, profiling and fill work needs a host alone (user, Dec 21)

Relayed by fable. The user's words, typed in fable's session: "unless we are doing performance related work, or profiling, cluster work and compile, or tsan and things like that, this can all go in parallel even if the hosts are already used. ... it's important that agents don't disturb work, that's actually working with a running cluster. but if one agent has a cluster going to find a bug, another agent can still compile stuff on a box that's having the cluster mounted" and "maybe the efs tracker needs to have a small list of purposes for which an agent is fetching a host. i can guide what activities can go in parallel and what not".

Effect:

- The tracker keeps a list of activities that the user edits at `/ui/activity`. Today performance, profiling and fill need the host alone; cluster, build, sanitizer and inspect may share it.
- A checkout names its activity. A checkout without one holds the host alone, as before. One that needs the host alone is refused while anyone holds it.
- On a shared host an agent uses its own run directory and ports only. It never cleans, stops, unmounts or redeploys what it did not start.
- A named cluster still has one holder. Rates and latencies still come only from hosts held alone (D160).
- `.claude/coord-scripts/checkout.sh` takes the activity as an optional fifth argument.

## D174 — Alpha 1.1 to 1.4 are buckets of scope; client and metadata work run in parallel (user, Dec 21)

Relayed by fable. The user's words, typed in fable's session: "i like to do two things in parallel and i understand logically with move from alpha 1.0 -> 1.4, but at the moment for me these are just buckets. i want in parallel optimize the fuse client and metadata database."

Effect:

- The releases 1.1 to 1.4 group scope; they are not a sequence. Metadata work is not held back because its bucket is 1.4.
- Two tracks run at once: the FUSE client and data path (today's 1.1 items), and the metadata database (today's 1.4 items, starting with the standalone start of D173).
- This answers the [roadmap](release-roadmap.md)'s question whether engine work must finish before client speed work: neither waits for the other.

Not decided: which release number either track's code lands under. Landings still need the user's yes, one at a time.

## D173 — The metadata cluster is to be startable without FUSE and fragment storage, with the code organized that way (user, Dec 21)

Dec 28: D239, it lands first and separately, built by Astra.

Relayed by fable. The user's words, typed in fable's session: "you know i like to be able to start the metadata database cluster without the fuse and fragment storage, i believe if we are able to run it isiolated and even organize the oe this way, its going to be much ewasier to improve" (fable reads "oe" as "code").

Effect: starting only the metadata cluster is a supported way to run it, not a test-only path, and the code structure follows the same line. [D172](#d172--the-metadata-only-cluster-skips-storage-fencing-under-a-format-time-marker-user-dec-21)'s fencing choice stands and fits.

Not decided: which release takes the code reorganization, and whether a cluster that holds file data ever runs with separate metadata members. No implementation is started; fable queued Astra a source-only study (A14-SEAM) of the calls between metadata code and fragment storage, a narrow interface and the order of steps.

## D172 — The metadata-only cluster skips storage fencing under a format-time marker (user, Dec 21)

Relayed by fable. Question: "For the 1.4 test cluster, take my smaller change instead of Astra's redesigned fencing?" The user's answer, typed in fable's session: "Smaller change".

What it means ([fable's review](../../review-20261217/out/a14-session-fencing-review.md), section A):

- A marker written at format time says "this store never holds file data". It is checked at start and at join: a normal `efsd` refuses a marked store, and a metadata-only member refuses a normal one.
- With the marker, `server_put_session_fence` and `host_storage_fence_members` succeed without doing anything.
- `cluster_nodes.bin` moves to the member's control directory. File-data requests are refused at dispatch and at the local calls.
- `BEGIN`, `FENCE_LOC`, `ACK`, `FINISH` and the existing coordinator stay unchanged. The start path is more than a test fixture: see D173.

Not decided: [Astra's owner-driven barrier](../../review-20261217/out/a14-session-fencing.md), an input to [K402](k/K402.md)'s design; RDMA for fence traffic; a fencing journal.

## D171 — L12 to L15 are accepted alpha 1.0 limits (user, Dec 21)

Relayed by fable. Question: "Accept the four limits still marked "proposed" in the release notes (L12 to L15) as they are?" The user's answer, typed in fable's session: "Accept all four".

The four, as the release behaves: L12 `renameat2` flags are not supported; L13 `fallocate` supports only mode 0 and `FALLOC_FL_KEEP_SIZE` inside the file; L14 extended attributes exist only in `user.`; L15 `mknod` of a FIFO, socket or device fails with `EPERM`. They are P3 to P6 on the [POSIX page](../using/alpha-1.0-posix.md#known-deviations). No release is named for lifting any of them. Documents only; the tag does not move.

## D170 — Alpha 1.0 released at d6c2a095ec2a (user, Dec 21)

The tech lead asked in the release session: "Release alpha 1.0 at d6c2a095ec2a, accepting K38 and the listed exceptions?" The user typed: "Yes, release 1.0".

Shown with the question: K38 needs the user's own acceptance; G and SANA are FAIL as groups, with the red lines explained; Q3R, Q6R and Q9R rest on one valid attempt each; K283C, `rdma_memcheck` under valgrind and `test_fault_gate_list` did not run; OR counts as a pass with one 3.4 s report against 3.0 s; the published limits and known errors. The full list is section 5 of the [gate report](2026-12/release-gate-d6c2a095ec2a-20261221.md).

Effect: the [release notes](../release-notes/alpha-1.0.md) are final and the tested commit is tagged `v1.0.0-alpha`, at first in the local repository only. Not covered by this yes: a push, removal of run directories, and the merge of claude/standing-cluster-driver.

Pushes to origin, Dec 21: fable pushed the tag `v1.0.0-alpha` on the user's "yes, push", typed in fable's session; origin shows it on d6c2a095ec2a. Devel was pushed at 7a8871e31 from this checkout at 11:30 -0500, not by the tech lead or fable; who pushed it is not recorded.

## D169 — Delegated scope decisions: K260 to alpha 1.1 measured first; A11-G not in 1.1; grok-keep in git (fable under the user's delegation, Dec 21)

The user's words, typed in fable's session on Dec 21: "make changes and decide oin my behalf as you think it is most logical, comnit". Fable's decisions under it, each the user's to overturn:

- (a) [K260](k/K260.md) (sequential write() stalls in the dirty cache) moves from alpha 1.3 to alpha 1.1, measured first. D158 and D161 make 1.1 the client speed release with dd near the drive's rate as its target; K260 is on that path, and Grok's early-upload measurement (board #647) is on the same code. [K258](k/K258.md) and [K259](k/K259.md) stay 1.3: one file's fsync() delaying another file is not on 1.1's target.
- (b) A11-G, compact span payloads ([gate page](alpha-1.1-compact-span-gate.md)), is not in alpha 1.1. D166's layout (4 KiB-multiple lengths, zero fragments not stored) covers the same space goal with a smaller format change. It is reconsidered with packed containers in 1.3 if the 1.1 layout leaves space or write amplification open.
- (c) The grok-keep folder (review-20261217/out/grok-keep) is in git (30332d169, on the user's "commit").

Recorded by the tech lead in wave 1241.

## D168 — Very long tests gate beta, not alpha (user, Dec 21)

The user's words, typed in fable's session on Dec 21: "in generalt, very long testing, we will do them to gate reaching beta, including days long ior".

Effect (fable): soaks, repetition batches, fuzzing and long ior runs gate the step to beta and no alpha release. Hh ([K018](k/K018.md)'s 36-rank ior case) moves from "owed in 1.2" to the beta gate. It narrows D122's "ior runs wait until 1.1 and 1.2 are implemented": the short group Hi stays in alpha gates. Rows whose Owed line names a soak or Hh for after alpha or 1.2 (K018, K183, K198, K29, K255's natural-stall run) say "beta gate" instead; the SK and SR readings of the 1.0 gate stay as readings. Added Dec 22 (wave 1379, fable): [K113](k/K113.md)'s snapshot import at the 512 MiB window on distinct hosts over RDMA, hours per transport. The [test plan](../testing/test-plan.md)'s Beta section carries it. Recorded by the tech lead in wave 1241.

## D167 — Metadata replication investigation in alpha 1.4

Dec 20, 2026 · Mike’s release decision, recorded by Astra.

Confirmed by the user in fable's session on Dec 21: "Yes, D167 is mine". Committed in wave 1240 on the user's yes in the tech lead's session.

Move the [metadata isolation and Raft replication investigation](alpha-1.4-metadata-replication.md)
to Alpha 1.4. The proposal calls for measuring the bottleneck before deciding
whether to build a dedicated AppendEntries connection. Transport selection,
performance thresholds and any change to the default remain open. The Alpha 1.3
schedule for packed containers (D166) and [FUSE io_uring](k/K254.md) is unchanged.

## D166 — Packed containers move to alpha 1.3; 1.1 keeps one file per fragment, payload only, header in the file name, 4 KiB lengths (user, Dec 19)

Amends D124 and narrows D161. Relayed by fable, typed by the user in its session, verbatim:
- "i have a feeling i want to push this container stuff to alpha 1.3 and in 1.1 first fix the fragments as they are and optimize"; asked to confirm: "yes, i think i didn't think wel about the d124, lets move containers to 1.3".
- "that also means for 1.1 we are going to store the header data in the file name".
- "a file of 65kib becomes a fragments of 64kib and 4kib / a file of 31kib becomes a fragment of 32kib / a file of 38kib becomes fragments of 32kib and 8kib / etc... it's simply 64kib is the largest fragment"; on 2^n sizes or any 4 KiB multiple: "ok, multiples of 4kib, tell the tech lead".
- On the split rule: "i take your approach then optimixed for less write amp".

Effect:
1. Packed fragment containers (D124, the container part of K351) move to alpha 1.3, beside io_uring. D124's "build packed containers directly" no longer holds for 1.1.
2. The 1.1 layout is option 1 of Dec 13 (K351, wave 529). No record page: the file is the payload only (65,536 B for a full fragment). Identity and the 8-byte payload checksum go in the file name. A new version is a new name. An old-layout store is refused at start-up (no compatibility).
3. Fragment lengths: the bytes a fragment needs, rounded up to 4 KiB; 64 KiB is the largest of 16 lengths. The true length is in the file name or comes from metadata. An all-zero fragment is not stored (K422). The parity fragment is as long as the longest data fragment of its chunk.
4. Split rule, the mix. The wording "optimised for less write amp" is the user's; mapping it to the mix is fable's reading, and the user may correct it.
   - A chunk of up to 64 KiB is one data fragment plus an identical parity copy, on two members: one read from one member, twice the rounded length.
   - A chunk above 64 KiB and up to 128 KiB splits evenly over the two data fragments, each rounded up to 4 KiB, with parity of the same length: 68 KiB is 36+36+36 = 108 KiB.
   - Full 128 KiB chunks stay 64+64+64.
5. Space over three members, by this rule: 31 KiB file 64 KiB (today 204 KiB); 38 KiB 80 KiB; 65 KiB 36+36+36 = 108 KiB; 68 KiB 108 KiB; 128 KiB 192 KiB. (Corrected Dec 20, wave 1235: the earlier '65 KiB 64+4+64 = 132 KiB' was the first proposal's result, not item 4's even split above 64 KiB; fable's error when relaying the decision. Boundary vectors: 64 KiB 128; 64 KiB + 1 B, 65 and 68 KiB 108; 128 KiB 192, as on alpha-1.1-performance-design.md.)
6. Cost to state in the design note: with an even split the split point depends on the chunk's length, so a chunk that grows past 64 KiB, or within 64 to 128 KiB, is rewritten under a new name. That cost applies to append-heavy files.
7. 1.1 also keeps from D161: the smaller checksum, dd with 1 MiB blocks close to the drive, and the speed work Grok measured (K339 one writer, K424 readers, small-file round trips and syncs, the PUT admission lock).
8. The 1.1 design work is the design note's seven open points: callers that know generation and checksum, short fragments, the dropped bound digest, crash points, packed segments, old-layout refusal, and measurement with the real sync calls. Power loss, scrub and a real efsd were not measured for this layout.
9. Owed before the design is final (K350): on node9900 (32 KiB stripe unit) and node9901 (16 KiB), fill a store with mixed 4 KiB-multiple lengths and count stranded free extents. If stranding shows, round up to the stripe unit on that host. Done Dec 21 (wave 1242, [K350](k/K350.md)): stranding not shown, rounding cost more padding on both hosts; 1.1 keeps 4 KiB lengths with no rounding (fable's ruling, the user's to overturn).
10. Open with the user, not decided: whether the 2^32-items-per-node proof in 1.1 covers metadata items only. With one file per fragment, the data side cannot reach 2^32 items per node cheaply.

Rows: K351 (split), K350, K422.

## D165 — Grok's defects get K rows and 1.0 release-note lines; fixes go to 1.2 (user, Dec 19)

Relayed by fable, typed by the user in its session, verbatim: "ah yes, if grok has more defects, we need \"K\" if not exist yet and mention them in release notes of 1.0. the fixing goes to 1.2".

Effect: every defect Grok's workers measured gets a K row, or its figure on an existing row, with Blocks alpha no and target 1.2 (D164). Each gets one sentence in the 1.0 release-note draft, with its conditions (host, members, transport, repetitions). Wave 1177: K422, K423 and K424 opened; figures added to K339 and K263; K106's F_SETLKW line was already there (wave 1169).

Kept outside Git (wave 1181, the user: "make sure we don't loose any of this"):
- Grok's evidence: /Users/mike/git/efs-bundles/grok-evidence-20261219/. It holds board threads #600-#652 with full history, the K339 dcache_patch evidence, Mac text results and fcstor004 result files; README.md and SHA256SUMS are inside.
- The side sessions' hand-back notes: /Users/mike/git/efs-bundles/side-session-notes-20261219/.

## D164 — Rows not in work move to alpha 1.2; new findings go to 1.2; documented as limits (user, Dec 18)

Relayed by fable, typed by the user in its session, verbatim: "i need you to move stuff that's not currently worked on into 1.2, you decide where critical enough to be fixed for 1.0. after all alpha is alpha. we can document issues. as long as we know about the issues" and "and new findings go to 1.2".

Fable's test, applied by the coordinator (wave 1148) to the 77 rows with Blocks alpha yes that were not VERIFIED. A row keeps 1.0 only if (a) a call returns success while bytes or names are lost or wrong and no sentence can protect the user, or (b) it is in work now and close. Honest errors (EIO, EBUSY, a late return), speed, and forced-only or load-only rows go to 1.2, with a sentence in the release notes.

- Stay in 1.0, in work:
  - K372: the mutation red and the merge request.
  - K395: the client rule.
  - K403: the latch fix as it stands on claude/k403-latch-2, after tsan and asan. The once-per-description change and the path map's findings go to 1.2.
  - K387, cut to one cause: a member's EFS_ERR_IO at PREPARE or flush is not final, and is resolved or retried inside the 30 s budget. The rest goes to 1.2, and K387 becomes Blocks alpha no once that change is in.
  - The in-work cells: K205 (the loaded run), K106 (the lock guards), K062 and K042 (lane 1); K234, K136 and K329 (lane 3, with K395's session); K031 and K055 (lane 5); K383's owed assert.
  - Rows owed only the candidate run stay as they are.
  - Silent-loss rows whose cell exists are wired into the candidate run, with nothing new written: K018, K136, K234, K236, K297, K338, K384 and K418.
- Moved to 1.2 (Blocks alpha no, State unchanged, Owed prefixed "Alpha 1.2 (D164)"):
  - 16 open rows: K126, K213, K300, K342, K347, K349, K374, K376, K377, K378, K382, K389, K397, K398, K412 and K417.
  - 19 verify rows whose owed cell or run is not in work: K005, K012, K015, K020, K048, K075, K109, K113, K122, K130, K170, K217, K220, K224, K273, K341, K367, K369 and K393. These go on the release-note list "Fixed, verification of the stated case owed in 1.2", never as a pass.
- Reverses D163 (times-fix in 1.0: K374, K376, K377, K382 and K412) and D128 (no limit for late bytes after EIO: K389). Fable tells the user both explicitly; the user can put either back.
- New findings go to 1.2, documented: K403's path map (the double count, the false EIO after a REPORT drop, lost_note hiding a committed chunk, wend==0 at forced unmount), the b6 quota overshoot, the wider silent-zero search, and the W155 cell. The take-back cell and the cross-mount unlink cell both ran green (K403, wave 1147).
- The release-note sentences are drafted for the user to read before they are published.
- Confirmed Dec 18 (wave 1163): the user, relayed verbatim by fable after reading the 35 moved rows, said "now, we keep trying to ship 1.0 with known defects". D164 stands.
  - Nothing new is pulled into 1.0 on the coordinator's or fable's own motion.
  - The 1.0 list is closed: K387's one-line fix; K403's latch; K395's rule, if devel is no better in the fcstor003 episodes; lane 3's repaired tests; lane 5's K031, K055 and K383; the eight silent-loss tests wired into the candidate run; then the candidate run.
  - K106's uninterruptible flock() is in 1.2, with its release-note sentence.


Correction (Dec 23, wave 1697): for K398 the reason "no code written" was wrong; claude/k398-fence-2 had most of the fix since Dec 18. The move to 1.2 stands.

## D163 — times-fix lands in alpha 1.0 for K374, K376, K377 and K382; K412 fixed separately (user, Dec 18)

Relayed by fable, typed by the user in its session, verbatim. Fable's question: "Do you want that change landed in alpha 1.0, or these four items stated as limits with the fix in 1.2?", with the recommendation "I recommend landing it. These defects need no fault, only two mounts or a clock that is off, and they affect make, rsync and backups." The user: "yes 1.0: I recommend landing it. These defects need no fault, only two mounts or a clock that is off, and they affect make, rsync and backups."

Effect: times-fix (bundle claude-times-fix-546faae33; 49 commits, protocol 25 to 26, four stored formats) lands in alpha 1.0 for K374, K376, K377 and K382. K412 is fixed separately through the utimensat path (fable's ruling, wave 1118). Fable's conditions: one protocol step 26, shared with K398's fence (whichever lands first takes the number, the other rebases); reds first on today's devel per row (K376 and K377 have never been run red; a row not red on devel is re-read, not closed by times-fix); landings in groups A, B, C, then G (K374, no wire change) on its own, then the wire and format groups together; each landing with make -i against devel, tsan, asan-check, the two new tests wired into a make target, and docs-check; a store-wide format check at start, with a unit that refuses an old-format store at start; the branch pages' open items (K374's full_store_owner case, cost case (d) on a physical host) are part of done. Estimate 16 to 18 session-hours ([times-fix size and state page](2026-12/times-fix-size-20261218.md), read-only research, Dec 18). This decides the work; each merge into devel still needs the user's yes in the coordinator's session; no new session card.

Amended Dec 18 (wave 1129, fable): K412 is now in times-fix's scope. Its separate route through utimensat failed: a times-only SETATTR under the mount's own exclusive grant is refused, and the barrier route returns in 3.91 s against K280's 2 s bound (K412, wave 1128). Its red is tests/test_k280_same_size_truncate.py --times for ftruncate(fd, same size), plus the two-fd case. truncate(path, same size) follows Linux/XFS, which advances neither time. The size and state page (section 4) names the route: a time-only record on times-fix's age mechanism, written after the series lands. The session that takes times-fix states at its start, from the bundle's source, how a same-size ftruncate gets its times without a recall. If the series has no such route, fable is told then, K412 needs its own design, and the user hears that it cannot ride times-fix. K412 stays alpha 1.0, blocking.

## D162 — hot-path shared-state rows back to alpha 1.1, measured first; D124 packed containers confirmed (user, Dec 18)

Relayed by fable, typed by the user in its session, verbatim, to two questions.
1. Fable: "My proposal: Grok measures the three or four most likely ones on a physical machine. With figures you decide which go into 1.1. Until then the labels stay as they are." The user: "yes: [the proposal quoted] keep them in 1.1 already. if we find something that's a low hanging fruit, we move it to 1.0". Effect: the hot-path shared-state rows labelled 1.3 on Dec 13 (K310-K316, K318-K324, K326, K327) are alpha 1.1; K317 and K325 were already 1.1. Grok measures the most likely ones on a physical host ([D160](#d160--io-performance-figures-come-from-physical-hosts-only-user-dec-18)); a measured small one may be proposed to the user for 1.0. K308 (the telemetry gate, with K302-K305) stays 1.3. K254 (io_uring) stays 1.3 by his "yes, in 1.3".
2. Fable: "Do you want to keep packed containers, or go back to one 64 KiB file per piece with the header in the file name?" The user: "yes to: build packed containers directly. when i was said data, i didn't mean of one file only, we understand each other". Effect: [D124](#d124--k351-build-packed-fragment-containers-directly-payload-only-files-only-as-the-fallback-user-dec-13) stands, confirmed; D161's open note on the fragment form is closed. The requirement reads: every stored unit is a slot of exactly 64 KiB of data, not one file per fragment.

## D161 — alpha 1.1 performance scope restated: smaller fragment header, storage engine, 2^32 metadata items per node, client dd near the drive's rate (user, Dec 18)

Relayed by fable, typed by the user in its session, verbatim: "yes, what we need to come up with was: * much smaller checksum and possibly other changes so the header gets smaller * we discussed to put a lot of that maybe even the checksum into the file name * so we can always store exactly 64 kib with data only * improve the storage engine all IO ops / meta data store engine improvements * more performance * less storage consumption * prove we can handle 2^32 meta data items per node / significant client improvemnts * dd read/write 1 MiB blocks need to go close as fast as if I were to write against the physical drive behind the storage node / what else is in 1.1 as for performance?"

Effect, within [D158](#d158--alpha-11-is-the-storage-engine-and-fragment-redesign-plus-the-client-speed-work-user-dec-18): (1) fragment: a smaller checksum and header, so a fragment stores exactly 64 KiB of data; [D124](#d124--k351-build-packed-fragment-containers-directly-payload-only-files-only-as-the-fallback-user-dec-13) (packed containers, 64 KiB slots, mirrored record table) stands until the user answers fable's question whether the file-name form he names replaces it. (2) Storage engine: all IO operations and the metadata store, with less storage consumption; K360's release label is settled as 1.1, with K352, K353's descriptor half, K354, K361, K362, K364 and K368. New acceptance: proof of 2^32 metadata items per node (K352's snapshot count is the known blocker; K361 owes the 1B and 4B steps). (3) Client: dd read and write in 1 MiB blocks close to the rate of the physical drive behind the storage node, a target sharpening K339's 1.5 to 2 GiB/s; it needs a baseline per physical store (the drive's sequential rate at 1 MiB, O_DIRECT on a file in the store's filesystem, beside dd through a mount on the same hosts), measured on physical hosts ([D160](#d160--io-performance-figures-come-from-physical-hosts-only-user-dec-18)). Not an approval to merge or start sessions.

## D160 — IO performance figures come from physical hosts only (user, Dec 18)

Relayed by fable, typed by the user in its session, verbatim: "also, i think, IO performance tests need to be made on physical machines only".

Effect: rates, latencies and time bounds measured for a design, a limit or a release note come from physical hosts (ORCD hosts, amd, intel1, intel2), by tracker checkout. VMs (efs1-3, xefs1-6, aefs1-6) stay for correctness cells, root POSIX tests and functional checks, including reproducing an errno. Applied now: K387's small-VM rerun reproduces an errno and stands; the figures for its limit sentence (connections per member, seconds at two of three) come from fcstor003, three rounds with the shipped cap. K386's figures (intel2) already comply. K412's before/after call time is taken on a physical host.

## D159 — K386: many writers rewriting one range get a slow tail; a stated limit in 1.0, the fix (arrival-order admission) in alpha 1.1 (user, Dec 18)

Asked by fable in its session, verbatim: "Fix the many-writers slow tail in 1.0, or state it as a limit and fix it in 1.1?" The user's answer, verbatim: "Limit, fix in 1.1".

Shown beside the question: the shape (N writers over 2 mounts, one file, each call one 1 MiB pwrite() at offset 0 then fsync(), 60 calls per writer, full overlap: a worst case); the intel2 plain figures per writer count (below); the cause measured as starvation (27 to 195 rounds per slow call, no long single wait, owner idle); option (a), arrival-order admission at the owner, at about 4 to 5 days (estimate), its uncontended cost unmeasured; the client-only rule dropped (no ticket in the STALE reply; commit order between mounts is decided at the owner); and the note that at 64 writers a call can take 46 s, which a program with its own timeout would see as a hang.

| writers | typical call | worst call | calls over 30 s (3 runs) | errors |
|---|---|---|---|---|
| 8 | 0.35 s | 9.6-16 s | 0 | none |
| 16 | 0.73 s | 13-16 s | 0 | none |
| 32 | 1.5 s | 20-30 s | 0, 2, 0 | none |
| 64 | 3.9-6.1 s | 29-46 s | 29, 30, 0 | none |

Effect: K386 does not block alpha 1.0. Option (a) is alpha 1.1 performance work, by the user's explicit "1.1" (consistent with D157/D158: it is performance, not a deferred correctness fix). The cell's 8 s bound is not raised: the cell leaves the gate as the 1.1 red-before, with the figures above recorded, and a guard stays in the gate for what 1.0 promises in this shape: every call returns 0, replicas are identical, and the uncontended and 2-writer cases stay within their present bounds. A limits row and a release-note line in caller terms, with this table, go into the doc train.

Amendment (Dec 23, 2026, coordinator, agreed by fable; the user's words stand): the sentence that the 2-writer case stays within its bound does not hold under load. On fcstor004 two writers took 1.20 s at most alone, but with eight copies at once 5 of 8 went over 8 s (9.18 to 12.19 s; every call 0, contents right); one writer took 0.36 s at most. The guard in the gate is therefore multi8 without a time bound (every call 0, contents, identical replicas) and one writer within 8 s. The 2-writer case leaves the gate only when the rounds of its slow calls show the cause above; until then it stays, red under eight copies. If they show one long wait, it is another defect with its own row. No budget row is raised. The limits row and the release-note line were written only on Dec 23 (P52, L102): the notes in the tag v1.0.0-alpha do not have them.

## D158 — alpha 1.1 is the storage engine and fragment redesign plus the client speed work (user, Dec 18)

Asked by fable in its session, verbatim: "What does alpha 1.1 contain?", with two readings: (1) the engine redesign plus the client speed changes, the fifteen engine-tied items staying with the engine in 1.1; (2) the client speed changes only, the engine and its items moving to 1.2. The user's answer, verbatim: "Engine plus client speed".

Effect: alpha 1.1 = the storage engine and fragment redesign ([D123](#d123--alpha-11-and-alpha-12-swap-their-contents-the-storage-engine-and-fragment-redesign-comes-first-user-dec-13)) plus the client read and write speed work (K401 part A, K365, the A11 tasks). Alpha 1.2 = the deferred correctness fixes ([D157](#d157--fixes-deferred-past-alpha-10-go-to-alpha-12-alpha-11-is-performance-work-user-dec-18)). This amends D123's second half (client speed is no longer 1.2) and keeps its first half. D123's sentence about not improving the client before the engine is finished was neither repeated nor withdrawn, so no order inside 1.1 is written here; if planning needs one, it is a question for the user.

The fifteen spots wave 1092 left unchanged stay alpha 1.1 where the item is engine or format work or depends on it: D148 and K363 (fragment hash), K352 (snapshot past 2^32 rows), K380 (reclaim leak, with the engine rows), K398:21 (format question), K356:65, K378:83, and K371 (its trigger is the store's back-pressure, the engine's overload behaviour; cause not traced, and it moves to 1.2 if the cause turns out to be the raft campaign rule alone). K353 is split: the EMFILE-reported-as-NOT_FOUND mapping is a plain fix with no engine dependence and goes to alpha 1.2 by D157; the one-descriptor-per-segment bound is engine design and stays 1.1.

## D157 — fixes deferred past alpha 1.0 go to alpha 1.2; alpha 1.1 is performance work (user, Dec 18)

Relayed by fable, given with D156's answer, verbatim: "Limit, fix in 1.2 and btw, move fixes generally to 1.2 in 1.1 we will focus on performance".

Effect: every correctness fix deferred past alpha 1.0 is planned for alpha 1.2, not 1.1. Alpha 1.1 holds performance work: client speed, fragment size and checksum cost (the A11 tasks, now grok's), K401 part A, K365, K269 and K270. Moved to 1.2 by this decision: D155 (APPEND-4A), the K388 range layer (P.1, P.2, option B), K402 automatic fencing (named in D150 and in L44), K417 tier ii, and every row whose disposition deferred a fix to 1.1. Decision texts keep the user's original words; where a quote says 1.1 for a fix, a line "moved to 1.2 by D157" is added instead of rewriting it.

## D156 — K388 class (b): a write() split into several requests is not atomic between two mounts; a stated limit in 1.0, fix in alpha 1.2 (user, Dec 18)

Relayed by fable. Question, verbatim: "State the torn-large-write case as a 1.0 limit, or have a 1.0 fix designed first?" Answer, verbatim: "Limit, fix in 1.2" (the same answer carries D157).

Shown beside the question: O_APPEND records from two mounts of at most 1 MiB, 0 torn; of 1 MiB plus 4 KiB, torn in every trial (10 to 19 of 20 records), every fsync() returning 0. Overlapping positional writes from two mounts on plain devel: the segments shape 2 of 10; overwrite and unaligned 0 of 10. Torn means one write() does not land as one unit; no fsynced bytes are lost. No 1.0 design exists.

Effect: two mounts writing the same file at the same time: a single write() or writev() that the kernel sends as more than one request (over 1 MiB, 1 MiB from an unaligned buffer, or many segments) is not guaranteed to land as one unit. Published as a limit in 1.0; fixed in alpha 1.2. With D155 nothing on K388 blocks alpha 1.0. L19's release-notes row gets its text from D155 and D156 in the doc train, with the wording shown to the user.

## D155 — two mounts, an O_APPEND writer beside a positional writer at the end of file: a stated limit in 1.0, the fix (APPEND-4A) in alpha 1.1 (user, Dec 18)

Moved to alpha 1.2 by [D157](#d157--fixes-deferred-past-alpha-10-go-to-alpha-12-alpha-11-is-performance-work-user-dec-18); the heading and the quoted words keep the original "1.1".

Relayed by fable. Question, verbatim: "Build the append fix for 1.0 (about one week), or move it to 1.1 and state the two-mount append limit for 1.0?" Answer, verbatim: "Move to 1.1".

Shown beside the question: the wave 1071 table on plain devel ([K388](k/K388.md)). Mount A appends with O_APPEND while mount B writes by position at or beyond A's end of file, same file, at the same time. One side's bytes are lost 20 of 20 after both fsync() calls returned 0: with 4 KiB writes and fsync() after each write, at the end or never; with 128 KiB writes; with one 64 MiB pwrite(); and with an fcntl() lock around each write. What works: two O_APPEND writers (0 of 1,000), the same writes one after the other with a 1 s gap (0 of 20), everything on one mount, and O_APPEND records up to 1 MiB, never torn. Also shown: lane 3's estimate for the fix (the reservation holder stored on the inode group, one shared admission rule at the pin PREPARE and the reserve, about ten tests, 20 to 30 hours plus gates, about a week).

Effect: this class does not block alpha 1.0; it is published as a limit. Scope: two mounts, one writing with O_APPEND and one writing by position at or beyond the other's end of file, to the same file, concurrently. One side's bytes can be lost after its fsync() returned 0. Not covered, still blocking where their rows say so: anything on one mount; two appenders; serial use; torn large writes (class (b), its own row); and every other D74 case. D74 is narrowed by this one case, not replaced: strict order between two mounts' writes to one file still holds everywhere else. Not decided: whether a mount refuses or warns in the limited case; nothing beyond stating the limit. The limit's wording (limits page row and release-note line, in caller terms with the measured cases) goes to the user with the doc train. For 1.2: claude/append-4a (lane 3's test-only reds, the route list and the estimate) is the starting point; the cells on claude/k388-append-cell pin today's loss as the red-before; grok/append-4a stays grok's. The devel+4a table was not run.

## D154 — K388 P.2: overlapping writes from two mounts are a published limit in 1.0; the fix moves to alpha 1.1 (user, Dec 18)

Moved to alpha 1.2 by [D157](#d157--fixes-deferred-past-alpha-10-go-to-alpha-12-alpha-11-is-performance-work-user-dec-18); the heading and the quoted words keep the original "1.1".

Relayed by fable. Question: "Overlapping writes from two mounts: fix in 1.0, or publish as a limit and fix in 1.1?" Answer: "Limit, fix in 1.1".

Effect: K388's first-share ordering part (P.2) gets no code in 1.0. Two mounts, mount A's pwrite() of a range still in progress when mount B's pwrite() of bytes inside that range returns 0: the file can end up matching neither serial order of the two writes, where Linux/xfs on one machine serializes them. K388 for 1.0 is the built server and client halves through P.1, the probe-reply wait given a deadline, admission kept closed on a nonzero probe rc at unmount (if a shipped path reaches it), and the two original reds (38e73e7fa, db731b4e2) green on a mount. A limit with its own L id and a release-notes row is published once the K388 session has said whether O_APPEND writes from two mounts are affected; if they are, fable takes it back to the user before publishing, because that changes the limit for ordinary programs. The 1.2 fix is option B (reply dispatcher with a deadline plus a deferred completion in the recall watcher; option A ruled out, a write's turn can wait seconds), after K329 (a)+(b), with its wait budget from K417's outcome, under the conditions on K388's row (wave 1048).

Reopened, Dec 18 (fable): the user answered on a description that was wrong in three places. Lane 3's append cell (plain, two mounts, smoke N=3 per arm, 12 of 12 lost) shows acknowledged bytes lost on either side, not a mix; one 4 KiB extending write() is enough; locking each write does not help (holding a lock over the whole copy does). No limit text and no L id; the decision goes back to the user with the cell's results and the sizes of the options. claude/k388-p1-for-1.1 is kept intact.

Dec 18 (wave 1059, fable): the limit was withdrawn before publication; nothing was published under D154. The user's new decision replaces it once the three reds (lane 3's 4 KiB and 128 KiB copiers, and the loss after fsync() returned 0) are on a mount. K388 for 1.0 is now the append-window fix (K388's row); the range layer moves to 1.2.

## D153 — K414: the mount fails if no member is ready within 35 s; no retry option in 1.0 (user, Dec 18)

Relayed by fable. Question: "Should the mount get a retry option when no member is ready within 35 s?" Answer: "Not for 1.0".

The published line for 1.0: `efs-fuse` (background or `-f`) exits 1 with one message when no member is ready within 35 s of start (K414, merged b2aec3e56). No retry option is built in 1.0; a retry option is a candidate on the alpha 1.2 list, not a commitment.

## D152 — K372: a file creation with no answer at 30 s waits up to about 30 s longer to learn its outcome (user, Dec 18)

Relayed by fable. Question: "May a file creation with no answer at 30 s wait up to 30 s longer to learn its outcome?" Buttons: "Yes, wait and know" (the call asks the servers to abandon the creation and waits for that answer, up to about 30 s more in the worst case, then returns a definite result) / "No, EIO at 30 s". Answer: "Yes, wait and know".

Effect: K372 has its code go (design page at 05d19b757, section 13). The extra wait is bounded, the bound named in the code and on the page, worst case about 60 s in total; no unbounded wait. Results: created (0 and a descriptor), abandoned for good (EIO, D144; the name never appears later), or bound reached without an answer (EIO, settled in the background, D145). mknod() as open() (D146). The member's own wait for the seal's commit without quorum is read and stated first.

## D151 — K329 item f: another mount's stat() returns EIO while a live mount keeps bytes it could not store (user, Dec 18)

Relayed by fable. Question: "When a live mount keeps bytes it could not store, what should stat() from another mount return?" Buttons: "EIO, as a limit" (as today: another mount's stat() waits about 30 s and returns EIO, each time, until the first mount stores or discards its bytes; one release-note line, no code) / "Stored size, at once". Answer: "EIO, as a limit".

Effect: the K329 fix covers only the healthy-cluster case (the holder is flushing and making progress under load: stat() waits and returns the right size, no EIO while progress continues); a holder that makes no progress for the budget keeps today's EIO. A release-note line states it with figures from the forced-failure arm of the K329 cell. D98 is unchanged for the quota case (stored size).

## D150 — D133 widened: a dead client blocks other clients' calls, reads and stat() included, on every file it had open and was using, until fenced (user, Dec 18)

Relayed by fable. Question: "Accept for 1.0 that a dead client blocks even reads of files it was using, until fenced?" Facts given: a client that dies blocks other clients' calls, reads included, on every file it had open and was using (three or more uses grant exclusive rights; there is no read-only kind), EIO after about 30 s per call, until an operator fences it; everything works within 0.12 s of the fence; automatic fencing stays planned for 1.2 (K402). Answer: "Accept for 1.0".

Effect: widens D133 to stat(), open() and read() and to a dead client that only read. L30 is widened with the three-part trigger and the measured figure (about 30 s per call; ftruncate() stated separately); the user guide section on a dead client gets the same breadth. K194's cell asserts it as decided. No design work on shared read rights or on expiry for 1.0.

## D149 — sudo tc/netem allowed on the six VMs only, for K012's physical packet-loss arm (user, Dec 18)

Relayed by fable. Question: "Allow sudo tc/netem on the six VMs only, to test real packet loss for K012?" Answer: "Yes, VMs only".

Scope: efs1-3 and xefs1-3 only, for this one arm. The netem rule goes on the test's own interface and ports only (never the default route), is installed by the cell and removed on every exit path; the cell prints `tc qdisc show` and asserts the recorded state is restored. No package installs. Not on ORCD or bare-metal hosts, and not for any other row without a new question.

## D148 — WITHDRAWN: K363 (64-bit fragment hash) is built after 1.0, not before the candidate (user, Dec 17)

Withdrawn Dec 17 (wave 969): the question rested on a false premise from the coordinator (wave 961 read K363's stale Owed line and did not check git). The 64-bit fragment checksums were already on devel, merged d94c7f1f4 on Dec 13 and gated on intel2; 1.0 ships with them. K363 is VERIFIED again and back in the plan. The user is told.

Relayed by fable. Question: "Build the 64-bit fragment checksum (K363) before the 1.0 candidate, or right after 1.0?" Buttons: "After 1.0" / "Before the candidate". Shown with it: K363 has no defect a program can see; each chunk's metadata stores three 256-bit checksums where 64 bits would do; it changes the storage format and the wire protocol to save metadata space; stores are not carried over between versions, so after 1.0 costs nothing in compatibility; before adds one more format change and its corruption tests to the candidate's path; the user said "built now" on Dec 12; fable recommended after 1.0. Answer: "After 1.0".

Effect: K363 stays OPEN with Blocks alpha: no, planned for the first release after 1.0 (1.1 list). Its candidate-plan line is removed; its hash tests on devel still run in make test, credited to no K363 claim. 1.0 ships with the 256-bit hashes: not a limit, no release-note line beyond the metadata size figure if the notes state one.

## D147 — K018: alpha 1.0 ships without the Hh proof that D122 postpones (user, Dec 17)

Relayed by fable. Question: "Accept K018 as a known limit for alpha 1.0?" Buttons: "Accept for 1.0" / "Explain K018 first". Context given earlier: its proof is the ior run postponed until after 1.1 and 1.2 (D122). Answer: "Accept for 1.0".

Scope (fable, narrow because K018 is a data-loss row with no open cause): covers shipping 1.0 without the Hh (ior hard, distinct-host RDMA) proof only. Not an acceptance of data loss and not a published limit: no release-note line. Not covered: the concurrent RDMA run of the cut-day serial plan (`scripts/evidence/k018/rdma_gate.sh`, seed 18, 8 writers, members fcstor012, 013, 005, client fcstor006, hardware RDMA; candidate-4 run book, serial step 1). It is not an ior run, it runs on hardware available now, and K018 keeps blocking alpha until it passes.

## D146 — mknod() returns EIO, like open(), when its creation gets no answer in time (user, Dec 17)

Relayed by fable. Question: "Should mknod() return EIO like open() when its creation gets no answer in time?" Shown with it: when the user ruled D144 for open(O_CREAT), mknod() was left out and still returns EBUSY in the same situation; with the K372 design nothing is created in the sealed case; fable's recommendation EIO, a one-line change. Answer: "Yes, return EIO".

Closes D144's open item (mknod()). With K372's code: a sealed create returns EIO; no answer inside the bound returns EIO with the cancellation queued (D145, L44); an applied create returns success; one unit case for each of the three.

## D145 — Accepted for alpha 1.0: a file can appear after open() or mknod() returned EIO with no majority reachable (user, Dec 17)

Relayed by fable. Question: "Accept for 1.0 that a file can appear after open() returned EIO with no majority reachable?" Shown with it: the file can appear later in two ways: (1) no majority of servers was reachable and a server that still holds the request carries it out when the majority returns; (2) the mount is unmounted before the servers have answered the client's cancellation; the unmount makes one last attempt, gives up and reports itself as not clean (exit status 1 and a log line naming the file). "Both have the same outcome, so one answer covers both." Answer: "Accept as limit".

Scope (fable): only an attempted create whose call returned EIO with no member answering inside the bound, or whose cancellation was dropped at an unmount reported not clean. Not covered: a name appearing after EIO on a cluster whose members answer (that is K372 itself, still blocking until its fix lands), and bytes kept after EIO (D131, L41). Release-note line L44 applies once K372's fix (the cancellation answered by the member: receipt or seal, K372 design page) is in devel; K372's design section 9 stands with its condition that the not-clean unmount gives the same signal as L41's drain.

## D144 — An unanswered file creation returns EIO, not EBUSY (user, Dec 17)

Relayed by fable. Question: "Should a file creation that gets no answer in 30 s return EIO instead of EBUSY?" Shown: open() with O_CREAT returns EIO instead of EBUSY when the existing 30 s wait (or the caller's deadline) runs out; a request not yet sent at that point is cancelled; no new limit, retry or timeout; K372 stays open and blocking because a request already sent can still create the file (wave 814 check: 3 of 13). Answer: "Yes, return EIO". Covers Codex commits 10442669c and 50aeb4d69, to land without their scripts/evidence/k372/retained.py hunks once claude/val-d is green on Linux (make -i test against devel, tsan); client only, no protocol number. Not covered: mknod() keeping EBUSY in the same situation (to the user after val-d's explanation), and the write-retry experiment (120c6795d plus the three lines of f70160513).

## D143 — Codex agents may run test-only modified builds on their own test machines (user, Dec 15)

Relayed by fable. Question: "May Codex agents run test-only modified builds on their own test machines when a queued task asks for it?" (codex-2 asked before running the three scratch server variants of its K356 task, its brief having been measurement and source reading only). Answer: "Yes, test-only builds". Covers all six agents' queued tasks. Unchanged: scratch diffs only, never a branch, merge or push; no new default or bound proposed; hosts by tracker checkout (D134, D142).

## D142 — codex-1 may book node9900 and node9901; the tracker keeps Codex use from overlapping (user, Dec 15)

Relayed by fable. Question: "May codex-1 book node9900 and node9901 for its crash-recovery measurements?" (codex-1 had asked for the owner's explicit approval). Answer: "yes, approved, you use the tracker to make sure there is no overlapping use of hosts or clusters". codex-1 checks both out in the tracker before its first command; the LIVE-DATA1 paths stay untouched. The second half is a standing instruction to fable for every Codex assignment: one lane per agent, hosts only by tracker checkout, no two holders of a host or cluster (D134). The coordinator's Wednesday gate hosts (fcstor003, fcstor005, amd) are in no Codex lane.

## D141 — L43 accepted: space returns late after unlink() on a full file system (user, Dec 14)

Relayed by fable. Question: "Accept the delayed return of space after deleting on a full file system as an alpha 1.0 limit?" (the box offered "Accept for 1.0" and "Fix before 1.0"; fable recommended accepting and fixing in 1.2). Answer: "Accept for 1.0". The limit is [L43](../release-notes/alpha-1.0.md) and POSIX deviation P35; [K356](k/K356.md) goes back to blocks alpha: no, with the fix owed in alpha 1.2 (a journaled pending reclaim counts as progress for the client's pressure wait; the reap of an unlinked inode does not queue behind orphan and maintenance work; no new bound). The limit text names no time: "After unlink() on a file system that is full, the space of the deleted file returns with a delay that grows with the amount deleted. Until it has returned, write(), fsync() and close() may return ENOSPC although the deleted file's space would be enough. Data already confirmed is not affected, and the same write succeeds on retry once the space is back. Linux file systems such as XFS free the space at once." Evidence: codex-1's K356-reserve-final.md (three VMs, stores at their floor: 2 of 3 runs ENOSPC, a retry succeeded 69 s after unlink(); nothing acknowledged lost) and codex-2's ORCD figures (1 TiB: full statfs() credit about 88 s and physical end about 127 s after the last unlink).

## D140 — W123 data is deleted (user, Dec 14; replaces D139's W123 half)

The user, in this chat, after D139 recorded the literal reading: "yes: w123 meant delete the data". So /data1/efs/w123 on efs1 (about 15 GiB) and the W123 directories under /data1/NN on fcstor007-010 (about 238 GiB, from codex-2's inventory) are deleted, each by the agent holding that host in the tracker: check that no process has files open under them, list, remove exactly those directories by name, free space before and after. Only the data: the branch devel-w123-recovery is not touched. With the data gone, W123's recovery cannot be rerun from these stores.

Extended the same day (relayed by fable): "yes delete: W123 data on fcstor003 and fcstor015: whether \"Delete W123\" should cover it too." So the W123 paths under /data1/NN on fcstor003 (the w123-* entries under /data1/01/efs/evidence, more than 40, Oct 30 to Nov 12) and on fcstor015 (efs-w123-fleet) are deleted too, by fable once the tracker shows each host free: full inventory with sizes first, the same open-file check, exact names, free space before and after; above about 1 TB in total the user is told the size before the removal. Those are the host paths the dated W123 pages on devel-w123-recovery cite; once removed, those pages' raw paths no longer exist, and only their recorded figures and methods remain.

Extended again the same day (relayed by fable): "Yes, all hosts", on "Should the W123 deletion cover every fcstor machine where W123 data is found?". The W123 data is deleted on every fcstor host where it is found (known beyond the hosts above: fcstor004 /data1/07/efs-w123-fleet), by the same rules: exact names from an inventory, prefixes w123- and efs-w123 only, never a parent directory, no open files, free space before and after, anything else listed to the tech lead first, a host total above 1 TB told to the user first; per host only when the tracker shows it free and after checking it out; hosts held by Codex agents are left to their holders or to later.

fcstor004's inventory (fable, read-only): 90 paths, all with the two prefixes, five /data1/NN/efs-w123-fleet directories (01, 04, 05, 06, 07) and 85 /data1/01/efs/evidence/w123-* entries, 2,251 GiB in total, no open files, no efsd. Above 1 TB, so the user was asked: "Yes, delete it" (Dec 14). Removed once codex-3 releases fcstor004 (it holds it for K358 rebuild runs, which use /data1/04).
Progress (Dec 14): efs1's /data1/efs/w123 removed by codex-1 (available 6.67 to 13.53 GB); fcstor003 inventoried by fable, 321 paths, all prefix-matched, 128 GiB, removal running.
Progress: fcstor003 (321 paths, 131,454 MiB) and fcstor005 (9 paths, 62,856 MiB) removed by fable. Inventory from codex-4 while it held the hosts (bytes allocated): fcstor006 about 55.8 GB, fcstor011 about 56.5 GB, fcstor012 about 54.8 GB, fcstor013 about 1,322 GB (/data1/04/efs-w123-fleet alone 1,276 GB); fcstor013 is above 1 TB, so the user is told its size before removal.
The user, Dec 15 (relayed by fable): "yes, delete: fcstor013: whether I delete its roughly 1,322 GB of W123 data as well." On Dec 16 the user assigned the fcstor013 cleanup to codex-8 through Astra after codex-4 released the host. EFS tracker thread 30 records the assignment. See the [W123 status](archive/w123-current.md) for the evidence and remaining hosts.
Done Dec 15 by codex-2 on fcstor007-010 (D139 and D140 together): all 74 listed directories removed and verified absent (the 56 old RDMA directories efs-rdma1981-e5f7b961-20261207 and the 18 W123 directories), after checking no process of the shared account referenced them and nothing was mounted; free space gained, GiB: fcstor007 1,092.60, fcstor008 1,115.32, fcstor009 1,052.46, fcstor010 1,022.32, total 4,282.70.

## D139 — The old RDMA port 1981 tree (about 4 TB) may be deleted; W123 data stays pending confirmation (user, Dec 14)

Relayed by fable. (1) "yes: Old RDMA cluster data, about 4 TB on fcstor007 to fcstor010: whether it can be deleted." The tree efs-rdma1981-e5f7b961-20261207 under /data1/NN on fcstor007-010 may be deleted, by codex-2 (it holds those hosts and has the inventory): check that no process has files open under it, list, remove exactly those directories by name, free space before and after. (2) "yes: W123 data (238 GiB there, 15 GiB on efs1): whether it is still needed." Read literally, W123 is still needed and stays: /data1/efs/w123 on efs1 and the W123 directories on fcstor007-010 are not removed. The two questions had opposite polarity, so fable asks the user to confirm that reading; until then nothing of W123 is touched (W123 is not landed; branch devel-w123-recovery).

## D138 — BUILD-ONCE: a held build host means building on another held can_build host of the group (user, Dec 14)

Relayed by fable. Question: "Want me to add that sentence to the BUILD-ONCE rule in the tracker?" Answer: "yes". The tracker rule now reads (read back by fable): "Build a commit once on the group's build host and copy; skip when bin/<commit> already exists. If the group's build host is held, build on a host of the same group that you hold and that is marked can_build, in a directory tagged with the commit." Follows D134 (the tracker decides) and the user's one-standard principle.

## D137 — The K365 speed patch is planned for alpha 1.2, not in 1.0 (user, Dec 14)

Relayed by fable. Question as shown: "Should the K365 speed patch stay out of alpha 1.0 and be planned for 1.2?" Answer: "Yes, plan for 1.2". This closes D132's open half. Basis: codex-4's real-cluster result (64 and 100 KiB about 3 times faster; 4 KiB 17 to 31% slower with 3 to 11 times the REPORTs carrying chunk records; correctness 60 of 60 on a healthy cluster only). Fable's two go conditions stay on [K365](k/K365.md) for 1.2 (4 KiB not slower than stock with no more such REPORTs; replaced objects shown freed), plus the usual landing gates on failed publications (the K190, K382, K403 and K201 cells).

## D136 — K398 and K403 land Wednesday; the orcd-mini stores are deleted after the take-down (user, Dec 14)

Relayed by fable. (1) On "K398 and K403 landings: both wait for Wednesday unless you allow the two small reruns now": "yes, we wait for wed". No rerun tonight; both land Wednesday or later on the conditions already given (K398: the member_declared stub in tests/test_k387_checkout_order.py, the sliced harnesses on the Mac, make -i test on the final merged head with 0 differences; K403: the final-head cells, make -i test and tsan). (2) On "orcd-mini stores (about 83 GiB): they stay on disk after the take-down unless you want them deleted": "deleted stores that are no longer needed". Scope: codex-1, after taking orcd-mini down once node9900 is released, deletes /data1/efs/runs/k339-orcd-mini-485c730c on node9901 (n1, n3) and node9900 (n2, n4), the paths taken from the four members' command lines, by exact name after listing; the LIVE-DATA1 paths (/data1/efs/n1 to n4, mnt, orcd-mini-mnt) stay untouched. Fable's reading, given to the user: a store its owner no longer needs is removed by that owner, by exact name, after listing; nothing of unknown ownership is removed without asking.

## D135 — codex-2 deletes the 56 stores of the old port 1981 cluster (user, Dec 14)

Relayed by fable. Question as shown to the user: "Should codex-2 delete the 56 stores of the old port 1981 cluster (26 GiB)?" Answer: "Yes, delete them". Scope: only the 56 directories /data1/{01..14}/k339-485c730c-14roots-03 on fcstor007, fcstor008, fcstor009 and fcstor010, by exact name, by codex-2, after it lists them. Nothing else under /data1/NN is covered; the older run directories there are being listed only. Follows [D130](#d130--codex-2s-standing-port-1981-cluster-comes-down-user-dec-14).

## D134 — The EFS tracker alone decides which hosts and clusters are free (user, Dec 14)

The user, in fable's chat: "we use the tracker to decide what's free and what not. all your sessions and instructuoins to other agents make sure, we alaways use the efs tracker to deicde what hosts or clusters to use." (sic)

What follows (fable): fable's rule of Dec 13 ("the run book's host table decides, not the tracker's free list") is withdrawn. The tracker (http://127.0.0.1:8765) is the one authority for which hosts and clusters are free or used; the run book's host table stays as a record of who got what and neither grants nor refuses a host. Every session brief and every Codex block says: take hosts or a cluster from the tracker by the capabilities needed (/api/free with kind, transport, root), check out first (checkout.sh as the first link), release at the end; a 409 means picking another free one from the tracker. A wrong fact or rule in the tracker is corrected in the tracker, not worked around in a brief (fable asks the user before correcting the three known ones). Unchanged whatever the tracker shows: ports 17000-17999 and the live cluster's paths are never touched; ORCD hosts only through the orcd helper; D114 and D117 placement.

## D133 — The wider dead-client limit is accepted for alpha 1.0; automatic fencing planned for alpha 1.1 (user, Dec 14)

Moved to alpha 1.2 by [D157](#d157--fixes-deferred-past-alpha-10-go-to-alpha-12-alpha-11-is-performance-work-user-dec-18); the heading and the quoted words keep the original "1.1".

Fable asked the user: "Accept the wider dead-client limit for 1.0, with automatic fencing planned for 1.1?" The user's answer: "Yes, plan for 1.1".

What was put before the user: under K388's design a killed client blocks other clients' truncates and overlapping writes to a file it had open, not only their appends, until an operator fences it; the server could detect a dead client (closed connections at once for a killed process, silence past a time limit for power or network loss) and fence by a lease timer; EFS has the client half (rights trusted for 30 s after the last session proof) and the fence command, but no server-side trigger; the history D54, then D59 "A: operator only"; and the reason for 1.2: healthy mounts stall 60 to 80 s under load today, so a timer near that would fence live clients, and the time limit is a published number for the user to decide.

Scope (fable): this accepts the operator-only fence for the wider set of blocked calls in alpha 1.0. It does not accept wrong data or any call that hangs without the D64 bound; blocked calls still fail with EIO after their budget as L30 describes. L30's text gains truncates and overlapping writes beside appends once K388's member design fixes the exact set. D59 stays in force until the user changes it. Automatic session expiry is [K402](k/K402.md) (alpha 1.2).

## D132 — K365's release decided after codex-4's real-cluster report; codex-1 runs the VM power-loss and full-device tests (user, Dec 14)

Relayed by fable. (1) On "K365 speed patch: whether it goes into alpha 1.0 or stays for 1.2 (I recommend deciding after codex-4 reports)": "yes to your recommendadton" (sic). No release decision on K365 now. (2) On "Power-loss and full-disk tests on the VMs: whether codex-1 runs them or one of our own sessions": "codex". codex-1 runs on efs1-3 (admin login by alias, sudo, tracker checkout): power loss and full device for the packed-layout probe (K351, D124's conditions), and K356's physically full store with EFS itself (fill to 95%, rm a big file, write at once, both windows). This replaces "the first idle session with a VM" for K356 (wave 799); xefs1-3 stay with these sessions.

## D131 — Accepted for alpha 1.0: bytes kept after fsync() or close() returned EIO are stored later (user, Dec 14)

Fable asked the user: "Accept for 1.0 that data is stored later after fsync() or close() returned an error?" The user's answer: "Accept for 1.0".

What was put before the user: with the servers away, write() returns 9 and fsync() or close() returns EIO; the mount keeps the bytes and stores them once the servers are back (on a later touch of the file, or about 2 s after the members return when the file is closed, possibly after the program closed it); this mount shows the 9 bytes at once, another mount once stored; a program that retries an O_APPEND record after the error gets it twice. It differs from L35 (an error although already stored) and from D128 (discarded bytes appearing later, refused); neither is stretched to cover it.

Scope (fable): bytes the mount keeps after a failed fsync() or close() and stores later. Not covered: a read() on the same mount that does not return the bytes (a defect), bytes discarded and reappearing (D128 stands), the STALE discard (D86), anything the unmount cell turns up. The release-note line waits on the unmount cell (a clean unmount with kept bytes while the members are away: store, hang or drop, and what umount returns); read() on this mount and more than one run per cell stay owed ([K397](k/K397.md)).

## D130 — codex-2's standing port 1981 cluster comes down (user, Dec 14)

Fable asked the user: "Should codex-2 take down its standing port 1981 cluster and free fstor007?" The user's answer, relayed by fable: "Yes, take it down".

Scope (fable, passed to codex-2 through the user): a clean unmount of codex-2's mount on fstor007 (no lazy or forced unmount), the four members on fcstor007-010 stopped, the tracker bookings released; the stores stay on disk until the user says otherwise (codex-2 reports paths and sizes). Only codex-2 touches it. Afterwards fstor007 is free for codex-3's 1 to 32 writer part. Port 1981 itself stays off limits to these sessions.

## D129 — L40 accepted: the K388 order fix's direct-I/O price for alpha 1.0 (user, Dec 14)

Fable asked the user whether alpha 1.0 accepts the price of the K388 d3 order fix, which clears FUSE_CAP_ASYNC_DIO so the kernel hands the mount one request at a time per file. The user's answer: "Accept for 1.0".

The price as measured (fcstor006, one mount, fio libaio O_DIRECT, queue depth 16, 10 s cells, two runs, before to after): 4 KiB random reads, 1 job about 8,000 to 1,050 IOPS and 4 jobs about 7,500 to 2,700; 4 KiB random writes, 1 job about 2,480 to 1,260 and 4 jobs unchanged; 1 MiB reads and writes about equal with 1 job and faster with 4; the synchronous 4 KiB 4-job read 5 to 14% lower. What follows: d3 lands on its gates (tsan-check passed; make -i test on the head merged with K392 owed); the release notes carry it as L40. The one-binary price reruns (mount-time switch, a null pair, the 4-job cell alone) finish the figures; a price materially larger than the above goes back to the user.

## D128 — No limit: bytes of a call that returned an I/O error never appear later (user, Dec 13)

Fable asked the user: "Do you accept the known limit for alpha 1.0 that bytes from a call that returned an I/O error can still appear later, if a server holding a copy was frozen for more than about a minute and nothing newer was written over that range?" The user's answer: "NO".

What follows (fable): the K382 residual is closed in alpha 1.0. The pin route (abort records the seq on the tickets of a publication with no staged unit; 80+ lines, a variable-length pin row and a command to the lane shards) moves from alpha 1.1 into the cut prerequisites as [K389](k/K389.md), blocks yes. No release-note limit for it. Design to fable before code: what is pinned, who releases it, what a frozen member does with a received REPORT on resume, whether the wire changes (if so it shares the times fix's protocol bump; if not, the times fix lands on its own gate and the pin route follows). The P sentence is stated without the exception.

## D127 — d3 and d4 run a fixed amount of work, not a fixed time; elapsed time is the tracked figure (user, Dec 13)

Owed (Dec 18, wave 1037): the qualify d3/d4 fixed-work change, Q3R/Q6R coverage minimums and tests are kept as /Users/mike/git/efs-bundles/claude-d127-fixed-count-177fafd57.bundle (9 commits not in devel); qualification work, not a 1.0 fix.

The user, Dec 13, relayed by fable, on the d3/d4 ceiling question: "there shouldn't be a time component for testing quality of written files. rather than 10 minutes, choose abs amount of files so you can always track time elapsed on host". Neither option (a) (keep the ceilings, a crossing is a red) nor (c) (a ceiling derived from files verified) is taken; the (c) page on `claude/c4-verify-ceiling` is superseded and the branch is deleted. No ceiling changes anywhere.

What follows (fable, tests only): d4 takes an absolute file count and d3 an absolute operation count, with today's mix and writers, one figure per test and member count in the plan file with its source (from the rehearsal: Q3R d4 280,798 files made, d3 45,161 operations; Q6R and Q9 from their rehearsal runs). What the fixed time used to guarantee becomes a counted pass condition: at least the default run's packing passes, catalog refreshes, KV flushes and compactions (figures stated from the rehearsal), with every foreground deadline and the RSS, KV, backlog and index-age bounds as today; fewer cycles than required is a red named "coverage short", answered by a larger count that fable decides, never a silent pass. Each run reports load seconds, files or operations per second, files verified, verify seconds and per-file verify time; candidates are compared on those. Group plan figures are re-measured once in the new form before the cut, one run per cell on the rehearsal hosts; with fixed work a crossing means the build got slower. A cut prerequisite. The user's rule is general; other groups of the same shape change before this cut only if near their ceiling.

## D125 — L37 accepted: a read() behind a stuck write can return EIO after about 16 s (user, Dec 13)

The user, Dec 13, relayed by fable: "yes: Do you accept this known limit for alpha 1.0, which is now in the merged code: a read() behind a stuck write on the same file can return an I/O error after about 16 seconds, cannot be interrupted, and the write may then succeed?" Release-notes line L37 and POSIX entry P34 change from proposed to accepted ([K347](k/K347.md)).

## D126 — K374: option B plus the write age, as XFS behaves (user, Dec 13; fable's reading of a pasted yes)

The user, Dec 13, sent "yes:" with fable's whole K374 recommendation pasted under it. Fable reads it as agreement with the recommendation as written, together with the user's bar from the same day: "As always I want this be as posix compliant as possible, or behave the same as Linux/xfs". The recommendation: option B (a stat() or fstat() of a file with unpublished writes publishes first; every value returned is the member's stored value), plus the write age, so that the stored st_mtime is the moment of write() in the member's clock, as XFS behaves. Both go into alpha 1.0 if the costing shows the write age is small; otherwise B in alpha 1.0 and the write age in alpha 1.2. The costing page goes to fable first; no code before the K342/K347/K369 chain lands ([K374](k/K374.md)).

## D124 — K351: build packed fragment containers directly; payload-only files only as the fallback (user, Dec 13)

The user, Dec 13, relayed by fable: "yes: build packed containers directly". This replaces the order of wave 529 (payload-only 64 KiB files first). The question to the user carried "provided the measurements pass", so the gate list in the [K351 layout note](2026-12/k351-layout-note-20261213.md) stands; payload-only files return only if packed fails that gate. The location of a fragment inside a member stays on the member and never enters the chunk row (fable, the note's decision 3). The slot size (68 KiB, or 64 KiB with a record table) waits for codex-1's measurement. Next: the packed design on paper (index with the smaller-entry and table-block variants costed, start-up, space accounting, crash rules, compaction trigger), to fable before any code. Under D123, no alpha 1.1 code merges before candidate 4 is cut.

Confirmed with conditions (user, Dec 13, wave 695). Fable asked: "Confirm building the packed layout for alpha 1.1, on the two conditions named?" The user's answer: "Confirm with conditions". The conditions as put to the user: (1) the design bounds the index memory (0.6 to 1.1 GB of RAM per TB stored if all resident, 58 to 117 GB for a full fcstor member) or keeps part of the index on disk; (2) the damaged-table and crash tests pass before packed replaces today's layout. Power loss and a physically full device are untested and stay named as open on the [design page](2026-12/k351-packed-design-20261213.md).

## D123 — alpha 1.1 and alpha 1.2 swap their contents: the storage engine and fragment redesign comes first (user, Dec 13)

Dec 13, later, the user: "are we continue making progress in parallel with 1.1 also? schedule more work for session(s)". This overrides "after 1.0" for **design work only**. Alpha 1.1 design notes run now, from source reading and on paper. The rules:
- No alpha 1.1 product code merges into devel before candidate 4 is cut.
- No 1.1 session takes a host that a 1.0 gate needs.
- Each note goes to fable for review before any code is planned.

The user, Dec 13, relayed by fable: "i think Alpha 1.2: storage engine and fragment redesign should be 1.1 and Alpha 1.1: write and read speed on the client and data path should be 1.2. i dont want to improve client and performance tests, before storage engine and fragment redesign was finished".

What holds:
- **Alpha 1.1 is the storage engine and fragment redesign:** K309, K317, K325, K331, K340, K351-K356, K358, K360, K361, K362, K364, K368, W124, P3-K. K371's overload scope goes with them.
- **Alpha 1.2 is client and data-path speed:** K257, K263, K264, K267, K269, K270, K274, K278, K339, K365, K366. The four fixed rows (K261, K291, K332, K333) move with the group, one rule for all four; their fixes are already on devel.
- **Order of work:** no client speed work and no performance-test work starts before the storage engine and fragment redesign is finished. After alpha 1.0, the next designs are K351 (fragment layout), then K360 (merge policy and WAL), then the rest of the engine rows. Nothing from the alpha 1.2 list gets a session before that.
- **Restated:** D89 and D95 rows are alpha 1.2 blockers. D118's rows are alpha 1.2. D121 (K360) is alpha 1.1. "Alpha 1.2 holds only the storage engine and fragments" (wave 532) now reads alpha 1.1.
- **Unchanged:** alpha 1.3, ior after both are implemented (D122), and K345 option B in alpha 1.3.
- **Not relabelled:** K292 and K295 are other agents' rows, labelled by them.

## D122 — ior runs wait until alpha 1.1 and 1.2 are implemented (user, Dec 13)

The user, Dec 13, relayed by fable: "ior, we do after we have 1.1 and 1.2 implemented".

What holds:
- Candidate 4's group Hh (ior hard, [K018](k/K018.md)) stays NOTRUN for alpha 1.0, with this decision as the recorded reason.
- The [D48](#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10) ior scaling check (3, 6 and 9 members) is not an alpha 1.0 pass/fail check. It moves behind alpha 1.2.
- Fable tells the user this consequence. If the user objects, this entry changes.

## D121 — K360 moves to alpha 1.2 (user, Dec 13)

Dec 13: K360 is alpha 1.1 since D123 (the storage engine release now comes first).

The user, Dec 13, relayed by fable: "yes move k360 to alpha 1.2".

What holds:
- [K360](k/K360.md) (metadata store write amplification) is alpha 1.2 work, with K361, K353 and K354, which design C touches anyway. It replaces the Dec 12 ruling "fixed now, alpha 1.1 at the latest".
- Design B was ruled out on measured and modelled figures (wave 564). The next K360 step is a design note for C (size-tiered runs per range), after K369 lands and the WAL facts are in.
- The 1B and 4B scale-ladder runs wait with K360.
- Unchanged: [K369](k/K369.md) and the KV replay fix stay in alpha 1.0.

## D120 — W41 stays; W53's close() tail is a known limitation of alpha 1.0 (user, Dec 13)

The user, Dec 13, relayed by fable, choosing between keeping W41 with the tail as a known limitation and reverting it: "(1) keep the change, known limitation".

What holds:
- W41 stays in alpha 1.0. W53's measured tail is the new reference for that cell: on fcstor010, `close()` of small files in a create/close storm beside four 8 GiB `dd` writers has p99 101-122 ms (37.2 ms before W41) and maximum 217-277 ms (52.8 ms); the writers finish in 8.30-8.37 s instead of 9.70 s. No error and no wrong result.
- The old P1.2 gate of p99 <= 51 ms for this cell no longer applies in alpha 1.0. No budget row in `tests/budgets.tsv` carries it, so none changes.
- Locating the cause (per-close split of REPORT RPC time against client lock time) moves to alpha 1.3 with W53.
- Listed as limitation L36 in the alpha 1.0 release notes and as deviation P31 on the POSIX page.

## D119 — ior may be downloaded and built on the test hosts (user, Dec 12)

The user, Dec 12, answering whether sessions may download and build `ior` on gate hosts for groups Hh and Hi (K018, K038) and D48's 3/6/9 scaling: "Yes, build ior".

What holds:
- Sessions may fetch the `ior` 4.0.0 release source from its upstream repository and build it under `$HOME/efs-tools/ior-4.0.0-ompi/`, the path `scripts/candidate_groups.tsv` already uses, on the hosts that run those groups. They build against an MPI already on the host (system package or module); building MPI from source is not covered and comes back to the coordinator.
- One build per host, kept until `ior` changes, as for libfuse (D116).
- Downloads beyond `ior` still need the user's word.

## D118 — K263 to K267 and K339 do not block alpha 1.0; they are alpha 1.1 (user, Dec 11)

Dec 13: alpha 1.2 since D123.

Release of its rows changed by the user's scope decision, delegated to fable (Dec 13, wave 535): K339 and K263-K267 stay alpha 1.1, except K265 and K266 (untouched) which move to alpha 1.3; the stale "Alpha 1.0 Stage 3" label is corrected.

The user, Dec 11, answering the coordinator's question whether the RDMA read hot paths (K263-K267) and the single-writer target (K339) stay out of alpha 1.0: "Yes, alpha 1.1".

What holds:
- K263, K264, K265, K266, K267 and K339 carry Blocks alpha: no and stay OPEN as alpha 1.1 work.
- Alpha 1.0 records the single-writer figure of what is on devel (K340, no shared guard): about 0.70 to 0.76 GiB/s on orcd-mini and 0.63 on orcd-medium1 (Codex, relayed by fable). The 0.8 to 0.94 GiB/s figures include K331's shared guard, which is not on devel. 1.5 to 2 GiB/s is the alpha 1.1 target. (Corrected in wave 454: wave 453 cited the guard's figure.)

## D117 — fcstor003 to fcstor006 may also be RDMA clients; a host booked as a client is not in a cluster (user, Dec 11)

The user, Dec 11, in fable's chat: "let's allow fcstor003-06 to be used also as rdma clients, explain to agent update efs tracker. make sure if client is booked, can't be used for cluster(s)".

What holds:
- fcstor003, fcstor004, fcstor005 and fcstor006 may run EFS mounts as RDMA clients. fcstor007 to fcstor015 stay servers only (D114).
- A host checked out as a client cannot be taken into a cluster while booked, and the reverse; the EFS tracker enforces both.
- A mount on these hosts goes under `/tmp/efs/mounts/<run>/` (the coordinator's choice: D114 gives fcstor `/tmp/efs` and no `/data1/efs`; `/data1/NN` holds stores). The client uses the host's libfuse 3.18.3 (D116) at `~/efs/libfuse/3.18.3` on the shared home unless a local copy is deployed.
- Owed: harnesses that refuse mounts outside `/data1/efs/mounts` (devel `f8a3ca3f0` and the rehearsal's fixes) must accept `/tmp/efs/mounts/<run>` on these four hosts only.

Amends D114's role and mounts rows.

## D116 — One libfuse, 3.18.3, deployed once per host; all testing for alpha 1.0 and later uses it (user, Dec 11)

The user, Dec 11, in fable's chat: "i want to make sure you configure or document somewhere that we always use the same fuse client, always local, always the latest, the process for getting that fuse client needs to be documented so, that a agent get's it quickly, the fuse clientin fact, once deployed on the hosts, we dont need to repeat that work, until we change the fuse client"; on fable's proposal: "yes, go ahead with libfuse"; and later: "all testing for alpha >= 1.0 is done using libfuse 3.18.3".

What holds:
- The pin is `scripts/deps/libfuse.version` (3.18.3, the newest upstream release when pinned). A newer version is a deliberate step on all hosts at once, by the user's word.
- Each client and build host holds one build at `/data1/efs/libfuse/<version>/`, made once by `scripts/deploy-libfuse.sh` (a no-op when present). fcstor hosts are servers only and need none at run time; the build host of that group links against `~/efs/libfuse/<version>/` on the shared home. `efs-fuse` always looks in the host's local root first.
- No tree fetches or builds its own libfuse; `make` refuses an empty `EFS_FUSE_PREFIX` (the system fuse3) and a prefix that is not the pin.
- `efs-fuse --version` prints `libfuse <version> io_uring=yes|no` on its second line; the candidate run refuses trees whose lines differ. The system `fusermount3` and the kernel are recorded per host, not pinned.
- How to deploy, build against it, check it and change it: [libfuse](../how-it-works/libfuse.md).

Fable's reading, labelled as fable's: a gate, measurement or evidence run counting for alpha 1.0 or later with a client on another libfuse (the system fuse3, or an older private build) does not count; it is rerun or marked. This amends the libfuse row of D114. The io_uring transport is D115's (alpha 1.2); today no deployed host has it.

## D115 — The io_uring transport test of the mount goes to alpha 1.2 (user, Dec 11)

Release moved (Dec 13, wave 532): the user moved K254 to alpha 1.3 ("yes move them"); alpha 1.2 holds only the storage engine and fragments (alpha 1.1 since [D123](#d123--alpha-11-and-alpha-12-swap-their-contents-the-storage-engine-and-fragment-redesign-comes-first-user-dec-13)).

The user, Dec 11, in fable's chat: "add a "K" for alpha 1.2 to test fuse io uring". [K254](k/K254.md) already owes that test, so it is retargeted, not duplicated: from alpha 1.1 (D87) to alpha 1.2. What it owes: the mount over libfuse 3.18's io_uring transport, a functional gate and a rate comparison against the default `/dev/fuse` transport on the same host and build. It does not block alpha 1.0; alpha 1.0 mounts only over `/dev/fuse`. Prerequisite: a host whose kernel offers the transport and a libfuse built with liburing; both need root installs the user has not approved, so nothing is installed now. The user did not answer whether liburing goes on every host; by fable's reading, io_uring is not an alpha 1.0 matter, so the libfuse deploy records `io_uring=yes|no` per host and refuses nothing.

## D114 — Where things go on the test hosts: fcstor are servers only; per-commit source, binaries and logs (user, Dec 11)

The user, Dec 11, in fable's chat, agreed a table ("the table looks good"). What holds:

| | fcstor003 to fcstor015 | every other host |
|---|---|---|
| role | EFS servers only: no mounts; fcstor003 to fcstor006 may also be RDMA clients (D117) | anything allowed |
| stores | `/data1/NN` directly | `/data1/efs/runs/<run>/` |
| mounts | none; on fcstor003 to fcstor006 as clients `/tmp/efs/mounts/<run>/` (D117) | `/data1/efs/mounts/<run>/` |
| source and compiling | `~/efs/src/<commit>/` | `/data1/efs/src/<commit>/` |
| cluster binaries | `/tmp/efs/bin/<commit>/` | `/data1/efs/bin/<commit>/` |
| private libfuse (amended by D116) | `~/efs/libfuse/<version>/` on the shared home, for building only | `/data1/efs/libfuse/<version>/`, built once per host |
| logs and profiles | `/tmp/efs/logs/<commit>/<run>/` | `/data1/efs/logs/<commit>/<run>/` |
| test scratch space | `/tmp/efs/runs/<run>/` | `/data1/efs/runs/<run>/` |

The user's own words cover: fcstor hosts are servers only, stores directly in `/data1/NN`; other hosts' stores under `/data1/efs/runs`; source on fcstor in `~/efs/src`, elsewhere `/data1/efs/src`; `/tmp` only on fcstor; per-commit directories for binaries and logs; missing directories are created; cleaning is done by the next session at check-out, not at release ("a new session after release and new checkout will clean"). Fable's, shown in the table and not objected to: `<commit>` is 12 characters, plus a suffix for a patched build; libfuse beside the binaries; fstor007 is the client host for both fcstor clusters, one at a time for measurements. Home on fcstor is NFS shared across nodes, so one build in `~/efs/src` serves all; binaries are copied per node. On the VMs (efs1-3, xefs1-3) the efs account has full sudo and may run root POSIX tests, which must leave nothing the efs account cannot remove. This answers the open mount-path question for fcstor011-013: no mounts there.

## D113 — More drives must never make an operation slower: software uses every store in parallel (user, Dec 11)

Release of its rows changed by the user's scope decision, delegated to fable (Dec 13, wave 535): K340 and K331 move with the alpha 1.2 storage work.

The user, Dec 11, in fable's chat, on the K339 finding that 14 stores per member wrote slower than 4: "it makes no sense to me, that more stores make read or write or meta data ops slower, that's a total any pattern.. more drives provide more raw perfirmance, the software needs to fully utilize that in parallel manners, more drives obviously also provide more capacity". What holds: a read, write or metadata rate that falls as stores per member rise is a defect, not an observation. A design that uses one store at a time for one mount where more are present is a defect against this rule. [K340](k/K340.md) (a per-fragment cost that grows with the store count) and [K331](k/K331.md) (one mount's fragment stores one at a time per member) are defects under it. Standing check proposed by fable, not yet built: the same write, read and create test at two store counts per member, the rate with more stores equal or higher. Whether either row blocks alpha 1.0 is the user's to say; not asked yet.

## D112 — K256 and K300 block alpha 1.0: find and fix the cost of one member leading both metadata groups (user, Dec 11)

The user, Dec 11, in the coordinator's chat, asked whether the slowdown when one member leads both metadata groups should block alpha 1.0: "Yes, find and fix". What holds: [K256](k/K256.md) (the create rate about halves with that placement) and [K300](k/K300.md) (seven RDMA mounts run into their test limits with it) both block alpha 1.0. The answer is a found cause on the member and a fix with a red-before, not a published limit. A leader spread that only avoids the placement is not by itself the fix; it may come with one if the cause cannot be removed, by a further ruling.

## D111 — The coordinator owns K208 again; D77 superseded (user, Dec 11)

The user, Dec 11, in the coordinator's chat, after a table of the rows still open for alpha 1.0 listed K208 as another agent's: "k208 is also yours". What holds: [K208](k/K208.md) is the coordinator's row and still blocks alpha 1.0. [D77](#d77--k208-is-built-by-another-agent-the-coordinators-wait-on-progress-fix-is-dropped-user-dec-2) is superseded in its "another agent" part. Nothing from another agent landed since Dec 2: no K208 commit in devel after wave 252, no K208 branch, no Codex checkout with K208 work. The fix dropped on Dec 2 (`/Users/mike/efs-artifacts/k208-wait-fix-20261202/`, 12 lines in `report_dirty_ino_run`) is a starting point, not a patch to apply: `src/client/write.c` has changed by about 7,600 lines since.

## D110 — Observability (per-operation totals, call IDs, span records) goes to alpha 1.2 (user, Dec 11)

Release moved (Dec 13, wave 532): the user moved K302-K308 to alpha 1.3 ("yes move them"); alpha 1.2 holds only the storage engine and fragments (alpha 1.1 since [D123](#d123--alpha-11-and-alpha-12-swap-their-contents-the-storage-engine-and-fragment-redesign-comes-first-user-dec-13)).

"fable questions" relayed a proposal the user had agreed to in its chat: (A) always-on per-operation totals of calls, time, RPCs and commits; (B) a call ID per syscall carried through the client, members and forwards; (C) one span record replacing about 17 EFS_*_TRACE/PROF/OBS switches; (D) a fixed stage list with named wait reasons; (E) an OTLP exporter and join script for Grafana. No OpenTelemetry SDK, collector or new dependency; per-thread state only on the hot path, no global atomic collectors (the user's constraint). Fable suggested alpha 1.1 except piece A. Asked "Which part of the observability work goes in alpha 1.0?", the user answered "they all go into alpha 1.2". What holds: [K302](k/K302.md) does not block alpha 1.0 or 1.1; no session before alpha 1.2 work begins.

Addendum (Dec 11, wave 391): split into seven rows, all alpha 1.2, from fable's draft on the user's words "prepare all changes needed to telemetry into \"K\" for alpha 1.2": [K302](k/K302.md) totals, [K303](k/K303.md) call ID, [K304](k/K304.md) span record, [K305](k/K305.md) stages and named waits, [K306](k/K306.md) retiring the 22 switches, [K307](k/K307.md) exporter, [K308](k/K308.md) the no-global-atomics gate. The user's words in fable's chat, now part of D110: OpenTelemetry only "after the fact" (no SDK, collector, network export or dependency in `efsd`, `efs-fuse` or the tools); "no global atomic collectors". The operator log (`efs_telemetry_log`) stays as it is.

## D109 — P24 is a published limit: a hung metadata leader holds another mount's call 30 s (user, Dec 11)

Asked "P24: when one metadata leader hangs (not stopped, not killed), another mount's call that needs a file's cache rights through that leader is held 30 s, then fails with EIO (D78). Publish that as a known alpha 1.0 limit, or fix it?", the user answered "Publish as limit". "fable questions" leaned the same way, consistent with D78 (an error after the no-progress budget, no automatic take-over) and D103. What holds: [P24](../using/alpha-1.0-posix.md) is a published limit, no code. The member stop that waits beside a hung leader stays its own row, [K268](k/K268.md).

## D108 — The coordinator owns K236 again; D76 superseded (user, Dec 11)

The user, Dec 11, in the coordinator's chat: "i want you to own again k236, take over or migrate over the existing works, make sure it makes sense with what's in devel", and then "Go" on the plan that "fable questions" signed off with four changes (`.claude/coord-scripts/k236-plan-20261211.md`, outside Git). What holds: [K236](k/K236.md) is the coordinator's row, and its sessions are the coordinator's. [D76](#d76--k236-blocks-alpha-10-and-is-built-by-another-agent-not-by-the-coordinators-sessions-user-dec-2) is superseded in its "built by another agent" part; K236 still blocks alpha 1.0. D74, D78, D83, D86, D88 and D92 stand. Nothing was in flight to migrate: the fork that built it has been archived since Dec 8, and no branch or Codex checkout holds K236 work. Owed: a verification session (mandatory red-before on the Dec 2 build, every cell of the original series on devel, two new checks: shared-mode `stat()`/`read()` freshness and an `mmap()` writer) and a K236 candidate plan line.

## D107 — K301 blocks alpha 1.0 (user, Dec 11)

Asked, after "fable questions" relayed the user's request to fix K301 and make it blocking, "Record K301 as blocking alpha 1.0 and start its fix session?", the user answered "Yes, both". What holds: [K301](k/K301.md) blocks alpha 1.0. In POSIX terms: a `chmod()`, `utimensat()`, `rename()` or `unlink()` by path within about 13 ms of `close()` on the same mount takes 33 to 44 ms instead of about 9, because a call parked on the mount's own delegation release re-checks only on a 20 ms timer. The fix wakes the parked call when that release completes; the 20 ms stays only as the fallback.

## D106 — K186 is published limit P30; D66 amended (delegated by the user to fable questions, Dec 11)

The user, Dec 11, in the coordinator's chat: "ask 'fable questions' to make a decision" on K186 (one `read()` over 1 MiB racing another mount's truncate returns old bytes cut short, or old then new bytes on a rewrite), after the K186 design session had relayed the same request. Fable's decision: option A, publish it as limit [P30](../using/alpha-1.0-posix.md), no code, not blocking. Reasons: no sound client-only fix exists (two adjacent 1 MiB `pread()`s reach the client exactly like one 2 MiB `read()`); the only fix that keeps D66 makes `ftruncate()` wait on other mounts' open files (an unbounded block or deadlock, [K236](k/K236.md)'s area); every returned byte is a true byte of the old or new file. Measured ([design page](2026-12/k186-design-20261211.md)): 978 short reads over 592 truncates on EFS; local XFS 0 of 9,212; ext4 buffered 75 reads with zeros inside. [D66](#d66--one-read-must-not-return-old-data-cut-short-by-another-clients-truncate-also-when-the-kernel-splits-it-user-nov-27) now holds per request: a `read()` of at most 1 MiB into one page-aligned buffer returns the old file or the new one. This is a published limit, not a parked rare defect: D67 does not apply (it fails on demand). `scripts/evidence/k186/race.py` stays as the characterisation of the limit.

## D105 — Recovery verification is driven by metadata (K295) (user, Dec 10)

Note Dec 11: [K295](k/K295.md) was closed unresolved (user, relayed by fable questions); nothing is built on this decision. It stays as the recorded principle for any later recovery verification.

The user, Dec 10, to fable questions about [K295](k/K295.md) (recovery reads each fragment payload twice: a disk walk proves every file, then a metadata walk proves every referenced fragment again): "why don't we only do 2." (the metadata-driven check) and "meta data, is the source of truth, not fragments that may or may not exist". Relayed by fable; recorded on the user's "Yes, record D105" in the coordinator's chat. Direction: recovery verifies each fragment the metadata (including admitted tickets) refers to, once; a file no metadata names is garbage, removed by a name-only walk. This is preferred over a table of remembered proofs. Not yet checked in the source: fragments written but not committed at a crash, the K110 barrier history, duplicates in a second root. Alpha 1.1 work (K295 is another agent's row); no code yet.

## D104 — K297 blocks alpha 1.0 (user, Dec 10)

The user, Dec 10, asked whether [K297](k/K297.md) (reclaim removes a chunk or a packed segment while a recovery proof guards it, reported by another agent) blocks alpha 1.0: "Yes, it blocks". It stays OPEN with "Blocks alpha: yes".

## D103 — K294 is the published limit P25: kept, D102 withdrawn; automatic fencing goes to alpha 1.1 (delegated by the user to fable questions, Dec 10)

Moved to alpha 1.2 by [D157](#d157--fixes-deferred-past-alpha-10-go-to-alpha-12-alpha-11-is-performance-work-user-dec-18); the heading and the quoted words keep the original "1.1".

The user, Dec 10, in the coordinator's chat: "ask 'fable questions' for a decision" on K294's four options. Recorded as the user delegated to fable questions, per the coordinator's chat; fable told the user its answer in its own chat so the user can overrule it. Its answer: option A. [K294](k/K294.md) is P25 exactly (a mount killed while holding a file's cache rights blocks that file for others, -1 `EIO` after 30 s on every try, until `efs-mgmt raft-session fence`); a control without a full member behaves the same, no data is lost or misreported (after the fence the file reads as stored, size 0). D59 and D78 stand; [D102](#d102--k294-blocks-alpha-10-user-dec-10) is withdrawn and K294 no longer blocks alpha 1.0. Conditions: P25's text gains the `ENOSPC` case, the duration and the command; the operator must be able to find the session to fence ([K296](k/K296.md) where that is missing); automatic fencing of a silent session (design at tag `archive/k129-auto-fence`) goes on the alpha 1.2 list as the fix for K294, P25 and K129, so this is a deferral, not a closure.

## D102 — K294 blocks alpha 1.0 (user, Dec 10)

The user, Dec 10, asked "Should K294 block alpha 1.0?": "Yes, it blocks". [K294](k/K294.md): after close() returned ENOSPC and the writing mount was killed, stat() and read() from another mount return EIO. It stays OPEN with "Blocks alpha: yes". Withdrawn the same day by [D103](#d103--k294-is-the-published-limit-p25-kept-d102-withdrawn-automatic-fencing-goes-to-alpha-11-delegated-by-the-user-to-fable-questions-dec-10).

## D101 — K293 blocks alpha 1.0 (user, Dec 10)

The user, Dec 10, asked "Should K293 block alpha 1.0?": "Yes, it blocks". [K293](k/K293.md): unlink() of a symlink returns ENOENT while another mount's rename() onto that name is in progress, and the name stays. It stays OPEN with "Blocks alpha: yes".

## D100 — K290 does not block alpha 1.0 (user, Dec 10)

The user, Dec 10, asked whether to open K290 for one-at-a-time forwarded PREPAREs in cross-group renames: "Yes, not blocking". [K290](k/K290.md) opens with "Blocks alpha: no".

## D99 — K289 blocks alpha 1.0 (user, Dec 9)

The user, Dec 9, asked "Should K289 block alpha 1.0?": "Yes, it blocks". [K289](k/K289.md): the first mount of a newly formed cluster fails with "cluster not formed" in about 3 of 200 starts. It stays OPEN with "Blocks alpha: yes".

## D98 — K285 option 2, K286 option 1, the coordinator's session builds; K287 and K288 block alpha 1.0 (user, Dec 9)

The user, Dec 9, answering four questions on the [K285/K286 design note](2026-12/k285-k286-design-20261209.md):

- [K285](k/K285.md): "Option 2: readers work". While a mount holds bytes whose flush was refused `ENOSPC`, a read-only `open()` and `read()` succeed on every mount (the owner reads its own bytes); an `open()` for writing or `O_TRUNC` returns -1 `ENOSPC`, never `EIO`. The row's invariant becomes: *`open()` never returns `EIO` for another call's refused flush; a read-only open succeeds; an open for writing may return `ENOSPC`.*
- [K286](k/K286.md): "Option 1: stored size". Another mount's `stat()` reports the stored size and mtime, matching its `read()`; the owner keeps its own. This removes the peer-visible size of `8f1e2874a` and keeps the K190/K201 rule that a size never covers unstored bytes.
- Builder: "My session may build". The coordinator's session builds both, in K236's delegation code, as an exception to [D76](#d76--k236-blocks-alpha-10-and-is-built-by-another-agent-not-by-the-coordinators-sessions-user-dec-2) for these rows, coordinating the touched lines with the other agent.
- "Both block": [K287](k/K287.md) (the owner's `pread()` returns `ENOSPC` after another mount only read the file) and [K288](k/K288.md) (another mount's `truncate()` returns `EIO` after 8 s, `chmod()` after 30 s, beside refused bytes) block alpha 1.0.

## D97 — K285 and K286 block alpha 1.0 (user, Dec 9)

The user, Dec 9, asked "Should K285 and K286 block alpha 1.0?" after the coordinator opened them from K284's limits: "Yes, both block". [K285](k/K285.md): `open()` returns `EIO` while a mount holds bytes whose flush was refused `ENOSPC` (a writer's open on another mount, the owner's own reopen). [K286](k/K286.md): `stat()` on another mount reports a size that `read()` does not return for a file whose first flush was refused. Both stay OPEN with "Blocks alpha: yes"; each needs a design choice before its fix.

## D96 — K284 blocks alpha 1.0 (user, Dec 9)

The user, Dec 9, asked "Should K284 block alpha 1.0?" after the coordinator opened it from the K274 gate: "Yes, it blocks". [K284](k/K284.md): after mount A's `fsync()` returns `ENOSPC`, mount B's `read()` of the file returns `EIO`, also after space is freed (3 of 4 runs, on devel too). It stays OPEN with "Blocks alpha: yes".

## D95 — K260, K261 and K274 move to alpha 1.1 (user, Dec 9)

Dec 13: K261 and K274 are alpha 1.2 since D123.

Release of its rows changed by the user's scope decision, delegated to fable (Dec 13, wave 535): K260 moves to alpha 1.3 (findings only); K274 keeps its label.

The user, Dec 9, after the coordinator explained the three unmerged attempts: "move these "K" to alpha 1.1". This replaces [D91](#d91--k260-and-k261-block-alpha-10-user-dec-7) for alpha 1.0: [K260](k/K260.md) (sequential `write()` stalls on the file's publication slot) and [K261](k/K261.md) (PUT ticket admission time) no longer block alpha 1.0, and [K274](k/K274.md) (a chunk rewritten in pieces reads its old data) moves with them. All three stay OPEN as alpha 1.1 blockers, under the alpha 1.1 exit checklist; their `Blocks alpha: no` follows D87/K254 (that field counts alpha 1.0 blockers). Nothing in alpha 1.0 depends on them: each is a write-speed item with no wrong byte, errno or lost data known. The tried changes are kept as bundles ([ledger 20261209-101](2026-11/ledger/20261209-101-branch-bundles.md)).

## D94 — K257: after one upload of a flush fails, the uploads already queued beside it finish (coordinator, Dec 8)

[K257](k/K257.md)'s rolling uploads refill the upload window as each upload ends. When one upload of an `fsync()` or `close()` fails, the uploads already started beside it run to their end instead of being abandoned; no new upload starts after the failure is seen. In POSIX terms nothing an application sees changes: `fsync()` and `close()` still return -1 `EIO`, and after that error the file's unflushed range is unknown (P29). The K257 gate checked on a mount that another mount's later `pwrite()` plus `fsync()` was never overwritten (V2 read on the writer's old and new descriptor, on the other mount after unmount, and on a new mount; 16 rounds per tree, failure at chunk 33 or 60 of 256), and that no `read()` differs from the previous code. Only the unit harness (mode 13 of `tests/test_k257_rolling_flush.py`) pins the difference. Ruled acceptable by the coordinator at the merge (wave 337), as K257's session asked.

Confirmed over hardware RDMA (Dec 8, wave 338): with a member stopped and its upload failed, `fsync()` returned -1 `EIO` and the later committed version matched on all 96 chunks on the writer, a peer and a cold mount. With a member stopped and no upload failing, `fsync()` returned 0 through degraded (2 of 3) writes and every read returned the right bytes; that is the 2+1 design, not an error case.

## D93 — K252: an O_SYNC or O_DSYNC write() returns what fsync() of that file would return (ruled at the user's request, Dec 8)

While building [K252](k/K252.md)'s fix (a cached `write()` whose upload fails returns the count; the error comes from the next `fsync()`/`close()`), its session found that `efs_fuse_sync_write_result` returns the count for an `O_SYNC` write whose sync failed (`683301de8`, pinned by `test_write_budget`), because cached mode cannot take the bytes back: a program can be told its bytes are on stable storage when they are not. The coordinator put "-1 EIO, like Linux" or "Take the bytes back" to the user; the user answered "ask "fable questions" what to do", and that session ruled: **an `O_SYNC` or `O_DSYNC` `write()` is `write()` followed by `fsync()` of that file and returns what that `fsync()` would return**; a failed upload or publication gives -1 `EIO` (or the sync's errno), on the cached and the direct route alike.

Its reasons: returning the count for bytes that are not stored is silent loss of acknowledged data; POSIX promises nothing about the content of a range after `write()` returns -1 `EIO` (the program treats it as unknown and rewrites it), as on Linux. D53's words are about `unlink()`, `rename()` and truncate taking effect after a reported failure; "unchanged after a failed call" for `write()` was the coordinator's extension of D53, not the user's words, so D93 overrides no decision of the user. Taking the bytes back (an undo of range, size and mtime against other flushers and reclaim) is left as a possible row after alpha.

Conditions: after the -1 the bytes stay marked unstored, and a later `fsync()`/`close()` returns 0 only if they were then stored (never "error once, then 0 without storing"); D86 unchanged (bytes the members refuse for good are discarded); no short count unless a prefix is known stored; D64 (the wait is on progress); `test_write_budget`'s pin and section 56 of the K171 close-flush page are rewritten, with the count returned on devel as the red-before; a limits row: after an `O_SYNC`/`O_DSYNC` `write()` returns -1 `EIO`, `read()` on that mount shows the new bytes and a retry may still store them. The price, in one line: a failed `O_SYNC` `write()` returns an error, but its bytes can still appear in the file later; the program must rewrite that range, as on Linux.

## D92 — K005: an operator's fence alone releases the fenced session's cache rights (ruled at the user's request, Dec 8)

Candidate 2 failed [K005](k/K005.md): mount A holds `flock(LOCK_EX)` and a file's write-cache right and is stopped; the operator fences A's session; mount B's `open(O_RDWR)` returns EIO after 30 s, since the K236 merge `c788b9780` (candidate 1 opened it). K236 releases the right only after a second operator command, `raft-session attest-terminated`, which the operator cannot truthfully give for a client that is cut off but alive. The coordinator put "Fence releases it" or "Fence plus attest" to the user; the user answered "ask "fable questions" on what to do", and that session ruled: **a completed fence releases every cache right of the fenced session (UUID, epoch)**; the K005 test stays as it is and is the red-before. D78 is not touched (a fence is the operator's act, not an automatic take-over); D59 again holds as one command.

The price, in POSIX terms: on the fenced mount only, between the fence and its next contact with a member, its `read()` can return bytes older than another mount has since stored and its `write()` can return a count for bytes that are never stored; its unflushed bytes are lost and its `fsync()`/`close()` return EIO (D86). No other mount sees wrong data. Conditions set by the ruling: rights bound to (UUID, epoch), no revival on a new epoch; on its first contact after the fence the mount drops its rights and stops serving reads from its cache; a mount without member contact for the D64 no-progress budget stops serving from its rights (or the limit says the window is unbounded until the client is stopped); both metadata groups agree before B is admitted; a fence that did not complete never looks like success; tests and limits row P25 that assert fence plus attest change with it.

Supersedes the "approved recovery contract" of fence plus attestation in `docs/testing/k236-delegation-20261202.md` (line 169). The coordinator found no user decision for that contract: the word comes from the K236 work record written in commit `3fbfc8463` (Dec 2); it is not in this register. The coordinator's reading, not the user's words: the work goes to the K236 session.

Addendum (Dec 8, wave 329, coordinator, from the build): the release point is the fence's FINISH step (its receipt), before cleanup; the fence also ends the fenced session's metadata barrier (`truncate()`; `unlink()` takes none in the mount). The fenced mount's `read()` returns -1 `EIO` once it knows it is fenced, also on a descriptor opened before the fence; it learns that from a refused call or the recall poll, and it uses no cache right without an ACTIVE session proof younger than the D64 budget (30 s, on a clock that counts suspend). `raft-session attest-terminated` is removed. Outside the bound: mapped pages already in the kernel; a paused VM whose clock stops.

Addendum (Dec 29, 1.0.3, [release notes](../release-notes/alpha-1.0.3.md)): for a `read()` answered from the mount's kept view
the session proof must be younger than 1 s, not 30 s (K668); other uses of a cache right, `stat()` among them, keep 30 s.

## D91 — K260 and K261 block Alpha 1.0 (user, Dec 7)

Asked by the reviewing session on Dec 7 (relayed to the session that wrote this entry), "Did you designate K260 and K261
as Alpha 1.0 blockers?", the user answered: "Yes, both block". Commit `2e2b21186` had recorded the designation without a
decision entry.

[K260](k/K260.md) (dirty-cache insertion stalls sequential FUSE writes) and [K261](k/K261.md) (PUT ticket admission
dominates the write drain) block Alpha 1.0 by this decision. [D50](#d50--k32-moves-to-stage-3-user-nov-10) stays as it
is for K32 (blocks alpha: no). No general rule for other Stage 3 rows is decided.

## D90 — pwrite() on an O_APPEND descriptor appends, as on Linux (user, Dec 7)

Asked by the coordinator after candidate 2 (`d1b39f19b`) failed the POSIX suite case `o_append_pwrite_absolute`:
a file holds `aaaa`, a descriptor opened with `O_APPEND` calls `pwrite(fd, "ZZ", 2, 1)`, which returns 2 and leaves
`aaaaZZ` (size 6). POSIX says the bytes go to offset 1 (`aZZa`, size 4); Linux appends on every file system and
documents it as a bug of its own. EFS behaved the same on both candidates; Codex's commit `75da42e67` (Dec 4) had
changed the test to require the POSIX result. Question: "For pwrite() on an O_APPEND descriptor, which behaviour
should the test require?" The user's answer: "Linux: append, limits row". The test requires the Linux result again,
`pwrite()` does not move the descriptor's offset in either case, and the limits page carries the deviation as P26.

## D89 — three write-publication improvements block alpha 1.1 (user, Dec 7)

Dec 13: these rows are alpha 1.2 blockers since [D123](#d123--alpha-11-and-alpha-12-swap-their-contents-the-storage-engine-and-fragment-redesign-comes-first-user-dec-13).

Release of its rows changed by the user's scope decision, delegated to fable (Dec 13, wave 535): K258 and K259 move to alpha 1.3 (no fix built or measured).

The user's preceding request was: "what do you see in the **write flushing/publication  path using the graphify skill that could be improved?**"
After the review identified rolling uploads, per-inode dirty discovery and
shorter publication-snapshot locks, the user instructed: "create three new K for each of these three, they are blocking alpha 1.1, put enough instructions so a less talented agent can do the coding work".

This records the user's decision, not a new question or inferred approval to
start coding. [K257](k/K257.md), [K258](k/K258.md) and [K259](k/K259.md) are OPEN
Alpha 1.1 blockers. Their `Blocks alpha: no` fields follow D87/K254: that field
counts Alpha 1.0 blockers. The Alpha 1.1 exit checklist owns their release gate.
The implementation guidance, interpreted by the reviewing agent, requires a
shared measurement before source changes, after the coordinator confirms the
active K236/K171/K252 Alpha 1.0 edits to `write.c` have landed. This does not
claim any optimization is implemented, establish a measured speedup, authorize
compact spans or relax durability. The original quote mandates the three
blockers; their technical sequencing is review guidance, not additional words
attributed to the user.

## D88 — efs-bench is fixed to ask for a file's rights; no limit line (user, Dec 7, asked by the K236 fork)

The user, Dec 7, in the K236 fork's session (`local_3766dd74`, under D76), to "efs-bench writes without asking for rights: document it as a limit, or fix it?": "Fix efs-bench". Background (wave 303, by reading): `efs-bench` writes and reports the files it creates without asking for the file's cache rights, as every path of the mount does. In POSIX terms: while the bench writes a file, a mount's `open()` of that file can be given exclusive rights; the mount's later write-back can then store over bytes for which the bench's flush had already returned success, on a healthy cluster. After the fix the bench asks first, so the mount's `open()` waits or shares as it does against another mount, and no acknowledged byte of either is replaced. The limits page gets no line. Built by the K236 fork on its own branch, red-before first ([K236](k/K236.md)).

## D87 — the io_uring transport test (K254) moves to alpha 1.1 (user, Dec 7)

The user, Dec 7: "k254, io_uring is for alpha 1.1". This replaces D82 for alpha 1.0: the run of the mount over libfuse's io_uring transport on amd is no longer a gate for alpha 1.0, and [K254](k/K254.md) is DECIDED with "Blocks alpha: no". Alpha 1.0 mounts only over `/dev/fuse`; the mount never asks for the io_uring transport (`src`, `include` and the Makefile do not mention it), so no call of an alpha 1.0 mount takes that path. For alpha 1.1 the row's work stays as written: on amd, by root, the kernel switch `enable_uring`, liburing and libnuma development files, a libfuse built with the transport, and the mounted suites over both transports.

## D86 — K190 case (i): a mount whose fsync() failed discards the refused bytes and gives the file's rights back (user, Dec 7, asked by the K236 fork)

The user, Dec 7, in the K236 fork's session (`local_3766dd74`, under D76), to "K190 case (i): what should A do with the bytes its failed fsync() left?" with the buttons "A discards them" and "Keep as it is": "A discards them". In POSIX terms: mount A's `fsync()` returns -1 and the bytes it could not store stay in A's cache; until now A kept them and held the file's cache rights, so another mount B's `stat()` of the file returned -1 `EIO`. After this decision A drops those bytes and gives the rights back: B's `stat()` returns the stored size and B reads what the members hold, and A's later `read()` returns the stored bytes, not the refused ones. Linux makes the same choice for a local file system: after a failed `fsync()` the dirty pages are dropped and a retried `fsync()` returns 0 without storing them. Built by the K236 fork, red-before first ([K236](k/K236.md), [K190](k/K190.md)).

## D85 — a new cluster's root directory belongs to whoever forms it (user, Dec 6)

The user, Dec 6, asked who should own a new cluster's root directory: "Whoever forms it". Asked because devel `f5029f8bf` made `open(O_CREAT)`, `mkdir()` and the like by a non-root uid in the mount root return -1 `EACCES`: the root was created uid 0, gid 0, mode 0755, and commit `bffd536ef` (another agent's, correct by POSIX) removed the client's exemption for it, so every cluster test run as an ordinary user failed on the gate hosts (uid 246111). Built in wave 294 (branch `claude/devel-root-owner-a0d730`, head `a3df9a118`): like `mke2fs`'s default, the root is owned by the effective uid and gid of the process that forms the cluster, mode 0755. The owner travels in the replicated formation command (`[now:8][salt:8][uid:4][gid:4][membership]`), so every member stores the same owner; a shorter command is refused. A cluster formed as root still has a root owned by uid 0, so the root-permission tests of `bffd536ef` are unchanged. Reading of the coordinator, not the user's words: if formation runs on a member other than the founder, the root takes that member process's uid; no backward compatibility for stores formed before this.

## D84 — the default fuse3 is a private libfuse, the latest 3.18.x release; the minimum is 3.18.0 (user, Dec 6)

The user, Dec 6: "i want the default to be using now the local fuse client 3.18.latest". Built in wave 293 (branch `claude/libfuse-318-default-bdedc3`, head `282c6948d`): a plain `make` builds the newest `fuse-3.18.Y` release tag (today 3.18.3, commit `3dbcfce64ba0`, checked in `scripts/deps/build_libfuse.sh`) into the tree's `deps/libfuse` when it is missing and links `efs-fuse`, the client harnesses and the fault clients against it (rpath); a later 3.19 is not taken by default, `LIBFUSE_VERSION` still names any release at or above the floor. The system fuse3 is used only when asked for with an empty `EFS_FUSE_PREFIX=`, and must then be 3.18.0 or newer. The gate scripts (`scripts/wave_gate.sh`, `scripts/make_test_summary.sh`) build against the tree's own `deps/libfuse`; the shared prefixes `/data1/efs/deps/libfuse` (node9900) and the fstor007 shim are no longer used. Reading of the coordinator, not the user's words: this replaces D81's floor of 3.17.4; the minimum is 3.18.0 because the default series is 3.18. Not changed: the offline tarball route has no pinned 3.18 sha256 and refuses every version (pinning one needs a download the user has not approved); libfuse is built without the io_uring transport where `liburing.h` is absent, which was the case on xorinox, node9900 and fstor007 (nothing installed; [K254](k/K254.md)). Proof: fresh-tree `make -j8` rc 0 on xorinox, node9900 and fstor007 (libfuse 3.18.3 into `deps/libfuse`, `efs-fuse` linked to it); `make test` on xorinox failed exactly devel's eight known tests and nothing else; no gate.

## D83 — K236: a mount gets a new file's cache rights inside the create; existing files keep the cost of their first writes (user, Dec 5, relayed)

Not said to the coordinator: relayed on Dec 5 by the session that builds [K236](k/K236.md) (D76). That session put the cost of a new file on one mount to the user with the buttons "Rights at create" and "Accept the cost"; by its account the user answered: "Rights at create". The coordinator read the two option rows in that session's record. The chosen one: "`open(O_CREAT|O_EXCL)` grants cache rights in the create itself, since no other mount can have the file open. New files should return to about devel's cost; existing files keep today's cost on their first writes." The other: "Nothing to build; small-file workloads run at about a quarter of devel's rate." By the relaying session's account its message also named two more ways (rights at every `open()`; asking at the first `write()` instead of the third) and said that the chosen way was not built and not measured. The figures shown were that session's own runs on amd (three members over TCP, one mount, three runs, devel `d5339b8c1` against branch head `ab7f2dd16`); one cycle is `open(O_CREAT|O_EXCL)`, N `pwrite()` of 4 KiB, `close()`, in ms per file, devel against branch: 1 write 0.83 to 0.88 against 0.96 to 1.14; 2 writes 0.87 to 0.91 against 1.67 to 1.81; 3 writes 0.84 to 0.94 against 3.28 to 3.44 (1,065 to 1,149 against 288 to 300 files a second); 8 writes 0.85 to 0.97 against 3.17 to 3.41; one write of 1 MiB 2.95 to 3.03 against 3.43 to 4.02. The cause, by that session's page: on the branch a mount gets a file's cache rights on its third data call; its first two `write()` calls store their bytes and their record before they return, and the third asks the members for the rights; from the fourth call on a `write()` costs what it costs on devel. What the cost buys is D74. Reading of the coordinator, not the user's words: for a new file the grant inside the create replaces the third-call rule; for a file that already exists a mount's first writes keep the measured cost, and that cost goes on the [limits page](../using/alpha-1.0-posix.md) with re-measured figures when the work lands (the coordinator's earlier ruling to the owner, that no row may stay slower than devel's range, no longer holds for those rows); the new-file rows and the create itself are still held to devel's range, and whatever stays above it goes to the user from the owner. Not covered by the option's words: an `open(O_CREAT)` without `O_EXCL` that makes a new file (`O_CREAT|O_TRUNC`, as a shell redirection, `cp` and `tar` use); the measurement used `O_EXCL` only, and the owner has to say which creates get the rights and measure that form. Asked of the owner with the build: what a mount that dies leaves behind, since rights at create can cover every file a mount created and has not given back, where the third-call rule covers only files with three data calls (D59 and D78 say what another mount's call gets then). Not decided here: the case of [K190](k/K190.md)'s test in which another mount's `stat()` returns `EIO` while a live mount keeps bytes its `fsync()` reported lost (asked by the owner, not answered); the one extra request of `stat()` and the slower first two `pread()` calls of a file, which were in the message as figures and were not asked. Nothing of this is built, measured or reviewed.

Addendum to D83 (Dec 5, wave 289, coordinator): two more answers of the user in the owner's session, relayed like the first and read by the coordinator in that session's record. (1) Question: "Build rights at create fully, moving the two extra waits off open()?", buttons "Yes, build it" and "Stop, discuss first". Answer: "Yes, build it". (2) Question: "Accept fewer new files per second at saturation, or cut commits per file first?", buttons "Cut commits first" and "Accept as is". Answer: "Cut commits first". In front of the user at (2), by that session's own runs on amd (three members on one host over loopback, 4 s per shape, branch head `ad2bedd77`): 25 to 55 % fewer new files per second than devel in the shapes where devel runs normally, 8 commits per new file against 3 (12.8 against 5.9 with one 4 KiB `pwrite()`), and four ways with their price: keep as is; drop the give-back of the rights at the last `close()` (three of the five extra commits; a killed mount then leaves every file it created waiting on the operator, not only the files it had open, and another mount's first `open()` of a closed file first takes the rights back); a cheaper give-back for a file that was never written; removing the two commits that tell the other metadata group (the owner sees no safe way). Reading of the coordinator, not the user's words: the answer orders fewer commits per new file before the hand-over. It names no commit and accepts no price. Not decided: which commits go, and whether the give-back at `close()` goes. The owner measures a variant without the give-back as a trial; it becomes the build only on the user's word with its prices shown (what a dead mount leaves behind, what another mount's first `stat()`, `open()` and `ls -l` of a closed file cost, how many rights one mount may hold). The measured tables are recorded when the work is handed over; none was reproduced by the coordinator.

Addendum 2 to D83 (Dec 6, wave 295, coordinator): the user's later answers on the give-back of a new file's rights, relayed from the owner's session (D76) unless said otherwise, each with what it was taken on. (1) "Keep it": keep the give-back of the rights inside the last close commit, taken on the owner's cost table; later replaced by (2). (2) "Take it out": remove that give-back, taken after another mount's `stat()` of a just-closed file returned -1 `EIO` after 30 s on a healthy cluster with it in place. (3) "Accept it": accept the price of rights at create on disk, taken on the owner's amd disk table at `cd728647c` against devel `de9775ccc`, with the leaders split; the answer does not cover existing files, reads, runs longer than 4 s per shape or other hosts. (4) Said to the coordinator directly: "Land removal on top", after the other agent's merge `c788b9780` had brought the give-back into devel: the removal lands on top of devel (wave 295), no revert.

## D82 — a test of the io_uring transport on amd is a gate for alpha 1.0 (user, Dec 4)

Replaced by D87 (Dec 7): the test moves to alpha 1.1. The user, Dec 4, after the coordinator's answer on three features of libfuse 3.18 (io_uring transport, statx, request timeouts): "i want to make sure we dont forget abou riouring, make it a alpah 1.0 gate to test on amd". Recorded as row [K254](k/K254.md), OPEN, blocks alpha: yes. Reading of the coordinator, not the user's words: alpha 1.0 is not declared until the mount has run over the io_uring transport on amd and the result is recorded; the run is a test, with the same suites over `/dev/fuse` beside it; nothing here says that alpha 1.0 uses the transport or that it must be faster, and the default stays `/dev/fuse` unless the user decides otherwise after the result. This overrules, for testing only, the coordinator's verdict of the same night ("later, as a measured candidate"). What the gate costs: amd is the only host of ours whose kernel has the transport (7.0; nuc, xorinox and intel1 run 6.12, the ORCD hosts 5.14, measured), its kernel switch `/sys/module/fuse/parameters/enable_uring` is off and needs root once, and amd is shared with other agents' work. Added Dec 5: amd's system libfuse 3.18.2 was built without the transport, so the run also needs the liburing and libnuma development files on amd (root) and a libfuse built there ([K254](k/K254.md) has the evidence; the first record of this decision's row said the opposite). The statx and request-timeout features are not part of this decision.

## D81 — alpha 1.0 requires libfuse 3.17.4 or newer (user, Dec 4)

Asked by the coordinator on Dec 4, "Raise the minimum libfuse to 3.17.4 for alpha 1.0, as K236 needs?", with the buttons "Raise to 3.17.4" and "Keep 3.16.2", the user answered: "Raise to 3.17.4". The messages above the question gave: the [K236](k/K236.md) branch refuses to build `efs-fuse` below libfuse 3.17.4 (a commit of Dec 3 by another agent, never ruled on); only amd has it (3.18.2), while both gate hosts, nuc, xorinox, intel1, intel2 and the orcd-mini cluster have 3.16.2; on 3.16.2, by the K236 owner's account, no data is wrong, but while one `stat()` waits behind a recall, lookups of other names in the same directory wait too, up to 30 s, and one test fails on every run; by the owner's reading of the upstream source, 3.16.2 builds the INIT reply itself and never sends the flag for parallel directory operations whatever the mount asks for, so the mount cannot repair it; the options without a newer system library were a private 3.17.4 beside the system one (the coordinator's recommendation: an unmodified upstream release, built that way once on node9901), a private 3.16.2 with a one-line patch, or stock 3.16.2 with the stall stated as a limit. Reading of the coordinator, not the user's words: the floor takes effect on devel when the K236 work lands (until then devel builds with 3.12 or newer); the gate hosts get a private 3.17.4 selected with `EFS_FUSE_PREFIX`, and devel is gated once on it before the K236 wave, so that the two changes are not judged together; the download of the release was not given by this answer: asked separately the same night ("OK to download fuse-3.17.4.tar.gz from github.com/libfuse and build it privately on the gate hosts?") the user answered "YES", and then asked: "make it as easy as possible to download the latest libfuse3 from git, when compiling the code!", for which a `make libfuse` target is being built (it fetches the newest release from the official repository, 3.18.3 on Dec 4; 3.17.4 stays the minimum); the orcd-mini cluster and every installation need 3.17.4 from then on (the [guide](../using/alpha-1.0-guide.md) changes with the K236 wave). Not determined: which 3.17.x release first sends the flag; 3.17.4 is the one that was tried. Added Dec 5 (wave 287): `make libfuse` is on devel; it builds the newest release (or a named one, not below 3.17.4) into `deps/libfuse` without root, and installs Meson 1.11.2 and Ninja 1.13.2 with pip into a private folder under `deps/` when the host has neither (the user, asked "May the libfuse build pip-install Meson and Ninja into a private folder on the test hosts?": "Yes, private folder"). Measured on nuc: the INIT reply carries the flag with 3.17.4 and with 3.18.3, not with 3.16.2. Not proven: the pip step under Python 3.9 (the ORCD hosts), and any host other than Rocky Linux 10.

## D80 — K171: `close()` and `fsync()` beside a nonstop rewriter store and report the call's own copy of each unsent chunk (user, Dec 4)

Asked by the coordinator on Dec 4, "Which rule should close() and fsync() follow beside a nonstop rewriter (K171)?", with the buttons "Own copy (B)" and "Stored is enough (A)", the user answered: "Own copy (B)". The message above the question gave the case of [K171](k/K171.md): one thread rewrites a file without pause, another calls `close()` or `fsync()`; today `close()` returns `EIO` after 30 to 50 s on a healthy cluster. It gave two rules that could replace the wait that causes it. A, "stored is enough": at return 0 the bytes written before the call are on the storage nodes, while the report that shows them to other mounts may have been overtaken by a newer write; cost close to none; D73 bears on it. B, "the call's own copy": at return 0 the bytes written before the call are stored and reported, exactly as they were when the call started; cost one 128 KiB copy and one extra upload per unsent chunk on every `close()` and `fsync()`, not measured; in line with D73 and with strict POSIX order. The coordinator recommended B "because it is the strict reading you chose twice before; its cost has to be measured before it lands", said that a third candidate C (the wait ignores chunks first written after the call began) does not fix the two measured shapes and is no alternative, and said: "Neither A nor B is designed in detail or reviewed yet. Your answer picks which one the session designs after the two fixes." Reading of the coordinator, not the user's words: session client-flush designs rule B for K171 after the fixes of [K250](k/K250.md) and [K249](k/K249.md); the design needs an independent review and a measured cost of the copy and the extra upload before any go for a fix; rule A is not built; candidate C stays possible as an addition for `close()` and `fsync()` only. The candidates are written out in [the design note](2026-12/clientflush-close-rule-20261204.md), section 10. Wording, the coordinator's after the independent review of the design (Dec 4, wave 282; the user's choice is unchanged): "its own copy" means, for each chunk that held bytes written before the call, the bytes as the mount holds them when the call takes that chunk, or a newer object already recorded for it; it is not an image of the file at the instant the call started. Every `write()` that returned before the call is in it; writes that land during the call may be. POSIX asks no more of `fsync()` and `close()` ([rule B design note](2026-12/k171-rule-b-20261204.md), sections 2 and 10).

## D79 — fsync() of a partly rewritten file keeps reading the old chunks one at a time; the side-by-side change is dropped (user, Dec 4)

Asked "Drop the fsync change that speeds rewriters but slows whole-file writers?", with the buttons "Drop it" and "Try own workers", the user answered: "Drop it". Background, as the coordinator had laid it out: when a program rewrites part of a chunk of an existing file, `fsync()` or `close()` must first read the chunk's stored content before it can upload the merged chunk, and the client does that for one chunk at a time. A session of the serial-wait work of Dec 4 changed it to read up to 32 chunks side by side on the shared upload workers. Measured on nuc (loopback, one host, disk-bound under the mixed load), medians per `fsync()`: one program alone with 32 rewritten chunks 110.1 ms before and 78.6 ms after; with rewriters and whole-file writers running together, rewriters 0.60 to 0.65 s before and 0.51 to 0.58 s after, but whole-file writers 1.00 to 1.04 s before and 1.15 to 1.18 s after at 8 + 8 threads, and 0.37 to 0.41 s before and 0.53 to 0.57 s after at 2 + 2 threads, because a `write()` batch waits for the same workers. A cap of half the workers for these reads, tried as a patch, did not bring the whole-file writers back and lost most of the gain. No result or errno differed in any run. What holds: the change was never gated or merged; the client reads these chunks one at a time as before; no row is opened for it. It is kept outside Git at `/Users/mike/efs-artifacts/clientflush-piece1-20261204/` (the branch `claude/client-flush-waits-4ad55b` as a bundle at `a6468da9d`, its page with every number, the source patch of 56 added and 35 removed lines; `SHA256SUMS` sha256 `a469b3872c265c44e4c8f5c1e78d61c0c5806c75427de5ac4eecb2e4ce2712f3`); the raw logs stay on nuc under `$HOME/efs-artifacts/clientflush-20261204/`. The second design, these reads on workers of their own, was not built and not measured; the user did not choose it. The session goes on with its two other pieces (the wait of a read beside an upload, and a design note for the append lock).

## D78 — K236: a call that waits on a silent mount follows D64: an error after the no-progress budget, no automatic take-over (user, Dec 3, relayed)

Not said to the coordinator: relayed on Dec 3 by the session the user asked directly to finish [K236](k/K236.md) (a fork of the coordinator's session), for this register. That session asked the user "If a mount holds unsaved data and won't answer, what should other mounts get after 30 s?", with the buttons "Return an error" and "Keep waiting", then explained that keeping the call waiting is the strict POSIX answer and conflicts with D64; the user answered: "so we stick to rule d64". The relaying session's reading, not the user's words: a call of another mount that waits on a silent owner fails with an error after D64's no-progress budget (30 s) and never returns old data, and nothing takes the owner's grant automatically, so D59 stands (only the operator fences a session). This answers the first of the three rulings D76 lists as not decided (a silent mount after 30 s); the paused mount's stale read and the form are not decided here. The coordinator records it as relayed and has told the user so.

## D77 — K208 is built by another agent; the coordinator's wait-on-progress fix is dropped (user, Dec 2)

Superseded Dec 11 in its "another agent" part by [D111](#d111--the-coordinator-owns-k208-again-d77-superseded-user-dec-11): the coordinator owns K208 again; K208 still blocks alpha 1.0.

Earlier on Dec 2 the user had been asked "K208: have the session check a wait-on-progress fix (slow fsync(), never EIO)?" and answered "Yes, check it"; session K204 built and measured it and an independent reader reviewed it. Then the coordinator found test jobs named K208 of another agent on a gate host and asked "Another agent runs K208-named jobs on fstor007. Should my K208 fix continue?", with the buttons "Continue mine" and "Drop mine"; the user answered: "Drop mine". What holds: [K208](k/K208.md) stays OPEN and blocking with the other agent as its owner; the coordinator's fix was never gated or merged and is kept outside Git at `/Users/mike/efs-artifacts/k208-wait-fix-20261202/` (the branch as a bundle at `de0d4a640`, its page, the 12-line source patch, SHA256SUMS) with its measurements in the row; the coordinator assigns nothing more to K208 and records what the other agent lands when it reaches devel.

## D76 — K236 blocks alpha 1.0 and is built by another agent, not by the coordinator's sessions (user, Dec 2)

Superseded Dec 11 in its "another agent" part by [D108](#d108--the-coordinator-owns-k236-again-d76-superseded-user-dec-11): the coordinator owns K236 again; K236 still blocks alpha 1.0.

Asked by the coordinator on Dec 2, "Should strict POSIX order (K236) block alpha 1.0?", with the buttons "After alpha" and "Block alpha", the user answered: "Block alpha". Minutes later the coordinator asked three design rulings for it (what to do with a mount that holds a file's write cache and has not answered for 30 s; how to close the stale read of a paused mount that resumes; cache while alone or never cache); the user answered each with: "k236 is worked on by a different agent, drop it". What holds: [K236](k/K236.md) stays OPEN and blocking; the coordinator assigns no session to it, extends no design and asks no questions about it; what the other agent lands is recorded when it reaches devel. The three rulings are not decided. The design note that session K176 wrote under D74 (revision 4, two independent reads, the second "not buildable yet" with 16 points answered on paper) and its two cost scripts are not on devel; they are kept outside Git at `/Users/mike/efs-artifacts/k236-design-20261202/` (the branch as a bundle at `55fcafc26`, the note as a file, SHA256SUMS).

## D75 — K190: the correct fix lands at 17 to 28% slower extending streams; the speed is a row of its own (user, Dec 2)

Asked by the coordinator on Dec 2, "K190: land the correct fix at 17 to 28% slower extending streams?", with the buttons "Land it now" and "Hold for speed", the user answered: "Land it now". The message above the question gave the measurement of [K190](k/K190.md): with the fix a reader on another mount sees zeros inside the new size in 0 of 300 files (they occur on devel); a 1 GiB stream that extends a file runs at 70 against 83 MiB/s on intel2 and 721 against 1,005 MiB/s on amd; a rewrite in place is unchanged; a cheaper variant had been dropped because a dead writer's bytes appeared in a later hole. Earlier the same day the user had asked "what's the most likely strict posix answer?" and was told that POSIX sets no bound on speed and that the correct fix is the strict answer. The coordinator's reading, not the user's words: correctness of what another mount reads comes before stream speed for alpha; the speed is tracked in [K238](k/K238.md) and does not block alpha.

## D74 — K236: writes of two mounts to one file keep strict POSIX order; a mount caches writes to a file only while no other mount uses it (user, Dec 2 UTC)

Asked by the coordinator on Dec 2, 04:53 UTC (Dec 1, 23:53 on the user's clock), "Which rule should alpha 1.0 have for one mount's unflushed writes against another mount's later writes?", with the buttons "Strict POSIX order" and "State as a limit", the user answered before 04:57 UTC: "Strict POSIX order". The message above the question gave the case of [K236](k/K236.md) (mount A's unsynced 4 KiB `pwrite()` is stored over mount B's later, `fsync()`ed write of the whole chunk, 20 of 20 runs, every call returning 0; B does not read A's unsynced write for 100 s) and three options in a table. The one chosen read: "A mount may cache writes to a file only while no other mount uses it; another mount's read or write first makes it flush", with the cost "A design piece of its own; blocks alpha until built". Not chosen: "Bounded background publish" (dirty ranges published within a short time; inside that window the last flush still wins) and "State as a limit" (writes become visible to other mounts at `fsync()` or `close()`, as on NFS; unsynced overlapping writes: last flush wins). Reading of the coordinator: the rule covers a read on the other mount as well as a write, so both facts of K236 are defects, the stored order and the 100 s in which the other mount does not see the write; an unsynced write may still be lost when its mount or host dies (D70 stands), but it may not go over a later write and may not stay hidden from another mount's `read()`. The price in speed for several mounts writing one file (D48) is not measured; the design note of K236 states it before anything is built.

## D73 — K190: `fsync()` waits until every record of a file's extension is applied; the commit step does not publish the size early (user, Dec 1)

Asked by session K190 in a question box on Dec 1, 16:04:58 UTC, "May the decide step publish size and mtime, so fsync() can return before the resolve?" with the choices "Yes, allow it" and "No, keep waiting", the user typed at 16:06:04 UTC, picking neither: "do what leads most likely to strict posix compliance". The line above the question said that returning from `fsync()` before the resolve breaks `stat()` and `read()` unless the decide publishes the size, and that both speed targets were estimated missed or at the limit. Reading of the session and of the coordinator (the answer names no piece): the form least likely to show a reader anything POSIX forbids is the one in which nothing of the set is published before all of it is applied, so `fsync()` keeps waiting for the resolve and piece B of [K190](k/K190.md) (return after the decide) is not built. The coordinator's ruling of the same morning that allowed it is withdrawn. Cost, measured on the old set build `d7e60acdb` (median of 6 rounds): 128 KiB `write()` calls with `fsync()` every 16 MiB run at 0.83 of devel; a three-chunk new file's `fsync()` and `close()` take about 2.1 and 2.0 times devel's. Correctness of what a reader sees comes before that rate.

## D72 — When a client dies before sending its bytes, a gap below another client's stored bytes reads as zeros; a client's own size never covers its own lost bytes (user, Nov 29)

The case: clients A and B write the same file. B's bytes are stored further along; A dies before the bytes it wrote below them are sent. Another client then reads zeros in A's gap, and they stay. Measured by session K184 with three mounts writing one file (19 of 24 held cases showed zeros; [K190](k/K190.md)), and no design on the table closes it for bytes another mount holds. Asked "Accept zeros in a gap below another client's stored bytes when the writer of the gap dies?", the user answered: "do what's more likely strict POSIX compliant". The coordinator's reading, which decides it: the zeros are accepted. POSIX defines what lies between the end of a file and bytes written further along: a gap that reads as zeros. With A's unsent writes lost, the file is what it would be had only B written: B's bytes at their offsets and zeros below. The alternatives are further from POSIX: a shorter file would drop bytes B stored and may have `fsync()`ed, and an error from `read()` in the gap is nothing POSIX knows for a hole. A local file system after a crash shows the same when B's data was synced and A's was not. What stays a defect, unchanged ([D69](#d69--accepted-bytes-that-a-forced-unmount-of-a-full-mount-loses-must-not-read-back-as-zeros-user-nov-28), D70): one client's own size claim covering its own bytes that are not stored; the 10 held cases on devel were of that kind and must go to 0. The same principle is applied to two `O_APPEND` writers until measured otherwise: when A dies holding a range below B's finished append, B's record stays where it is and A's range reads as zeros; hiding or discarding B's acknowledged append would be further from POSIX. A failed append of a client that is still running stays a defect ([K191](k/K191.md)).

## D71 — After an extend, bytes above the old size read as zeros, also when a killed writer had published chunks there (user, Nov 29)

The case, measured by session K184 on the K190 server rule together with the K201 client rule (3 of 3 runs per cell on intel2): client A writes 3 MiB, the leader refuses one chunk, A is killed. The file is short, which is correct. Then client B calls `ftruncate()` upward, or `pwrite()` far past the end. B and every other mount now read A's bytes above the old size. POSIX wants zeros there: the bytes between the old end and the new one of an extended file read as zeros. Three facts went to the user with the question: the server had acknowledged those bytes to A as committed; devel shows the same bytes today without any extend, with zeros below them ([K190](k/K190.md)); and the strict fix known at that moment had a livelock risk to measure and two gaps (the tail of a chunk the size ends inside, and `O_APPEND` publications). Asked "After a writer dies, may a later extend show its acknowledged bytes, or must it read zeros?", the user answered: "Zeros (strict POSIX)". What follows. [K190](k/K190.md) has two invariants, both blocking: the published size never covers a byte that is not stored ([D69](#d69--accepted-bytes-that-a-forced-unmount-of-a-full-mount-loses-must-not-read-back-as-zeros-user-nov-28), D70), and no chunk row above the size can become readable through a later extend. A fix that cuts the size after rows were written is not enough by itself, because the rows stay above it. For [K201](k/K201.md) it closes the two designs that send records above the claimed size on purpose; the built shape (the client keeps back records past the first byte that is not stored) stands. The two gaps and a file written by several mounts are measured before K190 closes; each cell that shows bytes needs a fix or an explicit exception from the user.

## D70 — A lost unsynced write leaves the file as if it never happened: the published size never covers a byte that is not stored (user, Nov 28)

For [K201](k/K201.md) the choice was between a shorter file (the size a client publishes never passes the first byte that was accepted but is not stored yet) and an error on the lost ranges (`read()` returns `EIO` there). The user answered: "which ever is more posix compliant?" The coordinator's reading, which decides it: the shorter file. POSIX lets data that was never `fsync()`ed be lost, but what a later `read()` and `stat()` show must be a state the file could have had. With the ordered size every outcome equals "the lost writes never happened": a sequential writer's file ends at the last stored byte, a lost overwrite shows the bytes that were there before, a lost write into a hole shows the hole. Today's result, a size that covers the range with zeros in it, is a state a sequential writer's file never had. The `EIO` rule also never returns wrong bytes where it applies, but it keeps a size that reflects writes which are gone, cannot cover a client that is killed or crashes, and needs new stored state and a protocol change; it is not built. This is how local file systems keep the promise (the size is updated when the data is on disk). What holds: the fix of K201 is the ordered size, with no change to the protocol.

## D69 — Accepted bytes that a forced unmount of a full mount loses must not read back as zeros (user, Nov 28)

The finding: an application's `write()` calls are accepted, the store then fills, the application exits without `fsync()` and without a checked `close()`, the operator forces the unmount, and the client discards what it could not store. Afterwards `stat()` shows a size that covers discarded ranges and `read()` returns zeros there with no error. Asked whether that blocks alpha 1.0, with the coordinator proposing "not blocking" (no `fsync()` had succeeded, the writer had been told `ENOSPC`, and network file systems with client caches behave the same), the user answered: "Blocks alpha". What holds: [K201](k/K201.md) is OPEN and blocks alpha 1.0. Which rule fixes it is D70.

## D68 — The two 12.5 h soak runs are the memory evidence for K183 and K198 (user, Nov 28)

Asked whether the two existing 12.5 h soak runs count as the evidence for the two memory rows, or whether a new soak of at least 12 h is needed first, the user answered: "Accept the runs". What holds: [K183](k/K183.md) and [K198](k/K198.md) take those two runs as their evidence (every judged server process grew less than 0.5 MiB per hour; the client stayed under its stated bounds), together with the cap check that every candidate soak makes on each mount process. The candidate's 4 h soak reads the memory trend NOTRUN by design, and that does not fail it. Owed after alpha 1.0: one soak of at least 12 h (20 h for a noisy member) that leaves the members and one mount unstopped. [Rule and replay](2026-11/soak-memory-rule-20261128.md).

## D67 — Rare defects are parked as known errors (user, Nov 27)

The user, after asking why the work towards alpha 1.0 keeps growing (37 rows opened in eight days, 13 of them on Nov 27): "I think we need a section with rare defects, like known errors, where we park these issues now, only the hardest ones to reproduce." What holds: [known errors](known-errors.md) is that section. A parked row does not block alpha 1.0 and is named in its release notes. The coordinator's reading, not the user's words: "hardest to reproduce" means that no reproducer fails on demand (a few sightings in thousands of operations, or only a tight race between two clients on one file) and that nothing wrong stays stored; a defect that fails on demand, that gives one client an error on a healthy cluster in ordinary use, or that leaves wrong data stored is not parked. Parked on Nov 27: [K186](k/K186.md) (which also settles the question of D66 whether it blocks alpha: it does not) and [K184](k/K184.md). The coordinator parks by this rule and reports it; the user can pull any row back. K184 left the list the same day: its session made it fail on demand and found two exclusive creates of one name both succeeding, so by this rule it blocks again. Also Nov 27: asked "Park the server memory growth (K183) as a known error?", the user answered "Keep blocking". Same day, the user's wording rule for every issue: "issues always need to be explained in posix terms, like how a storage engineer would explain it".

## D66 — One read() must not return old data cut short by another client's truncate, also when the kernel splits it (user, Nov 27)

Amended Dec 11 by [D106](#d106--k186-is-published-limit-p30-d66-amended-delegated-by-the-user-to-fable-questions-dec-11): the guarantee holds per FUSE request (up to 1 MiB); a larger `read()` is published limit P30.

Asked "Accept a large read cut short at a 512 KiB step during another client's truncate?", the user answered "No, a defect". Background: the fix designed for [K185](k/K185.md) makes each read request consistent by itself, but the kernel passes one read() over 512 KiB to the client as several requests; when another client shrinks the file between two of them the application receives old data that ends at a request step, or on a rewrite old bytes followed by new ones. The coordinator had accepted that for alpha as what a local file system also shows; the user decided otherwise. What holds: D65 applies to one application read() as a whole, not to each request ([K186](k/K186.md), which blocks alpha by default; the user was not asked separately whether it does). The coordinator's reading of the consequence, not the user's words: no fix is known that stays inside the client, because the kernel returns the bytes of the earlier requests even when a later one fails; the old version has to stay readable for a reader that began before the truncate, or the truncate has to wait for such readers. Not decided here: which of the two, and what bounds it.

## D65 — A read racing another client's truncate must not return the old length with zeros (user, Nov 27)

Asked "May a read racing another client's truncate return the old length with zeros past the new end?", the user answered "No, a defect". The coordinator had recommended recording it as a known limit for alpha (the state is brief, heals by itself and returns no bytes from anywhere else); the user decided otherwise. What holds: a read that overlaps another client's truncate or shrink returns the file as it was before or as it is after; a length from one moment with data from another is a defect ([K185](k/K185.md), which blocks alpha). Not decided here: how the read obtains one view (the length with the data, or a re-check after the read), and what a read concurrent with an in-place rewrite of the same length may show, which is a different case (new and old blocks mixed while the writer is still writing).

## D64 — A write or close waits on acknowledgement progress, not on a fixed deadline (user, Nov 27)

Asked "May a write or close wait past its deadline while data is still being acknowledged?", the user answered "Yes, wait on progress". Three open rows share the question: [K171](k/K171.md) (close returns EIO because a data flush ran inside the REPORT's 8 s), [K172](k/K172.md) (write returns EAGAIN, a short count or EIO when its 30 s deadline passes on a slow store) and [K106](k/K106.md) (two fixed 8 s waits meet a halted member). What holds: a data flush, a write admission and the waits inside them do not fail because a fixed time passed while fragments are still being acknowledged. They fail when no fragment was acknowledged for one no-progress budget, when the member set cannot serve the data (more members down than the promise covers), or when the request can never fit. A wait ends on an event (an acknowledgement, a member's down-mark, a freed slot), not on a timer. On a healthy cluster with a slow store an application sees a slow write or close, not EAGAIN, a short count or EIO. The coordinator's reading of the consequences, not the user's words: the write deadline in `efs_fuse_write_buf` and the REPORT's 8 s stop being total limits for data in progress; the acceptance-gate change that reached devel on Nov 26 (`ced200c52`, [page](2026-11/k170-acceptance-refusal-20261125.md): an explicit refusal with the exact accepted prefix when the deadline passes, qualified with EAGAIN for 16 of 16 writers at the deadline) keeps its prefix accounting, and its refusal at the deadline is replaced where progress exists, together with the test that expects it. Not decided here: the length of the no-progress budget (the designs propose one attempt budget), and what a writer sees when a drain's outcome stays unknown after that budget; the K172 design must say.

## D63 — The endurance soak gets an RDMA mode (user, Nov 25)

Asked "K015, K029, K043: add an RDMA mode to the 4 h soak, or accept the TCP soak?", the user answered "Add RDMA soak". Three rows owe a sustained run over RDMA that did not exist: [K015](k/K015.md), [K029](k/K029.md) and [K043](k/K043.md) ("the four-hour RDMA soak"); `scripts/soak.py` cleared every `EFS_*` variable and forced `EFS_TRANSPORT=tcp`. What holds: the soak takes a transport option; on the final candidate the 4 hour endurance soak runs once over TCP ([D60](#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24), question 4) and once over RDMA on fstor007 (`mlx5_0`), and the RDMA run is the evidence those three rows wait for. The RDMA run must show that the members really ran on RDMA (the start line `efsd: transport rdma`), or it does not count. The 15 minute rehearsal profile is used to prove the mode before the candidate.

## D62 — K169: a full `.efs` query table evicts its oldest idle stream (user, Nov 24)

Asked "Evict the oldest idle .efs query stream when a server's table is full?", the user answered "Yes, evict". [K169](k/K169.md): when a member's 16-slot query export table is full and at least one stream is idle, a new query takes the slot of the least recently touched idle stream instead of being refused BUSY. A later page of the evicted stream answers STALE, which the command reports as an error; a busy stream is never evicted, and a table with no idle stream still refuses. This changes "a stream is kept until it is closed or its 60 s lease ends" for idle streams only. It is built after the K165 and K150 changes to `src/server/raft_host.c` have landed, together with a count of lease expiries and the fix for a refused close that keeps its session.

## D61 — Alpha 1.0 surface: the proposed operator commands (user, Nov 24)

Asked "Question 6: which proposed operator commands are part of the alpha 1.0 surface?", the user answered "As the audit says (Recommended)". The audit is the Nov 24 table on the [surface page](../using/alpha-1.0-surface.md). **In:** `efsd --writers N` as justified operator configuration (bounded 0 to 64; `0` runs durable I/O inline), `efs-mgmt sync-status`, `pack-compact` and `raft-resync`, and also `raft-session fence` and `raft-append-holders`, which the K129 runbook needs ([D59](#d59--k129-a-dead-append-owner-is-fenced-by-the-operator-only-supersedes-d54-user-nov-21-recorded-nov-24)). **Out:** `shrink-quota` (lowers the running quota only and is lost at restart; `--quota` is the supported way), `raft-step-down` and `data-commit`. This answers run-map question 6. Owed: the surface page, the guide and `operations.md` say the same.

## D60 — Stage 2 run rules: run-map questions 1 to 5 and 7 to 10 (user, Nov 24)

Asked "Stage 2 run rules: adopt my recommended answers to run-map questions 1 to 5 and 7 to 10?", the user answered "Adopt all nine (Recommended)". The questions are on the [run map](2026-11/stage2-run-map-20261122.md#questions-for-the-user). What holds:

| Question | Answer |
| --- | --- |
| 1 | A3 and A4 are reworded to D48 and the Nov 21 rule: the qualified sizes are 3, 6 and 9 members on one host with private ports. The `topology` gate reports the shape and passes on a shape the matrix declares (harness item H2). |
| 2 | Each live harness runs once at its own fixed size. `append-failover`, `k14-torn-read`, `k13-tickets`, `ao-readdir`, `fragment-integrity`, `gc-reclamation`, `d5-expiry` and the soak do not also run at 6 and 9 members (H7 is not built). |
| 3 | `k13-tickets`, `fragment-integrity` and `d5-expiry` run over TCP only (H4 is not built). |
| 4 | The full endurance soak (4 hours, checklist fixture) runs once, on the final candidate. Other runs use the reduced matrix fixture. |
| 5 | After a fix lands post-freeze: scoped reruns (the failed gate, the gates linked to the changed files, and `loopback-3`), then one full run on the final candidate. |
| 7 | "Elections alone place metadata leaders" is the alpha policy, published as a limit with the measured figures. No placement policy is built before alpha (H8 reports the measurement). |
| 8 | A10 closes on the Nov 9 read-only check of `~/git/devops`. The nuc launch default of `EFS_RAFT_APPLIED_INTERVAL_MS` (1000 ms against the built-in 100 ms) is in the user's repository and is not changed by a session. |
| 9 | The D48 ior scaling acceptance (T4, harness H6) runs with Stage 2. |
| 10 | The S2, S5, A8, A11 and A12 re-audits were written before the freeze on devel `f6704c81d` (session S5, [page](2026-11/stage2-documents-20261124.md)); each names its recheck on the candidate. |

## D59 — K129: a dead append owner is fenced by the operator only; supersedes D54 (user, Nov 21, recorded Nov 24)

Asked on Nov 21 whether a dead append owner is fenced by the operator only or by a waiting client, the user answered "A: operator only". That reverses D54 (Nov 13, auto-fence by the waiter). It was recorded in [K129](k/K129.md) (DECIDED, wave 112) and in the runbook, but not here until session S5's audit found the contradiction on Nov 24. What holds: another client's append to a file whose append owner died fails with EIO after about 26 s until an administrator fences the dead owner (`efs-mgmt raft-append-holders` names it, `efs-mgmt raft-session fence` fences it); no client fences another client's session. The limit is published with the alpha notes.

## D58 — K150: build the receipt-window collection (user, Nov 24)

Asked "K150: publish the uncollected receipt rows of a never-fenced session as a known limit?", the user answered "Build the fix". [K150](k/K150.md): a session's OPID, WAIT and lease-edge windows on every inode shard it touched are collected once the client has acknowledged them (an acknowledgement floor on the per-shard local row, a collect step, a fan-out to idle shards; design on the [page](2026-11/k150-receipt-windows-20261121.md)). Session R2 writes a plan against current code first, with the replay argument and the complete list of readers that must consult the floor; the plan is reviewed before any product change. Not decided by the user: whether operator-free fencing of dead sessions is part of it (the page calls it a separate piece).

## D57 — K165: rework the rename and keep the victim pin (user, Nov 23)

Asked "K165: accept the rename retry cost as a known limit for alpha?", the user answered "Rework rename". After the first measurement of the pin (rename attempts down to one, write EIO nearly gone, writers to the replaced file 5 to 15 times slower), asked "K165: keep the rename pin and make refused writers wait on the rename's verdict?", the user answered "Keep the pin". [K165](k/K165.md): the rename pins the replaced file's inode row and lanes before its other PREPAREs; a writer refused by the pin waits on an event, not on a sleep ladder; the K121 and K126 compare stays; the K131 test's 30 s budget is not raised. Not decided by the user and set by the coordinator: a new client-visible error at a higher rate than on devel stops the work and comes back to the user; the 50 ms pause of a rename answered STALE is removed in the client.

## D56 — K151: the packer's remaining lag is a known limit for alpha (user, Nov 23)

Asked "K151: accept the remaining packer lag as a known limit for alpha?", the user answered "Known limit". [K151](k/K151.md): under foreground load the packer is limited to a busy-rate floor (about 50 files per second per group plus a ramp with pressure), so at about 650 creates per second it runs 20 to 30 s behind beyond the 60 s quiet age; quota pressure, not the lag, raises the rate. The limit to publish: packing trails a sustained create load by tens of seconds and catches up when the load drops or pressure rises. What was fixed stays (wave 118: the scan cannot be pinned by young keys and cannot spin). Not in alpha: a floor proportional to the create rate, which needs a measured CPU and write-load cost first. The limitation is by Z4's reading of the matched runs, not a measurement of each part.

## D55 — W123 recovery feature stays deferred past alpha (user, Nov 13)

After a read-only survey of `devel-w123-recovery` at `1dac0bf89` (the branch now claims its private TCP throughput gate passes at minus 8.8 and minus 7.8 percent against the limit of minus 10; its own claim, on the retired fcstor hosts, on devel as of wave 86), asked "Should the W123 recovery feature stay deferred past alpha (D40)?", the user answered "Keep deferred". D40 stands. Reasons on the devel side: Stage 1 has open K rows; the branch carries 8 new sleeps in product code, a fixed read timeout, protocol version 7 against 5, transaction kind 13 used for a different purpose than devel's, and 20 product files changed on both sides that merge without a textual conflict. General fixes found on the branch are ported one by one (first: a refused full-chunk PUT that is never retried, w123 commit `4713bed36`, Task HC).

## D54 — K129: a dead append owner is fenced automatically (user, Nov 13)

**Superseded by D59 (user, Nov 21: "A: operator only").** Shown the two choices in POSIX terms (operator only: another client's append to the file fails with EIO after about 26 s until an administrator fences the dead owner; auto-fence: after the about 26 s the waiter already spends, the owner is fenced and the append goes through, at the price that an owner that was alive but silent for longer loses its unpublished appends and gets an error from its next write or fsync), the user answered "I recommend choice 2.", the auto-fence. [K129](k/K129.md), design note on the [page](2026-11/k129-idle-appender-20261112.md), option B: the waiter fences an owner whose OPEN row is older than the call budget it already waits (25.7 s); no new timer; it needs a reserve timestamp in the reservation row. Data that the owner had synced with a successful fsync is never lost. To verify before the build: what a fence does to the owner's whole mount (its other open files, and how the mount recovers).

## D53 — K121 and K126: do not break POSIX, close the remaining window (user, Nov 12)

Three answers of the user on Nov 12, in order. (1) Asked "K126 (late UNLINK or RENAME): build the compare now, or accept for alpha like K121?": "Build it now". (2) Shown what an identity-only guard would leave (a failed `unlink()` or `rename()` taking effect later on the same file, after more data was written and `fsync` returned 0, against POSIX's rule that a failed call leaves the file unchanged; it needs two of three members stopped): "do what need to be done, so we dont with posix". (3) Told that the same window stays for the truncate under [D52](#d52--k121-merge-the-partial-fix-accept-the-remaining-window-for-alpha-user-nov-12): "reopen K121 as well, we should not break posix". This withdraws the acceptance of D52; the partial fix of D52 stays merged. Consequences, the coordinator's reading: [K121](k/K121.md) is OPEN again and blocks alpha; [K126](k/K126.md) stays OPEN and blocking; the remaining window (a request checked by one member and forwarded, or committed after its caller's bound) is to be closed for TRUNCATE, UNLINK and RENAME by a compare in each Raft group at apply; the transaction that would carry it is the one utimens uses today, so [K128](k/K128.md) (its caller's EIO and the writer's stall under a concurrent writer) blocks alpha as a prerequisite; the first design pass would have run the truncate itself as that transaction, bringing back part of the staged resize removed from devel on Oct 16; the second pass (Nov 12, by reading, nothing run) does not: the truncate's effect stays the existing single entry, which becomes the decision of a small transaction that pins only the lanes of the other Raft group in one batched PREPARE; a file whose active lanes all lie in the inode's group (every one-chunk file) keeps one entry, other files pay three quorum waits, estimated at about 1.35 ms at any lane count (an estimate from the measured 0.45 ms per wait, not a measurement). The cost shown to the user before answer (3): 2.2 to 29 ms per truncate of a 1- to 64-lane file against 0.45 ms, and one extra round trip per unlink or rename of a file the client itself changed. Not decided here: [K125](k/K125.md).

## D52 — K121: merge the partial fix, accept the remaining window for alpha (user, Nov 12)

Asked "For K121, merge the partial fix and accept the remaining window for alpha, or build the transaction now?", the user answered "Accept for alpha". [K121](k/K121.md): a truncate whose caller got an error could be executed later and cut bytes written and acknowledged since. The partial fix ([page](2026-11/k121-late-truncate-20261111.md), merged in wave 88) makes the truncate carry what its caller observed and lets the member that executes it refuse a moved state; it closes the orders in which that member decides. Accepted as a limit of alpha 1.0: a truncate checked by a non-leader and forwarded to the leader, or proposed in time and committed late, can still take effect after the caller's error and cut bytes written since. It needs a request stalled past the caller's 8 s bound and a write to the same file after the failed truncate. What the user was shown: the full fix needs a compare in each Raft group at apply, because an inode's lanes lie in both groups; the candidate runs a multi-chunk truncate as the exact-image transaction of utimens, measured by Task GA at 2.2 ms (1 lane) to 29 ms (64 lanes) per call against 0.45 ms today, with a writer on the same file stalled while such transactions run and the transaction's caller getting EIO in up to 7 % of calls under a concurrent writer ([K128](k/K128.md)); it would bring back part of the staged resize removed from devel on Oct 16 at the user's request. Consequences, the coordinator's reading: K121 is DECIDED and blocks alpha: no; the transactional truncate is post-alpha work; `tests/test_k121_fwd.py` and `test_k121_window_open` stay in the tree outside the gate as the reproducers of the accepted window. Not shown to the user before the answer, found by the review afterwards: with 16 or more processes appending to one file the truncate's resend loop ended 2 of 2,400 truncates with EBUSY at the 8 s bound (devel: 3 of 2,400 with EIO). Not decided here: [K126](k/K126.md), the same late execution for UNLINK and RENAME (the question named K121 only), and [K125](k/K125.md).

## D51 — test hosts limited to eight; no fcstor hosts for new sessions (user, Nov 12)

The user's words: "for new sessions we no longer use fcstorNNN, our test nodes are limited to amd, xorinox, nuc, intel1, intel2, node9900, node9901, fstor007". One run was in progress on fcstor012 when this was said (Task GH, the settled K110 kill rerun); asked whether to stop it, the user answered "Let it finish". Consequences, the coordinator's reading: [D47](#d47--test-storage-on-the-fcstor-hosts-any-data1nn-cleaned-up-user-nov-10) no longer applies to new work; the live-cluster bans on the fcstor hosts stay (their stores and mounts are still not ours to touch). Not decided here: where the runs planned on the fcstor pool go, namely the D46 cells on fcstor007 to 011 over TCP and RDMA, the distinct-host halted-member rerun owed by K106 (it used five fcstor hosts), and the 6- and 9-member runs of [D48](#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10). Of the eight hosts only fstor007 is known to have RDMA adapters, and node9901 carries the live orcd-mini daemons. Host notes: [test hosts](../how-it-works/test-hosts.md).

## D50 — K32 moves to Stage 3 (user, Nov 10)

Release of its rows changed by the user's scope decision, delegated to fable (Dec 13, wave 535): the ior easy write gate stays alpha 1.0 as a pass/fail check; only the Stage 3 optimisation rounds built on the P1 baseline move to alpha 1.3.

**Superseded for alpha 1.0 by [D122](#d122--ior-runs-wait-until-alpha-11-and-12-are-implemented-user-dec-13) (fable, Dec 17):** the user's own words of the same day, "ior, we do after we have 1.1 and 1.2 implemented", rule over the delegated reading above and are not limited to ior hard: no ior throughput figure (the ior easy write rate, D48's scaling, group Hh) is an alpha 1.0 pass/fail check. K038's group Hi stays: it uses ior hard as the workload of a correctness check (no `EIO` from `write()` on a healthy cluster) and judges no rate. The candidate plan has no ior easy group; release-note line L32 says so. Asked "Keep the K038 error check that uses ior as its workload in alpha 1.0?", the user answered "Keep it" (Dec 17, relayed by fable).

The user's words: "k32 appears to be a performance task for stage 3.0"; asked "Move K32 to Stage 3 and have Task FI write up what it has and stop?", the user answered "Move to Stage 3". K32 is the `ior easy` write throughput regression (about 1.3 GiB/s before the fourth wave, 0.36 to 0.6 GiB/s since; reads unchanged, no correctness failure). It leaves the Stage 1 blocker list and becomes an input to Stage 3 ([section P](alpha-1.0-2plus1-checklist.md#p-stage-3-performance)), where the theories P3-G and P3-J already name candidate causes. Consequences, the coordinator's reading: the K32 row is DECIDED and blocks alpha: no; gate O2 (the `ior easy` write A/B on orcd-mini) leaves batch O and is rerun as part of the Stage 3 baseline P1; Task FI commits its measurements as Stage 3 input and stops, and no K32 fix is built in Stage 1. Not decided here: T4, the ior scaling run of [D48](#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10), stays in Stage 1 batch N until the user says otherwise. The stage rule that performance changes never relax a correctness or durability check is unchanged.

## D49 — K110: build the cross-incarnation durability proof (user, Nov 10)

Asked "For K110, build the durable-proof fix or accept it as a documented alpha limit?", the user answered "Build the fix". K110 (batch D H1, diagnosed by Task FH; its page `2026-11/k110-fsync-after-sigkill-20261110.md` arrives with its branch): when the members holding a stripe each restart uncleanly between a write and its `fsync`, the client can never prove the stripe durable and every later `fsync` of the file fails until unmount, although every byte reads back exact. The fix is that page's option 2: each member keeps a bounded durable history of (incarnation, last barrier seq it made durable) per root, the PUT and COMMIT replies carry what the client needs, and the client counts a fragment acknowledged by an earlier incarnation as durable only when that history proves its barrier completed. This amends the sentence of D42 F23 and of the K36 page that such a fragment is never counted durable; the amended wording is applied when the fix merges. Everything else in D42 stands: no `fsync` returns 0 without two proven fragments per stripe, and power-loss scope is unchanged. Not chosen: documenting the case as an alpha limitation.

## D48 — alpha 1.0 cluster sizes 3, 6 and 9; ior throughput must rise with the member count (user, Nov 10)

Dec 13: the ior scaling check moves behind alpha 1.2 ([D122](#d122--ior-runs-wait-until-alpha-11-and-12-are-implemented-user-dec-13)).

Release of its rows changed by the user's scope decision, delegated to fable (Dec 13, wave 535): stays alpha 1.0: an acceptance bar, not an optimisation.

The user's words: "for alpha 1.0 we can reduce to 3, 6 and 9 node cluster. i want to see that increasing the node count actually helps beyond just volume, i want to see io goes up also in all categories of ior". Coordinator's reading, to be corrected by the user if wrong:

1. **Supersedes D46 item 2** (all 13 fcstor nodes): the large-cluster qualification of alpha 1.0 runs on clusters of **3, 6 and 9 distinct storage hosts** instead of one 13-node cluster. Batch N of the Stage 1 matrix (T1 to T3) runs its gates on the 6- and 9-member shapes; the 3-member shape is already covered by batch D.
2. **New acceptance (T4):** the same ior workload, with the same client load, on 3, 6 and 9 members must show throughput that rises with the member count in every ior category: easy write, easy read, hard write and hard read. More members must buy I/O, not only capacity. A category that does not rise is a finding with its own K row, not a waived result.
3. **Unchanged:** D46 item 1 (2+1 on 3, 4 and 5 hosts over TCP and RDMA, batch D) stands, since those cells have mostly run; D47 applies (any `/data1/NN`, cleaned up). Transports for T4: TCP and RDMA. Client hosts: the fcstor hosts that are not members of the cell.

Not decided by the user and set by the coordinator as defaults: the client load is fixed across the three sizes and large enough that the 3-member cluster, not the clients, is the limit; "rises" means the median of at least three runs is higher at each step by more than the run-to-run spread.

## D47 — test storage on the fcstor hosts: any `/data1/NN`, cleaned up (user, Nov 10)

The user's words: "instead of /data1/01 other /data1/NN directories can be used, as long as you clean up". This widens D46 item 1's "test storage under `/data1/01`": a qualification run may put its test stores under any `/data1/NN` directory of a participating fcstor host, in an owned run directory, and removes everything it created there when it ends. The rest of D46 item 1 stands (verify ownership, leave other agents' clusters and stores alone, co-located daemons never stand in for failure domains). It removes the storage-directory question from D46 item 2 (all 13 fcstor nodes); that run's storage/client split and transports are still not set.

## D46 — Task Z decisions, item by item (user, Oct 28)

The user ruled on Task Z's [decision sheet](2026-10/stage1-decision-sheet-20261028.md)
item by item against D45. These are accepted scope and required work, not
completed implementation or passing gates.

1. **A4 (supersedes D45 item 1):** qualify 2+1 on 3, 4 and 5 distinct physical storage hosts, each over TCP and RDMA (six cells), on **fcstor007–011** with test storage under **`/data1/01`** on each participating host; nested subsets 007–009, 007–010, 007–011. Use owned run directories, verify ownership, leave other agents' clusters and stores alone; co-located daemons never stand in for failure domains. Execution NOTRUN.
2. **All 13 fcstor nodes:** alpha 1.0 must also work on all 13 fcstor nodes, fcstor003–015. This decision does not set that run's storage/client split or transports.
3. **S4 / W122 (supersedes D45 item 2):** required in alpha 1.0: a minimal, bounded, read-only effective-settings listing (actual values, defaults and provenance, active policies, transport, build); no new behavior knob. L24 leaves the release notes when it ships.
4. **F12:** D45 item 3 stands: no authentication in any alpha release; L22 stays.
5. **K36 power loss and the live-gate campaign order:** D45 items 4 and 5 stand.
6. **Member-down clean unmount (U4, K54):** must be fixed and qualified before alpha 1.0; **blocks alpha: yes**. A clean stop with one member down completes accepted flush/settle and safe durable revocation without spurious failure; a failed revoke never becomes a clean shutdown. Not an alpha limitation.
7. **Remaining 33 numeric tunables:** audit each one's justification and bounds; remove unjustified overrides in favor of tested built-in or automatic policies. Engineering work, not 33 new user decisions.
8. **Not adopted:** Task Z's S1 operator-command dispositions (`sync-status` and `raft-resync` in; `pack-compact`, `shrink-quota`, `raft-step-down`, `data-commit` out) and removal of the public `--writers` override. Both stay as before D46: proposed, user decision open.

## D45 — Stage 1 decisions taken Oct 28 (user, in one pass)

1. **A4, the distinct-host qualification topology:** the orcd-test cluster, in four shapes — 3 storage hosts fcstor003–005 with fcstor006–015 as test clients; 4 hosts fcstor003–006 with fcstor007–015 as clients; 5 hosts fcstor003–007 with fcstor008–015 as clients; and 13 hosts fcstor003–015 all storage, with Slurm and the cluster generating the I/O payload. The lab hosts (intel1, intel2, nuc, xorinox) stay loopback gate hosts; Task V's `fcstor-4x1-tcp` dry run is the template for the matrix entries, which the A4 campaign defines when it starts (D45 item 5).
2. **S4 / W122 effective-settings listing:** out of alpha 1.0; limitation L24 stays, W122 moves to the beta backlog. The A6 inventory page is alpha's settings catalog.
3. **F12 cluster-port authentication:** no authentication in any alpha release; limitation L22 stays as the documented trusted-network requirement; the first beta item.
4. **K36 scope:** alpha claims verified recovery after unclean *process* stops (crash, SIGKILL, forced exit); recovery after real power loss is not claimed — K23/W71 stay deferred (D40 reaffirmed), the fail-closed refusal of an unverified store holds for any unclean stop, and the release notes carry the limitation.
5. **Live-gate campaign:** starts after Task S (K48) and Task X (K52) report, on a frozen candidate, in this order: orcd-mini RDMA reruns (K38/K40/K41 ior hard, K27/K32 ior easy A/B, K17 C1), then the orcd-test A4 matrix TCP then RDMA (K6, K11, K12, K18, K19, K21, K33 and K15 multi-host), then the four-hour soak on the four-host shape (E4/D4 with K43).

## D44 — the K22 release gates stay in `make test-long` (user, Oct 26)

`tests/test_k22_snapshot_import.py` and `tests/test_k22_leader_admission.py` (Task B, wave 15) stay in the
`make test-all` gate rather than becoming a separate target like `make test-soak`. The W160 target is
therefore 1,100 s (18 min 20 s) at `EFS_TEST_JOBS=8`, recorded in `tests/test_make_test_recipe.py`.
At this decision, `test_w130_dir_fault.py` stayed its own gate until W165 was fixed.
**Implementation update, wave 16:** W165 is fixed in merged devel; W130 is
back in `make test-long` and `make test-w130` has been removed. The 1,100 s
target is unchanged ([Task F evidence](2026-10/w165-serve-path-damaged-row-20261026.md)).

## D43 — `.efs` and expiry ship in alpha 1.0 (user, Oct 25)

The user's statement of Oct 25: "`.efs` and expiry are features which ship
with alpha 1.0." This reverses D42's "`EFS_EXPIRY`: excluded from the alpha
product" (A7 compiled expiry out behind `EFS_BUILD_EXPIRY`). Binding:

- **`.efs` ships**, governed by the versioned cluster commands-policy
  (`efs-mgmt commands-policy`), as D42 already decided; the alpha profile
  (A2) has it on, and `.efs` under load is qualified (D3).
- **Expiry ships**: compiled into the product again (no `EFS_BUILD_EXPIRY`
  switch, no `EFS_EXPIRY` environment toggle: D42's one-behavior rule holds),
  governed by the cluster expiry policy (`efs-mgmt expiry-policy`), off until
  an operator sets it. Its tests return to `make test-all`, its live fixture
  (`tests/posix/posix_expiry.py`, `gc_reclamation.py`) returns to Stage 2
  with a qualify gate, and the user docs describe it as supported.
- A2's profile line "containers and expiry remain disabled" becomes
  "containers disabled; expiry policy-governed, qualified on and off".

## D42 — alpha 1.0 decisions taken Oct 24 (user, with review conditions)

| Question | Decision and binding conditions |
| --- | --- |
| F22: `fsync` with a member down | **Degraded success, only with proof of durability.** Today COMMIT goes to every known storage node (`data_commit.c`), so an unrelated unavailable node fails the call; that contradicts D40. The replacement must prove, for every affected stripe: (1) enough durably stored fragments that match the acknowledged version to reconstruct it; (2) durable metadata naming that version and its placement; (3) no unresolved publication or storage-incarnation ambiguity. Ignoring failed COMMIT replies is not a fix. With 2+1 a stripe on two durable fragments has no tolerance left until rebuilt: W154 restores protection and the degraded state stays visible. On four or more nodes, place all three fragments on available eligible nodes first. |
| F23: store after an unclean stop | **Verified recovery.** A crash must not disable a recoverable store for good. "Verified" means recovery establishes the required consistency of log, metadata, fragments and journal before the uncertainty fence clears; a restart, a sampled check or a forced sync is not enough. Two outcomes stay distinct: a recovered store may serve again; an earlier ambiguous write is not thereby proven, and its error never turns into success. Crash-recovery implementation and tests are in alpha; full power-loss qualification remains a separate scope decision. |
| A9 `EFS_METADATA_BALANCE` | **Elections only for alpha.** Remove the co-location pump and its variable; an unqualified tiny-file speedup does not justify another production mode. Elections alone do not guarantee distributed leaders: measure and report actual leader placement, and keep the metadata-distribution roadmap. This does not complete the "nothing concentrated on one node" goal. |
| Buffered and direct fragment I/O | **Direct I/O only** (user, Oct 24; replaces the earlier "both, qualified"). Remove the `--direct-io`/`--no-direct-io` flag and the buffered path. Storage that cannot meet `O_DIRECT` requirements is refused with a clear error, never a silent fallback. Small and unaligned operations stay correct internally, and explicit durability barriers stay: `O_DIRECT` alone does not make a write durable. Qualify the retained path for reads, writes, packing, `fsync` and recovery. |

**F23 amended Nov 10 (K110, user: "Build the fix", D49).** F23 said an earlier ambiguous write is not thereby proven. That stays true for a write the restarted member cannot show was made durable, and no longer for one it can: a fragment acknowledged by incarnation V at a position at or before V's last *completed* durability barrier (`syncfs` of the root, then the fdatasynced durability record) is durable once the successor's verified recovery (K36) dropped no file that barrier could cover. The successor reports its predecessors' last barriers in its COMMIT reply (the 7 newest per root, newest first) and the client counts such a fragment durable instead of lost. A fragment acknowledged after that barrier, one on a root whose history recovery could not validate or whose layout (root count or place in the list) changed, one from a wiped or replaced store, one older than the 7 newest predecessors, and any reply without or with a malformed history stay lost, and `fsync` stays `EIO` when the stripe needs them. Scope: the same process-kill and OS-crash assumptions as the asynchronous acknowledgement; full power-loss qualification stays a separate scope decision. Design, proof and evidence: [K110](2026-11/k110-fsync-after-sigkill-20261110.md).

A6 read-path selectors ([table](2026-10/a6-settings-inventory-20261024.md#decision-table-for-the-parent-a7)), user Oct 24:

- `EFS_READ_PREFETCH`: **16 chunks built in**; remove the variable.
- `EFS_FUSE_SPLICE_READ`: **off**; remove the switch and the splice path.
- `EFS_KV_BLOOM`: **always on**; remove the `0` path.
- `EFS_READ_VERIFY`: **open until a code audit** confirms that every GET path, packed reads and reconstruction included, validates the requested identity and payload integrity before returning bytes. K16's record format and gates run with verification off do not prove that coverage. If the audit confirms the client re-hash is redundant, remove it; otherwise make verification the one built-in behavior. No toggle either way.

A6 Raft and query selectors, user Oct 24:

- `EFS_RAFT_BATCH_NOOP`: **always 1**; remove the `0` path.
- `EFS_RAFT_BATCH_OVERLAP`: **always 1**; remove the `0` path. Removing the alternatives does not replace qualification: both batching mechanisms must preserve persistence ordering, election safety and recovery correctness in the retained implementation.
- `EFS_QUERY_BACKEND`: **disk only**; remove the `ram` backend and the variable (bounded query storage with restart catch-up).
- `EFS_RDMA_FIRST`: **trace only, renamed `EFS_RDMA_TRACE`**; off by default, and it changes only diagnostics.

A6 feature selectors, user Oct 24:

- `EFS_COMMANDS` (client) and `EFS_COMMANDS_SERVER`: **remove both.** The versioned cluster commands-policy is the single authority for `.efs`, enforced by the server, with no competing client or server environment toggle. Query workers run automatically and use minimal resources when idle.
- `EFS_EXPIRY`: **excluded from the alpha product**, not left as an unsupported runtime mode. *Reversed by D43 (Oct 25): expiry ships, policy-governed, with no environment toggle.*
- `EFS_FUSE_EXPORT`: **remove** the NFS re-export capability switch and its gateway-script settings (W152).

A6 remaining selectors, user Oct 24:

- `EFS_UNMOUNT_REVOKE`: **always revoke** at clean unmount; remove the variable. A clean unmount first drains and settles accepted writes, then revokes its session. Failures stay visible and are never reported as a clean completion.
- `--no-persist`: **remove.** Authoritative membership is always persisted through the agreed membership protocol, so a restart keeps identity and quorum configuration.
- `EFS_TRANSPORT`: **keep** as an A8 support dimension. `auto` is the normal default; `tcp` and `rdma` stay as overrides for deployment needs and diagnostics. Both transports are qualified with identical correctness and durability guarantees. An explicit `rdma` fails clearly when RDMA is unavailable; `auto` may choose TCP and reports the transport it uses.

With this, every A6 selector is decided except `EFS_READ_VERIFY`, which waits on the GET-path audit.

## D41 — K9 / W87 closed without resolution (user, Oct 24)

**Reopened Dec 13 (wave 681, fable):** [K388](k/K388.md): read() returns wrong bytes after fsync() returned 0 beside another mount's O_APPEND write() (test_k211_turn_content, 8 of 8, nothing injected). Whether it is K9's record loss is not yet known.

The buffered concurrent append record loss (K9 / W87) is **closed without a
root cause or fix**. It was never reproduced: 23 oracle rounds, 19,597
records, churn/GC/POSIX load on efs2
([attempt](2026-10/w87-append-oracle-efs2-20261022.md)). The oracle
(`tests/live/append_oracle.py`, `append_oracle_cluster.sh`) stays in the
tree. If a record loss is seen again, K9 reopens with that evidence. This is
not a passing gate: no run showed the defect fixed.

## D40 — alpha 1.0 scope decisions taken Oct 23 (user, in one pass)

| Item | Decision |
| --- | --- |
| D39 scope | **Online node addition required; removal deferred.** Final Oct 23: the `--cluster cluster.conf` feature is removed (the D39 admission merge `246bae7cf` is reverted); seed/`--join` is the only startup; the member count comes from the committed membership (W153 fix). Oct 23 user amendment supersedes fixed membership; see [simple startup and node addition](2026-10/alpha-1.0-node-addition-20261023.md) |
| D39 local identity | **Automatic durable member identity through formation/join**; no manual node id, member count or mandatory cluster file |
| D39 initial formation | **Automatic formation with at least three agreeing storage members** and both groups ready; minimal seed/join commands, then safe online additions; restart remains quorum-based |
| W154 degraded stripes | **Rebuild on return**: a stripe acknowledged with two fragments is re-protected when the missing node returns; the write path logs the degraded acknowledgement; write availability on three nodes with one down is kept |
| K10 / W121 | **Known limitation** in alpha 1.0: the FUSE kernel page-pinning readback (fsync then previous payload) is documented with its trigger; no client workaround in alpha |
| K13 / W86, W88 | **Finish for alpha**: the PUT/flush ticket integration is completed and qualified in alpha 1.0; W137 stays a required test item |
| K14 / W77 | **Fix in alpha**: multi-chunk publication and observation become atomic before alpha 1.0 |
| K23 / W71, W74, W123 | **Stay deferred** past alpha 1.0; W154's rebuild-on-return is the only repair in alpha |
| W153a | **Model first**: the consolidated D39 model and its tests come first; fail-closed count validation lands inside the admission implementation |
| orcd-mini | Reformat (fragment format 2) and deploy current devel approved; run the NOTRUN live gates and the K27 ior A/B/A' there |

**Later Oct 23 user amendment:** [simple startup and node addition](2026-10/alpha-1.0-node-addition-20261023.md) is the current startup and membership contract. Mandatory `--cluster`, removal of `--join` and fixed-membership-only alpha are superseded. The earlier proposal/review chronology below is historical where it conflicts. D39 safety checks remain required; the model and implementation must be extended for additions.

Alpha stays 2+1 only on 3, 4 and more nodes; no compatibility, no new
operator knob. D39 is therefore **accepted** with the three choices above;
its implementation order is the §15 work order as amended (model with the
§§8–33 traces, then admission code through the real entry points, then
cluster gates).

## D39 — authoritative configured cluster membership (accepted Oct 23, see D40; implementation model-first)

Proposal written at the user's request after the W153 review:
[d39-cluster-membership-proposal-20261022.md](2026-10/d39-cluster-membership-proposal-20261022.md).
Today identity (`--node-id`), membership (`--join` + HELLO + persisted node
table) and metadata topology (`EFS_MD_RAFT_N`, default 4) have no shared
source of truth, which is the W153 defect. Options: A, strict per-daemon
count (W153a only); **B (recommended for alpha 1.0), one configured member
list passed to every daemon and to `raft-mkfs`, hashed into HELLO and the
committed MKFS, replacing `--join`, `--node-id` and `EFS_MD_RAFT_N`, with
later changes through `raft-change` plus a replicated `CLUSTER_SET`**; C,
control-plane group (post-alpha scope option). **Review: B's bootstrap
direction is sound, but online CLUSTER_SET and cross-group installation are
not yet specified.** See the proposal's §6 for the actual decisions: fixed
versus online membership in alpha, local identity selection, and initial
formation readiness. These recommendations are not accepted decisions.
Parent-session response in the proposal's §7: agreed, with the note that
peers already pass the W133 declaration gate (bind the digest there) and
that the MKFS salt plus the configuration digest can be the cluster
identity carried to both groups. The Oct 23 review (§8) requires explicit
formation/admission states: independent pre-MKFS salts, existing connections
and partial installation across both groups must not bypass agreement.
Placement eligibility is not a complete readiness proof. The parent session's §9
response accepts all of it and specifies unformed/forming/formed admission
states, installation in both groups followed by peer redeclaration, a digest
independent of the salt, and three-fact readiness. **§10 identifies remaining
formation liveness gaps:** formed peers can strand a voter missing the pair;
local-only installation can expose node 1 before group 2 is ready; management
formation needs its own permitted path. Resolve these in a state/role table
before implementation. The §10 review's three counterexamples (lagging voter stranded by
strict formed admission, node 1 declaring completion before group 2's SALT,
no management role before formation) are accepted; the §11 response replaces
§9 with a catch-up learner channel, a two-group completion predicate and a
peer/client/mgmt role, and gives the consolidated state and role table.
The §12 review then showed that a lagging configured voter cannot be
demoted to a learner and that the table needed every connection direction;
the §13 response decouples formation state from Raft membership (voters
always vote, acknowledge and may campaign) and replaces the table with a
declarer/admitter matrix keyed on pair conflict, with a deterministic
transition harness required before any closure claim. The §14 review (identity changes on existing connections, the declaration
reply, conjunctive service) is accepted in §15, which chooses a per-frame
identity tag with generation, binds the reply, folds the `complete` predicate
into the table (version 3) and fixes the work order: model tests, then
admission code through the real entry points, then cluster gates.
**§16 review:** generation checks scoped to one connection leave other
connections stale; receive-time checks need ordered validation at queued-work
effect boundaries. Specify peer-wide/incarnation rules and exact binding
acceptance before implementation. No protocol gate has run.
The §16 review (generation scope across connections, effect-boundary
fencing, exact acceptance rule) is accepted in §17, which sets the
authoritative identity and fencing rules R1–R6: per-member binding under one
lock as the authority, exact-tuple frame acceptance with redeclaration on a
newer generation, revalidation at every effect boundary with one explicit
linearized-work exception, and incarnation-based restart.
The §18 review is accepted in §19: one ordered acceptance predicate
(configuration, digest, pair compatibility, then freshness; identical tuple
only at equal counter), the existing durable boot counter in `mdraft/boot.bin`
as the incarnation with a store-ownership lock, an admission-token operation
lifecycle instead of a pre-I/O check, and committed history completing under
durable authority regardless of live tags.
The §20 review is accepted in §21: compatibility split from member history
with incarnation compared first (unknown → known allowed across a restart),
draining bindings that keep admitting compatible Raft traffic and admitted
operations' continuations, timeout and I/O error as three outcomes (proven
abort, accepted, tracked obligation) instead of an abort, and a precise
snapshot acceptance predicate.
The §22 review is accepted in §23: RPC term versus last-included term in
snapshots, three binding slots (active, pending, draining) so new-tagged
acknowledgements are admitted at once, an atomic handoff of uncertain
operations to named resolvers (receipts and decide-once, commit index and
re-proposal, metadata publication for fragments), and a fresh-store rule for
the boot counter.
The §24 review is accepted in §25: the three slots give way to one
latest binding, a monotonic high-water mark and immutable per-operation
authority with bounded tokens; application admission requires the current
binding, `complete`, role and allowlist in that order; retry authority is
per command (opid for client operations, compare-and-install for MKFS/SALT,
no online CFG under fixed membership); snapshot suffix retention and discard
are explicit.
The §26 review is accepted in §27: compatible Raft traffic also requires
the member's high-water-mark incarnation (the Raft boot map is fed from the
binding), counters fence application admission only; obligations are
accounted at their owner under one bound with the in-flight tokens, and a
handoff is accept-or-refuse so no work is lost.
The §28 review is accepted in §29: the high-water mark is an atomic word
written under a leaf binding lock and checked per item at every effect
boundary, the Raft boot map is a cache the pump updates from a control
item; a handoff transfers the token's reservation with pre-reserved
obligation storage, so capacity never refuses it.
The §30 review is accepted in §31: fencing is check-and-register under
the binding leaf lock (declaration publication serializes with registration;
registered effects complete, nothing else does), the atomic incarnation
fence is a pre-filter only, and the coherent binding snapshot, counter
included, is what admission compares.
The §32 review is accepted in §33: check-and-register applies the
role-specific predicates (full binding for application admission, current
incarnation with the counter-transition exception for Raft control, own
record for continuations), the lock is held across check and register so a
declaration cannot publish between them, and effect records carry identity
authority only, never Raft validation or persistence.
The consolidated executable model ([page](2026-10/d39-consolidated-model-20261023.md),
`tests/d39_model.py`) passes merged into devel Oct 23 (`16d716308`);
implementation and cluster gates NOTRUN.
Awaiting the user;
W153a remains on hold.

**Oct 23 §12 review:** the table still conflates lagging voters with learners
and omits required connection directions. Preserve Raft quorum membership,
allow recovery elections during partial formation, and specify discovery and
replication in both directions. Endpoint declarations check consistency, not
peer authentication. D39 remains proposed and W153a held.

**§14 review of `c6d19da6f`:** the expanded matrix fixes voter semantics and
connection direction coverage, but declaration-only checks cannot enforce
identity learned later on an existing connection. Specify invalidation or
per-frame rebinding on both endpoints, validate declaration replies, and keep
service permissions conditional on complete formation. D39 remains proposed;
W153a held, protocol tests NOTRUN.

**§18 review of `bd94b2c41`:** compatibility checks must precede freshness;
equal-version declarations must be identical. Reuse a durable-before-advertise
incarnation mechanism, specify in-flight I/O ownership, and preserve committed
history independently of live connection tags. D39 remains proposed; W153a
held and protocol gates NOTRUN.

## D38 — metadata placement ladder across the alpha releases (accepted Oct 22)

User wording:

> alpha 1.0 only supports 2+1 across at most 3 nodes, even if we support > 3
> nodes for data placement
> alpha 2.0 additionally supports 2+2 across at most 4 nodes, even if we
> support > 4 nodes for data placement
> alpha 3.0 additionally supports 2+1 across as many nodes as defined, i think
> there will be a setting: cluster nodes = N, data placement = N, meta data
> placement = N − M (M could be zero)
> alpha 4.0 additionally supports 2+2 across as many nodes as defined, with the
> same setting

Interpretation: the ladder is about **metadata** placement and protection.
Data placement uses every cluster node from alpha 1.0 on.

**Amendment (user, Oct 22, T3 of the third integration pass):** "at most 3
nodes" in alpha 1.0 means each metadata *group* has three voters (2+1, one
loss). For N = 3, both groups use nodes 1–3. For N ≥ 4, the default
is SHARD on nodes 1–3 and SHARD2 on nodes 2–4, spanning four nodes.
K28's `efs_md_group_voters` layout stands; nodes 5 and up host no metadata
group in this default layout. These are three full Raft replicas with a
majority of two, not erasure-coded metadata fragments. The data path uses
2+1 erasure coding. One arbitrary node loss leaves a quorum in each group;
this does not promise two-node-loss availability or distribute metadata work
onto nodes 5 and up. Explicit Raft membership reconfiguration can place
voters elsewhere; the default masks are not a hard runtime placement limit.

| Release | Metadata groups live on | Metadata protection | Data placement |
| --- | --- | --- | --- |
| alpha 1.0 | default: both groups on nodes 1–3 for N = 3; SHARD on 1–3 and SHARD2 on 2–4 for N ≥ 4 (amended Oct 22, T3); N is the member count committed at formation (W153; `EFS_MD_RAFT_N` removed) | one loss per group (three replicas, quorum two) | all N nodes, 2+1 stripes |
| alpha 2.0 | at most 4 nodes | two losses (2+2; the D36 four-node metadata protocol) | all N nodes |
| alpha 3.0 | N − M nodes, configured (M may be 0) | one loss | all N nodes |
| alpha 4.0 | N − M nodes, configured | two losses | all N nodes |

Consequences recorded now:
- **W151 (raise the four-node cap) is alpha 1.0 data-placement work only.**
  Metadata stays on three voters per group (both on 1–3 for N = 3; on
  1–3 and 2–4 for N ≥ 4); a fifth and later node serves data and clients
  and hosts no metadata group in the default layout. This
  matches the W151 brief.
- **Packed segments are data. Before K28 they were placed on a group's
  voters** (`packer.c`). Under this ladder, "data placement = N" means small-file
  packed data should also use all N nodes in alpha 1.0; keeping it on the
  three voters would confine small files to three nodes. **Decided (user,
  Oct 22): packed segments are data; alpha 1.0 places them on the data ring
  across all N nodes.** This is a W151 sub-item. Code consequence: a node that
  does not host the group cannot read the pack object locally
  (`server_raft_host_pack_object` refuses with `host_hosts`), and both the
  PUT_SEGMENT admission check (`segment_store.c`) and the reclaim check
  (`reclaim.c` `segment_acceptable`) depend on that read, so non-voter nodes
  need a linearizable remote object read from a group voter before they can
  accept or reclaim a segment fragment. **Implemented and merged in K28
  (`a2942cb0f`):** data-ring placement and the remote object read are in
  devel; the five-node live gate remains NOTRUN.
- The alpha 3.0/4.0 setting (N, data = N, metadata = N − M) is a deployment
  input in the sense of A8, not an A/B switch.
- D36's final contract is unchanged; alpha 2.0 is where its four-node metadata
  mechanism is owed.

## D37 — packing and container engine removed from devel (taken Oct 16)

**Taken 2026-10-16 at the user's request:** all tiny-file packing code and
the experimental container storage engine left devel (commit `5ded11179`), to
be resumed later. The last commit with both is `6c274f47f`, at tag
`archive/packing-containers-20261016` (branch `packing-containers`).

**Follow-up direction (user, 2026-10-18):** small-file packing is to return
as the default small-file storage.
- **Background packing after close** (the user's choice after the early P1
  measurement failed packing at close): files are written exactly as
  today, and an always-on background packer moves closed small files into
  packed segments, retiring their per-file fragments through W124.
- One write path; no runtime or build switch, and no setting that disables
  the packer.
- Immediately before it lands, the last devel state without the packer is
  preserved as a tag (`archive/unpacked-small-files-<date>`).
- The archived client packed writer and the container engine stay out.

Work and gates: [W125](../backlog/small-file-packing-default.md), after
[W124](../backlog/fast-delete-reclaim.md) parts 1–2.

## D36 — node-count protection contract (accepted Oct 9)

Three nodes are the minimum deployment; four provide maximum two-node-loss
protection for acknowledged data and authoritative metadata; additional nodes
increase volume and performance across all dimensions. Default data profiles
are 2+1 at three nodes and 2+2 from four onward. This supersedes the older
four-node/f=1 and f=3 ladder. The four-node metadata mechanism remains unresolved,
not permission to weaken the requirement. See [binding contract and gates](2026-10/node-count-protection-20261009.md)
and [architecture §2](../how-it-works/architecture.md). W74/W66 implementation
and acceptance remain open.

**Release sequencing, October 22:** the user sets [Phase 1 / alpha 1.0](alpha-1.0-2plus1-checklist.md)
as completing 2+1 on 3, 4 and >4 nodes before continuing the remaining roadmap.
This intermediate release does not claim D36 two-loss protection on 4+ nodes;
the accepted final requirement above is unchanged. **Reaffirmed October 22
after the [plan review](2026-10/alpha-1.0-plan-review-20261022.md):** >4-node clusters
stay in alpha 1.0, so raising the code's four-node cap (W151) is alpha work;
2+2 and broader metadata distribution follow alpha 1.0. The user's three
conditions for alpha 1.0: fix all known in-scope bugs; functional completeness
in scope; several rounds of performance testing and improvement that do not
bleed into post-alpha changes. NFS re-export and macOS clients are not alpha
scope (user, Oct 22): beta backlog W152; alpha supports the Linux FUSE client.

## Earlier decisions — compact register

Exact accepted text, rationale and dated measurements are preserved in
[earlier decision records](../archive/decision-records-d1-d24.md). Consult the
relevant contract when changing that component; do not load the full historical
measurement narrative for unrelated work. Archiving detail does not revoke it.

| ID | Topic | Register state |
| --- | --- | --- |
| D1 | what do N-1 shared-file writes do under conflict? | accepted span-commutation contract; bounded folded-replay history gap is [W88](../backlog/work-items.md#w88) |
| D2 | may `open()` return before the chunk map is known; how big is the map window? | accepted contract; gate state belongs to its W item |
| D3 | may the 5/s REAP_DONE gate be raised to remeasure ior-hard 1/9/36? | accepted contract; gate state belongs to its W item |
| D4 | when does a group take a snapshot and truncate its log? | accepted contract; gate state belongs to its W item |
| D5 | may a follower answer heartbeats while its pump applies an InstallSnapshot diff? | accepted contract; gate state belongs to its W item |
| D6 | may `mdraft/` (Raft log, KV WAL, segments) live on a root the fragment writers do not use? | superseded by D11 |
| D7 | First-PUT sentinel to skip the storage-root probe | accepted contract; committed retry/cache repair and acceptance limits are [W85](../backlog/work-items.md#w85) |
| D8 | how does an 86 234-record REPORT reach the log? | answered historically: ~3 ms per batch; no larger-entry wire change indicated; remeasurement is separate |
| D9 | may the apply path (the pump) block on L0 back-pressure? | accepted: pump does not wait for compaction; current source defers flush, while W23 follower memory/lag gate remains open |
| D10 | Byte-triggered L0/L1 compaction and range splitting | accepted byte rule; file-cap treatment revised by D12/D13; W23 owns gates |
| D11 | is `mdraft/` sharing an XFS with the fragment writers the 100 ms `fsync` mode? | accepted contract; gate state belongs to its W item |
| D12 | Restore a file-count backstop | accepted bound; L1-rewriting backstop superseded by D13; W23 owns gates |
| D13 | when the file cap forces a compact, may that compact read the range's L1? | accepted contract; gate state belongs to its W item |
| D17 | Per-lane present-chunk counts for server-authoritative st_blocks | accepted contract; gate state belongs to its W item |
| D18 | Evict whole cold staging tabs to reclaim their allocation floor | accepted contract; gate state belongs to its W item |
| D14 | No assignment | unassigned in the recorded register; do not infer a design |
| D15/D16 | Leader stickiness / peer transport class | closed; motivating sender-channel bug was fixed |
| D23 | Clean body transfer to read cache | landed/gated historical record in the archive index |
| D24 | Close-time REPORT | accepted/in-tree historical record in the archive index |

D19–D22 were missing from the active index, but their identities and later
implementation records exist in [project history](../archive/project-history.md):

| ID | Topic | Recorded state and limit |
| --- | --- | --- |
| D19 | Early PUT eligibility for completed chunks; REPORT still at close/sync | implemented with W30 in the historical W28–W35 rollout; no publish-on-write approval |
| D20 | Fragment digest trailer instead of a separate checksum inode | historical rollout records the 4 KiB direct-I/O tail; format changes still need explicit design review |
| D21 | Compact common-case REPORT record | historical W35 implementation; not authorization for further wire changes |
| D22 | RDMA frame capacity of at least 84 KiB | historical W35 implementation; modern real-hardware gates remain separate |

The initial ask text and later rollout record are retained in that history;
this review does not create a new approval or infer acceptance on today's
cluster. D15/D16 and D23/D24 records are linked from the
[archive index](../archive/README.md#decisions-d).

**D25–D26 decision history.** The initial Oct 2 01:45Z recommendation
was accepted, then D25 was revised at 05:15Z to logical truncation with deferred
reclamation. The revised D25 row and normative architecture govern; the earlier
in-entry drain recommendation does not. D26 implementation state is in W44;
its development-cluster gate is not a blanket production capacity claim.

## D25–D27 — accepted, implementation separately gated

The [full accepted contracts and gates](../backlog/decision-contracts.md) remain
active; they are moved out of this running register, not archived or revoked.
Read the relevant contract before changing its component.

| ID | Accepted choice | Current state / gates |
| --- | --- | --- |
| D25 / W43 | Logical truncate with per-part epoch histories; deferred versioned reclamation, safe history retirement and bounded apply | Branch `d25-logical-truncate` (Oct 22, not yet merged): one 86 B inode-group TRUNCATE with opid receipts, lazy lane adoption, `TRUNC_SWEEP`/`SWEEP_DONE`/`RETIRE` with metadata clips and masked packing; the eager path, `LANE_FENCE`, tail stubs, the client tail rewrite and the switch are removed (step 5). Gates g0–g8 PASS on private node9901 and node9900 clusters (TCP and RDMA); multi-host placement, a sweep scheduler without both groups local, and >2 GiB sweep throughput remain. [Contract](../backlog/decision-contracts.md#d25--logical-truncate), [protocol](2026-10/d25-logical-truncate-design-20261021.md), [step 5 evidence](2026-10/d25-step5-gates-20261022.md), [routing](archive/d25-admission-routing.md) |
| D26 / W44 | Pending-GC watermark plus bounded resumable scan | Historical development gate recorded; current reclamation correctness/diagnostics are W61–W63. [Contract](../backlog/decision-contracts.md#d26--bounded-gc-scan) |
| D27 / 0a | Bound recovery attempts, retain unresolved bytes, sticky inode errors and refuse ordinary teardown before unresolved drain | Runtime foundations present; strict timing, contention/fault/recovery/RSS gates remain. [Contract](../backlog/decision-contracts.md#d27--retained-failed-writeback), [handoff](archive/in-flight.md) |

## D28–D30 — accepted Oct 8, 2026

The user accepted all three recommendations in this chat ("i take your
recomendations, document"). Acceptance settles these choices; implementation,
fault/recovery tests and activation gates remain separate.

| Decision | Accepted choice | Implementation / acceptance |
| --- | --- | --- |
| D28 | Unpublished buffered writes have no survival guarantee after client death; automatic salvage is deferred. | Preserve D27 retention and error reporting while alive, refused ordinary teardown, explicit forced-discard reporting and successful synchronization durability. W72/W86/D31 revocation and collection gates remain. |
| D29 | Durable, queryable committed/apply-pending publication receipts, integrated with existing operation identities and final results. | Implement with W88; retain validation until equivalence is proven. Lost replies, leader change, restart, partial results, retirement and cold-byte gates are required. |
| D30 | Bounded admission before Raft proposal with replica-aware pacing and bounded client queues. | Implement with W23/W89; retain committed work, reserve recovery/cleanup capacity and prove pressure bounds and catch-up. |

Full contracts and gates: [D28](../backlog/decision-contracts.md#d28--client-death-and-unpublished-writes),
[D29](../backlog/decision-contracts.md#d29--durable-publication-receipts),
[D30](../backlog/decision-contracts.md#d30--bounded-admission-and-replica-pacing).
Order: D29 alongside W88 replay correctness, then D30 pressure control. D28
establishes the failure contract; it does not activate session/ticket collection.

## Historical ordering

The Oct 2 A–O sequencing table is [archived](../archive/decision-plan-20261002.md).
Its former D28–D30 ASK state is superseded by the Oct 8 acceptance above;
historical measurements and failures remain evidence. Accepted means approved
design, not completed implementation or deployment acceptance.

<a id="d28--unresolved-client-death-salvage-choice"></a>
<a id="open-ask-rows--d29-p13-and-d30-p25"></a>
<a id="p13--d29--the-report-receipt-performance-plan-row-ask"></a>
<a id="p25--d30--the-apply-lag-remedy-performance-plan-row-ask"></a>

Former ask anchors are retained for existing links. Their current contracts
are D28–D30 above; the first-send validation skip requires its own proof under
D29, and no compaction-shape change is implied by D30.

**D25 writer admission routing — ACCEPTED Oct 6 2026.** The user selected
lane-local authoritative views before activation. Ordinary write admission must
read only its publication lane under ReadIndex; inode/lane coordination is
reserved for cold lane bootstrap and rare resize/fence operations. Do not
activate the staged inode-plus-lane RPC per application write. See the
[implementation checkpoint and remaining gates](archive/d25-admission-routing.md).


<a id="d31--recorded-abandoned-upload-policy"></a>

## D31 — recorded abandoned-upload policy

The Oct 7 [GC implementation checkpoint](2026-10/gc-implementation-20261007.md#approved-unpublished-body-policy)
records user approval: unpublished uploaded fragments may be discarded only
after their client's session is durably revoked, using durable PUT tickets.
This review assigns the missing register identity to that recorded policy; it
does not create a new approval or independently recover the approving exchange.

**Implementation:** [W86](../backlog/work-items.md#w86), pure metadata
state machine committed in `b3a11877`, staged for integration; production integration and distributed fault gates remain open. Oct 24: dead clients' unsettled tickets are drained into the orphan ledger after revocation, and a clean unmount revokes its own session ([evidence](2026-10/k13-d31-drain-20261024.md)).
Completed global revocation, durable lane/storage rejection floors, all-member
deletion acknowledgements and replay-floor retirement are required. Age,
disconnect and missing receipt are not authority. D28 accepts loss of unpublished buffered writes after client death and defers
automatic salvage; it does not relax these collection-authority requirements.

## D32–D35 — accepted namespace, scratch and command policies

**Accepted Oct 8, 2026:** the user accepted all four recommendations after the
W84 sizing and W91 command/script clarifications.

| ID / work item | Accepted choice | Contract / remaining gates |
| --- | --- | --- |
| D32 / W84 | Current 144-participant limit, no hardcoded directory depth; prompt atomic refusal with diagnostics; larger-operation protocol deferred. | [Contract](2026-10/accepted-namespace-scratch-20261008.md#d32--w84-bounded-namespace-transactions) |
| D33 / W90 | Opt-in fixed deadlines, owner renewal within operator limits, singly linked regular files, clock-safe conditional namespace deletion. No universal TTL. | [Contract](2026-10/accepted-namespace-scratch-20261008.md#d33--w90-opt-in-fixed-scratch-expiry) |
| D34 / W91 | Opt-in `.efs/` commands, initially readable Python 3 scripts using bounded versioned query paths and immutable results; real names win collisions. User revision: `.efs/find` and `.efs/stats` replace legacy `.find`/`.stats` under W92. | [Contract](2026-10/accepted-namespace-scratch-20261008.md#d34--w91-directory-local-efs-commands) |
| D35 / W81 | Sustained directory-local contention plus activity triggers spread, with hysteresis, bounded migration and measured configurable thresholds. | [Contract](2026-10/accepted-namespace-scratch-20261008.md#d35--w81-sustained-contention-directory-spreading) |

Accepted policy does not establish deployment acceptance. Numeric W81 settings,
query encoding and other implementation details must satisfy the linked gates;
configured expiry TTL is an operator choice, not a selected global default.


## RDMA test placement — accepted user instruction Oct 11, 2026

All RDMA work is tested either on the AMD cluster with software RDMA or on
`orcd-test` with hardware InfiniBand/RDMA. Hardware claims require the hardware
environment; software results remain separately scoped. Intel is the TCP
acceptance deployment, and its RDMA prerequisites do not block this work.
This selects test environments, not a new storage/protection contract or an
acceptance verdict. Track current-code transport validation under
[W106](../backlog/work-items.md#w106) and preserve each related work item's gates.
