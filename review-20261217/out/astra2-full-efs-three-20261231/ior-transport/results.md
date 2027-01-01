# Three-member IOR easy writes after the RDMA integration

**Median end-to-end writes reached 0.990 GB/s on TCP over InfiniBand and 1.083 GB/s on native RDMA.** Neither reached 2 GB/s. Across three repetitions per case, both medians were within 1% of the client-only build. These results do not demonstrate an additional throughput gain from the RDMA integration.

**Every figure uses exclusive storage members fcstor007, fcstor008 and fcstor005.** Both leaders remained on fcstor007. The separate mount on fcstor003 was shared with tracker reservations for the K380 six-member TCP journal loss and replay exercise and an up-to-eight-job build and test of twelve EFS joins. There were 4–6 matching foreign process command lines at run boundaries. With a shared client, varying background work and only three repetitions, small differences are inconclusive. The original 128 KiB chunks, 64 KiB fragments and default buffer settings were unchanged. Each write used 16 file-per-rank writers, 512 MiB per rank, 2 MiB transfers and fsync.

## Measurements at `730dbaaa22`

The primary clock includes MPI launch through process exit. All rates are MiB/s except the decimal GB/s column. IOR uses its own phase timer. Prior is the same eight-ticket client before the transport integration. Delta compares those two end-to-end medians. The final three columns are milliseconds per ticket, computed within each run and then summarized by the median. The [original timing report](../ior-admission/results.md) includes the one-sender control and both overlap thresholds with the original server held fixed.

| Transport | Run 1 | Run 2 | Run 3 | Median | GB/s | IOR median | Prior | Delta | Queue | RPC | Total admission |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| TCP over IB | 943.91 | 954.75 | 882.48 | 943.91 | 0.990 | 972.54 | 948.98 | -0.5% | 1.388 | 4.395 | 6.100 |
| RDMA | 1059.79 | 1033.03 | 1001.33 | 1033.03 | 1.083 | 1067.41 | 1039.51 | -0.6% | 1.270 | 3.936 | 5.486 |

The client-only comparison showed a 39–40% reduction in queueing time against a fresh one-sender control. The integrated client still spends about 72% of admission inside the RPC. Median connection selection cost 2.3 µs over TCP and 7.4 µs over RDMA. The exchange itself took 4.359 ms and 3.899 ms respectively. Those times include network, remote work and reply handling. The measurements cannot isolate the server components or rule out their contribution.

The [write records](writes.csv), [admission split](admission.csv), [group counters](groups.csv) and [member totals](members.csv) include all repetitions. All six writes passed remounted reads with IOR verification, expected sizes and matching samples. Each write had 65,536 admissions and no additional admission exchanges. The independent phase snapshots had no flags, skipped or invalid rows. All members reported full protection and zero fragment errors. Leader and term checks agreed throughout each transport. The RDMA mounts logged segmented v2 on mlx5_2 and zero post-setup TCP transfers or violations. All 12 mounts detached, all six member processes exited cleanly, and all four reservations were returned. No stores were removed.

## Transport review

I reviewed `astra/meta-105` from the common ancestor `d64164fe8b` through `2173653487`. The measured client admission change is `243b2b5f84`, with the eight-ticket overlap threshold. The integrated build is `730dbaaa22`. Its RDMA endpoints all use segmented v2. Its EFS application protocol remains 33.

| Source | Decision on `astra/ior-write-path-20261231` |
|---|---|
| `c3ae64a1e5` | Left out the metadata RPC format change, its tests and Protocol 34. |
| `bd16342bfd` | Applied as `8178e6548d`. Piggyback receive credits on outbound data. |
| `874a019b59` | Applied as `6418574630`. Assemble received payloads at their destination and reuse storage for short replies. The final branch excludes Raft messages from short-buffer borrowing. |
| `8e3b9e84df` | Applied as `60bff845a6`. Use registered short-send storage and allocate large slots on demand. |
| `2173653487` | Adapted the general segmented send chain, completion accounting and three test budgets in `ec5d9b12c7`. Omitted the Raft sender, its helper and related tests. The chain hardware test uses segmented duplex data. |
| Grok reviews `abdec49546`, `99746ec869`, `c9e819f6bf` | Kept budget entries for the applicable tests. Fixed two RDMA API edge cases in `730dbaaa22`. The compact-inode findings concern a codec absent from this branch. Left Raft and the metadata engine unchanged. |

The segment receive path now releases the queued frame and returns EFS_ERR_NOMEM if ownership transfer fails. The regression forces this failure, checks that exactly one reply remains charged, then receives it successfully. Normal segment replies already have owned storage. This was a defensive API fix. The RDMA frame accessor now accepts an omitted payload output. The new test failed on the prior code and passed after the fixes.

The local test recipe check passed for 1,407 commands, including the three new transport cases. This verifies the recipe and budgets. The full test suite was not run. The message framing, handler alignment, progress, pending-wakeup and reply budget tests passed, along with the K594 send-copy and partial-chain checks under sanitizers.

On fcstor003 the Linux build passed the five Python checks below, the message and segment-reply checks, the RDMA hardware transport test, and all four selected segmented modes on mlx5_2. The chain test recorded 25 chained posts carrying 65 work requests. The credit-return tests both completed 400 rounds. Those fixtures exercise the transport separately. A single 64 KiB fragment fits in the usual physical frame, so the chain test cannot establish that chaining made IOR faster.

## Reproduction

Use the [admission experiment instructions](../ior-admission/results.md) with **both** server and client from the integrated revision. Build every endpoint together. Keep the 128 KiB defaults, storage lock fix, per-group leader placement, empty numbered NVMe slots for new stores and separate shared mount. The integrated trial order was TCP over IB then RDMA. The source archive was reconstructed from the same checked archive, storage patch and the application diff from `e828220373` to `730dbaaa22`. The earlier archive excluded the tools directory, so I supplied the changed rdma_pingpong.c from the measured revision before compilation. Before instrumentation I verified the changed source files by SHA-256. An independent reproduction can use `git archive` directly.

```sh
# From the checkout, with D a fresh private build directory
git archive 730dbaaa22 Makefile src include deps scripts tests tools/rdma_pingpong.c | tar -x -C "$D"
cp review-20261217/out/astra2-full-efs-three-20261231/ior-admission/probe.py "$D/"
cp review-20261217/out/astra2-full-efs-three-20261231/ior-session-lock/instrument.py "$D/"
cd "$D"
export EFS_GIT_BRANCH=astra/ior-write-path-20261231 EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
export EFS_GIT_ID=730dbaaa22c5 EFS_GIT_DESCRIBE=730dbaaa22c5 TMPDIR="$PWD"
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efs-fuse efsd efs-mgmt tests/test_rdma_segmented tests/test_rdma_xprt tests/test_segment_reply
for t in test_k171_ticket_wait test_rdma_reply_budget test_rdma_progress_ready test_rdma_handler_alignment test_k588_pend_wakeup
do
    python3 -B "tests/$t.py"
done
make test-rdma-message
tests/test_segment_reply
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
tests/test_rdma_xprt
for t in normal chain return-pair return-four
do
    tests/test_rdma_segmented "$t"
done
unset EFS_TRANSPORT EFS_RDMA_DEV
python3 -B instrument.py
python3 -B probe.py
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efs-fuse efsd
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
```

Use the integrated binaries for the launch, remount and read verification commands in the admission experiment. Ensure every hardware mode actually runs. The separate local checks used `python3 -B tests/test_make_test_recipe.py` and `python3 -B tests/test_k594_send_copy.py`. The Linux Python fixtures retried temporary directory removal for ENOTEMPTY on NFS, as in the admission run. This setting was removed before the hardware tests and IOR.

The server and client work directories are under `~/orcd/scratch/efs/astra2-f3-admit-int-20261231`, with the build under `~/orcd/scratch/efs/astra2-f3-admit-transport-build-20261231`. For store names use `io-admit-int` and tags `128-tcp-ib` and `128-rdma-pool`. The mount was `/tmp/efs/mounts/astra2-f3`.

The first integrated startup used the longer scratch name `astra2-f3-admit-transport-20261231`. Its resolved FUSE control socket path was 112 bytes against a 107-byte limit. Neither client mounted and no IOR process ran. I confirmed all six member exits and retried with the shorter directory above (106 bytes for the control socket), fresh stores and identical binaries. The tables contain only the successful run.

### SHA-256 identifiers

```text
c1184dff1769ab66384590b2216d6a2f8baccbf8b1f3aa7eaadfe781507e1a56  efsd
f811ae2fd994ed4d3346c771c2a4ecc71bdb1dc7a103a5294a084a778249a735  efs-fuse
7445c4bdf4a35d6ed4a5e96bc99166148d1cbf6964c5f2daa5a2b0d922fabe2a  efs-mgmt
dd67da908529a301d1816f1532c7724eb65f9f18f2d66acff41f51216f7b717c  read-phase
b20df0c0312adb685ea396b2a5ce7e61ab7d25db40a31d6782ab1231701cbda0  scripts/evidence/ior/ior_scaling.py
ecd2c4e938c5617eae1e7d5844a171988f8d38b098308a7e87fc2cbaabc6e373  client.patch
752d4b8e21ca7163e3a7cb205a770b7f562d3a98e5d1b7078960ac1c6cf569ed  instrument.py
0d5e40b960f9b8fa69691a9076a5403609bfd8bc08613782cde56a994c4f6aed  probe.py
0960f00ada5325c344584b2fccac829ae16cdba8075b2bbf50a94b81fcb76ce9  events.jsonl
```
