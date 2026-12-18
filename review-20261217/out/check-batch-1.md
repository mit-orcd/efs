# CHECK rows, batch 1 of 5: plan test bodies against the Owed line

Source only. Read at devel `8d54b39d2`. Owed = the row's acceptance bullet; plan groups from `scripts/candidate_plan.tsv` and `scripts/candidate_groups.tsv`. Verdicts: matches / narrower / does not match / unjudged (no Owed line to read). Nothing was run. CHECK is not a pass.

| Row | Owed (short) | Plan group and test body | Verdict | Reason (file:line) |
|---|---|---|---|---|
| K001 | orcd-mini `stop.sh` and blocked-handler qualification; clean stop bounded and not a success on forced exit | OT(tcp): `k1-blocked-handler` = `tests/test_shutdown_bounded.py`; `clean-stop` = `scripts/evidence/x6/clean-stop.cmds:3`; own_runs.sh tcp list | narrower | The blocked-handler test covers the bound on the RDMA handler path (`test_shutdown_bounded.py:1-12`), but it runs on one host, not orcd-mini, and no `stop.sh` runs. `test_stop_blocked_stderr.py:1-10` checks the rc 0 bound, not that a forced exit is not reported as success. |
| K014 | orcd-mini and multi-host torn-read gate | Q3T(tcp): `k14-torn-read` in `scripts/qualify_matrix.json` (loopback-3); OR(rdma): same item | does not match | loopback-3 is a single host. `qualify_matrix.json:66` says the RDMA variant is also "private single-host clusters". No orcd-mini and no multi-host run. |
| K015 | lost-reply on distinct hosts; cold-remount read; historical W52 A/B | OT(tcp): `lostreply-2k`, `w52-20k` (`scripts/evidence/x6/tcp-h01-live.cmds:1-3`); OR(rdma); SK/SR (soak) | narrower | own_runs.sh:1 is "the single-host own-run batch"; lost-reply and W52 run on one host, not distinct hosts. A cold-remount read is not in OT, OR or the soak command lines read here (`candidate_groups.tsv` SK/SR). |
| K017 | candidate run with the harness that verifies after the writer has ended; 150 s run read 2 bad files | Hg(tcp): `scripts/evidence/k17/c1_one_host.py --seconds 3600` | matches | `c1_one_host.py:17-18`: B's final verification starts only after A's process has exited. The pass test is `errors=0 mismatch=0 verified_bad=0` (`c1_one_host.py:143`). Caveat: one host, 3600 s, not the 150 s run. |
| K019 | final-drain and lost-ledger reconciliation gate on the alpha profile; decision BT-5 | Q3T(tcp) and OT(tcp) | does not match | `scripts/qualify_matrix.json` has no drain or ledger item (grep for drain, ledger, reconcil, BT-5, alpha: no hits). Neither group runs the reconciliation. |
| K028 | (no Owed line in the row) | G(tcp): `make test-all`; plan tests `test_member_limit`, `test_placement` (`tests/test_placement.c`) | unjudged | The row has no Owed bullet to read. `tests/test_member_limit.py:1-6` is the F14 17th-joiner refusal (EFS_MAX_NODES = 16). The row text at line 13 is a VERIFIED note only. |
| K031 | (no Owed line in the row) | G(tcp), OR(rdma); `test_rdma_fork_poller`, `test_rdma_message` | unjudged | No Owed bullet in the row. The plan tests were not read in this batch. |
| K045 | (no Owed line in the row) | G(tcp); `test_raft` (`tests/test_raft.c`) | unjudged | No Owed bullet in the row. Line 13 is a VERIFIED note only. |
| K046 | (no Owed line in the row) | G(tcp); `test_raft`, `test_w130_dir_fault.py` | unjudged | No Owed bullet in the row. |
| K047 | (no Owed line in the row) | G(tcp); `test_get_integrity.py`, `test_k36_segment_recovery.py` | unjudged | No Owed bullet in the row. |

## Notes for the tech lead

- K028, K031, K045, K046, K047: the row has no Owed bullet, so there is nothing to match. Each still needs the Owed text written before its CHECK can be read as a pass or a mismatch.
- K001, K014, K015, K019 each have an Owed line that names a host set or a gate item the plan does not run (see reasons above). Their plan lines are not a substitute for those items.
- Not checked in this batch: the soak command lines for SK and SR beyond `candidate_groups.tsv`, and whether the Q3T and OT lists contain any further cold-remount step.
