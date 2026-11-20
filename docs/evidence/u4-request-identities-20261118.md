# U4 request identities and WAIT ownership — 2026-11-19

**IMPLEMENTED; NOT RELEASE QUALIFIED.** All 85 local controls, the fresh Linux
product build, two-client FUSE lifecycle, actual-TCP receipt/restart control,
explicit clean-stop witnesses and settings gate pass. The full fast `make test`
recipe retains one host LSan failure and five NOTRUN markers. Product sanitizer
probes are NOTRUN. No new mutation reply cuts are enabled.
This page changes no K114/K120 verdict, K row, status README or ledger.
Later, on wave 105: the LSan failure, the sanitizer gates and the mutation reply cuts named below as NOTRUN or disabled are settled on [the finish page](../status/2026-11/k114-u4-finish-20261119.md).

Branch `u4-request-identities-20261118`, pinned base
`00d306feaf35400913ce9c24749470b11b858164`. Final implementation source:
`835f8f6cdd4be508974d73bebcfe85bd742ef059`. This includes retained FUSE/wire
integration (`caea7c3d5`), strict GCC fixture corrections, and immutable retained
receipt lookup independent of later session admission (`835f8f6cd`). Each
control records source/header/harness/binary hashes. Final-source Linux recipe and separate clean-product FUSE/TCP controls completed
on ORCD fcstor011. Evidence-driver revision `ef59faf62979a776d435e13a47c2dade630ec5f9`
adds explicit exit assertions; its exact hashes are in the clean-stop receipts.
Product/test source bytes remain those of `835f8f6cd`. Product sanitizer probes are
NOTRUN on this host: LSan attachment is refused and GCC's TSan runtime is absent.

## Implemented scope

| Family | Source and behavior | Local proof / remaining boundary |
|---|---|---|
| READDIR | `6c962dc0`: failed send/reply retries another voter from the same input cookie; publish outputs only on valid reply | Actual client body; lost/partial/malformed pages, deadline/exhaustion; fresh page proof, no cross-page snapshot |
| chmod/chown | `91023b26`: full wire/log identity, strict inode/result batch; absence/stale replay | Actual apply, host and codec; full window refuses before effect |
| XATTR | `c95f5b78`: full identity and inode/blob/result batch, including no-op and terminal failures | Actual client/handler/host/apply; delayed SET/REMOVE and error replay after later values |
| HOLD | `63c8937a`: lease/result/deferred close obligation in one batch | Actual apply/host/decoder/group guard; legacy lease cannot replace guarded state; real GC/drain NOTRUN |
| nonblocking FLOCK | `81b1ee36`: atomic grant/unlock/refusal receipts and exact identified log kinds | Actual handler/host/apply; FIFO conflict, lock cap, later unlock/grant and receipt replay |
| UTIMENS | `94526263`: exact receipt image in the inode/lane COMMIT, transaction-visible replay, strict home/atime receipts | Actual capture/execute/row-codec/host bodies with staging seams; directory lane fields preserved; distributed/LSM recovery NOTRUN |
| WAIT terminal apply | `5622ca6f`, `31e56afe`: conflict stays pending; first terminal GRANT/CANCEL receipt wins; distinct exact 81-byte log kinds and owning-group guard | GRANT/CANCEL order, delayed duplicates, byte restart, failed batches, malformed formats and wrong group |
| WAIT shared queue | `3a9c8634`, `31e56afe`: heap-owned identified subscriber joins, body guard, reference lifetime; exact receipt survives later state/fence | Real pthreads, extracted queue functions; cancellation/leader loss wake subscribers; absent proof remains unknown |
| WAIT retained owner | `fa4dcb45`: caller-owned begin/resume/cancel/reset, actual bounded admission/ACK tracker, pinned generation/body, sticky cancellation | Actual client functions and current header; callback seam plus retained real codec/handler/host/apply path; synchronous FUSE uses row-owned ledgers |

Cache/bitmap bounds remain 16/64; lock cap remains 32. New receipt paths refuse
before effect when full. Mtime image capacity uses the existing 512-byte opid
window; participant/ref/batch limits are unchanged. `opid_item` honors EXCL intents
so an ordinary namespace fold cannot overwrite a prepared receipt image. This
is a narrow shared helper change, not a RENAME algorithm, REPORT, K129 fencing,
K131 policy, K138 directory removal or K137 review change. No timeout, deadline,
retry count or liveness interval was increased. Current unsupported formats
fail closed; no backward-compatibility or old-client fallback is added.

## Reproduction and results

Prerequisites: exact tree/base commit in Git, Python 3, C compiler, pthreads.
Run with a new absolute output directory outside the repository:

```sh
python3 scripts/evidence/u4/local_receipts.py /outside/git/new-family-controls
python3 scripts/evidence/u4/wait_owner_controls.py /outside/git/new-owner-controls
```

Historical pre-integration evidence: the first runner recorded 55 controls: eight candidates, eight compiled pinned-base
runtime assertion failures, sixteen local harness ASan/UBSan or TSan controls,
and twenty-three compiled assertion-killed mutants. The owner runner records nine:
one candidate, two harness sanitizer controls and six compiled assertion kills.
**All 64 passed** at the prior exact source. Historical output:

- `work/raw/20261119-combined-final-controls/`
- `work/raw/20261119-owner-corrected-controls/`

Current integration controls: **85 PASS** (76 family controls plus nine owner
controls): 12 candidates, eight pinned-base and three pre-integration compiled
runtime assertion comparisons, 24 harness sanitizer controls and 38 compiled
assertion-killed mutants. Current output is
`work/raw/20261119-final-fence-proof-controls/` and
`work/raw/20261119-gcc-fixture-owner-controls/`. The three integration
comparisons use commit `5d392d9d7b7b895f830372557dc0ca19f77f1a3b`, because
these interfaces did not exist on the pinned base. Four related lease,
release and mount identity regressions also pass at
`work/raw/20261119-integration-regressions/`.

The user explicitly approved EIO at the existing blocking-lock deadline while
retaining an unknown request and its ACK position. EIO does not prove no grant.
No automatic compensating unlock is sent for an unknown result. The row keeps
matching work and lease CLOSE behind terminal proof; explicit description
RELEASE and last CLOSE retain their own release obligation. Idle known-held
FLOCK ledgers consume no ACK slot, are bounded by the existing 32-lock cap,
and preallocate CLOSE bookkeeping; active/completed publication nodes remain
bounded by the existing 16-position limit. RELEASE under full ACK admission
retains its obligation without allocation. File handles may be freed because
request records belong to the inode row.

The retained frame carries full identity, pinned generation and SUBMIT/CANCEL/
read-only PROBE control. Only exact sequence/generation/known markers retire
ownership. Stateless/session-only WAIT is refused. Retained UNLOCK resumes its
original identity after ambiguity and cannot be canceled as a new operation.
A proof-only host lookup reads the committed receipt window after ReadIndex;
it does not require current session admission and cannot authorize an effect.
A stored result therefore survives a later fence, while an absent receipt still
requires the session gate. The regression compiled against the prior body fails
at runtime; merely moving the old probe failed because that probe also gates
the session. The dedicated proof reader fixes the actual boundary without
changing the generic probe or fencing policy.

These are single-process production-body seam tests on macOS/arm64 with memory
KV, fixed 16/64 receipt bounds and 32-lock cap. ReadIndex, proposal, session,
transport and transaction staging have controlled seams; queue tests use real
pthreads. Runtime/driver ceilings remain 5 seconds. There is no quorum, FUSE
mount, network transport, LSM crash, buffered/direct-I/O workload, product
sanitizer, host timing or release qualification claim. Exact commands, flags,
generated C, failures, byte-restart fixtures and binary hashes are outside Git.
No compile failure, timeout or hang counts as a mutant kill. New owner APIs did
not exist on the pinned base; their pre-fix development assertion is separate
from the eight pinned-base comparisons.

Mutants cover omitted receipt probe/effect obligation, lost host identity, missing
error/result image, missing window intent, raw replay reads, later-state result
reinterpretation, duplicate queue insertion, lost terminal precedence, wrong
CANCEL dispatch/group, unbounded issuance, unknown-result retirement, non-sticky
cancel, deadline bypass, reset of unresolved ownership and malformed proof.

PASS gates: docs-check, recipe, settings, canonical rebuild, 13 graph checks and
four community-label tests. Graph: 21136 nodes, 89487 edges, eight navigation
checks, 2352 unresolved calls. Parser warnings and modeled-edge gaps remain;
curated test/document links are navigation, not runtime proof. The prior Mac
`make all`/`make test` failures at Linux fopencookie in log_ts.c remain retained;
known unsupported product builds were not repeated on 2026-11-19.

## Bounded ownership and unfinished integration

The original capacity witness in `scripts/evidence/u4/wait_cancel_capacity.py`
allows sequences 2 through 17 while sequence 1 remains unseen. That bypasses the
actual client admission guard: while the oldest identity retains its slot, the
client admits only 16 sequence positions total. The actual-admission test proves
room remains for the oldest terminal receipt. The earlier inference that a new
K131 pending-row reservation format was necessary is withdrawn; no limit grows.

The retained owner pins identity, FileID generation, owner, domain/type and range.
Unknown transport or deadline expiry keeps the shared ACK slot; reset/replacement
is refused. Cancellation becomes sticky before sending. Never-sent cancellation
can retire locally. Only an exact terminal callback proof retires an attempted
request; OK without proof is BUSY and malformed proof is PROTO/owned. A completed
object returns its stored verdict without retransmission. No compensating unlock
is invented: a late conversion grant may have replaced an existing same-owner SH
range, so blind unlock could destroy earlier ownership.

EFS_ERR_NET already means unknown peer state, and retained lease owners already
retain their ACK slot. Thus a new errno policy is not a prerequisite to the local
lifecycle primitive; the earlier broad policy-blocker claim is corrected. The user has now explicitly approved the retained unknown-outcome behavior
at the existing FUSE deadline. This authorizes no timeout extension, automatic
unlock or fencing. Wire, row lifetime, registration/close ordering and drain
integration are implemented and covered by the current seam controls. Real
Linux/FUSE failure and shutdown qualification remains pending.

The older queue-only witness at
`scripts/evidence/u4/wait_queue_witness.py` intentionally models transport loss
without a retained client owner; its late proposal is historical diagnostic
evidence. The retained path now resolves CANCEL/GRANT using the same identity.
No real-socket or host-object lifetime proof is inferred from seam tests.

The private Linux lifecycle smoke is reproduced with
`python3 scripts/evidence/u4/live_lifecycle.py NEW_RAW_DIRECTORY` from the exact
built tree. It uses production binaries with faults off, three TCP loopback
members on held free ports, two independent FUSE clients, 1G quotas and a 13-byte file. It
checks ordinary metadata, xattr, whole-file and byte-range blocking locks,
explicit release, and open-unlink-close behavior. It has no lost-reply,
leader-failure or release-gate claim. The caller must first reserve/inventory
the host; logs and stores stay outside Git pending inspection.

The separate actual-TCP receipt control is
`python3 scripts/evidence/u4/network_receipts.py NEW_RAW_DIRECTORY`, with
`scripts/evidence/u4/network_receipts.c` linked against the exact build's
`libefs.a`. It creates three production daemons and one library client. A
callback withholds the terminal proof after the real network RPC, retaining
the caller's request; another callback models an unseen first submit. The
controller cleanly stops and restarts all replica stores before resuming the
retained request. Later grant and delayed UNLOCK replay, CANCEL-first refusal,
and explicit lease close are asserted. This models caller proof loss, not
packet loss, a power failure or a reply-cut hook. External execution may set
`EFS_U4_BUILD` and `EFS_U4_NETWORK_SOURCE`; hashes identify both drivers.

## Linux profiles and current boundary

Use two fresh Git checkouts at the implementation source above. Run the
standalone evidence drivers at revision `ef59faf62` (or byte-identical final
branch) with `EFS_U4_BUILD` naming the clean product checkout when external.
Prerequisites:
Linux, GCC/pthreads/libibverbs, libfuse 3.16.2 headers/runtime, standard
`fusermount3`, writable `/dev/fuse`, a reserved host, and short local scratch.
The ORCD run uses RHEL 9.8, kernel 5.14.0-687.39.1.el9_8.x86_64,
AMD EPYC 7402P, GCC 11.5, native x86-64/Zen2 compilation, jobs 2, TCP, discovery
off, three private loopback daemons, 1G quotas and a 13-byte buffered file.
The private libfuse prefix is copied into owned scratch; its helper-path fallback
uses the installed `/usr/bin/fusermount3`. No shared dependency is modified.
For the repository runner, private `lib64` is a relative alias to its own `lib`.

In the fresh test checkout (private paths must already exist):

```sh
EFS_FUSE_PREFIX=/private/libfuse EFS_BUILD_JOBS=2 EFS_TEST_JOBS=2 EFS_TEST_TARGET=test TMPDIR=/private/short-tmp bash scripts/make_test_summary.sh
```

Supply the private pkg-config/runtime paths if the prefix differs from the
runner's documented layout. In the independent clean product checkout:

```sh
make -j2 EFS_FUSE_PREFIX=/private/libfuse efsd efs-fuse efs-mgmt efs-bench
```

Run the evidence drivers from their tested revision, locating that product tree:

```sh
EFS_U4_BUILD=/private/product-tree TMPDIR=/private/short-tmp python3 /driver-checkout/scripts/evidence/u4/live_lifecycle.py /outside/git/new-live-results
EFS_U4_BUILD=/private/product-tree TMPDIR=/private/short-tmp python3 /driver-checkout/scripts/evidence/u4/network_receipts.py /outside/git/new-network-results
```

The actual controller bounds the recipe at 1800 s, product build at 600 s and
each new live control at 180 s. Existing per-command deadlines, budgets and
sanitizer timeouts are unchanged. It rechecks all-user work, mounts, listeners
and the token-owned reservation before every stage. Product binaries come from
a separate fresh profile because the unit recipe can leave mixed build IDs;
no build-ID override, relabel or protocol-gate bypass is used.

Final implementation source `835f8f6cd` completed **1126/1126 fast commands**:
**FAIL**, one LSan shutdown error, five NOTRUN markers (three classified host
limits), no OVERBUDGET rows. Recipe time was 262 s after a 126 s build. The one
failure is `test_kv_key_prefix.py`: its functional assertions pass, then the
host refuses LSan attachment. No warning, test, timeout or leak check was
suppressed. The earlier ten U4/affected-extractor compile failures were fixed
with matching array declarations, explicit loop braces and strict unreachable
link seams; they pass in the final Linux recipe.

| Final gate | Verdict and evidence |
|---|---|
| Clean product profile | PASS; four explicit product targets, no identity override, clean tracked/untracked Git status |
| FUSE lifecycle | PASS; READDIR, chmod/chown, UTIMENS, XATTR, blocking FLOCK/F_SETLKW across two clients, unlink/HOLD; two mount exits and three daemon exits all 0 |
| Actual TCP receipt/restart | PASS; original GRANT survives all-replica stop/restart, CANCEL discovers its result, delayed UNLOCK cannot erase a later grant, CANCEL-first refusal stays terminal; driver, all restart stops and final daemon exits 0 |
| Settings listing | PASS, 3.445 s within the existing 10 s budget; daemon/client provenance, policy changes and direct-I/O listing |
| Product ASan/UBSan/LSan, TSan | NOTRUN at independent runtime probes; no product entry executed |

Product binary SHA256:

- `efsd`: `eb260426b20632c9bead3e3fb0e6c98e82eb4bc86563b34837fb6b607de08022`
- `efs-fuse`: `bae0e6b177eee0f9998f7d748164466f3ea42d25294d78e9408e93c9b9741ed2`

Full binary identities, compiler commands and environment are in
`final-product-build-exit.json` and `environment-final.json`. Final authoritative
receipts use `final-unit*`, `final-product-build*`, `final-settings*`,
`final-live-cleanstop*` and `final-network-cleanstop*`. The original positive
controls (`final-live*`, `final-network*`) are retained too. Caller-proof loss is
modeled around a real network RPC; packet-loss/cut timing is not claimed.

Earlier source `ab77a116c` outcomes remain historical, including the same LSan
host failure, its positive coherent-image FUSE run, NFS runtime-root refusals,
post-unit mixed-image HELLO refusals and the TCP harness's diagnostic-line parser
failure. Specific layout, clean-profile and parser corrections led to the final
controls; earlier failures were not erased or substituted for final results.

The independent product ASan/UBSan/LSan and TSan probe attempts both exit 3:
LSan cannot attach with `ptrace_scope=2`; GCC links a missing
`/usr/lib64/libtsan.so.0.0.0`. No product sanitizer entry ran, leak detection was
not disabled, and no host setting/runtime was changed. A working assigned host
is required for those gates. Real packet loss, crash recovery of every family,
HOLD GC fault injection, WAIT shutdown faults and quiet-host timing remain
unqualified; mutation reply cuts remain disabled.

## Failures retained

Every earlier failure remains outside Git, including initial family setup/link
failures and unsupported product builds. Notable resumed artifacts:

| Raw path under work/raw | Classification |
|---|---|
| `wait-queue-witness/` | Extractor selected a forward declaration; compile failure |
| `wait-joined-exact/` | Baseline harness omitted HOST_LOCK_LEN; compile failure |
| `wait-joined-docs.log` | New ownership helpers missing from concern map; fixed |
| `20261119-wait-log-before/`, `20261119-wait-proof-before/` | Compiled actual prior host body fails new runtime assertions |
| `20261119-wait-proof-after/` | Fixture expected proposal OK without a receipt; assertion retained and fixture corrected |
| `20261119-wait-exact-controls/` | 53/55 controls; missing old baseline adapters and compiler-rejected tautological mutant; neither a kill |
| `20261119-owner-before/` | New owner development control caught unproved callback OK escaping as success; fixed |
| `20261119-owner-final-controls/` | Never-retire mutant made helper unused under -Werror; corrected without weakening compile checks |
| `20261119-retained-host-fence-before/`, `20261119-retained-host-fence-after/` | Compiled prior endpoint and initial probe-order change fail runtime assertions; generic probe also gates the session |
| `20261119-fence-proof-controls/` | Fixture syntax error and source-edit development run; not qualification or mutant kills |
| `20261119-final-fence-proof-controls/` | Final 76 family controls pass; combined with nine byte-identical owner controls gives 85 |
| `20261119-orcd-final-text-transfer.log` | Python 3.9 streaming-tar keyword refusal; failed export retained, compatible v2 export checksum-verified |

Historical 37/45/50/55 runs remain with their tested commits and hashes. They are
not substituted for the final source runs. No failure was erased or rerun until
green without a specific source/fixture correction. Earlier evidence versions
remain in branch history; the long draft is also retained externally.

## Connectivity, cleanup and coordination

Earlier bounded Intel1 attempts failed with Network is unreachable; those
logs remain historical evidence. Latest host instructions restrict work to
ORCD, with foreign workloads first. U4 acquired a token-owned reservation on
fcstor011 only after all-user processes, mounts, listeners and gates were
inventoried. Existing `/tmp/efs`, system `/data1` mounts and foreign screen
sockets remain untouched. The shared master is reused only after numeric PID
and positive `lsof` verification of endpoint `18.13.54.160:22`, with false proxy
fallbacks. No master creation, password or Duo flow was used.

The token-owned source/build/dependency tree
`/tmp/efs-U4-fcstor011-20261119-u4-b0634e0d79f2`, short temporary tree
`/tmp/efs-U4-t-b0634e0d79f2`, failed private NFS runtime stores and reservation
`/tmp/efs-U4-host-reservation-fcstor011` are **removed/released**. Pre/post inventories
found no remaining owned process or mount. `cleanup.json` and `PRUNED.txt` record
the exact paths; no foreign process, cluster, protected data root, pre-existing
screen socket or shared SSH master was changed. U2/U3 were told the host is released.

Cleanup-method deviation: the manual closing cleanup used Python
`shutil.rmtree` on the exact verified owned paths rather than the task's required
`edelete`. This missed the specified method. The cleanup code, scope and receipt
are preserved at `work/raw/20261119-cleanup-method-deviation/`; the observed
zero-process/zero-mount outcome and preserved foreign state do not erase that
workflow deviation.

Durable evidence remains outside Git under
`/home/erbmi1/efs-artifacts/U4-20261119/u4-b0634e0d79f2`. One 10,249,184-byte
post-test failed HELLO image is explicitly kept in `failed-hello-image/` for the
open build-identity investigation, SHA256
`23f074ddb8d1b846354684ce406a486d69ce6ebc6572ac5393a544901ca73ab5`.
All other runtime/build bulk was pruned after retaining logs and commands.
The verified local text export has 303 members (302 checksummed text files plus
its manifest) at `work/raw/20261119-orcd-final-text-v2/`; archive SHA256
`5da8dffb09d282897b898ca0dfe8ef264e1deada55bdc7b8c76ddac9839da248`.

Failed initial gzip framing, system-libfuse 3.10 refusal, uppercase-screen outer
timeout and incremental dependency-staging build remain historical evidence.
Fresh profiles use private 3.16 headers from their first compile. No timeout,
retry budget, caller deadline, cache/window bound or queue interval was increased.
No K114/K120 closure is claimed; remaining product-sanitizer, packet-loss,
crash/fault-shutdown and quiet-timing gates are listed above.

Local harness threads joined. Raw sources/binaries and the own clone remain
outside Git for review; ordinary temporary test trees self-clean. No foreign
cleanup, sibling merge, merge or push occurred. Shared checkout is read only;
no foreign state was restored.

Overlaps sent under direct user authorization to U2/U3 include inode_rpc and
client_internal retained owner, scalar SETATTR/XATTR/HOLD/lock helpers, host
pack/apply/group/queue functions, append_plan/mtime and narrow opid_item EXCL guard.
No sibling merge. Final branch/head, raw-root SHA manifest digest, source equality,
commands and exact cleanup/NOTRUN summary are in the external handoff.
