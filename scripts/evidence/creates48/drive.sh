#!/bin/bash
# drive.sh start PORT OBS ARM | client OUTNAME ARM PASS KEEP | logs OUTNAME PORT | stop PORT
set -eo pipefail
O=${ORCD:?the ssh wrapper to a node}
S='$HOME/orcd/scratch/efs'
H="$S/c48-scripts/scripts/evidence/creates48"
run() { "$O" "$@" 2>&1 | grep -av "bashrc:" || true; }
SRV="fcstor007 fcstor008 fcstor009"
here=${STATE:-.}
case $1 in
start)
    port=$2 obs=$3 arm=$4 seed=-
    echo "$port" >>"$here/c48-ports"
    : >"$here/c48-members"
    for h in $SRV; do
        a=$("$O" $h "bash $H/member.sh start $S/c48-$arm 14 $port $seed $obs" 2>/dev/null | tail -1)
        case $a in 172.16.*:$port) ;; *) echo "STOP: $h did not start ($a)"; exit 1 ;; esac
        echo "$h $a" >>"$here/c48-members"
        [ "$seed" = - ] && seed=$a
    done
    cat "$here/c48-members" ;;
client)
    name=$2 arm=$3 pass=$4 keep=$5
    M=$(awk '{print $2}' "$here/c48-members" | tr '\n' ' ')
    MPI=/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430
    run node9900 "R=/data1/efs/runs/creates48-k423; mkdir -p \$R/tmp \$R/logs $S/creates48-k423/$name; D=$S/creates48-k423/$name/done-$pass; test ! -e \$D || { echo \$D exists: use a new name; exit 1; }
screen -dmS c48-$pass bash -c \"MEMBERS='$M' MDTEST=/home/erbmi1/efs-tools/ior-4.0.0-ompi/bin/mdtest MPIRUN=$MPI/bin/mpirun LD_LIBRARY_PATH=$MPI/lib TMPDIR=\$R/tmp PRTE_MCA_prte_tmpdir_base=\$R/tmp PMIX_MCA_pcompress_base_silence_warning=1 RUN=creates48-k423 LOGDIR=\$R/logs/$name KEEP=$keep bash $H/client.sh $S/creates48-k423/$name $S/c48-$arm $pass > $S/creates48-k423/$name/client-$pass.log 2>&1; echo \\\$? > \$D\"
for i in \$(seq 560); do [ -s \$D ] && break; sleep 1; done
echo done=\$(cat \$D 2>/dev/null); tail -5 $S/creates48-k423/$name/client-$pass.log | cut -c1-200
grep $pass-\\\\\\| $S/creates48-k423/$name/runs.jsonl 2>/dev/null | tail -0; grep '\"pass\": \"$pass\"' $S/creates48-k423/$name/runs.jsonl | cut -c1-200
grep -c . /proc/mounts >/dev/null; grep -c 'mounts/creates48-k423 ' /proc/mounts" ;;
logs)
    i=0; for h in $SRV; do i=$((i+1)); run $h "cp /tmp/efs/logs/creates48/efsd-$3.log $S/creates48-k423/$2/n$i-$3.log && wc -l < $S/creates48-k423/$2/n$i-$3.log"; done ;;
stop)
    for h in $SRV; do run $h "bash $H/member.sh stop $2 && echo $h stopped $2; pgrep -u \$USER -x efsd | wc -l"; done ;;
esac
