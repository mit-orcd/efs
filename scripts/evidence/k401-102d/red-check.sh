R=/data1/06/k401d
say() { echo "$*" >> $R/out3; }; stop() { say "STOP: $*"; say DONE; exit 1; }
export PYTHONDONTWRITEBYTECODE=1 EFS_STORE_ROOT=$R/store TMPDIR=/tmp/efs/mounts/k401d PATH=$R/bin:$PATH EFS_EVIDENCE_PORTS=19300-19399 EFS_EVIDENCE_REUSE=1
F=$HOME/efs/libfuse/3.18.3; export EFS_FUSE_PREFIX=$F LIBFUSE_PREFIX=$F LD_LIBRARY_PATH=$F/lib:$F/lib64
cp -a $R/tree $R/mut && cd $R/mut || stop copy
sed -i 's/c->gen == key/(key == key)/g; s/e->gen == tg/(tg == tg)/g' src/client/read.c
say "mutated lines $(git diff --numstat src/client/read.c | cut -f1)"
make -j16 FUSE_ROOTS=$F efs-fuse efs-mgmt tests/faults/efsd > $R/build-mut.log 2>&1 || stop build
K401T_CASES='inflight-first-overwrite' timeout 900 /usr/bin/python3 tests/test_k401_remote.py . > $R/log/mut.log 2>&1 < /dev/null
say "mutated remote rc=$? $(grep -m1 -o 'STALE chunk.\{0,60\}' $R/log/mut.log)"
say DONE
