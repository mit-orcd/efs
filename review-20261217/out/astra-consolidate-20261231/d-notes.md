**Five scoped repairs are committed. K553 already works with the new directory key. K568 and K581 do not meet the requested change conditions. K592 and K670 still fail.**

| Note | Shown on joined head | Cause and site | Disposition | Commit | Tests |
|---|---|---|---|---|---|
| D1 K674 | Apple cc rejected empty if at 2887 | src/meta/metadata.c, efs_export_unlink_name_ex left a condition without a body after remove_inode_slot | Removed the single line | `bab72fe12972` | Empty-body error cleared, 7/7 metadata units passed. The K637 totals case still reported 44 known bad times |
| D2 K493, K592, K677 | Hygiene identified exactly two bare mkstemp calls | main in the two fragment units used unregistered log paths. K493 already uses efs_test_mkdtemp | Registered both logs and left their lifetime to the fixture. The separate K493 lost-store test is still red | `6a2f0a28f825` | Hygiene PASS locally and on Linux, 2/2 storage units passed |
| D3 K553 | Package test aborted at image length. Kind 70 test executed with all three lengths 96 | src/meta/txn.c already sizes directory REDUCE to EFS_META_LANE_BYTES. meta_apply/mtime.c and raft_host.c use the directory key | gone with the new metadata database | No change | Regular mtime barrier and current-key variant PASS |
| D4 K413 | Before, 3 admits, last node 5, silent retry set a mark. After, fourth placement 6/2/3, silence left no mark | src/client/write.c, put_fragments_parallel_body capped quota retries at stripe width. put_fragments_parallel_run merged stale and fresh answers | Bound quota movement by the maximum spare count and the existing wait. Retain separate outage limit. Only fresh full replies renew placement marks | `bddc01119b80` | K147 PASS, two 16-member extensions PASS, client/write 136/136. TSan 204/206 as in B |
| D5 K481 | A BUSY, C two PUTs. Four mounted fsync EIO after 30 s | src/client/put_window.c, put_win_wait_marked knew only about success and close. write.c kept refusals in the uploader | Propagate an exact snapshot refusal. Preserve the owner's retry and guard the result across close | `404c0a326145` | A and C QUOTA, one PUT. B1/B2 BUSY. 136/136 units, K147, K423, K176, full_store and focused TSan PASS. TSan 204/206 as in B |
| D5 K683 | Refused connect and unanswered connect both used 60 s. A queued reply won | src/client/node_cache.c, node_exchange hid refusal among other failures. conn_await used only the outer limit | Cut just the waiting COMMIT on a fresh refusal, preserve a queued reply and share the shorter bound across receive and retry | `191ce4eab304` | 5/5 modeled waits, 69/69 units, live COMMIT in 6.09 s. TSan 204/206 as in B |
| D6 K568 | One old chunk 63 fragment on the stopped member at 120.05 s. Two new chunk 63 objects rebuilt | src/meta/meta_apply/publish.c, publish_inner_as keeps the base for appended spans. No supersession record until a fold | Written up. A deletion predicate in reclaim.c or store.c cannot retire a live reference | No change | Mounted readbacks PASS, old-file assertion FAIL. Split, rebuild, fold model PASS |
| D7 K581 | Stop rc 1, Python still using mount. Process alive at 724.15 s | scripts/client.sh, cmd_stop refused before control request. tests/live/k581_unmount_wait.py waited regardless | Written up. No unbounded client shutdown wait shown | No change | Debug trace and stack captured. Ordinary retry after recovery and close exited 0 |
| D8 K592 | test_store_gc, normal and unlimited, aborted on +1. Same d173_store_gc assertion in both sanitizer lists | src/server/store.c, read_file_bytes logs excess length and keeps the payload and record. tests/test_store_gc.c, test_identity expects rejection | Written up. No D8 source file authorized, competing expectations retained | No change | Two reads each at +1, +100, +4096. Verified bytes and digest, one log, zero new refusals at each size |
| D8 K670 | test_k670_bench_ok.py returned 1 without BENCH_FAIL on a closed port | src/client/efs_bench.c, main returns from discovery before a result line and prints unconditional success after the worker loop | Written up. Run by name. No D8 source file authorized | No change | Closed-port assertion FAIL in B and C. Live zero-transfer measurement NOTRUN here, only reported in grok/118 |
| D8 K252, K249 | Long list exited 77 twice | Plain efs-fuse omitted both fault hooks | Required build supplied separately on join 12 | No change | 8/8 K252, 3/3 close and 3/3 fsync K249 |

### D3 · Evidence for an existing fix

The old --directory-reduce fixture writes a file-lane key and explicitly expects 48 bytes. Its following capture looks up the directory-lane key. That mismatch explains the assertion on the joined tree. Only in a scratch copy I changed the key builder inside directory_reduce and checked EFS_META_LANE_BYTES. The real transaction, capture and execution then produced `REDUCE=96 captured=96 proposed=96 execute=0`. The file-lane 48-byte minimum remains unchanged. The old manual command still fails as shipped.

### D4 · Placement bounds

The original package test is part of merge 9. A fresh refusal now permits another ticket if every refused slot can move and the original budget remains. The outage control stayed at three admissions and BUSY at one. With the full 16-member model, 13 refusals followed by an acceptance used 14 tickets. Refusing the last candidate too ended in QUOTA after 14. When a prior full reply is followed only by silence, the earlier quota verdict still prohibits a degraded acknowledgement. It does not provide fresh evidence for remarking or moving the slot. The silent model therefore ends in QUOTA, with no new placement mark. The fresh model placed all three fragments.

### D5 · K481, matching the waiting flush

The upload thread could continue to seek space after a refusal. Its caller waited for a successful record or a close. The deadline won with BUSY, or a close led the flush to send the same dirty bytes again. The signal now identifies the exact inode, chunk and snapshot order. Two fresh quota refusals on a placement without enough spares wake its waiters early. A terminal quota result is also passed through. A single transient packing refusal keeps the original recovery opportunity. A waiter retains the result across a concurrent window close and a successful mark takes priority. No wake from an unrelated file, chunk or sequence qualifies.

The original fixture supplied a hardcoded wait result. It now exercises put_window.c with progress.c, checks the same four expected answers and still rejects the deliberately broad mutant. Three PUT slices supply the new call, including a producer assertion for the correct order and a single notice per upload. The write-path index registers the new function. All executable product edits are in src/client.

In the mounted 1 GiB-per-member case the first failure occurred at 2148532224 bytes issued. Four fsync calls returned errno 28 in 10.148–10.778 ms and four closes in 0.036–0.091 ms. At that point statvfs still reported 97517568 available bytes. The member logs confirm 24 explicit refusals. This is an earlier stopping point than the C run at zero available. The K423 1536-file burst fit without a refusal. K176 held-file fsync and close both recovered after quota was freed, as did new writes.

### D5 · K683, COMMIT evidence

An independent declaration probe that got ECONNREFUSED had set node_refused. It returned the same verdict as a timeout. COMMIT intentionally ignores the shared no-connect mark, and so consumed the enclosing 60 s. It now sees the current probe's actual refusal. Before shutdown it looks for a completed RDMA message or readable TCP data. The branch makes no mute or down declaration and leaves unrelated connections alone. A refusal proves no data durable. The existing idempotent transport retry can obtain that proof.

The modeled refused connection had 59 probes before and one after, with one shutdown at 1000 ms. The unanswered connect used 30000 ms, or 9500 ms when the parent was shorter, without shutdown. The TCP and RDMA queued cases both completed with verifier 4, one proof and no cut. These timings are from a simulated clock. The mounted test stopped a member that had accepted a COMMIT. Its 6.09 s and successful readback exercise the existing silence path. A live ECONNREFUSED race was not injected.

### D6 · K568, why the last object was retained

**The missing step was publication of a full replacement for chunk 63.** The file initially had exactly one object for each of chunks 0–71. On member 3, the survivor was `4097/0/63.1.224380840949757919`. Its generation also remained on both continuously running members. The joined run counted 72 files per member for 9 MiB at 128 KiB per chunk. The package counted 54. The programs do not establish that the package survivor was this same chunk.

The client logged degraded PUTs for chunk 63 at 17:20:14.375 and .390 UTC, generations f785d9ba6f822b0f and e375db3539942f06. At 17:20:27 member 2 saw pending 36 + 35 and 71 removals. At 17:20:41.495 and .502 the leader rebuilt **both** chunk 63 generations on member 3. In raft_host.c, dg_one checks efs_meta_degraded_live before doing this. Recovery reported 73 rebuilt, 0 superseded. At 17:20:43 the queue was empty and the removal count was still 71. No delete, sweep, reap or ack errors. Member 3 started with an empty reclaim journal and also reported 71 removals.

The observed counts and two live generations are consistent with two disjoint spans over the prior base. The live log did not capture their exact offsets. In src/client/write.c, span_of permits a partial run that does not overlap an earlier span. In src/meta/meta_apply/publish.c, publish_inner_as appends each such span and keeps the base. Only a replacement image queues the old distinct objects via gc_queue. Clearing a rebuilt live mark in meta_apply/gc.c creates no GC work. The controlled run used the production metadata routines on an in-memory KV, splitting 128 KiB at 126976 as an example. It measured two marks and zero GC records, then zero marks and zero GC after both rebuilds. Publishing a new full image with the observed span count and sequence immediately queued generations 101, 102 and 103.

The normal path is host_gc_records in raft_host.c, server_reclaim_accept and deleter_main in reclaim.c, then server_gc_superseded_delete and the checksum check in store.c. It has no authority to erase a referenced base. If complete coverage must release it promptly, make span_of request a full image when the new run and committed spans cover the chunk. Preserve the existing generation and span-sequence checks and test holes, races, replay and a returning member before adopting that change. A background fold would also need an authoritative view and conditional publication. Both exceed the permitted one-condition edit.

### D7 · K581, the stop never reached the client

**The fixture was waiting for a process it had left running.** The split-host version preserved the package's order. A single 262144-byte write by PID 1587966 went to inode 4161537 without fsync. Both 128 KiB parts reported successfully with sync=0 at 17:30:23.664 UTC. The two stopped voters were confirmed about 29 s after the write. This run therefore does not measure the drain of two still-dirty parts.

In tests/live/k581_unmount_wait.py lines 28–48, fd stays open across the stop request. scripts/client.sh cmd_stop checks /proc for cwd, root and descriptors. It reported “in use by: python3(1587966)” with the same PID as the WRITE and returned 1 at lines 307–310. The normal efs-fuse --stop invocation at line 331 was never reached. The package waits up to 900 s for the process even after this result and closes fd only later.

The 90-second SIGUSR1 stack of TID 1587944 was in libfuse's fuse_session_loop_mt_312. The return address 0x409378 maps to efs_fuse_main_mt in src/client/efs_fuse/main.c, line 1734, just after the session loop call at 1732. The client was still serving after 724.15 s. With voters restored and fd closed, normal stop detached the mount and the client exited 0 with no outstanding PUT tickets.

The fixture should print both streams and check the stop return immediately. It should time process exit only after a successful request, close the descriptor in a finally block and record close latency separately. Testing a dirty drain also requires confirming the data remained dirty at the start of the measurement. Keep the normal in-use protection. No evidence from this run supports changing client wait limits.

### D8 · K592, two expectations for the same disk layout

**Both sanitizer aborts and both fast-list aborts are the same assertion.** Join 10 added the check at tests/test_store_gc.c:106. It wants EFS_ERR_FRAG_FORMAT with no sum and an increased refusal count at one extra byte and at an extra page. It aborts at the first length. Join 12 added logging and a positive check at 100 extra bytes. That later package explicitly retained successful reads. read_file_bytes issues one aligned read for the expected payload and tail. An overlong file can fill that request exactly. fstat sees the additional bytes, the diagnostic is rate-limited by file identity, and the caller still verifies the record and payload.

Three scratch variants of test_k592_fragment_longer each read twice. Sizes 69633, 69732 and 73728 each produced one log against expected size 69632, intact bytes and digest, and unchanged refusal count. This also checks the extra page that the abort prevented test_identity from reaching. The latest TSan d173_store_gc.out shows the same line 106 failure at size 69633.

To carry the later package's read policy forward, update the excess-tail block of test_identity to verify successful reads, the exact original data and sum and no refusal increment for both lengths. Keep the swapped identity, corruption, short record and old format tests. Retain the rate-limit assertion in the separate K592 test. If excess data must instead disqualify a fragment, that requires a decision to change read_file_bytes and the grok/119 contract together. Recovery has its own file-size proof. No length-specific workaround was applied.

### D8 · K670, reporting an unsuccessful network benchmark

**The closed-port path exits with a correct failure status but no result on stdout.** tests/test_k670_bench_ok.py starts three voters, then deliberately targets a fourth, bound but non-listening port. It checks stdout for no BENCH_OK and a BENCH_FAIL and requires a nonzero exit. efs-bench printed the discovery diagnostic on stderr and returned 1. src/client/efs_bench.c main lines 2070–2078 return before the network workers run. This explains the test without needing to stop a real member.

A second path, seen by source inspection, aggregates total, ok and fail, prints BENCH_OK unconditionally at line 2178 and then returns failure for zero successes or any failed chunk at line 2234. The package described a live zero-byte example. My closed-port run did not exercise that branch.

A follow-up in main should emit a single network failure result for discovery and setup failures, leave the detailed diagnostic on stderr and use the same success predicate for the worker summary and exit status. Preserve the metrics in both output forms. Test unsuccessful discovery, failure after discovery, partial transfer with errors and a successful nonzero transfer. The timed recipe excludes only the new K670 cell at the unchanged bound.

### D8 · Disposition of the other B entries

The link targets K355, K505 and K391 and their exit-127 invocations, test_env_inventory, test_concurrent_create_observer, K466, K676, K604, the test recipe and the documentation maps passed after the B repairs. Hygiene passed in D2. See [B](b-lists.md) for individual merge attribution. The two long-list exit-77 cases needed a fault-enabled client. The first attempt at all on the original join hit the same three links, so neither script could start its fault daemon. Building their four dependencies explicitly on that same source succeeded. K252 passed the seven refusal cases and one full-store case. K249 passed three close and three fsync iterations with the byte stored in each.

K548's refusal wording also occurred on devel. D173 cycle passed with its base in the allocated port range. D173 start order and K211 remain known baseline issues. The TSan destructor probe is NOTRUN because the compiler produced no report even in its unsuppressed control. D4 and both D5 commits each ran a full tsan-check with 204 passes, the K592 assertion and that NOTRUN. The B ASan result is for the repaired build in B. No release alpha suite was started.

## Commands

The pre-change package results are in [C](c-mounted.md). D1 and D2 used the existing compiler diagnostic and hygiene test. D4 used the unchanged placement test already in the merge. D5 updated its package tests. For K683 the enhanced fixture also failed on the parent before changing node_cache.c. On the Mac, with core files disabled for assertion tests, the focused commands included

```sh
cc -Wall -Wextra -Werror=empty-body -fsyntax-only -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 src/meta/metadata.c
python3 tests/test_tmpdir_hygiene.py
python3 tests/test_k147_placement_cap.py
python3 tests/test_k481_flush_quota.py
python3 tests/k683_commit_wait.py
python3 tests/test_k106_commit_cut.py
make docs-check
python3 tests/test_k_register.py
python3 tests/test_make_test_recipe.py
```

The final local checks passed at `191ce4eab304`, including all 13 guides, 10 register tests and the 1730/1750 s and 838/900 s recipe budgets. K670 stays **run by name**.

### Linux runs

The shell bodies below ran from each archive's src directory on fcstor003. Each run_case wrote the command, time and exit code to the job summary and redirected both streams to a named log. The full scripts and expanded unit commands are in [paths](paths.md). All jobs ran serially under their own screen. The wrapper set a distinct TMPDIR under the corresponding store root, selected TCP, and set EFS_EVIDENCE_PORTS=26400-26499.

```sh
# units1.sh
ulimit -c 0
run_case mk1 make -j6 tests/test_child_vec_index tests/test_stage_evict tests/test_hardlink_alias tests/test_k637_unlink_rollup
run_case selector1 python3 scripts/tests_for.py meta/metadata
run_case d1a python3 tests/test_rollup_allocation_failure.py
run_case d1b ./tests/test_child_vec_index
run_case d1c ./tests/test_stage_evict
run_case d1d ./tests/test_hardlink_alias
run_case d1e python3 tests/test_k206_namespace_size.py
run_case d1f python3 tests/test_k224_table_race.py
run_case d1g ./tests/test_k637_unlink_rollup totals
# units2.sh
ulimit -c 0
run_case mk2 make -j6 tests/test_k592_fragment_longer tests/test_k677_fragment_read_error
run_case d2a ./tests/test_k592_fragment_longer
run_case d2b ./tests/test_k677_fragment_read_error
run_case d2c python3 tests/test_tmpdir_hygiene.py
# dirmeta.sh
ulimit -c 0
run_case mk3 make tests/test_mtime_barrier
run_case regular ./tests/test_mtime_barrier
sed '/^static int directory_reduce(/,/^}/ { s/efs_kv_key_lane(/efs_kv_key_dir_lane(/; s/len == 48/len == EFS_META_LANE_BYTES/; }' tests/test_mtime_barrier.c >"$TMPDIR/current.c"
run_case current bash -c 'gcc -O2 -g -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -Itests "$TMPDIR/current.c" libefs.a -lpthread -lm -ldl -libverbs -o "$TMPDIR/current" && "$TMPDIR/current" --directory-reduce'
# edge4.sh
ulimit -c 0
run_case edges python3 -u - <<'EDGE'
from pathlib import Path
f=Path("tests/test_k147_placement_cap.py").resolve()
src=f.read_text().split("# K413: use K585")[0]
src=src.replace("g_client.node_count = 6;","g_client.node_count = EFS_MAX_NODES;").replace("i < 6;", "i < EFS_MAX_NODES;")
for winner,result in ((16,"EFS_OK"),(0,"EFS_ERR_QUOTA")):
    s=src.replace("if (last_nodes[0] == 6)",f"if (last_nodes[0] == {winner})")
    s=s.replace("admits == 4 && rc == EFS_OK && last_nodes[0] == 6",f"admits == 14 && rc == {result} && last_nodes[0] == 16")
    s=s.replace("for m in (0, 1, 2):","for m in (0,):")
    scope={"__file__":str(f)}
    exec(compile(s,str(f),"exec"),scope)
    assert scope["outs"][0][0]==0
EDGE
```

Each of the next three scripts supplied the following Python program on standard input at UNITSPY. It checks the command list against scripts/tests_for.py, deduplicates across files and selects the unit portion. Mounted scenarios were separate. The per-command records are units4.log, units5a.log and units5b.log.

```python
import sys,os,subprocess as sp,time
from pathlib import Path
sys.path.insert(0,"scripts")
from tests_for import catalogue,select,full_command
root=Path(os.environ["root"])
tag=sys.argv[1]
rows=dict()
for sub in sys.argv[2:]:
    cmds=sp.check_output(["python3","scripts/tests_for.py",sub],text=True).splitlines()
    selected=select(list(catalogue()),sub)
    assert cmds==[c for c,t in selected]
    rows.update(selected)
live=('k38_swept_hint_live','k88_chunk_hints_live','k90_unmount_enospc','k102_removed_inode_flush','b6_room_claimant','k190_swept_base_live')
units=('k595_send_poll','client_memory','put_retry_budget','append_prepared','k388_model','k531_superseded_puts','k631_replay_zeros','k106_commit_cut','k171_commit_wait','test_data_commit','test_k490_lost_copy')
bad=ran=0
for cmd,target in rows.items():
    if any(n in cmd for n in live) or (target!='test' and not any(n in cmd for n in units)):continue
    ran+=1
    label=f'{tag}-{ran:03}'
    print('BEGIN',label,cmd)
    with (root/(label+'.log')).open('w') as f:
        rc=sp.run(['bash','-c',full_command(cmd,target)],stdout=f,stderr=sp.STDOUT).returncode
    print('END',label,rc,cmd)
    bad+=rc!=0
print('TOTAL',ran-bad,ran,'of',len(rows),'listed')
sys.exit(bool(bad))
```

```sh
# write4.sh
export EFS_MOUNT_ROOT=/tmp/efs/mounts/astra-cons EFS_SAN_JOBS=6 EFS_SAN_RUN_JOBS=2
ulimit -c 0
run_case mk4 make -j6 all tests/test_k176_full_verdict tests/test_put_window_interface tests/test_k393_why
run_case placement python3 tests/test_k147_placement_cap.py
run_case units4 python3 -u - u4 client/write <<'UNITSPY'
# Python body above
UNITSPY
export EFS_SAN_LOGDIR="$root/tsan4"
run_case tsan4 make tsan-check
# quota5.sh
export EFS_MOUNT_ROOT=/tmp/efs/mounts/astra-cons EFS_SAN_JOBS=6 EFS_SAN_RUN_JOBS=2
ulimit -c 0
run_case mk5a make -j6 all tests/faults/efsd tests/faults/fullwait-client tests/test_k176_full_verdict tests/test_put_window_interface tests/test_k393_why
run_case owner python3 tests/test_k481_flush_quota.py
run_case live481 env K106_KEEP=1 python3 tests/test_k106_halt_fsync_live.py full_store
run_case scoped481 env EFS_TEST_TSAN=1 python3 tests/test_k481_flush_quota.py
run_case placement5 python3 tests/test_k147_placement_cap.py
run_case units5a python3 -u - u5a client/write client/put_window <<'UNITSPY'
# Python body above
UNITSPY
run_case burst python3 tests/test_k423_burst_space.py
run_case late python3 tests/test_k176_full_store.py
export EFS_SAN_LOGDIR="$root/tsan5a"
run_case tsan5a make tsan-check
# commit5.sh
export EFS_MOUNT_ROOT=/tmp/efs/mounts/astra-cons EFS_SAN_JOBS=6 EFS_SAN_RUN_JOBS=2
ulimit -c 0
run_case mk5b make -j6 all tests/test_member_view tests/test_d173_discovery_mode tests/test_data_commit tests/test_data_commit_index tests/test_k490_lost_copy tests/faults/efsd
run_case wait683 python3 tests/k683_commit_wait.py
run_case units5b python3 -u - u5b client/node_cache client/data_commit <<'UNITSPY'
# Python body above
UNITSPY
run_case live683 env K106_EXPECT_VERDICTS=2 python3 tests/test_k106_inflight_live.py commit
export EFS_SAN_LOGDIR="$root/tsan5b"
run_case tsan5b make tsan-check
```

### K568 evidence

On the shared tcp3 logs

```sh
cat k568.log remaining
awk -F/ '{print $NF}' old-files | cut -d. -f1 | sort -n | xargs
grep -hE '4097 .*(ci=63\b|chunk=63\b)|f785d9ba6f822b0f|e375db3539942f06' n?.log primary.log
grep 'K568' member.log
grep -E 'T17:2[01]:.*(gc-health|rebuilt=|reclaim:)' n?.log
```

The separate span6.sh diagnostic used only scratch files at `191ce4eab304`.

```sh
ulimit -c 0
cat > "$TMPDIR/span.c" <<'SPANS'
#define main suite_main
#include "test_meta_apply.c"
#undef main
int main(void) {
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    uint32_t n = 0;
    uint64_t seq = 0;
    struct efs_meta_delta ds[EFS_CHUNK_DELTA_MAX];
    struct gc_probe gc = {0};
    CHECK(kv && efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG|0644, "split", &ino) == EFS_OK, "file");
    uint32_t a = efs_kv_anchor_shard(efs_kv_lane_shard(ino, 0));
    CHECK(!dg_pub(kv,ino,101,0,0,0,0,0,0,1), "clean base");
    CHECK(!dg_pub(kv,ino,102,101,2,0,126976,0,0,2), "first span");
    CHECK(!dg_pub(kv,ino,103,101,2,126976,4096,0,0,3), "second span");
    CHECK(!efs_meta_apply_get_chunk_deltas(kv,ino,0,ds,EFS_CHUNK_DELTA_MAX,&n,&seq) && n == 2,"two spans");
    CHECK(gc_probe(kv,&gc) == 0 && gc.n == 0, "no GC");
    CHECK(dg_scan(kv,a).n == 2, "two live marks");
    printf("split: spans=%u marks=%d gc=%d\n",n,dg_scan(kv,a).n,gc.n);
    for (int k=2;k<=3;k++) {
        struct efs_meta_degraded d;
        int out = -1;
        dg_from(kv,ino,100+k,2,k,&d);
        CHECK(efs_meta_degraded_live(kv,&d) == 1, "live for rebuild");
        CHECK(!efs_meta_apply_degraded_clear(kv,&d,1,&out) && out == EFS_META_DEGRADED_CLEARED, "rebuilt");
    }
    CHECK(!gc_probe(kv,&gc) && !gc.n && !dg_scan(kv,a).n,"no GC after rebuild");
    printf("rebuilt: marks=%d gc=%d\n",dg_scan(kv,a).n,gc.n);
    CHECK(!dg_pub(kv,ino,104,101,0,0,0,n,seq,4), "full fold");
    CHECK(!gc_probe(kv,&gc) && gc.n == 3 && gc.gen[0]==101 && gc.gen[1]==102 && gc.gen[2]==103,"all three superseded");
    printf("fold: gc=%d generations=%llu,%llu,%llu failures=%d\n",gc.n,(unsigned long long)gc.gen[0],(unsigned long long)gc.gen[1],(unsigned long long)gc.gen[2],failures);
    return !!failures;
}
SPANS
run_case fold568 bash -c 'gcc -O2 -g -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -Itests "$TMPDIR/span.c" libefs.a -lpthread -lm -ldl -libverbs -o "$TMPDIR/span" && "$TMPDIR/span"'
```

### K581 evidence

The retained tcp3/umount.sh ran the debug mount. Its mount_one helper passed -f and the additional -d flag. The test sent SIGUSR1 at 90 seconds, then restored both members and closed its fd before the second stop.

```sh
export EFS_DCACHE_TRACE=1 EFS_OPID_TRACE=1 EFS_OPID_TRACE_VERBOSE=1 EFS_PUT_TICKET_DBG=1
mount_one "$m" debug -d
scripts/client.sh stop "$m"
# In tcp3 after the run
cat k581.log
grep -B1 -A11 'STACKDUMP tid=1587944' debug.log
grep -Ei 'report|dcache|opcode: (FLUSH|RELEASE)' debug.log
tail -5 umount.log
```

### D8 evidence

The K592 probes used the latest normal library in length8.sh. Each changed only its copy of the fixture.

```sh
ulimit -c 0
for n in 1 100 4096; do
    sed -e "s/extra\[100\]/extra[$n]/" \
        -e '/for (int pass = 0/i\    uint64_t before = server_fragment_refusals();
' -e '/assert(memcmp(sum, good/a\        assert(server_fragment_refusals() == before);
' tests/test_k592_fragment_longer.c > "$TMPDIR/len$n.c"
    run_case "size$n" gcc -O2 -g -std=c99 -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -Itests -ffunction-sections -fdata-sections -Wl,--gc-sections -o "$TMPDIR/len$n" "$TMPDIR/len$n.c" src/server/thread.c src/bench/writer.o src/bench/storage_roots.o src/bench/iostats.o libefs.a -lpthread -lm -ldl -libverbs
    run_case "read$n" "$TMPDIR/len$n"
done
```

The closed-port command was `python3 tests/test_k670_bench_ok.py` in B and C. The two fault fixtures ran against a separate extract of join 12, with fault8.sh followed by hook8.sh.

```sh
git archive --format=tar.gz 581d3499c3b3 -- Makefile src tests scripts deps include tools
# Extracted to $root/fault8src
ulimit -c 0
export EFS_MOUNT_ROOT=/tmp/efs/mounts/astra-cons EFS_SOURCE_ID="$EFS_GIT_ID"
cd "$root/fault8src" || exit 2
run_case fault8build make -j6 EFS_FAULTS=1 all tests/faults/efsd tests/faults/fullwait-client
run_case k252only python3 tests/test_k252_mounted.py
run_case k249only python3 tests/test_k249_close_slot_put.py
ulimit -c 0
export EFS_MOUNT_ROOT=/tmp/efs/mounts/astra-cons EFS_SOURCE_ID="$EFS_GIT_ID"
cd "$root/fault8src" || exit 2
run_case hookbuild make -j4 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client
run_case armed252 python3 tests/test_k252_mounted.py
run_case armed249 python3 tests/test_k249_close_slot_put.py
```
