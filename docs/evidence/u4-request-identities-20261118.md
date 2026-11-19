# U4 request identities and WAIT ownership — 2026-11-19

**LOCAL CONTROLS PASS; LINUX QUALIFICATION IN PROGRESS.** No new mutation reply
cuts are enabled. Retained wire/client/FUSE ownership and close ordering are
implemented. Exact-source Linux test, product sanitizer and live recovery gates
are pending; this is not a release qualification claim.
This page changes no K114/K120 verdict, K row, status README or ledger.

Branch `u4-request-identities-20261118`, pinned base
`00d306feaf35400913ce9c24749470b11b858164`. Integration source commit:
`caea7c3d582f95af7753568e1e106816d9305f37`. The source runner later received
a source-override routing correction; production bytes are unchanged. Each
control records the actual source/header/harness/binary hashes. A fresh Linux
build of preparatory commit `5d392d9d7b7b895f830372557dc0ca19f77f1a3b` passed
on reserved ORCD fcstor011 with a private libfuse 3.16.2 prefix; it does not
qualify the integration commit. Integration build/test is now running there.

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

Current integration controls: **84 PASS** (75 family controls plus nine owner
controls): 12 candidates, eight pinned-base and three pre-integration compiled
runtime assertion comparisons, 24 harness sanitizer controls and 37 compiled
assertion-killed mutants. Current output is
`work/raw/20261119-integration-routed-controls/` and
`work/raw/20261119-integration-owner-controls/`. The three integration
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
four community-label tests. Graph: 21090 nodes, 89239 edges, eight navigation
checks, 2344 unresolved calls. Parser warnings and modeled-edge gaps remain;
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

Private source/dependency/build trees are under
`/tmp/efs-U4-fcstor011-20261119-u4-b0634e0d79f2`; short temporary paths under
`/tmp/efs-U4-t-b0634e0d79f2`. Durable receipts/logs are outside Git under
`/home/erbmi1/efs-artifacts/U4-20261119/u4-b0634e0d79f2` and locally in
`work/raw/`. Reservation remains active while qualification runs. No protected
17432–17435 listener or existing cluster/data root was used. No live mount has
yet been launched by the U4 qualification driver.

Failures retained include the incorrectly framed initial gzip export, initial
system-libfuse 3.10 header build refusal, uppercase screen launch/outer timeout,
and incremental dependency-staging build. The fresh preparatory build passed
using the private 3.16 prefix from its first compile; the incremental success
is not qualification. Integration exact-source Linux build/test is in progress.
Product sanitizers, live lost replies/duplicates after later operations,
leadership/replay/restart, HOLD GC/close-step drain, WAIT cancel, shutdown and
quiet-host timing remain pending. No K114/K120 closure is claimed.

Local harness threads joined; ordinary temporary trees self-clean. Raw sources
and binaries remain outside Git for the open investigation. No foreign cleanup,
merge or push occurred. Shared checkout is read only; no foreign state restored.

Overlaps sent under direct user authorization to U2/U3 include inode_rpc and
client_internal retained owner, scalar SETATTR/XATTR/HOLD/lock helpers, host
pack/apply/group/queue functions, append_plan/mtime and narrow opid_item EXCL guard.
No sibling merge. Final branch/head, raw-root SHA manifest digest, source equality,
commands and exact cleanup/NOTRUN summary are in the external handoff.
