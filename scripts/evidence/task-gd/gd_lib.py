"""Task GD helpers for the controller scripts that run on the Mac and reach the fcstor hosts through task_gd_ssh.sh."""
import shlex, uuid
import json, os, re, subprocess, sys, time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SSH = os.environ.get('GD_SSH') or str(HERE / 'task_gd_ssh.sh')


def use(cl):
    """The cluster description's `ssh` wrapper (PROG HOST COMMAND, e.g. the coordinator's orcd), as qualify.py uses it."""
    global SSH, SCREEN_ROOT
    SCREEN_ROOT = cl.get("screen_root")
    SSH = cl.get('ssh') or SSH


def control(cl):
    """qualify.py's own start and stop of the described cluster, for a plugin that restarts or stops it."""
    sys.path.insert(0, str(HERE.parents[1]))
    import qualify as Q

    class Shim:
        cluster = cl
        source, helper, mgmt_cmd, mgmt = Q.Qualify.source, Q.Qualify.helper, Q.Qualify.mgmt_cmd, Q.Qualify.mgmt

    def run(label, host, cmd, deadline):
        rc, out, err = ssh(host, cmd, timeout=deadline)
        print(f'{label} {host} rc={rc}', flush=True)
        return rc, out + err
    class Screened(Q.PrivateCluster):
        """Only change the lifetime of the private daemons. Keep their logs."""
        def start_node(self, g, node, join=False):
            host, addr, store = node['host'], node['addr'], node['store']
            daemon = self.q.source(host) + '/efsd'
            args = ['--join', cl['seed'], '--listen', addr] if join else [addr]
            cmd = shlex.join([daemon, *args, store, '--quota', self.pc['quota'], '--discovery-port', '0'])
            root = self.pc['root']
            log = store + '.log'
            serial = uuid.uuid4().hex[:10]
            job = (f'{cmd} >>{log} 2>&1 & pid=$!; echo $pid >{store}.pid; '
                   f'wait $pid; rc=$?; echo $rc >{store}.{serial}.rc; echo $rc >{store}.rc')
            setup = (f'set -e; mkdir -p {root}; test ! -L {store}; '
                     f'test -z "$(ss -ltnH sport = :{addr.split(":")[1]})"; '
                     f'test ! -e {store}.pid || test "$(cat {store}.rc)" = 0; '
                     f'echo pending > {store}.rc; mkdir -p {store}; '
                     f'{self.client_env()} screen -dmS gd-{serial} bash -c {shlex.quote(job)}')
            rc, text = g.run('screen-start', host, setup, 300)
            if rc:
                return rc, text
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                rc, text = g.run('listener', host, f'ss -ltnpH | grep -F "{addr} " | grep -F "pid=$(cat {store}.pid),"', 30)
                if not rc:
                    return 0, text
            return 1, 'listener unavailable'

        def stop_node(self, g, node):
            host, store = node['host'], node['store']
            daemon = self.q.source(host) + '/efsd'
            cmd = (f'pid=$(cat {store}.pid) || exit 1; '
                   f'test "$(readlink -f /proc/$pid/exe)" = "$(readlink -f {daemon})" && '
                   f'tr "\\0" "\\n" </proc/$pid/cmdline | grep -Fxq {store} && '
                   f'kill -TERM "$pid" || exit 1; '
                   f'timeout 120 tail --pid="$pid" -f /dev/null && test "$(cat {store}.rc)" = 0')
            return g.run('screen-stop', host, cmd, 300)

    controller = Screened if cl.get("screen_root") else Q.PrivateCluster
    return controller(Shim()), SimpleNamespace(run=run)


def client_log(m):
    mount = Path(m['path'])
    rc, text, err = ssh(m['host'], f'cat {mount.parent}/efs-fuse-{mount.name}.log')
    if rc:
        raise RuntimeError(f'client log of {m["host"]}:{mount}: rc={rc} {err.strip()[-200:]}')
    return text


SCREEN_ROOT = None


def ssh(host, cmd, stdin=None, timeout=300):
    if SCREEN_ROOT:
        token = uuid.uuid4().hex[:12]
        root = shlex.quote(SCREEN_ROOT)
        prefix = (f'mkdir -p {root}/tmp && cd {root} || exit 1; '
                  'export TMPDIR="$PWD/tmp" SCREENDIR="$PWD/screens" PYTHONDONTWRITEBYTECODE=1; '
                  'mkdir -pm700 "$SCREENDIR" || exit 1; ')
        if stdin is not None or 'scripts/client.sh' in cmd or 'efs-mgmt' in cmd or cmd.startswith('touch '):
            if stdin is not None:
                prefix += f'cat >{token}.in || exit 1; '
                cmd += f' <{token}.in'
            job = f'bash -c {shlex.quote(cmd)} >{token}.log 2>&1; echo $? >{token}.rc'
            cmd = (f'screen -DmS gd-{token} bash -c {shlex.quote(job)}; '
                   f'cat {token}.log; test -s {token}.rc || exit 1; exit "$(cat {token}.rc)"')
        cmd = prefix + cmd
    r = subprocess.run([SSH, host, cmd], input=stdin, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def mgmt(cl, source, *args):
    return ssh(cl['mgmt_host'], ' '.join([f"{source}/efs-mgmt", *map(str, args)]), timeout=60)[:2]


def leaders(cl, source):
    """{group: (node index, addr, term)} from every node's own raft-status."""
    out = {}
    for i, n in enumerate(cl['nodes']):
        rc, text = mgmt(cl, source, 'raft-status', n['addr'])
        for m in re.finditer(r'group (\d+) hosted=1 role=(\w+) leader=-?\d+ term=(\d+)([^\n]*)', text):
            if 'retired=1' in m.group(4) or m.group(2) != 'LEADER':
                continue
            g, t = int(m.group(1)), int(m.group(3))
            if t >= out.get(g, (0, '', -1))[2]:
                out[g] = (i, n['addr'], t)
    return out


def member_pid(node):
    rc, out, _ = ssh(node['host'], 'for p in $(pgrep -u $(id -u) -x efsd); do tr "\\0" " " </proc/$p/cmdline | '
                     f'grep -q -- "{node["store"]}" && echo $p; done')
    pids = out.split()
    if len(pids) != 1:
        raise SystemExit(f'member pid of {node["addr"]}: {pids!r}')
    return int(pids[0])


def collect(cl, out):
    """Copy each host's daemon and client logs of the driver-owned cluster into OUT/logs/<host>/ (they die with the teardown)."""
    import base64, io, tarfile
    pc = cl.get('private_cluster') or {}
    root = pc.get('root', '/tmp/efs-taskGD/cluster')
    for h in sorted({n['host'] for n in cl['nodes']} | {m['host'] for m in cl['mounts']}):
        dirs = f'{root} {pc.get("mount_root", "")}'
        rc, text, _ = ssh(h, f'for d in {dirs}; do [ -d $d ] && (cd $d && ls *.log 2>/dev/null | sed "s|^|$d/|"); done | '
                             'tar -czf - --transform "s|.*/||" -T - 2>/dev/null | base64 -w0')
        try:
            d = Path(out) / 'logs' / h; d.mkdir(parents=True, exist_ok=True)
            tarfile.open(fileobj=io.BytesIO(base64.b64decode(text)), mode='r:gz').extractall(d)
        except Exception as e:
            (Path(out) / 'logs' / f'{h}.error').write_text(str(e))


def finish(gate_dir, verdict, reason, doc):
    d = Path(gate_dir)
    (d / 'result.json').write_text(json.dumps(dict(doc, verdict=verdict, reason=reason), indent=1))
    (d / 'plugin-result.json').write_text(json.dumps(dict(verdict=verdict, reason=reason, fixture=dict(
        (k, v) for k, v in doc.items() if k in ('summary',))), indent=1))
    print(f'{verdict}: {reason}')
    sys.exit({'PASS': 0, 'NOTRUN': 77}.get(verdict, 1))
