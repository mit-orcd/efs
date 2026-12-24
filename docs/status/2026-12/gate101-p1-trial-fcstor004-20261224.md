# 1.0.1 gate part 1, "1, again": trial on fcstor004 (Dec 24)

**Purpose:** a whole trial of part 1 on a processor without AVX-512, with the export of
`EFS_TRANSPORT=tcp`. **Verdict: FAIL** (a trial, not the counting run: K484 may still
change `src`).

- **Commit** `4c681f3d47`; plain `make -j16 all efsd` on the host.
- **Host** `fcstor004` (shared), store `/data1/06/gp1-4c681f-025029`, loopback mounts, TCP, 8 jobs.
- **Command** `GATE_SLOT=06 bash scripts/evidence/gate101/p1.sh 4c681f3d47 fcstor004`.
- **Time** 02:50 to 03:15; the run itself 1398 s.
- **RESULT** `RESULT p1 4c681f3d4722 failed TRIAL, rows not checked (rc 1, 03:15)`
- **Summary** `TOTAL 1266 FAIL 5 NOTRUN 15 STATUS FAIL (1398s) OVERBUDGET 37 HOSTLIMIT 2`
- **Kept** `~/orcd/scratch/efs/gate101/4c681f3d4722/p1/025029` and the store above.

## Reds

| Test | First assertion line | Alone, after the trial |
|---|---|---|
| `test_k211_turn_content.py` | `AssertionError: ('past', 'bad file', "['f0: 159136 bytes of B for 163840, 0 unknown']")` | K388, the named known red |
| `test_read_errno.py` | `test.c:140:16: error: implicit declaration of function ‘read_errno’` | PASS from `cc5fe59b1d` |
| `test_k485_errno.py` | `test.c:50:5: error: ‘t_lost_since’ undeclared` | PASS from `cc5fe59b1d` |
| `test_k122_same_chunk.py` | `longest call 1.61s, bound 1.00s (tag+pwrite+fsync or close timing only): FAIL` (content and replicas PASS) | three runs, load 4: 0.81 s PASS, 1.49 s FAIL, 1.66 s FAIL |
| `test_k398_reformat.py` | `AssertionError: UNMOUNT FAILED: .../case-1136/efs-k398-ae_6y0ut/.m/cluster/a: fusermount3 -u failed and the path is still mounted; users: no user pid found by fuser -m` | not repeated |

`test_k122_same_chunk.py` is K213's fifth case and must pass three times on the
candidate's host: it did not here. The longest calls are `tag+pwrite+fsync`. No bound
is changed. [K473's comparison](k473-k122-latency-20261224.md) on `node9901` had 20 of 20
under the bound.

This red is older than K473 (merged the same day, 01:33): [K213](../k/K213.md)'s row has
7 of 20 alone on `fcstor006`, up to 2.03 s (Dec 22, `1daa59904`), and 4 of 5 on
`fcstor005` at 1.17 to 1.44 s (Dec 23). It depends on the host; part 1's own host is
`node9901`.

## The two that were red on `6d6aa00c1fc2`

- `test_k33_growth.py`: green (50.2 s). Its test commits `071a0716c6`, `0903a48109`
  and `cc9777a0ab` came after that run.
- `test_k236_cross_mount.py --concurrent-shared-writes`: green (10.6 s). No change was
  needed here: `fcstor004` allows the read of `/proc/PID/syscall`.

## To be covered (15)

```
python3 tests/test_efs_build.py
python3 tests/test_cluster_stop.py
python3 tests/test_rdma_memcheck.py
./tests/test_declaration_gate
./tests/test_rdma_xprt
./tests/test_rdma_segmented normal
./tests/test_rdma_segmented interrupt
./tests/test_rdma_segmented tcp-violation
./tests/test_rdma_segmented deadline
./tests/test_rdma_segmented burst
./tests/test_rdma_segmented burst-asym
./tests/test_rdma_segmented churn
python3 tests/test_fault_linked.py tests/faults/units/libefs.a
python3 tests/test_k252_mounted.py
python3 tests/test_k249_close_slot_put.py
```

## Over budget: 37 lines

The first look (`a35ad2576d`, same host, 02:23 to 02:48, not a gate trial) had 37 too,
when the host was shared and loaded. 36 are the same commands; only the first look has
`test_pub_unit_forward_abort.py`, only this run `test_k157_stop_lock.py`. This run
started with less load from others (another session's two-mount rounds may still have
run for its first minutes), so their load does not explain the lines. What does is not
shown. No budget is raised.

## Second trial: da5cbf70750a on node9901 (Dec 24, TRIAL, rows not checked)

`p1.sh`, screen `gate101-p1-034544`, TCP, libfuse 3.18.3 without io_uring. TOTAL 1267, FAIL 3, NOTRUN 24, OVERBUDGET 9,
HOSTLIMIT 2, build 21 s, 1170 s. Red: `test_k432_k425_mounted.py race 20` (round 1: neither mount alive),
`test_k211_turn_content.py`, `test_k33_autoid.py`. `test_k122_same_chunk.py` passed: its bound is 1.00 s per call
(`--max-call 1`; 5.3 s in its `4k-disjoint` line is the whole command's time, not a call's). Logs: `~/orcd/scratch/efs/gate101/da5cbf70750a/p1/034544/`.

No other session held node9901 during the trial (tracker hold records, 08:40 to 09:10 UTC).

| Red | Failing line | Kept log in `src/tmp/` | Reading |
|---|---|---|---|
| `test_k432_k425_mounted.py race 20` | round 1: `want one mounted and one refused: alive [], dead rc [0, 1]` | `fail-1032.log` | K535 (OPEN, its row names this case: 17 failures on the base); the outcome fits, the mechanism was not re-shown |
| `test_k211_turn_content.py` | `('past', 'bad file', "['f0: 145920 bytes of B for 147456, 0 unknown']")` | `fail-1132.log` | K388, the judge's known red |
| `test_k33_autoid.py` | node 6's join line not seen: `bind failed for 127.0.0.1:55159: Address already in use` | `fail-964.log` | not K475's cause: `run.sh` sets no `EFS_EVIDENCE_PORTS`. A route was found afterwards: two tests starting together could hold one port (38 of 600 eight-way starts). Who held this one is not shown; repair on `claude/k33-port-claim` |

`race 20` is in the list because K425's row is out of date: e35d9cf645 took `lazy` and `race 20` out of `test-long`, and
5f2ff9a432 (`make test-slow`, the same day) put both lines back into it.

Picking test ports below the kernel's outgoing range (`e4630cf7bd`, branch `claude/k33-test-ports`) is hardening only, not for 1.0.1 and not landed.

### The 24 NOTRUN

Reasons from a rerun of the 24 commands on node9901 in the trial's built tree, not from the trial's own output.

| Commands | Reason printed |
|---|---|
| `test_rdma_xprt`, `test_rdma_segmented` (7 modes), `test_declaration_gate` (RDMA part) | no usable IB device in that environment |
| `test_readindex_pair`, `test_host_outbox`, `test_kv_key_prefix`, `test_raft_ack_window`, `test_stage_evict_lru` | the ASan/LSan leg: host refuses LeakSanitizer's thread attach |
| `test_k236_cross_mount.py --concurrent-shared-writes`, its `--recovery ...` line (`idle_requests`) | `ptrace` refused (`ptrace_scope`) |
| `test_k252_mounted`, `test_k249_close_slot_put` (exit 77) | plain build: needs `EFS_FAULTS=1` |
| `test_cluster_stop` | `~/git/cluster` absent (`EFS_CLUSTER_SCRIPTS`) |
| `test_rdma_memcheck` | `valgrind/memcheck.h` not installed |
| `test_sanitizer_gate` | real fixtures: the compiler cannot build or run a sanitized program |
| `test_efs_build` | `SKIP: efs-build.sh needs a Git checkout (this tree has no .git)` |
| `test_fault_linked` | a passing command: it named the one harness it leaves out with the word `SKIP` |
| `test_gate101_scripts` | a passing command: the text its readers print holds the word `NOTRUN` |

The two passing commands no longer print those words, and part 1c takes the nine RDMA rows (branch
`claude/gate101-p1-cover`, `8c6a4f812d`; its self-check places every remaining row in 1b, 1c or the committed list).

### The 9 over budget

All exit 0. None was investigated, so the reason column is what is known: the host was not shared with another session.

| Command | Seconds | Budget |
|---|---|---|
| `test_e3_catchup.py 5` | 211.0 | 165 |
| `test_e3_catchup.py 4` | 172.4 | 140 |
| `test_e3_catchup.py 3` | 136.2 | 120 |
| `test_pump_logging.py` | 124.2 | 95 |
| `test_w159_apply_wait.py` | 96.7 | 70 |
| `test_k398_six_member.py` | 23.2 | 15 |
| `test_put_window_callers.py exits` | 0.7 | 0.68 |
| `test_slot_flush_node_move.py` | 0.4 | 0.33 |
| `test_slot_flush_node_move.py moved_third` | 0.4 | 0.31 |
