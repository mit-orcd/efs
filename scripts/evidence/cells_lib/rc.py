"""Remote cluster for the lane-2 cells: efsd members on distinct ORCD hosts, one mount host, driver on the Mac.

Every host is reached as `SSH HOST 'bash -s'` (scripts/evidence/task-gd/orcd_ssh.sh). Source of the shape:
scripts/evidence/k33/h10_distinct_hosts.py. A cell builds an RC, calls start()/mount(), asserts through
status()/py(), and always calls close() (stops what it started, unmounts, removes its own run dirs by exact path).
"""
import json, re, shlex, subprocess, sys, time
from pathlib import Path

PAYLOAD = '''
import hashlib, json, os
def payload(name, size):
    return hashlib.shake_256(name.encode()).digest(size) if size else b''
'''


class RC:
    def __init__(self, args):
        self.a = a = args
        self.client_hosts = [h for h in (a.client, getattr(a, 'client_b', None)) if h]
        self.nodes = [n.split('=') for n in a.member]           # [(host, ip)]
        self.hosts = [h for h, _ in self.nodes]
        roles = self.hosts + self.client_hosts
        if len(set(roles)) != len(roles):
            raise SystemExit(f'two roles on one host (members {self.hosts}, clients {self.client_hosts}); refusing to run')
        self.eps = [f'{ip}:{a.port}' for _, ip in self.nodes]
        self.client = a.client
        self.store = f'{a.store_root}/{a.run}'
        self.logs = f'/tmp/efs/logs/{Path(a.bin).name}/{a.run}'
        self.mnt = f'/tmp/efs/mounts/{a.run}'
        self.efsd = a.efsd or f'{a.bin}/efsd'
        self.env = ''.join(f'export {e}\n' for e in (a.env or []))
        self.alive = set()
        self.quota = '20G'
        self.started, self.why, self.result = set(), [], dict(run=a.run, transport=a.transport)
        self.mounted = False
        a.out.mkdir(parents=True, exist_ok=False)
        self.mount_recs = []   # one per mount: its own log, checked when that mount unmounts (Codex 591)
        self.machines = self.identity()

    def sh(self, host, cmd, timeout=120, check=True):
        s = f'export EFS_TRANSPORT={self.a.transport}\n'
        if self.a.rdma_dev:
            s += f'export EFS_RDMA_DEV={shlex.quote(self.a.rdma_dev)}\n'
        r = subprocess.run([self.a.ssh, host, 'bash -s'], input=s + self.env + cmd + '\n', capture_output=True,
                           text=True, timeout=timeout)
        if check and r.returncode:
            raise RuntimeError(f'{host} rc={r.returncode}: {cmd[:200]}\n{r.stdout[-1500:]}\n{r.stderr[-800:]}')
        return r.stdout if check else (r.returncode, r.stdout)

    def py(self, host, code, timeout=600):
        """Python 3 snippet on host (payload() predefined); its last stdout line parsed as JSON."""
        out = self.sh(host, f"python3 - <<'EFS_PY'\n{PAYLOAD}\n{code}\nEFS_PY", timeout)
        return json.loads(out.strip().splitlines()[-1])

    WORKER = PAYLOAD + '''
import sys, time, traceback
d = sys.argv[1]; ns = dict(globals()); n = 0
while True:
    f = f"{d}/cmd.{n}"
    if not os.path.exists(f + ".ok"):
        time.sleep(0.05); continue
    try:
        ns["result"] = None; exec(open(f).read(), ns); out = dict(ok=True, result=ns["result"])
    except BaseException:
        out = dict(ok=False, error=traceback.format_exc())
    open(f"{d}/res.{n}.tmp", "w").write(json.dumps(out)); os.rename(f"{d}/res.{n}.tmp", f"{d}/res.{n}"); n += 1
'''

    def worker(self):
        """A persistent Python process on the client host (open descriptors survive between calls): w(code) runs code in
        its namespace and returns the `result` it set; an exception comes back as AssertionError with the traceback."""
        self.wd = f'{self.logs}/worker'
        self.sh(self.client, f"mkdir -p {self.wd} && rm -f {self.wd}/* && cat >{self.wd}/w.py <<'EFS_W'\n{self.WORKER}\nEFS_W\n"
                f"cd / && {{ setsid nohup python3 {self.wd}/w.py {self.wd} >{self.wd}/w.out 2>&1 </dev/null & echo $! >{self.wd}/w.pid; }}")
        self.wn = 0

    def w(self, code, timeout=300):
        n, d = self.wn, self.wd
        self.wn += 1
        self.sh(self.client, f"cat >{d}/cmd.{n} <<'EFS_W'\n{code}\nEFS_W\ntouch {d}/cmd.{n}.ok")
        out = json.loads(self.until(f'worker cmd {n}', lambda: self.sh(self.client, f'cat {d}/res.{n} 2>/dev/null; true').strip(), timeout))
        if not out['ok']:
            raise AssertionError(out['error'])
        return out['result']

    def until(self, what, fn, timeout=120):
        end = time.monotonic() + timeout
        while True:
            got = fn()
            if got:
                return got
            assert time.monotonic() < end, f'timeout: {what}'
            time.sleep(1)

    # members
    def start(self, i, join=None, extra='', quota=None):
        a = self.a
        argv = f'--join {join} --listen {self.eps[i]}' if join else self.eps[i]
        self.sh(self.hosts[i], f'mkdir -p {self.logs} {self.store} && cd {self.logs} && {extra} {{ setsid nohup '
                f'{self.efsd} {argv} {self.store} --quota {quota or self.quota} --discovery-port 0 >>{self.logs}/efsd.log 2>&1 '
                f'</dev/null & echo $! >{self.logs}/efsd.pid; }}')
        self.until(f'member {i + 1} listens',
                   lambda: self.sh(self.hosts[i], f'ss -ltnH | grep -c "{self.eps[i]} "', check=False)[1].strip() != '0', 60)
        self.started.add(i)
        self.alive.add(i)

    def stop(self, i):
        """Orderly SIGTERM; the returned text says `exited` or the failure."""
        self.alive.discard(i)
        out = self.sh(self.hosts[i], f'pid=$(cat {self.logs}/efsd.pid) || exit 0\n'
                      f'[ "$(readlink -f /proc/$pid/exe)" = "$(readlink -f {self.efsd})" ] || exit 0\n'
                      f'kill $pid; for n in $(seq 600); do [ -d /proc/$pid ] || {{ echo exited; exit 0; }}; '
                      f'sleep 0.2; done; echo ignored-SIGTERM; kill -9 $pid; exit 1', 180, check=False)
        return out[1].strip()

    def restart(self, i, extra=''):
        self.start(i, None, extra)

    def log(self, i):
        return self.sh(self.hosts[i], f'cat {self.logs}/efsd.log')

    def alllogs(self, ids=None):
        return ''.join(self.log(i) for i in (ids if ids is not None else range(len(self.hosts))))

    def pick(self, via):
        """via=None: member 2 when running, else the lowest running one."""
        return via if via is not None else (1 if 1 in self.alive else min(self.alive))

    def mgmt(self, *args, via=None):
        via = self.pick(via)
        return self.sh(self.hosts[via], ' '.join([f'{self.a.bin}/efs-mgmt', *args]) + ' 2>&1', 60, check=False)

    def status(self, via=None):
        via = self.pick(via)
        return self.mgmt('status', self.eps[via], via=via)[1]

    def wait_status(self, *needles, timeout=90, via=None):
        end = time.monotonic() + timeout
        while not all(n in (st := self.status(via)) for n in needles):
            assert time.monotonic() < end, f'status never showed {needles}:\n{st}'
            time.sleep(1)
        return st

    def segcount(self, via=None):
        m = re.search(r'^Degraded segments: (\d+) .*?unrecoverable=(\d+)', self.status(via), re.M)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def wait_segs(self, pred, what, timeout=120, via=None):
        end, got = time.monotonic() + timeout, None
        while time.monotonic() < end:
            got = self.segcount(via)
            if got is not None and pred(*got):
                return got
            time.sleep(1)
        raise AssertionError(f'{what}: degraded segments {got}\n{self.status(via)}')

    def form(self, n=3):
        for i in range(n):
            self.start(i, self.eps[0] if i else None)
        self.wait_status(f'Cluster state: OK ({n} up, 0 down)', timeout=120)

    # mount
    def identity(self):
        """Each role is a different machine: hostname and machine-id compared across every member and client (Codex 591)."""
        ids = {}
        for h in dict.fromkeys(self.hosts + self.client_hosts):
            out = self.sh(h, 'echo "$(hostname)|$(cat /etc/machine-id 2>/dev/null || cat /var/lib/dbus/machine-id 2>/dev/null)"').strip()
            name, mid = out.split('|', 1)
            assert name and mid.strip(), f'{h}: no hostname/machine-id ({out!r})'
            ids[h] = (name, mid.strip())
        seen = {}
        for h, v in ids.items():
            assert v not in seen, f'{h} and {seen.get(v)} are the same machine {v}; refusing to run'
            seen[v] = h
        return ids

    def mount(self, seed, tag='m', src=None, env=''):
        self.mnt_dir = f'{self.mnt}/{tag}'
        self.sh(self.client, f'mkdir -p {self.mnt_dir} {self.logs} && cd {self.logs} && EFS_FUSE_LOG={self.logs}/fuse-{tag}.log {env} '
                f'{src or self.a.src}/scripts/client.sh {self.eps[seed]} {self.mnt_dir} >>{self.logs}/mount.log 2>&1', 120)
        self.mounted = True
        self.mount_recs.append(dict(mnt=self.mnt_dir, host=self.client, log=f'{self.logs}/fuse-{tag}.log', checked=False))
        return self.mnt_dir

    def unmount(self):
        rc = self.sh(self.client, f'cd /; {self.a.src}/scripts/client.sh stop {self.mnt_dir} >>{self.logs}/mount.log 2>&1; '
                     f'rc=$?; mountpoint -q {self.mnt_dir} && rc=1; exit $rc', 180, check=False)[0]
        self.mounted = rc != 0
        if rc == 0:   # this mount's own log, right after its own unmount flushed its counters
            rec = next((r for r in self.mount_recs if r['mnt'] == self.mnt_dir and not r['checked']), None)
            if rec:
                self.check_mount(rec)
        return rc

    def transport_shown(self):
        """Members' side: every efsd started in the requested transport (the client side is checked in close(), after the unmount)."""
        if self.a.transport != 'rdma':
            return
        want = f'transport rdma: rdma on {self.a.rdma_dev}'
        for host in self.hosts:
            if self.sh(host, f'grep -c {shlex.quote(want)} {self.logs}/efsd.log', check=False)[1].strip() in ('', '0'):
                self.why.append(f'{host}: efsd.log does not show `{want}`')

    def check_mount(self, rec):
        """One mount's own log (not a host's pooled logs): rdma = its efs-fuse startup line and an RDMA counters line with
        data_tx > 0, post_setup_tcp=0/0, violations=0; tcp = neither an RDMA startup nor RDMA counters. Marked checked."""
        rec['checked'] = True
        rdma = self.a.transport == 'rdma'
        text = self.sh(rec['host'], f'cat {rec["log"]} 2>/dev/null; true')
        start = f'transport rdma: rdma on {self.a.rdma_dev}'
        counters = [l for l in text.splitlines() if 'RDMA counters' in l]
        tag = rec['mnt']
        if not rdma:
            if 'transport rdma' in text or counters:
                self.why.append(f'{tag}: tcp run but this mount log shows RDMA')
            ok = None
        else:
            used = [l for l in counters if re.search(r'data_tx=[1-9]\d*/', l) and 'post_setup_tcp=0/0' in l and 'violations=0' in l]
            if start not in text:
                self.why.append(f'{tag}: its mount log does not show `{start}`')
            elif not used:
                self.why.append(f'{tag}: its mount log has no RDMA counters line with data_tx>0, post_setup_tcp=0/0, violations=0 ({len(counters)} lines)')
            ok = bool(start in text and used)
        self.result.setdefault('mount_transport', {})[tag] = dict(host=rec['host'], transport=self.a.transport, startup=start in text, counters=len(counters), ok=ok)

    def client_transport(self):
        """Every mount made by this cell was checked at its own unmount; any left mounted or never checked is a failure."""
        for rec in self.mount_recs:
            if not rec['checked']:
                self.why.append(f'{rec["mnt"]}: never unmounted and checked; transport not proven')
        if self.a.transport == 'rdma' and not self.mount_recs:
            self.why.append('rdma run made no mount: no client-side transport evidence')

    def close(self):
        try:
            if getattr(self, 'wd', None):   # the worker holds no descriptor after it is gone
                self.sh(self.client, f'kill $(cat {self.wd}/w.pid) 2>/dev/null; true', check=False)
            if self.mounted and self.unmount():
                self.why.append('unmount at close failed')
            self.client_transport()
            self.result['stops'] = {self.hosts[i]: self.stop(i) for i in sorted(self.started)}
            for h, text in self.result['stops'].items():
                if 'ignored' in text:   # SIGTERM ignored: the daemon was SIGKILLed, which the run must report
                    self.why.append(f'{h}: efsd ignored SIGTERM and was killed ({text})')
            # Run directories stay in place (tech lead's rule): only the tech lead removes them, after the finding is on a page.
            self.result['left_in_place'] = {'store': [dict(host=h, path=self.store) for h in self.hosts],
                                            'mount': [dict(host=self.client, path=self.mnt)], 'logs': [dict(host=h, path=self.logs) for h in set(self.hosts + [self.client])]}
        except BaseException as exc:
            self.why.append(f'cleanup: {exc}')
        self.result['verdict'], self.result['why'] = 'FAIL' if self.why else 'PASS', self.why
        (self.a.out / 'result.json').write_text(json.dumps(self.result, indent=1) + '\n')
        print(json.dumps(self.result, indent=1))
        return 1 if self.why else 0


def argparser(doc):
    import argparse
    p = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    for n in ('--ssh', '--src', '--bin', '--run', '--client'):
        p.add_argument(n, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--member', action='append', required=True, help='HOST=IP, in node order')
    p.add_argument('--store-root', default='/data1/01')
    p.add_argument('--port', type=int, default=21501)
    p.add_argument('--transport', choices=('tcp', 'rdma'), default='tcp')
    p.add_argument('--rdma-dev')
    p.add_argument('--efsd', help='efsd binary on the members (default BIN/efsd; the cells that need fault hooks pass tests/faults/efsd)')
    p.add_argument('--env', action='append', help='NAME=VALUE exported on every host command')
    return p
