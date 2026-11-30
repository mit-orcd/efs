# K201 ior shape (section 3 of docs/status/2026-11/k201-ordered-size-20261128.md).
# usage: bash scripts/evidence/k201/ior.sh <throwaway built tree, after after_unmount.py edited it> [run dir]
# EFS_FUSE_PREFIX: the private libfuse. K201_RDMA: the RDMA device (default mlx5_0; empty for TCP).
tree=$1; R=${2:-/tmp/efs-k201-ior}; fuse=${EFS_FUSE_PREFIX:-/tmp/efs-merge117-fuse}; rdma=${K201_RDMA-mlx5_0}
pgrep -u $(id -u) -f "[e]fs-merge1[0-9][0-9]|[m]ake_test_summary|[s]anitizer_check" >/dev/null && { echo "gate running: not starting"; exit 9; }
cd $tree
if [ -d $R/out ]; then ~/bin/edelete --force --delete $R/out || exit 3; fi; mkdir -p $R/tmp
export TMPDIR=$R/tmp LD_LIBRARY_PATH=$fuse/lib64 PATH=$fuse/bin:$PATH
ls efsd efs-fuse efs-mgmt scripts/client.sh || exit 2
env | grep ^EFS_ && echo "(unset above)"; for v in $(env | sed -n 's/^\(EFS_[A-Z0-9_]*\)=.*/\1/p'); do unset $v; done
timeout -k 30 560 python3 scripts/evidence/ior/ior_scaling.py run --tree $tree --ior $HOME/efs-tools/ior-4.0.0/bin/ior --mpiexec $HOME/anaconda3/bin/mpiexec \
 --out $R/out --work $R/work --tag rbx-k201 --members 6 --runs 1 --np 4 --mounts 4 --easy-b 2g --hard-s 100 --quota 1G ${rdma:+--rdma-dev $rdma} --phase-deadline 300 --readback --port-base 18210 > $R/run.log 2>&1
echo "exit=$?"; tail -25 $R/run.log | cut -c1-300
d=$(ls -d $R/out/*/ | head -1); echo "$d"; ls $d | head -40
echo "== ior errors"; grep -hE "failed|WARNING|ERROR|partial" $d/ior-*.log | sed 's/[0-9]\{6,\}/N/g' | sort | uniq -c | sort -rn | head -20
echo "== client lines"; for f in $(find $d $R/work -name '*.log' | grep -iE 'mnt|client|mount' | head -8); do echo "$f $(grep -c 'put quota backpressure' $f) bp, admission-fail rc: $(grep -o 'write-admission-fail.* rc=-[0-9]*' $f | grep -o 'rc=-[0-9]*' | sort | uniq -c | tr '\n' ' ')"; done
grep -F "$R" /proc/mounts || echo "no mount left under $R"; pgrep -u $(id -u) -af "$R/work" | grep -v "bash -s" | head
