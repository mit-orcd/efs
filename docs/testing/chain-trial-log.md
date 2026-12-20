# Chain trial log: finishing alpha 1.0 by the test plan

Started Dec 19 at the user's word: "lets try to finish alpha 1.0 using the test plan ... test is a test of the test plan. lets see if it works." One line per change and step: who ran it, seconds, result. A misfit is any place the chain did not fit: a step that could not run, a wait, or a rule in the way. Misfits are results, not failures to hide. Plan: [test-plan.md](test-plan.md).

## Changes

| Change | Step | Who | Seconds | Result | Misfit |
|---|---|---|---|---|---|

## Misfits

| # | When | Where in the chain | What happened | Effect |
|---|---|---|---|---|
| 1 | Dec 19 | issue flow B to C (start a worker) | The tech lead could not start fix workers: the app starts a new session only on a request the user types in the tech lead's session; the user's instruction relayed by fable is not enough | Workers wait for the user; the issue flow needs the user present at step B |
| 2 | Dec 19 | step 3 (3a/3b) | Test-only changes (all four candidate 5 fixes) gain nothing from the TCP and RDMA testers without a source change | Steps 1 and 2 only for test-only changes |
| 3 | Dec 19 | release gate (candidate 5) | Lanes on fcstor003, 005 and 006 built in one shared NFS tree at once, so G's result cannot be read | Rule: each lane builds in its own tagged tree; G needs a clean baseline on devel before the gate |
| 4 | Dec 19 | triage | The finding test of the alarming G line (test_k211_turn_content) was a known row (K388) and was taken for a new critical item because the register was not searched first | Triage greps tests/budgets.tsv and the K pages for the test name before proposing an item |
| 5 | Dec 19 | all steps | fable restarted the tracker (menu link "Test chain", tracker commit 1c48f01); holds and board intact; a refused connection around then was this | none seen |
| 6 | Dec 19 | triage | G's four build rows were first put in bin 2 (the shared tree) before that was shown; lane 3 then showed them alone in a private tree: the fault-units build compiles blake3_avx512.c without its AVX-512 flag on a host without AVX-512. Bin 2 withdrawn; bin 1, fixed by the fifth fixer commit | A second case of a cause stated before it was shown; G must run on a host without AVX-512 at least once per release |
| 7 | Dec 19 | triage runs | Lane 3's TMPDIR sat inside the tree on the NFS home of fcstor005; nine FUSE mounts were left there and a plain fusermount3 -u is refused | fcstor005 off gate use until cleared; rule: a runner refuses TMPDIR or mount dirs on NFS (check added to the gate templates in .claude/coord-scripts) |
| 8 | Dec 19 | issue flow B | Misfit 1 was resolved when the user typed the start in the tech lead's session: fixer (Sonnet medium), RDMA and TCP testers (Haiku medium) | none after the typed line |
| 9 | Dec 19 | unit gate (G) | The clean baseline on devel 3b35d22c6 (fcstor003, plain build, private tree, local disk) had 13 FAIL lines; no December run of the G command with 0 FAIL was found | A finding about the gate, not about devel: G has likely never been green at its current size; each line now has a bin or a pending single run |
| 10 | Dec 19 | step 2 (standing cluster) | The standing-cluster driver needed five review rounds and two real runs; the hosts, not its 40-check self-check, found a version-line count, a missing log directory and a build-time comparison. Its first gates summary said FAIL on every suite because its counter read comment lines as the header; the files were right | A fail-closed guard cost one round and no wrong pass. First step 2 on orcd-mini-chain (rdma, d003d9533, about 80 s): posix-core 218/218, 2client 72/72, durability 27/27, extras 5 of 6 with one named SKIP (mmap_write_read, L11) |
| 11 | Dec 19 | triage | Two more causes were stated before they were shown, then corrected by reading the source: w166's red was a test fault (its check matches the totals line every unmount prints since 828344273), not K393; and K249's mounted reproducer needs an EFS_FAULTS=1 build, so 'trigger not reached on fcstor' was the build, not the host | Read the test's own first lines and the source of a printed line before naming a cause. G gains part 2 (fault-build tests on a fault tree) |
| 12 | Dec 19 | issue flow | Messages to a busy session queue; lane 3 twice worked from an older list | One current list per worker on the board queue (/ui/board/queue), replaced whole; a message only says the list changed |
| 13 | Dec 20 | steps 1, 2, 4 and merge | The first change through the chain: the fixer's 16 test and build commits (branch claude/fix-c5-test-faults-893fbe, af6973103) went red-before and green on step 1, step 2 (make test, POSIX with the identity gate PASS) and fable's step 4, then merged on the user's yes (devel 0f29d45b5); 3a/3b did not apply (no src/). Three test-plan gaps found on the way: the step 2 POSIX command lacked the identity gate (verdict NOTRUN), make_test_summary.sh counted exit 77 as FAIL, and a combined make with fault-gate-bins raced two makes in one tree | test-plan.md names the identity gate (ca52bea3f); exit 77 is NOTRUN; fault-gate-bins refuses other goals and runs alone in the run book |
