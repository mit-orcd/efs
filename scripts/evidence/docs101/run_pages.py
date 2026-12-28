#!/usr/bin/env python3
"""Run the command blocks of the 1.0.1 pages as written (docs/status/2026-12/docs-101-corrections-20261228.md).

usage: run_pages.py PAGE_COMMIT RUN > run.sh    (in a checkout)
On a mount host whose store slot is /data1/01: build v1.0.1-alpha in ~/orcd/scratch/efs/RUN/src, create
/data1/01/RUN and /tmp/efs/mounts/RUN, check ports 47432-47434 are free, then `bash run.sh > run.log 2>&1`.
Changed from the page: ports 1743x -> 4743x, mount directory under /tmp/efs/mounts/RUN, log path and
NODE/SERVER/UUID placeholders filled in. The kill -9 of the second mount is forced.
"""
import re, subprocess, sys
C, RUN = sys.argv[1], sys.argv[2]   # page commit, run name
M = f'/tmp/efs/mounts/{RUN}'
def page(p): return subprocess.check_output(['git', 'show', f'{C}:{p}'], text=True)
def blocks(p): return re.findall(r'```bash\n(.*?)```', page(p), re.S)
q = blocks('docs/using/quickstart.md')
ops = [b for b in blocks('docs/operations/operations.md') if 'session uuid' in b or 'raft-session' in b]
bench = [b for b in re.findall(r'```sh\n(.*?)```', page('docs/using/benchmarks.md'), re.S) if 'efs-bench NODE' in b]
assert len(q) == 4 and len(ops) == 2 and len(bench) == 1, (len(q), len(ops), len(bench))
def ports(s): return s.replace('17432', '47432').replace('17433', '47433').replace('17434', '47434')
step1, ready, step2, step3 = map(ports, q)
step2 = step2.replace('mnt="${EFS_DEMO_ROOT:?complete step 1 first}/mnt"', f': "${{EFS_DEMO_ROOT:?complete step 1 first}}" && mnt={M}/mnt')
step3 = step3.replace('"${EFS_DEMO_ROOT:?}/mnt"', f'"{M}/mnt"')
pair = ops[0].replace('/mnt/efs-fuse-efs.log', f'{M}/efs-fuse-mnt2.log')
fence = ops[1].replace('SERVER:PORT', '127.0.0.1:47432').replace('UUID', '"$U"')
bench = bench[0].replace('efs-bench NODE:PORT', './efs-bench 127.0.0.1:47432')
assert 'EFS_DEMO_ROOT}/mnt' not in step2 and M in step2 and M in step3
def show(name, body):
    return f"echo '=== {name}'\ncat <<'PAGE'\n{body}PAGE\necho '--- output'\n{body}echo \"--- rc=$?\"\n"
out = f"""set -u
cd ~/orcd/scratch/efs/{RUN}/src
export EFS_DEMO_DIR=/data1/01/{RUN}
echo host=$(hostname) date=$(date)
./efsd --version; ./efs-fuse --version
"""
out += show('quickstart step 1', step1)
out += 'for i in $(seq 60); do ./efs-mgmt status 127.0.0.1:47432 | grep -q "Protection: full" && break; sleep 1; done\n'
out += show('quickstart readiness', ready)
out += show('quickstart step 2', step2)
out += show('benchmarks', bench)
# crashed mount (forced): a second mount, an appender, SIGKILL, remount so one log holds two sessions
out += f"""mnt2={M}/mnt2; mkdir -p "$mnt2"
echo '=== forced: second mount and an append writer'
./scripts/client.sh 127.0.0.1:47432 "$mnt2"
"""
out += show('operations: save the pair while healthy', pair)
out += f"""SAVED="$({pair.strip()})"
echo "$SAVED" > ~/orcd/scratch/efs/{RUN}/saved-pair
U=$(echo "$SAVED" | sed -n 's/.*session uuid=\\([0-9a-f]*\\) .*/\\1/p')
P=$(echo "$SAVED" | sed -n 's/.*efs-fuse daemon pid=//p')
python3 -c 'import os,sys,time
fd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT,0o644); os.write(fd,b"k"*4096)
print(os.fstat(fd).st_ino,flush=True); time.sleep(600)' "$mnt2/held" > ~/orcd/scratch/efs/{RUN}/ino &
HOLDER=$!
for i in $(seq 30); do [ -s ~/orcd/scratch/efs/{RUN}/ino ] && break; sleep 1; done
INO=$(cat ~/orcd/scratch/efs/{RUN}/ino); echo "U=$U P=$P ino=$INO"
ps -o args= -p "$P" | grep -F "$mnt2" >/dev/null && kill -9 "$P"
kill "$HOLDER"; wait "$HOLDER" 2>/dev/null
echo '--- stat on the dead mount'; stat "$mnt2"
fusermount3 -u "$mnt2"
./scripts/client.sh 127.0.0.1:47432 "$mnt2"
echo '--- one log, two sessions'; grep -E 'efs-fuse daemon pid=|session uuid=' {M}/efs-fuse-mnt2.log
echo '--- proof 2: the old process'; ps -o args= -p "$P"; echo "ps rc=$?"
echo '--- proof 3: the cluster'
./efs-mgmt raft-rights-holder 127.0.0.1:47432 "$INO"
./efs-mgmt raft-append-holders 127.0.0.1:47432 "$INO"
"""
out += show('operations: fence', fence)
out += f"""echo '--- after the fence, from the first mount'
timeout 40 python3 -c 'import os,sys
fd=os.open(sys.argv[1],os.O_WRONLY|os.O_APPEND); print("append",os.write(fd,b"z")); os.fsync(fd); os.close(fd); print("size",os.stat(sys.argv[1]).st_size)' {M}/mnt/held; echo "rc=$?"
./scripts/client.sh stop "$mnt2"; echo "stop mnt2 rc=$?"
echo '=== member down (guide status text), then the same start command'
./scripts/server.sh stop "$EFS_DEMO_ROOT/s3"; echo "rc=$?"
sleep 5; ./efs-mgmt status 127.0.0.1:47432; echo "status rc=$?"
./scripts/server.sh 127.0.0.1:47434 "$EFS_DEMO_ROOT/s3"; echo "start rc=$?"
for i in $(seq 60); do ./efs-mgmt status 127.0.0.1:47432 | grep -q "Protection: full" && break; sleep 1; done
./efs-mgmt status 127.0.0.1:47432; echo "status rc=$?"
"""
out += f"echo '=== guide: io_uring refusal'; ./efs-fuse 127.0.0.1:47432 {M}/mnt -o io_uring; echo rc=$?\n"
out += show('quickstart step 3', step3)
out += 'echo "demo root $EFS_DEMO_ROOT"; grep /tmp/efs/mounts/' + RUN + ' /proc/mounts || echo "no mount left"; echo DONE\n'
sys.stdout.write(out)
