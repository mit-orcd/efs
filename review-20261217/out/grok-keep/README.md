# Grok's candidate code, kept copies (fable, Dec 19)

Copies only; Grok's own folders under /Users/mike/grok* are untouched.

| File | What | Base | Restore |
|---|---|---|---|
| t1-ticket-813e98df4.bundle | T1 ticket wait candidate, branch grok/t1-ticket (board #658) | devel 4a738da18 | `git fetch <bundle> grok/t1-ticket:<name>` |
| a11-candA-647-91d4e7f48.bundle | A11 candidate A rev2, branch grok-2/a11-candA-647 (board #647) | devel 85f8db540 | same |
| w1d-cand-on-3ecc1c370.diff (+ -untracked.tar) | W1d stripe rwlock candidate (board #653); was never committed, working tree only | devel 3ecc1c370 | `git apply` |
| w1d-m1/m2/m3-*.diff | W1d's three mutants | devel 3ecc1c370 | `git apply` |
| candb.diff, candb-v2.diff, candb-v3.diff | R1 read candidate B, v1 to v3 (board #655, K424) | see /Users/mike/grok1-r1 | `git apply` |

The four branches of the shared repository (grok/read-known-1024, grok/k407, grok/append-4a, grok/a11-parta-cells) were reviewed on Dec 28; see the end of this page.
Results and logs: /Users/mike/grok1-r1, grok2-t1, grok2-w2, grok2-split, grok4-s1, grok7-cli, grok8-m1 (about 29 GiB); findings are on the tracker board threads #647, #653 to #658 and on K339, K424, K425, K427.
| t1-ticket-5160cf601.bundle | T1 final gated head (fault hooks, tests; supersedes 813e98df4) | devel 4a738da18 | `git fetch <bundle> grok/t1-ticket:<name>` |
| t2c-5-branches-20261220.bundle | T2 admit stages and T2c batch-session candidate, 5 branches: admit-stages f37c214c3, t2c-batch-session 5c07961d6, t2c-fault-hold a70885a12, t2c-mutant 7fba1c28d, t2c-stages 1572dcae5 with record files under docs/grok2-t2c/ (board #662) | devel cec23633a | `git fetch <bundle> grok/t2c-stages:<name>` |
| candb-v3-on-candA-6d994567e.patch | R1 read candidate B v3, complete (board #655). Replaces candb-v3.diff, which lists directories only and holds no code. Rebuilt by Astra from /Users/mike/grok1-r1/base and src-candb-v3; fable checked that applying it to base gives src-candb-v3's four files (Dec 20). sha256 prefix bd267ec49847861e | candidate A, 6d994567e | `patch -p1` |

## The four branches of the shared repository (tech lead, Dec 28)

`efs-3-branches-20261228.bundle` holds three of them; every base commit is on devel. Restore: `git fetch <bundle> grok/a11-parta-cells:<name>`.

| Branch | Head | Verdict |
|---|---|---|
| grok/read-known-1024 | 6d994567e | Wanted: goes into 1.1 by a merge of its own (K424). Not in the bundle. |
| grok/append-4a | 93fe2c2ee | Superseded: a1cb78659d on claude/append-4a has the same `src/meta`, `include/efs/meta_apply.h` and `tests/test_append_4a.c`, with more tests on top. That branch is the 1.2 starting point (K388). In the bundle. |
| grok/k407 | 230e3f508 | Covered: devel's `tests/test_kv_manifest_open.c` has its cases (8e696489b5) and the cut after the header (K418). In the bundle. |
| grok/a11-parta-cells | 2f91da0d6 | Not merged: K401's landed form keeps the read-ahead state on the open file with eight cursors, and `tests/test_k401_stale_image.py` checks the late image. Kept for its design note and the mounted shrink and shrink-then-extend cells. In the bundle. |


## Every file in this folder (Grok, Dec 28)

Base commit is the prerequisite the bundle requires, or the commit a diff or patch applies to. SHA-256 is of the file as committed. The three summary pages named below are `docs/status/2026-12/grok7-cli-drive-baseline-and-stored-rerun-20261228.md`, `docs/status/2026-12/grok7-putb-client-put-round-trip-20261228.md` and `docs/status/2026-12/grok2-split-largest-piece-and-candidate-a-20261228.md`.

| File | What it is | Commits or branch it holds | Base commit | SHA-256 | Row or page |
|---|---|---|---|---|---|
| README.md | This index | none | none | not listed: this file cannot contain its own SHA-256 | K339, K424 |
| a11-candA-647-91d4e7f48.bundle | Git bundle | branch grok-2/a11-candA-647 at 91d4e7f487, with 6665f629eb, 19279add03, 498d352d8b, 226be31c3a, 4c911649a9, ba5b5b5b04 and 1cbc9efb67 | 1c52ade336 (the earlier note above says devel 85f8db540, a later devel commit) | 3ea36fb7f650cf06723b55b9572c8a0af8931b52683bd6283c652d9bffcd8513 | K339; grok2-split-largest-piece-and-candidate-a-20261228.md |
| candb.diff | Diff, R1 read candidate B v1 (board #655) | no commit; uncommitted source copy | candidate A 6d994567e (`/Users/mike/grok1-r1/base` matches it in the four files the patch touches) | 0744e240d6578d63c5019e695708b659fd0d16bab7e7624d55821607af4f467d | K424 |
| candb-v2.diff | Diff, R1 read candidate B v2 against v1 (board #655) | no commit; uncommitted source copy | candidate B v1, on candidate A 6d994567e | fb6c902f107dbb361d427bb5d67fc38a27a4d769ab983e3919202a5818ff66ab | K424 |
| candb-v3.diff | Directory listing only, no code; replaced by the patch below (board #655) | no commit | candidate B v2 | 3f4a1fe84da5e1ab58eafb166ae1fc2fae5128377c4a2815ed0b6c0f1506f749 | K424 |
| candb-v3-on-candA-6d994567e.patch | Patch, R1 read candidate B v3, complete (board #655) | no commit; rebuilt by Astra | candidate A 6d994567e | bd267ec49847861e5ce77c20cee41b3bba90d64d5a897967bdbb1f366ab9c097 | K424 |
| efs-3-branches-20261228.bundle | Git bundle | grok/a11-parta-cells 2f91da0d6e, grok/append-4a 93fe2c2eee, grok/k407 230e3f5085 | 347b95c977, 3689b75536 and 032c273e13, all on devel | 1e50849c7dc55ef21eaf2f5639f92d43e4695cd9ba401374e35c7ce32b2bfa59 | K401, K388, K418 |
| t1-ticket-5160cf601.bundle | Git bundle | branch grok/t1-ticket at 5160cf6011, the final gated T1 head, which contains 813e98df44 | 4a738da18d | 26e86866bf02507ff79e3a8214334bb9e4e9fcb33c9ee824cd29dac3d385abf3 | docs/status/alpha-1.1-performance-design.md (T1) |
| t1-ticket-813e98df4.bundle | Git bundle | branch grok/t1-ticket at 813e98df44, the T1 ticket wait candidate | 4a738da18d | 9654531ce5aa40df3243237cd0a0ac96a5b52c204848e11623c654c1a2243e96 | docs/status/alpha-1.1-performance-design.md (T1) |
| t2c-5-branches-20261220.bundle | Git bundle | grok/admit-stages f37c214c39, grok/t2c-batch-session 5c07961d68, grok/t2c-fault-hold a70885a129, grok/t2c-mutant 7fba1c28dc, grok/t2c-stages 1572dcae53 | cec23633ab | 82f10faee3583d7cb2765fe8bdc4057f1e164f46eec9ad3dd422ee5f7c3fa340 | docs/status/alpha-1.1-performance-design.md (T2c) |
| w1d-4-branches-20261228.bundle | Git bundle, added Dec 28 | grok/w1d-stripe-rwlock 2cbbd535b7, grok/w1d-stripe-rwlock-m1 7ae98a9c3a, grok/w1d-stripe-rwlock-m2 6999965afb, grok/w1d-stripe-rwlock-m3 1a81231577 | 3ecc1c370e | 650a29264cf8b8fb8fd00cd6af57c08c256f150997c21c47bd4509b7f65c71d0 | K339 (W1d, board #653) |
| w1d-cand-on-3ecc1c370.diff | Diff, W1d stripe rwlock candidate, working tree only (board #653) | no commit; the branch commit 2cbbd535b7 of the same work is in w1d-4-branches-20261228.bundle | 3ecc1c370e | 1d1ae7c9ba2609db8e51893648f0f5df6a0562734114e009c7d858561a90fc06 | K339 (W1d) |
| w1d-cand-untracked.tar | Tar of the candidate's untracked file tests/test_w1d_resend_slot.c | no commit | 3ecc1c370e | 68be0b70557bc1168b01d15fdbb0e02745284e804ba9d9d7cdb564c655664e8e | K339 (W1d) |
| w1d-m1-session-seal-shared-on-3ecc1c370.diff | Diff, W1d mutant m1 (session seal shared), working tree only | no commit; the branch commit 7ae98a9c3a of the same work is in w1d-4-branches-20261228.bundle | 3ecc1c370e | 063117b2597adceb92d85c3c6072110084ef09afe344fd28b248f824e889a5d8 | K339 (W1d) |
| w1d-m1-session-seal-shared-untracked.tar | Empty tar: m1 had no untracked file | none | 3ecc1c370e | 5f70bf18a086007016e948b04aed3b82103a36bea41755b6cddfaf10ace3c6ef | K339 (W1d) |
| w1d-m2-stream-seal-shared-on-3ecc1c370.diff | Diff, W1d mutant m2 (stream seal shared), working tree only | no commit; the branch commit 6999965afb of the same work is in w1d-4-branches-20261228.bundle | 3ecc1c370e | 85da6900d3c11db9d6ebd89f3cd059e8d6b909e1de40e315c55e25a1b6dd19e2 | K339 (W1d) |
| w1d-m2-stream-seal-shared-untracked.tar | Empty tar: m2 had no untracked file | none | 3ecc1c370e | 5f70bf18a086007016e948b04aed3b82103a36bea41755b6cddfaf10ace3c6ef | K339 (W1d) |
| w1d-m3-no-slot-lock-on-3ecc1c370.diff | Diff, W1d mutant m3 (no slot lock), working tree only | no commit; the branch commit 1a81231577 of the same work is in w1d-4-branches-20261228.bundle | 3ecc1c370e | 42561826a0b64c280e75ae3b4f8932d332f84202f415c20a017b3b6e263f4315 | K339 (W1d) |
| w1d-m3-no-slot-lock-untracked.tar | Tar of m3's untracked file tests/test_w1d_resend_slot.c | no commit | 3ecc1c370e | 5621dbdba3c16e4ba6d21119e0e49e7818b57234404a0d6230da138b0e39117a | K339 (W1d) |
