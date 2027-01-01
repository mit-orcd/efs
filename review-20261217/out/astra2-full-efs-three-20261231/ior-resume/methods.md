# Replaying the client worker measurements

Use [stage.py](stage.py) from the checkout containing this report. It previews settings by default. On fcstor003, `--stage` prepares a new run and builds the programs. Start each host separately after checking its reservation and paths. No prior scratch capture is required.

## Host checks

Reserve the four hosts via the tracker. Record shared reservations and other listed activity alongside rates. Use the `erbmi1` account, an empty `EFS_*` environment, enabled Python assertions and `~/orcd/scratch/efs` for all code, binaries and logs. Check active `mlx5_2` port 1 on all four hosts. RDMA uses Ethernet setup and native verbs. TCP runs over `ibs1f0`.

| Host | Role | Ethernet | IP over InfiniBand | Port | Slot 09 device |
|---|---|---|---|---:|---|
| fcstor007 | Seed and both leaders | 10.1.223.61 | 172.16.223.61 | 26351 | nvme3n1 |
| fcstor008 | Member | 10.1.223.62 | 172.16.223.62 | 26352 | nvme8n1 |
| fcstor005 | Member | 10.1.223.59 | 172.16.223.59 | 26353 | nvme3n1 |
| fcstor003 | Separate FUSE mount | 10.1.223.57 | 172.16.223.57 | | |

Check free listener ports and writable local XFS at `/data1/09` on each member. Require that exact mounted path, over 128 GiB free and an owned, writable `astra2-f3-20261231` parent there. The only stores are fresh `/data1/09/astra2-f3-20261231/RUN/LEG` directories. Each member has a 64 GiB quota, eight writers and direct I/O. Keep default 2+1 protection and 128 KiB chunks. On fcstor003 check 24 CPUs in the affinity mask, writable `/dev/fuse`, `fusermount3`, and an empty, owned, writable and unmounted `/tmp/efs/mounts/astra2-f3`. The client uses buffered FUSE.

Install libfuse under `~/efs/libfuse/3.18.3`, Open MPI under `/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430` and IOR 4.0.0 under `~/efs-tools/ior-4.0.0-ompi/bin`. The measured `ior` SHA-256 was `5b4858343216942033a053921b2a9c8ffb011433bac55771f3666cfdb442c9e7`.

## One round at a time

Set `E` to this evidence directory's absolute path in a Git checkout on shared scratch. Choose a fresh prefix and use the same `TAG` and `PREFIX` on every host. Run the following on fcstor003.

~~~sh
cd "$HOME/orcd/scratch/efs"
PREFIX=astra2-f3-new01
TAG=a01
RUN="$PREFIX-$TAG"
python3 -B "$E/stage.py" "$TAG" "$PREFIX" --stage
~~~

The baseline and default diagnostic source is `bd78922e2910d8ed92222a2a8098fef2683a5f7a`. For `a02` append the following arguments to the stage command to reproduce the final build and focused Linux checks.

~~~sh
--rev 6097c2fb7335864967429072276a3b07cdf39861 \
--test test_k401_prefetch --test test_get_pool_budget --test test_k559_read_retry \
--test test_put_pool_budget --test test_k171_ticket_wait \
--test test_k531_superseded_puts --test test_stage3_h_correlation
~~~

Repeat `--variant NAME` to specify a diagnostic order, including for `r05`. Use `--variant base --rev FULL_SHA` to profile committed code directly. Set `--mixed N` to reproduce the diagnostic mixed count. All variants run RDMA then TCP over IB, one fresh three-member cluster per transport and three easy repetitions on that cluster.

| Tag | Order | Mixed runs per transport and variant |
|---|---|---:|
| a01, a02 | Uninstrumented full suite | 1 |
| r01 | base, give, help | 1 |
| r03 | help, warm, fair, narrow, wide | 3 |
| r05 | base, clean, cue, cueread, relay, relread, roomy | 3 |
| p01 | prod, prod2, cueread, base | 3 |
| p02 | prod | 3 |

For p01 and p02 use the same prefix after completing a01, a02 and r05. This run reuses those four binaries from the earlier runs and verifies their manifests. The closing round p02 repeats the original production binary. The [paired driver](pair_driver.py) repeats easy writes and mixed operations. It skips diagnostic snapshots for the production binaries and reverses the baseline and candidate order for the profiled repeats. Compare the two production legs with each other, then compare the two instrumented legs with each other.

The r03 replay skips the discarded prefetch probe. The clean build in r05 measures the same client patch with corrected counters. The r02 and r04 launch attempts stopped at the build checks before any timed work. A held worker blocked the alternate-turn policy in the pool fixture. The larger batch trigger failed the eight-request admission fixture. For local test reproduction, apply the batch, turns or extra series to the baseline archive and run the failing command from the report. No lab hosts are required for these three tests.

For new builds the script archives the specified Git revision, checks the archive commit and SHA-256, and builds each variant in a separate unpacked tree. For diagnostics it applies `experiments/NAME.series` in order with `patch -p1 --batch --fuzz=0`. Base and production use no series. It builds `libefs.a`, runs the variant's focused checks before instrumentation and accepts extra `--test test_NAME` arguments. It applies `resume.py` only to diagnostic trees and enables `EFS_PUT_PHASE_DIAGNOSTICS=1` in those builds. Each build runs `efs-bench --meta-fill check` and records `binary.sha256` for verification on all four hosts. Rebuilt binaries can differ in build time and host. The lab verified a source archive plus the exact Git delta and retried NFS temporary test directory cleanup for up to six seconds. This replay uses a fresh archive at the target commit and standard test cleanup.

Use one persistent shell per host. From each member, in order 007, 008, 005, with `RUN` set as above, run

~~~sh
cd "$HOME/orcd/scratch/efs/$RUN/$(hostname -s | cut -d- -f1)" || exit 1
test ! -e run.out || exit 1
python3 -Bu ../server.py >run.out 2>run.err
echo $? >run.exit
~~~

On fcstor003 wait for `ready` in all three member `.steps` files. From its own persistent shell run

~~~sh
cd "$HOME/orcd/scratch/efs/$RUN/fcstor003" || exit 1
test ! -e run.out || exit 1
python3 -Bu ../driver.py >run.out 2>run.err
echo $? >run.exit
~~~

## Workload and clocks

All drivers pin groups 0 and 2 on fcstor007, settle for eight seconds, check leaders and terms at phase boundaries, and use the checked `ior_scaling.py` harness. Each repetition `i` uses `r$i/ior0` and `-G $((271828+i))`. IOR runs 16 local POSIX ranks with `-e -i 1 -k`. Easy uses `-F -t 2m -b 512m` for 8 GiB. Hard shares a file with `-t 47008 -b 47008 -s 4000` for 3,008,512,000 bytes. Wall throughput covers MPI launch through observed process exit. The IOR phase rate comes from its summary. Report medians across repetitions. The 2 GB/s target is 1,907.35 MiB/s.

The [production driver](full_driver.py) first runs `efs-bench` writes and reads with `--size 128M --io-size 4M` for one and eight workers. Each repetition runs easy write, remount, easy read, hard write, remount and hard read. The deadline is 1,800 seconds per phase. After each timed read, the driver scans every word against the rank and signature pattern outside timing.

The [diagnostic driver](../ior-storage/driver.py) runs easy write and remounted `-r -R` verification with a 240-second deadline per command. It checks sizes, signature header and sampled digests. The [mixed case](../ior-rpc-split/mixed.py) uses six writers, three readers, a copy and a synchronized overwrite/read pair. Timed reads can hit the client cache. Verify all twelve files on another mount. Each mixed invocation has a 240-second deadline.

Admission means are elapsed time per ticket. Queue covers enqueue to batch selection, dispatch ends at send, and RPC charges each participant the shared call plus any individual fallback. Return covers the shared answer through ticket resumption. For parked tickets, callback, lock, enqueue, ready and pickup split that interval at the initial shard lock attempt, acquisition, publication to a queue, and worker dequeue. The five totals add. Nearest-rank percentiles describe each mount separately. Summaries use medians of those percentiles. Jobs overlap.

## Checkpoint

After all four processes exit, on fcstor003 return to `~/orcd/scratch/efs` and run `python3 -B "$E/stage.py" "$TAG" "$PREFIX" --check`. This checks detachment, completion records, orderly shutdown and repetition counts. Review `RUN/fcstor003/events.jsonl` and per-leg logs for full protection, zero degraded acknowledgements, zero outstanding tickets, stable leaders and clean transport counters. RDMA must have zero post-setup TCP bytes and violations. For diagnostics check every profiled mount. For p01, restrict the following analysis to legs tagged base or cueread. Omit it for a01, a02 and p02.

~~~sh
ANALYZER="$E/probe/analyze.py"
test -f "$ANALYZER" || ANALYZER="$E/analyze.py"
python3 -B "$ANALYZER" "$RUN"/fcstor003/*/r*/write.mount.log "$RUN"/fcstor003/*/mixed-*/mixed-run.mount.log
~~~

Require no invalid or lost samples, an empty pool, and agreement with `ADMIT_SPLIT`, `T1_POOL` and successful phase counts. Keep raw results on scratch. Finish this checkpoint before staging another round. Leave stores in place and return all reservations at the end.

## Checking the tables offline

Run `python3 -B compare.py a01.csv a02.csv` in this directory to regenerate [comparison.csv](comparison.csv). Each row preserves both sets of individual measurements. Use `python3 -B probe/test_resume.py` to run the synthetic timing tests. The production [extractor](extract.py) and [repeat validator](paired.py) accept archived captures with the original controller layout. A capture has `options.json` and `run-holds.json` alongside an `evidence/` tree with event and mount logs, build records and member checks. The replay script stages the workloads directly on the hosts. It omits the original controller's tracker archive. Use the checkpoint above for these fresh runs.

For a device table, the parser only needs `evidence/fcstor003/events.jsonl` and `evidence/HOST/LEG/store-device.tsv` beneath each input directory. Run `python3 -B devices.py a01 r05 a02 p01 p02` on the saved directories in chronological order. The numerator for write time is the increment in block-device write milliseconds. The denominator is the increment in completed device writes, including any writes outside EFS. Device busy time and depth use the increments of busy and weighted I/O milliseconds respectively over the elapsed monotonic interval in milliseconds.
