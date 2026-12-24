# the changed test_k36_recovery: red control (member refusal removed), then head and base under TSan
R=$HOME/orcd/scratch/efs/k387land; . $R/env.sh; exec </dev/null
while ! grep -q '^DONE' $R/k106.out; do sleep 20; done
M=$HOME/orcd/scratch/efs/434bd8121c-k36red
mkdir $M || exit 9; (cd $HOME/orcd/scratch/efs/434bd8121c-k387 && tar -c --exclude=./docs --exclude=./results .) | (cd $M && tar -x)
sed -i 's/if (rr == EFS_OK && got == p->fragment_len && !memcmp(sum, p->sum, EFS_SUM_SIZE))/if (rr == EFS_OK || rr == EFS_ERR_CHECKSUM)/' $M/src/server/store.c
grep -c 'if (rr == EFS_OK || rr == EFS_ERR_CHECKSUM)' $M/src/server/store.c
arm head; (cd $M && rm -f tests/faults/efsd && make -j32 all tests/faults/efsd > $R/build-k36red.log 2>&1) || echo BUILD FAIL
for i in 1 2 3; do (cd $M && EFS_STORE_ROOT=$D/k36red TMPDIR=$D/tmp timeout 600 python3 tests/test_k36_recovery.py > $R/k36red-$i.log 2>&1); echo "red $i rc=$? $(grep -o 'node 3 did not refuse one' $R/k36red-$i.log | head -1)"; done
for i in $(seq 1 20); do for a in head base; do [ $a = base ] && [ $i -gt 5 ] && continue; arm $a; EFS_SAN_ONLY=k36_recovery timeout 900 bash tests/sanitizer_check.sh tsan > $R/k36new-$a-$i.log 2>&1; echo "$a $i rc=$? $(grep VERDICT $R/k36new-$a-$i.log | cut -d';' -f1)"; done; done
echo DONE
