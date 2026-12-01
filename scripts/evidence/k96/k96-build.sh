#!/bin/bash
# build the head and a copy with the K96 fix's call site reverted (forwarded STATUS takes the proof slots again)
W=${K96_W:-/tmp/efs-gate-k96}; cd $W || exit 2
export EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse
libdir=$EFS_FUSE_PREFIX/lib64; [ -d $libdir/pkgconfig ] || libdir=$EFS_FUSE_PREFIX/lib
export PKG_CONFIG_PATH=$libdir/pkgconfig LD_LIBRARY_PATH=$libdir
FL="$(pkg-config --libs fuse3) -Wl,-rpath,$libdir"
mkdir -p head log && tar -xzf $HOME/efs-base-6ede10a1e.tar.gz -C head || exit 2
(cd head && zcat ../k96h.gz | git apply --binary -p1) > log/apply.log 2>&1 || { echo apply-failed; exit 2; }
(cd head && make -j24 FUSE_LIBS="$FL" efsd efs-bench efs-mgmt > ../log/build-head.log 2>&1) || { echo build-failed head; exit 2; }; echo built head
cp -a head unfixed && python3 - <<'Q' || exit 2
from pathlib import Path
p = Path('unfixed/src/server/raft_host.c'); s = p.read_text()
old = '''        pc = !clen ? server_peer_read_conn_get(host, port) :
             host_submit_read_only(cmd,clen) ? server_peer_status_conn_get(host, port) :
                                               server_peer_conn_get(host, port);
'''
new = '''        pc = host_submit_read_only(cmd,clen) ? server_peer_read_conn_get(host, port) :
                                             server_peer_conn_get(host, port);
'''
assert s.count(old) == 1; p.write_text(s.replace(old, new))
Q
(cd unfixed && make -j24 FUSE_LIBS="$FL" efsd efs-bench efs-mgmt > ../log/build-unfixed.log 2>&1) || { echo build-failed unfixed; exit 2; }; echo built unfixed
