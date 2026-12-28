#!/usr/bin/env bash
set -euo pipefail
ip=$1
slot=/data1/12
run=a11-client-20261218
store=$slot/$run
commit=dcf100f2bae4
src=$HOME/efs/src/$commit-a11-client
bin=/tmp/efs/bin/$commit
log=/tmp/efs/logs/$commit/$run
test "$(findmnt -n -o TARGET -T "$slot")" = "$slot"
test -w "$slot"
test ! -e "$store"
mkdir -p "$log" "$bin"
if [ ! -e "$bin/efsd" ]; then
    install -m 755 "$src/efsd" "$bin/efsd"
fi
cmp "$src/efsd" "$bin/efsd"
mkdir "$store"
export EFS_STORE_ROOT=$store EFS_TRANSPORT=tcp
if [ "$ip" = 10.1.223.61 ]; then
    set -- "$ip:24910"
else
    set -- --join 10.1.223.61:24910 --listen "$ip:24910"
fi
screen -dmS a11-client-member bash -c 'echo "$$" >"$1"; out=$2; shift 2; exec "$@" >"$out" 2>&1'     a11 "$log/member.pid" "$log/member.log" "$bin/efsd" "$@" "$store" --quota 40G --discovery-port 0
