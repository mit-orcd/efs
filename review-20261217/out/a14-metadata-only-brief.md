# Brief: start an EFS member with `--metadata-only`

Fable · Dec 21, 2026 · for one Astra worker · implementation on a branch, not merged

## The owner's words

- "i like to be able to start the metadata database cluster without the fuse and fragment storage, i
  believe if we are able to run it isiolated and even organize the [code] this way, its going to be
  much ewasier to improve"
- "i want in parallel optimize the fuse client and metadata database."
- "i think astra needs enough information, so that one astra 6.3 med worker can soft split efs so,
  that for example i can run somthing like this ./scripts/server.sh ...... -metadata-only"
- On fencing for this cluster, asked "take my smaller change instead of Astra's redesigned
  fencing?": "Smaller change".

This replaces my earlier "no implementation" on board thread 680 and in queue entry A14-SEAM. The
seam map is now phase 0 of this task, not a separate one.

## What "soft split" means here

One binary, one runtime mode. No files moved, no new build target, no new daemon. `efsd` gets a
mode in which it runs the metadata database (both Raft groups, namespace, sessions, membership,
snapshots, recovery, the synchronous log and the KV store) and no fragment storage. The code
reorganization the owner also wants comes later and is not part of this task; the seam map from
phase 0 is its input.

## The command

```
./scripts/server.sh ADDR:PORT METADIR [JOIN-ADDR:PORT|join] --metadata-only
./scripts/server.sh stop METADIR
```

- `METADIR` is the member's own directory. With `--metadata-only` it holds the metadata (`mdraft`),
  the member's control records, the PID file and the log, exactly where `server.sh` puts them for
  the first storage path today (`scripts/server.sh:207-222`). It holds no fragment files.
- With `--metadata-only`: exactly one path; a comma list or a `:quota` suffix is refused with a
  message; `--meta-storage`, `--quota` and `--writers` are refused.
- `server.sh` passes the flag through to `efsd` as an extra argument (it already forwards extra
  arguments); `efsd` parses `--metadata-only` beside its other options (`src/server/efsd.c:1067-1125`).

## Decided design (do not redesign)

1. **Mode source.** On first start in an empty `METADIR` the flag writes a durable marker in the
   member's format record. On every later start, and on join, flag and marker must agree; a
   mismatch, a missing marker on a non-empty directory, or a peer of the other mode is refused with
   a clear message and a non-zero exit. The mode is never inferred from an empty path, a client
   flag or the absence of writes. No migration, no in-place switch, no compatibility
   (fail closed).
2. **Fencing: the smaller change.** In this mode `server_put_session_fence` and
   `host_storage_fence_members` return success without work, because no data write is ever admitted
   on such a member. `BEGIN`, `FENCE_LOC`, `ACK`, `FINISH` and the coordinator are unchanged. See
   [my review, section A](a14-session-fencing-review.md#a-the-metadata-only-barrier).
3. **No fragment work.** Skip data-root validation, direct-I/O checks, PUT sync, data inventory,
   quota, reclaim, writers, the packer, fragment recovery and rebuild. Keep the pump, snapshots,
   session cleanup, metadata expiry, directory spreading, membership and transaction recovery.
4. **Refuse at two boundaries.** Requests that carry or publish file data, tickets, rebuild,
   packing and fragment cleanup are refused at dispatch with an errno a client can show
   (propose `EOPNOTSUPP`; say what you chose and why). The same operations reached by a local call
   or a background thread trip a guard that fails loudly.
5. **The full path does not change.** Without the flag, behaviour is identical to devel.

The seams are listed, with file and line, in Astra's own page:
[a14-source-analysis.md, "Second addition"](a14-source-analysis.md#second-addition--start-replicated-metadata-without-fragment-storage),
steps 1, 2, 4 and 5. Step 3 there (keep real certificates) is superseded by point 2 above.

## Phases, one commit each

**Phase 0. Seam map and the open question (source only, no code).**
One page: every call from metadata code into fragment storage or the data path, and back; function,
file:line, and whether it is on the start, serve, background or stop path. Use `graphify explain`
and `graphify path` first, then the cited lines.

Answer this before any code, and **stop and report on the board if the answer is yes**:
*does creating an empty regular file need data members?* I did not settle it. The analysis says a
create reserves capacity and carries a layout (`src/client/ops.c:1803-1842`), and
`src/server/raft_host.c` uses `EFS_NUM_FRAGMENTS` and the node table in many places. If a create,
open, close or unlink of an empty file needs placement on data nodes, capacity, or a node count,
that is a fourth seam, and how to cut it is a design question for me and the owner, not the
worker's call.

**Phase 1. A failing test first.** A test that starts one member with `--metadata-only` and expects
it to serve; red on devel (unknown option). Add the flag, the marker and the refusals of point 1.

**Phase 2. Start, serve and stop without fragment storage** (points 3 and 5).

**Phase 3. Fencing** (point 2), so a session can end.

**Phase 4. Refusals and guards** (point 4), with one negative test for a forbidden request and one
for a local fragment call.

**Phase 5. `server.sh`, the surface page and the guards a new option trips:**
`tests/test_cli_docs.py`, `tests/test_env_inventory.py`, `gen_settings --check`,
`docs/using/alpha-1.0-surface.md` (or the page that replaces it), `make docs-check`,
`sh scripts/rebuild-code-graph.sh` and `python3 tests/test_code_graph.py`. After touching a C
function, run every `tests/*.py` that slices it.

## Done means all of these, shown with output

1. Three members started with `server.sh ... --metadata-only` on three hosts form a cluster, with
   both Raft groups having a leader.
2. `efs-bench SEED --meta` (no `--size`) against it exits 0 **with failure count 0**; `BENCH_OK`
   prints even when operations failed, so read the count.
3. Clean stop of all three, cold restart, and the names created by a run that kept them are still
   there with the same attributes.
4. No file under any `METADIR` other than metadata, control records, PID and log; zero fragment
   and erasure-coding calls from start to stop (count them, do not assume).
5. The two negative tests of phase 4 fail the way they should.
6. A member started without the flag on a marked directory is refused, and the reverse.
7. Without the flag: the unit gate (`make -i test`) on the same host shows no failing line that
   devel at the branch point does not show (compare with `scripts/test_compare.py`).

Rates are not part of "done". If you report one, it carries host, commit, transport, both leaders
and the member the client talks to, and comes from a physical host.

## Out of scope

The owner-driven fence, RDMA for fence traffic, the fencing journal, moving files or splitting
`raft_host.c`, a metadata service separate from data members in a full cluster, any change in how a
full cluster behaves, any timeout, bound or budget.

## Rules

- **Branch:** from the devel head at the time you start, named for the task; name the commit you
  branched from. No commit to devel. Offer the branch on the board with its head, the red-before
  and green-after of phase 1, and what was not run.
- **Merge:** only by the tech lead, on the owner's yes in the tech lead's session, after my review.
- **Threads:** `raft_host.c` is threaded code. A landing needs a green thread-sanitizer run on a
  host with libtsan; the tracker lists none among the ORCD hosts and the VM that has it is not
  reachable until Jan 10. Build and run the sanitizer entry if a host has libtsan and say so;
  otherwise report it NOTRUN. NOTRUN is never a pass, and the branch then waits.
- **Hosts:** ORCD hosts only until Jan 10, through the `orcd` helper; the tracker alone decides
  which are free; check out first; every process in a screen with its log and rc file on the host.
  Paths per the tracker: on fcstor hosts source in `~/efs/src/<commit>-<tag>`, binaries in
  `/tmp/efs/bin/<commit>-<tag>`, logs in `/tmp/efs/logs/<commit>-<tag>/<run>`, the member
  directories in the assigned `/data1/NN/<run>/`. Never write into `/data1` itself.
- **Deleting:** nothing on a host without the owner's yes by exact path. Keep your run directories
  and name them in the report.
- **One writer in `src/server`** while this task runs. If another branch is known to touch the same
  files, say so before you start.
- No backward compatibility; fix code, not timeouts; no sleeps.

## Report

Per phase on the board: commit, what was shown with the output lines, what was not run. At the end:
the seam map, the branch head, the seven "done" items each with its evidence, and a list of
everything in the mode you had to guess.
