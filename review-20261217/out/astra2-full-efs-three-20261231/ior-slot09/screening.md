# IOR candidate comparisons

One pass per row, MiB/s including MPI launch. Each configuration ran first on RDMA, then TCP over IB with a fresh cluster. K means exclusive members fcstor007, fcstor008 and fcstor005 on slot 09, both leaders on fcstor007, shared mount fcstor003 with the tracker listing K380, a six-member TCP reclaim journal loss and replay measurement. These passes select changes for repeated testing. They cannot establish significance.

| Trial | Build | Buffer limits, soft / hard MiB | Link | Easy write | Easy read | Hard write | Hard read | Peak mount MiB | Mount |
|---|---|---:|---|---:|---:|---:|---:|---:|---|
| q01 | prod2 | 1536 / 2048 | RDMA | 310.9 | 6,459.6 | 88.0 | 1,718.7 | 2,418 | K |
| q01 | prod2 | 1536 / 2048 | TCP/IB | 313.8 | 5,572.0 | 62.3 | 826.1 | 2,233 | K |
| q01 | blend | 1536 / 2048 | RDMA | 348.6 | 6,455.2 | 73.8 | 1,420.3 | 2,359 | K |
| q01 | blend | 1536 / 2048 | TCP/IB | 321.9 | 5,570.6 | 63.4 | 770.6 | 2,235 | K |
| q01 | blend | 128 / 256 | RDMA | 371.5 | 6,720.0 | 36.0 | 1,210.2 | 607 | K |
| q01 | blend | 128 / 256 | TCP/IB | 369.9 | 5,980.8 | 42.8 | 480.0 | 450 | K |
| q02 | checked | 128 / 256 | RDMA | 398.7 | 6,460.8 | 79.8 | 2,455.5 | 604 | K |
| q02 | checked | 128 / 256 | TCP/IB | 368.1 | 4,900.6 | 67.3 | 2,174.6 | 465 | K |
| q02 | checked | 768 / 1024 | RDMA | 340.6 | 6,455.1 | 85.6 | 2,817.8 | 1,406 | K |
| q02 | checked | 768 / 1024 | TCP/IB | 344.2 | 5,972.9 | 72.0 | 2,683.6 | 1,237 | K |
| q02 | checked | 3072 / 4096 | RDMA | 305.1 | 6,716.9 | 102.3 | 2,953.3 | 4,438 | K |
| q02 | checked | 3072 / 4096 | TCP/IB | 290.9 | 5,566.9 | 90.2 | 2,684.5 | 4,308 | K |
| q02 | prod2 | 3072 / 4096 | RDMA | 301.6 | 6,455.5 | 89.6 | 1,668.4 | 4,449 | K |
| q02 | prod2 | 3072 / 4096 | TCP/IB | 303.3 | 5,769.2 | 88.8 | 1,291.9 | 4,291 | K |
| q03 | simple | 128 / 256 | RDMA | 326.4 | 6,460.5 | 70.6 | 2,455.6 | 600 | K |
| q03 | simple | 128 / 256 | TCP/IB | 377.5 | 5,760.9 | 73.2 | 2,353.0 | 460 | K |
| q03 | lean | 128 / 256 | RDMA | 396.7 | 6,716.2 | 76.8 | 2,455.4 | 605 | K |
| q03 | lean | 128 / 256 | TCP/IB | 381.0 | 5,213.5 | 82.4 | 2,352.4 | 460 | K |
| q03 | lean | 256 / 512 | RDMA | 375.8 | 6,720.5 | 90.0 | 2,815.5 | 876 | K |
| q03 | lean | 256 / 512 | TCP/IB | 381.9 | 5,769.4 | 83.5 | 2,563.5 | 718 | K |
| q03 | lean | 64 / 128 | RDMA | 359.3 | 6,720.9 | 86.0 | 2,684.8 | 484 | K |
| q03 | lean | 64 / 128 | TCP/IB | 369.8 | 5,973.0 | 65.5 | 1,209.8 | 342 | K |

The two limits are EFS_DCACHE_BYTES and EFS_DCACHE_HARD_BYTES. The 128 / 256 setting leaves both unset. The other settings apply only to each test mount. The peak is the largest process VmHWM sampled on that leg before unmount, including buffers outside the cache. See [screening.csv](screening.csv) for the clocks, measurements and patch hashes.

* prod2 is the original 6097c2fb73 binary. All patched builds use 8e1d2e2f04 with identical product sources before the patch.
* blend distributes consecutive GET batches, pins cached slices and schedules fresh chunks once their local byte map is full. This was a nonconcurrent read screen. The production change sends unaligned cross-chunk reads through writer tracking.
* checked adds bounded pressure work on PUT workers, verified span reads, straddling cache copies, the single-chunk restriction for pinned span replies, and a choice of two queues for busy GET workers.
* simple removes the busy-queue choice from checked. lean removes the early fresh-chunk scheduling from checked. Both keep the pressure and read fixes.
* The selected 15c3066e45 build leaves out both optional scheduling changes. Only the default 128 KiB geometry can use parallel pressure preparation. The production comparison leaves all memory settings at defaults.

The deeper prefetch prototype increased unnecessary fetches in K401 and was discarded before deployment. The first combined fragment prototype retried a silent peer ahead of parity and allowed a multi-chunk span pin outside writer tracking. It was built for tests only. Both cases have regression tests in the selected revision.
