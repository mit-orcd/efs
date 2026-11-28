# K178: qualify soak follows its cell transport

T1, 2026-11-28. Implementation and Linux regressions PASS; live RDMA soak NOTRUN.
Two live attempts failed while mounting the parent fixture, before the soak began.
This page does not change the coordinator-owned K178 state or candidate ledger.

## Meaning and change

Not a file system behaviour: this fixes qualification coverage. The soak creates,
writes, reads back, renames and deletes its own files while restarting members.
A missing RDMA start line invalidates the gate's transport evidence; this change
alters no system-call result, stored-data format or durability promise.

`qualify.py` passes the cell's transport explicitly to soak. RDMA also passes
`rdma_dev` and `rdma_ip`; either missing value yields NOTRUN before the standalone
gate suspends its parent fixture. `--rdma-ip` travels through the loopback
cluster description, and Q3R/Q6R/Q9R forward `{RDMA_IP}`. The existing soak
per-member/per-mount RDMA proof remains mandatory, including restarts.

`fixture.soak_port_base` exposes the existing soak port choice. The explicitly
assigned 18600–18699 window permits bases 18600–18693 (seven members), in addition
to the original 19000–19993 bases. Soak reserves only those configured ports,
without first allocating unrelated ephemeral ports. No timeout, budget or stack
limit increased; no sleep added; no product-code or held-file changes.

## Source and regression

Base: `56c751ff99f91c22cd50090c214b7b12043c5d7b` (current devel when cloned).
Tested code: `b0117016be9a7e89a32edc7ed9deb67198f3d7c7`, branch
`agent/t1-rdma-soak-transport`; implementation commit `e3c01c4d2997f14dc295d626985ea706b741f114`.

The new standalone regression on unchanged base exits 1 (0.177 s): TCP's implicit
default is valid, but the RDMA cell still produces a TCP command. On the branch,
TCP, RDMA, missing-address and missing-device cases pass; refusals run no command
or fixture control. Quoted values survive formatting, loopback descriptions retain
the address, and all three candidate RDMA cells carry it. Existing transport-proof
tests reject a TCP member or wrong device; new boundary cases check allowed ports.

## Linux validation

Exclusive efs3, Fedora 42 aarch64, kernel 6.14.0-63.fc42, GCC 15.0.1,
Python 3.13.13. 1.9 GiB RAM, 18 GiB free on /data1; `TMPDIR=/data1/tmp`.
Initial uptime and load are captured in `efs3/evidence/host.txt`. Builds use the
repository defaults, including native CPU tuning, and no transport override.

| Command | Host | Exit | Seconds |
| --- | --- | ---: | ---: |
| `make -j8 all` | efs3 | 0 | 117.454 |
| `make -j8 efsd` | efs3 | 0 | 37.993 |
| `make -j8 tests/faults/efsd` | efs3 | 0 | 22.167 |
| `make test` | efs3 | 0 | 611.304 |
| `python3 tests/test_make_test_recipe.py` | efs3 | 0 | 0.739 |
| `python3 tests/test_candidate_run.py` | efs3 | 0 | 7.966 |
| `python3 tests/test_qualify_driver.py` | efs3 | 0 | 5.894 |
| `python3 tests/test_qualify_standalone.py` | efs3 | 0 | 0.065 |
| `python3 tests/test_soak_transport.py` | efs3 | 0 | 0.065 |
| `python3 scripts/gen_settings.py --check` | efs3 | 0 | 0.016 |
| `make docs-check` | efs3 | 0 | 2.058 |

Mac: baseline negative control; candidate driver 52 tests PASS (36.758 s),
standalone/transport regressions PASS; canonical graph rebuild PASS, graph tests
13 PASS (135.730 s on final source), docs and settings PASS. The graph has
26,564 nodes and 108,519 edges, eight navigation checks and zero LLM/API extraction
tokens. Its protocol.h parse warning, 100 files without extracted symbols and
3,653 unresolved call edges remain navigation coverage limits, not runtime proof.

The first source archive carried macOS AppleDouble `._` files and produced a dirty
identity. That build was stopped; its original log is retained under
`efs3/metadata-attempt`. A metadata-free archive was checked against SHA256
`e907120cff55d530a912c61444c3f980b45556ede6ee53919fb03a00bb42f6ff`, and HEAD and a clean
Git status were verified before the successful build. Subsequent unignored,
generated test executables trigger the Makefile's wire build-ID `-dirty` marker;
tracked source remains unchanged. Exact compile flags, human versions (`b011701`,
built 2026-11-28T05:51:06Z), and all four binary SHA256 hashes are retained in
`efs3/evidence/build-identities.txt` and build logs. This is not a mixed-source run.

## RDMA reproduction and blocker

After verified memory-run completion (08:41:42Z), no remaining workers or screens,
free assigned ports and exclusive amd lock, the same frozen source was built
natively under `~/efs-t1/` (user-approved architecture exception). amd-395:
x86_64, Ubuntu kernel 7.0.0-43-generic, GCC 15.2.0, Python 3.14.4; 119 GiB RAM,
116 GiB available, 460 GiB free on the home filesystem. Initial load 0.22/1.43/2.11.
`rxe0` uses `wlp194s0`, IPv4-mapped GID index 1, address `10.0.0.206`;
memlock is unlimited. The Makefile's existing `EFS_GIT_ID` and `EFS_GIT_DESCRIBE`
inputs contain the full verified commit. All four versions and SHA256 hashes are
captured in `amd/evidence/build-identities.txt`; no inherited transport override.

| Command | Host | Exit | Seconds |
| --- | --- | ---: | ---: |
| `make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd` | amd-395 | 0 | 15.891 |
| RDMA qualify command below | amd-395 | 1 | 9.816 |
| Same command, fresh repro paths and `--keep-work` | amd-395 | 1 | 8.783 |

Exact live command:

```sh
TMPDIR="$HOME/efs-t1/tmp" python3 scripts/qualify.py run \
  --matrix scripts/qualify_matrix.json --topology loopback-3 \
  --candidate b0117016be9a7e89a32edc7ed9deb67198f3d7c7 \
  --gates soak --allow restart --rdma-dev rxe0 --rdma-ip 10.0.0.206 \
  --port-base 18640 --private-port-base 18660 \
  --fixture soak_port_base=18600 --fixture soak_hours=0.25 \
  --fixture soak_profile=rehearsal \
  --work "$HOME/efs-t1/live-work" --out "$HOME/efs-t1/live-out"
```

The shortest declared rehearsal is 900 seconds, with its existing event schedule,
but neither attempt reached the soak. The parent fixture's first mount reports
`RDMA send type=95 FAILED (segmented send failed)`, zero sends posted/reaped,
and `Could not establish the mount session (network error)`. The second attempt
preserved complete logs with `--keep-work`: three parent daemons and the failed
client print `transport rdma` on `rxe0`; this does not prove soak transport.
The first attempt's normal teardown removed parent logs; its exception transcript
survives. Exact commands, times and both original errors are retained.

This reproducible pre-soak failure remains unclassified between host/verbs and
product; it is not evidence of a successful data transfer. No product workaround,
TCP fallback, deadline change or unrelated soak restart was attempted. The
coordinator must resolve or assign the RDMA mount blocker before the live T1
acceptance test can complete. Even a successful software-RDMA rehearsal would
prove functionality only, not hardware performance or four-hour endurance.

## Evidence and cleanup

Raw captures: `/Users/mike/efs-artifacts/agent-T1-20261128/` (with `SHA256SUMS`; its SHA256 is recorded in the hand-back).
Linux evidence and diagnostics were copied and hash-verified before cleanup.
The efs3 build tree and 16 device/inode-checked temporary paths were removed;
no test processes, mounts or readable process references remained. Twenty-six
diagnostic files were preserved and 812 generated store/payload files pruned;
see `efs3/cleanup-receipt.json`, `efs3/PRUNED.txt` and the prune inventory. efs3 was
released for T7. On amd, the evidence archive was copied and verified against
`e53c5d044ee06d4edd5a491a2aeecebc20a2048d6c0fe924f307279215ec6a9a` before removal.
Twenty-two diagnostic files were retained; 63 owned store files plus the build
tree/source archive were pruned. Fresh mount and readable `/proc` cwd/exe/fd checks
were empty. `~/efs-t1/` was removed at 08:47:50Z and the lock released to T4.
See `amd/cleanup-receipt.json` and `amd/evidence/prune-inventory.json`.

Not run: live RDMA soak (blocked before launch), whole candidate cells/endurance, and the
coordinator's GCC 11.5/Python 3.9 review gate. TSan/ASan are not required for this
harness-only task; no product code changed. Final review, K-state, plan and merge
remain coordinator-owned.

## Controlled startup comparison, 10:19Z

After T4's explicit release, T1 reacquired amd and freshly checked no EFS workers,
mounts or assigned-port listeners, unlimited memlock, unchanged `10.0.0.206`,
and `rxe0` ACTIVE/LINK_UP. `ibv_devinfo` succeeded; active MTU was 1024 and the
resource baseline was pd=1, cq=1, qp=1, mr=0, ctx=0. This did not reproduce
T4's separate late-run device-initialization refusal; no host settings changed.

The frozen code `b0117016` was rebuilt with the same verified full-commit inputs
(exit 0, 15.892 s). An external diagnostic reused `Loopback.start`'s daemon
launch/readiness sequence and teardown, with three nodes, 4G quotas, RDMA/rxe0,
constant `127.0.0.1:18640–18642` endpoints and the same `mnt-a` path. Each arm got
a fresh fixture. Both arms launched `scripts/client.sh`; only foreground arms
added `-f`. The diagnostic omitted the second parent mount in both arms and
checked mount-table presence plus `stat` (3 s bound). It used mount-change and
pidfd kernel events, no added sleeps; the existing 120 s mount bound was retained.
This isolated mount-start diagnostic does not run the qualification soak.

| Arm | Startup result | Seconds including fixture startup | Launcher exit after stop |
| --- | --- | ---: | ---: |
| 1 daemonized | FAIL, no mount | 8.014 | 1 |
| 2 foreground | PASS, mounted and stat exit 0 | 4.103 | 0 |
| 3 daemonized | FAIL, no mount | 8.016 | 1 |
| 4 foreground | PASS, mounted and stat exit 0 | 4.046 | 0 |

Each arm logs RDMA for three daemons and one client. Each daemonized arm reports
eight segmented type95 failures, zero sends posted/reaped and mount-session
failure; foreground arms report no type95 failure. None reports an unusable
RDMA device. The diagnostic exits 0 after recording all four arms (28.327 s);
that is capture completion, not an all-arms PASS.

Startup mode is now a controlled reproducing variable on this source and host.
It does not prove the internal root cause, fix daemonized mounting, establish
hardware-RDMA behavior, or satisfy the missing soak acceptance. No file I/O
beyond mount metadata/stat was tested in this comparison. Read-only graph-first
tracing points to `src/client/efs_fuse/main.c` startup/fork order and
`src/common/rdma.c` device/connection setup: transport startup opens/caches a
verbs device before fork, while session startup correctly follows fork. Lazy
send-buffer MR registration can fail without recording errno. Those are
investigation candidates, not attributed causes. The existing
`test_rdma_fork_poller.py` is a source-order/ownership-guard check, not a live
forked-mount regression. Product ownership and any fix remain with the coordinator;
no held product files were edited.

Separate append-only evidence root:
`/Users/mike/efs-artifacts/agent-T1-20261128-startup-comparison/`.
The original evidence and manifest remain unchanged. Forty-seven diagnostic
files were copied and archive-verified against
`7e7901d5b16f4393198bcaa2008361b557c0ffd78f9c8ef995618e1bd8c00eaa`.
After fresh empty mount/process-reference checks, 240 owned fixture store files
and build/source outputs were pruned; `~/efs-t1` was removed at 10:20:45Z.
The final host preflight passed and the atomic lock was released. The hand-back
addendum records the separate evidence manifest hash.

## Completion work: K197 prerequisite

The native reproducer is [`startup_modes.py`](../../../scripts/evidence/k197/startup_modes.py).
It runs four fresh daemonized/foreground/daemonized/foreground fixtures on one
reserved Linux RDMA host, with create, write 4 MiB, fsync, exact readback and
unlink. Every member and client must prove its RDMA startup, and cleanup must
leave no mounts or readable process references. See its `--help` for the exact
command; source and binary identities must be retained with its raw results.
This is a startup regression, not soak acceptance.

The current-devel baseline `b530741b8de0cc37efe1f81f790849d0ec4185dd` on amd/rxe0
reproduces FAIL/PASS/FAIL/PASS. Each daemonized arm has eight type95 zero-send
failures; foreground arms complete the file checks. Neither arm has an unusable
device initialization refusal. A first wrapper-output capture omitted daemon
transport lines; its result is preserved separately from the corrected explicit
client-log capture. Fix and live-soak acceptance are pending validation.
