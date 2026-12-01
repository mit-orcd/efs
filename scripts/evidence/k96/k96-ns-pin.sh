#!/bin/bash
# Two facts behind the Nov 30 self-check on node9900, on any host with fuse-overlayfs; a few seconds each, no cluster.
# 1. `unshare -f --kill-child` ignores SIGTERM: only SIGKILL ends it and its namespace.
# 2. A second mount namespace (propagation private, unshare's default) keeps a FUSE daemon alive after the host
#    unmounted; with --propagation slave the unmount reaches the copy and the daemon exits.
# An outer namespace with shared mounts stands for the host. Run it only on a host where nobody else is testing: the
# outer namespace is private (it refuses to start beside a FUSE mount of yours), which a shared host does not allow.
now() { date +%s%N; }
ms() { echo $((($(now) - $1) / 1000000)); }
if [ "$1" = --inside ]; then
    cd $2 && mount --make-rshared / || exit 2
    for sig in TERM KILL; do
        unshare -rnmpf --mount-proc --kill-child sleep 6 & h=$!; read -t 1 <> <(:)
        s=$(now); kill -$sig $h; wait $h 2>/dev/null; echo "kill -$sig: unshare ended after $(ms $s) ms (its sleep had 5 s left)"
    done
    for arm in none private slave; do
        mkdir -p $arm/{l,u,w,m}
        fuse-overlayfs -f -o lowerdir=$arm/l,upperdir=$arm/u,workdir=$arm/w $arm/m & d=$!
        for i in $(seq 50); do mountpoint -q $arm/m && break; read -t 0.1 <> <(:); done
        mountpoint -q $arm/m || { echo "$arm: no mount"; exit 2; }
        h=; [ $arm = none ] || { unshare -rnmpf --mount-proc --propagation $arm --kill-child sleep 8 & h=$!; read -t 1 <> <(:); }
        [ -z "$h" ] || { kill -0 $h || { echo "$arm: the holder did not start"; exit 2; }; echo "$arm: holder alive, its copies of the mount: $(grep -c "$PWD/$arm/m" /proc/$(pgrep -P $h)/mounts)"; }
        s=$(now); umount $arm/m; rc=$?
        while kill -0 $d 2>/dev/null && [ $(ms $s) -lt 15000 ]; do read -t 0.1 <> <(:); done
        echo "$arm: umount rc=$rc, daemon gone after $(ms $s) ms (a holder had 7 s left)"
        [ -z "$h" ] || { kill -KILL $h; wait $h; } 2>/dev/null   # the private holder has ended by now
        wait $d
    done
    exit 0
fi
awk '$3 ~ /^fuse(\.|$)/ {found = 1} END {exit !found}' /proc/mounts && { echo "NOTRUN: a FUSE mount exists here"; exit 3; }
d=$(mktemp -d ${TMPDIR:-/tmp}/efs-gate-ns-pin-XXXX) || exit 2
unshare -rmpf --mount-proc --kill-child bash "$(readlink -f "$0")" --inside $d; rc=$?
$HOME/bin/edelete --force --delete $d > /dev/null; exit $rc
