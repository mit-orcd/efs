#!/bin/bash
# gate_rdma passes a cell whose members and mount show RDMA, and fails one member, one mount or one step's own member on TCP
cd "$(dirname "$0")/../../.." && . scripts/evidence/gate101/common.sh
d=$(mktemp -d) || exit 1; trap 'rm -r "$d"' EXIT
o=$d/q3r/o; mkdir -p $o/loopback $o/gates/soak/soak/logs $o/gates/k13-tickets
echo '{"nodes": [{"id": 1}], "mounts": [{"path": "/x/mnt-a"}]}' > $o/cluster.json
echo '{}' > $o/gates/soak/result.json; echo '{"fixture": {"transport": "tcp"}}' > $o/gates/k13-tickets/result.json
r='transport rdma: rdma on mlx5_0 (TCP carries setup)'
good() { echo "efsd: $r" | tee $o/loopback/efsd-n1.log > $o/gates/soak/soak/logs/n1.log; echo "efs-fuse: $r" > $o/loopback/efs-fuse-mnt-a.log; }
good; gate_rdma $d mlx5_0 || { echo "good cell refused"; exit 1; }
gate_rdma $d mlx5_1 && { echo "other device accepted"; exit 1; }
for f in loopback/efsd-n1.log loopback/efs-fuse-mnt-a.log gates/soak/soak/logs/n1.log; do
    good; echo 'efsd: transport tcp (EFS_TRANSPORT=tcp)' > $o/$f
    gate_rdma $d mlx5_0 && { echo "$f on tcp accepted"; exit 1; }
done
good; echo '{"fixture": {"transport": "tcp"}}' > $o/gates/soak/result.json
gate_rdma $d mlx5_0 && { echo "a tcp step accepted"; exit 1; }
exit 0
