# Candidate run plan check for the VERIFY blocks-yes rows (section P)

Read only. Nothing was run on any host, nothing was committed, no branch was changed. Source: devel at `7cc9d6531`, the main checkout.

Sources read: `scripts/candidate_plan.tsv`, `scripts/candidate_groups.tsv`, `docs/status/2026-12/candidate-4-runbook-20261213.md`, `docs/status/2026-12/consolidation-20261217.md`, and the 24 rows in `docs/status/k/`.

## Method and limits

- The rows: every `docs/status/k/K*.md` with `- State: VERIFY` and `- Blocks alpha: yes`. That is 24 rows.
- "Runnable on devel today" was checked statically. For each group the row names I checked that the command is not a placeholder (a command of `echo ...; exit 1` counts as NO), that the scripts and test files it names exist in the tree, and that the Makefile target it calls exists. **No group was executed.** Several groups take 1 to 300 minutes and need hosts, which this check does not use.
- Train membership uses the mapping in the brief. The devel copy of `consolidation-20261217.md` (section 3, "Order for group A") does not name trains 1 to 3. Its order is: K407 and the K384 second path first, then K398, then Codex piece A, then times-fix, then Codex piece B, then K403, K387 GET and K388 close cell, then K387-m2 and K385. Its section 2 C names Codex piece E as the carrier of K379.
- Hosts: none named here. The tracker decides them at run time.

## Table: the 24 VERIFY blocks-yes rows

"Members" is the plan's `members` column (the largest group of the row). "Runnable" = a named group or test exists and its command is not a placeholder.

| Row | Candidate group or named test that proves it | Members | Transport | Runnable on devel today | What is missing | Needs train |
|---|---|---|---|---|---|---|
| K015 | OT, OR, SK, SR (OT+OR cases: w52-20k, stepdown-8k, lostreply-2k) | 7 | either | yes | Members 7 is not 3, 6 or 9 (see flags). Cold-remount read and the historical W52 A/B are not in any group. | no (fix in devel) |
| K018 | none: tier c, no group, no test | 0 | tcp | **no** | No named proof. Cause not determined. Owed: the concurrent RDMA run of the cut-day serial plan; Hh is NOTRUN (D122). | no |
| K021 | Hc (TCP), OR (RDMA) | 3 | either | yes | The cut-day RDMA serial step is not in the plan. | no |
| K029 | OT, OR, SK, SR | 7 | either | yes | Members 7 (see flags). | no |
| K033 | Q3T, Q6T, Q9T, Q3R, Q6R, Q9R (gate a13-node-addition), Hd | 9 | either | yes | Owed: one H10 run over RDMA on the cut head. No H10 group exists in either TSV. | no |
| K038 | G, SC, Hi (test_k38_shared_chunk_pressure.py) | 3 | tcp | yes. Hi needs the ior 4.0.0 binary on the candidate host; its path is in the group line. | Hh is NOTRUN (D122) and the row does not need it. | no |
| K044 | Q3T, Q6T, Q9T, Q3R, Q6R, Q9R (gate a13-node-addition), Hd | 9 | either | yes | Owed: cold-query cases (wave 580) and H10 on distinct hosts. Neither is named in the plan. | no |
| K122 | G (test_k122_flush_direct, _late_report, _report_loop, _same_chunk, test_pub_stage) | 3 | tcp | yes | Owed: mounted refusal test, concurrent-writer and pressure throughput. No group. | no |
| K183 | SK (gate SK=memory) | 7 | tcp | command is real, but the memory verdict is **NOTRUN by design** in the 4 h soak | The row's own owed line asks for a 12 h soak after alpha. The candidate run cannot prove the blocks-yes claim. | no |
| K198 | SK (gate SK=memory) | 7 | tcp | same as K183 | Owed: a 12 h run of one unstopped mount after alpha (D68). | no |
| K217 | G (test_k217_dropped_read) | 3 | tcp | yes | Owed: a given-up multi-chunk set and a revoked delegation (K236). No group. | no |
| K220 | G (test_write_privileges) | 3 | tcp | yes | Owed: the 4 KiB by 8 processes figure, and a mount by real root. No group. | no |
| K256 | G (test_raft) | 3 | tcp | yes | Owed: RDMA figures. The plan has no RDMA group for this row. | no |
| K329 | G (test_k329_resume, test_session_admission, test_namespace_authority, test_ticket_status_pair, test_apply_wait) | 3 | tcp | yes | Owed: its own cell, 20 runs under load on a shared host. No group. | no |
| K335 | G (test_k335_decided_lock.py) | 3 | tcp | yes | none | no |
| K338 | G (test_k190_cut) | 3 | tcp | yes | Owed: the paused-appender case past the 30 s bound (EIO at about 31.7 s). Not named in any group. | no |
| K341 | G (test_k341_read_round_start.py) | 3 | tcp | yes | Owed: "decided by the K342 rerun". K342 is OPEN and has no group in the plan. | no |
| K344 | G, OT (sigkill-8k), IN (incarnations.py, 3 runs) | 3 | tcp | yes | none | no |
| K367 | G (test_k367_beat.py, test_raft) | 3 | tcp | yes | Owed: the natural-election series on the fixed head (K342 session). No group. | no |
| K369 | G (test_kv_flush_thread.py, test_kv_compact_no_wait.py, test_kv_wal_faults.py) | 3 | tcp | yes | Owed: "the K342 rerun with K367". No group. | no |
| K379 | K379C | 3 | tcp | **no**: K379C is a placeholder (`echo 'K379 space-returns cases not landed'; exit 1`) | The forwarding helpers are not written (owed: "Source only"). | **yes: no train 1-3 carries it** (Codex piece E, per consolidation section 2 C) |
| K383 | K383C | 3 | tcp | **no**: placeholder (`recovery-forward cases not landed`) | The mounted 4/6-member restart case and the `efs-mgmt status` view. Depends on K379's code. | **yes: not in devel; no train 1-3 carries it** |
| K384 | K384C | 3 | tcp | **no**: placeholder (`fsync-after-background-REPORT cases not landed`) | The red-before cell (plain and TSan), the mounted kill-after-fsync attempt. | **yes: train 1** (K384 second path) |
| K392 | K392C (real command: builds, then tests/test_k392_mounted.py) | 3 | tcp | yes | none for the blocks claim. The K392C cell also lives in `make test-long`. | no (fix on devel; bf00a2ef9914 is an ancestor of devel) |

### Counts

- **Rows with a runnable proof: 18** (K015, K021, K029, K033, K038, K044, K122, K217, K220, K256, K329, K335, K338, K341, K344, K367, K369, K392).
- **Rows without one: 6** (K018 no proof; K183 and K198 only a NOTRUN-by-design memory verdict; K379, K383 and K384 placeholder proofs).
- **Rows needing a train: 3.** K384 needs train 1. K379 and K383 are in no train: their fixes are not in devel and no train 1-3 carries them.

## Flags

1. **Cluster size 7.** K015, K029, K183 and K198 run 7 members (groups SK and SR). The brief asks for 3, 6 or 9. Either the plan or the size needs a ruling.
2. **Proofs that cannot prove the claim.** K183 and K198 read the memory trend NOTRUN by design in the 4 h soak. Their rows want a 12 h run after alpha. The candidate run does not close them.
3. **Owed items with no group.** Several rows list owed work that no group in `candidate_groups.tsv` covers: an H10 RDMA run (K033, K044); the cold-query cases (K044); RDMA figures (K256); a 20-run own cell (K329); a real-root mount and the 4 KiB figure (K220); a mounted refusal test (K122); a given-up multi-chunk set (K217); the K342 rerun (K341, K369) and the natural-election series (K367). K342 is OPEN and has no plan line.
4. **G is the proof for 14 rows.** G is `make test-all` at 30 min and 3 members. The plan says no passing whole run of G exists yet (dry run Nov 26: 2 tests failed). The G rows are K038, K122, K217, K220, K256, K329, K335, K338, K341, K344, K367, K369. Each stands only if G goes green on the candidate.
5. **K220 and K392.** K392's blocks note says K220 stays VERIFY until K392C is green in a candidate group. K220's plan line does not name K392C, so the link lives only in the note.
6. **Groups whose rows are all VERIFIED (could be dropped from the run).** The plan header says a VERIFIED row keeps its line and the next candidate runs it again on purpose. Dropping these groups therefore changes the plan's rule and needs the tech lead's and the user's yes. None is used by the 24 rows above. They are: DC, E3, Ha, Hb, He, Hg, K106, K111, K125, K252, K272, K273, K280, K284, K289, LF, ML, PN, RH, RN, SIR, SIT, SANT.

## Verdict

The plan covers 18 of the 24 rows with a runnable proof, but only as far as the G group and the qualify cells go. Six rows have no runnable proof. Three rows need train work before a candidate cut can prove them: K384 (train 1), K379 and K383 (no train yet).
