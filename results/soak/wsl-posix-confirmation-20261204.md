# Full POSIX confirmation on Windows WSL2, December 4, 2026

**FAIL.** The full original 601-case inventory produced 592 PASS, 1 FAIL, 6 SKIP and 2 ACL NOTRUN. The only failing case was `basic0/mtime_monotonic_many_writes`, which reached the original 15-second deadline. Basic1 passed the same 80-iteration case. No failed test case was rerun.

| Lane | Selected | PASS | FAIL | SKIP | NOTRUN | Suite time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Basic0 | 223 | 219 | 1 | 3 | 0 | 259.9 s |
| Basic1 | 223 | 220 | 0 | 3 | 0 | 246.4 s |
| Peer | 72 | 72 | 0 | 0 | 0 | 56.1 s |
| Persistence prepare | 27 | 27 | 0 | 0 | 0 | 44.3 s |
| Persistence verify | 27 | 27 | 0 | 0 | 0 | 21.1 s |
| Privileged identity | 29 | 27 | 0 | 0 | 2 | |
| **Total** | **601** | **592** | **1** | **6** | **2** | |

The lanes overlapped. Wall time from starting the background workload to the last main-lane result was 260.3 seconds before draining. The two stock four-worker background groups completed 308 and 313 transactions respectively, all PASS. Both basic lanes passed the previously failing 300-file directory case, deep nesting, unusual directory names and basic fcntl locks. Persistence prepare and clean-remount verify passed, including listing and reading all 500 files. On each basic lane, mmap skipped with ENODEV, and two virtual catalog cases skipped when indexing did not complete within the original case budgets. The two privileged ACL cases reported EOPNOTSUPP. All suite receipts were complete.

## Build, method and limitations

The private merge `a84d9f80b29037c11ce711e620c5e67321266bb8` incorporates canonical `devel` `b84c9c50d7c46ba60bf824710256c9a75f7d7ca6`. It includes the landed K250 slot-flush fix and K249/K251 foreign-upload and older-copy safeguards. Its product code, Makefile, and stock POSIX and workload test assets match canonical devel. The three extra tracked files are the previous investigation report and its two reproduction helpers. The separate extended timestamp-authorization case and pending branch changes were outside this run.

The `windows` SSH alias entered Linux WSL2 on DESKTOP-JCOFGQ9, kernel 6.18.58.1-microsoft-standard-WSL2, eight logical Intel i7-1185G7 CPUs, with local ext4 on /dev/sdd. No unrelated EFS campaign was found before the build or round. Three fresh loopback TCP members, each configured with two writers and a 2 GiB quota, served four main FUSE mounts, a private root identity mount, and the persistence mount/remount. The two all-case basic lanes each used one suite worker, with stock eight-worker background pressure. Profile flags were unset. The original 15 s, 75 s and 60 s case limits and 1200 s suite bounds were used. This is a cross-host observation. It does not determine causality for the earlier AMD failures or isolate an individual commit's effect.

The first identity launch reached the suite's initial positive traversal probe before executing any case. The launcher had created a 0700 scratch ancestor, which denied UID 65534 access. That receipt remains in `run/`. I granted search permission on the owned ancestor and launched the stock identity suite on a fresh mount and tag, while the same cluster, basic lanes and background workers were active. Separate recovery receipts supply the 29 actual identity results in the combined summary. This changed the overlap with the opening interval of the round. The main launcher's exit status records orchestration and cleanup. The completed case receipts establish the test verdict.

The fresh normal build used `make -j8 EFS_GIT_ID=a84d9f80b290 EFS_GIT_DESCRIBE=a84d9f80b290 EFS_GIT_BRANCH=investigation-amd-full-confirmation efsd efs-fuse efs-mgmt`. The verified source archive SHA-256 is `1e4ec61dde4c64183335497094990d51d7472b9aafe6aefa94bec12bbff47ada`. All 5,594 source archive entries verified before and after the run. SHA-256 identities in target order are:

- `26798480ccb95bb905d95b4273bd126c32b1faff1b42b8fc5054cb81ce7c487c`
- `342b1d6487ee040d433fbdea333012c4a78b1357fed34d4b143056272a72dce1`
- `df103603bad0848ad449fd615f57a8396366961c40f8fbffb8d9b846bc1b3c6e`

Raw evidence, both identity receipts and all three stores are retained on WSL2 under `/home/mike/efs-artifacts/efs-posix-confirm-a84d9f80-wsl2/`. The 72-file manifest SHA-256 is `c98f181ad7351f0fc427327cdd1cc7d9601c3550ecbf03a610e4c2d09f373f01`. Product binaries and the identity helper verified after the run. The independent closure scan found both controller units inactive with MainPID 0 and no owned product processes or mounts. All nine recorded main product exits and the recovered root mount exit were zero.

## Proposed diagnostic for review

The remaining measured problem is a 15-second mtime timeout on one lane under full internal pressure. The final row cannot distinguish an open, a buffered context exit, stat, worker setup or scheduler delay. The earlier quiet profile makes open and context exit the first places to measure, while its cumulative server totals cannot establish what held up this worker.

Run one bounded diagnostic with the original 80-write case, deadlines, suite order and matching eight-worker pressure. Preserve both lanes and enable the existing native mtime phase markers for those two case workers only. Join complete adjacent markers to worker PID/start time, monotonic timestamps and each mount's executable identity. In the same bounded window, use owned-process sampling and sync timing only after a short tool self-check has demonstrated usable samples on this host. Time APPEND reservation, buffered write/close, the PUT and data barrier, REPORT/resolve, and the applicable Raft durable-prefix and apply waits. Record runnable delay, capture loss, and the preflight-to-case pressure level so device service, blocked sync and host scheduling can be distinguished. Keep the existing unprofiled round as the comparison. A missing endpoint establishes observed progress only. No performance fix or deadline change was made.
