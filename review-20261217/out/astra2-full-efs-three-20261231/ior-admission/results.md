# IOR easy writes with client admission queue and RPC timing

**With 128 KiB chunks, the selected client reached 948.98 MiB/s on TCP over InfiniBand and 1,039.51 MiB/s on RDMA.** The client queue was a measurable bottleneck. Allowing two batches per group cut queue time 39% and 40% respectively. Neither clock reached 2 GB/s.

**Every measurement here uses the same three exclusive fcstor members and a shared client.** The members were fcstor007, fcstor008 and fcstor005. fcstor007 led groups 0 and 2. The separate FUSE mount on fcstor003 shared that host with tracker reservations for K380 six-member TCP reclaim journal loss and replay, and a build and unit tests of twelve EFS joins using up to eight jobs. The harness counted 5–14 matching foreign command lines at trial boundaries. These counts cannot measure interference. The cleanup, checks and readbacks were outside the timed writes. With three runs per combination, shared client load and sequential trials, the rate changes are descriptive.

## Write throughput

Rates are MiB/s except for decimal GB/s. The main rate is 8 GiB divided by elapsed time from MPI launch to observed exit including fsync. The last column uses IOR's internal timer. Gain compares each end-to-end median with its fresh one-sender control on the same transport. The 2 GB/s target is 1,907.35 MiB/s.

| Transport | Client | Run 1 | Run 2 | Run 3 | Median | GB/s | Gain | IOR median |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| TCP over IB | base | 896.99 | 907.21 | 912.03 | 907.21 | 0.951 | — | 932.82 |
| TCP over IB | pair | 938.33 | 943.68 | 897.13 | 938.33 | 0.984 | +3.4% | 967.61 |
| TCP over IB | wide | 989.50 | 948.98 | 901.58 | 948.98 | 0.995 | +4.6% | 983.09 |
| RDMA | base | 1001.48 | 989.29 | 960.48 | 989.29 | 1.037 | — | 1016.62 |
| RDMA | pair | 1026.72 | 1046.55 | 989.49 | 1026.72 | 1.077 | +3.8% | 1065.66 |
| RDMA | wide | 1039.51 | 1039.54 | 977.48 | 1039.51 | 1.090 | +5.1% | 1081.48 |

The base control was `e828220373`. Both candidates keep the original FIFO and 32-ticket maximum. A first sender can still gather the running members of a cohort for up to 1 ms. While one batch is in flight, a second may take the waiting tickets once there are 16 (**pair**) or 8 (**wide**). Each assigned ticket waits for its own reply. The admission verdict, retry rules, ordering of settlement, server, metadata database, Raft and wire format are unchanged. Base and wide ran TCP first. Pair ran RDMA first.

The selected client is `243b2b5f8441b80be97f03b3c9d5c31ab0be24c8`. I selected the eight-ticket threshold because both median throughput and total admission time improved on each transport. The rate advantage over 16 was only 1.1–1.3%, within the run-to-run variation. With smaller batches, median admission calls per 8 GiB rose from 4,295 to 6,847 on TCP and from 4,277 to 6,937 on RDMA. This increases load on the leader. Reproduce the 16-ticket alternative by changing the divisor in `ADMIT_OVERLAP_MIN` from 4 to 2 and setting the test fixture’s `OVERLAP_QUEUE` to 16.

## Admission per 128 KiB chunk

All times are ms. Read Queue, Dispatch, RPC, Return and Other as parts of Total. Conn and Exchange are components of RPC. Batch is tickets per multi-ticket call. The reservations above apply to every row.

| Transport | Client | Total | Queue | Dispatch | RPC | Return | Other | Conn | Exchange | Batch |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| TCP over IB | base | 6.653 | 2.199 | 0.010 | 4.137 | 0.308 | 0.007 | 0.002 | 4.095 | 15.5 |
| TCP over IB | pair | 6.246 | 1.649 | 0.009 | 4.270 | 0.306 | 0.010 | 0.003 | 4.232 | 14.1 |
| TCP over IB | wide | 5.868 | 1.340 | 0.010 | 4.149 | 0.361 | 0.010 | 0.002 | 4.112 | 9.7 |
| RDMA | base | 6.083 | 2.054 | 0.010 | 3.768 | 0.243 | 0.012 | 0.004 | 3.728 | 15.5 |
| RDMA | pair | 5.606 | 1.485 | 0.009 | 3.832 | 0.256 | 0.022 | 0.007 | 3.794 | 14.0 |
| RDMA | wide | 5.275 | 1.229 | 0.009 | 3.688 | 0.323 | 0.012 | 0.003 | 3.652 | 9.6 |

In the eight-ticket runs, about 70% of admission elapsed inside the RPC. Connection selection cost 2–3 microseconds per ticket. The request/reply exchange accounted for about 99% of RPC time. The lower queue time reduced total admission by 0.785 ms on TCP and 0.808 ms on RDMA. Some of that gain was offset by higher wake and fragment times. Median fragment time rose from 1.39 to 1.54 ms and from 1.26 to 1.37 ms respectively. These measurements locate the remaining wait at the exchange boundary. They cannot apportion it between the network, handler, metadata or consensus.

## Integrity and comparability

Each write used 16 ranks, one 512 MiB file per rank, 2 MiB transfers and fsync. Each mount recorded 65,536 successful PUT bodies and admissions, 32,768 tickets per group, with no paused PUTs, extra admission exchanges or missing phase rows. There were 1,179,648 tickets across the 18 writes. All on-disk file sizes, signature checks and remounted IOR read checks passed. The sample hashes matched before and after remount. Every member recorded 196,608 fragment stores with zero errors per client and transport. Status showed full protection, three members up, no degraded chunks or segments, and 12 GiB used per member at the end of each combination.

The leader and term checks agreed at every write and read boundary within each cluster. TCP used IP over InfiniBand. Native RDMA mounts reported zero post-setup TCP sends or receives and zero violations. All 36 mounts detached, all 18 member processes shut down cleanly and all four reservations were returned. The TCP control on fcstor005 and fcstor007 each reported one cumulative telemetry overflow. The independent client phase counters and member store counts reconciled exactly.

## Timing definitions

For each write, [split.py](split.py) reconciles the same mount's PUT phase totals with the per-group counters recorded by [probe.py](probe.py). Each ticket gets the entire elapsed time of the shared RPC it waited on. Time adds across concurrent workers. The sum can exceed wall time. These are means per ticket within each run, followed by the median of the three run means. The columns are rounded independently.

* **Queue** starts immediately before taking the admission mutex and ends when the sender starts picking its batch. It includes the cohort wait and waiting behind earlier sends.
* **Dispatch** spans selection, copying and marking tickets sent. **RPC** covers the synchronous admission call, including any single-ticket path. The two columns **Conn** and **Exchange** are inside RPC. They time connection selection and the request/reply exchange. The latter combines transport, remote handling and local receive work. The remainder of RPC includes encoding, session checks, reply handling and instrumentation.
* **Return** runs from the batch reply to the ticket worker leaving the queue lock, including notification and scheduling. For a lone ticket, dispatch and batch time are zero. Release of its slot is included in return and its single RPC is counted separately in RPC.
* **Other** is total admission minus those four intervals. It includes file generation, ledger work outside the batch, per-shard session registration (which can itself require an RPC), and probe overhead. **Batch** is the number of tickets per multi-ticket call. The CSV also includes sender elapsed time counted once per call, single-ticket counts, retries observable as extra exchanges and the unrounded nanosecond totals by group.

## Checks

The new test holds one batch, starts another, and answers the second first. It checks the first cohort can finish gathering, a third batch cannot start, unsent tickets can time out, and assigned tickets remain owned until the reply. The original one-sender code stalled on both the 16-ticket and 8-ticket cases. The revised code passed the ticket wait test normally and under ThreadSanitizer and ASan/UBSan on macOS. The focused mutation check rejected all 11 batching mutants. The ticket RPC test and all nine extra K531 supersession variants passed locally. The local K32 count fixture could not start without libefs.a. It passed on fcstor003 against the newly built library. The first Linux run hit a nonempty NFS temporary directory after the assertions. All seven tests below passed on rerun with a bounded retry of directory removal for ENOTEMPTY. The retry was confined to the test interpreter.

```sh
for t in test_k171_ticket_wait test_put_ticket_owner test_put_ticket_compact test_k32_entry_count test_k589_ticket_admit_eio test_stage3_tiny_ticket_rounds test_k531_superseded_puts
do
    python3 -B "tests/$t.py"
done
EFS_TEST_TSAN=1 python3 -B tests/test_k171_ticket_wait.py
EFS_TEST_SANITIZE=1 python3 -B tests/test_k171_ticket_wait.py
python3 -B tests/test_put_ticket_rpc.py
python3 -B scripts/evidence/k171/pool_mutants.py 'batch: '
python3 -B scripts/tests_for.py client/put_ticket_owner
```

## How to reproduce

Use the same [server build and workload](../ior-session-lock/results.md) as the storage lock test. Both sets used the **same efsd executable**, with the existing member counters, from `d730dd5f61`. Leave chunks at 128 KiB, 2+1 fragments at 64 KiB, default 8 writers, NVMe direct I/O, 64 GiB quota per member, buffered FUSE with a 256 MiB hard limit and 64 MiB drain. Use the same `efs-mgmt` and `read-phase`. The client had 24 CPUs available, libfuse 3.18.3, Open MPI 5.0.10rc2 and IOR 4.0.0. PMIx warned that no compression library was available at startup.

For each client revision above, use a fresh archive. Copy [probe.py](probe.py) into that disposable source directory. Keep [split.py](split.py) available for parsing the finished write logs. Use the build IDs in the table at the end of this report. Normal client builds have no added timing calls. Run the focused tests before adding the counters. The measured builds used a verified source archive and patches with the same client sources as the commits. Build the client separately to keep the server fixed.

```sh
# From the source checkout, with REV and D set to the revision and a new private directory
git archive "$REV" Makefile src include deps scripts tests | tar -x -C "$D"
cp review-20261217/out/astra2-full-efs-three-20261231/ior-admission/probe.py "$D/"
# In the private build tree on the Linux client
cd "$D"
export EFS_GIT_BRANCH=astra/ior-write-path-20261231 EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
export EFS_GIT_ID="$ID" EFS_GIT_DESCRIBE="$ID" TMPDIR="$PWD"
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efs-fuse
python3 -B probe.py
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efs-fuse
```

Use four reserved hosts. Check mlx5_2 port 1 active, the numbered NVMe volumes mounted and writable, ports available and the mount directory owned, empty and detached. Start a fresh cluster per client and transport. Members 007, 008 and 005 used ports 26351, 26352 and 26353, with address suffixes 61, 62 and 59 respectively. TCP used 172.16.223.x via ibs1f0. RDMA used 10.1.223.x for setup and mlx5_2 for data. Set SEED to the first endpoint and LOCAL to the joiner's endpoint. Put stores under `/data1/NN/astra2-f3-20261231/io-admit-ARM/TAG` on slots 04, 05 and 06 respectively, replacing ARM and TAG with fresh names on a rerun. Use a new store for each command set. Keep work files on ORCD scratch.

```sh
# Separate member processes. S is the verified server build directory.
export EFS_TRANSPORT="$TRANSPORT" EFS_RDMA_DEV=mlx5_2
"$S/efsd" --discovery-port 0 --quota 64G --init-cluster "$SEED" "$EFS_STORE_ROOT"
"$S/efsd" --discovery-port 0 --quota 64G "$SEED" "$EFS_STORE_ROOT"
# On each joining member
"$S/efsd" --discovery-port 0 --quota 64G --join "$SEED" --listen "$LOCAL" "$EFS_STORE_ROOT"
```

Check all three views with `efs-mgmt raft-status`. If needed, move leadership before testing with `efs-mgmt raft-step-down "$CURRENT" "$GROUP" 1`. Require two matching views with both leaders on the seed. Allow eight more seconds, then require unchanged leaders and terms before and after each write and read. Use TRANSPORT=tcp or rdma throughout. Repeat for REP in 1, 2, 3. Use the project IOR harness in `scripts/evidence/ior/ior_scaling.py` with a 240 second phase deadline. Run the foreground mounts separately on fcstor003 with the same transport variables. MAP is a fresh PUT map for each write.

```sh
M=/tmp/efs/mounts/astra2-f3
EFS_BUF_BUDGET_TRACE=1 EFS_PUT_PHASE_PATH="$MAP" "$D/efs-fuse" "$SEED" "$M" -f
# Once attached, from a separate shell
P="$M/r$REP/ior0/easy"
mkdir -p "$P"
SIG=$((271828+REP))
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -w -k -G "$SIG"
fusermount3 -u "$M"
# Wait for the mount to exit, retaining its output as write.mount.log
"$S/read-phase" 3 "$PID" 3<"$MAP" >phase.json
python3 -B split.py .
# New mount, then verification from a separate shell
EFS_BUF_BUDGET_TRACE=1 "$D/efs-fuse" "$SEED" "$M" -f
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -r -k -G "$SIG" -R
fusermount3 -u "$M"
```

Compare the 16 file sizes, the first eight signature words and SHA-256 over three 64 KiB samples per file before and after remount. Check full protection and no degraded chunks or segments. Stop only the owned members, check exit status and listener closure, then release the reservations after both arms.

## Files and build identity

The [write records](writes.csv) contain rates, per-trial PUT phases, verification digests and host interface deltas. The [admission records](admission.csv) contain the per-write timing split. The [per-group counters](groups.csv) reproduce the weighting, and the [member summary](members.csv) contains the independently counted store calls. The client was built from the same tree with the changes to the two client files and the regression test, followed by the identical disposable timing probe. Patch hashes cover the client and test changes relative to `e828220373`. The control patch is empty.

The run directories are `~/orcd/scratch/efs/astra2-f3-admit-ARM-20261231` with builds under `~/orcd/scratch/efs/astra2-f3-admit-ARM-build-20261231`. Replace ARM with base, pair or wide. The tags for stores and logs are `128-tcp-ib` and `128-rdma-pool`. SHA-256 values below identify the server, probe, measured clients, client event logs and source deltas.

```text
server   b0ac2f8366c6efc86e37dab28e18b1b1ba87a8601d9fcd13d31decd21ea99072
probe    0d5e40b960f9b8fa69691a9076a5403609bfd8bc08613782cde56a994c4f6aed
base e828220373-admit-base-0d5e40b960
  client   9f60c062c9ee29ed0910ce6cdbd29ffce302d914635ef4841f0ce7a949b0ad69
  events   dfe26b2b43cde82587a07876c72ca86b729ff4716f5772bfc83093121061c7c8
  patch    e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
pair e828220373-admit-pair-2fa26f2c8e
  client   128398dc84c8b9fe11f9780bc858df2c2acc436d44b83d3c68bfedb142c7c928
  events   14cc559f85ba4b14ac5015e531e2e59905ed4f8380741ef08f369d4dfa84794e
  patch    bccb35140aab3e146438dc31655d6ba06f1152fa19ed1b7bd71fc399613ff72c
wide e828220373-admit-wide-9e73f0da5d
  client   2416f5d0c58aacbc91a56aca796cd26b8e05dc2215c80999e74744322141f9ca
  events   0bccb2a424a4b41921e543d67758d3bbc5b5b8eb92abf13743a8f745d6e2d9ed
  patch    f595391ee3949af35ca855259fc331b272055ef43e95a6ff02e5d7afa26aca49
```
