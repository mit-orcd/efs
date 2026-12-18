# Testing and profiling

[Quick start](../using/quickstart.md) · [Operations](../operations/operations.md) ·
[What to work on](../status/README.md) · [Verification plan](verification.md)

## Choose tests for a change

Start with the behavior a caller can observe: which syscall or operation, under
what conditions, and what bytes, return value or time bound would show a regression?
For a documentation-only change, use `make docs-check` in a Git checkout and
verify any command or selector whose instructions changed.

| Question | Existing entry point |
| --- | --- |
| Which commands exercise this component? | From the repository root, run `python3 scripts/tests_for.py client/read`, substituting the subsystem you changed. This lists commands without starting them. Look up affected callers too. The [catalog](../../tests/budgets.tsv) gives each command's purpose and tags. |
| Which POSIX behavior changed? | For example, on a disposable mounted fixture, `python3 tests/posix/posix_suite.py "$MOUNT" --suite core --filter basic_ftruncate_vs_truncate` checks path and descriptor truncation. The filter matches case names. A change to truncation may also need a peer reading through an open descriptor; choose the [two-client suite](../../tests/posix/posix_2client.py) for that contract. |
| Where can the test run? | Choose by the actual requirement: a Linux build, a FUSE mount, two independent clients, a store supporting the required syncs, distinct credentials, or a working RDMA path. The [qualification matrix](../../scripts/qualify_matrix.json) specifies transport and topology. Record the host used with the result. |

During development, build the required binaries (`make test-bins` builds the
code-test binaries) and run the selected commands.
`scripts/tests_for.py SUBSYSTEM --run` executes a subsystem selection. If it
reports a parent fallback, an empty selection or an unknown tag, inspect the
component guide and callers before deciding coverage. For a shared path, include
each affected behavior: for example, a change to common reply handling can affect
both TCP and RDMA. A passing single-mount test establishes only the behavior it
exercised.

Use the [test targets below](#make-test-make-test-long-and-make-test-all) for
their existing development and merge stages. After a post-freeze fix, D60 calls
for the failed gate, gates linked to changed files, and `loopback-3`, followed
by a full run on the final candidate. See the [decision](../status/decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24)
and the [release exit checklist](../status/alpha-1.1-consolidation.md#alpha-11-exit-checklist).
In the result, distinguish a required case blocked by a missing capability
(NOTRUN, with the reason) from a case outside the scope of this change.

Run [the statfs ordering test](../../tests/test_statfs_refresh_order.py) with
`python3 tests/test_statfs_refresh_order.py`. It pauses a refresh after copying
STATUS and injects a second refresh using a controlled monotonic clock. It
exercises the client cache and capacity calculation without a mount or server.

The [K379 space-return helper](../../scripts/evidence/k379/space_return.py)
uses exact samples from one mount to bound the first observed return to
baseline. Run [its offline controls](../../scripts/evidence/k379/test_space_return.py)
with `python3 -B scripts/evidence/k379/test_space_return.py`. The sampling
gap limits timing precision. A single return cannot prove that free space
stayed available or that the stores deleted the fragments.

The [K379 sampler](../../scripts/evidence/k379/space_sampler.py) checks
the mount identity around each observation and retains failed attempts.
Run [the sampler controls](../../scripts/evidence/k379/test_space_sampler.py)
with `python3 -B scripts/evidence/k379/test_space_sampler.py`. They use
injected clocks and counters. The mounted space-return gate remains open.

The [K379 trial](../../scripts/evidence/k379/space_trial.py) times the
observations from completion of the last successful truncate. Run
[the trial controls](../../scripts/evidence/k379/test_space_trial.py)
with `python3 -B scripts/evidence/k379/test_space_trial.py`. The original
schedule and actual observation times are recorded separately.

The [K379 fixture](../../scripts/evidence/k379/space_fixture.py) checks
eight empty handles and a four-per-group inode split before timing a
truncate. Run [its injected controls](../../scripts/evidence/k379/test_space_fixture.py)
with `python3 -B scripts/evidence/k379/test_space_fixture.py`. The caller
must keep all eight handles bound to the target mount.

The [K379 call adapter](../../scripts/evidence/k379/space_call.py) takes a
held directory, eight held files and an independent mount identity probe.
Run [its injected controls](../../scripts/evidence/k379/test_space_call.py)
with `python3 -B scripts/evidence/k379/test_space_call.py`. The caller keeps
the descriptors for image verification. A free-space observation alone
cannot establish image contents or physical reclamation.

The [K379 leadership check](../../scripts/evidence/k379/leader_change.py)
takes supplied observations only. Run [its injected controls](../../scripts/evidence/k379/test_leader_change.py)
with `python3 -B scripts/evidence/k379/test_leader_change.py` and repeat
with `-OB`. The test's `capture()` supplies a complete example.

Call `measure(rows, run=..., cluster=..., members=..., group=..., count=...,
start_ns=..., end_ns=...)` with independent capture bounds and row count.
Use the sweeping group (0 or 2) and four or six members. Give each row the
same nonblank run and cluster strings, contiguous zero-based `seq`, integer
monotonic `start_ns` and `end_ns` within the bounds, and zero `rc`. Calls
must be ordered without overlap. Use actual node IDs throughout.

* A `kind="view"` row supplies `reporters` with every member ID once and
  `leaders` with integer keys 0 and 2. Start on IDs 1 and 4 respectively.
* A `kind="gc"` row supplies `node` for the original sweeping leader,
  both groups' nonnegative `pending` counts and zero cumulative `unswept`.

Between two positive samples on that leader, observe the initial split
and then the other group's move to ID 2 or 3. A later zero must drain the
sweeping group. Initial zeros are allowed. The helper rejects incomplete
or contradictory captures with `ValueError`, including an observed reversal
or renewed backlog after drain. It returns the capture bounds and raw
indices and time windows for `initial`, `before`, `old`, `change`, `after`
and `drain`. These snapshots cannot establish continuity, the cause of a
change, or which file contributed to the counters. Verify the extended
image independently.

The [K379 sampler](../../scripts/evidence/k379/leader_trial.py) takes a
fixed number of observations and requests one simulated peer change.
The [restore check](../../scripts/evidence/k379/change_case.py) requires
matching run, cluster and eight original file identities before extension.
Run the [sampling tests](../../scripts/evidence/k379/test_leader_trial.py)
and [restore tests](../../scripts/evidence/k379/test_change_case.py) with
`python3 -B -m unittest discover -s scripts/evidence/k379` and repeat
with `-OB`. On Darwin arm64 with Python 3.15.2, 96 tests passed in each
mode on `628fed3b2` plus `23f91dcf7`, `21308bf4c` and `a91d284cc`.
Simulated free space stayed unchanged just before the five-second refresh
interval. An unchanged sample after that interval still blocked truncate.
These checks use doubles. The mounted four- and six-member measurements,
actual peer changes and ten-minute rewrite runs remain outstanding.

For the next K379 steps, the [placement parser](../../scripts/evidence/k379/leader_view.py)
checks each reporter and leader term against the printed summary. The
[change trial](../../scripts/evidence/k379/change_trial.py) binds the
observations to the truncated files before restoring their lengths. The
[rewrite workload](../../scripts/evidence/k379/rewrite.py) counts complete
fill, sync, truncate and size verification cycles for at least ten minutes.
It reports the first failed operation, including ENOSPC.

Repeat the discovery commands above to include [placement](../../scripts/evidence/k379/test_leader_view.py),
[leader change](../../scripts/evidence/k379/test_change_trial.py) and
[rewrite](../../scripts/evidence/k379/test_rewrite.py) tests. On `6238beb0e`
plus `f6b81e016`, `91fa25e74` and `764325c1f`, 117 tests passed per mode
on Darwin arm64 with Python 3.15.2. The simulated 600-second case completed
two cycles and 64 MiB of writes. An error at the final truncate prevented
credit. Neither the simulated elapsed time nor the parsed placement
establishes a mounted result.

The [held file adapter](../../scripts/evidence/k379/change_files.py)
checks eight original identities before the first truncate. Its
[tests](../../scripts/evidence/k379/test_change_files.py) use only injected
file operations. The driver accepts `--members 4 --rewrite RUN` or
`--members 6 --rewrite RUN` as a separate workload. Its result covers
the rewrite loop only. A change trial with terms must show an increase
for the group changing leaders and no regression for either group.
A capture without terms records `terms_checked=False`.

On `ebd015db3` plus `c8659e776`, `939d8536c` and `b22a20a7c`, the
discovery commands above passed 130 tests per mode on Darwin arm64,
Python 3.15.2. The old checker accepted a move from term 29 to 28 or
29. Both now fail. Simulated ENOSPC stopped the rewrite at the second
file's sync, after 8 MiB and zero complete cycles. Actual mount behavior
and K379C qualification remain open.

Before mounting, the driver now requests a fresh placement report after
the two transfers. The [management replay](../../scripts/evidence/k379/change_views.py)
checks supplied status and GC responses. The [prefill check](../../scripts/evidence/k379/change_prefill.py)
checks the nonzero pattern and EOF on each of eight original files before
truncation. The [response tests](../../scripts/evidence/k379/test_change_views.py)
and [prefill tests](../../scripts/evidence/k379/test_change_prefill.py) run
under the discovery commands above. At `6e449d202` plus `dc71670bd`,
`282c3ab68` and `4b6c40c17`, all 139 tests passed in each mode on Darwin
arm64 with Python 3.15.2. The old driver accepted a duplicated reporter
despite missing a member. The new driver refused it before mounting.
The receipts are simulated. Live sweeps and placement remain unverified.

Use the [descriptor adapter](../../scripts/evidence/k379/change_io.py)
to fill and check the eight originals. The [receipt replay](../../scripts/evidence/k379/change_replay.py)
requires a complete capture with terms before restoring the files. The
[GC counter parser](../../scripts/evidence/k379/gc_counters.py) enforces
the unsigned 64-bit range in both the mounted driver and the replay.

The discovery commands above include [descriptor tests](../../scripts/evidence/k379/test_change_io.py),
[replay tests](../../scripts/evidence/k379/test_change_replay.py) and
[counter tests](../../scripts/evidence/k379/test_gc_counters.py). On
`660c19e02` plus `88892a898`, `2e1dd7bcd` and `b40457a81`, 153 methods
passed per mode on Darwin arm64 with Python 3.15.2. Both readers previously
credited a pending count of 2^64. Both now reject it. The eight simulated
topology and successor combinations retained the complete capture.
No live placement, physical space return or mounted results are implied.

The [fixture scope](../../scripts/evidence/k379/mounted_step.py)
keeps the file handles until the continuation returns. Its slot numbers
identify acquisitions within the scope. The [capture adapter](../../scripts/evidence/k379/change_capture.py)
records responses from injected callbacks and checks placement before
the simulated move. Structured pending counters also have to fit uint64.
At `ff78c1fb9` with `8f428e45b`, `999f2ef87` and `f9d919d0e`, run
`python3 -B -m unittest discover -s scripts/evidence/k379` and repeat
with `-OB`. On Darwin arm64 with Python 3.15.2 both passed 164 tests.
The [eight simulated cases](../../scripts/evidence/k379/test_change_capture.py) matched replay. These controls cannot
establish continuous attachment or a real change of leadership.

The [change driver](../../scripts/evidence/k379/change_run.py)
brackets the capture and restoration in a single fixture lifetime.
The [driver tests](../../scripts/evidence/k379/test_change_run.py)
retain both incomplete and mismatched images. The separate
[request adapter](../../scripts/evidence/k379/change_requests.py)
distinguishes the current leader from the target.
[Routing tests](../../scripts/evidence/k379/test_change_requests.py)
exercise eight permutations of topology, group and target. The
space sampler rejects a reported byte count above the uint64 range
even after the first apparent return to baseline.

On `9f69712d6` with `47db006c2`, `c4926674d` and `b733973ef`, run
`python3 -B -m unittest discover -s scripts/evidence/k379` and repeat
with `-OB`. Both passed 177 tests on Darwin arm64 with Python 3.15.2.
The driver and request binding were tested separately with doubles.
No real transfer, free-space timing or live gate was measured.

At `77aedc178` plus `ac4672f32`, `ea81bd0eb` and `b98a5fedc`,
the recorded path connects the driver to the request adapter.
Use the integrated `test_change_run.py` with the same discovery commands.
The first combined run rejected five obsolete fixtures with symbolic
endpoints. The corrected fixtures supply host and port, zero-based
Raft IDs and the observed term. The recorded path rejects a simulated
success string or a mismatched term before restoring any file. The
stable sweep separately requires matching opening and closing reporter
sets, leader IDs and terms. Neither snapshot shows what happened
between them. All 183 tests passed in both modes on Darwin arm64
with Python 3.15.2. Live qualification remains outstanding.

At `4bac5ebde`, repeat both discovery commands above. On Darwin arm64
with Python 3.15.2, 215 tests passed in each mode. The driver now
compares endpoint ownership again after restoring the files. The
[closing check](../../scripts/evidence/k379/change_close.py) compares a
supplied final placement with the expected leaders and post-move terms.
Its [tests](../../scripts/evidence/k379/test_change_close.py) include
matching snapshots with the wrong leaders. The [command adapter](../../scripts/evidence/k379/change_command.py)
gives an injected runner at most the smaller of 60 seconds and the
remaining budget. Its [controls](../../scripts/evidence/k379/test_change_command.py)
check argument order and timeout rounding. The helpers were exercised
separately. No service, real transfer or mounted workload ran.

Run `python3 -B -m unittest test_change_run.Run.test_closed_trial` in
`scripts/evidence/k379` to exercise the combined path. The driver calls
the injected command runner again after restoration and the final route
check. It compares that reply with the recorded post-move placement.
The ninth call has a separate deadline. A stale view, late reply,
exception or owner change preserves the eight original records and
fails the trial. The four and six member fixtures use a simulated clock
and both sweep groups. The snapshots cannot establish continuous
ownership or replace the mounted test.

To exercise timed drain polls, run
`python3 -B -m unittest test_change_run.Run.test_drain_schedule` in the
same directory. The injected wait receives each absolute due time.
The driver retains the planned times and observed waits separately from
the command receipts. Waiting uses the original observation budget.
An error on the first wait leaves six completed commands and no second
move. No real waits, mounts or service calls are involved.

Run `python3 -B -m unittest test_change_run.Run.test_scheduled_first_pending`
in the same directory for the combined timing check. A single planned
first sample must show pending histories before any simulated move.
Replay checks its start and every scheduled drain start against the
supplied times, including the suffix after the first zero. An interrupted
initial wait leaves only the opening status and no move.

Run [the placement output comparison](../../scripts/evidence/k379/test_placement_output.py)
from the repository root with
`python3 -B scripts/evidence/k379/test_placement_output.py`.
It compiles the C formatter with inert member replies. Reordered
four and six member reports must preserve IDs, terms and order.
Incomplete or contradictory reports must fail parsing.

The [GC output test](../../scripts/evidence/k379/test_gc_output.py)
and [step-down output test](../../scripts/evidence/k379/test_step_output.py)
compile excerpts of the C management program against the current headers.
Run `python3 -B -m unittest test_gc_output test_step_output` from
`scripts/evidence/k379`. GC replies must identify the assigned node.
The transfer command prints the requested target. Only an independent
placement observation can show which node subsequently led the group.
Neither test contacts a daemon.

K379M and K379M6 require one complete success line naming four and
six members respectively. The mounted driver emits it after checking
the final placement. A missing or incomplete line leaves the group
NOTRUN. Duplicate results or a different member count fail the group.
The candidate runner applies these rules to new attempts and to
combined logs. Older logs without the count cannot establish this
check. The separate K379C requirement still applies. Run
`python3 -B tests/test_candidate_run.py Plan.test_sweep_group_receipt Plan.test_combine_plain_group_outcomes`
from the repository root to exercise direct and combined results.

The final rewrite check compares all eight empty regular files and
both directories to their held descriptors before closing them.
It samples each name separately. A successful sample cannot establish
that a name remained unchanged throughout the run. From
`scripts/evidence/k379`, run
`python3 -B -m unittest test_mounted_step.Calibration test_change_run.Run`.
The latter also checks that a closing timeout preserves the original
exception and both partial output streams.

The [condition wait diagnostic](../../scripts/evidence/k384/cond_probe.c)
checks whether a potential Linux test host can run the synchronization
used by the K384 REPORT test. On a checked-out host use the bounded
commands in the source header with private scratch. Each executable
must print `cond_probe: done` after its worker joins. Compare the
plain, NDEBUG and TSan results, retaining stderr and exit codes.
This diagnostic cannot qualify REPORT or replace the SANT gate.

Check the GC reporter from `scripts/evidence/k379` with
`python3 -B -m unittest test_mounted_step.Poll.test_gc_reporter test_change_capture.Capture.test_gc_reporter`.
The mounted step expects a GC header from assigned ID 1 or 4, even
when their endpoint positions differ. Capture checks a supplied header
before allowing a move. The controls inject replies without a mount.
A wrong reporter on the last poll also invalidates the trial.

The [K379 zero-image check](../../scripts/evidence/k379/zero_image.py)
reads the full extended image and checks identity and EOF. Run
[its injected controls](../../scripts/evidence/k379/test_zero_image.py)
with `python3 -B scripts/evidence/k379/test_zero_image.py`. A short or
failed read cannot establish that old bytes survived extension.

Run [the K383 recovery forwarding test](../../tests/test_k383_recovery_forward.py)
with `python3 -B tests/test_k383_recovery_forward.py`. The stub peer can lose
a reply before or after simulated application. Each case checks request bytes,
event order, counters and the queued rebuild target without starting a server.

Run the [K372 CREATE arrival test](../../scripts/evidence/k372/order.py)
with `python3 -B scripts/evidence/k372/order.py`. It uses in-memory metadata
to compare both arrival orders after a missed probe. The same successful
reply can follow either order. This test does not check mounted visibility.

The [K389 pinned retry regression](../../scripts/evidence/k389/README.md)
runs separately from the normal suite. Exit 1 identifies the two pin-only
republications on the archived source. Exit 2 indicates a control or driver error.

### Darwin checks for K379 and K384 on December 17

At `5aa5c70e5`, the [truncate sweep](../../tests/test_k379_trunc_unhosted.py)
and [REPORT wait](../../tests/test_k171_report_wait.py) harnesses passed
plain, with ASan and UBSan together, and with TSan. Each configuration
ran once on Darwin arm64 with Python 3.15.2 and Apple clang 21.0.0.
Each sweep run printed its PASS line. Each REPORT run printed nine PASS
lines including both K384 cases. There were no sanitizer diagnostics.
Use a clean environment without source overrides or a leak wrapper.

```sh
for t in tests/test_k379_trunc_unhosted.py tests/test_k171_report_wait.py
do
    CC=/usr/bin/cc python3 -B "$t" || exit 1
    CC=/usr/bin/cc EFS_TEST_SANITIZE=1 python3 -B "$t" || exit 1
    CC=/usr/bin/cc EFS_TEST_TSAN=1 python3 -B "$t" || exit 1
done
```

K384 still needs the Linux TSan cases and the full SANT rerun.
K379 still needs mounted evidence for both sizes, including timed
space return, the change of leadership and ten minutes of rewrites.

### PUT regression coverage in the sanitizer catalogues

On Darwin arm64 with Apple clang 21 and Python 3.15.2, the integration
tree at `829153028` failed `python3 -B tests/test_make_test_recipe.py`
because the pool submission test had no recipe. Both default sanitizer
catalogues also failed selection before execution. The scheduler expected
144 ASan and 133 TSan entries, missing two additions in each count.
The updated 148 and 137 entries retain every command from devel
`484e8f5fd` in order. The four additions per mode cover statfs refresh
order, unhosted stage hints, parallel PUT replies and pool submission.
Run `python3 -B tests/test_sanitizer_run.py` for the catalogue and scheduler
checks. The four entries passed individually with each mode's environment
from `entry_command`. The PUT reply test now consumes the sanitizer flags.
The pool and rolling flush tests share a source override. Unset
`K257_WRITE_SOURCE` for G, SANA and SANT. Confirm the guard with
`python3 -B tests/test_candidate_run.py Plan.test_client_source_preflight`.
The full Linux candidate gates remain outstanding.

### Check candidate input selection

Run `python3 -B tests/test_candidate_run.py Plan.test_write_source_preflight`.
The ten source selectors in this check affect 18 combinations of harness
group and nonempty override. On `319e56ccf` the new test reported 59
failures across the mixed, empty and single settings. The corrected guard
checks only scheduled consumers. In particular, G interprets an empty
`EFS_WRITE_SOURCE` as a path and rejects it. The sanitizer consumers
use the candidate for that empty value. Both `K171_WRITE_SOURCE` and
`EFS_K171_WRITE_SOURCE` are independent path overrides. These checks
use inert fixtures. They do not supply a Linux sanitizer verdict.

## Testing across hosts

**Set the store root first.** Every test that starts a daemon puts its backing
store under `EFS_STORE_ROOT`, an existing writable run directory on the host's
data volume: `/data1/efs/runs/<run>`, or `/data1/NN` on a numbered slot. The
[check](../../tests/store_root.py) refuses an unset variable, any other path,
tmpfs and NFS, and names the path it refused. Work directories and FUSE mount
points stay under `TMPDIR`, so keep `TMPDIR` where the host allows FUSE mounts.
Remove the run directory when the run ends.

```sh
mkdir /data1/efs/runs/$RUN
mkdir -p $HOME/tmp-$RUN
EFS_STORE_ROOT=/data1/efs/runs/$RUN TMPDIR=$HOME/tmp-$RUN make test
```

Choose the host layout by what the test must demonstrate.

| What you need to demonstrate | How to run it |
| --- | --- |
| One EFS cluster serves clients across a network | Run the [qualification driver](../../scripts/qualify.py) from a controller that can reach each participating host. Select the gates for the behavior under test. Describe the real server endpoints, client mounts, pinned build, TCP or RDMA transport and private fixture in the cluster JSON. See the [driver interface](../status/2026-10/stage2-qualify-driver-20261024.md#interface). |
| A second client sees an operation performed by the first | Select `posix-2client` on two independent mounts of the same export. On separate hosts both mounts need the **same pathname**. Select `--allow remount` to cleanly remount client B before the peer suite. See the existing-cluster example below. |
| Independent builds or test jobs pass on their assigned hosts | Ship the same pinned tree to each host and keep each job’s results separately. The [wave gate runbook](test-hosts.md#the-wave-gate) documents the supported host assignments, launch command and result files. These jobs exercise each host independently. |

**Plan a shared-cluster run.** From the repository root, set `CLUSTER` to a
description of the actual deployment and `OUT` to a fresh directory outside Git.
For example, to inspect the build-identity and single-mount core POSIX gates:

```sh
python3 scripts/qualify.py list
python3 scripts/qualify.py run --cluster "$CLUSTER" --gates identity,posix-core --out "$OUT" --plan
```

Inspect the recorded commands and target hosts before execution. For the live
run, use a new output directory and omit `--plan`. A valid preview records NOTRUN and exits 3. A missing prerequisite stays NOTRUN with
its reason. A gate that cannot construct its commands records FAIL with the error and
the driver exits 1; inspect its partial command list in `gates/<gate>/result.json`. Add only the permissions the selected steps require, such as
`--allow remount` for a client remount or `--allow turnover` for a leader change.

The [default matrix](../../scripts/qualify_matrix.json) contains loopback
topologies. For a distinct-host example, see the [ORCD TCP/RDMA runbook](../status/2026-11/batch-d-distinct-host-20261109.md#reproduction)
and its [four-member RDMA description](../../scripts/evidence/task-ey/fcstor-4x1-rdma.json).
That example uses `private_cluster`, which gives the driver ownership of
startup and teardown, including removal of its private roots. That root, and
`--work` of a `--loopback` run, must be under `/data1/efs/runs/<run>` or
`/data1/NN`; the driver refuses other paths. Mounts go under the same root, or under
`private_cluster.mount_root` (`/tmp/efs/mounts/<run>` on a fcstor client host, D117). Omit that block
when describing an existing cluster that must stay running. Use the actual
deployment’s endpoints, paths and build identity.

**Two client hosts on an existing cluster.** With two test mounts listed in the
cluster description, preview this gate alone:

```sh
python3 scripts/qualify.py run --cluster "$CLUSTER" --gates posix-2client \
    --allow remount --out "$OUT" --plan
```

Inspect `$OUT/gates/posix-2client/result.json`. The command list should show
`prepare` on A, `client-stop` and `client-start` on B, then `suite` on the
controller with `--remote` naming both clients. Preparation and the suite use
the same run-specific directory. On execution only B’s test mount is remounted;
the servers and A’s mount keep running.

To run the [suite directly](../../tests/posix/posix_2client.py), set `MOUNT`
to the common mount pathname and use the same fresh `PARENT` for both commands.

1. On client A, run `python3 tests/posix/posix_2client.py --prepare "$MOUNT" --parent "$PARENT"`.
2. Cleanly remount client B’s test mount and verify that `$MOUNT/$PARENT` is visible there.
3. On the controller, use SSH host aliases that reach both clients, or replace
   `--ssh ssh` with the deployment’s SSH wrapper. Choose a fresh results file.
   Supply `--remote-script-a` and `--remote-script-b` if their absolute suite paths
   differ from the controller’s. Both mounts remain up while the cases run.

   ```sh
   python3 tests/posix/posix_2client.py --remote "$CLIENT_A" "$CLIENT_B" \
       --ssh ssh --mnt "$MOUNT" --parent "$PARENT" --results "$RESULTS"
   ```

## Linux build prerequisites

Test hosts, the shipped-tree workflow and the wave gate: [Test hosts and the wave gate](test-hosts.md).

Use a C compiler, GNU make, pkg-config, libibverbs development headers/library,
and **libfuse 3.18.3, exactly** (`scripts/deps/libfuse.version`), the host's private
build in `/data1/efs/libfuse/3.18.3` (fcstor: `~/efs/libfuse/3.18.3`) made once by
`scripts/deploy-libfuse.sh` (git and internet access to github.com; see
[the one libfuse](libfuse.md)). `./efs-fuse --version` prints the libfuse it loads.
FUSE runtime support also needs an accessible `/dev/fuse` and `fusermount3`.

The system fuse3 is never used, whatever its version: an empty
`EFS_FUSE_PREFIX=` fails the build, and so does a prefix whose `fuse3.pc` is
absent or names another version. Do not remove worker bounds or add an
old-FUSE fallback. Use the host's fixed directory, or set `EFS_FUSE_PREFIX` to
another private prefix holding that version. The Makefile derives compile, link
and runtime paths from it; do not require a separate manual `PKG_CONFIG_PATH`
override. See the [build workflow](test-hosts.md).
No system library needs to be replaced for a private test.
The K236 client also requires negotiated parallel directory operations; older
libraries that omit `PARALLEL_DIROPS` can serialize sibling lookups behind a
parked recall. The [historical K236 checks](../testing/k236-delegation-20261202.md)
used 3.17.4; current builds use the pinned version above.

`make test-all` still reports separate host limits, such as a missing RDMA
device or `valgrind/memcheck.h`; successful compilation does not qualify
those missing runtime checks. [fstor007 Task M](../status/2026-10/gate-fstor007-20261027.md)
records that dated host's prerequisites and gate results, not current fleet availability.

## Memcheck and sanitizer host packages

For the distribution GCC on **RHEL/Rocky 9, RHEL/Rocky 10 and Fedora**, the
package names are:

| Gate | Packages needed in addition to the Linux build prerequisites |
| --- | --- |
| `make leak-check` | `gcc`, `make`, `glibc-devel`, `valgrind`; the gate rebuilds its baseline-ISA C binaries and checks actual Memcheck reports |
| `tests/test_rdma_memcheck.py` | `gcc`, `glibc-devel`, **both `valgrind` and `valgrind-devel`**; the latter supplies `valgrind/memcheck.h` |
| `make asan-check` | `gcc`, `make`, `glibc-devel`, `libasan`, `libubsan`; GCC's Linux libasan also supplies LeakSanitizer support |
| `make tsan-check` | `gcc`, `make`, `glibc-devel`, `libtsan` on a supported architecture |

These are prerequisite names, not an instruction to install or change a host.
Keep runtime packages matched to the compiler selected by `CC`; a separately
selected GCC Toolset/Clang needs its own matching runtimes, not an assumed system
library. Optional system debuginfo improves stacks but does not replace a gate.
Package presence alone does not prove that a runtime starts or that the full
sanitizer/leak suite passed. The gates' compile-and-run probes are authoritative;
ptrace restrictions, unsupported address layouts and missing hardware remain
explicit coverage limits. Do not disable a detector to make its test pass.

Verify without changing packages:

```sh
rpm -q gcc glibc-devel libasan libubsan libtsan valgrind valgrind-devel
rpm -qf /usr/include/valgrind/memcheck.h
cc -print-file-name=libasan.so
cc -print-file-name=libubsan.so
cc -print-file-name=libtsan.so
cat /proc/sys/kernel/yama/ptrace_scope
```

The header package is listed by [Fedora](https://packages.fedoraproject.org/pkgs/valgrind/valgrind-devel/)
and the [Rocky 9](https://download.rockylinux.org/vault/rocky/9.7/AppStream/x86_64/os/Packages/v/)
and [Rocky 10](https://download.rockylinux.org/pub/rocky/10/AppStream/x86_64/os/Packages/v/)
repositories. GCC runtime package roles are documented for
[libasan](https://packages.fedoraproject.org/pkgs/gcc/libasan/),
[libubsan](https://packages.fedoraproject.org/pkgs/gcc/libubsan/) and
[libtsan](https://packages.fedoraproject.org/pkgs/gcc/libtsan/).
The [Task W inventory](../status/2026-10/gate-notrun-cleanup-20261028.md) records actual
host versions and missing packages; it does not assert cross-distribution runtime
qualification. No package was installed as part of that inventory.

### External cluster-script test fixture

`tests/test_cluster_stop.py` copies six actual cluster stop/remount scripts into
an isolated fixture and replaces VM/SSH transports with mocks. It cannot stop a
live cluster. The prerequisite is a committed export of `cluster.sh`, `ct-up.sh`,
`gw-up.sh`, `lib/client-stop.sh`, `lib/client-user.sh`, and `lib/transfer.sh`
from the separate cluster repository. The test reads `~/git/cluster` by default,
or the existing `EFS_CLUSTER_SCRIPTS` path override. An explicitly configured
missing path fails; absence of the default prerequisite remains a visible NOTRUN.
Do not change the external repository to satisfy the test.

Task W provisions just those six committed scripts on intel2, with origin and
hashes; it does not copy real deployment configuration or credentials. This is a
test dependency, not another EFS deployment. Future gates use the same default
path. Keep its recorded revision current when the external scripts change.

### Fault-linked follower-bound subcase

The normal `tests/test_follower_bound` runs its simulated follower/leader cases.
The real LSM stalled-compactor arm runs separately in `make test-long` as
`tests/faults/test_follower_bound --stalled-compactor`. It is built with
`EFS_FAULTS=1` and the fault-enabled KV object overrides, so the compactor really
parks. The normal binary refuses that argument rather than pretending to run it.
The fault test asserts memory/lag bounds, observed apply deferral, continued
healthy-quorum commits and complete follower catch-up after release. A command
and budget row keep this arm in the full code gate; no product setting changes.

### Developer graph validation

`make code-graph-check` performs the canonical graph rebuild and runs
`tests/test_code_graph.py`. Rebuilding needs the pinned graphify environment; the scope test needs a real
Git index. An archived snapshot alone cannot supply that tracked-scope proof.
It is explicitly outside the archived-source runtime gate, like the
documentation gate; it is not reported as missing product/hardware coverage.
See [the graph workflow](../../tools/graphify/README.md). Its exclusion is named
and checked in `tests/test_make_test_recipe.py`, rather than leaving an unwired
test to break all runtime-gate recipe checks.

## `make test`, `make test-long` and `make test-all`

The code tests come in two groups, so that the everyday suite stays fast:

| Target | What runs | Typical time (8-core host) | When |
| --- | --- | --- | --- |
| `make test` | Fast, CPU-bound unit tests; each command well under a second | about 45 s | Every edit |
| `make test-long` | Tests that wait on real deadlines, start daemons or processes, inject faults, or carry heavy workloads (1 s or more each) | target 1,100 s at `EFS_TEST_JOBS=8` (W160/D44) | Before merging and in gates |
| `make test-all` | Both | target 1,100 s at `EFS_TEST_JOBS=8` | Gates, release checks, `make check` |

A new test goes into `test` only if it is CPU-bound and finishes in well
under a second; anything slower goes into `test-long`.
`tests/test_make_test_recipe.py` checks that `test-all` runs every unit
binary and Python test, and that no command runs in both groups.
To compare two `make -i test` or `test-long` logs (stdout and stderr
together), use `scripts/test_compare.py BASE.log HEAD.log --host NAME`; never
judge them by `make -i`'s own exit status or a grep for FAIL (the script reads
each command's `Error N (ignored)` line). It lists per arm every test that
did not pass and the difference, marks the rows of
`tests/known_env_failures.tsv` as KNOWN, and exits 1 on anything new in HEAD.
It also reads the gate runner's `summary.txt`, which names only failed and
NOTRUN commands, so a passing command's FAIL lines are not checked there. A
log with no test in it is an error (exit 2). Tests in one make log only are
listed as ADDED or REMOVED and explain the difference in counts; it exits 1 when
counts differ without names, or when HEAD lacks BASE's last test (a cut log).
`scripts/make_test_summary.sh` runs `test-all` by default; set
`EFS_TEST_TARGET=test` or `test-long` to run one group. It writes
`timings.tsv`, slowest first, to keep the split honest. With
`EFS_TEST_JOBS=8` it runs tests in a bounded pool, each with its own
`TMPDIR`. Tests that use real processes, shutdown, RDMA, timing,
sanitizers or benchmarks, and three that write hundreds of MiB within
seconds, run after the pool, one at a time with one exception: the runner's
`LANE` pattern (`read_proof_shutdown`, `opid_admission`) runs as its own
series beside the series of its `BESIDE` allow list, after every other such
command has finished. A command joins either list only with measured evidence
([gate budget and load](../status/2026-11/gate-budget-20261129.md)).

Before the full code runner schedules a command marked `store-scratch` in the
catalog, it runs the [store scratch probe](../../scripts/probe_store_scratch.py)
once as the test user under the effective `TMPDIR`. It creates a private marker,
fsyncs it, renames it, and fsyncs the physical parent directories through
`/`, as a fresh store requires. `store-scratch.log` records the scratch path
and any rejected operation, path and errno. A refusal leaves each dependent
command NOTRUN and the run INCOMPLETE unless another failure takes precedence.
Unmarked commands still run. A successful probe leaves all test verdicts and
deadlines in effect. The probe covers this scratch-backed store prerequisite;
other storage paths and mounted suites need checks on their own fixtures.

Scratch goes through one helper (Task DI). C code in `src/` builds every
scratch path with `efs_tmp_path()` from `include/efs/tmpdir.h` (`$TMPDIR`
when set and nonempty, else `/tmp`). That covers perf and strace defaults
and the efs-fuse stop-control endpoint `efs-control-<hash>.sock` with its
`.stop` record. C tests use `efs_test_path()` and
`efs_test_mkdtemp`/`efs_test_mkstemp`/`efs_test_own` from
`tests/test_tmpdir.h`, which wrap the same helper and remove what they made
when the test exits 0. Python uses `tempfile` without `dir='/tmp'`, and shell
uses `${TMPDIR:-/tmp}`. `tests/test_tmpdir_hygiene.py` fails on a
`"/tmp/efs..."` literal in any `src/` or `tests/` C file and on `dir='/tmp'`
in any Python under `tests/` or `scripts/`. efs-fuse removes its `.stop`
record at exit unless a stop tool sent DRAIN or FORCE and still waits for the
verdict; `scripts/client_processes.py retire` then removes the record after
reading it. A mount and every tool that reaches its endpoint (`efs-fuse
--stop`/`--resume`, `client.sh stop`, `client_processes.py`, and efs-mgmt's
SETTINGS page) must therefore share `TMPDIR`; a mismatch fails closed with "no
control endpoint". A `TMPDIR` longer than 73 characters cannot hold the
endpoint in `sun_path`, so efs-fuse refuses to mount.

`tests/budgets.tsv` is also the test catalogue (W171): every `test` and
`test-long` command has a row with its target, a subsystem (a source directory
plus an optional component, such as `server/raft_host.read_index`) and a
purpose, and `tests/test_make_test_recipe.py` fails on a missing or
inconsistent row. A test that reads or links more than one component carries
every tag, comma-separated (`client/write,client/efs_fuse.release`).
`python3 scripts/tests_for.py SUBSYSTEM` prints the commands of a subsystem
and its dotted components, each once; a real component (a `src/` file or
directory) with no row of its own gets its parent's rows with a note on
stderr, a function prefix that the catalogue's `# prefixes` line declares
(`server/raft_host.publish`) with no rows lists nothing (exit 1), and a name
that is neither a tag, a declared prefix nor a source file is refused (exit
2); add `--run` to run them after `make all`.

The catalogue row is the whole binary. Inside the large sequence binaries
(`test_meta_apply`, `test_raft`, `test_sim`, `test_kv_lsm`, `test_session`,
`test_txn`, `test_raft_store`) `--list` prints the case names, one per line,
and arguments select cases: with none every case runs, otherwise a case runs
when some argument is a substring of its name, in the file's order
(`./tests/test_meta_apply test_publish` runs `test_publish` and
`test_publish_stale_then_retry`). An argument that matches no case exits 2,
so a misspelling is not a silent pass. `test_wb_interface`, `test_open_interface` and `test_find_res_interface` take the same arguments.

Every `test-long` command has a row in `tests/budgets.tsv` (W160): the
seconds it may take at `EFS_TEST_JOBS=8` on an 8-CPU host, the pool slots
it occupies and, above the per-command bound, why. Slots weigh disk use,
not CPU (the daemon tests use 0.15–0.3 CPU each, but their stores fsync on
one disk, so eight at once only slow each other down and fail on
deadlines): 6 for a test with a latency bound that needs a quiet disk
(report step-down), 3 for one whose driver fsyncs for most of its run (B
growth, stop progress; at most two overlap), 2 for a daemon test
that writes a moderate set, 1 for one that mostly waits on daemon timers
or is CPU-bound. The pool starts the commands with the most slots first,
then the largest budgets, and admits a command only while its slots are
free, skipping to the next that fits. A command that runs past its budget
is listed `OVERBUDGET` in `summary.txt` (the verdict does not change). `tests/test_make_test_recipe.py` requires a row for
every `test-long` command, a reason for a budget above 300 s, and keeps
the gate the budgets add up to (the pool's schedule plus the exclusive
commands) under the gate bound (1,750 s since Oct 31, [budget re-measure](../status/2026-10/budget-remeasure-20261030.md)).
A new test adds a row from its measured 8-job time; a test that grows past its
budget gets its cause fixed, in the product or in the harness logic, never a
larger budget, a wider timeout or a sleep, and the bound does not rise
([developing.md §4](developing.md#4-never-without-asking)). Measured on nuc (8 CPUs, one
NVMe, October 25; docs/status/2026-10/gate-speed-20261025.md): see that page for
the serial and 8-job times before and after the budgets.

Verdicts must be identical in serial and pooled runs. A test that fails
only in the pool needs investigation: a genuine timing/resource requirement
may justify the runner's `EXCLUSIVE` pattern or more slots, with measured
evidence. A product race or shared-state defect must be fixed, not hidden by
serialization. Keep the failed run; do not retry it into PASS.

Together they run the suites listed in the current Makefile, including the
simulator, metadata/session/transaction, store, buffer, publication and
writeback gates. The list evolves; use `TEST_BINS` and the `test` and
`test-long` targets rather than this guide as a fixed suite inventory. Focused protocol tests
exercise logical behavior; public callbacks, real storage and RDMA require
their own acceptance gates. [Verification](verification.md) distinguishes
simulation, process restart and hardware power loss.

The wave-17 [three-run refit](../status/2026-10/gate-budgets-refit-20261026.md)
measured 729/723/725 s on quiet eight-CPU intel1; its 1,025 s fitted model
keeps D44's 1,100 s target and 1,650 s budget bound. These are host-specific
measurements, not a guarantee for shared disks or a new acceptance threshold.
K22 snapshot import, K22 leader admission and W130/W165 recovery are all in
`make test-long`; the temporary `make test-w130` target was removed in wave
16. The separate four-hour churn gate remains outside `test-all`.

The summary runner returns 0 only for PASS, 1 for FAIL and 3 for INCOMPLETE
(no failures but one or more NOTRUN/SKIP markers). Read the per-command
reasons: missing prerequisites and unsupported cases are not successful
execution. A test process exiting zero alone does not erase its coverage
markers. `make test-all` by itself is not the whole alpha release matrix.

Everything must be green. There is no accepted-failure list.
`make check` runs `test-all`, `docs-check` and `leak-check`, and fails if
any of them fails.

## `make leak-check`

A Valgrind memcheck leak gate for unit binaries (K26). It works where
LeakSanitizer cannot: LSan needs ptrace and aborts on hosts with
`kernel.yama.ptrace_scope` 2, such as the ORCD build nodes. There the
ASan-linked tests run with `ASAN_OPTIONS=detect_leaks=0`, and this gate
does the leak check instead.

- **Output.** One `PASS <name>` or `FAIL <name>: <reason>` line per binary,
  then `VERDICT: PASS|FAIL`. A FAIL prints the first definite-loss stack.
- **Exit status.** 0 PASS; 1 on any definite leak, memory error, test
  failure, timeout or missing memcheck report; 3 with
  `NOTRUN: valgrind missing` when valgrind is absent. Never 0 without a
  complete report for every binary.
- **List.** The four tests that relied on ASan for leaks
  (`test_readindex_pair`, `test_raft_ack_window`, `test_host_outbox`,
  `test_stage_evict_lru`), plus the binaries that own the long-lived heap
  structures of the metadata path: KV (`test_kv`, `kv_lsm`,
  `kv_insertion_buffer`, `kv_snapshot_tail`, `kv_seg_index`,
  `kv_seg_bloom`, `kv_block_hash`, `kv_reader_gate`), Raft (`test_raft`,
  `raft_store`, `follower_bound`, `meta_apply`), store
  (`store_overwrite`, `store_durability`, `store_gc`, `reclaim`) and
  `txn`, `txn_resolve_faults`, `txn_retire`, `session`, `lock`. F1 (Oct 25)
  added the unit binaries of the Oct 23–25 product code: `kv_lsm_concurrent`
  (W126 readers, writer and peeks), `membership` (K33 record and discovery
  datagrams), `member_view`, `data_commit`, `put_ticket`, `put_orphan`,
  `put_orphan_server`, `append_receipt`, `frag_record`, `small_segment`,
  `packed_segment`, `pack_ledger_recovery`, `retained_namespace_audit`, and
  the Python harnesses `test_put_ticket_batch.py` (K32), `test_w155_receipt_table.py`
  and `test_session_revoke_parallel.py` (E2), which take `EFS_LEAK_WRAP`
  through `tests/sanitize_env.py`. The K36 recovery thread and the K37
  rebuild run only inside efsd: their leak check is the LeakSanitizer half of
  `make asan-check` below. Client, wire and daemon leaks on a node belong to
  `tests/run_tests.sh leaks` (`tests/valgrind_leaks.sh`).
- **Own build.** The gate copies the sources into its scratch directory
  and builds the listed binaries with a baseline `-march`. On the efs VMs
  `-march=native` emits LRCPC2 instructions that valgrind 3.26 cannot
  decode. Your build tree is not modified.
- **Verdict source.** The tested process's own memcheck report, not
  `--error-exitcode`. Memcheck would also apply that code to forked
  crash-simulation children, which `_exit` holding state on purpose.
  Forked children are therefore not leak-checked.
- **Python-driven tests** honour `EFS_LEAK_WRAP`: the gate sets it to the
  memcheck command, and the test runs its plain positive binary under it
  and skips its ASan build.
- **Suppressions.** `tests/leak_check.supp` holds third-party noise only,
  never a stack whose allocating frame is efs code. It is empty: only
  "possibly lost" libnl constructor blocks appeared, and those do not fail
  the gate.
- **Knobs.** `EFS_LEAK_ONLY="kv raft"` selects entries,
  `EFS_LEAK_TIMEOUT` sets the per-binary timeout (default 1800 s), and
  `EFS_VALGRIND` names the valgrind binary.
- **Runtime.** About 6 minutes on efs2 (4 vCPU aarch64): 24 s build and
  316 s of runs, of which `test_txn_retire` takes 203 s
  ([evidence](../status/2026-10/k26-leak-gate-20261022.md)). That is short
  enough for `make check`.
- **Self-test.** `tests/test_leak_gate.py` runs under `make test`. A
  leaking fixture must FAIL, a clean one PASS, valgrind absent NOTRUN
  exit 3, and a run without a report must not pass.

## `make tsan-check` and `make asan-check`

When SANA is scheduled, also unset `LSAN_OPTIONS`. The sanitizer
runner inherits it separately from the ASan options. Test the candidate
preflight without running a sanitizer with
`python3 -B tests/test_candidate_run.py Plan.test_candidate_sanitizer_runtime_options`.

Scoring a new or combined sanitizer result requires one complete
supervisor PASS line with zero failures and the expected count
(148 for SANA, 137 for SANT). A missing or truncated result leaves
the group NOTRUN. A duplicate or conflicting count fails it. Check
both scoring paths and count agreement with the supervisor using
`python3 -B tests/test_candidate_run.py Plan.test_sanitizer_completion Plan.test_combine_plain_group_outcomes`.
These controls use synthetic logs. Only a full run tests the candidate.

The candidate runner selects rows matching `--groups SANT`, then requests every
group those rows need. K049 and K084 require SANA and SANT. K384 requires
K384C and SANT, so the same selection also launches K384C. Its current
placeholder always fails, which fails K384 even if both sanitizers pass.

The separate [K384 Linux TSan check](../../scripts/evidence/k384/report_gate.py)
covers one REPORT entry. It requires a frozen candidate tree, system GCC
and dynamic TSan. Export `EFS_GIT_ID` as the full 40-character lowercase
commit ID used for the archive. Verify the archive separately. The ID
check validates its format only. From the frozen tree root, pass a new external evidence directory
to `python3 -I -B scripts/evidence/k384/report_gate.py --out NEW_EVIDENCE_DIR`.
Retain the source and binary hashes, command records, diagnostics and output.
Run `python3 -B scripts/evidence/k384/test_report_gate.py` for the
[offline controls](../../scripts/evidence/k384/test_report_gate.py).
At `610e149c6` on Darwin arm64 with Python 3.15.2, four test methods
passed using doubles. The actual entry refused this platform. Linux TSan,
the full SANT suite and K384C remain outstanding.
K049 and K084 keep their own verdicts. A missing or skipped requirement
leaves a row `NOTRUN` unless another requirement failed.

The F1 concurrency and memory gates (`tests/sanitizer_check.sh tsan|asan`,
Oct 25). Each copies the sources into its scratch directory, builds the whole
tree (`make test-bins`) with the sanitizer in `EXTRA_DEFS` and `LDFLAGS`, and
runs a bounded list from that tree: unit binaries, the Python-driven C
harnesses, and the daemon tests, whose efsd, efs-mgmt and efs-fuse are then
the sanitized binaries. `make sanitize-check` runs both.

- **Output and exit.** One `PASS <name>` or `FAIL <name>: <reason>` line
  per entry (`<n> ThreadSanitizer reports`, `<n> AddressSanitizer errors`,
  `<n> LeakSanitizer reports`, `<n> UBSan errors`, `test rc=<n>`,
  `timeout`), the first report of a failed entry, then `VERDICT: PASS|FAIL`.
  Exit 0 PASS, 1 FAIL, 3 `NOTRUN: <mode> runtime missing` when the compiler
  cannot build and run a sanitized threaded program (no libtsan/libasan),
  2 on usage. An empty selection FAILs.
- **Verdict source.** Every sanitized process writes its reports through
  `log_path` into `<name>.tsan.<pid>` / `<name>.asan.<pid>` /
  `<name>.ubsan.<pid>`, so a report inside a daemon that a harness started
  counts too, and a daemon's own log cannot hide it; a harness binary that
  prints to stderr is read from `<name>.out` as well. TSan runs with
  `halt_on_error=0` so one entry shows all its races, `die_after_fork=0`
  (the unit tests fork crash-simulation children that open a store) and
  `detect_deadlocks=0`: libtsan's lock-order detector aborts when a thread
  holds more than 64 mutexes (the efs-fuse metadata fetch holds every
  inode lock stripe) and that abort self-deadlocks, so the tsan gate
  reports data races, not lock-order inversions. UBSan with
  `halt_on_error=1`.
- **tsan list.** KV (`test_kv_lsm_concurrent 4`, `kv_lsm`, `kv_reader_gate`),
  `raft_store`, `reclaim`, `query_disk_io`, `query_delta`, the client data
  commit, the member view, the FUSE write-back pool (`test_wb_interface`) and open-reference table (`test_open_interface`) and `.find` result cache (`test_find_res_interface`), the W138 harnesses (`test_apply_ring.py`,
  `test_session_latch_tsan.py`), the E2 parallel revoke, the W155 receipt
  table and the K32 ticket batch on the TSan `libefs.a`, and the daemons:
  `test_k36_recovery.py` (recovery thread), `test_k36_segment_recovery.py`,
  `test_k110_barrier_history.py` (barrier history across SIGKILL restarts),
  `test_k37_segment_rebuild.py` (audit and rebuild), a 60 s
  `test_d4_progress.py` (client read and write paths through efs-fuse) and
  `test_k38_swept_hint_live.py` (the K38 STALE replay through efs-fuse) and
  `test_k88_chunk_hints_live.py` (per-chunk K88 CAS hints, library writer).
- **asan list.** The four tests that always built an ASan binary, every
  harness with a sanitizer switch (`EFS_TEST_SANITIZE=1`, `EFS_SANITIZE=1`,
  `--sanitize`), the parsers and decoders (`membership`: K33 record and
  discovery datagrams; `member_view`, `frag_record`, `small_segment`,
  `packed_segment`, `packed_reader`, `pack_ledger`, `pack_ledger_recovery`,
  `append_receipt`, `put_ticket`, `put_orphan`, `put_orphan_server`,
  `data_commit`, `retained_namespace_audit`, `wire`, `kv_lsm`, `raft`), and
  the daemons: `test_env_removed.py` (the A6 removed-settings refusal),
  the K36 and K37 tests (recovery scan pages, segment audit) and the short
  D4 load. LeakSanitizer is on (Linux; it needs `ptrace_scope` < 2), so a
  clean daemon exit is leak-checked too.
- **Baseline ISA for asan.** As the leak gate: with `-march=native` on an
  AVX-512 host gcc emits 64-byte-aligned vector stack accesses (BLAKE3),
  which ASan's fake stack (`detect_stack_use_after_return`) does not give,
  and every hashing binary died with SEGV. `EFS_SAN_ARCH` overrides.
- **Harness switches.** `tests/sanitize_env.py` gives a Python harness its
  compile flags (`EFS_TEST_TSAN=1`, `EFS_TEST_SANITIZE=1`), the memcheck
  wrapper (`EFS_LEAK_WRAP`) and a scaled timeout. A harness that links
  `libefs.a` must use them: the gate's tree is built with the sanitizer.
- **Knobs.** `EFS_SAN_ONLY="kv_lsm raft_store"` selects entries,
  `EFS_SAN_TIMEOUT` (default 3600 s), `EFS_SAN_LOGDIR` keeps reports and
  the build (kept on FAIL, deleted on PASS), `EFS_SAN_BUILD` names a tree
  already built with the mode's flags for reruns, `EFS_SAN_JOBS` the build
  parallelism.
- **Self-test.** `tests/test_sanitizer_gate.py` runs under `make test`: a
  racy fixture FAILs tsan with its report shown, a heap overflow, a signed
  overflow and (where LSan runs) a leak FAIL asan, a clean threaded fixture
  PASSes, a failing test FAILs without a report, a missing runtime is
  NOTRUN exit 3, and `VAR=value` prefixes and `.py` entries work.
- **Not in `make check`.** The daemon entries make each mode take tens of
  minutes; `make check` keeps `leak-check`. F1 runs all three
  ([evidence](../status/2026-10/f1-memory-concurrency-gates-20261025.md)).
- **RSS plateau (F1, fixed working set).** `tests/test_d4_plateau.py`
  (`make test-long`: a 75 s load, then the 150 s drain bound) runs the D4 loopback cluster with
  `scripts/d4_progress.py --working-set`: every writer creates its files
  before the timed load starts (every eighth 192–512 KiB, never packed; the rest 1 B–8 KiB, packed)
  and then only overwrites (`O_TRUNC`), truncates and rewrites, or rewrites
  in place a random one with a new version, while the foreground rewrites a
  ring of 1 MiB files (`--fg-set`); nothing is unlinked or created after
  that, so created == live == threads × set is asserted (no net creation).
  The driver samples every efs-fuse and efsd RSS once a second and
  `scripts/rss_plateau.py` gives the verdict per process: PLATEAU when the
  least-squares slope over the last third of the load, times its span, is
  at most 5 % of the peak. The table is
  printed on every run and enforced from a 600 s load (`EFS_D4_PLATEAU=1`
  forces it); every node's stored data (`efs-mgmt gc-status`
  data_usage_bytes) must stay bounded under the same switch: the last
  third's peak at most 25 % above the peak before it (reclaim works in
  batches, a sawtooth a slope misreads); and on every run the orphan
  ledger's abandoned uploads after the load must stay at most 5 % of the
  rewrites (an abandoned upload is collectable only when its mount's
  session ends). The F1 measurement is
  `EFS_D4_LOAD_S=3600 EFS_D4_SET=256 EFS_D4_QUOTA=8G python3 tests/test_d4_plateau.py`
  ([evidence](../status/2026-10/f1-followups-20261025.md); drain within the default
  150 s since the duplicate-candidate fix, [evidence](../status/2026-10/d4-pack-drain-20261025.md)).
- **Pack duplicate candidate (D4).** `tests/test_pack_dup_candidate.py`
  rewrites small files in place across a pack-epoch boundary inside the
  minimum age, so each has two candidate entries, and requires the backlog
  to reach 0 within 20 s of the files becoming quiet (rewritten every 2 s across the boundary, minimum age 10 s).

## Alpha 1.0 low-cache POSIX gate

**Required C7. Live verdict NOTRUN.** Run on an authorized quiet Linux
host with FUSE, a normal build, a root orchestrator, an existing non-root
account and local scratch. The command creates and closes its own clusters.
Evidence should go under the host's evidence directory, outside Git and
outside the scratch tree. Choose fresh paths with traversable ancestors
for the non-root account.

```bash
revision=$(git rev-parse HEAD)
make -j8 EFS_GIT_ID="$revision" EFS_GIT_DESCRIBE="$revision" efsd efs-fuse efs-mgmt
sudo python3 scripts/qualify.py low-cache-posix --candidate "$revision" \
  --as-user TEST_USER --work /tmp/efs-posix-cache-RUN-ID \
  --out /data1/efs/evidence/posix-cache-RUN-ID
```

The separate privileged-suite reproduction from the first qualification
is retained at [scripts/evidence/amd-root-posix/run.sh](../../scripts/evidence/amd-root-posix/run.sh).

The launcher is [the qualification subcommand](../../scripts/qualify.py),
which calls [the standalone gate](../../tests/live/posix_low_cache.py).
Use the approved root launcher on hosts that provide root through a
different command. This subcommand is opt-in and separate from
`make test` and already-running cluster qualification. Use an owned
service or equivalent supervisor for the complete command. No
fault switches or profiling build are needed. The scratch directory and
failure fixtures remain for review.

| Profile | Client metadata target | Data reclaim target | Hard / drain / read body budgets |
| --- | ---: | ---: | ---: |
| default | 256 MiB | 128 MiB | 256 / 64 / 64 MiB |
| metadata-low | 16 MiB | 128 MiB | 256 / 64 / 64 MiB |
| buffers-low | 256 MiB | 1 MiB | 32 / 32 / 32 MiB |
| combined-low | 16 MiB | 1 MiB | 32 / 32 / 32 MiB |

`EFS_CLIENT_META_MB=16` is the supported floor of the staging eviction
target. `EFS_DCACHE_BYTES=1048576` is a **soft reclaim target**, not a memory
cap. The hard, drain and read allocation budgets each have a 32 MiB slab
floor on this build. Linux cgroup fitting can lower effective budget values
or refuse allocation; such a result does not prove these requested
profiles. The launcher clears inherited EFS switches before starting a
member or mount, then supplies only the profile and existing trace switches
to each of 14 mount lifetimes per profile, including the root and remount clients.
Effective settings after initialization and before clean unmount are read
with `efs-mgmt settings --mount`. Both readings must agree and identify the
same mount ID, options and process incarnation. These controls do not shrink server KV,
Raft, fragment caches, the kernel page cache or unrelated fixed client caches.
The live runs exercise those normal server paths with ordinary traffic.

Each fresh three-member TCP cluster uses a 2 GiB quota per member. The
[supplemental fixture](../../tests/live/posix_cache_fixture.py) creates
and renames small files across 2,000 directories and streams four 40 MiB
files. It samples the selected writer's bounded workload interval for
`stage-evict` and body admission/high-water records. A low profile without
its required positive observation is INCOMPLETE. The fixture cold-remounts
before a partial overwrite and truncate, verifies visibility from a peer,
runs chmod/chown/utimens with credential-dropped actors where applicable,
and checks rename/unlink/recreate, exact bytes, mode, IDs, size and timestamps
on another cold mount. Metadata eviction counters identify an owning mount
and interval, but do not name the individual row involved in the overwrite.

Each profile also retains 665 suite receipts: two 224-case all/basic lanes,
72 peer, 27 persistence prepare plus 27 clean-remount verify, 29 identity,
and 62 extended root including its cold verification. The three ordinary
lanes use the non-root account, and privileged tests use their real
credential-dropped actors. The stock persistence remount uses the same
mount path because its symlink fixture records an absolute target. The
root suite uses its own distinct remount path and relative fixtures. The orchestrator provisions an owned writable subdirectory for ordinary
non-root lanes. Those lanes use four separate FUSE mounts, and the extended
suite retains dedicated checks at the actual export root. A new root-owned
export at mode 0755 permits lookup by other users and requires owner or
administrator provisioning for their writes. Give users an appropriately
owned writable subdirectory or configure the root DAC intentionally. Both original
four-worker background groups are recorded.
Original 15-second basic/root, 75-second directory override, 60-second
persistence and 1200-second outer suite limits apply.

For a bounded investigation of the 80-write mtime case, use
`scripts/evidence/mtime-comparison/run.py`. Run one `control` and then
one `traced` cycle with the same frozen build, library, actor and default
profile. Give each cycle a fresh owned scratch and evidence path, using the
same `--candidate`, `--work`, `--out` and `--as-user` arguments as the gate.
The control only records target worker elapsed time. The traced cycle
adds target-only strace, phase markers and time-bounded scheduler and I/O
samples. It requires `/usr/bin/strace`. Neither cycle qualifies the four-profile
release gate. Preserve failures, trace gaps and closure receipts.

For the integrated 3.18.3 investigation, the bounded tracefs observer is
`scripts/evidence/mtime-comparison/trace-pair.py`. Its per-mount verification
uses `scripts/evidence/mtime-comparison/check_library.py` and the offline join
uses `scripts/evidence/mtime-comparison/time-join.py`.
See [the integrated WSL2 evidence](../../results/mtime-integrated-libfuse318-wsl2-20261206.md)
for tool prerequisites, the candidate identity and trace limits. Supplemental pressure
runs before the full stock round, so its duration does not consume a stock
case deadline. Baseline and all three low profiles are independently reported.

A measured assertion failure remains FAIL, including Linux's
`pwrite()`/`O_APPEND` mismatch and any original timeouts. Missing settings,
pressure, suite rows or background activity is INCOMPLETE. SKIP and NOTRUN
stay visible and do not qualify a complete gate. Missing prerequisites are
NOTRUN. Keep case TSV/JSON, all stdout/stderr, settings and ownership receipts,
fixture failures, the final cleanup record and the SHA-256 receipt manifest. A successful local driver
test qualifies the receipt logic only.

## Current release acceptance and local POSIX suites

[v0.2.0-pre-alpha AMD acceptance](../status/v020-amd-release.md) records
four modes: buffered/direct fragment I/O × TCP/RXE RDMA (buffered fragment I/O
has since been removed; the store is `O_DIRECT` only, D42). Each has 216 POSIX
passes, one unsupported writable-mmap skip, 64 peer passes and 26 cold-remount
verification passes. Full Linux `make test` passes. These are functional gates,
not power-loss durability or cross-host hardware-RoCE measurements.

The current suites are organized as:

- **POSIX**: default core filesystem checks (`posix_suite.py`).
- **POSIX concurrent**: existing two-client visibility/race checks
  (`posix_2client.py`; `posix2` remains a compatible command).
- **POSIX extras**: optional shared/private mmap and the three `.efs` command
  checks (`posix_extras.py`, or `posix_suite.py --suite extras`). Unsupported
  capabilities remain reported as SKIP in extras, not silently counted as passes.

The in-repository remote driver accepts `bash tests/run_tests.sh posix`,
`posix concurrent`, and `posix extras`; it retains its existing fcstor SSH/site
configuration. This does not rename commands in external cluster controllers.
Default core excludes the registered extras; `--suite all` restores the combined
selection. Existing concurrency checks within core remain core correctness tests;
the concurrent entry point is the independent two-client suite. Historical
result tables and acceptance totals above are unchanged.

Against two already serving disposable mounts:

```bash
python3 tests/posix/posix_suite.py /mount/one --jobs 4 --timeout-s 30 --results /tmp/posix.tsv
python3 tests/posix/posix_extras.py /mount/one --jobs 4 --results /tmp/posix-extras.tsv
python3 tests/posix/posix_2client.py --local /mount/one /mount/two --parent posix-peer --results /tmp/posix2.tsv
python3 tests/posix/posix_persist.py /mount/one --phase prepare --results /tmp/persist-prepare.tsv
# Cleanly stop and remount /mount/one with the same intended transport/settings.
python3 tests/posix/posix_persist.py /mount/one --phase verify --results /tmp/persist-verify.tsv
```

`--timeout-s` is a minimum wall-clock budget per POSIX case; longer explicit
case budgets remain in effect. For Mac virtual disks with slow durable flushes,
use `--timeout-s 600` with `--jobs 1` to validate the same operations and
assertions. Use `--timeout-s 600` for each persistence phase as well. The
two-client Mac correctness profile uses `POSIX2_STEP_SEC=2400` for its
500-fsync and 800-record workloads; keep their operation counts unchanged. Record this choice with the
results, and retain failures at the original deadlines separately: a pass with
more time proves correctness within that budget, not the original latency target.
The filesystem's admission and RPC deadlines are not increased by this option.

Do not run verify before a real remount, discard failed writes to obtain a
pass, or let the remount silently change an RDMA test into TCP. Retain the
binary/source identity, daemon I/O flags, actual transport and full verdicts.
Totals evolve with the suite; a historical count is not a fixed test contract.

The site's `~/git/devops/nuc-efs` drivers select NUC/AMD, while
`~/git/cluster` controls xorinox's VMs. Those directories and the external
portal are not bundled here. The retained
[AMD matrix driver and evidence](../../results/measure/20261008-v020-amd/README.md)
document that environment; they are not a general cluster installer.

## Current merged fault gates and open failures

The [round 3 docs audit](../status/2026-10/docs-audit-20261027.md) indexes merged
waves 9–22. Current focused gates include:

- `python3 tests/test_w130_dir_fault.py`: apply-first and serve-first stored
  decoder refusal, healthy-quorum routing and `raft-resync` healing. This
  is a synthetic fault-build fixture, not an operator command to damage a
  cluster. K48's intermittent 95/96 listing in this gate stays OPEN despite
  subsequent passes; never accept an incomplete listing or add a retry.
- `python3 tests/test_k22_snapshot_import.py` and
  `python3 tests/test_k22_leader_admission.py`: stalled-follower snapshot
  import and capacity admission; the production-window/multi-host scopes
  stay separate from compressed loopback fixtures.
- `python3 tests/test_k38_shared_chunk_pressure.py`: two writing clients,
  shared chunks and pressure, including exact acknowledged record checks.
  W166 keeps the 30 s outer flush bound; original SIGSTOP/RDMA/multi-host
  gates remain open.
- `python3 tests/test_dir_ops_busy.py`: K50's finite admission-refusal
  negative control and inherited namespace deadline; no broader W159
  latency PASS is implied.

The [Task N append gates](../status/2026-10/k15-k29-append-gates-20261027.md) are
scoped single-host TCP PASS with exact warm/peer/cold reads. The
[Task D soak](../status/2026-10/task-d-20261025.md) remains FAIL on K43. Keep all
failed and NOTRUN outcomes alongside later successful results. These
requirements remain product gates, not accepted alpha limitations.

## Recorded fcstor cluster gates

The following commands describe the recorded fcstor harness, not a live
inventory or the NUC/xorinox controller. Verify its configuration and use the
correct cluster runbook before invoking setup/restart. Build on node-local
scratch rather than the NFS home (see [cluster test operations](../operations/cluster-testing.md) for
pre-flight, deployment and timeout guidance).

`bash tests/preflight.sh` first (read-only: one efsd per server, one build
ID, both Raft leaders, `commit == applied`, idle commit rate, every mount
`fuse.efs-fuse`). `tests/cluster.sh stop|start|restart [--clients] [--perf]
[--strace]` is the only way to bounce the cluster.

`tests/run_tests.sh <cmd>`:

| Command | What it gates |
|---|---|
| `setup` | rsync + build + mount the clients |
| `posix` / `posixstress` | POSIX suite 1 vs an XFS baseline, one client or N in parallel |
| `posix2` | cross-client visibility, one pair or several |
| `posixpersist` | acknowledged data survives the selected remount/process-crash scenario; does not establish hardware power-loss durability ([W71](../backlog/work-items.md#w71)) |
| `nvme` | the local `/data1/01-06` NVMe ceiling (no efs involved) |
| `meta` | `efs-bench <seed:port> --meta` cluster RPC metadata op rates; distinct from local `--bench meta` |
| `leaks` | valgrind memcheck, client and server, TCP and RDMA (unit-only gate: `make leak-check`) |

A timeout is a FAIL, not a skip.

## Honest throughput numbers

A write number counts only with the flush inside the clock: `dd bs=1M
conv=fsync` of a non-zero source (all-zero chunks skip PUTs), or fio with
`--end_fsync=1` and no `time_based`; read numbers only after a remount of
every reading client. A `time_based` fio with `--direct=1` skips the kernel
page cache but not the client's userspace dcache, so its write column
can include buffered acceptance/cache work. Confirm publication boundaries,
working-set size and post-run integrity before calling it storage throughput.
Flushing inside the clock does not independently prove target persistence
(W71). The dated references and measurement limits are in
[performance.md](performance.md) ("Baselines"). `tests/stress/fio_honest_matrix.sh` is the
fio form; `tests/measure/*.sh` hold the dd and IOR runbooks.

Before every number: `findmnt -o FSTYPE /tmp/efs-mount` must print
`fuse.efs-fuse` and `stat` of the mount must succeed. Sanity check physical fragment allocation and readback on each actual storage
root; `/data1/0*/efs` is specific to the recorded fcstor layout.

## Other harnesses

- `tests/stress/raft_host_smoke.sh` — targeted metadata-op smoke (layout
  variants, cross-group transactions). Its EXIT trap stops the cluster it
  started, so do not point it at a cluster you want to keep.
- `tests/stress/unlink_storm.sh`, `tests/stress/scale_grow.sh` — mass
  unlink and namespace-growth harnesses.
- `tests/rdma_first_inode.sh` — localhost repro for the empty-table first
  `mkdir` over RDMA.
- `tests/perf/io500/` — IOR easy/hard through the FUSE mounts (needs an MPI
  stack and the IO-500 driver; not a valid list submission).
- `tests/perf/tcp_rdma/` — paired TCP/RDMA benchmarks. Transport echo and
  the SEND baseline are separate from filesystem runs. They do not switch
  the live cluster. See `tests/perf/tcp_rdma/README.md`.
- `tests/faults/` — fault injection beside the POSIX suites. The simulator
  layer and a private 3-server FUSE cluster are separate. Repair stays a
  gap. See `tests/faults/README.md`. It is not part of `make test`.

## Profiling

`--perf` on `server.sh` or `client.sh` attaches `perf record -F 499 -g` to
the daemon. `stop` writes `flat.txt`, `by_thread.txt`, and `callers.txt`
next to the data file under `~/orcd/scratch/efs/perf/` (`efsd-<port>/` or
`<mount-name>/`).

```bash
./scripts/server.sh --perf 127.0.0.1:17432 /tmp/efs/s1:5G
./scripts/server.sh stop 127.0.0.1:17432
./scripts/client.sh --perf 127.0.0.1:17432 /mnt/efs
./scripts/client.sh stop /mnt/efs
```

On the test cluster `tests/cluster.sh restart --perf [--strace]` does the
same for the four servers (`/tmp/efs-perf/efsd.data`, `efsd.strace`);
`cluster.sh stop` SIGTERMs so the perf file gets its footer.

Attaching to a live daemon: `perf record -g -p $(pgrep -x efsd)`. A
profile taken at mount sees only the initial threads — the client's
reclaim/put pools are created at the first write, so attach after the I/O
has started. `perf record -a` is refused at `perf_event_paranoid=1`. Run
`perf report` on the node that recorded. Never restart a daemon under
`strace` and then quote the throughput; a traced daemon sits on the strace
plateau (~100 K lines/s) and the MB/s is a tracer number.

## NFS publication byte oracle (W55)

`tests/live/nfs_publication_stress.py` creates a fresh owned directory and runs
eight writers through fresh copies, overwrites, truncate/rewrite and name reuse.
It records successful close boundaries without adding fsync, compares every
operation's bytes, and saves final inode/hash expectations in a ledger. macOS
uses explicit `cp -X`; this does not validate plain cp extended-attribute support.

Run `tests/live/nfs_publication_audit.py --help` for the read-only gateway,
authoritative GETCHUNKS and three-node files-store audit. It requires node IDs
1–3 in order and checks exact generation/fragment names, not just any inode
objects. Use an independent FUSE client as `--gateway` for a second byte view.
This nonzero workload does not cover zero-data elision, storage restart or
power-loss durability. The [recorded run](../../results/measure/20261009-xorinox-w55-stress/README.md)
contains concrete commands and scope. Coordinate exclusive cluster access
before running alongside other tests.

## Truncate diagnostic capture

The local truncate diagnostic [capture contract](../../scripts/evidence/truncate-ebusy/README.md)
and [schema validator](../../scripts/evidence/truncate-ebusy/capture.py) are tested
by `python3 tests/test_truncate_capture.py` (also run with `python3 -O`). They
validate synthetic frozen exports only; producer hookup, live capture and
natural EBUSY attribution remain separate unqualified gates.

## Coverage timeout phase preparation

The local-only `scripts/evidence/coverage-timeouts/native-controls.py` runs six
recurring cases once on temporary native files with original 15s/75s deadlines;
it accepts no mount or host argument. A native PASS is not EFS acceptance.
For `names_crazy_roundtrip`, `scripts/soak/roundtrip_phase_only.py` summarizes
bounded indexed markers without paths or payloads. See the
[coverage phase readiness and containment handoff](../../results/soak/coverage-phase-readiness-20261123.md)
for exact source, regression commands, mtime/listing collector wiring design and
remaining launcher gates. No remote-ready launcher or EFS cause is claimed.

## ENOMEM launcher

`make test-enomem-contracts-local` retains the supplied-record checks.
`make test-enomem-diagnostic-local` runs all local launcher controls normally
and with Python optimizations. Neither target starts services or mounts.
[Root VM qualification](../../results/soak/symlink-cleanup-vm-20261127.md)
passed on its recorded source. Current devel integration has local compatibility
checks; that earlier VM receipt is not a runtime qualification of newer product bytes.
No automatic resource grant, remote activation or soak restart is authorized.

The earlier local-only implementation is documented in its
[local follow-up](../../results/soak/enomem-launcher-local-20261124.md).
Its [implementation guide](../../scripts/evidence/enomem-admission/README.md),
[containment](../../scripts/evidence/enomem-admission/containment.py),
[Linux adapter](../../scripts/evidence/enomem-admission/linux_backend.py),
[local containment controls](../../scripts/evidence/enomem-admission/test_containment.py),
[inventory controls](../../scripts/evidence/enomem-admission/test_inventory.py),
[backend error-path controls](../../scripts/evidence/enomem-admission/test_linux_backend.py),
[readiness validator](../../scripts/evidence/enomem-admission/readiness.py),
[readiness controls](../../scripts/evidence/enomem-admission/test_readiness.py),
[plan](../../scripts/evidence/enomem-admission/plan.json),
[workload engine](../../scripts/evidence/enomem-admission/workload.py) and
[workload controls](../../scripts/evidence/enomem-admission/test_workload.py)
provide local tests only. No passed local control grants Linux activation or
proves all-user/all-namespace closure.

#### ENOMEM campaign assembly and retirement controls

The [local assembly evidence](../../results/soak/enomem-launcher-assembly-20261124.md)
separates implementation/local tests from Linux qualification. Review entry:
[supervisor](../../scripts/evidence/enomem-admission/supervisor.py),
[campaign state machine](../../scripts/evidence/enomem-admission/campaign.py),
[Linux driver](../../scripts/evidence/enomem-admission/linux_campaign.py),
[build/capture artifacts](../../scripts/evidence/enomem-admission/artifacts.py),
[namespace alias proof](../../scripts/evidence/enomem-admission/namespace_proof.py),
[outer collector](../../scripts/evidence/enomem-admission/outer_retirement.py),
[retirement validation](../../scripts/evidence/enomem-admission/retirement.py), and
[separate pinned cleanup](../../scripts/evidence/enomem-admission/pinned_cleanup.py).

Local controls: [campaign](../../scripts/evidence/enomem-admission/test_campaign.py),
[driver](../../scripts/evidence/enomem-admission/test_linux_campaign.py),
[artifacts](../../scripts/evidence/enomem-admission/test_artifacts.py),
[workload results](../../scripts/evidence/enomem-admission/test_workload_result.py),
[namespaces](../../scripts/evidence/enomem-admission/test_namespace_proof.py),
[outer collection](../../scripts/evidence/enomem-admission/test_outer_retirement.py),
[retirement](../../scripts/evidence/enomem-admission/test_retirement.py),
[review-only supervisor](../../scripts/evidence/enomem-admission/test_supervisor.py),
and [simulated cleanup](../../scripts/evidence/enomem-admission/test_pinned_cleanup.py).
No test above performs Linux service activation, a mount/unmount or real root
ownership changes; those local tests do not claim real Linux qualification.

The private launcher additionally reuses `scripts/evidence/enomem-admission/campaign_contract.py`
and `scripts/evidence/enomem-admission/workload_result.py`; integrated plan controls
are in `scripts/evidence/enomem-admission/test_campaign_contract.py`. See
[adapter reuse evidence](../../results/soak/enomem-adapter-reuse-20261125.md).

## ORCD launcher prerequisite qualification

`scripts/evidence/enomem-admission/qualify_prerequisites.py` tests the real Linux
backend only inside a separately admitted nonce-owned user unit. It starts no EFS
cluster or mount. [Recorded failure and exact reproduction](../../results/soak/enomem-orcd-qualification-20261126.md)
distinguish unavailable controller/visibility prerequisites from full qualification.

The same real probe also ran in a [root-accessible local Linux VM](../../results/soak/enomem-mac-vm-qualification-20261126.md); controller configuration PASS does not override inventory FAIL.

The [2026-11-27 root inventory rerun](../../results/soak/enomem-inventory-fix-20261127.md) passes real global inventory after correcting observer procfs visibility and inherited mount accounting. [qualify_inventory.py](../../scripts/evidence/enomem-admission/qualify_inventory.py) exercises clean inventory, held owner descriptors, and a detached synthetic bind in an isolated root VM. That inventory-only receipt did not yet qualify the full launcher.

[Full VM launcher qualification](../../results/soak/enomem-launcher-vm-20261127.md) records a real captured ENOMEM and passing shutdown controls. The private programs are [the root inventory broker](../../scripts/evidence/enomem-admission/privileged_inventory.py), [the admission bootstrap](../../scripts/evidence/enomem-admission/qualification_gate.py), [the isolated VM parent](../../scripts/evidence/enomem-admission/qualify_campaign.py), [CPU/OOM controls](../../scripts/evidence/enomem-admission/qualify_limits.py), and [broker regression tests](../../scripts/evidence/enomem-admission/test_privileged_inventory.py). These require explicit isolated-VM admission and do not authorize shared deployment or a soak restart.
