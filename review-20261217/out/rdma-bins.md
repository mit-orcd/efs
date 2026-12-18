# RDMA rows: bin 1 (hardware-RDMA cell required) or bin 2 (Owed line narrowed)

Source only. No host, no plan-file edit, no K-row edit. Basis: devel head `8d54b39d2` (plan line numbers are in `scripts/candidate_plan.tsv` at that head; group line numbers are in `scripts/candidate_groups.tsv`; matrix lines in `scripts/qualify_matrix.json`; driver lines in `scripts/qualify.py` and `tests/live/append_failover.py`). Input table: `review-20261217/out/plan-vs-blocks-yes.md`.

Rules applied (fable): bin 1 when the row's defect or fix is in code that runs only over RDMA, or the row names distinct hosts or RDMA as its condition, or no RDMA step exists for it. Bin 2 only when a named Q*R step drives the path over RDMA and its assertion covers the row's acceptance; "TCP is enough" alone does not qualify.

## Bin 2: Owed line narrowed (two rows)

| Row | Bin | Reason and evidence | Q*R step and assertion | Caveat |
|---|---|---|---|---|
| K157 | 2 | The Owed RDMA part is the E2 stop/start gate at 6 and 9 members. The path is client stop, which is transport-independent in the client; the RDMA part is the mount running over RDMA. `qualify_matrix.json` E2 lists `transports: [tcp, rdma]`; `qualify.py:607` sets `EFS_TRANSPORT` from the cluster. Plan line 131 has G and Q6T only. | `g_e2` (`qualify.py:1529-1553`): holder process in the mount, `client_stop` must be refused while busy, clean stop, remount. Asserts refused-while-busy, clean stop, remount. Does **not** assert the lock-hold time (0.1 to 0.2 s), which the row's own acceptance concerns. | Narrowing covers only the stop/remount part over RDMA. The lock-time part stays an open item in K157. Plan must add Q6R and Q9R steps (plan line 131). |
| K191 | 2 | The Owed RDMA part is "RDMA with the leader halted". The path is the O_APPEND reservation under a leader kill, which is member logic and transport-independent. The C3 gate runs `append_failover.py --failover kill` over RDMA: `qualify.py:2820` `live_gate(b_append, rdma=True)`, `qualify.py:1367-1372` (`--transport rdma`), `append_failover.py:488-489` (SIGKILL of the group leader). | C3 append-failover checks each EIO against the kill, via `eio_unexcused` (`append_failover.py:228-240`): an EIO not excused by a kill fails the gate. | C3 is a "once" cell at loopback-3 (`qualify_matrix.json` C3, rdma), not a Q3R step. K191's own defect test (`test_k191_late_reserve`) is a unit test on TCP and is not narrowed. Plan line 172 must add C3 over rdma. |

## Bin 1: hardware-RDMA cell required

| Row | State | Reason (file:line) |
|---|---|---|
| K005 | VERIFIED | Owed names the hardware-RDMA k05 groups (fstor007 or node9900). Plan line 9 runs `Hb` (tcp). No RDMA k05 group exists. |
| K006 | VERIFIED | Owed: distinct-host and RDMA decoder qualification. Plan line 10: OT and OR; the decoder over RDMA is only OR, not shown to cover the decoder. |
| K012 | VERIFIED | Owed: separate-host, physical-loss, stopped-voter, accept-starvation combinations, NOTRUN. Distinct hosts are the row's condition (plan line 12: Ha, tcp, single host only). |
| K013 | VERIFIED | Owed: live abandoned-upload collection, RDMA and distinct hosts (plan line 13: Q3T, OT, tcp). |
| K014 | VERIFIED | Owed: orcd-mini and multi-host torn-read gate (plan line 14: Q3T, OT, OR). Multi-host is the row's condition; orcd-mini is not a plan group. |
| K015 | VERIFY | Owed: lost-reply mode on distinct hosts (plan line 15: OR and SR are RDMA). Distinct hosts are the row's condition. |
| K016 | VERIFIED | Owed: RDMA cells reading through the checked GET (BT-3) (plan line 16: Q3R, Q6R, Q9R planned). RDMA read path is the row's defect path; planned but not recorded as run. |
| K018 | VERIFY | Owed: the concurrent RDMA run, serial step 1 (plan line 18: tier c, no group, tcp). Ruling: rdma_gate.sh serial step 1 (plan not yet edited). |
| K021 | VERIFY | Owed: k21 seven clients over RDMA (plan line 21: OR, rdma). Planned, run not recorded. |
| K022 | VERIFIED | Owed: snapshot import at production caps over RDMA (plan line 22: SIR, rdma, 480 min). Planned, run not recorded. |
| K029 | VERIFY | Owed: RDMA append and sustained-load qualification D63 (plan line 24: OR, SR). Planned, run not recorded. |
| K033 | VERIFY | Owed: one H10 run over RDMA on the candidate 4 cut head (plan line 26: no H10 group; Hd is tcp). |
| K034 | VERIFIED | Owed: live multi-host stop under load, cell `rdma-4x1` (plan line 27). Multi-host is the row's condition. |
| K035 | VERIFIED | Owed: distinct-host and RDMA stripe-durability acceptance (plan line 28: OT, OR). Distinct hosts named. |
| K037 | VERIFIED | Owed: distinct-host segment rebuild over RDMA and orcd-mini (plan line 30). Distinct hosts named. |
| K039 | VERIFIED | Owed: live multi-host stop, RDMA and orcd-mini checks (plan line 32). |
| K040 | VERIFIED | Owed: real-cluster and RDMA two-client shared-chunk acceptance (plan line 33: SC, tcp only; SC was cut at its 200 s ceiling on candidate 2). |
| K041 | VERIFIED | Owed: live multi-host, RDMA and orcd-mini gates (plan line 34: OT, OR). |
| K050 | VERIFIED | Owed: broader W159 latency and RDMA, multi-host (plan line 43: OT, OR). |
| K109 | VERIFIED | Owed: distinct hosts (the fix ran on xorinox with private members on loopback) (plan line 86: SIT, SIR). Distinct hosts named. |
| K110 | VERIFIED | Owed: settled combined-2k rerun on RDMA (plan line 87: OT, tcp). The RDMA combined-2k run is not in any Q*R step. |
| K113 | VERIFIED | Owed: production snapshot window, distinct hosts and RDMA (plan line 90: SIT, SIR). |
| K171 | VERIFIED | Owed: RDMA, and a mounted forced-copy, O_SYNC and partial-chunk case (plan line 185: G tcp, transport `either`). No Q*R step covers forced-copy or O_SYNC. Plan transport `either` is wrong for this row. |
| K252 | VERIFIED | Owed: RDMA, sanitizers, mounted short-count and O_APPEND plus O_SYNC cases (plan line 216: K252 tcp). No Q*R step found that asserts the mounted short count. |
| K256 | VERIFY | Owed: RDMA figures without other runs on the hosts (plan line 251: G tcp). Figures exist only on RDMA hardware. |
| K272 | VERIFIED | Owed: RDMA, direct I/O, mounted write-back half (plan line 219: K272 tcp). No Q*R step covers the direct-I/O or write-back half. |
| K273 | VERIFIED | Owed: RDMA, direct I/O, sanitized mounted client (plan line 220: K273 tcp). |
| K283 | FIXED | Owed: RDMA and 6-9 members, leader change during the batch, sanitizers (plan line 223: K283 tcp, 3 members). B6 over rdma at 6 and 9 members covers only part of the leader-change path; not narrowed. |
| K300 | OPEN | Owed: the candidate run of the OR group (rdma, plan line 254). Already RDMA; the TCP figure is a capacity statement. Kept as bin 1 for the RDMA run. |

## Back to VERIFY (fable: VERIFIED rows in bin 1 without their RDMA run)

The row's Owed line asks for an RDMA run that its row does not record, so each goes back to VERIFY. Changes are proposed here; K-row files were not edited.

K005, K006, K012, K013, K014, K016, K022, K034, K035, K037, K039, K040, K041, K050, K109, K110, K113, K171, K252, K272, K273 (21 rows).

Already VERIFY or FIXED and bin 1: K015, K018, K021, K029, K033, K256 (VERIFY); K283 (FIXED, stays FIXED until verified); K300 (OPEN).

## Not in the bins

Rows whose Owed line is "Nothing" and only mentions RDMA as a limit (K042, K043, K049, K199, K202, K209): no RDMA step is owed. Not counted.

## Counts

- Bin 2: 2 (K157, K191), each with a plan change still to make.
- Bin 1: 29 rows (K005, K006, K012, K013, K014, K015, K016, K018, K021, K022, K029, K033, K034, K035, K037, K039, K040, K041, K050, K109, K110, K113, K171, K252, K256, K272, K273, K283, K300).
- VERIFIED rows to go back to VERIFY: 21.
