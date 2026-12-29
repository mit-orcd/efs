#!/bin/bash
# Part 8c of the release gate: K549's upgrade from 1.0.1 on one host (scripts/evidence/k549/files-job.sh): killed and
# clean stop, one and two damaged members, each over TCP and RDMA. Host fstor007 (mlx5_0, /data1/efs). The same cells with
# the members on three server hosts run from the Mac: scripts/evidence/k549/hosts.sh.
# Usage: p8c.sh COMMIT [HOST]
. "$(dirname "$0")/common.sh"
BASE=$(git -C "$GATE_ROOT" rev-parse --verify '156e831bb7bd^{tree}') && bash "$GATE_SEND" 156e831bb7bd >/dev/null \
    || gate_fail "the 1.0.1 tree was not sent; nothing was started"
body() {
    unset EFS_GIT_ID EFS_GIT_DESCRIBE EFS_GIT_BRANCH   # the job builds two trees; one id must not name both
    R=$STORE bash $T/scripts/evidence/k549/files-job.sh $C 156e831bb7bd > $D/job.log 2>&1
    cp $STORE/*.log $D/
    grep -E ' rc=|mounts left|^done|no source' $D/job.log
    grep -q '^done' $D/job.log && grep -q '^mounts left: 0' $D/job.log && ! grep -qE 'rc=[1-9]' $D/job.log \
        && [ "$(grep -cE '^(files|clean|upgrade|two)-(tcp|rdma) rc=0' $D/job.log)" = 8 ]
}
case "${2:-}" in ""|--small) HOST_ARG=fstor007;; *) HOST_ARG=$2; set -- "$1" "${@:3}";; esac
gate_main p8c "$HOST_ARG" cluster 60 "1.0.2 gate part 8c: K549 upgrade from 1.0.1" body "$@"
