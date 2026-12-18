# K399 · isolated leader regression

**Reproduced on both pins.** Run from a checkout containing both Git objects with Python 3, tar and cc. Only the selected in-memory native test runs. Each invocation leaves two new scratch archives unpacked under the printed temporary directory. No service, mount, storage fixture or default test selection changes.

    python3 -B scripts/evidence/k399/run.py

The driver preserves exit 1. Verify both native summaries report six failures each and no control mismatch. Any other result needs review. Each executable runs only test_k399_tagged_progress in ACK window modes 0 and 1. The fixture from K399.diff (SHA256 9cc53cb78e273282d8c6c3c71b87b7520e5ed890c32f02b4a47ee57a60466c8c) adds observations of applied tags and replacement roles. The Darwin shim returns zero only for efs_log_timestamps_enabled. Tested on macOS arm64 with Apple Clang 21.0.0, -std=gnu11 -O0 -g -pthread -Iinclude.

Base 331814ec49f9b1338c39d8cfdb2b57fe47ef1b8c and count-only b3f7e539cf0793addeeddeb14bbca0f4955c7bb9 used identical generated test source (SHA256 a5c77919faeb57e42c1a7162767515891c6eb46335f1f81fe989ca5ed2f82f36). The branch-only counter test was excluded. Inspection of the diff and compiler dependencies found 51 added lines in raft.c for contact tracking, logging and counting, plus two in raft.h. The removed network_internal.h was unused. Four count-only messages reported would-step-down, term 1, heard mask 0x1. No observed election or progress difference.

| Per pin | Observed in both ACK modes |
| --- | --- |
| Healthy | H applied on all three in 6/6 setups, index 2 |
| One silent follower | Old leader 0 retained term 1 and applied S with voter 2 in 2/2, index 3 |
| Inbound cut at 0 | Old leader still role 2 at W. Voters 1 and 2 remained followers in term 1. No replacement in 2/2 through 100 further ticks |
| Bilateral cut at 0 | Old leader still role 2 at W. Voter 1 elected in term 2, voter 2 follower in term 2. Both applied R before healing in 2/2, index 4 |

X was admitted in all four cut cases. Admission alone proves no commit. The four failed step-down assertions and two failed inbound replacement assertions account for all six failures. Bilateral progress rules out a general inability of the connected pair to elect and apply. W = 8 direct ticks is illustrative. This synchronous model establishes neither live timing nor a production timeout.

No protocol decision follows. Under #218/1291 credit a validated current-term reply once on first handling, never again on drain. Require fresh contact on voter entry and re-entry. Separate leader grace and transfer ACKs from contact, preserve replication order, reject invalid terms, require both joint majorities and never advance replication on a refusal. These runs do not verify those future implementation gates, learner promotion, re-entry or timely refusal.

## Count-only membership regression · #360

Run [the separate driver](membership.py) from the repository with the same prerequisites. It uses [public Raft calls and the native test transport](membership.inc) on b3f7e539cf0793addeeddeb14bbca0f4955c7bb9 only. It archives the pin, adds the opt-in selector to the scratch harness, uses run.py's flags and disables only the log timestamp query. No default suite changes. Scratch output is retained in the printed temporary directory.

    python3 -B scripts/evidence/k399/membership.py

On macOS arm64, Apple Clang 21.0.0, the unchanged test_no_quorum_is_counted passed both ACK modes (exit 0). The new selector returned **1 with 8 failures in 24 cells**. A CONTROL diagnostic or failure of the original selector invalidates the comparison. Inspect the two separate logs.

Leader 0, term 1, role 2 throughout. After election only the leader ticks, with synchronous delivery. The original voter mask is 0xd for promotion and 0xf for re-entry. At leader age 30, voter 1 either catches up as a learner (BUSY, committed prefix 1) or acknowledges through removal to 0xd (prefix 3). Its ACK age is zero. Its normal replies are then isolated. The aged control performs this step at age 23 instead. At age 32 the leader appends the joint change from 0xd to 0x3, confirmed by one additional log index and BUSY on a second change. The committed mask remains 0xd and efs_raft_joint stays false because the joint entry remains **pending**. The counter uses log membership. Only node 1 can complete the new majority with node 0.

| Contact after entry | First loss tick relative to age 32 | Result across two histories and two ACK modes |
| --- | --- | --- |
| None, previous contact age 2 | +6 | 4 failures, expected +1 |
| Lower term 0 success | +6 | 4 failures, identical to silence |
| None, previous contact age 9 | +1 | 4 controls passed |
| Current term success at proven prefix | +8 | 4 controls passed |
| Current term refusal | +8 | 4 controls passed |
| Only new majority refreshed, old peers silenced | +8 | 4 controls passed |

The native count changed from zero to one exactly once per cell over ten ticks. The 20 old-majority-only loss messages reported heard mask 0xd. The four new-only controls refreshed node 1 again at +3 and reported 0x3 when the old majority expired. The refusal increased rejects by one, kept ACK age 2 and left match and commit unchanged. Same-prefix success reset ACK age. These comparison replies are explicit public AE_REP inputs. No private state was injected.

At the pin, src/raft/raft.c lines 198–205 require both majorities. Lines 1217–1251 and 2033–2040 record current-term contact by peer ID and later consult it for current voters. The change path at 3211 checks catch-up but does not reset that contact. The counter therefore missed five evaluations after entry. The lower-term reply did not renew credit. The re-entry case includes an acknowledgment covering removal, so it cannot attribute the inherited timestamp solely to the earlier voting period. The result establishes pre-entry credit during pending joint consensus. Committed joint behavior, queued double credit, real transport, transfer eligibility and a production timeout remain outside this test. No leader demotion or policy change.
