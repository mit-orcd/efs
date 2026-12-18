# Gap rows: VERIFIED blocking rows, reports 510–596

Devel head read: `24c5ac4f1` (`refs/heads/devel`). Reports: `alpha-32/review-*/NNN.md` (510–596; 561 read as `561-corrected.md`; 588 absent; nothing else read).

## Difference from the 105 / 47 / 58 split

- Devel has **114** rows with State VERIFIED and Blocks alpha yes. The 105 / 47 / 58 split was not reproduced.
- **102** of them have a verdict line in the reports: **34 direct** (verdict starts "Direct") and **68 gap** (any other verdict wording, per the tech lead's rule).
- **12** rows have no verdict line; they are listed in section 3.
- Front rule: a gap row is "front" when its missing assertion checks that a call told it failed did not take effect, or that a call told it succeeded keeps its result. "?" marks a row where the two texts do not settle it.

## 1. Gap rows (68)

| Row | Report | Missing assertion | State at devel | Front |
|---|---|---|---|---|
| K001 | review-2474/580 | Only a shortened 6 s stop deadline is asserted, not the 55 s production bound | VERIFIED, cell owed |  |
| K002 | review-2431/567 | Rejected tag never reaches apply: no direct check (distinct from protocol rejection) | VERIFIED, cell owed | front |
| K004 | review-2431/567 | Other nonexempt frame classes and an explicit newer-version refusal | VERIFIED, cell owed |  |
| K011 | review-2431/567 | Successful manifest not checked against durability of the span PUTs or absence of the fetch error | VERIFIED, cell owed | front |
| K013 | review-2288/514 | Cross-host abandoned-upload collection and exact cold bytes with no resurrected span; no distinct-host run found | VERIFIED, cell owed |  |
| K017 | review-2431/567 | Pub-stale refusals not matched to their successful publication; counts printed only | VERIFIED, cell owed | front |
| K022 | review-2431/567 | Follower maximum unapplied-log backlog under pressure | VERIFIED, cell owed |  |
| K028 | review-2474/580 | Eight 200,000-byte readbacks through member 16 run only when FUSE is available | VERIFIED, cell done |  |
| K035 | review-2288/514 | Distinct-host per-stripe proof, one-proof EIO control and cold bytes after rebuild | VERIFIED, cell owed |  |
| K037 | review-2288/514 | Exact reconstructed fragment and mark clearing on distinct hosts; second-loss control | VERIFIED, cell owed |  |
| K039 | review-2288/514 | Distinct-host stop and returned-spare exchange at the 10 s default; RDMA variant | VERIFIED, cell owed |  |
| K049 | review-2474/581 | GETATTR response from a running daemon over RDMA | VERIFIED, cell owed |  |
| K054 | review-2474/582 | Two-down mounted stop: nonzero daemon exit with revoke rc=-13 | VERIFIED, cell done | ? |
| K063 | review-2474/582 | Peer observation of changed mode, owner and size after same-value chmod/chown/truncate; unlink/rmdir under stale type | VERIFIED, cell done | front |
| K066 | review-2474/582 | Mounted write full count and readback at the reservation offset under the later inode-read failure | VERIFIED, cell done | front |
| K069 | review-2431/567 | End-to-end success of buffered write and close after eviction at OPEN boundaries | VERIFIED, cell done |  |
| K074 | review-2474/582 | Unresolved-point listings checked for equality with the expected name set | VERIFIED, cell done |  |
| K102 | review-2431/567 | Refused stop does not assert that it counts what blocks it | VERIFIED, cell owed |  |
| K108 | review-2431/567 | Fault or ordering check that the last apply batch is durable before its snapshot record | VERIFIED, cell owed |  |
| K110 | review-2288/512 | Verdict is a run recipe for the combined RDMA run; no gap sentence stated | VERIFIED, cell owed | ? |
| K111 | review-2474/582 | One-durable-fragment fsync must fail EIO; the driver accepts a first fsync success | VERIFIED, cell done | front |
| K114 | review-2431/567 | Mounted readdir, writer/lane views and publication status (mounted cases limited to GETCHUNKS, query, mkdir) | VERIFIED, cell owed |  |
| K121 | review-2414/558 | Harness does not match the failing assertion to the expected kill description | VERIFIED, cell owed | ? |
| K125 | review-2447/568 | fsync with insufficient durable fragments on any stripe must fail closed | VERIFIED, cell owed | front |
| K128 | review-2447/568 | Other healthy metadata calls against the same-file writer | VERIFIED, narrowed in wave 981 |  |
| K133 | review-2414/558 | Final mounted sample is taken after the peak comparison, so a late crossing can pass | VERIFIED, cell owed |  |
| K135 | review-2447/568 | End-to-end dirty retention through actual REPORT publication | VERIFIED, cell owed | front |
| K137 | review-2447/568 | Full-count and positive-progress assertion for each writer in the sustained case | VERIFIED, cell owed |  |
| K139 | review-2447/568 | None named; verdict asserts eligibility on the orphan-delete path | VERIFIED, cell done |  |
| K144 | review-2447/568 | None named; verdict asserts acknowledged bytes after catch-up | VERIFIED, cell done |  |
| K145 | review-2447/568 | Teardown assertions across every gate and caller environment | VERIFIED, narrowed in wave 980 |  |
| K146 | review-2447/568 | Close-order check across mount configurations; verdict does not say whether close returns an error when UNLOCK fails | VERIFIED, narrowed in wave 981 | ? |
| K147 | review-2447/568 | ENOSPC compared with cluster free-space accounting at the time of refusal | VERIFIED, cell owed |  |
| K148 | review-2447/568 | Dead-coordinator intents clear within 3 s per leader change | VERIFIED, narrowed in wave 981 |  |
| K149 | review-2447/568 | None named; verdict asserts victim ReadIndex ordering | VERIFIED, cell done |  |
| K156 | review-2447/568 | Deadline-bound healthy LOOKUP error joined to a cause-bearing log line | VERIFIED, narrowed in wave 981 |  |
| K157 | review-2447/568 | None named; verdict asserts lock release at successful stop | VERIFIED, cell owed |  |
| K161 | review-2447/568 | After mkdir success, operations that see the unresolved directory must answer BUSY, not a NOT_FOUND receipt | VERIFIED, narrowed in wave 981 | front |
| K163 | review-2447/568 | None named; verdict asserts stale-hint retry and fence within deadline | VERIFIED, cell done |  |
| K164 | review-2447/568 | None named; verdict asserts rmdir guard order in the exercised race | VERIFIED, cell owed |  |
| K166 | review-2447/568 | After rmdir returns 0, link and symlink (entry-add operations) must not add entries under it | VERIFIED, cell owed | front |
| K171 | review-2288/513 | Forced-snapshot-copy arm and O_SYNC arm (owed); RDMA transport | VERIFIED, narrowed in wave 980 |  |
| K172 | review-2447/568 | Ordinary write waiting for cache room behind progressing uploads (only in the separate slowqueue mode) | VERIFIED, cell done |  |
| K173 | review-2447/568 | Verdict comparison over different compaction start orders | VERIFIED, narrowed in wave 980 |  |
| K174 | review-2414/557 | Exact post-write timestamp; the final timestamp check is only a lower bound | VERIFIED, cell owed |  |
| K175 | review-2447/568 | Other Raft-waiting KV readers not covered | VERIFIED, narrowed in wave 980 |  |
| K176 | review-2447/568 | Each write after a short count returns ENOSPC | VERIFIED, narrowed in wave 981 |  |
| K184 | review-2447/568 | None named; verdict asserts stale-create resolution and one exclusive winner | VERIFIED, cell done |  |
| K185 | review-2447/568 | None named; verdict asserts exact before-or-after bytes | VERIFIED, cell done |  |
| K188 | review-2447/568 | None named; verdict asserts post-truncate size and bytes | VERIFIED, cell done |  |
| K189 | review-2447/568 | Operation pairs and shapes omitted from family AB | VERIFIED, cell owed |  |
| K190 | review-2447/568 | None named; verdict asserts peer-visible size and accepted data | VERIFIED, cell owed |  |
| K191 | review-2447/568 | None named; verdict asserts the earlier size and bytes after a failed append | VERIFIED, cell owed |  |
| K192 | review-2447/568 | None named; verdict asserts burst calls, names and bounded slot waits | VERIFIED, cell done |  |
| K196 | review-2414/557 | Deterministic mounted red; explicit rejected-transaction abort | VERIFIED, cell owed |  |
| K199 | review-2447/568 | Halted group log tuple; retries restricted to transient faults | VERIFIED, narrowed in wave 980 |  |
| K202 | review-2447/569 | Individual start-up steps have no separate time assertions | VERIFIED, narrowed in wave 981 |  |
| K209 | review-2447/569 | Mounted write after recovery from the unreadable state | VERIFIED, narrowed in wave 981 |  |
| K218 | review-2447/569 | Descriptor-based timestamp calls (futimens); worker only uses paths | VERIFIED, narrowed in wave 981 |  |
| K219 | review-2414/561 | Repeated lateness and the residual plain-decide paths | VERIFIED, narrowed in wave 981 |  |
| K234 | review-2447/569 | Exit status and reported file count in the loss case | VERIFIED, narrowed in wave 980 | ? |
| K249 | review-2414/557 | Standalone close path and all upload paths | VERIFIED, cell owed | front |
| K252 | review-2288/513 | Peer bytes and exact nonsynchronous write count after a successful flush (byte oracle for the mounted invariant) | VERIFIED, narrowed in wave 980 | front |
| K262 | review-2414/557 | Same-mount variant (test_k262_same_mount) is not in the frozen candidate run | VERIFIED, cell owed |  |
| K284 | review-2414/557 | Generic ENOSPC duration printed but not asserted | VERIFIED, cell owed |  |
| K287 | review-2414/556 | Steady-reader subcheck accepts zero completed reads; pread latency not asserted | VERIFIED, cell owed |  |
| K288 | review-2414/556 | Mutation isolates no quota-only arm; ENOSPC relies on the 8 s duration bound | VERIFIED, cell owed |  |
| K363 | review-2447/570 | Direct assertions that background rebuild and durability proof reject a corrupt fragment | VERIFIED, cell owed |  |

## 2. Front rows

**12 front:** K002, K011, K017, K063, K066, K111, K125, K135, K161, K166, K249, K252.

**5 marked "?":** K054, K110, K121, K146, K234. Each is a case where the two texts do not say whether a call was contradicted: K054 (no call outcome stated), K110 (a run recipe), K121 (the oracle, not a named call), K146 (close outcome when UNLOCK fails), K234 (unmount exit status in the loss case).

## 3. VERIFIED blocking rows with no verdict line (12)

| Row | State at devel |
|---|---|
| K003 | VERIFIED, cell owed |
| K007 | VERIFIED, cell owed |
| K008 | VERIFIED, cell owed |
| K024 | VERIFIED, cell owed |
| K051 | VERIFIED, cell owed |
| K132 | VERIFIED, cell owed |
| K136 | VERIFIED, cell owed |
| K194 | VERIFIED, narrowed in wave 985 |
| K201 | VERIFIED, cell owed |
| K250 | VERIFIED, cell owed |
| K251 | VERIFIED, cell owed |
| K253 | VERIFIED, cell owed |

