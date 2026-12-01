#!/usr/bin/env python3
"""K205 piece B mutants. Run in a built, disposable Linux tree: python3 scripts/evidence/k205/mutants_piece_b.py
Each mutant edits one source line, runs one unit test (rebuilding a C one) and must make it fail; the source is
restored after."""
import pathlib
import subprocess
import sys

ROWS = "src/meta/meta_apply/rows.c"
APPEND = "src/meta/meta_apply/append.c"
LANES = "src/meta/meta_apply/lanes.c"
TXN = "tests/test_txn"
APP = "tests/test_append_transaction"
CLEAN = "tests/test_append_cleanup"
PLAN = "src/meta/append_plan.c"
HOST = "src/server/raft_host.c"
BATCH = "tests/test_append_prepare_batch.py"
GUARD = "tests/test_append_owner_guard.py"
EXTENT = "tests/test_append_extent.py"
MTIME = "tests/test_mtime_prepare_batch.py"
RAISES = "return now.seq >= old.seq && now.bar_gen >= old.bar_gen && (now.seq > old.seq || now.bar_gen > old.bar_gen);"

MUTANTS = [
    ("counter never rises", APPEND, "    ++ln->bar_gen;\n", "", APP),
    ("capture wraps the counter", APPEND, "if (stamp.bar_gen == UINT64_MAX) return EFS_ERR_OVERFLOW;", "", APP),
    ("apply check wraps the counter", APPEND, " || before.bar_gen == UINT64_MAX)", ")", APP),
    ("sequence may fall", LANES, RAISES, RAISES.replace("now.seq >= old.seq && ", ""), TXN),
    ("counter may fall", LANES, RAISES, RAISES.replace("now.bar_gen >= old.bar_gen && ", ""), TXN),
    ("counter rise not accepted", LANES, RAISES, RAISES.replace(" || now.bar_gen > old.bar_gen", ""), TXN),
    ("sequence rise not accepted", LANES, RAISES, RAISES.replace("now.seq > old.seq || ", ""), TXN),
    ("counter not stored", ROWS, "be64(p + 88, l->bar_gen);", "be64(p + 88, 0);", APP),
    ("clear leaves the counter", APPEND, "    append_bar_put(ln, 0);\n", "    ln->append_bar = 0;\n", APP),
    ("cleanup STALE not certified", PLAN, "(c->refused==EFS_ERR_BUSY || c->refused==EFS_ERR_STALE)",
     "(c->refused==EFS_ERR_BUSY)", CLEAN),
    ("old 88-byte row accepted", ROWS, "if (n != LANE_VAL && (n < 24 || n > 48))",
     "if (n != LANE_VAL && n != 88 && (n < 24 || n > 48))", TXN),
    ("guard stays plain", HOST, "*kind=once?EFS_TXN_GUARD_VALUE_ONCE:EFS_TXN_GUARD_VALUE;",
     "*kind=EFS_TXN_GUARD_VALUE;", GUARD),
    ("image stays plain", HOST, "*kind=once?EFS_TXN_EXCL_VALUE_ONCE:EFS_TXN_EXCL_VALUE;",
     "*kind=EFS_TXN_EXCL_VALUE;(void)once;", GUARD),
    ("leading guards sent plain", HOST, "host_append_prepare_here(&ctx->base,t,parts,im,ctx->once)",
     "host_append_prepare_here(&ctx->base,t,parts,im,0)", BATCH),
    ("leading guards unchecked", HOST, "host_append_prepare_here(&ctx->base,t,parts,im,ctx->once)",
     "host_append_prepare_ref(&ctx->base,t,parts,im,ctx->once,NULL)", BATCH),
    ("buffered images sent plain", HOST, "host_append_prepare_pack(t,parts,im,ctx->once,cmd,&n,&group)",
     "host_append_prepare_pack(t,parts,im,0,cmd,&n,&group)", BATCH),
    ("reservation context not once", HOST, ".leading=2,.once=1};", ".leading=2};", BATCH),
    ("any coordinator taken", HOST, "if (efs_txn_coordinator(t, parts) == shard)",
     "if (efs_txn_coordinator(t, parts) == shard || shard < UINT32_MAX)", MTIME),
    ("txid failure ignored", HOST, "if(rc==EFS_OK)rc=host_append_atomic_eligible(h,plan) ?",
     "rc=host_append_atomic_eligible(h,plan) ?", EXTENT),
    ("coordinator not the inode shard", HOST, "rc=host_txid_on(h,&plan->parts,efs_kv_inode_shard(ino),&t);",
     "rc=host_txid_on(h,&plan->parts,efs_kv_inode_shard(ino)+1,&t);", EXTENT),
]

survived = 0
for name, path, old, new, test in MUTANTS:
    source = pathlib.Path(path)
    original = source.read_text()
    if original.count(old) != 1:
        sys.exit("anchor not found once: " + name)
    try:
        source.write_text(original.replace(old, new))
        if test.endswith(".py"):
            ran = subprocess.run([sys.executable, test], capture_output=True, text=True, timeout=120)
            # a harness that does not compile proves nothing about the test
            if "error:" in ran.stderr:
                sys.exit("mutant does not build: " + name + "\n" + ran.stderr[-2000:])
        else:
            built = subprocess.run(["make", "-s", test], capture_output=True, text=True)
            if built.returncode:
                sys.exit("mutant does not build: " + name + "\n" + built.stderr[-2000:])
            ran = subprocess.run(["./" + test], capture_output=True, text=True, timeout=120)
    finally:
        source.write_text(original)
    survived += ran.returncode == 0
    lines = (ran.stdout + ran.stderr).strip().splitlines()
    print("%s: %s (rc=%d) %s" % ("SURVIVED" if ran.returncode == 0 else "killed", name, ran.returncode,
                                 lines[-1][:140] if lines else ""))
subprocess.run(["make", "-s", TXN, APP, CLEAN], check=True)
for test in (TXN, APP, CLEAN):
    subprocess.run(["./" + test], check=True, capture_output=True)
for test in (BATCH, GUARD, EXTENT, MTIME):
    subprocess.run([sys.executable, test], check=True, capture_output=True)
print("mutants: %d of %d killed; restored tree passes" % (len(MUTANTS) - survived, len(MUTANTS)))
sys.exit(1 if survived else 0)
