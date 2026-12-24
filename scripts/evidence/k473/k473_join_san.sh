set -u
R=$HOME/orcd/scratch/efs/k473g-1223; T=$R/kj-join
export LD_LIBRARY_PATH=$HOME/efs/libfuse/3.18.3/lib
cd $T
list=$(grep -lE 'K473|efs_dcache_copy|read_lost_fetch|put_win_|chunk_get_worker' tests/test_*.py | grep -v mounted | sort)
for m in asan tsan; do
  names=$(python3 - $m $list <<'PY'
import re,sys
s=open('tests/sanitizer_check.sh').read(); mode=sys.argv[1]; files=sys.argv[2:]
blocks=[b for b in re.findall(r"<<'?LEOF'?\n(.*?)\nLEOF\n",s,re.S)]
want=blocks[1] if mode=='asan' else blocks[0]  # default_list_tsan comes first
out=[l.split('|')[0] for l in want.split('\n') if '|' in l and not l.startswith('#') and any(f in l.split('|',1)[1].split() for f in files)]
print(' '.join(out))
PY
)
  echo "ENTRIES $m $(echo $names | wc -w): $names"
  EFS_SAN_ONLY="$names" EFS_SAN_LOGDIR=$R/kj2-san-$m bash tests/sanitizer_check.sh $m > $R/kj2-$m.log 2>&1; echo "SAN $m rc=$?"; grep -E 'FAIL|NOTRUN|VERDICT' $R/kj2-$m.log | tail -12 | cut -c1-200
done
echo KJ_DONE
