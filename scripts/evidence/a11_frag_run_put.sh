#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source "$here/a11_frag_run_pairs.sh"

"$o" fcstor004 "cat > '$l/pairs.py'" < "$here/a11_frag_pairs.py"
for size in 4096 16384 115712; do
    for endpoint in "${endpoints[@]}"; do
        "$o" fcstor004 "EFS_TRANSPORT=tcp timeout 15 $b/efs-mgmt io-stats $endpoint"
    done > "$raw/put-$size-before.stats"
    read_case "put-$size" create "put-$size" "${endpoints[@]}"
    for endpoint in "${endpoints[@]}"; do
        "$o" fcstor004 "EFS_TRANSPORT=tcp timeout 15 $b/efs-mgmt io-stats $endpoint"
    done > "$raw/put-$size-after.stats"
done
