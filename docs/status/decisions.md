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

## D274 (Jan 2, 2027): two findings of the second review of 1.0.5.0 go into 1.0.5.1
Full text: [decisions/2027-01.md](decisions/2027-01.md#d274-jan-2-2027-two-findings-of-the-second-review-of-1050-go-into-1051)
## D273 (Jan 2, 2027): the small findings of Grok's review of 1.0.5.0 go into 1.0.5.1
Full text: [decisions/2027-01.md](decisions/2027-01.md#d273-jan-2-2027-the-small-findings-of-groks-review-of-1050-go-into-1051)
## D272 (Jan 2, 2027): K695 and K696 go into 1.0.7
Full text: [decisions/2027-01.md](decisions/2027-01.md#d272-jan-2-2027-k695-and-k696-go-into-107)
## D271 (Jan 2, 2027): a release tag names three highlights and its notes; the six pushed tags are re-made so
Full text: [decisions/2027-01.md](decisions/2027-01.md#d271-jan-2-2027-a-release-tag-names-three-highlights-and-its-notes-the-six-pushed-tags-are-re-made-so)
## D270 (Jan 2, 2027): the join of Astra's reviewed commits and the repair of K694 go into 1.0.5.1
Full text: [decisions/2027-01.md](decisions/2027-01.md#d270-jan-2-2027-the-join-of-astras-reviewed-commits-and-the-repair-of-k694-go-into-1051)
## D269 (Jan 2, 2027): 1.0.5.0 is tagged after the IOR run on the merged version passes; K693 goes into 1.0.7
Full text: [decisions/2027-01.md](decisions/2027-01.md#d269-jan-2-2027-1050-is-tagged-after-the-ior-run-on-the-merged-version-passes-k693-goes-into-107)
## D268 (Jan 1, 2027): the 1.0.5.0 test runs drop what only re-checks repairs of earlier releases
Full text: [decisions/2027-01.md](decisions/2027-01.md#d268-jan-1-2027-the-1050-test-runs-drop-what-only-re-checks-repairs-of-earlier-releases)
## D267 (Jan 1, 2027): the performance branch's code goes into 1.0.5
Full text: [decisions/2027-01.md](decisions/2027-01.md#d267-jan-1-2027-the-performance-branchs-code-goes-into-105)
## D266 (Dec 31, 2026): release 1.0.5.0 includes the consolidation branch
Full text: [decisions/2026-12.md](decisions/2026-12.md#d266-dec-31-2026-release-1050-includes-the-consolidation-branch)
## D265 (Dec 30, 2026): 1.0.5.0 does not open 1.0.4 stores
Full text: [decisions/2026-12.md](decisions/2026-12.md#d265-dec-30-2026-1050-does-not-open-104-stores)
## D264 (Dec 30, 2026): release 1.0.5.0 starts using the isolated metadata engine; 1.0.5 becomes 1.0.5.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d264-dec-30-2026-release-1050-starts-using-the-isolated-metadata-engine-105-becomes-1051)
## D263 (Dec 30, 2026): the 1.0.4 test runs drop what only re-checks repairs of earlier releases
Full text: [decisions/2026-12.md](decisions/2026-12.md#d263-dec-30-2026-the-104-test-runs-drop-what-only-re-checks-repairs-of-earlier-releases)
## D262 (Dec 30, 2026): K258, K259 and K12 are closed; the window of 64 for K678 on a condition
Full text: [decisions/2026-12.md](decisions/2026-12.md#d262-dec-30-2026-k258-k259-and-k12-are-closed-the-window-of-64-for-k678-on-a-condition)
## D261 (Dec 30, 2026): what goes beyond the test process is dropped
Full text: [decisions/2026-12.md](decisions/2026-12.md#d261-dec-30-2026-what-goes-beyond-the-test-process-is-dropped)
## D260 (Dec 30, 2026): no speed comparison in the release test of 1.0.4; the test process is the one in the tracker
Full text: [decisions/2026-12.md](decisions/2026-12.md#d260-dec-30-2026-no-speed-comparison-in-the-release-test-of-104-the-test-process-is-the-one-in-the-tracker)
## D259 (Dec 30, 2026): 25 old status pages move to docs/status/archive after 1.0.4
Full text: [decisions/2026-12.md](decisions/2026-12.md#d259-dec-30-2026-25-old-status-pages-move-to-docsstatusarchive-after-104)
## D258 (Dec 30, 2026): the repair of K684 goes into alpha 1.0.4
Full text: [decisions/2026-12.md](decisions/2026-12.md#d258-dec-30-2026-the-repair-of-k684-goes-into-alpha-104)
## D257 (Dec 30, 2026): the repairs of K681 and K682 go into alpha 1.0.4
Full text: [decisions/2026-12.md](decisions/2026-12.md#d257-dec-30-2026-the-repairs-of-k681-and-k682-go-into-alpha-104)
## D256 (Dec 29, 2026): on a full store the last close() drops the appended bytes that did not fit
Full text: [decisions/2026-12.md](decisions/2026-12.md#d256-dec-29-2026-on-a-full-store-the-last-close-drops-the-appended-bytes-that-did-not-fit)
## D255 (Dec 29, 2026): the rule on clocks is amended; K675 keeps 1.0.3's speed
Full text: [decisions/2026-12.md](decisions/2026-12.md#d255-dec-29-2026-the-rule-on-clocks-is-amended-k675-keeps-103s-speed)
## D254 (Dec 30, 2026): two more packages, 1.0.10 for Grok and 1.0.11 for Astra
Full text: [decisions/2026-12.md](decisions/2026-12.md#d254-dec-30-2026-two-more-packages-1010-for-grok-and-1011-for-astra)
## D253 (Dec 29, 2026): as much of the metadata database code as possible goes into 1.0.4
Full text: [decisions/2026-12.md](decisions/2026-12.md#d253-dec-29-2026-as-much-of-the-metadata-database-code-as-possible-goes-into-104)
## D252 (Dec 29, 2026): K536 and K541 leave 1.0.4 for a later release
Full text: [decisions/2026-12.md](decisions/2026-12.md#d252-dec-29-2026-k536-and-k541-leave-104-for-a-later-release)
## D251 (Dec 30, 2026): 1.0.8 and 1.0.9 start as packages with code changes
Full text: [decisions/2026-12.md](decisions/2026-12.md#d251-dec-30-2026-108-and-109-start-as-packages-with-code-changes)
## D250 (Dec 29, 2026): 1.0.5 and 1.0.6 stay open
Full text: [decisions/2026-12.md](decisions/2026-12.md#d250-dec-29-2026-105-and-106-stay-open)
## D249 (Dec 29, 2026): what stays out of 1.0.4
Full text: [decisions/2026-12.md](decisions/2026-12.md#d249-dec-29-2026-what-stays-out-of-104)
## D248 (Dec 29, 2026): the tech lead finishes 1.0.4 from Grok's state
Full text: [decisions/2026-12.md](decisions/2026-12.md#d248-dec-29-2026-the-tech-lead-finishes-104-from-groks-state)
## D247 (Dec 29, 2026): K675 is not built on a clock; the rule on clocks stays
Full text: [decisions/2026-12.md](decisions/2026-12.md#d247-dec-29-2026-k675-is-not-built-on-a-clock-the-rule-on-clocks-stays)
## D246 (Dec 29, 2026): 1.0.3 is released with its limit of 1 s; a better way (K675) goes to 1.0.4
Full text: [decisions/2026-12.md](decisions/2026-12.md#d246-dec-29-2026-103-is-released-with-its-limit-of-1-s-a-better-way-k675-goes-to-104)
## D245 (Dec 29, 2026): releases 1.0.6 (speed on names) and 1.0.7 (error numbers and time stamps)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d245-dec-29-2026-releases-106-speed-on-names-and-107-error-numbers-and-time-stamps)
## D244 (Dec 29, 2026): release 1.0.5, RDMA performance
Full text: [decisions/2026-12.md](decisions/2026-12.md#d244-dec-29-2026-release-105-rdma-performance)
## D243 (Dec 29, 2026): 1.0.3 is a performance release, 1.0.4 the bug fix release
Full text: [decisions/2026-12.md](decisions/2026-12.md#d243-dec-29-2026-103-is-a-performance-release-104-the-bug-fix-release)
## D242 (Dec 29, 2026): 1.0.2 is released with K461 as a stated known problem
Full text: [decisions/2026-12.md](decisions/2026-12.md#d242-dec-29-2026-102-is-released-with-k461-as-a-stated-known-problem)
## D241 (Dec 28, 2026): K631's client repair goes into 1.0.2, its server repair into 1.0.3
Full text: [decisions/2026-12.md](decisions/2026-12.md#d241-dec-28-2026-k631s-client-repair-goes-into-102-its-server-repair-into-103)
## D240 (Dec 28, 2026): K615 to K623 go to the metadata track, 1.2 at the earliest
Full text: [decisions/2026-12.md](decisions/2026-12.md#d240-dec-28-2026-k615-to-k623-go-to-the-metadata-track-12-at-the-earliest)
## D239 (Dec 28, 2026): the standalone start of the metadata servers lands first and separately
Full text: [decisions/2026-12.md](decisions/2026-12.md#d239-dec-28-2026-the-standalone-start-of-the-metadata-servers-lands-first-and-separately)
## D238 (Dec 28, 2026): four repairs go into 1.0.3
Full text: [decisions/2026-12.md](decisions/2026-12.md#d238-dec-28-2026-four-repairs-go-into-103)
## D237 (Dec 28, 2026): K365 moves from 1.0.2 to 1.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d237-dec-28-2026-k365-moves-from-102-to-11)
## D236 (Dec 28, 2026): K121's data loss is repaired in 1.0.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d236-dec-28-2026-k121s-data-loss-is-repaired-in-102)
## D235 (Dec 28, 2026): K614's repair goes into 1.0.3
Full text: [decisions/2026-12.md](decisions/2026-12.md#d235-dec-28-2026-k614s-repair-goes-into-103)
## D234 (Dec 28, 2026): Claude work unrelated to 1.0.2 is wound down
Full text: [decisions/2026-12.md](decisions/2026-12.md#d234-dec-28-2026-claude-work-unrelated-to-102-is-wound-down)
## D233 (Dec 28, 2026): the fourteen repairs go into 1.0.3, K506 into 1.1, and K527 leaves 1.0.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d233-dec-28-2026-the-fourteen-repairs-go-into-103-k506-into-11-and-k527-leaves-102)
## D232 (Dec 28, 2026): fourteen errors are not repaired in 1.0.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d232-dec-28-2026-fourteen-errors-are-not-repaired-in-102)
## D231 (Dec 28, 2026): the metadata database isolation work is handed to Astra
Full text: [decisions/2026-12.md](decisions/2026-12.md#d231-dec-28-2026-the-metadata-database-isolation-work-is-handed-to-astra)
## D230 (Dec 28, 2026): K601's repair goes into 1.0.3
Full text: [decisions/2026-12.md](decisions/2026-12.md#d230-dec-28-2026-k601s-repair-goes-into-103)
## D229 (Dec 28, 2026): seven client rows go into 1.2; the five most severe client findings go into 1.0.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d229-dec-28-2026-seven-client-rows-go-into-12-the-five-most-severe-client-findings-go-into-102)
## D228 (Dec 28, 2026): K594, K595 and K598 go into 1.0.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d228-dec-28-2026-k594-k595-and-k598-go-into-102)
## D227 (Dec 28, 2026): what of 1.0.2 has not started moves to 1.0.3
Full text: [decisions/2026-12.md](decisions/2026-12.md#d227-dec-28-2026-what-of-102-has-not-started-moves-to-103)
## D225 (Dec 28, 2026): the K386 limit of D159 also stands for 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d225-dec-28-2026-the-k386-limit-of-d159-also-stands-for-101)
## D224 (Dec 28, 2026): 1.0.1 is released with the known problems in its notes; repairs go on in 1.0.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d224-dec-28-2026-101-is-released-with-the-known-problems-in-its-notes-repairs-go-on-in-102)
## D222 (Dec 27, 2026): the K584 repair joins 1.0.1; K583 and K585 are known limits; the whole final run starts over
Full text: [decisions/2026-12.md](decisions/2026-12.md#d222-dec-27-2026-the-k584-repair-joins-101-k583-and-k585-are-known-limits-the-whole-final-run-starts-over)
## D221 (Dec 26, 2026): the K580 repair joins 1.0.1; the whole final run starts over
Full text: [decisions/2026-12.md](decisions/2026-12.md#d221-dec-26-2026-the-k580-repair-joins-101-the-whole-final-run-starts-over)
## D220 (Dec 26, 2026): local branch release/1.0.2; devel takes 1.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d220-dec-26-2026-local-branch-release102-devel-takes-11)
## D219 (Dec 26, 2026): 1.0.2 takes over the stores of 1.0.1 servers
Full text: [decisions/2026-12.md](decisions/2026-12.md#d219-dec-26-2026-102-takes-over-the-stores-of-101-servers)
## D218 (Dec 25, 2026): the repair of the client that never ends joins 1.0.1; the refused start after a power loss is a known limit
Full text: [decisions/2026-12.md](decisions/2026-12.md#d218-dec-25-2026-the-repair-of-the-client-that-never-ends-joins-101-the-refused-start-after-a-power-loss-is-a-known-limit)
## D217 (Dec 25, 2026): the power-loss repair joins 1.0.1; its rarer second case is 1.0.2 work
Full text: [decisions/2026-12.md](decisions/2026-12.md#d217-dec-25-2026-the-power-loss-repair-joins-101-its-rarer-second-case-is-102-work)
## D216 (Dec 24, 2026): K510 and K395 are known limits in the final gate run of 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d216-dec-24-2026-k510-and-k395-are-known-limits-in-the-final-gate-run-of-101)
## D215 (Dec 24, 2026): the client crash repair joins 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d215-dec-24-2026-the-client-crash-repair-joins-101)
## D214 (Dec 24, 2026): the stale-read repair joins 1.0.1 if it is ready in time
Full text: [decisions/2026-12.md](decisions/2026-12.md#d214-dec-24-2026-the-stale-read-repair-joins-101-if-it-is-ready-in-time)
## D213 (Dec 24, 2026): the K475 stall and K558 are repaired in 1.0.1 before the final gate run
Full text: [decisions/2026-12.md](decisions/2026-12.md#d213-dec-24-2026-the-k475-stall-and-k558-are-repaired-in-101-before-the-final-gate-run)
## D212 (Dec 24, 2026): the startup line for stores damaged by K543 enters 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d212-dec-24-2026-the-startup-line-for-stores-damaged-by-k543-enters-101)
## D211 (Dec 24, 2026): a 1.0.2 release; K507 is fixed there, without a warning in the 1.0.1 notes
Full text: [decisions/2026-12.md](decisions/2026-12.md#d211-dec-24-2026-a-102-release-k507-is-fixed-there-without-a-warning-in-the-101-notes)
## D210 (Dec 24, 2026): the final gate run is without parts 10b and 10c
Full text: [decisions/2026-12.md](decisions/2026-12.md#d210-dec-24-2026-the-final-gate-run-is-without-parts-10b-and-10c)
## D209 (Dec 24, 2026; replaced the same day by D211): K507 goes to 1.2, with a warning in the 1.0.1 notes
Full text: [decisions/2026-12.md](decisions/2026-12.md#d209-dec-24-2026-replaced-the-same-day-by-d211-k507-goes-to-12-with-a-warning-in-the-101-notes)
## D208 (Dec 24, 2026): the K543 repair enters 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d208-dec-24-2026-the-k543-repair-enters-101)
## D207 (Dec 24, 2026): K531 and K527 stay out of 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d207-dec-24-2026-k531-and-k527-stay-out-of-101)
## D206 (Dec 24, 2026): merges into local devel on fable's go
Full text: [decisions/2026-12.md](decisions/2026-12.md#d206-dec-24-2026-merges-into-local-devel-on-fables-go)
## D205 (Dec 23, 2026): K512 goes to 1.2, with a line in the 1.0.1 notes
Full text: [decisions/2026-12.md](decisions/2026-12.md#d205-dec-23-2026-k512-goes-to-12-with-a-line-in-the-101-notes)
## D204 (Dec 23, 2026): users of 1.0 are warned about K531
Full text: [decisions/2026-12.md](decisions/2026-12.md#d204-dec-23-2026-users-of-10-are-warned-about-k531)
## D203 (Dec 23, 2026): K501's smaller fix goes into 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d203-dec-23-2026-k501s-smaller-fix-goes-into-101)
## D202 (Dec 23, 2026): K489 moves to 1.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d202-dec-23-2026-k489-moves-to-12)
## D201 (Dec 23, 2026): the bounded fix for K531 goes into 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d201-dec-23-2026-the-bounded-fix-for-k531-goes-into-101)
## D200 (Dec 23, 2026): 1.0.1 ships with the narrow window that K501's fix leaves, and its notes say so
Full text: [decisions/2026-12.md](decisions/2026-12.md#d200-dec-23-2026-101-ships-with-the-narrow-window-that-k501s-fix-leaves-and-its-notes-say-so)
## D199 (Dec 23, 2026): a refused file unlock is fixed in 1.0.1 if the change is small
Full text: [decisions/2026-12.md](decisions/2026-12.md#d199-dec-23-2026-a-refused-file-unlock-is-fixed-in-101-if-the-change-is-small)
## D198 (Dec 23, 2026): the scope of alpha 1.0.1 is frozen
Full text: [decisions/2026-12.md](decisions/2026-12.md#d198-dec-23-2026-the-scope-of-alpha-101-is-frozen)
## D197 (Dec 23, 2026): Astra does discovery and measurement for future features, no verify work
Full text: [decisions/2026-12.md](decisions/2026-12.md#d197-dec-23-2026-astra-does-discovery-and-measurement-for-future-features-no-verify-work)
## D196 (Dec 23, 2026): K508 is fixed in 1.0.1
Full text: [decisions/2026-12.md](decisions/2026-12.md#d196-dec-23-2026-k508-is-fixed-in-101)
## D195 (Dec 23, 2026): a save asks a busy server once more, then accepts two copies
Full text: [decisions/2026-12.md](decisions/2026-12.md#d195-dec-23-2026-a-save-asks-a-busy-server-once-more-then-accepts-two-copies)
## D194 (Dec 23, 2026): K508 moves to 1.2
Full text: [decisions/2026-12.md](decisions/2026-12.md#d194-dec-23-2026-k508-moves-to-12)
## D193 (Dec 23, 2026): Astra does verify work again, and only that
Full text: [decisions/2026-12.md](decisions/2026-12.md#d193-dec-23-2026-astra-does-verify-work-again-and-only-that)
## D192 (Dec 23, 2026): the metadata rows are regrouped into 1.4 and a new 1.5
Full text: [decisions/2026-12.md](decisions/2026-12.md#d192-dec-23-2026-the-metadata-rows-are-regrouped-into-14-and-a-new-15)
## D191 (Dec 23, 2026): an early 1.0.1 with the fixes of the 1.0 defects
Full text: [decisions/2026-12.md](decisions/2026-12.md#d191-dec-23-2026-an-early-101-with-the-fixes-of-the-10-defects)
## D190 (Dec 23, 2026): the 1.0 warning is not published; the defects are fixed
Full text: [decisions/2026-12.md](decisions/2026-12.md#d190-dec-23-2026-the-10-warning-is-not-published-the-defects-are-fixed)
## D189 (Dec 23, 2026): a defect that shows as a rate is VERIFIED only on a count
Full text: [decisions/2026-12.md](decisions/2026-12.md#d189-dec-23-2026-a-defect-that-shows-as-a-rate-is-verified-only-on-a-count)
## D188 (Dec 22, 2026): small unsaved changes are written out after about 30 seconds, as Linux does
Full text: [decisions/2026-12.md](decisions/2026-12.md#d188-dec-22-2026-small-unsaved-changes-are-written-out-after-about-30-seconds-as-linux-does)
## D187 (Dec 22, 2026): fcstor010 may be used again
Full text: [decisions/2026-12.md](decisions/2026-12.md#d187-dec-22-2026-fcstor010-may-be-used-again)
## D186 (Dec 22, 2026): network rules on efs4 for the K234 test
Full text: [decisions/2026-12.md](decisions/2026-12.md#d186-dec-22-2026-network-rules-on-efs4-for-the-k234-test)
## D185 — Astra is wound down; the tech lead builds the client improvements and extracts the metadata database (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d185--astra-is-wound-down-the-tech-lead-builds-the-client-improvements-and-extracts-the-metadata-database-user-dec-22)
## D184 — The metadata database runs by itself first, then it is filled, then optimized (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d184--the-metadata-database-runs-by-itself-first-then-it-is-filled-then-optimized-user-dec-22)
## D183 — Astra finds evidence and measures; code changes go to the tech lead (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d183--astra-finds-evidence-and-measures-code-changes-go-to-the-tech-lead-user-dec-22)
## D182 — A session cleans only its own earlier runs on a host; anything else needs the owner's approval by exact path (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d182--a-session-cleans-only-its-own-earlier-runs-on-a-host-anything-else-needs-the-owners-approval-by-exact-path-user-dec-22)
## D181 — A branch is deleted once the code, evidence or decisions it holds are committed on devel (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d181--a-branch-is-deleted-once-the-code-evidence-or-decisions-it-holds-are-committed-on-devel-user-dec-22)
## D180 — EFS follows POSIX strictly, except where Linux implements a feature less strictly; P23 is not a limit (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d180--efs-follows-posix-strictly-except-where-linux-implements-a-feature-less-strictly-p23-is-not-a-limit-user-dec-22)
## D179 — The six files reserved for Astra's four stopped workers are released (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d179--the-six-files-reserved-for-astras-four-stopped-workers-are-released-user-dec-22)
## D178 — 2^32 items per node is a metadata-only target in alpha 1.1 (user, Dec 22)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d178--232-items-per-node-is-a-metadata-only-target-in-alpha-11-user-dec-22)
## D177 — ORCD home for small things; everything else on ORCD scratch (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d177--orcd-home-for-small-things-everything-else-on-orcd-scratch-user-dec-21)
## D176 — Hosts are tagged good for I/O; efs1-3 take only work light on I/O (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d176--hosts-are-tagged-good-for-io-efs1-3-take-only-work-light-on-io-user-dec-21)
## D175 — Hosts are shared by activity: only performance, profiling and fill work needs a host alone (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d175--hosts-are-shared-by-activity-only-performance-profiling-and-fill-work-needs-a-host-alone-user-dec-21)
## D174 — Alpha 1.1 to 1.4 are buckets of scope; client and metadata work run in parallel (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d174--alpha-11-to-14-are-buckets-of-scope-client-and-metadata-work-run-in-parallel-user-dec-21)
## D173 — The metadata cluster is to be startable without FUSE and fragment storage, with the code organized that way (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d173--the-metadata-cluster-is-to-be-startable-without-fuse-and-fragment-storage-with-the-code-organized-that-way-user-dec-21)
## D172 — The metadata-only cluster skips storage fencing under a format-time marker (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d172--the-metadata-only-cluster-skips-storage-fencing-under-a-format-time-marker-user-dec-21)
## D171 — L12 to L15 are accepted alpha 1.0 limits (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d171--l12-to-l15-are-accepted-alpha-10-limits-user-dec-21)
## D170 — Alpha 1.0 released at d6c2a095ec2a (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d170--alpha-10-released-at-d6c2a095ec2a-user-dec-21)
## D169 — Delegated scope decisions: K260 to alpha 1.1 measured first; A11-G not in 1.1; grok-keep in git (fable under the user's delegation, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d169--delegated-scope-decisions-k260-to-alpha-11-measured-first-a11-g-not-in-11-grok-keep-in-git-fable-under-the-users-delegation-dec-21)
## D168 — Very long tests gate beta, not alpha (user, Dec 21)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d168--very-long-tests-gate-beta-not-alpha-user-dec-21)
## D167 — Metadata replication investigation in alpha 1.4
Full text: [decisions/undated.md](decisions/undated.md#d167--metadata-replication-investigation-in-alpha-14)
## D166 — Packed containers move to alpha 1.3; 1.1 keeps one file per fragment, payload only, header in the file name, 4 KiB lengths (user, Dec 19)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d166--packed-containers-move-to-alpha-13-11-keeps-one-file-per-fragment-payload-only-header-in-the-file-name-4-kib-lengths-user-dec-19)
## D165 — Grok's defects get K rows and 1.0 release-note lines; fixes go to 1.2 (user, Dec 19)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d165--groks-defects-get-k-rows-and-10-release-note-lines-fixes-go-to-12-user-dec-19)
## D164 — Rows not in work move to alpha 1.2; new findings go to 1.2; documented as limits (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d164--rows-not-in-work-move-to-alpha-12-new-findings-go-to-12-documented-as-limits-user-dec-18)
## D163 — times-fix lands in alpha 1.0 for K374, K376, K377 and K382; K412 fixed separately (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d163--times-fix-lands-in-alpha-10-for-k374-k376-k377-and-k382-k412-fixed-separately-user-dec-18)
## D162 — hot-path shared-state rows back to alpha 1.1, measured first; D124 packed containers confirmed (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d162--hot-path-shared-state-rows-back-to-alpha-11-measured-first-d124-packed-containers-confirmed-user-dec-18)
## D161 — alpha 1.1 performance scope restated: smaller fragment header, storage engine, 2^32 metadata items per node, client dd near the drive's rate (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d161--alpha-11-performance-scope-restated-smaller-fragment-header-storage-engine-232-metadata-items-per-node-client-dd-near-the-drives-rate-user-dec-18)
## D160 — IO performance figures come from physical hosts only (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d160--io-performance-figures-come-from-physical-hosts-only-user-dec-18)
## D159 — K386: many writers rewriting one range get a slow tail; a stated limit in 1.0, the fix (arrival-order admission) in alpha 1.1 (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d159--k386-many-writers-rewriting-one-range-get-a-slow-tail-a-stated-limit-in-10-the-fix-arrival-order-admission-in-alpha-11-user-dec-18)
## D158 — alpha 1.1 is the storage engine and fragment redesign plus the client speed work (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d158--alpha-11-is-the-storage-engine-and-fragment-redesign-plus-the-client-speed-work-user-dec-18)
## D157 — fixes deferred past alpha 1.0 go to alpha 1.2; alpha 1.1 is performance work (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d157--fixes-deferred-past-alpha-10-go-to-alpha-12-alpha-11-is-performance-work-user-dec-18)
## D156 — K388 class (b): a write() split into several requests is not atomic between two mounts; a stated limit in 1.0, fix in alpha 1.2 (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d156--k388-class-b-a-write-split-into-several-requests-is-not-atomic-between-two-mounts-a-stated-limit-in-10-fix-in-alpha-12-user-dec-18)
## D155 — two mounts, an O_APPEND writer beside a positional writer at the end of file: a stated limit in 1.0, the fix (APPEND-4A) in alpha 1.1 (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d155--two-mounts-an-o_append-writer-beside-a-positional-writer-at-the-end-of-file-a-stated-limit-in-10-the-fix-append-4a-in-alpha-11-user-dec-18)
## D154 — K388 P.2: overlapping writes from two mounts are a published limit in 1.0; the fix moves to alpha 1.1 (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d154--k388-p2-overlapping-writes-from-two-mounts-are-a-published-limit-in-10-the-fix-moves-to-alpha-11-user-dec-18)
## D153 — K414: the mount fails if no member is ready within 35 s; no retry option in 1.0 (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d153--k414-the-mount-fails-if-no-member-is-ready-within-35-s-no-retry-option-in-10-user-dec-18)
## D152 — K372: a file creation with no answer at 30 s waits up to about 30 s longer to learn its outcome (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d152--k372-a-file-creation-with-no-answer-at-30-s-waits-up-to-about-30-s-longer-to-learn-its-outcome-user-dec-18)
## D151 — K329 item f: another mount's stat() returns EIO while a live mount keeps bytes it could not store (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d151--k329-item-f-another-mounts-stat-returns-eio-while-a-live-mount-keeps-bytes-it-could-not-store-user-dec-18)
## D150 — D133 widened: a dead client blocks other clients' calls, reads and stat() included, on every file it had open and was using, until fenced (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d150--d133-widened-a-dead-client-blocks-other-clients-calls-reads-and-stat-included-on-every-file-it-had-open-and-was-using-until-fenced-user-dec-18)
## D149 — sudo tc/netem allowed on the six VMs only, for K012's physical packet-loss arm (user, Dec 18)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d149--sudo-tcnetem-allowed-on-the-six-vms-only-for-k012s-physical-packet-loss-arm-user-dec-18)
## D148 — WITHDRAWN: K363 (64-bit fragment hash) is built after 1.0, not before the candidate (user, Dec 17)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d148--withdrawn-k363-64-bit-fragment-hash-is-built-after-10-not-before-the-candidate-user-dec-17)
## D147 — K018: alpha 1.0 ships without the Hh proof that D122 postpones (user, Dec 17)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d147--k018-alpha-10-ships-without-the-hh-proof-that-d122-postpones-user-dec-17)
## D146 — mknod() returns EIO, like open(), when its creation gets no answer in time (user, Dec 17)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d146--mknod-returns-eio-like-open-when-its-creation-gets-no-answer-in-time-user-dec-17)
## D145 — Accepted for alpha 1.0: a file can appear after open() or mknod() returned EIO with no majority reachable (user, Dec 17)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d145--accepted-for-alpha-10-a-file-can-appear-after-open-or-mknod-returned-eio-with-no-majority-reachable-user-dec-17)
## D144 — An unanswered file creation returns EIO, not EBUSY (user, Dec 17)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d144--an-unanswered-file-creation-returns-eio-not-ebusy-user-dec-17)
## D143 — Codex agents may run test-only modified builds on their own test machines (user, Dec 15)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d143--codex-agents-may-run-test-only-modified-builds-on-their-own-test-machines-user-dec-15)
## D142 — codex-1 may book node9900 and node9901; the tracker keeps Codex use from overlapping (user, Dec 15)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d142--codex-1-may-book-node9900-and-node9901-the-tracker-keeps-codex-use-from-overlapping-user-dec-15)
## D141 — L43 accepted: space returns late after unlink() on a full file system (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d141--l43-accepted-space-returns-late-after-unlink-on-a-full-file-system-user-dec-14)
## D140 — W123 data is deleted (user, Dec 14; replaces D139's W123 half)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d140--w123-data-is-deleted-user-dec-14-replaces-d139s-w123-half)
## D139 — The old RDMA port 1981 tree (about 4 TB) may be deleted; W123 data stays pending confirmation (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d139--the-old-rdma-port-1981-tree-about-4-tb-may-be-deleted-w123-data-stays-pending-confirmation-user-dec-14)
## D138 — BUILD-ONCE: a held build host means building on another held can_build host of the group (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d138--build-once-a-held-build-host-means-building-on-another-held-can_build-host-of-the-group-user-dec-14)
## D137 — The K365 speed patch is planned for alpha 1.2, not in 1.0 (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d137--the-k365-speed-patch-is-planned-for-alpha-12-not-in-10-user-dec-14)
## D136 — K398 and K403 land Wednesday; the orcd-mini stores are deleted after the take-down (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d136--k398-and-k403-land-wednesday-the-orcd-mini-stores-are-deleted-after-the-take-down-user-dec-14)
## D135 — codex-2 deletes the 56 stores of the old port 1981 cluster (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d135--codex-2-deletes-the-56-stores-of-the-old-port-1981-cluster-user-dec-14)
## D134 — The EFS tracker alone decides which hosts and clusters are free (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d134--the-efs-tracker-alone-decides-which-hosts-and-clusters-are-free-user-dec-14)
## D133 — The wider dead-client limit is accepted for alpha 1.0; automatic fencing planned for alpha 1.1 (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d133--the-wider-dead-client-limit-is-accepted-for-alpha-10-automatic-fencing-planned-for-alpha-11-user-dec-14)
## D132 — K365's release decided after codex-4's real-cluster report; codex-1 runs the VM power-loss and full-device tests (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d132--k365s-release-decided-after-codex-4s-real-cluster-report-codex-1-runs-the-vm-power-loss-and-full-device-tests-user-dec-14)
## D131 — Accepted for alpha 1.0: bytes kept after fsync() or close() returned EIO are stored later (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d131--accepted-for-alpha-10-bytes-kept-after-fsync-or-close-returned-eio-are-stored-later-user-dec-14)
## D130 — codex-2's standing port 1981 cluster comes down (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d130--codex-2s-standing-port-1981-cluster-comes-down-user-dec-14)
## D129 — L40 accepted: the K388 order fix's direct-I/O price for alpha 1.0 (user, Dec 14)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d129--l40-accepted-the-k388-order-fixs-direct-io-price-for-alpha-10-user-dec-14)
## D128 — No limit: bytes of a call that returned an I/O error never appear later (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d128--no-limit-bytes-of-a-call-that-returned-an-io-error-never-appear-later-user-dec-13)
## D127 — d3 and d4 run a fixed amount of work, not a fixed time; elapsed time is the tracked figure (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d127--d3-and-d4-run-a-fixed-amount-of-work-not-a-fixed-time-elapsed-time-is-the-tracked-figure-user-dec-13)
## D125 — L37 accepted: a read() behind a stuck write can return EIO after about 16 s (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d125--l37-accepted-a-read-behind-a-stuck-write-can-return-eio-after-about-16-s-user-dec-13)
## D126 — K374: option B plus the write age, as XFS behaves (user, Dec 13; fable's reading of a pasted yes)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d126--k374-option-b-plus-the-write-age-as-xfs-behaves-user-dec-13-fables-reading-of-a-pasted-yes)
## D124 — K351: build packed fragment containers directly; payload-only files only as the fallback (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d124--k351-build-packed-fragment-containers-directly-payload-only-files-only-as-the-fallback-user-dec-13)
## D123 — alpha 1.1 and alpha 1.2 swap their contents: the storage engine and fragment redesign comes first (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d123--alpha-11-and-alpha-12-swap-their-contents-the-storage-engine-and-fragment-redesign-comes-first-user-dec-13)
## D122 — ior runs wait until alpha 1.1 and 1.2 are implemented (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d122--ior-runs-wait-until-alpha-11-and-12-are-implemented-user-dec-13)
## D121 — K360 moves to alpha 1.2 (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d121--k360-moves-to-alpha-12-user-dec-13)
## D120 — W41 stays; W53's close() tail is a known limitation of alpha 1.0 (user, Dec 13)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d120--w41-stays-w53s-close-tail-is-a-known-limitation-of-alpha-10-user-dec-13)
## D119 — ior may be downloaded and built on the test hosts (user, Dec 12)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d119--ior-may-be-downloaded-and-built-on-the-test-hosts-user-dec-12)
## D118 — K263 to K267 and K339 do not block alpha 1.0; they are alpha 1.1 (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d118--k263-to-k267-and-k339-do-not-block-alpha-10-they-are-alpha-11-user-dec-11)
## D117 — fcstor003 to fcstor006 may also be RDMA clients; a host booked as a client is not in a cluster (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d117--fcstor003-to-fcstor006-may-also-be-rdma-clients-a-host-booked-as-a-client-is-not-in-a-cluster-user-dec-11)
## D116 — One libfuse, 3.18.3, deployed once per host; all testing for alpha 1.0 and later uses it (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d116--one-libfuse-3183-deployed-once-per-host-all-testing-for-alpha-10-and-later-uses-it-user-dec-11)
## D115 — The io_uring transport test of the mount goes to alpha 1.2 (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d115--the-io_uring-transport-test-of-the-mount-goes-to-alpha-12-user-dec-11)
## D114 — Where things go on the test hosts: fcstor are servers only; per-commit source, binaries and logs (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d114--where-things-go-on-the-test-hosts-fcstor-are-servers-only-per-commit-source-binaries-and-logs-user-dec-11)
## D113 — More drives must never make an operation slower: software uses every store in parallel (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d113--more-drives-must-never-make-an-operation-slower-software-uses-every-store-in-parallel-user-dec-11)
## D112 — K256 and K300 block alpha 1.0: find and fix the cost of one member leading both metadata groups (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d112--k256-and-k300-block-alpha-10-find-and-fix-the-cost-of-one-member-leading-both-metadata-groups-user-dec-11)
## D111 — The coordinator owns K208 again; D77 superseded (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d111--the-coordinator-owns-k208-again-d77-superseded-user-dec-11)
## D110 — Observability (per-operation totals, call IDs, span records) goes to alpha 1.2 (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d110--observability-per-operation-totals-call-ids-span-records-goes-to-alpha-12-user-dec-11)
## D109 — P24 is a published limit: a hung metadata leader holds another mount's call 30 s (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d109--p24-is-a-published-limit-a-hung-metadata-leader-holds-another-mounts-call-30-s-user-dec-11)
## D108 — The coordinator owns K236 again; D76 superseded (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d108--the-coordinator-owns-k236-again-d76-superseded-user-dec-11)
## D107 — K301 blocks alpha 1.0 (user, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d107--k301-blocks-alpha-10-user-dec-11)
## D106 — K186 is published limit P30; D66 amended (delegated by the user to fable questions, Dec 11)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d106--k186-is-published-limit-p30-d66-amended-delegated-by-the-user-to-fable-questions-dec-11)
## D105 — Recovery verification is driven by metadata (K295) (user, Dec 10)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d105--recovery-verification-is-driven-by-metadata-k295-user-dec-10)
## D104 — K297 blocks alpha 1.0 (user, Dec 10)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d104--k297-blocks-alpha-10-user-dec-10)
## D103 — K294 is the published limit P25: kept, D102 withdrawn; automatic fencing goes to alpha 1.1 (delegated by the user to fable questions, Dec 10)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d103--k294-is-the-published-limit-p25-kept-d102-withdrawn-automatic-fencing-goes-to-alpha-11-delegated-by-the-user-to-fable-questions-dec-10)
## D102 — K294 blocks alpha 1.0 (user, Dec 10)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d102--k294-blocks-alpha-10-user-dec-10)
## D101 — K293 blocks alpha 1.0 (user, Dec 10)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d101--k293-blocks-alpha-10-user-dec-10)
## D100 — K290 does not block alpha 1.0 (user, Dec 10)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d100--k290-does-not-block-alpha-10-user-dec-10)
## D99 — K289 blocks alpha 1.0 (user, Dec 9)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d99--k289-blocks-alpha-10-user-dec-9)
## D98 — K285 option 2, K286 option 1, the coordinator's session builds; K287 and K288 block alpha 1.0 (user, Dec 9)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d98--k285-option-2-k286-option-1-the-coordinators-session-builds-k287-and-k288-block-alpha-10-user-dec-9)
## D97 — K285 and K286 block alpha 1.0 (user, Dec 9)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d97--k285-and-k286-block-alpha-10-user-dec-9)
## D96 — K284 blocks alpha 1.0 (user, Dec 9)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d96--k284-blocks-alpha-10-user-dec-9)
## D95 — K260, K261 and K274 move to alpha 1.1 (user, Dec 9)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d95--k260-k261-and-k274-move-to-alpha-11-user-dec-9)
## D94 — K257: after one upload of a flush fails, the uploads already queued beside it finish (coordinator, Dec 8)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d94--k257-after-one-upload-of-a-flush-fails-the-uploads-already-queued-beside-it-finish-coordinator-dec-8)
## D93 — K252: an O_SYNC or O_DSYNC write() returns what fsync() of that file would return (ruled at the user's request, Dec 8)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d93--k252-an-o_sync-or-o_dsync-write-returns-what-fsync-of-that-file-would-return-ruled-at-the-users-request-dec-8)
## D92 — K005: an operator's fence alone releases the fenced session's cache rights (ruled at the user's request, Dec 8)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d92--k005-an-operators-fence-alone-releases-the-fenced-sessions-cache-rights-ruled-at-the-users-request-dec-8)
## D91 — K260 and K261 block Alpha 1.0 (user, Dec 7)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d91--k260-and-k261-block-alpha-10-user-dec-7)
## D90 — pwrite() on an O_APPEND descriptor appends, as on Linux (user, Dec 7)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d90--pwrite-on-an-o_append-descriptor-appends-as-on-linux-user-dec-7)
## D89 — three write-publication improvements block alpha 1.1 (user, Dec 7)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d89--three-write-publication-improvements-block-alpha-11-user-dec-7)
## D88 — efs-bench is fixed to ask for a file's rights; no limit line (user, Dec 7, asked by the K236 fork)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d88--efs-bench-is-fixed-to-ask-for-a-files-rights-no-limit-line-user-dec-7-asked-by-the-k236-fork)
## D87 — the io_uring transport test (K254) moves to alpha 1.1 (user, Dec 7)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d87--the-io_uring-transport-test-k254-moves-to-alpha-11-user-dec-7)
## D86 — K190 case (i): a mount whose fsync() failed discards the refused bytes and gives the file's rights back (user, Dec 7, asked by the K236 fork)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d86--k190-case-i-a-mount-whose-fsync-failed-discards-the-refused-bytes-and-gives-the-files-rights-back-user-dec-7-asked-by-the-k236-fork)
## D85 — a new cluster's root directory belongs to whoever forms it (user, Dec 6)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d85--a-new-clusters-root-directory-belongs-to-whoever-forms-it-user-dec-6)
## D84 — the default fuse3 is a private libfuse, the latest 3.18.x release; the minimum is 3.18.0 (user, Dec 6)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d84--the-default-fuse3-is-a-private-libfuse-the-latest-318x-release-the-minimum-is-3180-user-dec-6)
## D83 — K236: a mount gets a new file's cache rights inside the create; existing files keep the cost of their first writes (user, Dec 5, relayed)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d83--k236-a-mount-gets-a-new-files-cache-rights-inside-the-create-existing-files-keep-the-cost-of-their-first-writes-user-dec-5-relayed)
## D82 — a test of the io_uring transport on amd is a gate for alpha 1.0 (user, Dec 4)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d82--a-test-of-the-io_uring-transport-on-amd-is-a-gate-for-alpha-10-user-dec-4)
## D81 — alpha 1.0 requires libfuse 3.17.4 or newer (user, Dec 4)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d81--alpha-10-requires-libfuse-3174-or-newer-user-dec-4)
## D80 — K171: `close()` and `fsync()` beside a nonstop rewriter store and report the call's own copy of each unsent chunk (user, Dec 4)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d80--k171-close-and-fsync-beside-a-nonstop-rewriter-store-and-report-the-calls-own-copy-of-each-unsent-chunk-user-dec-4)
## D79 — fsync() of a partly rewritten file keeps reading the old chunks one at a time; the side-by-side change is dropped (user, Dec 4)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d79--fsync-of-a-partly-rewritten-file-keeps-reading-the-old-chunks-one-at-a-time-the-side-by-side-change-is-dropped-user-dec-4)
## D78 — K236: a call that waits on a silent mount follows D64: an error after the no-progress budget, no automatic take-over (user, Dec 3, relayed)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d78--k236-a-call-that-waits-on-a-silent-mount-follows-d64-an-error-after-the-no-progress-budget-no-automatic-take-over-user-dec-3-relayed)
## D77 — K208 is built by another agent; the coordinator's wait-on-progress fix is dropped (user, Dec 2)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d77--k208-is-built-by-another-agent-the-coordinators-wait-on-progress-fix-is-dropped-user-dec-2)
## D76 — K236 blocks alpha 1.0 and is built by another agent, not by the coordinator's sessions (user, Dec 2)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d76--k236-blocks-alpha-10-and-is-built-by-another-agent-not-by-the-coordinators-sessions-user-dec-2)
## D75 — K190: the correct fix lands at 17 to 28% slower extending streams; the speed is a row of its own (user, Dec 2)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d75--k190-the-correct-fix-lands-at-17-to-28-slower-extending-streams-the-speed-is-a-row-of-its-own-user-dec-2)
## D74 — K236: writes of two mounts to one file keep strict POSIX order; a mount caches writes to a file only while no other mount uses it (user, Dec 2 UTC)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d74--k236-writes-of-two-mounts-to-one-file-keep-strict-posix-order-a-mount-caches-writes-to-a-file-only-while-no-other-mount-uses-it-user-dec-2-utc)
## D73 — K190: `fsync()` waits until every record of a file's extension is applied; the commit step does not publish the size early (user, Dec 1)
Full text: [decisions/2026-12.md](decisions/2026-12.md#d73--k190-fsync-waits-until-every-record-of-a-files-extension-is-applied-the-commit-step-does-not-publish-the-size-early-user-dec-1)
## D72 — When a client dies before sending its bytes, a gap below another client's stored bytes reads as zeros; a client's own size never covers its own lost bytes (user, Nov 29)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d72--when-a-client-dies-before-sending-its-bytes-a-gap-below-another-clients-stored-bytes-reads-as-zeros-a-clients-own-size-never-covers-its-own-lost-bytes-user-nov-29)
## D71 — After an extend, bytes above the old size read as zeros, also when a killed writer had published chunks there (user, Nov 29)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d71--after-an-extend-bytes-above-the-old-size-read-as-zeros-also-when-a-killed-writer-had-published-chunks-there-user-nov-29)
## D70 — A lost unsynced write leaves the file as if it never happened: the published size never covers a byte that is not stored (user, Nov 28)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d70--a-lost-unsynced-write-leaves-the-file-as-if-it-never-happened-the-published-size-never-covers-a-byte-that-is-not-stored-user-nov-28)
## D69 — Accepted bytes that a forced unmount of a full mount loses must not read back as zeros (user, Nov 28)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d69--accepted-bytes-that-a-forced-unmount-of-a-full-mount-loses-must-not-read-back-as-zeros-user-nov-28)
## D68 — The two 12.5 h soak runs are the memory evidence for K183 and K198 (user, Nov 28)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d68--the-two-125-h-soak-runs-are-the-memory-evidence-for-k183-and-k198-user-nov-28)
## D67 — Rare defects are parked as known errors (user, Nov 27)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d67--rare-defects-are-parked-as-known-errors-user-nov-27)
## D66 — One read() must not return old data cut short by another client's truncate, also when the kernel splits it (user, Nov 27)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d66--one-read-must-not-return-old-data-cut-short-by-another-clients-truncate-also-when-the-kernel-splits-it-user-nov-27)
## D65 — A read racing another client's truncate must not return the old length with zeros (user, Nov 27)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d65--a-read-racing-another-clients-truncate-must-not-return-the-old-length-with-zeros-user-nov-27)
## D64 — A write or close waits on acknowledgement progress, not on a fixed deadline (user, Nov 27)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d64--a-write-or-close-waits-on-acknowledgement-progress-not-on-a-fixed-deadline-user-nov-27)
## D63 — The endurance soak gets an RDMA mode (user, Nov 25)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d63--the-endurance-soak-gets-an-rdma-mode-user-nov-25)
## D62 — K169: a full `.efs` query table evicts its oldest idle stream (user, Nov 24)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d62--k169-a-full-efs-query-table-evicts-its-oldest-idle-stream-user-nov-24)
## D61 — Alpha 1.0 surface: the proposed operator commands (user, Nov 24)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d61--alpha-10-surface-the-proposed-operator-commands-user-nov-24)
## D60 — Stage 2 run rules: run-map questions 1 to 5 and 7 to 10 (user, Nov 24)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24)
## D59 — K129: a dead append owner is fenced by the operator only; supersedes D54 (user, Nov 21, recorded Nov 24)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d59--k129-a-dead-append-owner-is-fenced-by-the-operator-only-supersedes-d54-user-nov-21-recorded-nov-24)
## D58 — K150: build the receipt-window collection (user, Nov 24)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d58--k150-build-the-receipt-window-collection-user-nov-24)
## D57 — K165: rework the rename and keep the victim pin (user, Nov 23)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d57--k165-rework-the-rename-and-keep-the-victim-pin-user-nov-23)
## D56 — K151: the packer's remaining lag is a known limit for alpha (user, Nov 23)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d56--k151-the-packers-remaining-lag-is-a-known-limit-for-alpha-user-nov-23)
## D55 — W123 recovery feature stays deferred past alpha (user, Nov 13)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d55--w123-recovery-feature-stays-deferred-past-alpha-user-nov-13)
## D54 — K129: a dead append owner is fenced automatically (user, Nov 13)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d54--k129-a-dead-append-owner-is-fenced-automatically-user-nov-13)
## D53 — K121 and K126: do not break POSIX, close the remaining window (user, Nov 12)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d53--k121-and-k126-do-not-break-posix-close-the-remaining-window-user-nov-12)
## D52 — K121: merge the partial fix, accept the remaining window for alpha (user, Nov 12)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d52--k121-merge-the-partial-fix-accept-the-remaining-window-for-alpha-user-nov-12)
## D51 — test hosts limited to eight; no fcstor hosts for new sessions (user, Nov 12)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d51--test-hosts-limited-to-eight-no-fcstor-hosts-for-new-sessions-user-nov-12)
## D50 — K32 moves to Stage 3 (user, Nov 10)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d50--k32-moves-to-stage-3-user-nov-10)
## D49 — K110: build the cross-incarnation durability proof (user, Nov 10)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d49--k110-build-the-cross-incarnation-durability-proof-user-nov-10)
## D48 — alpha 1.0 cluster sizes 3, 6 and 9; ior throughput must rise with the member count (user, Nov 10)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10)
## D47 — test storage on the fcstor hosts: any `/data1/NN`, cleaned up (user, Nov 10)
Full text: [decisions/2026-11.md](decisions/2026-11.md#d47--test-storage-on-the-fcstor-hosts-any-data1nn-cleaned-up-user-nov-10)
## D46 — Task Z decisions, item by item (user, Oct 28)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d46--task-z-decisions-item-by-item-user-oct-28)
## D45 — Stage 1 decisions taken Oct 28 (user, in one pass)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d45--stage-1-decisions-taken-oct-28-user-in-one-pass)
## D44 — the K22 release gates stay in `make test-long` (user, Oct 26)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d44--the-k22-release-gates-stay-in-make-test-long-user-oct-26)
## D43 — `.efs` and expiry ship in alpha 1.0 (user, Oct 25)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d43--efs-and-expiry-ship-in-alpha-10-user-oct-25)
## D42 — alpha 1.0 decisions taken Oct 24 (user, with review conditions)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d42--alpha-10-decisions-taken-oct-24-user-with-review-conditions)
## D41 — K9 / W87 closed without resolution (user, Oct 24)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d41--k9--w87-closed-without-resolution-user-oct-24)
## D40 — alpha 1.0 scope decisions taken Oct 23 (user, in one pass)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d40--alpha-10-scope-decisions-taken-oct-23-user-in-one-pass)
## D39 — authoritative configured cluster membership (accepted Oct 23, see D40; implementation model-first)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d39--authoritative-configured-cluster-membership-accepted-oct-23-see-d40-implementation-model-first)
## D38 — metadata placement ladder across the alpha releases (accepted Oct 22)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d38--metadata-placement-ladder-across-the-alpha-releases-accepted-oct-22)
## D37 — packing and container engine removed from devel (taken Oct 16)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d37--packing-and-container-engine-removed-from-devel-taken-oct-16)
## D36 — node-count protection contract (accepted Oct 9)
Full text: [decisions/2026-10.md](decisions/2026-10.md#d36--node-count-protection-contract-accepted-oct-9)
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
Full text: [decisions/undated.md](decisions/undated.md#d25d27--accepted-implementation-separately-gated)
## D28–D30 — accepted Oct 8, 2026
Full text: [decisions/2026-10.md](decisions/2026-10.md#d28d30--accepted-oct-8-2026)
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
Full text: [decisions/undated.md](decisions/undated.md#d31--recorded-abandoned-upload-policy)
## D32–D35 — accepted namespace, scratch and command policies
Full text: [decisions/undated.md](decisions/undated.md#d32d35--accepted-namespace-scratch-and-command-policies)
## RDMA test placement — accepted user instruction Oct 11, 2026

All RDMA work is tested either on the AMD cluster with software RDMA or on
`orcd-test` with hardware InfiniBand/RDMA. Hardware claims require the hardware
environment; software results remain separately scoped. Intel is the TCP
acceptance deployment, and its RDMA prerequisites do not block this work.
This selects test environments, not a new storage/protection contract or an
acceptance verdict. Track current-code transport validation under
[W106](../backlog/work-items.md#w106) and preserve each related work item's gates.
