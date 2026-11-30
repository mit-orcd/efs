# ab.sh [PAIRS]: unhooked K209 stress, tree a (442c86344) beside tree b (003062e13); only src/client/write.c differs.
# One run of each at a time, swapping port ranges every pair. Rule, fixed before the first run: primary = runs with
# >=1 ftruncate() EBUSY, a against b, Fisher exact two-sided p < 0.05; secondary = EBUSY calls per shrink attempt.
# Any other two built trees: R=<dir holding a and b> ab_ebusy.sh (the K209 recovery before/after used that).
R=${R:-/tmp/efs-k204-11}; export EFS_FUSE_PREFIX=$R/fuse PKG_CONFIG_PATH=$R/fuse/lib64/pkgconfig LD_LIBRARY_PATH=$R/fuse/lib64
mkdir -p $R/t/a $R/t/b $R/log/series
one() { cd $R/$1; TMPDIR=$R/t/$1 K208_GAP_S=0.3 EFS_EVIDENCE_PORTS=$3 timeout -k 30 420 python3 -u scripts/evidence/k185/gate_ports.py $PWD/scripts/evidence/k209/stress.py 150 16 > $R/log/series/$1-run$2.log 2>&1; echo "run $2 rc=$? ports=$3 $(date -u +%T)" >> $R/log/series/$1.txt; }
for i in $(seq 1 ${1:-24}); do
  if [ $((i % 2)) = 1 ]; then P=19200-19249; Q=19250-19299; else P=19250-19299; Q=19200-19249; fi
  one a $i $P & one b $i $Q & wait
done
echo AB-DONE >> $R/log/series/a.txt
