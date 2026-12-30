# Shared by the 1.0.1 release gate parts (scripts/evidence/gate101/p*.sh). Sourced, not run.
#
# A part is run as:   scripts/evidence/gate101/pN.sh COMMIT [--small]
#   COMMIT   the commit under test (full or short id); nothing else is tested.
#   --small  the part's smallest case (for proving the script; not the gate).
#
# What a part does, in order:
#   1. sends COMMIT's changes to the shared source repository (send-src.sh; the host unpacks it with git archive);
#   2. takes its host through checkout.sh, as the first link (refused holds stop the part; nothing else runs);
#   3. starts a run script in a screen on the host; the run script prints the commit it tests and writes its logs
#      to one directory, <store>/gate101-<commit12>-<part>, which is also named in the output here;
#   4. the run script ends with one result line, also in result.txt in that directory:
#        RESULT <part> <commit12> passed|failed|NOTRUN <reason>
#      exit 0 is passed, exit 3 is NOTRUN (the body wrote a reason to notrun.txt), anything else is failed.
#      A NOTRUN never counts as a pass.
#
# The body of a part is a shell function `body` that runs on the host with these variables set:
#   T        the source tree (unpacked by git archive from the shared repository)
#   D        the run directory: logs, results, the run script
#   STORE    the host's store root for this run (from the tracker's store_root; never m1 or m2)
#   MROOT    the host's mount root (from the tracker's mount_root)
#   SMALL    1 with --small, else 0
#   C        commit id, 12 characters
#   PART     the part's name (p1 .. p9)
#   RDMA_DEV, RDMA_IP   from the tracker (empty on TCP hosts)
# and returns 0 (passed), 3 (NOTRUN, with the reason in $D/notrun.txt) or anything else (failed).
#
# Environment for the caller: CLAUDE_CODE_HOST_SESSION_ID (the session's own id, for checkout.sh).

GATE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GATE_ROOT="${GATE_ROOT:-$(cd "$GATE_DIR/../../.." && pwd)}"
# what the caller set of the booking and sending scripts: a release run refuses these (gate_main)
GATE_OVERRIDDEN="${GATE_COORD:+ GATE_COORD}${GATE_CHECKOUT:+ GATE_CHECKOUT}${GATE_SEND:+ GATE_SEND}"
# the coordinator scripts live in the main checkout (.claude/ is not tracked): found from the common git directory
GATE_COORD="${GATE_COORD:-$(cd "$(git -C "$GATE_ROOT" rev-parse --git-common-dir)/.." && pwd)/.claude/coord-scripts}"
GATE_ORCD="${GATE_ORCD:-$GATE_COORD/orcd}"
GATE_CHECKOUT="${GATE_CHECKOUT:-$GATE_COORD/checkout.sh}"
GATE_SEND="${GATE_SEND:-$GATE_COORD/send-src.sh}"
GATE_TRACKER="${GATE_TRACKER:-http://127.0.0.1:8765}"

gate_fail() { echo "gate101: $*" >&2; exit 2; }

# Helpers for the parts, sent to the host with the body (run on the host).
# gate_faults: the fault-build copy of the source tree, built by the group commands that use {FAULTS}.
# cleaned once when copied: objects built plain are newer than their sources, so make EFS_FAULTS=1 would keep them.
gate_faults() { [ -d "$D/faults" ] || { cp -a "$T" "$D/faults" && make -s -C "$D/faults" clean >/dev/null; } || return 1; FAULTS="$D/faults"; }
. "$GATE_DIR/gate_hooks.sh"
# gate_build_check [DIR ID NAME]: one BUILD line per efsd, efs-fuse and efs-mgmt of a built tree (default: the part's own
# tree and commit); a binary whose --version does not report ID prints BUILD-MISMATCH and returns 1. compare-builds.sh
# reads the lines: a tree named base is another commit's (1.0) and is not compared with the tested one.
gate_build_check() {
    local dir=${1:-$T} id=${2:-$C} name=${3:+ tree=$3} b f bad=0
    for b in efsd efs-fuse efs-mgmt; do
        f=$dir/$b; [ -x $f ] || f=$dir/bin/$b; [ -x $f ] || continue
        if $f --version 2>/dev/null | grep -q "^$b $id "; then echo "BUILD $PART $(hostname -s) $b $(sha256sum $f | cut -c1-16) id=$id$name"
        else echo "BUILD-MISMATCH $PART $b does not carry $id$name"; bad=1; fi
    done
    return $bad
}
# gate_sun_check TMPDIR: the daemon's safe-stop socket is $TMPDIR/efs-control-<16 hex>.sock (34 bytes after TMPDIR's
# path) and must fit sockaddr_un.sun_path (107 bytes). Prints the length and returns 1 when it does not fit, so a run
# stops before it starts instead of failing at 3 s with "cannot establish safe-stop control channel".
gate_sun_check() {
    local tmp=$1 len
    len=$(( ${#tmp} + 34 ))
    if [ "$len" -gt 107 ]; then
        echo "sun_path check FAILED: control socket path would be $len bytes (limit 107); TMPDIR $tmp is $(( ${#tmp} )) bytes; shorten the store path"
        return 1
    fi
    echo "sun_path check ok: control socket path $len bytes (limit 107), TMPDIR $tmp"
}
# gate_group NAME DIR: runs the command of candidate group NAME (scripts/candidate_groups.tsv in the tree) with its
# placeholders filled in and its own timeout; exit 0 passed, else its exit code. Logs in DIR.
gate_group() {
    # {DIR} is a store directory under $STORE (on the data volume); the results come back to $dir (under $D) afterwards.
    # Stores never go under $D: $D is on the shared network file system (the K111 run refused its own store there).
    local name=$1 dir=$2 cmd tmo sdir
    mkdir -p "$dir"
    sdir="$STORE/grp-$name-$RUNID"; mkdir -p "$sdir"
    gate_sun_check "$sdir/t" || return 5
    cmd=$(awk -F'\t' -v g="$name" '$1==g{print $8}' "$T/scripts/candidate_groups.tsv")
    tmo=$(awk -F'\t' -v g="$name" '$1==g{print $5}' "$T/scripts/candidate_groups.tsv")
    [ -n "$cmd" ] || { echo "no group $name in candidate_groups.tsv"; return 4; }
    cmd=${cmd//\{SRC\}/$T}; cmd=${cmd//\{FAULTS\}/$FAULTS}; cmd=${cmd//\{DIR\}/$sdir}; cmd=${cmd//\{SHA\}/$C}
    cmd=${cmd//\{RDMA_DEV\}/$RDMA_DEV}; cmd=${cmd//\{RDMA_IP\}/$RDMA_IP}; cmd=${cmd//\{COPY_TO\}/}
    echo "group $name: timeout ${tmo}s, store dir $sdir, results $dir"
    (cd "$T" && timeout "$tmo" bash -c "$cmd") > "$dir/group.out" 2>&1
    local rc=$?
    # copy the text results back under $D; the stores stay on the data volume
    ( cd "$sdir" && find . -type f \( -name '*.log' -o -name '*.out' -o -name '*.txt' -o -name '*.tsv' -o -name '*.md' -o -name '*.json' \) -exec cp --parents {} "$dir/" \; ) 2>/dev/null
    echo "group $name rc=$rc: $(tail -1 "$dir/group.out" | cut -c1-160)"
    return $rc
}

# gate_rdma DIR DEV: every member and mount of the Q3R cell under DIR/q3r/o came up on RDMA DEV (candidate_run.py's own
# proof), or 1. The three steps named run on TCP: k13-tickets and d5-expiry run again as -rdma steps of their own,
# fragment-integrity has no RDMA mode
gate_rdma() {
    PYTHONPATH=scripts python3 - "$1" "$2" <<'PY'
import sys
from pathlib import Path
import candidate_run as cr
d, dev = Path(sys.argv[1]), sys.argv[2]
why = cr.cell_unshown(d, 'Q3R', dev)
gates = sorted(x.parent.name for x in (d / 'q3r/o/gates').glob('*/result.json'))
tcp = [g for g in ('k13-tickets', 'fragment-integrity', 'd5-expiry') if g in gates and why(g) == 'the gate runs on tcp']
bad = [f'{g}: {why(g)}' for g in gates if g not in tcp and why(g)]
print(f"TRANSPORT rdma on {dev}: {len(gates) - len(tcp) - len(bad)} steps, on tcp: {' '.join(tcp) or '-'} (k13-tickets and d5-expiry have -rdma steps of their own, fragment-integrity has no RDMA mode), not shown: {'; '.join(bad) or '-'}")
sys.exit(0 if gates and not bad else 1)
PY
}
# gate_main PART HOST ACTIVITY MINUTES "PURPOSE" body-function-name COMMIT [--small]
gate_main() {
    local part=$1 host=${GATE_HOST:-$2} act=$3 minutes=$4 purpose=$5 bodyfn=$6; shift 6   # GATE_HOST: a proof run may name another host
    local commit=$1; shift || true
    SMALL=0
    for a in "$@"; do case "$a" in --small) SMALL=1;; *) gate_fail "unknown argument $a";; esac; done
    [ -n "$commit" ] || gate_fail "usage: $part.sh COMMIT [--small]"
    C12=$(git -C "$GATE_ROOT" rev-parse --verify --short=12 "$commit^{commit}" 2>/dev/null) || gate_fail "no commit $commit"
    local full; full=$(git -C "$GATE_ROOT" rev-parse "$commit^{commit}")
    # send-src.sh puts a commit's tree, not always its id, in the shared repository: the host names the source by tree
    local ref; ref=$(git -C "$GATE_ROOT" rev-parse "$full^{tree}")
    local TAG=" TRIAL, rows not checked"
    if [ -n "${GATE_RELEASE:-}" ]; then
        [ "$GATE_TRACKER" = http://127.0.0.1:8765 ] || gate_fail "GATE_TRACKER is $GATE_TRACKER: a release run books its hosts at the tracker only"
        [ -z "$GATE_OVERRIDDEN" ] || [ -n "${GATE_DRY:-}" ] || gate_fail "set by the caller:$GATE_OVERRIDDEN: a release run books and sends by the coordinator's scripts only (GATE_DRY to try it)"
        local rel; rel=$(git -C "$GATE_ROOT" rev-parse --verify "$GATE_RELEASE^{commit}" 2>/dev/null) || gate_fail "no release commit $GATE_RELEASE"
        [ "$rel" = "$full" ] || gate_fail "COMMIT $full is not GATE_RELEASE $rel; no part started"
        # before any part starts: every row of part7-rows.tsv must name heads on the release head
        python3 "$GATE_DIR/check_rows.py" --release "$GATE_RELEASE" --repo "$GATE_ROOT" || gate_fail "part 7 rows are not ready for the release head $GATE_RELEASE (see the STOP lines above); no part started"
        TAG=""
    fi
    : "${CLAUDE_CODE_HOST_SESSION_ID:?set it to this session own id (checkout.sh refuses placeholders)}"

    # the tracker's store and mount roots for the host; the part's own run directory goes under them
    local roots
    roots=$(curl -s --max-time 15 "$GATE_TRACKER/api/host" | /usr/bin/python3 -c "
import json,sys
h=[x for x in json.load(sys.stdin) if x['name']=='$host']
if not h: sys.exit(1)
h=h[0]; print(h.get('store_root') or ''); print(h.get('mount_root') or ''); print(h.get('rdma_dev') or ''); print(h.get('rdma_addr') or '')") \
        || gate_fail "host $host not in the tracker"
    local store_tpl mroot_tpl rdev rip
    store_tpl=$(sed -n 1p <<<"$roots"); mroot_tpl=$(sed -n 2p <<<"$roots"); rdev=$(sed -n 3p <<<"$roots"); rip=$(sed -n 4p <<<"$roots")
    local runid; runid=$(date +%H%M%S)   # each run has its own directory: a rerun never reuses or deletes one
    local run="g$part-${C12:0:6}-$runid"   # short: the store path plus the harness socket must fit sun_path (107 bytes)   # short: the store path must leave room for the control socket (sun_path, 107 bytes)
    # a store template with <run> is a run directory of its own; a bare slot (/data1/NN) takes GATE_SLOT, which the run owns
    case "$store_tpl" in
        *"<run>"*) STORE=${store_tpl/<run>/$run};;
        *) STORE="${store_tpl/NN/${GATE_SLOT:?set GATE_SLOT to the data slot this run may use, e.g. 10}}/$run";;
    esac
    MROOT=${mroot_tpl/<run>/$run}
    case "$STORE" in /data1/[0-9][0-9]/m[12]*|/data1/[0-9][0-9]/m[12]) gate_fail "refused: $STORE is an m1 or m2 store";; esac
    # a part whose cells set a deeper TMPDIR than $STORE/tmp names the longest one, below $STORE, in GATE_DEEPEST
    local celltmp="$STORE${GATE_DEEPEST:-/tmp}"
    gate_sun_check "$celltmp" || gate_fail "control socket would not fit sun_path under $celltmp"

    echo "gate101 $part on $host: commit $C12 ($full), smallest case: $([ $SMALL = 1 ] && echo yes || echo no)"
    echo "purpose: $purpose"
    echo "expected: about $minutes min"

    # 1. source
    local sent; sent=$(bash "$GATE_SEND" "$full") || gate_fail "send-src failed"; echo "$sent"

    # 2. the hold, as the first link: nothing touches the host before it is granted
    bash "$GATE_CHECKOUT" "$CLAUDE_CODE_HOST_SESSION_ID" "gate101 $part" "$purpose" "$host" "$act" > /dev/null \
        || gate_fail "checkout refused for $host (see the tracker); nothing was started"

    # 3. the run script: the header, this part's body, then the result line
    local rs; rs=$(mktemp -t gate101-run.XXXXXX)
    {
        echo '#!/bin/bash'
        echo "PART=$part; C=$C12; RUNID=$runid; SMALL=$SMALL; STORE='$STORE'; MROOT='$MROOT'; RDMA_DEV='$rdev'; RDMA_IP='$rip'; GATE_RELEASE='${GATE_RELEASE:+$full}'; REF=$ref; FULL=$full; COMMIT_OBJ='$(git -C "$GATE_ROOT" cat-file commit $full | base64 | tr -d '\n')'"
        echo "D=\$HOME/orcd/scratch/efs/gate101/\$C/\$PART/\$RUNID; T=\$D/src; mkdir -p \$D \$STORE/tmp || exit 9"
        echo 'export TMPDIR=$STORE/tmp EFS_STORE_ROOT=$STORE'
        # every member and mount binary must carry this commit's build id (HELLO refuses a peer that differs)
        echo "export EFS_GIT_ID=\$C EFS_GIT_DESCRIBE=\$C EFS_GIT_BRANCH=gate101   # the binaries carry the commit (qualify refuses without it)"
        echo "mkdir -p \$D && cd \$D || exit 9"
        local f
        for f in "${GATE_EXTRA[@]}"; do   # files of this directory shipped with the run (not in the tested commit)
            echo "cat > \$D/$(basename "$f") <<'GATE_EOF'"
            cat "$GATE_DIR/$f"
            echo "GATE_EOF"
        done
        echo "git -C \$HOME/orcd/scratch/efs/efs-src.git cat-file -e $ref^{tree} || { echo \"RESULT \$PART \$C failed no source on this host\" | tee -a \$D/result.txt; exit 1; }"
        echo "rm -rf \$T && mkdir -p \$T && git -C \$HOME/orcd/scratch/efs/efs-src.git archive $ref | tar -x -C \$T"
        echo "echo \"gate101 \$PART tests commit \$C (\$(date +%H:%M)) host \$(hostname -s) store \$STORE\" | tee -a \$D/log.txt"
        declare -f $(declare -F | awk '$3 != "gate_main" {print $3}')   # every helper, and every function of the part script
        # K689: the part's start and end for the run page's time table (run_table.py)
        echo 'echo "$(date +%s) start $PART $(hostname -s)" >> $D/times.txt'
        echo 'FAULTS=""'
        echo "rc=0; (cd \$T && $bodyfn) >> \$D/log.txt 2>&1 || rc=\$?"
        echo "gate_build_check >> \$D/log.txt 2>&1 || { [ \$rc -eq 0 ] && rc=1; }   # a build id that differs fails the part"
        # what was built is the commit's own source, in the tree and in its fault copy
        echo "for t in \$T \$D/faults; do [ ! -d \$t ] || git -C \$HOME/orcd/scratch/efs/efs-src.git -c core.quotepath=false ls-tree -r $ref -- Makefile include src deps tests scripts | gate_tree_check \$t >> \$D/log.txt 2>&1 || { [ \$rc -eq 0 ] && rc=1; }; done"
        echo 'case $rc in 0) st="passed$([ -s $D/allowed.txt ] && echo " $(cat $D/allowed.txt)")";; 3) st="NOTRUN $(cat $D/notrun.txt 2>/dev/null)";; *) st=failed;; esac'
        echo '[ $rc -eq 0 ] && [ -s $D/tocover.txt ] && st="passed, $(cat $D/tocover.txt)"'
        echo "echo \"RESULT \$PART \$C \$st$TAG (rc \$rc, \$(date +%H:%M)) log \$D\" | tee -a \$D/result.txt"
        echo 'echo "$(date +%s) end $PART $(hostname -s)" >> $D/times.txt'
        echo 'exit $rc'
    } > "$rs"
    # the run script is pushed over ssh; each part is independent, so one screen per (part, commit)
    local rdir="\$HOME/orcd/scratch/efs/gate101/$C12/$part/$runid"
    local cmd="mkdir -p $rdir && cat > $rdir/run.sh && chmod +x $rdir/run.sh && screen -dmS gate101-$part-$runid $rdir/run.sh && sleep 2 && screen -ls | grep gate101-$part-$runid"
    if [ -n "${GATE_DRY:-}" ]; then cp "$rs" "$GATE_DRY"; rm -f "$rs"; echo "dry: run script written to $GATE_DRY; nothing started"; return 0; fi
    bash "$GATE_ORCD" "$host" "$cmd" < "$rs" || gate_fail "could not start the run on $host"
    rm -f "$rs"
    echo "started: screen gate101-$part-$runid on $host; logs and result in ~/orcd/scratch/efs/gate101/$C12/$part/$runid on $host (result.txt)"
}

# gate_count_sit OUT: counts a SIT run (x6 run_cmds.sh output dir OUT) per row: reps asked (planned.tsv) against reps that
# finished with rc 0 (results.tsv). Prints one COUNT line per row; returns 1 when any row is short (a short count is NOTRUN).
gate_count_sit() {
    python3 - "$1" <<'PY'
import csv, sys, collections
out = sys.argv[1]
asked = {r['label']: int(r['reps']) for r in csv.DictReader(open(f'{out}/planned.tsv'), delimiter='\t')}
done = collections.Counter(); secs = collections.defaultdict(int)
for r in csv.DictReader(open(f'{out}/results.tsv'), delimiter='\t'):
    if r['rc'] == '0': done[r['label']] += 1
    secs[r['label']] += int(r['seconds'] or 0)
short = 0
for lab, n in asked.items():
    print(f"COUNT {lab}: reps asked {n}, passed {done[lab]}, seconds {secs[lab]}")
    short += done[lab] < n
sys.exit(1 if short else 0)
PY
}

# gate_count_k106 GROUP_OUT RUNS: the K106 group prints "run i rc R" per run; a PASS needs RUNS runs with rc 0.
gate_count_k106() {
    local ok ran
    ok=$(grep -c '^run [0-9]* rc 0 ' "$1"); ran=$(grep -c '^run [0-9]* rc ' "$1")
    echo "COUNT K106: runs asked $2, ran $ran, passed $ok"
    [ "$ok" -eq "$2" ] && [ "$ran" -eq "$2" ]
}

# gate_count_qualify OUT: reads OUT/run.json (qualify.py): one COUNT line with gates selected, passed, failed and NOTRUN.
# Returns 0 only when at least one gate was selected and every selected gate passed.
gate_count_qualify() {
    python3 - "$1/run.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
g = r.get('gates', []); c = r.get('counts', {})
print(f"COUNT {r.get('driver', 'qualify')}: gates selected {len(g)}, passed {c.get('PASS', 0)}, failed {c.get('FAIL', 0)}, NOTRUN {c.get('NOTRUN', 0)}")
sys.exit(0 if g and c.get('PASS', 0) == len(g) else 1)
PY
}

# gate_count_k111 OUT_FILE ROUNDS: K111 prints one JSON row per round; per arm (members), rows printed and rounds that reached
# the state (first_put_seen, t_kill_M, write ok) against rounds asked. Returns 1 when any arm is short.
gate_count_k111() {
    python3 - "$1" "$2" <<'PY'
import json, sys, collections
out, asked = sys.argv[1], int(sys.argv[2])
rows = collections.defaultdict(list)
for line in open(out, errors='replace'):
    if line.startswith('{"round"'):
        r = json.loads(line); rows[r['members']].append(r)
short = 0
for m in sorted(rows):
    rs = rows[m]
    reached = sum(1 for r in rs if r.get('first_put_seen') and r.get('t_kill_M') and r.get('write') == 'ok')
    print(f"COUNT K111 arm {m} members: rounds asked {asked}, rows {len(rs)}, reached {reached}")
    short += len(rs) < asked or reached < asked
if not rows:
    print('COUNT K111: no rows printed'); short += 1
sys.exit(1 if short else 0)
PY
}
