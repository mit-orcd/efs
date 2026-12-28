#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/a11_frag_run_pairs.sh"

stats() {
    "$o" fcstor004 "set -e; export EFS_TRANSPORT=tcp; for endpoint in ${endpoints[*]}; do timeout 15 $b/efs-mgmt io-stats \$endpoint; done"
}

for host in "${hosts[@]}"; do
    "$o" "$host" "cat > '$l/damage.py'" < "$here/a11_frag_damage.py"
done
for fault in truncate payload-padding tail-padding; do
    read_case "seed-ordinary-$fault" create "ordinary-$fault" "${endpoints[@]}"
    inode=$(awk -v id="ordinary-$fault" '$1==id {print $2}' "$raw/seed-ordinary-$fault.log")
    [[ $inode =~ ^[0-9]+$ ]]
    matches=()
    for host in "${hosts[@]}"; do
        path=$("$o" "$host" "python3 '$l/damage.py' '$inode' '$fault'")
        if [ -n "$path" ]; then matches+=("$host"); fi
    done
    [ "${#matches[@]}" -eq 1 ]
    stats > "$raw/$fault-before.stats"
    "$o" "${matches[0]}" "python3 '$l/damage.py' '$inode' '$fault' --apply" > "$raw/$fault-object.txt"
    test -s "$raw/$fault-object.txt"
    read_case "ordinary-$fault" fault "ordinary-$fault" "${endpoints[@]}"
    stats > "$raw/$fault-after.stats"
done
