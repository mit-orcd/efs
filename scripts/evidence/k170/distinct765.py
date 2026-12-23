"""K170 distinct-host TCP controller. Run on the coordinator after shared checkout."""
import sys, json, subprocess
from pathlib import Path
import private765 as gd

p = Path(sys.argv[1])
cl = json.loads(p.read_text())
gd.use(cl)
c, g = gd.control(cl)
g.step = print
m, peer = cl['mounts']
home = Path(__file__).parent
host = m['host']

def check(result):
    rc, text = result
    if rc:
        raise RuntimeError((rc,text[-1200:]))

def job(name, body):
    rc, out, err = gd.ssh(host, f"bash -e -c 'cat > {name}.sh && bash -e {name}.sh </dev/null'", body, timeout=1800)
    (p.parent/(name+'.log')).open('x').write(out+err)
    print(name,rc,out[-550:],err[-300:])
    check((rc,out+err))
    return out

def setup():
    for role in cl['nodes'] + [m]:
        h = role['host']
        cmd = 'test ! -e '+cl['screen_root']+' && command -v screen && test -x '+c.q.source(h)+'/efs-mgmt'
        if 'store' in role:
            cmd += ' && test -w /data1/11 && test ! -e '+cl['private_cluster']['root']+' && test -z "$(ss -ltnH sport = :'+role['addr'].split(':')[1]+')" && df -h /data1/11'
        else:
            cmd += ' && test -r /dev/fuse && test ! -e '+cl['private_cluster']['mount_root']+' && command -v strace'
        subprocess.run([cl['ssh'],h,cmd],check=True)
    job('probe',env+'mpiexec --version\n"$ior" -h || test $? = 1\n')
    check(c.owned_setup(g))

env = """set -eo pipefail
mpi=/usr/mpi/gcc/openmpi-5.0.10rc2.2605121430
export PATH="$mpi/bin:$PATH" LD_LIBRARY_PATH="$mpi/lib:$LD_LIBRARY_PATH"
export ior="$HOME/efs-tools/ior-4.0.0-ompi/bin/ior"
export OMPI_MCA_btl=self,sm OMPI_MCA_pml=ob1
export PRTE_MCA_prte_tmpdir_base="$TMPDIR"
"""
paths = f"""
a={m['path']}
b={peer['path']}
mountpoint -q "$a"
mountpoint -q "$b"
"""
def run(tag, mixed=False):
    body = env + paths + f'export tag={tag}\n'
    if mixed:
        body += "cat >\"$tag\".py <<'ENDPY'\n"+(home/'mix765.py').read_text()+"\nENDPY\npython3 -u \"$tag\".py \"$a\" \"$tag\" >\"$tag\".resize 2>&1 &\nmix=$!\n"
    body += """mpiexec --bind-to none --oversubscribe -n 16 bash -c '
exec strace -qq -ttt -y -T -s 0 -o "$tag.$OMPI_COMM_WORLD_RANK.trace" -e trace=write,pwrite64,fsync,fdatasync,close,truncate,ftruncate "$ior" "$@"' _ -a POSIX -F -e -i 1 -t 2m -b 512m -o "$a/$tag" -w -W -r -R -G 765 -k
"""
    if mixed:
        body += 'wait "$mix"\ncat "$tag".resize\n'
    job(tag,body)
    for side in ('a','b'):
        job(tag+'-'+side,paths+f'cd "${side}"\nsha256sum {tag}.*\n')
    first,second = [(p.parent/(tag+'-'+x+'.log')).read_text() for x in ('a','b')]
    assert first == second and len(first.splitlines()) == 16
    print(tag,'16 checksums matched')

if __name__ == '__main__':
    if sys.argv[2] == 'setup':
        setup()
    elif sys.argv[2] == 'stop':
        for mount in (peer,m):
            check(c.client_stop(g,mount))
            (p.parent/(Path(mount['path']).name+'.log')).open('x').write(gd.client_log(mount))
        check(c.stop_cluster(g))
    else:
        for tag in sys.argv[2:]:
            run(tag,tag.startswith('mixed'))
