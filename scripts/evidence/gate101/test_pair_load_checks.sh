#!/bin/bash
# The two checks pair_load.sh makes on every run, on made-up counters and logs.
set -u
src=$(cd "$(dirname "$0")/.." && pwd)/k465/pair_load.sh
eval "$(sed -n '/^counter_check()/,/^}/p;/^transport_check()/,/^}/p' "$src")"
fail() { echo "FAIL: $1"; exit 1; }
has() { case $1 in *"$2"*) ;; *) fail "$3: wanted '$2' in: $1";; esac; }
not() { case $1 in *"$2"*) fail "$3: '$2' in: $1";; esac; }
o=$(counter_check r 0 100000000 100100000 100663296 yes 68); has "$o" 'port_rcv_bytes=400000000 seconds=68' good; has "$o" 'quiet=yes' good; not "$o" BAD good
o=$(counter_check r 0 75497472 75497472 100663296 yes 68); not "$o" BAD 'three times written'
o=$(counter_check r 0 75497471 75497471 100663296 yes 68); has "$o" 'RDMA-BAD r' 'less than written'
o=$(counter_check r 0 100000000 112000000 100663296 yes 68); has "$o" 'quiet=no' busy; has "$o" 'NOTRUN r' busy; not "$o" BAD busy
o=$(counter_check r 0 "" 5 100663296 yes 68); has "$o" 'RDMA-BAD r' unreadable
EFS_RDMA_DEV=mlx5_0; S=$(mktemp -d); trap 'rm -rf "$S"' EXIT
mkdir -p $S/good/c $S/none $S/silent/c $S/tcp/c
echo 'x efsd: transport rdma: rdma on mlx5_0 (TCP carries setup)' > $S/good/c/n1.log
cp $S/good/c/n1.log $S/silent/c/; echo nothing > $S/silent/c/n2.log
echo 'x efs-fuse: transport tcp: asked' > $S/tcp/c/w.log
o=$(transport_check good); not "$o" BAD good
for d in none silent tcp; do o=$(transport_check $d); has "$o" "TRANSPORT-BAD $d" $d; done
echo "SELF-CHECK PASS"
