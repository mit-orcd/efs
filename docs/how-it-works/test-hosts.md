# Test hosts and the wave gate

[Testing](testing.md) · [Testing across hosts](testing.md#testing-across-hosts) · [Verification plan](verification.md)

How to reach the Linux test hosts, work on them without disturbing anyone,
and run the full gate. Script: [`scripts/wave_gate.sh`](../../scripts/wave_gate.sh).

Host details below are recorded setup examples, not a live inventory or
permission to use a host. Recheck dependencies, ownership and available ports
under the current assignment. Never stop another task's cluster to clear space.

## Access

User `erbmi1` behind the jump host `orcd-login`, through the shared mux socket:

```sh
ssh -l erbmi1 -o BatchMode=yes -o ControlPath=none \
  -o ProxyCommand="ssh -o ControlPath='$HOME/git/cluster/state/orcd-mini/.ssh-mux-erbmi1@orcd-login.mit.edu:22' -o BatchMode=yes -W %h:%p orcd-login" \
  <host> '<command>'
```

- Check `[ -S <socket> ]` first; a missing shared socket is a reason to stop,
  not to open the shared connection yourself. Keep both `BatchMode=yes` to
  disable authentication prompts. That option alone does not prevent SSH
  from attempting a new connection or prove that the socket is usable.

- If a password or token prompt appears, stop and ask the user. Never type one.
- Ship the tree as `git archive --format=tar -o <file>.tar HEAD`, copy it with
  `scp` through the same ProxyCommand (up to three attempts,
  `-o ConnectTimeout=30 -o ServerAliveInterval=15`) and compare `sha256sum` on
  both ends.
- No secrets and no account names other than `erbmi1` belong in the tree.

## Hosts

Since Nov 12, 2026 new work uses only the eight hosts below
([D51](../status/decisions.md#d51--test-hosts-limited-to-eight-no-fcstor-hosts-for-new-sessions-user-nov-12)).

| Host | Use |
| --- | --- |
| fstor007 | 96 CPUs, no valgrind header. Wave gate host. The only listed host known to have RDMA adapters. |
| node9900 | 192 CPUs, no valgrind. Also carries the live orcd-mini client. Wave gate host. |
| node9901 | Live orcd-mini daemons. Use last. |
| amd, intel1, intel2, xorinox, nuc | Bare-metal hosts outside the jump host: plain `ssh <host>` with your own account. One task per host. Sanitizer lanes, reviews and task runs. |
| fcstor003 to 015 | Not used for new work since Nov 12. Pages that name them record earlier runs. |

The home directory is shared by fstor007, node9900 and node9901. Every host has one libfuse 3.18.3,
built once by `scripts/deploy-libfuse.sh` into `/data1/efs/libfuse/3.18.3` (fcstor: `~/efs/libfuse/3.18.3`);
`make` and the wave gate find it by themselves and refuse any other version. The system fuse3 is never used.
([The one libfuse](libfuse.md).) Set `EFS_FUSE_PREFIX=<dir>` only to take another prefix holding 3.18.3
([build page](../status/2026-11/fuse-prefix-build-20261109.md), earlier shim).

## Never touch

On any host: `efsd` on ports 17432 to 17435, everything under `/data1/efs`
outside your own `runs/<run>` and assigned [client mount directory](../../AGENTS.md#efs-client-mount-points) under `/data1/efs/mounts/` (read only), the `efs` user's mounts and
processes that you did not start, ports 27432 and 27433,
`/data1/efs/mnt`, `/data1/efs/orcd-mini-mnt`, the `efs-fuse` process of that
mount on node9900, the stores on fcstor003 to 006 and the `/tmp/efs-mount`
mounts on fcstor007 to 013. Stop only processes you started, by pid. Never
`pkill -f`. The
[distinct-host recipe](../status/2026-11/k38-distinct-host-rdma-20261107.md)
for private clusters on fcstor hosts is a record of earlier runs.

On the bare-metal hosts, follow "Store locations" in
[`AGENTS.md`](../../AGENTS.md):

- Daemon stores go only in your run's `/data1/efs/runs/<run>`, never in `/tmp`
  or `$HOME`. Create only that `<run>` directory; if `runs` is missing, report
  it. Log in as the account that owns `/data1/efs`.
- Never place stores beside the live cluster's or live client's paths.
- Trees, `TMPDIR` and FUSE mount points go under `$HOME/efs-<name>/`.
- Never use ports 17432 to 17435. Copy a tree only with
  `git archive HEAD | ssh <host> 'tar -x -C <dir>'`.
- Remove the run directory and `$HOME/efs-<name>/` when the task ends.

## Work layout

- Behind the jump host: tree `/tmp/efs-<name>`, `TMPDIR=/tmp/efs-<name>-tmp`.
  On the bare-metal hosts both go under `$HOME/efs-<name>/`.
- Stores: `EFS_STORE_ROOT=/data1/efs/runs/<name>`, or the `/data1/NN` slot your
  run owns.
- Ports 18000 to 19999 only, a name such as `taskT6` for a task.
- `SCREENDIR=$HOME/.screen` for `screen`. It is on the shared home, so
  `screen -ls` on one host lists other hosts' sessions as dead: never
  `screen -wipe`; match sessions by name and host.
- Raw output stays outside Git in `~/efs-artifacts/<name>-<yyyymmdd>-<host>/`
  with a `SHA256SUMS` file. Cite it from the evidence page, never commit it.
- Cleanup: delete trees with `~/bin/edelete --force --delete <dir>` (guard with
  `[ ! -e "$d" ] ||`, it returns 2 for a missing path), single files with
  `rm -f`; `rm -rf` only where `~/bin/edelete` is absent. Remove the tar too.
  `scripts/wave_gate.sh --clean <name>` does this for `/tmp/efs-<name>*` and the
  gate's store directory `/data1/efs/runs/<name>`.

## A shipped tree has no `.git`

`git archive` leaves out `.git`. A script that calls `git` must also work
without it.

## The wave gate

Daemon stores go to `/data1/efs/runs/<name>` ([`EFS_STORE_ROOT`](testing.md#testing-across-hosts)),
so run the gate as the account that owns `/data1/efs`.

Ship a tar of the tree to the host, then run **on the host**:

```sh
scripts/wave_gate.sh <host> <tar-on-host> <name>   # host: fstor007 or node9900
scripts/wave_gate.sh --clean <name>                # afterwards
```

(Copy the script from the tree you are testing, for example by extracting it
from the tar.) It extracts the tar to `/tmp/efs-<name>`, builds libfuse in its tree (no
prefix to set), starts a detached `screen` session `<name>`, and the session
first waits until three checks 20 s apart find no other test process of the
user (`pgrep -u $(id -u) -af '/tmp/efs-task|make_test_summary|sanitizer_check'`,
ignoring its own tree and the orphan `efs-taskDQ/m2/summary` on node9900). The
20 s is the poll interval; `wait.log` in the artifacts directory records
`waiting:` lines with the load, then `start:` and `end:`. Then it runs
`EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh` and copies `summary.txt`,
`timings.tsv`, `build.log`, `progress.txt`, `gate.log` and `fail-*.log` with
`SHA256SUMS`. If the artifacts directory exists the script exits 2 and moves
nothing: rename a first run to `...-gate1` before a second run on a fixed
tree. Check `uptime` first; above load 20, wait and say so. The gate is
finished when `SHA256SUMS` exists.

First line of `summary.txt`:

| Status | Meaning |
| --- | --- |
| `COMPLETE` | every NOTRUN is a known host limit, nothing OVERBUDGET; counts as pass |
| `PASS` | no NOTRUN |
| `FAIL` | at least one failure (or build/enumeration failed); the names follow |
| `INCOMPLETE` | a NOTRUN that is not a host limit |

`OVERBUDGET n` on that line lists commands that exceeded their budget in
`tests/budgets.tsv`; it does not change the status. A passing command over 3
times its budget and more than 60 s above it is a failure line, `FAIL overtime
SECONDS budget SECONDS`, and the status is `FAIL`. Never widen a budget.

A failure of a known intermittent test: keep the artifacts, run that test
alone three times on the same build, run the gate once more, and never widen
a budget.

Around the script, the merges require:

- Both fstor007 and node9900 end with `FAIL 0` on the same tree before
  `devel` is fast-forwarded. Host-limit NOTRUN rows are fine.
- A test that fails because `devel` changed under a branch is fixed in the
  merge tree and the gate is rerun on the new commit.
- The ASan and TSan lanes (`bash tests/sanitizer_check.sh asan` and `tsan`)
  run on a third host (a bare-metal one) and are recorded.
