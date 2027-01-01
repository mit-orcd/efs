# Evidence and retained paths

**All measurements used the same three in-place stores.** No manual store cleanup was performed.

| Member | Endpoint | Local store |
| --- | --- | --- |
| fcstor004 (also client) | 10.1.223.58:24481 | `/data1/03/astra102-d173-three-t0gbig-20261230/n1` |
| fcstor009 | 10.1.223.63:24482 | `/data1/03/astra102-d173-three-t0gbig-20261230/n2` |
| fcstor011 (also builder) | 10.1.223.65:24483 | `/data1/03/astra102-d173-three-t0gbig-20261230/n3` |

Each identity was formed, format 18, metadata-only, on its original address, with matching cluster ID. The baseline was `cfsbaselinea/digest.txt`, SHA-256 `81bb335127aaec6c8088a67ad5467db567b90e958c3e3c18ee6eecaed12de64d`. New binaries all speak protocol 33. Reservations were tracker activity `cluster` and all remote commands used the shared ORCD lock.

## Builds

| Build | Source and binary directory name S | Server SHA-256 |
| --- | --- | --- |
| A | `7a1711b8fcea-m105-mA` | `89dd8b27ac34be51c75756749e4b3925b073e1092be0d9094db6c8e078a1f8f3` |
| B | `24b3035ee4b6-m105-mB` | `b2189d2ff3356ddbfc2f48672cebb2f7e6db3582f8ead904ec9bf821a049db54` |
| 16 | `24b3035ee4b6-m105-m16` | `240e2fdd04a5244e8283fa35a1329a7f34e2702132909d28ad27bf67d530158d` |
| 256 | `24b3035ee4b6-m105-m256` | `03e1af3c5d969279e35bb188c9c1ec4307477c40cbf79254291c5ae6e64aca49` |
| C | `67ecb2dddf01-m105-mC` | `be91c37c6549fdaef38762f866757dfa04adef05cf336b18390abc6e14e2d9bc` |
| D | `194c56cb770c-m105-mD` | `1ff3fc095306207fdc4955ddb17fab1cd96f99eb2aa064699318a248d21c7ca5` |
| E | `0db5c5e2fa99-m105-mE` | `3722828a14d2b61a70de83fcf06142a57051ca90ad4fdc2dae4c2e298c432b93` |

The driver for every measurement was `/tmp/efs/bin/7a1711b8fcea-m105-mA/six` on voter 1, SHA-256 `e8a047b442a6cca22cae0fa1c6de1bf32a8f473ac419526f685ea9b8f76fd4cb`. For 16 and 256, source was B with only its completion constant replaced before compiling. All measurements include identical observation hooks. Directory suffix V denotes the final part of S, for example `m16`.

| Evidence | Location |
| --- | --- |
| Source sent by commit with `send-src.sh`, archived from the matching tree | `~/efs/src/<S>/` |
| Binaries on each voter | `/tmp/efs/bin/<S>/` |
| Build and test logs on fcstor011 | `/tmp/efs/logs/<S>/astra105-<V>-20261231/` |
| Isolated fixture stores on fcstor011 | `/data1/03/astra105-<V>-units-20261231/` |
| Local host raw perf, process IDs and phase files | `/tmp/efs/runs/astra105-<run>-20261231/` |
| Member logs | `/tmp/efs/logs/<S>/astra105-<run>-20261231/n<i>.log` |
| Shared timing, role, application, checksum and stop records | `~/orcd/scratch/efs/astra102-d173-three-20261230/<run>/` |
| Local analysis and copies of run evidence, outside Git | `/Users/mike/git/efs-wt-astra-meta-105/artifacts/meta105/` |

Run IDs are `m105r01` through `m105r15`, with `m105r08b` and `m105r11c` as the timed runs for 8 and 11. The first attempts `m105r08` and `m105r11b` were **NOTRUN** for timing. On voters 1 and 2 respectively, perf exited 255 with empty stderr during startup, before any timed workload. All members stopped cleanly. No cause established. `m105r11` was the separate recovery check. Benchmark parents have prefixes `six-<run>-bg-` or `six-<run>-bs-`.

## Where to check each result

- K691 on fcstor011 used A. See `k691.log` and `k691.rc` in its build log directory. The retained work is `/data1/03/astra105-mA-units-20261231/work/d173-order-cvo91djo`, and the record is `/data1/03/astra105-mA-units-20261231/killed0-1-4kft98sn/.efs-durable-epoch`.
- `bg` means together, `bs` split. Read `.log`, `.tsv` and `-start.txt`, `-post.txt`, `-end.txt` per layout. Compare `digest.txt`, `origin.txt`, `rows.txt` and `exit-efs<i>.txt`. `n<i>.reap` contains apply intervals. `prof-n<i>.stack.gz` contains user CPU samples. Recheck the local tables with `python3 -B report.py` from the local evidence directory. `<run>.json` contains the actual commands and paths. These are records of completed runs. Their names already exist.
- Round 10 has `stop1.txt`, `stop2.txt`, `stop3.txt` and `inspect1.txt` through `inspect3.txt`. The initial read-only inspection hit the shell's 1,024 descriptor soft limit. Each inspector ran with its own soft limit of 8,192 under the existing hard limit. After grouping and sorting, `live.norm` and `stopped.norm` both have SHA-256 `60cec3d54cdeaa91c0e76b7367347dbee3aed93813bb49a01358d8ce5c7644fe`. Check `m105r11/recovered.txt`, `recovered.norm` and the three restart traces with `python3 -B recovered.py`. `python3 -B review10.py` checks the completed timings separately.
- Normal member startup [discards incomplete exports](../../../src/server/raft_host.c#L14099). The two group-2 files' pre-start sizes are recorded in [the report](portion-size.md).

## Final stop

Round 15 ended with 250,957,539 inode rows per voter, including directories. Starting from 250,640,739, the difference is exactly 15 × 21,120. The three local stores occupied 303,831,908,352 allocated bytes together (282.97 GiB by `du -sB1`). Final digest file SHA-256 was `9e6bf6cefa21e173763ea9748da42295c84a08882a08cc89c1e27692e8dab2b6`.

| Group | Commit = applied on all three | Replicated keys per voter |
| --- | ---: | ---: |
| 0 | 128,195,827 | 252,395,174 |
| 2 | 128,168,063 | 252,403,446 |

Voters 1, 2 and 3 exited orderly with status 0 and `metadata_persist=done` in 441, 339 and 465 ms respectively. All three ports cleared. All three tracker holds were released and the holder list rechecked.
