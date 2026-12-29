# K391 · Checks for each new piece

**After restart, member 1 checked each new piece once per store on the four- and eight-store configurations.** That cost 74.5 µs and 132.2 µs per piece respectively in the traced runs. With one store there were no checks. The first-start controls had zero checks at all three sizes.

The four-store checks overlapped about 4.8% of traced upload time and the eight-store checks about 9.5%. Untraced median throughput after restart was 191.13, 211.75 and 194.29 MiB/s at one, four and eight stores. The throughput does not fall monotonically with the number of checks.

EFS `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012, one `efs-fuse` mount at a time on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. Each store count used its own new set of three members for each start condition. Slots in order were `01`, `04`, `05`, `06`, `07`, `08`, `09`, `10` on fcstor012, taking the first 1, 4 or 8 slots. All eight were available. Each member had an 8 GiB quota.

## Upload rates on shared hosts

| Member state | Stores | Untraced MiB/s in run order | Median MiB/s | New pieces on member 1 in pass order, trace last |
| --- | ---: | ---: | ---: | ---: |
| Restart | 1 | 187.77, 209.27, 191.13 | 191.13 | 2048, 2048, 2048, 2048 |
| Restart | 4 | 212.81, 210.53, 211.75 | 211.75 | 2048, 2048, 2048, 2048 |
| Restart | 8 | 192.86, 198.25, 194.29 | 194.29 | 2048, 2048, 2048, 2048 |
| First start | 1 | 219.62 | 219.62 | 2048, 2048 |
| First start | 4 | 213.28 | 213.28 | 2048, 2048 |
| First start | 8 | 196.01 | 196.01 | 2048, 2048 |

In each restarted test I brought the three members up healthy, stopped them normally, then started the same members against their stores. Each control used a separate new cluster with no intervening stop. Three untraced passes followed by one count pass per restarted configuration, one untraced and one count pass per first-start control. That is 12 untraced and six traced uploads in total. Every pass used a new mount and a new file. A single writer opened it exclusively, issued 4,096 checked 64 KiB writes, called fsync and closed it. Rate is 256 MiB divided by client time from open through close. The file size was confirmed after timing.

## Member 1 · one traced pass per configuration

| Member state | Stores | Member 1 PID | New pieces | Piece checks | Calls/piece | Σ access s | s/piece | Checked on every store | Other access |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Restart | 1 | 3368391 | 2048 | 0 | 0.00000 | 0.000000 | 0.000000000 | 0 | 0 |
| Restart | 4 | 3370319 | 2048 | 8,192 | 4.00000 | 0.152595 | 0.000074509 | 2048 | 0 |
| Restart | 8 | 3372253 | 2048 | 16,384 | 8.00000 | 0.270804 | 0.000132229 | 2048 | 0 |
| First start | 1 | 3373755 | 2048 | 0 | 0.00000 | 0.000000 | 0.000000000 | 0 | 0 |
| First start | 4 | 3374943 | 2048 | 0 | 0.00000 | 0.000000 | 0.000000000 | 0 | 0 |
| First start | 8 | 3376142 | 2048 | 0 | 0.00000 | 0.000000 | 0.000000000 | 0 | 0 |

The denominator is the number of new fragment files on **member 1**. I compared the relative filenames in each member-1 store under `data/exports` before and after each upload. I used the same relative paths to match checks. Counts and summed seconds in the two per-piece columns cover piece paths only. The sum includes calls on different threads that overlapped.

| Member state | Stores | Distinct checked | ENOENT | Checked without a new piece | New pieces never checked | Peak in access |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Restart | 1 | 0 | 0 | 0 | 2048 | 0 |
| Restart | 4 | 2048 | 8192 | 0 | 0 | 1 |
| Restart | 8 | 2048 | 16384 | 0 | 0 | 1 |
| First start | 1 | 0 | 0 | 0 | 2048 | 0 |
| First start | 4 | 0 | 0 | 0 | 2048 | 0 |
| First start | 8 | 0 | 0 | 0 | 2048 | 0 |

Each 256 MiB upload produced 2,048 new member-1 pieces, with no lost pieces. In the restarted four- and eight-store traces every new piece had exactly one access per store. All 24,576 calls returned ENOENT. No check referred to an unrelated piece. For the four zero-count traces, the attachment logs and before/after inventories confirm a live trace and a completed upload.

The one-store case has a separate explanation. In the normal writer-pool path, `submit_and_wait_inner` calls `server_find_fragment_root` only when `g_pool.npaths > 1` (`src/server/writer.c:413–438`).

The first-start test is relevant because `src/server/storage_roots.c:340–353` sets `fresh_roots` when all stores were new to that process. `src/server/store_nvme.c:5–13,64–66` also needs proof of a first write for this stream. `server_find_fragment_root` in `src/server/store.c:475–515` can skip the search with that proof or a skip hint. Otherwise it tries a valid hint first, then the other stores, stopping at a hit.

## How much wall time did access overlap?

| Member state | Stores | Member W, s | Upload T, s | Union U, s | U/W | Upload overlap bound |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Restart | 1 | 3.550439 | 3.549987 | 0.000000 | 0.0000% | 0.0000–0.0000% |
| Restart | 4 | 3.186108 | 3.185719 | 0.152595 | 4.7894% | 4.7777–4.7900% |
| Restart | 8 | 2.845345 | 2.844873 | 0.270804 | 9.5174% | 9.5024–9.5190% |
| First start | 1 | 3.654826 | 3.654446 | 0.000000 | 0.0000% | 0.0000–0.0000% |
| First start | 4 | 2.917663 | 2.917284 | 0.000000 | 0.0000% | 0.0000–0.0000% |
| First start | 8 | 3.606837 | 3.606427 | 0.000000 | 0.0000% | 0.0000–0.0000% |

W is the server interval from the go-ahead to start the upload through receipt of its completion. T is elapsed client time inside that interval in the **count** pass. U is the union of all recorded `access` intervals clipped to W, counting overlapped time once. U/W is the fraction of the observation window in which at least one thread was in `access`. Assuming equal clock rates over this short interval, at most W − T of U can lie outside the upload. The bounds are `max(0, U − (W − T)) / T` to `min(U, T) / T`. This needs no clock offset alignment. Timestamps come from strace at microsecond resolution. The bounds describe the traced execution only. Some waiting may run in parallel with useful work.

An access-only trace cannot measure CPU share, the share of time across all system calls, or the throughput gain from eliminating the checks. The untraced rate comparison has shared-host variation and only one control pass per count.

## Reproduce

```sh
strace -f -ttt -T -s 512 -e trace=access -o checks.strace -p "$member1_pid"
```

Each server run retains the trace, attachment log, `checks.by-file.json`, `checks.summary.json`, `member.jsonl` and `<pass>-{before,after,new}.json` inventories. Client timings and validated sizes are in `results.jsonl`.

Use the [run instructions and path list](paths.md) for checkout, new dated run names, binary hashes and release. The commands below identify the original cases. Wait for both exit markers, detached mounts and free ports before starting the next one.

```sh
python3 -B nextc/launch.py one start
python3 -B nextc/launch.py one status
python3 -B nextc/launch.py four start
python3 -B nextc/launch.py four status
python3 -B nextc/launch.py eight start
python3 -B nextc/launch.py eight status
python3 -B nextc/launch.py onenew start
python3 -B nextc/launch.py onenew status
python3 -B nextc/launch.py fournew start
python3 -B nextc/launch.py fournew status
python3 -B nextc/launch.py eightnew start
python3 -B nextc/launch.py eightnew status
```

Server evidence under `fcstor012:/data1/01/astra-one-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-one-20261229c/`.

Server evidence under `fcstor012:/data1/01/astra-four-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-four-20261229c/`.

Server evidence under `fcstor012:/data1/01/astra-eight-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-eight-20261229c/`.

Server evidence under `fcstor012:/data1/01/astra-onenew-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-onenew-20261229c/`.

Server evidence under `fcstor012:/data1/01/astra-fournew-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-fournew-20261229c/`.

Server evidence under `fcstor012:/data1/01/astra-eightnew-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-eightnew-20261229c/`.
