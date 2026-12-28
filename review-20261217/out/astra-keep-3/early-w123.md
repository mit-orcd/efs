# W123 isolated VM evidence, November 12–14

R18 passed a simulated cache-loss test. Physical power-loss acceptance stays open. R19 passed its final functional checks in the ARM64 guest. Both prior performance comparisons failed. This records historical measurements and makes no claim about the current devel build.

## Source and recovery

The external `efs-outside-tips-20261228.bundle` holds the following reports and their source history. Look up the listed commits in a restored copy of the bundle. The bundle lists branch tips, so some source commits are reached through their descendants.

| Evidence | Report commit | File in that tree |
| --- | --- | --- |
| R18 | `b308091c5b8b49ebc4e1ceda8de386aaf69e8fe4` | `docs/status/2026-11/w123-r18-vm-power-loss-20261112.md` |
| R19 | `cc43c3e2d4e2f605ff6b0baf56b9e175cee914be` | `docs/status/2026-11/w123-r19-daemon-integration-20261112.md` |

These reports include the setup, drivers, failure history and commands for the individual phases. Sixteen local R18/R19 source tar streams were compared to `git archive --format=tar` of the commit named in each tar header. All sixteen matched by SHA-256. The summaries below refer to the final source of each test.

## R18 simulated power loss

A dedicated QEMU 11.1.3 HVF guest on Apple Silicon ran Fedora 42 ARM, kernel 6.14, with four vCPUs and 4 GiB RAM. Each case used a new 64 GiB sparse XFS workload disk, separate OS and oracle disk, three loopback TCP servers with 16 GiB quota each and two FUSE mounts. Data I/O was direct and metadata I/O buffered. The test used the 4 KiB memtable setting.

Build source `347097a2312a04b643ef04bf9c5e24ae5d53e53d` with `EFS_FAULTS=1 W123_SOURCE=347097a23 bash tests/live/w123-build.sh`. The daemon SHA-256 was `fbe52261a14d4d6051bfbd9c7f898aedd38072b430d62c25d9f4eceae5bffb3d`. Use the R18 report revision's drivers in a new dedicated workspace with a disposable guest. The historical commands were

```sh
python3 work/efs-r18/tests/vm/r18-setup.py --image "$CACHED_GUEST_IMAGE"
python3 work/efs-r18/tests/vm/r18-nbd-check.py artifacts/cache-controls
python3 work/efs-r18/tests/vm/r18-campaign.py --case calibration --label calibration
python3 work/efs-r18/tests/vm/r18-batch.py --suffix fresh-run
```

Use a distinct disk serial for every new guest. Hold the next nonempty emulated device flush at each recovery boundary. Confirm pending sectors and no successful barrier response, discard the pending cache and cut only the disposable guest. Recover and check the data against the independent oracle. The table gives discarded 512-byte sectors in the passing cases.

| Workload | Before INSTALL | After INSTALL | After ACTIVATE |
| --- | ---: | ---: | ---: |
| Unfsynced append after the confirmed baseline | 24 | 40 | 8 |
| Cross-lane rename between COMMIT and RESOLVE | 48 | 8 | 24 |
| Fsynced overwrite, extend and rename | 24 | 16 | 24 |

All nine cases passed. Across 36 whole-guest cuts, nine discarded a total of 216 sectors or 110,592 bytes. The second guest only validated setup. The old branch's documentation check failed on missing historical evidence links. The controller, cache and guests were stopped after verification.

## R19 retention and readiness

The final tested runtime was `a7b4d88b1eddf627d0d7c3a620c33f21e0b5a804`. Use a dedicated four-vCPU, 6 GiB Fedora 42 ARM64 guest with its own 768 GiB XFS virtio disk, private TCP and FUSE fixture, GCC and RDMA libraries for linking. Reserve at least 80 GiB free. Export the exact source and set `W123_SOURCE` and `EFS_GIT_ID` to the runtime SHA, `W123_CHECKPOINT_SOURCE` to the fresh release path, `EFS_R19_STORES` and `TMPDIR` to owned XFS paths, and `W123_DISCARD_PASSED_FIXTURES=0`.

```sh
EFS_FAULTS=1 bash tests/live/w123-build.sh
python3 tests/live/w123-inventory-restart.py
python3 tests/live/w123-r19-churn.py
bash tests/live/w123-focused.sh
bash tests/live/w123-sanitizers.sh
```

Follow the report's targeted and full `tests/live/w123-long-campaign.py` sequence in order. The inventory fixture fsyncs the inventory, establishes a healthy checkpoint and stops the three test daemons abruptly. Start timing immediately before their replacements launch. Allow up to 300 seconds for fresh verification, generation agreement and session admission. After the timer stops, verify names, attributes, bytes and EOF through two fresh mounts. Repeat at 8 files plus 8 MiB and 4,096 files plus 4,096 MiB. Stop the isolated fixture, detach mounts and preserve failed runs.

| Final measurement | Result |
| --- | --- |
| Full inventory, readiness across two cycles | 116.482527 and 100.192034 seconds, 32 GiB verified |
| Independent full inventory | 86.628805 and 87.984657 seconds, 32 GiB verified |
| Reduced inventory | 1.429313 and 1.422308 seconds, 64 MiB verified |
| Churn over 16 rounds and two crashes | 16,384 acknowledged overwrites, 57,264 peer reads. Every round met the 60-second settling limit. |
| Peak retention | 1,571 bindings, 362,880 index bytes, 373,056 journal bytes, two boot rows |
| Functional qualification | 121 campaign cases, 44 modules and 22 engine controls passed |
| Broad audit | INCOMPLETE. 707 total, zero failures and 11 NOTRUN, including nine RDMA-device cases. |

The earlier 384 GiB guest comparisons on runtime `f497486b573b356af10146103c7f0106f227c5ad` measured stream throughput changes of −13.113% and −18.755%, fsync p95 changes of +49.650% and +14.794%, and visibility p95 changes of +401.663% and +55.275%. The limits were a 10% rate loss and 20% latency increase. Both comparisons failed. Do not combine them with the later functional run on a larger disk. The report also records two historical gaps in retained K41 and K54 material.

## Earlier AMD run, October 26

The earlier checkpoint is in `docs/status/w123-checkpoint-origin-pair-20261026.md` at the R19 report commit above. Build `7a8d6568ab1e4603943194813622aeab2270c9ae` ran on amd-395, Ryzen AI MAX+ 395, Ubuntu 26.04, kernel 7.0.0-38, GCC 15, XFS. Three private loopback daemons used 16 GiB per root with TCP, direct I/O, packing and recovery. Two FUSE clients ran with commands and expiry disabled.

| Check | Recorded result |
| --- | --- |
| Corrected manifest-loss preflight, driver `cf509919e` | Six cases passed in 260.9 seconds |
| Full matrix through case 88 | 87 passed. The inbound coordinator partition case returned EIO, followed by a blocked cleanup. |
| Outstanding | Sixteen cases and both performance comparisons remained unqualified at this checkpoint. |

The host kernel reported NVMe reset failure and XFS shutdown. Ordinary reads also returned EIO. This is a host failure and does not establish a product cause. The corrected-driver results were recorded separately from the original archive. For a fresh private repeat use `W123_SOURCE=7a8d6568a`, set `W123_RESULTS` to a fresh path, and use `bash tests/live/w123-origin-qualification.sh` at that release. The cited report details the separate controller, preflight and exact-source validation. Do not resume against a failed disk. Preserve the stopped failure fixture and its receipts. The Mac copy of the earlier archive still hashes to `6cc2b038540635d72ba060082cc52908e6718a93001726047fb83a3eca4db45c`. The host copy was not rechecked.
