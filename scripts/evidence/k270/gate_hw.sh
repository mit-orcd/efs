#!/bin/bash
# K238/K270 gate on hardware RDMA, from the operator machine.  gate_hw.sh build|run TREE|release
# Four members, two on fcstor012 and two on fcstor013, client on fcstor012, RDMA mlx5_2, 2+1, ports 19650/19651.
# Needs git archives head.tar and base.tar in $HOME/efs-g238 (shared home) and FUSE=<built libfuse prefix> for build.
# Stores /data1/{08,09}/g238-$USER on each host, mounts and logs under /tmp/g238-$USER.
set -euo pipefail
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
r() { local h=$1; shift; $O $h "bash -s -- $*" 2> >(grep -v bashrc >&2); }

member() { # host start TREE slot port seed|-  /  host stop slot
    r $1 "${@:2}" <<'EOF'
set -euo pipefail
W=$HOME/efs-g238 T=/tmp/g238-$USER
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
if [ $1 = start ]; then
    ip=$(ip -4 -o addr show ibs1f0 | awk '{sub("/.*","",$4); print $4}')
    d=/data1/$3/g238-$USER
    mountpoint -q /data1/$3 && [ ! -e $d ] || { echo "slot $3 unmounted or $d exists" >&2; exit 1; }
    mkdir -p $d/store $T
    if [ $5 = - ]; then args="$ip:$4"; else args="--join $5 --listen $ip:$4"; fi
    nohup $W/$2/efsd $args $d/store --quota 40G --discovery-port 0 > $T/efsd-$3.log 2>&1 < /dev/null &
    echo $! > $T/pid-$3
    sleep 2; kill -0 $(cat $T/pid-$3)
    echo $ip:$4
else
    if [ -s $T/pid-$2 ]; then
        p=$(cat $T/pid-$2)
        if grep -q g238 /proc/$p/cmdline 2>/dev/null; then
            kill -CONT $p; kill $p
            for _ in $(seq 300); do kill -0 $p 2>/dev/null || break; sleep 0.1; done
        fi
        ! grep -q g238 /proc/$p/cmdline 2>/dev/null || { echo "efsd $p still running" >&2; exit 1; }
        rm -f $T/pid-$2
    fi
    [ ! -d /data1/$2/g238-$USER ] || ~/bin/edelete --force --delete /data1/$2/g238-$USER > /dev/null
fi
EOF
}

case $1 in
build)
    r fcstor012 build <<EOF
set -euo pipefail
W=\$HOME/efs-g238
for t in head base; do
    mkdir -p \$W/\$t/deps && tar -x -C \$W/\$t -f \$W/\$t.tar
    cp -a ${FUSE:?} \$W/\$t/deps/libfuse
    sed -i "s|^prefix=.*|prefix=\$W/\$t/deps/libfuse|" \$W/\$t/deps/libfuse/lib*/pkgconfig/fuse3.pc
    make -s -j24 -C \$W/\$t all efsd > \$W/\$t.build.log 2>&1
    mkdir -p \$W/\$t/scripts/evidence/k270
    sha256sum \$W/\$t/efsd \$W/\$t/efs-fuse
done
EOF
    ;;
run) # TREE: members and client from the same tree
    t=$2
    seed=$(member fcstor012 start $t 08 19650 -)
    member fcstor012 start $t 09 19651 $seed
    member fcstor013 start $t 08 19650 $seed
    member fcstor013 start $t 09 19651 $seed
    r fcstor012 run <<EOF
set -uo pipefail
W=\$HOME/efs-g238 T=/tmp/g238-\$USER
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 TMPDIR=\$T SEED=$seed
sleep 3
\$W/$t/efs-mgmt raft-mkfs $seed
cd \$W/$t
# eight different files, then one 2 GiB file with 16 and 32 readers; the dead phase ends the second local member
STOP_PID=\$(cat \$T/pid-09) FILES=1 READERS=16 MIB=2048 PASSES=2 timeout 900 python3 scripts/evidence/k270/gate_readers.py healthy; echo "one-file-16 rc=\$?"
STOP_PID=\$(cat \$T/pid-09) FILES=1 READERS=32 MIB=2048 PASSES=2 timeout 900 python3 scripts/evidence/k270/gate_readers.py healthy; echo "one-file-32 rc=\$?"
STOP_PID=\$(cat \$T/pid-09) PASSES=4 timeout 1500 python3 scripts/evidence/k270/gate_readers.py healthy flap dead; echo "eight rc=\$?"
EOF
    member fcstor012 stop 08; member fcstor012 stop 09; member fcstor013 stop 08; member fcstor013 stop 09
    ;;
release)
    for h in fcstor012 fcstor013; do member $h stop 08; member $h stop 09; done
    for h in fcstor012 fcstor013; do
        r $h release <<'EOF'
if grep -q "/tmp/g238-$USER" /proc/mounts; then echo "mount left under /tmp/g238-$USER"; exit 1; fi
[ ! -d /tmp/g238-$USER ] || ~/bin/edelete --force --delete /tmp/g238-$USER > /dev/null
ls -d /data1/*/g238-$USER /tmp/g238-$USER 2>/dev/null; pgrep -u $USER -af 'efs-g238' || echo "$(hostname): clean"
EOF
    done
    ;;
esac
