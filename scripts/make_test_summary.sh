#!/bin/bash
# make_test_summary.sh: run every `make test` command in a source tree,
# continuing past failures, and write summary.txt plus progress.txt. Run it
# from a copy of the tree on a Linux build host (node9901 uses the private
# libfuse below). The docs gate is separate: `make docs-check` where docs/
# and results/ exist (W135). Raw output stays in the tree's tmp/ and is not
# committed.
#
# Exit status (K25/R1): 0 only when every command ran and passed;
#   1  a command failed or timed out, or the build failed or ran nothing
#      (a command that exits 77 is NOTRUN, its last output line the reason);
#   2  usage error (no Makefile);
#   3  INCOMPLETE: every command passed but at least one printed a NOTRUN or
#      SKIP line (no RDMA device, no valgrind, no fuse3; W139) that is not a
#      known host limit (HOST_LIMITS below), or a command ran OVERBUDGET while
#      a NOTRUN was listed. COMPLETE (exit 0): every NOTRUN is a host limit and
#      nothing ran over budget (OVERBUDGET alone still leaves PASS as PASS).
# summary.txt line 1: `TOTAL n FAIL f NOTRUN k STATUS PASS|FAIL|INCOMPLETE|COMPLETE (Ns)`;
# NOTRUN k counts every NOTRUN row, `HOSTLIMIT h` after the time those of k
# with a fifth column `host limit`.
# Then one line per failure: index, exit status (124 = timeout), command,
# last output line and tmp/fail-<index>.log, which keeps the command's full
# output; then `NOTRUN index command first-mark` lines
# (a fifth column `host limit` for a known host limit).
# EFS_TEST_CMD_TIMEOUT (seconds, default 900) bounds each command.
# EFS_STORE_ROOT must name the run's store directory (tests/store_root.py): without it no test daemon starts.
# EFS_TEST_HARNESS_CACHE names a fresh run-private build directory. The
# serial runner creates and removes one by default. Set it explicitly to
# enable reuse in a parallel run, or leave it empty to disable reuse.
# EFS_TEST_TARGET picks the make target (default test-all, the full code gate;
# test is the fast unit subset, test-long the slow one, test-slow the cells of 95 s or more split off it).
# EFS_TEST_JOBS (default 1) runs that many test commands at once, each with
# its own TMPDIR; commands matching EXCLUSIVE below (real processes, shutdown,
# RDMA, timing, sanitizers, build introspection) still run alone, after the
# pool. tests/budgets.tsv gives each test-long command a wall-time budget
# and the pool slots it occupies (W160): the pool runs the largest budgets
# first and never oversubscribes its slots; a command past its budget is
# listed `OVERBUDGET index seconds budget command` after the NOTRUN lines
# and counted `OVERBUDGET n` on line 1 (the status does not change). A passing
# command over 3 times its budget and more than 60 s above it is instead a
# failure line, `FAIL overtime SECONDS budget SECONDS`, and the list is red. EFS_BUILD_JOBS (default nproc) bounds the build; EFS_FUSE_PREFIX names
# another libfuse prefix (default: the host's fixed directory, scripts/deploy-libfuse.sh). The
# libfuse efs-fuse loads must be the version in scripts/deps/libfuse.version, or the run
# fails; libfuse.log records it.
# summary.txt line 1 ends with the build time, e.g. `(233s) BUILD 31s`.
cd "$(dirname "$0")/.." || exit 2
[ -f Makefile ] || { echo "make_test_summary: no Makefile in $PWD" >&2; exit 2; }
# A previous run's markers and results must never decide this run.
rm -f build.failed enum.failed libfuse.log store-scratch.log summary.txt progress.txt timings.tsv cmds.txt tmp/fail-*.log
# One build id for the whole run, read before this script writes a file: its own files are untracked, so the
# Makefile's id would turn "-dirty" between the build and `make -n`, and every object would be listed again (the same
# rule as the Makefile's).
if [ -z "${EFS_GIT_ID:-}" ]; then
    EFS_GIT_ID=$(git rev-parse --short=12 HEAD 2>/dev/null || echo unknown)
    [ -z "$(git status --porcelain 2>/dev/null | head -1)" ] || EFS_GIT_ID=$EFS_GIT_ID-dirty
fi
export EFS_GIT_ID
mkdir -p tmp  # C tests mkdtemp under TMPDIR and assert on failure
# Caller may choose a short XFS directory outside Git (Unix sockets have a
# small path limit; qualification drivers refuse raw outputs in a worktree).
export TMPDIR=${TMPDIR:-$PWD/tmp}
mkdir -p "$TMPDIR" || exit 2
export TMPDIR=$(cd "$TMPDIR" && pwd)
# One libfuse everywhere: never the system fuse3, and never another version.
PIN=$(cat scripts/deps/libfuse.version)
refuse() { echo "make_test_summary: $*" >&2; echo "TOTAL 0 FAIL 1 NOTRUN 0 STATUS FAIL ($*)" > summary.txt; exit 1; }
[ "${EFS_FUSE_PREFIX-unset}" != "" ] || refuse "EFS_FUSE_PREFIX is empty: the system fuse3 is never used; unset it"
FUSE_PREFIX=${EFS_FUSE_PREFIX-$(make -s fuse-prefix)}
FUSE_LIBDIR=$FUSE_PREFIX/lib
[ ! -d "$FUSE_PREFIX/lib64/pkgconfig" ] || FUSE_LIBDIR=$FUSE_PREFIX/lib64
export PKG_CONFIG_PATH="$FUSE_LIBDIR/pkgconfig" LD_LIBRARY_PATH="$FUSE_LIBDIR"
FL="$(pkg-config --libs fuse3) -Wl,-rpath,/data1/efs/libfuse/$PIN/lib -Wl,-rpath,$FUSE_LIBDIR"
build_start=$(date +%s)
make -j"${EFS_BUILD_JOBS:-$(nproc)}" FUSE_LIBS="$FL" test-bins > build.log 2>&1 || echo "BUILD FAILED" > build.failed
# The commands below run outside make, so test-fault-units' prerequisites and
# its target-specific exports (K416_CC, K416_CPPFLAGS) are read from the
# Makefile here and applied to every command (K433).
case "${EFS_TEST_TARGET:-test-all}" in test-all|test-long|test-slow|test-fault-units)
    mkvar() { make -s -f Makefile -f - "print-$1" 2>/dev/null <<'EOM'
print-%: ; @echo '$($*)'
EOM
    }
    FU=$(mkvar FAULT_UNITS_DIR)  # empty: this Makefile has no fault units, nothing to build or export
    if [ -n "$FU" ]; then
        export K416_CC=$(mkvar CC) K416_CPPFLAGS=$(mkvar K416_CPPFLAGS)
        { [ -n "$K416_CC" ] && make -j"${EFS_BUILD_JOBS:-$(nproc)}" FUSE_LIBS="$FL" "$FU/test_raft" "$FU/libefs.a" tests/faults/efsd efs-mgmt efs-fuse >> build.log 2>&1; } || echo "BUILD FAILED" > build.failed
    fi ;;
esac
export EFS_BUILD_SECONDS=$(( $(date +%s) - build_start ))
if [ ! -e build.failed ]; then
    line=$(./efs-fuse --version | sed -n 's/^libfuse //p')
    got=${line%% *}
    echo "efs-fuse loads libfuse ${line:-unknown} (pin $PIN, prefix $FUSE_PREFIX)" | tee -a libfuse.log
    [ "$got" = "$PIN" ] || refuse "efs-fuse loads libfuse ${got:-unknown}, not the pinned $PIN"
fi
# Same FUSE_LIBS as the build: a relink inside the test recipe must keep
# the private libfuse rpath, or efs-fuse is left unusable outside this run.
# The enumeration's own status counts: a failed make -n can still print a
# partial, nonempty command list.
make -n FUSE_LIBS="$FL" "${EFS_TEST_TARGET:-test-all}" > cmds.raw 2> enum.log || echo "ENUMERATION FAILED" > enum.failed
grep -v "^make\|^echo\|^#" cmds.raw > cmds.txt
# Never report a pass for a run that built or ran nothing.
if [ -e build.failed ] || [ -e enum.failed ] || [ ! -s cmds.txt ]; then
    echo "TOTAL 0 FAIL 1 NOTRUN 0 STATUS FAIL (build or command enumeration failed, or no test commands; see build.log, enum.log)" > summary.txt
    exit 1
fi
# All scenario commands share one scratch build directory, even when they
# have separate TMPDIRs. An explicit empty setting disables build reuse.
if [ -z "${EFS_TEST_HARNESS_CACHE+x}" ] && [ "${EFS_TEST_JOBS:-1}" = 1 ]; then
    EFS_TEST_HARNESS_CACHE=$(mktemp -d "$TMPDIR/efs-harness.XXXXXX") || exit 2
    export EFS_TEST_HARNESS_CACHE
    trap 'rm -rf -- "$EFS_TEST_HARNESS_CACHE"' EXIT
fi
python3 - <<"EOP"
# Reads cmds.txt in the current directory; writes summary.txt, progress.txt,
# timings.tsv (index, seconds, exit status, first command line, budget;
# slowest first) and tmp/fail-<index>.log. tests/test_make_test_summary_runner.py
# runs this block on its own.
import os, re, signal, subprocess, sys, time
# Known host limits: a NOTRUN whose first mark matches gets a fifth column
# `host limit` and is counted `HOSTLIMIT n` on line 1. These are the
# tests' own reason texts. A new entry needs the ledger's standing note first.
HOST_LIMITS=re.compile(r"valgrind is not installed|valgrind/memcheck\.h is not installed|valgrind missing|"
                       r"is absent \(EFS_CLUSTER_SCRIPTS\)")
lines=open("cmds.txt").read().split("\n"); cmds=[]; cur=""
for l in lines:
    cur=cur+("\n" if cur else "")+l
    if not l.endswith(chr(92)):
        if cur.strip(): cmds.append(cur)
        cur=""
# The pool runs these lines in no order, so none may rebuild what is there: a compile or link listed for a built
# target would rewrite it under a test that starts or links it. A test's own "$bin" or a file not there yet passes.
for i,c in enumerate(cmds):
    w=c.split()
    if w[0] not in ("gcc","cc","clang","ar"): continue
    out=w[2:3] if w[0]=="ar" else [w[k+1] for k in range(len(w)-1) if w[k]=="-o"][:1]
    if out and os.path.isfile(out[0]):
        with open("summary.txt","w") as f:
            f.write("TOTAL 0 FAIL 1 NOTRUN 0 STATUS FAIL (the list rebuilds a built target: %s, cmds.txt command %d; nothing was run)\n"%(out[0],i))
        sys.exit(1)
limit=float(os.environ.get("EFS_TEST_CMD_TIMEOUT","900"))
os.makedirs("tmp",exist_ok=True)
# tests/budgets.tsv (W160): per test-long command its wall-time budget in
# seconds at EFS_TEST_JOBS=8 and the CPU slots it takes from the pool (a
# daemon test with several efsd, efs-fuse and writers is 2 or 3). The pool
# starts the commands with the most slots first, then the largest budgets
# (so one long command never tails the run), and admits a command only
# while its slots fit, skipping to the next that fits; a command without a
# row takes 1 slot. A command that runs past
# its budget is listed OVERBUDGET in summary.txt (the status is unchanged);
# tests/test_make_test_recipe.py bounds the declared budgets. A passing command
# past both limits of overtime() fails instead; the list goes on.
def overtime(sec,b): return b is not None and sec>3*b and sec>b+60
BUDGETS={}
store_commands=set()
if os.path.exists("tests/budgets.tsv"):
    for l in open("tests/budgets.tsv"):
        f=l.rstrip("\n").split("\t")
        if len(f)<3 or l.startswith("#") or f[0]=="command": continue
        if f[7:] == ["store-scratch"]: store_commands.add(f[0].strip())
        BUDGETS[f[0].strip()]=(float(f[1]),max(1,int(f[2])))
def budget(c):
    """(budget seconds or None, slots) of a command by its first line."""
    b=BUDGETS.get(c.split("\n")[0].strip())
    return b if b else (None,1)
def text(b): return b.decode("utf-8","replace") if isinstance(b,bytes) else (b or "")
def run(c,env=None):
    # Own process group: a timeout kills the whole command, and no leftover
    # child holding the output pipes can stall the runner.
    # The declared endurance command is longer than the old 900 s default.
    # A user-supplied hard timeout still wins; other command deadlines do not grow.
    declared=budget(c)[0] or 0
    command_limit=limit if "EFS_TEST_CMD_TIMEOUT" in os.environ else max(limit,declared)
    p=subprocess.Popen(["bash","-c",c],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True,env=env)
    try: out,_=p.communicate(timeout=command_limit); return p.returncode,text(out)
    except subprocess.TimeoutExpired:
        try: os.killpg(p.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        out,_=p.communicate()
        return 124,text(out)+"\nTIMEOUT after %gs\n"%command_limit
# Commands that observe real processes or devices, or assert on wall-clock
# timing under load, run alone after the parallel pool. The packing epoch
# and W166 authority tests also require bounded prefill before their fault
# oracle is valid: unrelated test clusters must not consume that allowance.
# REPORT step-down also owns a strict per-operation 3 s fault bound. Six
# pool slots did not keep a new two-slot snapshot importer off its disk.
# Stop-progress also asserts a five-second small-client stop and observes
# a three-second stalled revoke; keep unrelated pooled I/O off those clocks.
# Snapshot import, its pump and Raft log rotation each write 190-340 MiB within
# seconds. Run together at the pool's tail they stalled other tests' fsync past
# 5 s limits (docs/status/2026-11/gate-budget-20261129.md).
# Their workloads, age windows and deadlines remain unchanged.
EXCLUSIVE=re.compile(r"rdma|shutdown|client_processes|server_processes|cluster_stop|opid_admission|"
                     r"tsan|make_test_summary|fork_oracle|stage_evict_lru|"
                     r"test_kv_snap_import$|test_snap_import_pump$|test_raft_rotate_stall|"
                     r"bench|test_soak\.py|test_pack_dup_candidate|test_w166_authority|test_report_stepdown|test_stop_progress")
# A second lane inside the exclusive phase: the LANE commands run one after the
# other while the BESIDE commands run one after the other. BESIDE names each
# command, and every alternative is anchored at the command's start, so a new
# test or a command that only mentions one of these paths stays alone: no
# process discovery, and none of the prefill, REPORT or stop-progress clocks
# above. Every other exclusive command still runs alone, before both.
# tests/test_make_test_recipe.py models the same split.
LANE=re.compile(r"^python3 tests/test_(read_proof_shutdown|opid_admission)\.py( |$)")
BESIDE=re.compile(r"^python3 tests/test_(rdma_(arena|fork_poller|gid|handler_alignment|handoff|memcheck|progress_ready|"
                  r"registry_probe|reply_budget|setup_reentry|trace)|qualify_rdma_live|"
                  r"shutdown_(blocked_io|bounded|stuck_worker)|bench_(lookup_walk|published)|session_latch_tsan|"
                  r"direct_read_fork_oracle|heartbeat_shutdown|gc_reap_shutdown|soak_monitor_shutdown)\.py( |$)|"
                  r"^\./tests/test_(rdma_(segmented|xprt)|bench_latency)( |$)|"
                  r"^bin=\$\(mktemp .\$\{TMPDIR:-/tmp\}/efs-rdma-message\.")
jobs=max(1,int(os.environ.get("EFS_TEST_JOBS","1")))
fails=[]; notrun=[]; times=[]; completed=set(); t0=time.time(); done=0
# Probe under the same uid and store root (else TMPDIR) used by the tests. No candidate binary
# participates: a real store startup failure on a capable fixture still fails.
blocked=set()
probe_error=False
dependent={i for i,c in enumerate(cmds) if c.split("\n",1)[0].strip() in store_commands}
if dependent:
    scratch=os.environ.get("EFS_STORE_ROOT") or os.environ["TMPDIR"]
    with open("store-scratch.log","w") as log:
        try:
            rc=subprocess.run([sys.executable,"scripts/probe_store_scratch.py",scratch],
                              stdout=log,stderr=subprocess.STDOUT,timeout=30).returncode
        except subprocess.TimeoutExpired:
            print("probe timed out after 30s on",scratch,file=log)
            rc=124
    if rc:
        blocked=dependent
        probe_error=rc!=77
        for i in sorted(blocked):
            notrun.append((i,cmds[i].split("\n",1)[0][:150],"store scratch unavailable: see store-scratch.log"))
            times.append((i,0.0,77,cmds[i].split("\n",1)[0][:150]))
        completed.update(blocked)
        done=len(blocked)
        with open("progress.txt","w") as f:
            f.write("%d/%d fails=0 notrun=%d\n"%(done,len(cmds),done))
scheduled=[(i,c) for i,c in enumerate(cmds) if i not in blocked]
import threading
lock=threading.Lock()
def one(i,c,tmp=None):
    global done
    started=time.time()
    env=None
    if tmp:
        os.makedirs(tmp,exist_ok=True); env=dict(os.environ,TMPDIR=os.path.abspath(tmp))
    rc,out=run(c,env); head=c.split("\n")[0][:150]
    with lock:
        sec=time.time()-started; b=budget(c)[0]
        times.append((i,sec,rc,head))
        if rc==0 and overtime(sec,b):
            log="tmp/fail-%d.log"%i
            with open(log,"w") as f: f.write("$ %s\n# exit 0\n%s"%(c,out))
            fails.append((i,0,head,"FAIL overtime %.1f budget %g"%(sec,b),log))
        if rc==77:    # the command says it could not run: neither a pass nor a failure
            last=(out.strip().splitlines() or ["exit 77"])[-1].strip()[:200]
            notrun.append((i,head,last))
        elif rc:
            log="tmp/fail-%d.log"%i
            with open(log,"w") as f: f.write("$ %s\n# exit %d\n%s"%(c,rc,out))
            last=(out.strip().splitlines() or [""])[-1].strip()[:200]
            fails.append((i,rc,head,last,log))
        else:
            # A passing command that could not run its gate says so; never a silent pass.
            marks=[l for l in out.splitlines() if re.search(r"\b(NOTRUN|SKIP)\b",l)]
            if marks: notrun.append((i,head,marks[0].strip()[:200]))
        done+=1; completed.add(i)
        open("progress.txt","w").write("%d/%d fails=%d notrun=%d\n"%(done,len(cmds),len(fails),len(notrun)))
if jobs==1:
    for i,c in scheduled: one(i,c)
else:
    pooled=[(i,c) for i,c in scheduled if not EXCLUSIVE.search(c)]
    alone=[(i,c) for i,c in scheduled if EXCLUSIVE.search(c)]
    # Most slots first, then the largest budget (the command hardest to place
    # starts while the pool is empty, a long one never tails the run); a
    # command without a budget keeps the recipe order after every budgeted
    # one. A command whose slots do not fit yet is skipped for the next that
    # fits. Slots never exceed the pool, so every command can start.
    pending=sorted(pooled,key=lambda ic:(-min(budget(ic[1])[1],jobs),-(budget(ic[1])[0] or 0),ic[0]))
    free=jobs; cv=threading.Condition(lock); threads=[]
    def pooled_one(i,c,slots):
        global free
        try: one(i,c,os.path.join(os.environ.get("TMPDIR",os.path.abspath("tmp")),"case-%d"%i))
        finally:
            with cv: free+=slots; cv.notify_all()
    with cv:
        while pending:
            pick=next((ic for ic in pending if min(budget(ic[1])[1],jobs)<=free),None)
            if pick is None:
                cv.wait(); continue
            pending.remove(pick); slots=min(budget(pick[1])[1],jobs); free-=slots
            t=threading.Thread(target=pooled_one,args=(pick[0],pick[1],slots)); t.start(); threads.append(t)
    for t in threads: t.join()
    lane=[ic for ic in alone if LANE.search(ic[1])]
    beside=[ic for ic in alone if ic not in lane and BESIDE.search(ic[1])]
    for ic in alone:
        if ic not in lane and ic not in beside: one(*ic)
    def second_lane():
        # its own scratch, as in the pool: the other lane uses TMPDIR itself
        for i,c in lane: one(i,c,os.path.join(os.environ.get("TMPDIR",os.path.abspath("tmp")),"case-%d"%i))
    side=threading.Thread(target=second_lane); side.start()
    for ic in beside: one(*ic)
    side.join()
# A command whose worker raised left no verdict: it must not count as passed.
for i in sorted(set(range(len(cmds)))-completed):
    fails.append((i,1,cmds[i].split("\n")[0][:150],"runner did not complete or capture this command; see the runner's stderr","<runner stderr>"))
fails.sort(); notrun.sort()
over=sorted((i,sec,budget(cmds[i])[0],head) for i,sec,rc,head in times if budget(cmds[i])[0] is not None and sec>budget(cmds[i])[0]
            and not (rc==0 and overtime(sec,budget(cmds[i])[0])))
with open("timings.tsv","w") as f:
    f.write("index\tseconds\trc\tcommand\tbudget\n")
    for i,sec,rc,head in sorted(times,key=lambda t:-t[1]):
        b=budget(cmds[i])[0]
        f.write("%d\t%.1f\t%d\t%s\t%s\n"%(i,sec,rc,head,"%g"%b if b is not None else ""))
hostlimit=[n for n in notrun if HOST_LIMITS.search(n[2])]
status,code=(("FAIL",1) if fails or probe_error or not cmds else ("PASS",0) if not notrun
             else ("COMPLETE",0) if len(hostlimit)==len(notrun) and not over else ("INCOMPLETE",3))
build=os.environ.get("EFS_BUILD_SECONDS")
open("summary.txt","w").write("TOTAL %d FAIL %d NOTRUN %d STATUS %s (%.0fs)%s%s%s\n"%(len(cmds),len(fails),len(notrun),status,time.time()-t0,
    " OVERBUDGET %d"%len(over) if over else "", " HOSTLIMIT %d"%len(hostlimit) if hostlimit else "", " BUILD %ss"%build if build else "")
    +("PREFLIGHT_ERROR store-scratch.log\n" if probe_error else "")
    +"".join("%d\t%d\t%s\t%s\t%s\n"%f for f in fails)
    +"".join("NOTRUN\t%d\t%s\t%s%s\n"%(n+("\thost limit" if n in hostlimit else "",)) for n in notrun)
    +"".join("OVERBUDGET\t%d\t%.1f\t%g\t%s\n"%o for o in over))
sys.exit(code)
EOP
