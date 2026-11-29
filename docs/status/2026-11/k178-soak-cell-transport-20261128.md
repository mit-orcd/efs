# K178: qualify soak follows its cell transport

> Completion, Nov 28: tested code `78e027e9e99da5a99ca0852c394e4703b5738827` fixes daemonized rxe0 startup and passes the scoped RDMA soak gate. Whole qualification and RSS remain NOTRUN; full qualified TSan remains FAIL from a kernel-confirmed K96 OOM. Historical blocked results below are preserved.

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

## Completion: K197 startup repair and K178 RDMA proof

Purpose: remove K197's prerequisite and establish K178's missing live RDMA
coverage. Tested product/tool source is `78e027e9e99da5a99ca0852c394e4703b5738827`;
this merges current devel `b530741b8de0cc37efe1f81f790849d0ec4185dd` into the
historical T1 branch without rewriting its commits. Later report/graph commits
are not newly tested product code.

In POSIX terms, K197 is mounting: baseline `scripts/client.sh` exits 1 and
leaves no mount over rxe0 in daemonized mode. Fixed daemonized and foreground
mounts both complete create, write 4 MiB, fsync, exact readback and unlink, then
cleanly stop. Those operations are expected to succeed on a healthy local file
system too. No stored format or durability semantics change. K178 remains a
tooling/coverage correction; the soak mutates only its private fixture.

Only `src/client/efs_fuse/main.c` startup/fork product code changes relative to
devel. Transport startup and cluster bootstrap now execute after fork/setsid,
before session/FUSE startup, in the serving process. NUMA route/sysfs inspection
and the heap-only client shell remain before fork. No client wait/write/read or
teardown implementation changes, compatibility fallback, new sleep, timeout,
budget or stack-limit increase. The existing misleading “within 30s” early-failure
message is not corrected by this narrow prerequisite.

### Native regression and identities

Host amd-395, Ubuntu kernel 7.0.0-43, GCC 15.2.0, Python 3.14.4; rxe0 ACTIVE on
wlp194s0, IPv4/GID 10.0.0.206, unlimited memlock. Fresh identity/process/mount,
port/device/resource and capacity checks precede each native phase. Software
RDMA provides functional evidence only. Each arm owns three loopback members,
4G quota/member, one buffered mount and ports 18640–18642. The committed native
reproducer is copied untracked into the otherwise unchanged baseline tree.
Only `-f` differs between each mode's commands; fixtures are fresh per arm.

| Arm | Baseline b530741b8 | Fixed 78e027e9e | Baseline/fixed seconds |
| --- | --- | --- | --- |
| daemonized 1 | FAIL, no mount, eight type95 zero-send failures | PASS, all file checks | 8.617 / 5.417 |
| foreground 1 | PASS, all file checks | PASS, all file checks | 5.647 / 5.442 |
| daemonized 2 | FAIL, no mount, eight type95 zero-send failures | PASS, all file checks | 8.627 / 5.502 |
| foreground 2 | PASS, all file checks | PASS, all file checks | 5.647 / 5.329 |

Times include fixture setup/teardown. Every arm proves all three members and
its client on RDMA. All fixed arms have zero type95 failures and all arms have
zero unusable-device initialization refusals; the separate late-initialization
symptom was not encountered. No mounts or readable process references remain.
The source-order regression fails baseline at “launcher must not open the RDMA
device” and passes the branch; it supplements this real native regression.

All native normal/fault binaries report the full tested commit, branch
`agent/t1-rdma-soak-transport`, built 2026-11-28T22:01:54Z on amd-395:

| Binary | SHA256 |
| --- | --- |
| efsd | a4816e0744d40900f60b0894da985593cfad9a94fbf0d7f6a22f5afbfbb3675c |
| efs-fuse | 48be11bfe72461f5021a09af4634de181738970d0443188f12697730ca9eb06b |
| efs-mgmt | 225fd21f91027ce60b6ac8cfbef2bd5ea712e33654f264134ed75b981ce0c863 |
| tests/faults/efsd | b861d6d09e04934b4319e1fea000ce2acb2f431ec34eb612e576c7ce6f2b7105 |

Baseline identities and all eight before/after binary hashes are retained;
none changed during testing. The outer runner's baseline command row mistakenly
tags the candidate context. The command's explicit baseline SHA, baseline Git
HEAD, each arm's source, binary identities and `startup-summary.json` give the
actual b530741b8 identity; the original row and separate correction are retained.

### Actual qualify soak gate

Command, from the clean built tested source (build with `EFS_GIT_ID` and
`EFS_GIT_DESCRIBE` set to its full SHA, and the branch named above):

```sh
t1_code=78e027e9e99da5a99ca0852c394e4703b5738827
EFS_GIT_ID="$t1_code" EFS_GIT_DESCRIBE="$t1_code" \
  EFS_GIT_BRANCH=agent/t1-rdma-soak-transport \
  make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
python3 scripts/evidence/k197/startup_modes.py --root "$HOME/efs-t1/startup"   --candidate "$t1_code" --rdma-dev rxe0 --rdma-ip 10.0.0.206 --port-base 18640
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json   --topology loopback-3 --candidate "$t1_code" --gates soak --allow restart   --rdma-dev rxe0 --rdma-ip 10.0.0.206 --port-base 18640 --private-port-base 18660   --fixture soak_port_base=18600 --fixture soak_hours=0.25   --fixture soak_profile=rehearsal --work "$HOME/efs-t1/live-work"   --out "$HOME/efs-t1/live-out" --keep-work
```

Prerequisites: an exclusively reserved compatible Linux RDMA/FUSE host, usable
rxe0/address, unlimited memlock, free assigned ports, adequate fixture capacity,
`fusermount3`, built fault daemon and `~/bin/edelete`. Use fresh task-owned roots.
The qualifier parent uses the normal daemonized client.sh route; no foreground
switch was added. Its three 4G members/two buffered mounts stop for the private
gate and resume afterward, with ten RDMA starts proved across both generations.

**Soak gate PASS**: 1089.756s; child soak 1086.944s including warmup/final checks,
900s declared load. Seed 12345, 256 slots/writer, 512 current files verified,
two concurrent O_DIRECT mounts, fault daemon, 8G/member, loopback ports
18600–18606, product defaults otherwise. All nine declared events complete:
five clean member restarts, one member SIGKILL/recovery, one drained client
kill/exact-session revoke/remount, then additions of members 6 and 7. Every
acknowledged current version and append reads back exactly; protection/recovery
and strict post-remount verification pass.

`transport.txt` matches every actual saved startup line: n1–n4 twice each,
n5 three times, n6/n7 once each (13 member starts across seven IDs); initial
mnt-0/mnt-1, mnt-0-r6 and final mnt-final-0/mnt-final-1 once each (five client
starts, two mounts active at a time). All 18 are rxe0 RDMA. The gate identity
has the tested build key, `changed=false`, `unreadable=[]`.

**Overall qualify NOTRUN, exit 3**: `run.json` records soak PASS and
`_identity-end` NOTRUN, “starting build identity was not recorded”, because
`--gates soak` omitted the starting identity gate. The outer runner wrongly
expected exit 0; its assertion is preserved. A separate strict reconciliation
checks this exact NOTRUN shape, the passing soak identity/workload, all start
proofs and parent resume logs; it does not convert the whole run to PASS.
Whole candidate cells remain owed. **RSS NOTRUN**: the rehearsal is too short
for the memory rule; no memory/endurance or alpha promotion follows.

### Required checks and limitations

VMs: Fedora42 aarch64, GCC15.0.1/Python3.13.13, 2GiB RAM and about 2GiB swap,
`TMPDIR=/data1/tmp`. The initial VM source snapshot predates the commit but its
complete tracked source hashes match the tested code (efs3 lacks only the new
native reproducer, not used by those gates); source-map SHA256 is
`e84cf51db5111f3f098cb7f497adecbdbeb1423dcb074185167f94bf42d87db4`.
Its build labels are `unknown`, not falsely presented as commit-labelled.
Frozen ASan and native builds identify the full tested commit and retain binary
hashes/version strings. Python3.9 grammar passes; actual gcc11.5/Python3.9 gates
remain the coordinator's.

| Command/check | Host | Exit/verdict | Seconds |
| --- | --- | --- | ---: |
| make -j8 all | efs3 | 0 | 58.484 |
| make -j8 efsd | efs3 | 0 | 0.034 |
| make -j8 tests/faults/efsd | efs3 | 0 | 22.250 |
| make test | efs3 | 0 | 491.877 |
| test_make_test_recipe.py | efs3 | 0 | 0.645 |
| test_candidate_run.py | efs3 | 0 | 9.735 |
| test_qualify_driver.py | efs3 | 0 | 9.270 |
| test_qualify_standalone.py / test_soak_transport.py | efs3 | 0 / 0 | 0.051 / 0.056 |
| gen_settings.py --check | efs3 | 0 | 0.013 |
| initial docs-check / indexed-source rerun | efs3 | 2 / 0 | 1.511 / not timed |
| stock full TSan | efs3 | FAIL, aborted -15 | 295.669 |
| qualified private-runtime full TSan | efs2 | FAIL, 80 entries, one K96 OOM | 1282.350 |
| initial full ASan/UBSan/LSan | efs3 | PASS, 94/0 | 1154.919 |
| frozen retained-build full ASan/UBSan/LSan | efs3 | PASS, 94/0 | 918.950 |
| native product/fault build | amd | 0 | 15.814 |
| exact baseline/fixed native reproducer | amd | expected 1 / 0 | 28.581 / 21.780 |
| qualify --gates soak | amd | 3, soak PASS / identity-end NOTRUN | 1096.039 |

The initial docs failure was absent Git metadata in the transfer; the named
tracked-file index rerun passes. Initial ASan's successful build auto-pruned
before binary hashing; the frozen rerun explicitly retains its build and exact
hashes. Both original results are preserved.

Stock TSan reproduces SIGILL at glibc's BTI entry through condition-wait/setjmp;
a standalone pthread program reproduces without EFS, and its unsanitized control
passes. The retained T6 procedure matches both stock library hash and guarded
instruction shapes for [LLVM issue 238305](https://github.com/llvm/llvm-project/issues/238305).
Private correction changes only four setjmp-family tail-branch register
sequences. Stock SHA256 is
`491ca1dbc7ce008e34ffd7c4b30a2d766740192dbabf629d294fcead2ca03038`;
private SHA256 is
`dc27c77ae3d3c2b5d0d8a9a557daebd0609420369221a43b92735aedc8e17cc1`.
Stock condition wait exits -4, private condition wait exits 0, intentional race
is detected with exit 66. Instruction audit and unchanged system-runtime hash
are retained; no new suppression/filter or deadline change.

The qualified full TSan gate still FAILS: K96's daemon PID422814 was kernel
OOM-killed at 21:52:32Z on the 2GiB VM, matching its SIGKILL harness report.
The other 79 entries pass and no sanitizer report is attributed to K96. This
is not a clean full TSan gate and is not replaced by an isolated passing retry.
No K96 fixture, concurrency or held product code was changed. Higher-capacity
coordinator gates remain required. Hardware RDMA, full Q3R/Q6R/Q9R, long
endurance/memory acceptance and the early-failure message remain unverified/owed.

Final canonical graph rebuild passes eight known-bug navigation checks. Coverage
gaps remain: protocol.h parser warning, symbol-empty files and 3818 unresolved
calls; graph edges are not runtime evidence.

### Completion evidence and cleanup

Raw evidence: `/Users/mike/efs-artifacts/agent-T1-20261128-completion/`.
Primary `SHA256SUMS`: `2bd5d136a2017340635b99c70547ccb26df8be2c87ff6edde0438e06910976af` (735 files).
Final docs/graph/ref receipts have a separate `postdoc/SHA256SUMS`; the primary
runtime manifest is frozen. The original two T1 evidence manifests are unchanged.

`amd/evidence/final/acceptance-summary.json`, `startup-summary.json`, before/after
binary identities and `amd/live-out/gates/soak/soak/transport.txt` are the concise
entry points. VM directories retain complete gate/probe/kernel diagnostics and
methods. No reproduction needs a private store or payload capture: rebuild the
commits, copy the committed reproducer into the baseline tree, and use fresh roots.

All remote task roots and locks are removed. Source/build/private-runtime trees,
generated payloads and stores were pruned after verified text-evidence transfer;
the soak first copies its logs and performs its own recorded runtime cleanup.
Root and per-host PRUNED/cleanup receipts retain paths, device/inode guards,
archive hashes and empty mount/readable-process-reference checks. amd's final
fresh preflight is clean; no /data1 or /data2 writes, 17xxx listeners, unrelated
process stops or soak restarts were performed there. Coordinator-owned status,
plan, README, ledger and checklist files are unchanged by T1.


## Parent-reviewed identity rerun — 2026-11-28

The missing initial identity capture is closed by a separate rerun on exact
`78e027e9e99da5a99ca0852c394e4703b5738827`, selecting `--gates identity,soak`.
The normal daemonized parent fixture is retained. The command exits 0 and its
selected gates `identity`, `soak`, and `_identity-end` all PASS (3/0/0).
This does not retroactively change the earlier soak-only invocation's NOTRUN.
The unchanged 900-second rehearsal has nine completed events and 512 verified
current files; child elapsed is 1083.892 seconds, qualify elapsed 1087.459,
and outer command elapsed 1093.234. Thirteen member starts across seven IDs and
five client starts all prove rxe0; the parent initial/resumed fixtures add ten
RDMA starts. Initial and final identity snapshots cover three members, two
clients and the harness, with identical SHA256 for all four product/fault
binaries. RSS remains NOTRUN for this short rehearsal. No full cell,
long-endurance, memory, hardware-performance or alpha verdict follows.

The exact command is the completion command above with `--gates identity,soak`
in place of `--gates soak`; all fixture sizes, profile, source, transport, ports
and bounds remain unchanged. Complete argv is also retained in `amd/live-out/run.json`.
Evidence: `/Users/mike/efs-artifacts/agent-T1-20261128-identity/`.
Its 122-file `SHA256SUMS` has SHA256
`9835633093378594d368a3b01279a13ae44d2145c8a6ccabbb46a2a34962f8d1`.
The parent independently verified every manifest entry, the three gate verdicts,
starting/ending source identities and binary-hash equality. Raw identity snapshots,
transport logs and source maps remain external. `PRUNED.txt` and
`mac/cleanup-receipt.json` record removal of the owned amd tree after verified
capture; no mounts or readable process references remained and its lock was released.

Parent static integration review found no new actionable issue. Combined candidate
`d66a846b1e9039e85433ac08522a43e520217758` preserves all 2538 existing runtime
source entries from tested 78; only three T4 evidence helpers are added beneath
`scripts/evidence/t4/`. Its graph tests pass 13/13 and docs-check passes. The
coordinator full test-all and sanitizer gates on GCC 11.5/Python 3.9 remain pending;
the initial fstor007 attempt was interrupted to avoid a concurrently started
external campaign and is INCOMPLETE, not a passing or failed code gate.

## Refreshed integration candidate — 2026-11-28

While the coordinator gates were running, `devel` advanced from
`b530741b8de0cc37efe1f81f790849d0ec4185dd` to
`93be1366f18bd65ca4f4bff5fddf240981b4ecef` (wave 152, K170 flush pressure
waiting). Those product changes and the expanded sanitizer lists are included
in refreshed candidate `be1ee8d901b2e3d23a31f2e43c7614ef4704a8bb`.
The earlier native and sanitizer results keep their original source identities;
they are not attributed to this new candidate.

The first refreshed local docs-check failed because the generated architecture
pages retained the old RDMA status paragraph. Commit
`3f5ba9508a06a50837d1caecd0f58ddd4f1dc09a` regenerates those two pages only;
its runtime, harness and test trees are byte-for-byte identical to `be1ee8d9`.
The corrected docs-check passes. The refreshed graph suite passes 13/13
(105.090 seconds); focused fork ownership, standalone qualification, soak
transport, FUSE options and address parsing checks also pass.

The superseded `d66a846b` fstor007 attempt was stopped by the coordinator
after the source refresh. Its checkpoint reported 150 completed commands;
the final progress file reported 151 of 915, with zero reported failures or
NOTRUNs. It remains INCOMPLETE: the runner had not emitted its final
per-command timing table, so these are aggregate progress counts, not a full
suite verdict. A new external campaign occupied fstor007 before the refreshed
run could start. With the user's explicit host substitution authorization,
fcstor003 and fcstor004 were selected after free-host and capacity checks.
Both use GCC 11.5/Python 3.9 and a task-local, verified FUSE 3.16.2 library;
fcstor003's system FUSE 3.10.2 was not used because this source requires 3.12.
Refreshed full test-all and default sanitizer gates, and a separate native
identity/soak rerun on amd, are pending at this checkpoint.

The refreshed native rerun on exact `be1ee8d9` is now **PASS**, exit 0:
`identity`, `soak`, `_identity-end` = 3 PASS/0 FAIL/0 NOTRUN. It uses the
same reproduction command above with the full be1 commit substituted for
`--candidate`, `EFS_GIT_ID` and `EFS_GIT_DESCRIBE`;
`EFS_GIT_BRANCH=codex/t1-t4-final-integration`. All nine events complete,
512 current files are verified, and the 13 member plus five client starts
reconcile to RDMA logs; parent initial/resumed fixtures add ten proved starts.
The declared load remains 900 seconds; child total is 1081.288 seconds,
qualify total 1084.798, outer command 1090.140. Initial/final binary hashes
and exact build keys agree. RSS remains NOTRUN; no full-cell or endurance
verdict is inferred.

Evidence: `/Users/mike/efs-artifacts/agent-T1-20261128-be1ee8d9/`;
127-file `SHA256SUMS` SHA256
`41fa0d9770c5e2f64b8e1371cfe853092cd8a36588c56564f2622a0a644cea26`.
The parent independently hashed all entries and checked the raw run,
initial/final identity snapshots, matching four binary hashes, and all nine
events. Source tree: `64d4495b549b29b8416e1341a6e099711227d48c`.
The source manifest verifies all 4578 tracked files/symlinks before and after
the build/run. Retained `commands.jsonl`, identity files and binary-identities
file carry complete argv/build identities. `PRUNED`, cleanup and lock-release
receipts record removal of the owned amd tree after verified transfer and
clean final mount/process checks. Prior source results remain unchanged.

## Wave 153 integration and final native proof

Devel advanced again to `5e3a28fbe39eacce3d7370d13b084ce15ba5240b`:
wave 153 adds the server formation-salt/copy-count atomic race fix and the
coordinator's test follow-ups. Combined candidate
`567fb5dbe06e30e66755db63fd9039f5157c8b1b`, tree
`d67bcaf6f7a6cf58b51402632e5085f7f7e4d7ef`, includes that devel plus the
reviewed T1 fix and T4 evidence. Earlier gates retain their earlier source
identities. Local graph tests pass 13/13 (118.355 seconds), docs-check and
focused fork/standalone/soak checks pass.

The final native rerun on exact `567fb5dbe` is **PASS**, exit 0, with
`identity`, `soak`, `_identity-end` = 3 PASS/0 FAIL/0 NOTRUN. Reproduce with
the same command above, substituting the full 567 commit for `--candidate`,
`EFS_GIT_ID` and `EFS_GIT_DESCRIBE`, keeping the integration branch identity
and the unchanged 900-second rehearsal. All nine events complete and 512
current files verify. Thirteen member and five client starts plus ten parent
initial/resumed starts reconcile to RDMA logs. Child total is 1085.774 seconds;
qualify total is 1089.226 seconds. The four initial/final binary hashes and
build keys match; all 4589 archive entries verify before and after the run.
RSS remains NOTRUN, with no full-cell, hardware-performance or endurance claim.

Evidence: `/Users/mike/efs-artifacts/agent-T1-20261128-567fb5db/`;
124-file `SHA256SUMS` SHA256
`b551b6e2f98ac67fe3983aae3aba59d6b61a504f576864f1a1fe2a7f89d3a533`.
The parent independently verified every manifest entry, raw gate verdicts,
initial/final source keys, binary hashes, nine events and 512 files. Complete
commands, source manifest, startup proofs and binary identities remain external.
`PRUNED` and cleanup/lock-release receipts record verified removal of the
owned amd root and a clean final preflight; earlier 78/be1 evidence is unchanged.
The refreshed Linux full-suite and sanitizer gates are pending at this checkpoint.

## Wave 154 integration and native proof

Devel then advanced to `fea6134daa0250325d35657f1eef8294163c1d79`, adding
K176 full-store behavior and protocol 8. Combined runtime candidate
`5c89750620aaa7f03485f772bcbd67fb9804c62e`, tree
`2bd3a9e0d79939671bd02ee51f761d54bd35e82d`, includes those changes. The user
instructed qualification to continue without a devel merge hold. The earlier
567 full-suite/sanitizer/native results remain bound to 567; none is relabeled
as testing this protocol-8 runtime.

The native `identity,soak` rerun on exact `5c8975062` is **PASS**, exit 0:
`identity`, `soak`, `_identity-end` = 3 PASS/0 FAIL/0 NOTRUN. Use the same
reproduction command with the full 5c commit in `--candidate`, `EFS_GIT_ID`
and `EFS_GIT_DESCRIBE`, keeping the integration branch identity. The unchanged
900-second rehearsal completes all nine events and verifies 512 current files.
Child total is 1089.494 seconds; qualify total is 1092.985 seconds. All 4603
archive entries verify before/after build/run. Initial/final identities agree
for the three members, two clients and harness, with matching four binary hashes.
Thirteen member plus five client starts and ten initial/resumed parent starts
reconcile to RDMA logs. RSS remains NOTRUN; no full-cell, hardware-performance
or long-endurance verdict is inferred.

Evidence: `/Users/mike/efs-artifacts/agent-T1-20261128-5c897506/`;
125-file `SHA256SUMS` SHA256
`92915e77dca6e8a9acb19ec6da22d9e889a80f422cb1d7becc72c9721c6122d9`.
The parent independently verified all entries, raw gate counts, source keys,
matching binary hashes, nine events and 512 files. Commands, source manifest,
transport proofs and binary identities remain external. Guarded cleanup removed
only the owned amd root after verified transfer; the final preflight was clean
and the host lock released. Earlier source evidence remains unchanged.

Subsequent fixture-only commit `d342cd5a4309adddf8d6ee1e9f7c8684f504b595`
adapts the ENOMEM evidence generator to protocol-8 full-store helper signatures,
modeling no member reporting full; it does not test K176 full-store semantics.
Its original compile failure and corrected 28-case/concurrency/loss controls
remain separately recorded in the flock branch handback. Product, normal-suite
and sanitizer inputs remain identical to tested 5c. Full Linux gates on 5c
are pending at this checkpoint.

## Final coordinator disposition

The pending checkpoints above are now resolved by the separately recorded
[final qualification](t1-t4-final-qualification-20261128.md): exact 5c passes
both 923-command full Linux gates without command failures or budget overruns,
full TSan 83/83 and ASan 96/96, and native identity/soak/end-identity. Each full
suite retains its explicit hardware-RDMA host limitation. K178/K197 are VERIFY;
candidate cells, endurance/memory and unrelated open findings remain owed.
All preceding FAIL, NOTRUN and INCOMPLETE attempts retain their own identities.
