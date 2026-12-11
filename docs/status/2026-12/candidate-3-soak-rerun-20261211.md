# Candidate 3 soak rerun: `ftruncate()` `EBUSY` again (Dec 11)

**Verdict: FAIL.** The TCP soak SK, run a second time on `2e855776f` at the user's request, failed the same way: `ftruncate()` returned -1 `EBUSY` while the leader of metadata group 0 was being stopped cleanly. [K298](../k/K298.md) has since been fixed on devel; this run is on the candidate, without the fix, so it shows the failure repeats and says nothing about the fix. No row changes.

| | First run ([TCP page](candidate-3-tcp-20261210.md)) | Rerun |
| --- | --- | --- |
| Failed at | 2,470 s, 4th of 33 events | 13,867 s, 31st of 33 events (30 completed) |
| Member stopped cleanly (group 0 leader) | 1 | 2 |
| New leader after the step-down | member 2, 0.54 s later | member 3, 0.65 s later |
| `EBUSY` returned | within 0.9 s of the step-down | within 1.0 s of the step-down |
| `report-busy` line on the new leader | yes | none seen from 06:29:15 to 06:29:20 |

- **In POSIX terms:** a process on the second mount overwrote a file and called `ftruncate()`; it returned -1 `EBUSY`. A local file system returns 0. The soak stops there, so the file's size and bytes afterwards were not read.
- **Timeline (UTC):** stop requested 06:29:16.137, member 2 stepped down the same millisecond, member 3 leader at 06:29:16.787, the failed command ended at 06:29:17.102.
- The 4th event, where the first run failed, passed in the rerun.

## Environment and repeat

Same commit, build recipe, libfuse 3.18.3, seed 12345 and schedule as the [first run](candidate-3-tcp-20261210.md), on fcstor004: 7 members on one host (5 active at the start), 2 mounts, TCP over loopback, `O_DIRECT`, fault daemon, stores under `/data1/08/cand3tcp`. Group wall time 13,873 s, rc 1. Binaries built 2026-12-11T02:36Z on fcstor004. The repeat commands are in the TCP page; run group `SK` alone.

## Retained evidence

ORCD `~/orcd/scratch/efs/cand3-tcp-2e855776f/sk2-evidence/o`: result, timeline, member and mount logs. SHA-256: `result.json` `3e841ec0ecda613d26a0edc366252ff5570f868c501ed91b755d2553af2b1794`, `timeline.jsonl` `5a0682077734230ff8c25fea7f98a0ead7e48f2cfc66c6471038187794fc5e00`. The run's stores are deleted.

## Not checked

- Whether the refused barrier cancel that K298 names is what happened in this run; the logs were not examined for it.
- The fix on devel under this soak.
