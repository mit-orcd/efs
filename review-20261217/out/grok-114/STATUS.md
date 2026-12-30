| Row | State (repaired, shown by a test and stopped, dropped below 5 %, NOTRUN) | What a program saw before and after | Commits | Host, transport |
| --- | --- | --- | --- | --- |
| K355 | repaired; noise question for Mike | Removal opened the fragment on 1 / 4 / 14 directories; now 1 open when cached. fcstor011 alone, one XFS filesystem, A B B A: 14 directories deferred cached 179.4 → 112.5 µs (-37.3 %), cold 177.0 → 116.4 µs (-34.3 %). Kept; two 1-directory slowdowns (+5.3 % and +13.4 %, different measurements) judged noise. Unit, daemon, mounted TCP, TSan and ASan tests pass. | test d5f0a7707f, change 2e7e2c1012 | fcstor011 local storage unit; fcstor006 TCP, shared |
| K505 | repaired; noise question for Mike | Cold read of a displaced fragment with 14 store directories: 129.40 → 106.90 µs (-17.4 %), 6.99 → 0 failed opens. 1-directory home cold read: 99.70 → 103.96 µs (+4.3 %), judged noise. 20 unit and related commands, daemon tests, mounted TCP test, TSan 4/4 and ASan 3/3 pass. | test c215eba58f, change 664a9c86e6 | fcstor011 local storage unit; fcstor003, fcstor006 shared |
| K356 | shown by a test and stopped | Repair sped up active removal with 4 and 14 directories, but total removal time for 64 files rose 0.547 → 0.623 s (+13.9 %) with 1 directory and 0.603 → 0.802 s (+33.0 %) with 4. Reverted. | test dc213436b2, change 6b2245c54a, reverts 1b1dc188bf and 7d33ff36b0 | fcstor011 three servers; fcstor006 TCP, shared; fcstor003 shared |
| K391 | repaired; noise question for Mike | fcstor011 alone, store directories: restarted new upload with 14 directories 141.19 → 105.75 µs (-25.1 %), with 4 117.58 → 103.25 µs (-12.2 %). Fresh upload with 1 directory 102.31 → 106.36 µs (+4.0 %), judged noise. All unit, daemon, mounted TCP, TSan and ASan tests pass after updating K340's old walk-count assertion. | tests 8de2657692, 124317ff4b, dc56bb9564; change 3f59979de1; test 53dc92bc7f | fcstor011 local storage unit; fcstor003; fcstor006 TCP, shared |
| K504 | shown by a test and stopped | With the first of four simulated drives in EIO, upload admission returns EFS_ERR_IO; with the second drive in EIO it returns 0. Fences are read only from drive 0 in src/server/put_fence.c, outside this package. | test 991a2eacd0 | fcstor003 local unit |
| K435 | repaired | Across a restart, member 3 kept 3 of 3 certificates before; after, it collected both finished sessions and kept the certificate without FINISH. Old upload remains STALE; later certificate kept. 18 normal tests, TSan 8/8 and ASan 7/7 pass. | tests 893de4a621, 99ab0713b9; change cf9b28c47d | fcstor006 TCP, shared |
| K486 | shown by a test and stopped | Member 3 lost one fragment of each of two files. A request for the first returned NOT_FOUND; both files still read back from other members. The other missing copy was not restored. A runtime audit needs a reliable loss trigger and a bounded scan; see K486.md. | test 3884aef857 | fcstor006 TCP, shared |
| K380 | shown by a test and stopped | After losing its journal, member 5, which hosts neither metadata group, kept 130 fragments of two unlinked files; member 6 with its journal kept 0. Live file read back. No v1.0.4-alpha tag; no repair. | test 05625ca1ad | fcstor006 TCP, shared |

## Clean-up

| Host | Path | From report | Removed | If kept: why |
| --- | --- | --- | --- | --- |
| node9900 | /data1/efs/src/b1e8ac72db00-grok106 | grok-106/STATUS.md, grok-106/K359.md, grok-106/K608.md, grok-106/K654.md | yes | - |
| node9900 | /data1/efs/src/76edfe4ac390-grok106 | grok-106/STATUS.md, grok-106/K608.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k608-count | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k608-count | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/b1e8ac72db00-grok106/grok106-k608-count | grok-106/STATUS.md, grok-106/K608.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k608-base | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k608-base | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/b1e8ac72db00-grok106/grok106-k608-base | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k608-mt-base | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k608-mt-base | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/b1e8ac72db00-grok106/grok106-k608-mt-base | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k608-tests | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k608-tests | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/76edfe4ac390-grok106/grok106-k608-tests | grok-106/STATUS.md, grok-106/K608.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k608-gate | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k608-gate | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/76edfe4ac390-grok106/grok106-k608-gate | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k608-mt-branch | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k608-mt-branch | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/76edfe4ac390-grok106/grok106-k608-mt-branch | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k608-rate | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k608-rate | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/76edfe4ac390-grok106/grok106-k608-rate | grok-106/STATUS.md, grok-106/K608.md | yes | - |
| fstor007 | /data1/efs/src/76edfe4ac390-grok106 | grok-106/STATUS.md, grok-106/K608.md | yes | - |
| fstor007 | /data1/efs/runs/grok106-k608-asan | grok-106/STATUS.md | yes | - |
| fstor007 | /data1/efs/logs/76edfe4ac390-grok106/grok106-k608-asan | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k359-count | grok-106/STATUS.md, grok-106/K359.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k359-count | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/b1e8ac72db00-grok106/grok106-k359-count | grok-106/STATUS.md, grok-106/K359.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k654-count | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-k654-count | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/b1e8ac72db00-grok106/grok106-k654-count | grok-106/STATUS.md, grok-106/K654.md | yes | - |
| node9900 | /data1/efs/src/8a1a1e968504-grok106 | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/runs/grok106-k637-unit | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/8a1a1e968504-grok106/grok106-k637-unit | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/src/42b594f2c662-grok106 | grok-106/STATUS.md, grok-106/K637.md | yes | - |
| node9900 | /data1/efs/runs/grok106-gate | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/mounts/grok106-gate | grok-106/STATUS.md | yes | - |
| node9900 | /data1/efs/logs/42b594f2c662-grok106/grok106-gate | grok-106/STATUS.md | yes | - |

Inventory written before removal: cleanup-hosts.tsv. Directories of 1.0.4, 1.0.8, 1.0.10 and this package remain.

## Left on hosts

fcstor011: /data1/01/g114-k355base/
fcstor011: /data1/01/g114-k355red/
fcstor011: /data1/01/g114-k355fix/
fcstor006: /data1/01/g114-k355mount/, /tmp/efs/mounts/g114-k355mount/
fcstor003: /data1/01/g114-k355san/
fcstor011: /data1/01/g114-k505base/; /data1/01/g114-k355fix/src/tests/g114_k505bench and tests/g114_k505bench.c (added by that run)
fcstor011: /data1/01/g114-k505red/

fcstor011: /data1/01/g114-k505fix/
fcstor006: /data1/01/g114-k505mount/, /tmp/efs/mounts/g114-k505mount/
fcstor003: /data1/01/g114-k505san/
fcstor011: /data1/01/g114-k356base/
fcstor006: /data1/01/g114-k356mount/, /tmp/efs/mounts/g114-k356mount/

fcstor003: /data1/01/g114-k356red/

fcstor011: /data1/01/g114-k356fix/
fcstor006: /data1/01/g114-k356mfix/, /tmp/efs/mounts/g114-k356mfix/
fcstor003: /data1/01/g114-k356san/

fcstor011: /data1/01/g114-k391base/, /data1/01/g114-k391base2/

fcstor003: /data1/01/g114-k391red/

fcstor003: /data1/01/g114-k391red2/

fcstor003: /data1/01/g114-k391red3/

fcstor003: /data1/01/g114-k391fix/
fcstor006: /data1/01/g114-k391mount/, /tmp/efs/mounts/g114-k391mount/

fcstor011: /data1/01/g114-k391perf/

fcstor003: /data1/01/g114-k391k340/

fcstor003: /data1/01/g114-k504red/

fcstor006: /data1/01/g114-k435red/, /tmp/efs/mounts/g114-k435red/

fcstor006: /data1/01/g114-k435red2/, /tmp/efs/mounts/g114-k435red2/

fcstor006: /data1/01/g114-k435fix/, /tmp/efs/mounts/g114-k435fix/

fcstor006: /data1/01/g114-k486red/, /tmp/efs/mounts/g114-k486red/

fcstor006: /data1/01/g114-k380red/, /tmp/efs/mounts/g114-k380red/

fcstor006: /data1/01/g114-final/, /tmp/efs/mounts/g114-final/

fstor007: /data1/efs/runs/g114-cleanup/
node9900: /data1/efs/runs/g114-cleanup/

## Runs and holds

No runs going; no hosts held.


## Final tests

fcstor006, shared: `make -i test` on the base and on 05625ca1ad both exited 0 with no failing lines. The head adds three passing tests (K355, K505, K391); both have the same 11 skip or NOTRUN lines. POSIX suites on the head passed over TCP and RDMA, each with the one posix-extras skip. Details and commands: FINAL.md.

## Not done

No repairs for K504 (put_fence.c), K486 (design-sized runtime audit), or K380 (needs raft_host.c; no v1.0.4-alpha tag). K356's change was reverted under the keep rule. Nothing was merged or pushed. Parent log directories under /data1/efs/logs named <commit>-grok106 on node9900 and fstor007 were not separately listed as 1.0.6 run directories; they were left in place, as was /tmp/ops-red.c mentioned in grok-106/K608.md, which has no run name.

Operational notes: mounted tests need `make -j8 all tests/faults/efsd tests/nodirect_fs tests/faults/mapttl-client tests/faults/fullwait-client`; set EFS_STORE_ROOT, EFS_MOUNT_ROOT, TMPDIR, EFS_EVIDENCE_PORTS=25600-25699 and EFS_TRANSPORT=tcp. K355, K505 benchmark sources are kept beside their reports.

## Waiting for Mike

- **K355:** `2e7e2c1012` is kept. I judge its two recorded slowdowns above 3 %, both with one store directory, to be measurement noise. Deferred cached removal: 108.94 → 114.66 µs (+5.3 %) in the first comparison, then 114.67 → 114.31 µs (-0.3 %) in A B B A. Durable removal: 350.66 → 345.75 µs (-1.4 %) in the first comparison, then 356.00 → 403.77 µs (+13.4 %) in A B B A, where the changed runs took 363.49 and 444.06 µs. With one directory the removal still does the same scan. Mike to decide whether to keep `2e7e2c1012` or revert it under the strict 3 % rule.
- **K505:** `664a9c86e6` is kept. Cold read with 14 directories improved 129.40 → 106.90 µs (-17.4 %). The 1-directory home read with a cold cache went from 99.70 → 103.96 µs (+4.3 %). I judge this to be measurement noise because the one-directory read path is unchanged; the other two 1-directory cases were faster. Mike to decide whether to keep `664a9c86e6` or revert it under the strict 3 % rule.

- **K391:** `3f59979de1` is kept. Restarted new uploads with 14 directories improved 141.19 → 105.75 µs (-25.1 %). The fresh upload with one directory went from 102.31 → 106.36 µs (+4.0 %). I judge this to be measurement noise because the one-directory path bypasses the index, and the other two one-directory cases were faster. Mike to decide whether to keep `3f59979de1` or revert it under the strict 3 % rule.

Worktree: /Users/mike/git/efs-wt-grok-114, branch grok/114, base v1.0.3-alpha = cb0b11071875293ca12c922ddaca019176bfc16a. Tracker session grok-114, agent grok.

## Final summary

Every row of 1.0.14 has a result. grok/114 ends at 05625ca1ad. K355, K505, K391 and K435 are repaired and kept; K356 was reverted; K504, K486 and K380 have red tests and reports on what their repairs need. The final make -i test comparison on fcstor006 found no failures on the base or the head, and the POSIX suites passed over TCP and RDMA. All 39 listed 1.0.6 directories were removed.

Next step: none; the package is complete, apart from Mike's keep-or-revert decisions under "Waiting for Mike".

## One store directory, balanced

fcstor011 (physical), held alone by grok-114 under `performance`, Dec 30, 2026, 13:59 (UTC-5). Local storage unit; the store directory is on the XFS filesystem `/dev/nvme0n1` under `/data1/01`, not a separate drive. Each comparison ran once, in order A B B A, with only the named case and four times the previous operations. All runs exited 0.

### K355: 1 store directory, durable, cached

A = `cb0b110718`, B = `2e7e2c1012`; 140 deletions (previously 35) per run.

| Run 1, A (µs) | Run 2, B (µs) | Run 3, B (µs) | Run 4, A (µs) | Mean A (µs) | Mean B (µs) | B against A | Difference between A runs (µs) | Verdict |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 382.67 | 344.65 | 344.81 | 350.25 | 366.46 | 344.73 | -5.93 % | 32.42 (8.85 % of mean A) | kept |

### K505: 1 store directory, home, cold cache

A = `2e7e2c1012`, B = `664a9c86e6`; 1120 reads (previously 280) per run.

| Run 1, A (µs) | Run 2, B (µs) | Run 3, B (µs) | Run 4, A (µs) | Mean A (µs) | Mean B (µs) | B against A | Difference between A runs (µs) | Verdict |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 104.84 | 106.59 | 106.08 | 106.23 | 105.535 | 106.335 | +0.76 % | 1.39 (1.32 % of mean A) | kept |

### K391: 1 store directory, fresh new

A = `7d33ff36b0`, B = `3f59979de1`; 560 uploads (previously 140) per run.

| Run 1, A (µs) | Run 2, B (µs) | Run 3, B (µs) | Run 4, A (µs) | Mean A (µs) | Mean B (µs) | B against A | Difference between A runs (µs) | Verdict |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 101.61 | 101.40 | 103.42 | 103.14 | 102.375 | 102.410 | +0.03 % | 1.53 (1.49 % of mean A) | kept |

No change was taken back, so `make -i test` was not run again. grok/114 remains at 05625ca1ad.

Left on fcstor011: `/data1/01/g114-close/`; script `run.sh`, log `run.log`. No runs going; no hosts held.
