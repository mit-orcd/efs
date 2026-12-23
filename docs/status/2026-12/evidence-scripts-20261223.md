# Evidence scripts merged on Dec 23, 2026, and what each is for

These scripts came with evidence branches whose pages did not name them. None is part of a test list.

| Script | Use | Row |
|---|---|---|
| `scripts/evidence/ez/ez_k113.py` | the snapshot-import cell with its members on three hosts | [K113](../k/K113.md) |
| `scripts/evidence/ez/ez_k113_check.py` | reads one run's member logs, per Raft group | [K113](../k/K113.md) |
| `scripts/evidence/ez/ez_smoke3.py` | starts and stops three members on three hosts | [K113](../k/K113.md) |
| `scripts/evidence/ez/test_ez_remote_state.py` | unit test of the remote state reads | [K113](../k/K113.md) |
| `scripts/evidence/k113/PRIVATE-paced-import.diff.txt` | patch of a private test build, never to land | [K113](../k/K113.md) |
| `scripts/evidence/k113/k113-paced-part-a-20261222.md` | notes of the runs on that build | [K113](../k/K113.md) |
| `scripts/evidence/k443/near_full.py` | statvfs() beside what fsync() can still store; result in `scripts/evidence/k443/RESULTS.md` | [K443](../k/K443.md) |
| `scripts/evidence/k753/series.sh` | one role of a distributed election run | [K341](../k/K341.md), [K367](../k/K367.md), [K369](../k/K369.md) |
| `scripts/evidence/k753/seven_mounts.py` | attaches the seven-mount load to three members | the same |
| `scripts/evidence/k753/summarize.py` | counts elections in the kept logs | the same |
