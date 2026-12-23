#!/bin/bash
# K505: fragment reads whose first guess is wrong, and failed open()s, after the servers have forgotten where
# fragments are. Three members on one fcstor host, DRIVES data drives each (/data1/01..), drive 01 kept slow for
# every member by the test build's EFS_FAULT_SLOW_DRIVE (SLOW_US: its write jobs wait; BEHIND: the pick counts that
# many writes more in flight on it, whatever the load); the mounts on a second host that shares the home directory.
#   on the server host:  count.sh serve CTL
#   on the client host:  count.sh client CTL OUT DRIVES ROUNDS head=TREE base=TREE
# CTL is a new directory on the shared home (the two hosts have no ssh between them); TREE is built there with
# make efs-fuse efs-mgmt tests/faults/efsd; OUT is a local directory. base is head without the K505 line in
# pick_write_path (count_base.py). Arms alternate within a round. Each run: a fresh cluster; write through NM mounts;
# stop the members; start them again (they have forgotten the places); read every file back on fresh mounts and
# compare. The counts are those the members print when they stop after the read. A run whose write or read fails is
# recorded and the series goes on. Stores stay in /data1/NN/k505c*, to be removed only by the session that made them.
set -euo pipefail
export EFS_TRANSPORT=${EFS_TRANSPORT:-rdma}
PORT=19660 NM=${NM:-48} NW=${NW:-2} MIB=${MIB:-64} SLOW_US=${SLOW_US:-20000} BEHIND=${BEHIND:-0}
mode=$1 ctl=$2

serve() {
    export EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_2}
    local ip seq= last= cmd rest
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
    mkdir "$ctl"
    echo "$ip:$PORT" >"$ctl/seed"
    pids=()
    trap 'for p in "${pids[@]:-}"; do [ -z "$p" ] || kill "$p" 2>/dev/null || true; done' EXIT
    while :; do
        if [ -f "$ctl/req" ]; then
            read -r seq cmd rest <"$ctl/req"
            if [ "$seq" != "$last" ]; then
                last=$seq
                [ "$cmd" != quit ] || { echo "$seq 0" >"$ctl/ack"; return 0; }
                rc=0
                member_$cmd $rest >"$ctl/out" 2>&1 || rc=$?
                { echo "$seq $rc"; cat "$ctl/out"; } >"$ctl/ack.tmp"
                mv "$ctl/ack.tmp" "$ctl/ack"
            fi
        fi
        sleep 1
    done
}
logs() { echo /tmp/efs/logs/k505c/$1; } # run
member_start() { # tree run drives phase slow_us behind
    local tree=$1 run=$2 nd=$3 phase=$4 SLOW_US=$5 BEHIND=$6 j s stores port args W
    local ip seed
    seed=$(cat "$ctl/seed"); ip=${seed%:*}
    W=$(logs $run)
    mkdir -p $W
    if [ "$phase" = write ]; then
        for s in $(seq -f %02g 1 "$nd"); do
            mountpoint -q /data1/$s && [ -w /data1/$s ] || { echo "slot /data1/$s unmounted or unwritable"; return 1; }
            [ ! -e /data1/$s/$run ] || { echo "/data1/$s/$run exists"; return 1; }
        done
    fi
    pids=()
    for j in 1 2 3; do
        port=$((PORT + j - 1)); stores=
        for s in $(seq -f %02g 1 "$nd"); do
            mkdir -p /data1/$s/$run/s$j/store
            stores=$stores${stores:+,}/data1/$s/$run/s$j/store
        done
        if [ $j = 1 ]; then args="$ip:$port"; else args="--join $seed --listen $ip:$port"; fi
        K516_SLOW_US=$([ $j = 2 ] && echo ${K516:-0} || echo 0) nohup "$tree/tests/faults/efsd" $args "$stores" --quota 60G \
            --discovery-port 0 >"$W/efsd-$j.$phase.log" 2>&1 </dev/null &
        pids+=($!)
        sleep 2
        kill -0 $! || return 1
    done
}
member_stop() {
    local p
    for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
    for p in "${pids[@]}"; do
        for _ in $(seq 600); do kill -0 "$p" 2>/dev/null || break; sleep 0.1; done
        ! kill -0 "$p" 2>/dev/null || { echo "efsd $p still running"; return 1; }
    done
    pids=()
}
member_counts() { # run drives: the sums of the three members' lines of the read phase, and fragment files a drive
    local run=$1 nd=$2 s slow all=0
    slow=$(find /data1/01/$run/s*/store -type f | wc -l)
    for s in $(seq -f %02g 1 "$nd"); do all=$((all + $(find /data1/$s/$run/s*/store -type f | wc -l))); done
    awk -v slow="$slow" -v all="$all" -v nd="$nd" '
        /fault build: fragment reads=/ { n++; for (i = 1; i <= NF; i++) { split($i, kv, "="); v[kv[1]] += kv[2] } }
        END {
            if (n != 3) { print "members that printed counts: " n+0; exit 1 }
            printf "reads=%d first_guess_wrong=%d failed_opens=%d per1000_wrong=%.2f per1000_failed=%.2f files_slow_drive=%d files_other_drives_mean=%.0f\n",
                v["reads"], v["first_guess_wrong"], v["failed_opens"], 1000 * v["first_guess_wrong"] / v["reads"],
                1000 * v["failed_opens"] / v["reads"], slow, (all - slow) / (nd - 1)
        }' $(logs $run)/efsd-*.read.log
}

call() { # command...: run by the server's loop
    local seq rc
    seq=$(date +%s%N)
    echo "$seq $*" >"$ctl/req.tmp"
    mv "$ctl/req.tmp" "$ctl/req"
    for _ in $(seq 900); do
        if [ -f "$ctl/ack" ] && [ "$(head -1 "$ctl/ack" | cut -d' ' -f1)" = "$seq" ]; then
            rc=$(head -1 "$ctl/ack" | cut -d' ' -f2)
            tail -n +2 "$ctl/ack"
            return "$rc"
        fi
        sleep 1
    done
    echo "server did not answer: $*" >&2
    return 1
}

mounts_up() { # phase
    local i
    for i in $(seq $NM); do
        mkdir -p $M/m$i
        ! mountpoint -q $M/m$i || { echo "$M/m$i already mounted" >&2; exit 1; }
        "$tree/efs-fuse" "$seed" $M/m$i -f >"$W/fuse-$i.$1.log" 2>&1 </dev/null &
        for _ in $(seq 600); do mountpoint -q $M/m$i && break; sleep 0.1; done
        mountpoint -q $M/m$i
    done
}
wait_fuse() { for _ in $(seq 600); do pgrep -u "$USER" -f "efs-fuse $seed $M/" >/dev/null || return 0; sleep 0.1; done; return 1; }
mounts_down() {
    local i
    for i in $(seq $NM); do ! mountpoint -q $M/m$i || fusermount3 -u $M/m$i; done
    wait_fuse
}
cleanup() {
    local i
    for i in $(seq $NM); do mountpoint -q $M/m$i && fusermount3 -u $M/m$i || true; done
    call stop >/dev/null || true
}
files() { # write|read: every file written, or compared with what was written
    local i w f p jobs=() bad=0
    for i in $(seq $NM); do
        for w in $(seq $NW); do
            f=$M/m$i/f$i-$w
            if [ "$1" = write ]; then dd if="$out/src" of=$f bs=1M conv=fsync status=none &
            else { [ "$(sha256sum <$f)" = "$want" ]; } & fi
            jobs+=($!)
        done
    done
    for p in "${jobs[@]}"; do wait $p || bad=$((bad + 1)); done
    [ $bad = 0 ] || { echo "$1: $bad files failed" >&2; return 1; }
}
client() {
    export EFS_RDMA_DEV=${EFS_RDMA_DEV:-mlx5_0}
    out=$1 nd=$2 rounds=$3; shift 3
    arms=("$@")
    M=/data1/efs/mounts/k505c
    seed=$(cat "$ctl/seed")
    mountpoint -q /data1 || { echo "/data1 is not mounted" >&2; exit 1; }
    mkdir -p "$out" "$M"
    trap cleanup EXIT
    [ -f "$out/src" ] || head -c $((MIB << 20)) /dev/urandom >"$out/src"
    want=$(sha256sum <"$out/src")
    for r in $(seq "$rounds"); do
        order=("${arms[@]}")
        [ $((r % 2)) = 1 ] || order=("${arms[1]}" "${arms[0]}")
        for a in "${order[@]}"; do
            arm=${a%%=*} tree=${a#*=} run=k505c${TAG:-}-$nd-$arm-$r
            W=$out/$run
            mkdir -p "$W"
            line="drives=$nd arm=$arm round=$r mounts=$NM writers=$NW mib=$MIB slow_us=$SLOW_US behind=$BEHIND"
            call start $tree $run $nd write $SLOW_US $BEHIND
            for _ in $(seq 120); do "$tree/efs-mgmt" raft-mkfs "$seed" >>"$W/mkfs.log" 2>&1 && break; sleep 0.5; done
            mounts_up write
            ok=1
            files write || ok=0
            mounts_down
            call stop
            if [ $ok = 1 ]; then
                call start $tree $run $nd read $SLOW_US $BEHIND
                mounts_up read
                files read || ok=0
                mounts_down
                call stop
            fi
            if [ $ok = 1 ]; then line="$line $(call counts $run $nd)"; else line="$line FAILED run=$run"; fi
            echo "$line" | tee -a "$out/counts.txt"
        done
    done
    echo DONE
}

case $mode in
serve) serve ;;
client) shift 2; client "$@" ;;
esac
