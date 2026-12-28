#!/usr/bin/env bash
set -euo pipefail
run=a11-client-20261218
commit=dcf100f2bae4
src=$HOME/efs/src/$commit-a11-client
bin=/tmp/efs/bin/$commit
log=/tmp/efs/logs/$commit/$run
mount=/tmp/efs/mounts/$run
mkdir -p "$bin" "$(dirname "$mount")"
for tool in efs-fuse efs-mgmt; do
    if [ ! -e "$bin/$tool" ]; then install -m 755 "$src/$tool" "$bin/$tool"; fi
    cmp "$src/$tool" "$bin/$tool"
done
export EFS_TRANSPORT=tcp
export PATH=$HOME/efs/libfuse/3.18.3/bin:$PATH
sha256sum "$bin/efs-fuse" "$bin/efs-mgmt"
ldd "$bin/efs-fuse" | grep libfuse
mkdir "$mount"
screen -dmS a11-client-mount bash -c 'echo "$$" >"$1"; shift; exec "$1" "$2" "$3" -f >"$4" 2>&1'     a11 "$log/mount.pid" "$bin/efs-fuse" 10.1.223.61:24910 "$mount" "$log/mount.log"
