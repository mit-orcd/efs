#!/bin/bash
# The K401 rate step of the 1.0.2 release run: 1.0.1 against the final commit, one mount, three members per version.
# Run on the Mac, in the repository:
#   step.sh SESSION_ID FINAL_SHA [--small]        the whole step; --small is a trial (1 GiB, 1 round)
#   step.sh collect SESSION_ID FINAL_SHA RUN      judge a run the Mac stopped waiting for, and release its hosts
# FINAL_SHA: all 40 digits. Mount fcstor005, members fcstor008, 009, 011, all held alone; store slot SLOT (10).
# Ends with four lines `RESULT k401-TRANSPORT-CELL SHA passed|failed|NOTRUN reason` (judge.py, the bars are there).
# Exit 0: all passed; 1: one failed; 3: none failed, one NOTRUN. Below a bar is FAIL: there is no second start.
# Removes nothing: every directory of the run is new and stays.
set -u
usage() { echo "usage: step.sh SESSION_ID FINAL_SHA [--small] | step.sh collect SESSION_ID FINAL_SHA RUN" >&2; exit 2; }
COLLECT=0; [ "${1:-}" = collect ] && { COLLECT=1; shift; [ $# -eq 3 ] || usage; }
[ $# -ge 2 ] || usage
ID=$1 SHA=$2
[[ $SHA =~ ^[0-9a-f]{40}$ ]] || { echo "step.sh: '$SHA' is not a full 40-digit commit id" >&2; exit 2; }
HERE=$(cd "$(dirname "$0")" && pwd); cd "$HERE/../../.." || exit 3
C12=${SHA:0:12} SLOT=${SLOT:-10} DEV=${RDMA_DEV:-mlx5_2}
MH=fcstor005 MEMBERS=(fcstor008 fcstor009 fcstor011)
ALL=($MH "${MEMBERS[@]}")
CO=$(git rev-parse --path-format=absolute --git-common-dir)/../.claude/coord-scripts
SMALL=0 ROUNDS=3 SIZE="BIG_GIB=16 SECS=10 ROUNDS=3"
[ "${3:-}" = --small ] && { SMALL=1 ROUNDS=1 SIZE="BIG_GIB=1 SECS=3 ROUNDS=1 FAIL_ONCE=1"; }
if [ $COLLECT = 1 ]; then RUN=$3; [[ $RUN == *-s-* ]] && ROUNDS=1; else
    RUN=k401rr-${SHA:0:10}-$([ $SMALL = 1 ] && echo s-)$(date +%m%d%H%M); fi
S='$HOME/efs/k401-rate/'$RUN R=/data1/$SLOT/$RUN   # S: shared, small files only (steps, acks, logs, two efsd)
OUT=$(mktemp -d)
on() { "$CO/orcd" "$1" "$2" < /dev/null; }
put() { "$CO/orcd" $MH "cat > $2" < "$1"; }
HELD=() LIVE=0   # LIVE: processes of this run may be running on the hosts, so the holds are kept
release() {
    if [ $LIVE = 1 ]; then
        echo "holds KEPT: the run is not over. Later: $HERE/step.sh collect $ID $SHA $RUN"
        echo "if it will never say DONE, look that nothing of $RUN runs on the hosts, then release each:"
        for h in "${HELD[@]+"${HELD[@]}"}"; do echo "  curl -sS -H 'Content-Type: application/json' -d '{\"session_id\":\"$ID\",\"host\":\"$h\"}' http://127.0.0.1:8765/api/release"; done
        return
    fi
    for h in "${HELD[@]+"${HELD[@]}"}"; do curl -sS -H 'Content-Type: application/json' -d "{\"session_id\":\"$ID\",\"host\":\"$h\"}" http://127.0.0.1:8765/api/release > /dev/null && echo "released $h"; done
}
trap release EXIT
notrun() {
    echo "$1"
    for t in tcp rdma; do for c in seq8 stride12; do echo "RESULT k401-$t-$c $C12 NOTRUN $1"; done; done
    exit 3
}
finish() {   # wait for DONE, fetch the lines, judge
    for i in $(seq 150); do on $MH "grep -qx DONE $R/out" 2>/dev/null && { LIVE=0; break; }; sleep 60; done
    for f in out rate-tcp.out rate-rdma.out; do on $MH "cat $R/$f" > "$OUT/$f" 2>/dev/null || true; done
    cat "$OUT/out"
    grep -h '^MEMBER\|^REFUSED\|^READFAIL\|^{' "$OUT"/rate-*.out 2>/dev/null
    echo "kept: $MH:$R (and its rate-*.out); this copy $OUT"
    [ $LIVE = 0 ] || notrun "no DONE after 150 minutes: collect later"
    /usr/bin/python3 "$HERE/judge.py" $C12 $DEV "$OUT" $ROUNDS; exit $?
}
if [ $COLLECT = 1 ]; then HELD=("${ALL[@]}"); LIVE=1; finish; fi

git cat-file -e "$SHA^{commit}" 2>/dev/null || notrun "no commit $SHA here"
BASE=$(git rev-parse 156e831bb7bd^{tree}) && [ "$BASE" = "$(git rev-parse 'v1.0.1-alpha^{tree}')" ] || notrun "156e831bb7bd is not 1.0.1's tree"
HEAD_TREE=$(git rev-parse $SHA^{tree})
bash "$CO/send-src.sh" 156e831bb7bd > "$OUT/send.log" 2>&1 && bash "$CO/send-src.sh" $SHA >> "$OUT/send.log" 2>&1 || notrun "the trees were not sent: $(tail -1 "$OUT/send.log")"
for h in "${ALL[@]}"; do
    "$CO/checkout.sh" "$ID" "1.0.2 K401 rate step" "1.0.1 against $C12, $RUN" $h performance > "$OUT/checkout-$h.json" 2>&1 \
        || notrun "no hold on $h: $(grep -E 'error|REFUSED' "$OUT/checkout-$h.json" | head -1)"
    HELD+=($h)
    free=$(on $h "test -w /data1/$SLOT && test ! -e $R && df -BG --output=avail /data1/$SLOT | tail -1 | tr -dc 0-9")
    [ -n "$free" ] && [ "$free" -ge 100 ] || notrun "$h: /data1/$SLOT not writable, under 100 GB free, or $R exists"
done
echo "=== run $RUN: 156e831bb7bd against $C12, scripts of $(git rev-parse --short=12 HEAD)$(git diff --quiet HEAD -- "$HERE" || echo ' plus local edits')"
on $MH "test ! -e $S && test ! -e /tmp/efs/mounts/$RUN && mkdir -p $S/base $S/head $S/scripts/evidence/k594 $R/store $R/bin $R/screen /tmp/efs/mounts/$RUN && chmod 700 $R/screen && ln -s /usr/bin/fusermount3 $R/bin/fusermount3" || notrun "run directories not made on $MH"
for f in agent.sh member.sh; do put "$HERE/$f" "$S/scripts/evidence/k594/$f" || notrun "$f not sent"; done
put "$HERE/netwatch.sh" $S/netwatch.sh && put "$HERE/remote.sh" $R/remote.sh && put "$HERE/driver.py" $R/driver.py && put scripts/evidence/k401/cells.c $R/cells.c || notrun "scripts not sent"
on $MH "export SCREENDIR=$R/screen; screen -dmS k401build bash -c 'bash $R/remote.sh build $R $S $BASE $HEAD_TREE $C12 > $R/build.nohup 2>&1'" || notrun "build not started"
LIVE=1
for i in $(seq 60); do rc=$(on $MH "cat $R/build.rc 2>/dev/null"); [ -n "$rc" ] && break; sleep 20; done
[ -n "${rc:-}" ] || notrun "the build did not end in 20 minutes"
LIVE=0; on $MH "cat $R/out"
[ "$rc" = 0 ] || notrun "build failed: $MH:$R/build-base.log, build-head.log"
ip=(); for h in "${MEMBERS[@]}"; do a=$(on $h "ip -4 -o addr show ibs1f0 | awk '{split(\$4,a,\"/\"); print a[1]}'"); [ -n "$a" ] || notrun "$h: no address on ibs1f0"; ip+=($a); done
EPS=()
LIVE=1
end_agents() {   # before the driver: tell every agent to end and every watcher to quit, then the holds can go
    for t in tcp rdma; do for a in base head; do for i in 0 1 2; do
        on ${MEMBERS[$i]} "c=$S/ctl-$t-$a; if [ -d \$c/m$i ]; then echo end > \$c/m$i/step-0001; touch \$c/quit; fi" || return
    done; done; done
    LIVE=0
}
for t in tcp rdma; do
    port=22400; [ $t = rdma ] && port=22500
    for a in base head; do
        [ $a = head ] && port=$((port+10))
        EPS+=("${ip[0]}:$port,${ip[1]}:$((port+1)),${ip[2]}:$((port+2))")
        for i in 0 1 2; do
            c=$S/ctl-$t-$a
            on ${MEMBERS[$i]} "mkdir -p $c/m$i /data1/$SLOT/$RUN-screen && chmod 700 /data1/$SLOT/$RUN-screen && export SCREENDIR=/data1/$SLOT/$RUN-screen && \
              screen -dmS k401-w-$t-$a-$i bash -c \"bash $S/netwatch.sh $c $i /data1/$SLOT > $c/m$i/watch.log 2>&1\" && \
              screen -dmS k401-a-$t-$a-$i bash -c \"bash $S/scripts/evidence/k594/agent.sh $c $i ${ip[$i]} $((port+i)) ${ip[0]}:$port /data1 $SLOT $S $DEV $S/$a - - - 4000 > $c/m$i/agent.log 2>&1\"" \
                || { end_agents; notrun "agent not started on ${MEMBERS[$i]}"; }
        done
    done
done
on $MH "export SCREENDIR=$R/screen; screen -dmS k401rate bash -c '$SIZE bash $R/remote.sh run $R $S $DEV ${EPS[*]} > $R/nohup 2>&1'" || { end_agents; notrun "driver not started"; }
echo "launched $RUN; waiting (about 25 minutes)"
finish
