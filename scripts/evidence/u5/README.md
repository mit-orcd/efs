# U5 immutable Linux qualification

These runners reproduce the November 19 fcstor012 qualification of
`f49815c392c6b4bc8a9a08a9a30de4b91e502e54`, base
`00d306feaf35400913ce9c24749470b11b858164`. They intentionally name the
owned path `/tmp/efs-U5-20261119-f49815c39` and evidence directory
`~/efs-artifacts/U5-20261119`; they refuse existing phase receipts/logs rather
than overwrite evidence. They are not general-purpose host allocators.

Before any use, read the user's current host permissions and the reviewed
shared-socket ORCD access instructions. Validate a fail-closed shared-master
wrapper locally: INNER SSH uses `ProxyCommand=/usr/bin/false`,
`ProxyJump=none`, `ControlMaster=no`; require numeric master PID and a single
established connection to `18.13.54.160:22`. Refuse missing/ambiguous endpoints
and deprecated `18.13.54.20`. Never dial/create/replace/close the shared master.
Do not use the unsafe historical standalone scp example.

Read all-user workloads, resources, mounts, listeners and existing task/six-task/
investigation/wave reservations. No foreign work may overlap qualification.
Atomically acquire `/tmp/efs-five-tasks-20261118-fcstor012.lock` and write its
`owner` file with task U5, acquisition PID, exact scratch path and source commit;
recheck the inventory. The cooperative gate does not reserve the host against
external users. Stop on conflicts; no foreign cleanup. The runner samples
all-user processes/gates before/after stages and every ten seconds during them.
A detected conflict invalidates qualification.

Prepare source using `git archive`, never macOS working-tree tar. The exact
compressed source input of this run has SHA256
`d89d464a43825b1f4cd6fb76a4afc46c1ce29e46d89302809af6013bd6fd98b9`;
its uncompressed archive has SHA256
`d18dfd20065c100ae42f924760f883cf9f740b0602a07b7a4354b5a28bfcf988`.
Different gzip metadata changes the compressed hash; do not bypass the assertion
without independently verifying and recording the immutable uncompressed archive
and updating the reproduction's expected compressed identity before a new run.

Create only fresh owned scratch, transfer `source.tar.gz` and an exact copy of
`linux_qualify.py`, and record their hashes. Copy the historical libfuse prefix
`~/w123-deps-20261108-v2/libfuse` read-only as the build runner does. It changes
only its own copy's pkg-config prefix and embedded helper path so the system
setuid `fusermount3` is used. System fuse3 3.10.2 does not satisfy this source's
>=3.12 requirement. The environment is explicit; no ambient EFS/fault settings
are inherited. Compiler, libraries and ordinary/fault binaries are hashed.

Use **lowercase** Screen `-dmS` for a forking detached launcher, with
`SCREENDIR=$HOME/.screen`. Uppercase `-DmS` is non-forking: the first launch in
this investigation hit the local connection deadline although its remote build
continued. That failure was preserved; the build was not restarted.

```sh
SCREENDIR="$HOME/.screen" screen -dmS U5-build-20261119 timeout -k 30 1200 python3 /tmp/efs-U5-20261119-f49815c39/linux_qualify.py build
# Inspect build-exit.json and fresh full host inventory before live.
SCREENDIR="$HOME/.screen" screen -dmS U5-live-20261119 timeout -k 30 1900 python3 /tmp/efs-U5-20261119-f49815c39/linux_qualify.py live
# Inspect live receipts/cleanup and fresh full host inventory before gates.
SCREENDIR="$HOME/.screen" screen -dmS U5-gates-20261119 timeout -k 30 5500 python3 /tmp/efs-U5-20261119-f49815c39/linux_qualify.py gates
```

The live phase preserves the original 2,000 attempts, five writers, lost-reserve
faults, kill schedule, five-second outage and 600-second per-run cap. It checks
all original verdict/accounting/content checks, five final fsyncs and both
post-fsyncs. No reduced fixture, raised bound or product-policy change. Timing
runs do not overlap product gates. `gates` runs full `make -j8 test`, then product
ASan and TSan independently, preserving failures and original per-test sanitizer
bounds. Phase and stage JSON record commands, environment, source, PID/group,
limits, exit and overlap. No phase may be blindly rerun after failure.

Recreate tiny fixtures without any private capture:

```sh
python3 scripts/evidence/u5/prepare_fixtures.py /path/to/new-fixtures
```

Transfer those files into the owned `regressions/` directory. The baseline comes
from the pinned base, and mutants from the tested candidate, with exact string
preconditions and compilation checks. `linux_regressions.py` runs actual
`writer_main` against the original deterministic test, requires candidate 0 and
baseline/mutant 1, and records interpreter/test/source hashes. A compile failure,
timeout or missing file is a setup failure, not a mutant kill. The fixture
helper's first overbroad close-block match failed its precondition; it was
anchored to the pre-gate error text and all six recreated sources then compared
byte-for-byte with the Linux inputs. Both setup outcomes were preserved.

Preserve stage/phase receipts and text logs under the external evidence directory;
never copy stores, mounted clients, generated payloads or build trees into Git.
Before cleanup, save logs and full hashes; inspect current mounts and exact owned
process identities. Stop only exact owned PIDs if needed. Use `edelete` only for
the exact owned scratch after no owned mount/process remains; no wildcard
cleanup or `rm -rf`. Remove only the exact owned gate after checking its identity.
Keep cleanup/overlap receipts. RDMA/distinct-host qualification is outside this
loopback TCP recipe and remains NOTRUN absent a host plan.

The first live setup failure (clean PATH lacked /usr/sbin/ss) is retained. The actual corrected-environment phase used `linux_qualify_pathfix.py live-pathfix`, new `pathfix-combined-2k-*` roots, and the identical source/binaries/workload/limits. Its script bytes match the committed runner. No daemon or writer had started in the first attempt.

The completed first corrected-environment live run failed only REPORT latency, with clean cleanup. `live-remaining` runs only prescribed repetitions 2 and 3, not a retry of run 1. It preserves nonzero verdicts, requires report/clean mounts/no owned daemon before the next prescribed repetition, and stops on setup/timeout/overlap/cleanup failure. The gates phase additionally runs the catalogued K110 live regression under its unchanged 10-second row.

`capture_contents.py` uses separately logged clean read-only restarts of only the three already-qualified U5 fixtures. It saves exact 8,192,000-byte snapshots under external `contents/` and asserts equality with each original cold-view hash. Original qualification logs were retained before these post-verdict starts; later captures are phase-separated, never overwritten. Run `linux_qualify_final.py contents` under a 240-second outer bound, inspect clean completion/fresh host inventory, then launch the separate gates phase. Keep these explicitly requested byte snapshots outside Git while the observed REPORT latency failure remains open.

The initial separate K110 invocation preceded test-bins and found tests/faults/efsd missing; it did not run. Full make test builds that prerequisite. The current reproduction orders make test before K110. The actual initial setup failure remains in raw records; a distinct prerequisite-ready K110 invocation is recorded separately, under the same 10-second limit. `cleanup.py --inventory` never mutates resources; `--delete` refuses live owned processes/mounts, saves text evidence and sanitizer binary hashes, verifies the three final byte snapshots, calls edelete only on the exact owned root, and removes only its identity-checked gate.
