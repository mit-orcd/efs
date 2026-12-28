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
