#!/bin/bash
# on a build host: copies of the 64 tree, each with one thing changed
# 64b: pressure flush batch 64; 64m: reclaim sweep 32; 64r: bufpool's parity reserve 32; 64n: RDMA send buffers 32
# (before EFS_PRESSURE_FLUSH_CHUNKS existed, 64c put the pressure flush's argument back to 32: see the page)
cd ~/k260st || exit 1
one() { local t=src$1 f=$2 old=$3 new=$4
  rm -rf $t.tmp; cp -a src64 $t || exit 1
  grep -qF "$old" $t/$f || { echo "$t: pattern not found"; exit 1; }
  python3 -c 'import sys; p,o,n=sys.argv[1:]; s=open(p).read(); assert s.count(o)==1; open(p,"w").write(s.replace(o,n))' $t/$f "$old" "$new" || exit 1
  (cd $t && make -j48 efsd efs-fuse efs-mgmt > ../b-$t.log 2>&1) || { echo "$t build failed"; exit 1; }
  echo "$t efs-fuse $(sha256sum $t/efs-fuse | cut -c1-16) changed: $(diff -r src64/src $t/src | grep -c '^>') line(s)"; }
one 64b src/client/client_internal.h '#define EFS_PRESSURE_FLUSH_CHUNKS 32' '#define EFS_PRESSURE_FLUSH_CHUNKS 64'
one 64m src/client/write.c 'while (n < EFS_WRITE_PIPELINE) {' 'while (n < 32) {'
one 64r src/client/bufpool.c '((uint64_t)EFS_WRITE_PIPELINE * EFS_CHUNK_SIZE)' '((uint64_t)32 * EFS_CHUNK_SIZE)'
one 64n src/common/rdma.c '#define EFS_RDMA_NSEND         EFS_WRITE_PIPELINE' '#define EFS_RDMA_NSEND         32'
