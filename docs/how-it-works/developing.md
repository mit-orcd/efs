# Development — modularity as an architectural constraint

**Alpha 1.0 scope:** 2+1 on 3 to 16 nodes; no two-node-loss protection.
See the [alpha guide](../using/alpha-1.0-guide.md) for the supported behavior
and [failure tolerance](../how-it-works/failure-tolerance.md) for the later design target.

[Architecture](architecture.md) · [Status](../status/README.md) ·
[Verification](verification.md) · [Parked ideas](../backlog/ideas.md)

> Looking for something to do rather than a principle to follow?
> [The status page](../status/README.md) turns this page's bar into a task list: the
> current task, which pages govern a given change, and what "done" means.

Modularity is not a style preference here — it is what makes the two things
this project depends on possible at all: **fast isolated testing** (see
[verification.md](verification.md)) and **bounded-context change** (a human
or a model editing one component without ingesting the whole codebase). A
system this subtle cannot afford either to be slow to test or to require
global knowledge to change safely.

**The bar, stated plainly: a *less advanced* AI model must be able to
contribute a correct change.** Not "the best available model, with the whole
tree in context, on a good day" — a modest one. That is a much stronger
requirement than "the code is organized," and it has concrete consequences:

- **Local correctness must be locally decidable.** Whether a change to module
  X is right must be answerable from X's source + X's interface header + X's
  tests — never from global reasoning about the whole system. If correctness
  requires holding the whole tree in your head, only the strongest
  contributors can play, and the project scales with *model quality* instead
  of with *contributor count*.
- **The blast radius of a mistake is one module.** A weak contributor's error
  must fail *fast and locally* — a unit test, a simulator assertion, an
  interface-contract check — not subtly, three subsystems away, in
  production. The safety net is executable (tests, invariants, the
  simulator), so the quality bar is enforced by the *boundaries*, not by the
  sophistication of whoever is editing.
- **Interfaces carry the contract.** Each module's header states what it
  guarantees and what it requires (invariants, ownership, threading rules) —
  so a contributor doesn't have to *derive* the contract from the rest of the
  tree before touching anything.

**The rule.** Start with the owner's source, interface contract and tests.
Shared invariants may require specific caller or peer contracts; name those
edges and test them. Requiring the whole tree to change one component safely
means its boundary is insufficient, regardless of directory names.

For current responsibility maps, use [the write path](write-path-map.md) and
[the Raft host](raft-host-map.md), then the selected owner's contract and tests.
File-size reduction alone is not evidence of less reading. Measure the source,
contracts and tests needed to understand **and validate** the actual change;
necessary cross-owner reading counts, rather than being hidden by extraction.

**Boundaries** (aligned with the planes, so the architecture and the
code structure are the same map):

```text
raft/       the consensus core — a pure state machine, transport- and
            storage-agnostic; no I/O inline, no globals (`raft.c`,
            `raft_disk.c` on-disk log, `raft_mem.c` for the simulator).
kv/         the ordered applied state — `kv_mem.c` for the simulator,
            `kv_lsm.c` + `kv_wal.c` + `kv_seg.c` + `kv_compact.c` +
            `kv_snap.c` on disk, behind `include/efs/kv.h`.
meta/       the POSIX op state machine over kv/ and raft/ (`meta_apply/`,
            `txn.c`, `session.c`, `lock.c`, `dir_*.c`); no socket or FUSE
            calls inline. `metadata.c` is the client-side staging table.
wire/       the protocol — versioned encode/decode, nothing else.
data/       the data plane — EC encode/decode, store + transport vtables
            (`efs/store.h`, `efs/transport.h`), loop/conn transports.
server/     `efsd`: handlers, the production Raft host (`raft_host.c`),
            the NVMe fragment store (`store.c`), writer pool, peer pool.
client/     `efs-fuse`: `efs_fuse/` is the FUSE adapter (12 files, see its README); `ops.c`,
            `read.c`, `write.c`, `inode_rpc.c`, `stage_evict.c` hold the
            path/RPC/data logic.
sim/        the deterministic simulator the state machines run under.
```

Each `src/<dir>/` has a `README.md` that is the component's entry point: read
it before the source. It holds exactly five sections, at most 80 lines, linking
to contracts rather than restating them: Files, Contract, Calls, Tests (the
`scripts/tests_for.py` commands) and Open findings. `make docs-check` fails when
a directory lacks the file or a heading, and when a count or command a guide
states disagrees with `tests_for.py` (`scripts/check_guide_counts.py`).

**Rules that enforce it:**

- **Depend on the interface, not the implementation.** Modules include each
  other's *headers*, never reach into another module's `.c` internals. The
  current `g_server->lock` / shared-global pattern is the anti-example — it
  is what forced whole-subsystem context for every change.
- **State machines are pure.** No hidden globals, no I/O inline; all I/O goes
  through the transport/storage interfaces. This is *also* the property that
  lets the same compiled state machine run under the simulator
  ([verification.md](verification.md)) — purity buys testability and
  simulatability at once.
- **Every module has a unit test that links only its real dependencies** (or
  interface fakes) and runs in milliseconds. A change to `raft/` must not
  require a `client/` rebuild — mentally or literally.
- **Context budget.** A module plus its interface should fit in a few hundred
  lines, so a change can be made and reviewed with bounded context. Working
  target: **no source file over ~1000 lines**; split by responsibility when
  one crosses it. This is the property that lets a model (or a new
  contributor) load one module and make a correct change without the whole
  tree in scope.
- **Conventions are machine-checkable.** Formatting, naming, and the
  interface/ownership rules are enforced by tooling (lint, the build, the
  test gate), not by reviewer vigilance — a less advanced contributor
  (human or model) cannot silently violate a rule the tooling would have
  caught.

## The specification itself is under a machine gate

The same argument applies to the documents. A normative index plus satellites
is only safer than a monolith if the split cannot silently drift — otherwise
a contradiction between the index and a satellite is just a monolith with
extra steps, and the contributor who reads only one of them is misled. The
documentation gate is therefore part of the build, not an editorial habit:

```text
regenerate docs/how-it-works/architecture-full.md and fail on any diff
    -> the generated review artifact can never be stale

validate internal links in normative sources, all active docs and root README
    -> the index-plus-satellite structure stays navigable

validate every invariant reference (I1..I25) names a defined invariant
    -> "preserves I21" cannot survive renumbering

validate every operation in the §6 matrix names an existing protocol section

reject a normative table defined in more than one place
    -> placement formulas, the op matrix and the invariant list have exactly
       one home; satellites explain them, never restate them
```

The last check is the one that matters most: duplicated normative tables are
how the index and a satellite come to disagree, and the rule "if they
disagree, the index wins" is a fallback, not a substitute for the tables
being single-sourced.

`make docs-check` also runs `scripts/check_include_boundary.py`, which counts
`#include "../<dir>/..."` lines per (including `src/` dir, included `src/` dir)
pair against an allowlist at the top of the script and fails on a new pair or a
higher count; see [the evidence page](../status/2026-11/include-boundary-20261104.md).

The gate is `docs/check-architecture.py` (stdlib only). Run it with
`make docs-check` (login-node safe). It is not part of `make test`: the
link check resolves into `results/`, which release trees and archived
copies omit, and a docs failure must not stop the code tests (W135).
`make check` runs `test-all`, `docs-check` and `leak-check` to completion and
fails if any fails. The architecture check regenerates `architecture-full.md` into a temp file and diffs; it never
clobbers the checked-in copy.

**Why it is in the architecture and not a style guide:** the migration
(§10 of the spec) lands Raft, KV, and the transaction protocol as *new*
components. If they are built to these boundaries from the start, the
simulator and the unit harness get them for free, and the dev cycle stays
fast as the system grows. If they are built as another 6000-line
`metadata.c`, no amount of testing infrastructure will save the cycle time.

---

## 2. Routing: "I am changing X"

Read the row's **Read** column and nothing else first. The **Governs** column
is what your change must not break; the **Gate** column is what proves it.
Start with `graphify explain <Component>`; the Read column is what to read next.

| You are changing | Read | Governs | Gate | Component |
| --- | --- | --- | --- | --- |
| Any wire message | [architecture.md §7](architecture.md) op matrix, `include/efs/protocol.h` | same build everywhere; no format compatibility; restart all servers together | `make test`, solo posix | `wire`, `common/protocol` |
| Path lookup / dentries | [protocols/directory.md](protocols/directory.md) | I5–I8 | posix, posix2 | `meta/name_index`, `client/efs_fuse.lookup` |
| create / unlink / rename / link | [protocols/directory.md](protocols/directory.md), [protocols/transactions.md](protocols/transactions.md) | I5–I9, I16, I17 | posix, posix2, posixstress | `meta/txn`, `client/efs_fuse.namespace` |
| Anything about file size, mtime, ctime | [protocols/data.md](protocols/data.md) "lanes"/"times" | I21, I22 | posix (size-visibility tests), posix2 | `meta/meta_apply.mtime`, `meta/meta_apply.lanes` |
| Chunk write / publish / truncate / append | [protocols/data.md](protocols/data.md) | I11–I15, I20–I22, I24, I25 | posix, posixpersist, fio honest matrix | `client/write`, `meta/meta_apply.append` |
| The read path, or read prefetch/caching | [protocols/data.md](protocols/data.md) "validated collect" | I24, I13 | posix, posix2 (cross-client visibility) | `client/read`, `client/efs_fuse.getattr` |
| Client reconnect, leases, locks, open-unlinked | [protocols/sessions.md](protocols/sessions.md) | I19, I23, I16 | posix2, posixstress | `meta/session`, `meta/lock`, `client/efs_fuse.open` |
| Cross-shard anything | [protocols/transactions.md](protocols/transactions.md) | I16, I17, I9 | posix2, posixstress | `meta/txn` |
| Raft, KV, replication, membership | [architecture.md §7.1/§7.8](architecture.md), [failure-tolerance.md](failure-tolerance.md) | I1–I4, I10, I18 | `tests/test_sim`, leaks | `raft`, `kv`, `server/cluster` |
| Production Raft host | `src/server/README.md`, [raft-host-map.md](raft-host-map.md), [architecture.md §10](architecture.md) 10.5 | I1–I4, I16; never `efs_raft_snapshot()` until KV flush-through-applied; SNAP blob is the existing WAL item payload | `tests/test_kv_lsm`, `tests/test_wire`, `tests/stress/raft_host_smoke.sh` (scratch cluster; not live `efs-test`) | `server/raft_host` |
| Simulator / applied KV SM | [verification.md](verification.md), `include/efs/sim.h`, `include/efs/meta_apply.h`, `include/efs/raft.h` | I1–I4, I9, I10, I13–I16, I20–I23, I25 | `tests/test_sim`, `tests/test_meta_apply`, `tests/test_raft` | `sim`, `meta/meta_apply` |
| Op-ID / idempotency window | [architecture.md §7.9](architecture.md), `include/efs/opid.h` | I16 | `tests/test_sim` | `common/request_receipt` |
| A hot path, for speed | [performance.md](performance.md) | P1–P4, §8 contract | fio honest matrix — **never** the stock `perf` write column | none |
| FUSE client behavior | [architecture.md §7.7](architecture.md) | I24, kernel-cache rules | posix, posix2 | `client/efs_fuse` |
| Module structure / file layout | [development.md](developing.md) | owner interfaces: private state behind a small header ([structure plan](../status/2026-11/structure-plan-20261102.md)) | `make test` + the suite for whatever moved | none |
| The spec itself | [development.md](developing.md) "machine gate" | one home per normative table | regenerate `architecture-full.md`; links + `I1..I25` resolve | `docs` |

Invariant texts live in [architecture.md](architecture.md) §4. Where state
lives and which shards an operation touches live in §5 and §6 — those two
tables are the single source of truth; satellites explain them and never
restate them.

---

## 3. Done means

A change is finished when all of these hold. Do not stop early and do not
substitute one for another.

1. **Code changes build for the target machine class.** Use a local work
   directory on the authorized test host, except on the fcstor group, which
   shares one build on its NFS home (tracker rules NFS-HOME and BUILD-ONCE);
   daemon stores never go on a shared home.
   `-march=native` can produce instructions another host cannot execute.
   Documentation-only changes use the documentation checks below.
2. **Unit tests pass:** `make test` while editing, and `make test-all`
   (fast and long groups) before handing off (`test_sim`, `test_meta_apply`,
   `test_raft`, `test_kv_lsm`, `test_stage_evict`, … — no accepted-failure
   list).
3. **The gate from your routing row passes**, run with
   `tests/run_tests.sh <suite>`, and the result directory is recorded.
4. **A failure is a failure.** A timeout is not a skip; an empty TSV is not a
   pass; a suite that ran against a dead mount (`findmnt` not
   `fuse.efs-fuse`) did not run at all.
5. **The measurement is honest.** If you claim a speedup, it came from the
   documented method in [performance.md](performance.md), not from a cache.

---

## 4. Never, without asking

- Invent a design decision the spec does not contain (see §1).
- Restate a normative table in a satellite — link to its one home instead.
- Add a component as new monolith code; it lands inside the carved
  boundaries ([development.md](developing.md)).
- Weaken an invariant to make a test pass.
- Widen a timeout, raise a budget row in `tests/budgets.tsv` or the gate bound
  in `tests/test_make_test_recipe.py`, or add a sleep or a retry delay, to make
  a slow or flaky test pass. The direction is always the code: remove the hot
  path, fix the algorithm, make the test wait on the condition it checks.
  Budgets are measurements and only move down; the bound never rises
  (user rule, Oct 31 and Nov 4).

---

## 5. If you are an AI agent — or briefing one

Give an agent the goal, the selected component, its contract, relevant tests
and the allowed scope. Begin with that reading set; widen it only when a
caller, shared invariant or failure requires it. A brief must not forbid the
cross-owner reading needed to establish correctness. Report what was needed
rather than claiming a smaller reading set than the change required.

```text
Task: <one behavior change or responsibility extraction, with acceptance criteria>
Start: graphify explain <component>, its guide, interface and selected tests.
Scope: <owned files, branches, fixtures and hosts; explicit exclusions>.
Follow callers and shared contracts when needed to prove the change safe.
Preserve failures. Do not widen deadlines/budgets or add sleeps to obtain PASS.
Validate: <component tests and affected integration gates>; code changes also
need the full required code gate, documentation changes need make docs-check.
Stop: <facts that end the task with a report instead of a change>.
Report exact source, commands, outcomes, limitations and remaining gates.
Do not change a settled product decision; surface a genuinely unresolved one.
```

Two traps a pasted briefing must name because an outside agent cannot
rediscover them (the other recurring ones are already in §3):

- **EEXIST on a unique, never-used name is a bug, never benign.** Do not
  swallow it as a race and move on.
- **`pgrep -x`, never `pgrep -f`, to find a process to signal** — the `-f`
  pattern matches your own ssh command line and kills your own session. A
  read-only listing may use `pgrep -af`.

## Keeping the agent handoff current

Start with [the status index](../status/README.md) and
[the current handoff](../status/archive/in-flight.md), then the selected work item's
home and gates. Historical rollout results are not live cluster state.

When documenting a bug, feature, enhancement or investigation, allocate an
unused W identity and update the status index plus its detailed home together.
Record decisions in the D register without confusing approved design with
implemented code or accepted behavior. Keep implementation, local checks,
cluster gates and closure separate. Archive superseded checkpoint narratives
intact, repair links, and retain every unresolved gate in the active queue.
Regenerate architecture artifacts and run the documentation gate after edits.

## Command-line help style

All EFS executable help uses the same layout: one-line program description,
then `Usage`, optional `Commands`/`Arguments`, `Options`, `Examples`, and `Notes`.
Leave a blank line between sections; indent rows by two spaces and align option
explanations in column 25 (a 22-character label field). Keep the default overview
short. Put operation-specific syntax in subcommand/mode `--help`, and detailed
limits/requirements in extended help or notes. Preserve current argument semantics when reorganizing wording; `mkfs` and
`efs-fuse` reject an export label, rather than silently ignoring one.

Native programs use `include/efs/cli_help.h`; add new program/mode content there
rather than creating another layout. Directory-local commands use the matching
Python formatter in `src/client/commands/command.py`; regenerate `source.h` with
`python3 src/client/commands/embed.py` (also a Make dependency). Their source is
self-contained because clients do not install a separate EFS command package.

`-h` and `--help` print to stdout, exit zero, and perform no network, mount,
formatting or benchmark work. Invalid invocation diagnostics go to stderr and
exit nonzero. FUSE's upstream option reference is separate: `efs-fuse
--help-fuse`. Administrative subcommands support `efs-mgmt COMMAND --help`;
local benchmarks support `efs-bench --bench MODE --help`.

`.efs/help` is the short directory-command overview; `.efs/help --extended`
explains limits and prerequisites. Python is an implementation dependency of
these scripts, not of EFS storage, the native binaries or the query protocol.
FUSE supplies executable bytes and has no execute-with-arguments callback. The
client OS runs a script interpreter (or could run a platform-specific native
wrapper); that wrapper encodes arguments in a query path and formats the
server result. Python 3 provides the selected portable argument/JSON/raw-filename
handling implementation. The existing shebang locates it automatically for
direct invocation.

## Generated files

`graphify-out/` is generated and ignored (devel ignores it since `e7c7a374f`):
never stage it. `docs/how-it-works/architecture-full.md` and
`docs/how-it-works/architecture.html` are generated and tracked on purpose
(never add them to `.gitignore`). `.rgignore` and
`.ignore` hide the generated files from ripgrep and ag, so a symbol search finds code, not
copies; read them by path. `.gitattributes` marks them
`linguist-generated=true -diff merge=ours`. Run once per clone:

```sh
git config merge.ours.driver true
```

The `merge=ours` driver keeps our side on a merge conflict, which is right
because the file is regenerated afterwards; without the setting git merges
normally, so nothing breaks.

## Status page layout

A status page whose name ends in `-YYYYMMDD.md` (or `-YYYYMMDD-<suffix>.md`)
lives in `docs/status/YYYY-MM/`. Undated pages and the living documents
(`README.md`, `alpha-1.0-2plus1-checklist.md`,
`stage1-acceptance-matrix-20261030.md`) stay at the top of `docs/status/`.
Create a new dated page in its month directory, or write it at the top level
and run `python3 scripts/status_layout.py`: it `git mv`s the page and rewrites
every link and `docs/status/<name>` path to it (idempotent; nothing to move
means no change). `scripts/check_doc_links.py`, part of `make docs-check`,
fails on any dangling relative Markdown link.

## Documentation: one home, short routes

- Put supported behavior in `using/`, mechanisms and contracts in
  `how-it-works/`, operator procedures in `operations/`, and current verdicts
  in the owning status/K page. Link to that home instead of copying its table.
- Keep landing pages short: task, current verdict, next destination. Dated
  waves belong in the ledger, not in a growing paragraph on the landing page.
- Keep product instructions independent of test-host names and task codes.
  Evidence and host runbooks may name them to make a run reproducible.
- Label design targets, implemented behavior and qualified behavior separately.
  Never turn a local PASS into release acceptance or a dated run into live state.
- Preserve historical failures and their exact source. Correct current guidance
  without rewriting an old experiment as if it ran on today's code.
- Edit source pages, regenerate architecture artifacts, and run `make docs-check`.
  Link/name checks do not prove behavioral claims: check those against the
  owner code and relevant tests. New pages must replace missing context, not
  add another review transcript that every contributor has to read.

For a practical check of component boundaries, use the three
[structure validation tasks](structure-validation.md); record all reading,
including tests and review corrections, before claiming reduced context.
