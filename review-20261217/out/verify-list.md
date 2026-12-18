# The 21 proposed VERIFIED rows: which have an RDMA-only or distinct-host-only defect

Source only. Read at devel `8d54b39d2` (the row files under `docs/status/k/`). No row edited, no host used. Test: a row goes back to VERIFY only if its defect needs RDMA or distinct hosts, and every recorded green is TCP or single-host loopback.

Every row's Dec 11 line reads: "every plan check PASS on `2e855776f`, TCP and RDMA combined." That line gives no host layout, so it is counted as neither distinct-host nor single-host evidence. It is quoted where it is the only green.

## Result

**Back to VERIFY: one row.**

| Row | Defect needs | Recorded greens (quoted) | Verdict |
|---|---|---|---|
| K109 | Stalled member's storage-fence error fails clean unmounts (Invariant, line 12) | Row line 27: "PASS on xorinox with three private members, not run on distinct hosts or at production caps" (Nov 11, wave 80). Owed line 13: "distinct hosts (the fix ran on xorinox with three private members on loopback)". Dec 11 line: TCP and RDMA combined, no layout. | **back to VERIFY** (per fable's ruling). Only green is one host with private members; the acceptance the row names is distinct hosts. |

## Considered and kept VERIFIED

| Row | Why it does not qualify |
|---|---|
| K171 | Title says "(seen over RDMA)", and the first sighting was the RDMA ior baseline. But line 27 gives the red-before "on fcstor003 over TCP, close() beside a nonstop rewriter: devel -1 EIO 10 of 10". The defect reproduces over TCP, so it is not RDMA-only. The RDMA cell stays owed (Owed line 13). |
| K113 | Defect is snapshot rejoin under sustained load (Invariant line 12), not a host or transport condition. Greens: "fails 3 of 3 before, passes 3 of 3 after" on fstor007 (line 11), plus the Dec 11 line. Distinct-host and RDMA cells stay owed. |
| K110 | Defect is fsync EIO after sequential SIGKILLs. `sigkill-8k` "passes 6 of 6 on TCP and RDMA" (line 27); `combined-2k` stalls, transport not stated. Not RDMA-only. RDMA rerun stays owed. |
| K005, K006, K012, K013, K014, K016, K022, K034, K035, K037, K039, K040, K041, K050, K252, K272, K273 | Each Invariant (line 12) is a property of the code, not of a transport or host set. Each reproducer is TCP or loopback: e.g. K252 "devel a80c3fc70 FAIL 7 of 8 cases ... (amd, TCP)" (line 11); K272 "devel red 6 of 18 cases" (line 11, mounted, one mount); K034 "20 of 20 PASS" (line 11, loopback payload). Their distinct-host, RDMA or orcd-mini lines (Owed, line 13) are acceptance cells, so each stays VERIFIED with that cell owed in the plan. |

## orcd-mini Owed rows: replacement multi-host cell (one line each)

- **K014** (Owed line 13, "Orcd-mini and multi-host torn-read gate"): replace with `k14-torn-read` on three members, one per host (hosts from the tracker), readers on a second mount, TCP and RDMA.
- **K037** (Owed line 13, "Distinct-host segment rebuild acceptance (multi-host, RDMA, orcd-mini)"): replace with `tests/test_k37_segment_rebuild.py` on three members on three distinct hosts, one fragment removed per run, TCP and RDMA.
- **K039** (Owed line 13, "Live multi-host stop, RDMA and orcd-mini checks"): replace with `tests/test_k35_fsync_degraded.py` cases 7 and 8 on four members on four distinct hosts at the 10 s away-mark default, one member stopped, TCP and RDMA.
- **K041** (Owed line 13, "Live multi-host, RDMA and orcd-mini gates"): replace with `tests/test_k41_packer_placement.py` on three members on distinct hosts, one member stopped 27 s before the write, TCP and RDMA.

## Not checked

- The Dec 11 line for each row does not say which hosts ran the candidate; the host layout of those greens is unknown.
- The K110 Nov 12 `combined-2k` stall: its transport is not in the row.
