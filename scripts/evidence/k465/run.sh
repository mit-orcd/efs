R=$HOME/orcd/scratch/efs/k465load
S=/data1/efs/runs/k465load
M=/data1/efs/mounts/k465load
K=$HOME/orcd/scratch/efs/k387load
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0
mountpoint -q /data1 || { echo no /data1; exit 1; }
cd $R && mkdir -p $S $M out && : > results.tsv || exit 1
cp $K/wrap_driver.py .
sed "s#k387load#k465load#g" $K/summ.py > summ.py
sed "s#orcd/scratch/efs/k387load#orcd/scratch/efs/k465load#" $K/build_arm.sh > build_arm.sh
for t in t-4536fff89fca t-bcc9af9e74f7; do bash build_arm.sh $t || { echo BUILD-FAILED; exit 3; }; done
run_one() { # tree label round
  local name=$2-$3
  mkdir -p $S/$name/tmp $M/$name $R/out/$name || return 1
  (cd $R/$1 && EFS_STORE_ROOT=$S/$name EFS_MOUNT_ROOT=$M/$name TMPDIR=$S/$name/tmp K387_MOUNTS=12 K387_WRITERS=8 /usr/bin/python3 $R/wrap_driver.py $2 $3 $R/out/$name > $R/out/$name/driver.log 2>&1); local rc=$?
  /usr/bin/python3 $R/summ.py $R/out/$name $1 $2 $3 $rc >> results.tsv
  /usr/bin/python3 -c 'import json,sys; o=json.load(open(sys.argv[1])); print("ran mounts=%d writers=%d" % (len({x["mount"] for x in o}), len({(x["mount"],x["writer"]) for x in o})))' $R/out/$name/ops.json
  echo "rdma: $(grep -rhiE 'rdma|transport' $R/out/$name $S/$name --include=*.log 2>/dev/null | sed -E 's/^[0-9TZ:.-]+ //;s/[0-9]+/N/g' | sort | uniq -c | sort -rn | head -4 | tr '\n' ';' | cut -c1-400)"
  echo "done $name rc=$rc $(date +%T) load=$(cut -d' ' -f1 /proc/loadavg)"
}
H="t-4536fff89fca head"; B="t-bcc9af9e74f7 base"
for p in 1 2 3 4 5; do
  if [ $((p % 2)) -eq 1 ]; then run_one $H $p; run_one $B $p; else run_one $B $p; run_one $H $p; fi
done
echo DONE
