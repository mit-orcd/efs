# K217 follow-up on /tmp/efs-k217 (after run5.sh): K106 again, four alternating runs of devel's write.c and of the fix with
# one diagnostic line where dcache_cut_at_lost acts, to count whether it ever acts there.
R=/tmp/efs-k217; L=$R/logs; D=$HOME/efs-deps/libfuse
export EFS_FUSE_PREFIX=$D PKG_CONFIG_PATH=$D/lib64/pkgconfig LD_LIBRARY_PATH=$D/lib64
rm -rf $R/head-i; cp -a $R/head $R/head-i
python3 - $R/head-i/src/client/write.c <<'PY'
import sys
p=sys.argv[1]; s=open(p).read()
a='    uint32_t cut = (uint32_t)(lost - base);\n'
assert s.count(a)==1
open(p,'w').write(s.replace(a,a+'    fprintf(stderr, "K217CUT ino=%llu lost=%llu cut=%u\\n", (unsigned long long)e->ino, (unsigned long long)lost, cut);\n'))
PY
(cd $R/head-i && nice -n 10 make -j16 EFS_GIT_ID=head all tests/faults/efsd > $L/build-head-i.log 2>&1); echo "BUILD head-i rc=$? $(grep -c K217CUT $R/head-i/efs-fuse)"
tw() { while ss -tanH state time-wait | awk '{print $3}' | sed 's/.*://' | awk -v a=19600 -v b=19699 '$1>=a&&$1<=b' | grep -q .; do sleep 5; done; }
for n in 1 2 3 4; do for b in dev head-i; do
  d=$R/gtmp/k106x-$b-$n; mkdir -p $d; tw; t0=$(date +%s.%N)
  (cd $R/$b && TMPDIR=$d EFS_EVIDENCE_PORTS=19600-19699 K106_KEEP=1 timeout -k 30 900 python3 -u scripts/evidence/k185/gate_ports.py tests/test_k106_halt_fsync_live.py > $L/k106x-$b-$n.log 2>&1 < /dev/null); rc=$?
  w=$(ls -d $d/efs-k106-*)
  echo "RUN k106x-$b-$n rc=$rc wall=$(echo "$(date +%s.%N) - $t0" | bc | cut -c1-5)s cuts=$(grep -ac K217CUT $w/c/mnt.log) lost=$(grep -ao 'lost=[0-9]*' $w/c/mnt.log | sort -u | tr '\n' ' ') $(grep -a '^K106' $L/k106x-$b-$n.log | cut -c1-90)"
done; done
echo K106X-END
