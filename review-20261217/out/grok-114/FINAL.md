# Final tests

All runs on fcstor006, shared, under cluster. Base v1.0.3-alpha = cb0b11071875293ca12c922ddaca019176bfc16a; head grok/114 = 05625ca1ad02d6c4d02666326a14fc8a40a5912f.

## make -i test

| Tree | Exit | Failing lines | Matched test-recipe commands |
| --- | --- | ---: | ---: |
| base | 0 | none | 655 |
| head | 0 | none | 658 |

No test differs in result. The head runs three additional tests: ./tests/test_k355_delete_root, ./tests/test_k505_read_root and ./tests/test_k391_restart_upload. All passed. The counts are the recipe lines of the test target found echoed in each log.

Both runs printed the same 11 skip or NOTRUN lines:
- test_efs_build.py: exported tree has no .git.
- test_cluster_stop.py: /home/erbmi1/git/cluster is absent.
- test_rdma_memcheck.py: valgrind/memcheck.h is not installed.
- test_rdma_xprt and seven runs of test_rdma_segmented: make test ran over TCP without an RDMA device selected.

Both logs also contain the same FileNotFoundError traceback in the mount-failure case of tests/test_k05_mount_gate.py (a missing test fusermount3); make reported no error there.

The manual red tests of K504, K486 and K380 are outside make test and remain red by design.

## POSIX suites on the head

Three servers and two mounts on one host.

| Transport | Result |
| --- | --- |
| TCP | PASS, exit 0: identity, posix-core, posix-extras, posix-2client, posix-durability |
| RDMA (mlx5_2) | PASS, exit 0: identity, posix-core, posix-extras, posix-2client, posix-durability |

Over each transport, posix-extras passed 5 cases and skipped 1 case as out of scope. All servers stopped with outcome=orderly rc=0. No mount or process of the run remained.

## Commands

- fcstor006, screen g114-final, started 12-30 11:42 and ended 12:12 (UTC-5): `bash /data1/01/g114-final/run.sh`.
- Logs: `/data1/01/g114-final/run.log`, `base-test.log`, `head-test.log`, `q3t.log`, `q3r.log`.
