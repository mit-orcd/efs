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
