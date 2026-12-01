#!/bin/bash
# k96-run.sh inside a user+net+mount namespace: disk and tmpfs stores at three sizes, alternated; one strace round
W=/tmp/efs-gate-k96; cd $W || exit 2
mkdir -p tmp shm && mount -t tmpfs -o size=8g tmpfs shm || echo no-tmpfs
probe() { TMPDIR=$1 timeout 300 python3 -u k96-probe.py head $2 $3 2>> log/probe.err; }
for r in 1 2 3 4 5; do
    for s in 8M 4M 2M; do probe $W/tmp disk $s; probe $W/shm tmpfs $s; done
done
cat > efsd-strace <<Q
#!/bin/sh
exec strace -D -f --seccomp-bpf -yy -T -qq -e trace=fsync,fdatasync,sync_file_range,syncfs -o $W/log/strace.\$\$ $W/head/efsd "\$@"
Q
chmod +x efsd-strace
echo "== strace"; K96_EFSD=$W/efsd-strace probe $W/tmp strace 8M
echo RUN-DONE
