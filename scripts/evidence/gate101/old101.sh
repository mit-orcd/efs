# Sourced on the Mac by p8b.sh and p8c.sh (after common.sh): sends 1.0.1's tree, named on the host by the tree
# (send-src.sh); old101 builds it there as $D/old.
BASE=$(git -C "$GATE_ROOT" rev-parse --verify '156e831bb7bd^{tree}') \
    && [ "$BASE" = "$(git -C "$GATE_ROOT" rev-parse 'v1.0.1-alpha^{tree}')" ] \
    && bash "$GATE_SEND" 156e831bb7bd >/dev/null || gate_fail "the 1.0.1 tree was not sent; nothing was started"
BINS='efsd efs-fuse efs-mgmt efs-bench tests/faults/efsd'
old101() {   # $1: BASE  $2: BINS
    local src=$HOME/orcd/scratch/efs/efs-src.git
    mkdir $D/old && git -C $src archive $1 | tar -x -C $D/old || return 1
    git -C $src -c core.quotepath=false ls-tree -r $1 -- Makefile include src deps tests scripts | gate_tree_check $D/old || return 1
    (cd $D/old && make -j16 EFS_GIT_ID=156e831bb7bd EFS_GIT_DESCRIBE=156e831bb7bd $2 > $D/old-build.log 2>&1) || return 1
    make -j16 $2 > $D/build.log 2>&1 || return 1   # the tested tree, $T
    gate_build_check $D/old 156e831bb7bd base && gate_build_check $T $C plain \
        && C=156e831bb7bd gate_hooks plain $D/old/efsd $D/old/efs-fuse && gate_hooks plain $T/efsd $T/efs-fuse
}
