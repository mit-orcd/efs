#!/bin/bash
# dry_run_host.sh tcp|rdma SHA BASE.tar.gz PATCH.gz|- ARTIFACTS
# One host of the candidate dry run (docs/status/2026-11/candidate-run-driver-20261124.md): build SRC and FAULTS from the base archive
# (plus a gzipped `git diff` when SHA is ahead of it), then one scripts/candidate_run.py attempt. Run it inside screen.
# The attempt runs on local disk: a node store on an NFS home is refused at startup. Logs and tables are copied to ARTIFACTS/<t>;
# ARTIFACTS/<t>.rc is the done marker, written after the copy. Environment: EFS_FUSE_PREFIX (required), BRANCH, RDMA_DEV and RDMA_IP
# (rdma), SKIP (default SK,SR,SIT,SIR). It refuses to start when its directories exist: remove them by hand first.
set -u
t=$1 SHA=$2 BASE=$3 PATCH=$4 A=$5
case $t in
  tcp)  X="" ;;
  rdma) X="--rdma-dev ${RDMA_DEV:?} --rdma-ip ${RDMA_IP:?}" ;;
  *) echo "usage: $0 tcp|rdma SHA BASE PATCH ARTIFACTS" >&2; exit 2 ;;
esac
R=/tmp/efs-s6-run/$t
export TMPDIR=/tmp/efs-s6-tmp EFS_FUSE_PREFIX=${EFS_FUSE_PREFIX:?} EFS_GIT_ID=${SHA:0:9} EFS_GIT_DESCRIBE=${SHA:0:9} EFS_GIT_BRANCH=${BRANCH:-candidate}
mkdir -p $TMPDIR $A /tmp/efs-s6-run
done_() { echo "$1 $(date '+%F %T')" > "$A/$t.rc"; exit; }
{ [ -e $R ] || [ -e $A/$t ]; } && done_ "SETUP $R or $A/$t exists"
for d in src faults; do
  D=/tmp/efs-s6-$d
  [ -e $D ] && done_ "SETUP $D exists"
  mkdir $D && tar -xzf $BASE -C $D || done_ "SETUP $d"
  [ $PATCH = - ] || gzip -dc $PATCH | patch -d $D -p1 --no-backup-if-mismatch > $A/$t-patch-$d.log 2>&1 || done_ "SETUP $d patch"
done
bins="all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client"  # several groups start the fault daemon from SRC
(cd /tmp/efs-s6-src && make -j16 $bins) > $A/$t-build-src.log 2>&1 || done_ "BUILD-FAILED src"
(cd /tmp/efs-s6-faults && make EFS_FAULTS=1 -j16 $bins) > $A/$t-build-faults.log 2>&1 || done_ "BUILD-FAILED faults"
for d in src faults; do /tmp/efs-s6-$d/efsd --version; sha256sum /tmp/efs-s6-$d/{efsd,efs-fuse,efs-mgmt,tests/faults/efsd,tests/faults/symlink-replay-client}; done > $A/$t-identity.txt 2>&1
echo BUILD-OK
cd /tmp/efs-s6-src
python3 scripts/candidate_run.py --transport $t $X --skip ${SKIP:-SK,SR,SIT,SIR} --src /tmp/efs-s6-src --faults /tmp/efs-s6-faults --sha $SHA --dir $R > $A/$t.out 2>&1
rc=$?
# stores and payloads stay on the host: logs, tables and result files only
(cd $R && find . -type f \( -name '*.log' -o -name '*.json' -o -name '*.tsv' -o -name '*.md' -o -name '*.txt' -o -name '*.out' -o -name SHA256SUMS -o -name complete -o -name commit -o -path './logs/*' \) -size -50M -print0 | tar --null -T - -cf -) | (mkdir $A/$t && tar -C $A/$t -xf -) && (cd $A/$t && sha256sum --quiet -c SHA256SUMS) > $A/$t-copy.log 2>&1 || done_ "DRIVER-RC $rc COPY-FAILED"
done_ "DRIVER-RC $rc"
