#!/bin/bash
# K264/K265: from the operator machine. run.sh build|up|fill|run [ROUNDS]|sum TREE|probe|whatif|down
# Needs: git archive of base and head in $W on ORCD as base.tar and head.tar (shared home); FUSE=<built libfuse prefix>.
# Four members fcstor003-006, client fcstor011, RDMA mlx5_2, 2+1, port 19640. Run nothing else on these hosts meanwhile.
set -euo pipefail
O=${ORCD:-/Users/mike/git/efs/.claude/coord-scripts/orcd}
here=$(cd "$(dirname "$0")" && pwd)
nodes=(fcstor003 fcstor004 fcstor005 fcstor006) client=fcstor011
r() { local h=$1; shift; $O $h "env ${ENVS:-} bash -s -- $*" < "$here/host.sh" 2> >(grep -v bashrc >&2); }
c() { $O $client "mkdir -p /tmp/k264-\$USER && MEMBERS='$(members)' bash \$HOME/efs-k264/client.sh $*" 2> >(grep -v bashrc >&2); }
members() { cat "${TMPDIR:-/tmp}/k264.members"; }
case $1 in
build)
    $O $client 'cat > $HOME/efs-k264/probe.py' < "$here/../k265/probe.py"
    $O $client 'cat > $HOME/efs-k264/reduce.py' < "$here/../k265/reduce.py"
    ENVS="FUSE=${FUSE:?}" r $client build ;;
up)
    seed=$(r ${nodes[0]} start 1 -)
    list=$seed
    for i in 1 2 3; do list="$list $(r ${nodes[$i]} start $((i+1)) $seed)"; done
    echo "$list" > "${TMPDIR:-/tmp}/k264.members"
    $O $client 'cat > $HOME/efs-k264/client.sh' < "$here/client.sh"
    echo "$list"
    ;;
fill|run|sum|probe|whatif) c "$(members | cut -d' ' -f1)" "$@" ;;
down)
    for h in "${nodes[@]}"; do r $h stop; done
    $O $client 'rm -f /tmp/k264-$USER/fuse.log /tmp/k264-$USER/big.sha; rmdir /tmp/k264-$USER/mnt /tmp/k264-$USER 2>/dev/null; true'
    ;;
esac
