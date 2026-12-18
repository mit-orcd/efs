#!/usr/bin/env python3
"""K12 (W58) on separate hosts, TCP or RDMA: an O_EXCL create whose reply is lost succeeds once, never EEXIST.

POSIX terms. Call: open("w58-live-retry", O_CREAT|O_EXCL|O_WRONLY) on a mount (EFS_FAULTS client, host C) whose CREATE reply is
lost once (stage 0), answered BUSY (stage 1), then let through (stage 2); the client resends the same operation identity.
Linux/xfs and the row's Invariant: the call returns a descriptor (never -1 EEXIST for the caller's own, unanswered earlier attempt);
the directory holds exactly one `w58-live-retry`; a second O_EXCL create of the name returns -1 EEXIST (control); a cold mount
through another member reads the written bytes of the same inode.
Three members on three hosts, the mount on a fourth. Arms (the row's Owed combinations):
  separate  no extra fault, lost reply only (the Dec 12 single-host test's case, now across hosts);
  stopped   one voter (not the mount's seed) SIGSTOPped on its host before the create, continued after;
  killed    one member SIGKILLed on its host before the create (no orderly stop; the quorum of two serves), restarted after, cold mount
            through the restarted member (NOT physical packet loss);
  physical  real packet loss on the wire (docs/testing/k12-merge-20261202.md:151-153), no hook: sudo tc/netem on the mount's seed member
            (egress, TCP source port = the efsd port, destination = the client IP only; never the default route, so ssh and the tracker
            are untouched) drops --loss-pct % of the replies to the client while a plain create() runs, then the rule is removed.
            ONLY on xefs1 and xefs3 (D149, wave 985, narrowed for K012 on Dec 18: xefs2 is never touched), through onhost.sh holds; the arm refuses any other host before any sudo
            and is NOTRUN elsewhere (never in the default --arms). `tc qdisc show` of the interface is recorded before, printed after and
            must match; a mismatch, or a missing tc/netem, stops the arm and is reported at once. Same assertions: a descriptor, one
            file, second O_EXCL EEXIST, cold mount same inode/bytes. No packages installed.
  starved   one member's accept() answers EMFILE (LD_PRELOAD shim as tests/test_k106_accept_starved.py) after a refused dial raised
            its accept-starved flag; the create still succeeds once.
Needs --faults-src: a tree of the same commit built with EFS_FAULTS=1 (efs-fuse) on the client host.
Usage: distinct_hosts.py --ssh PROG --src DIR --bin DIR --faults-src DIR --run NAME --out NEW_DIR --member HOST=IP (x3) --client HOST
   [--reps 2] [--arms separate,stopped,killed,starved] [--transport tcp|rdma --rdma-dev HCA]
"""
import errno, json, re, sys, time
from pathlib import Path
here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[1] / 'cells_lib'))
from rc import RC, argparser  # noqa: E402

p = argparser(__doc__)
p.add_argument('--faults-src', required=True)
p.add_argument('--reps', type=int, default=2)
p.add_argument('--arms', default='separate,stopped,killed,starved')   # add 'physical' only on the VMs
p.add_argument('--loss-pct', type=int, default=100)
p.add_argument('--loss-seconds', type=int, default=8)
a = p.parse_args()
assert len(a.member) == 3 and 21000 <= a.port <= 21999
ARMS = ('separate', 'stopped', 'killed', 'starved', 'physical')
arms = a.arms.split(',')
assert a.reps >= 1, f'--reps {a.reps}: at least one repetition per arm and transport (Codex 591)'
assert arms and all(x in ARMS for x in arms), f'unknown arm in {arms}; known {ARMS}'
assert len(set(arms)) == len(arms), f'duplicate arm in {arms}'
c = RC(a)
NAME = 'w58-live-retry'
SHIM = (here.parents[3] / 'tests' / 'test_k106_accept_starved.py').read_text().split("SHIM = r'''", 1)[1].split("'''", 1)[0]
step_log = {}
marker = f'{c.logs}/create-retry.marker'


def pid_signal(i, sig):
    c.sh(c.hosts[i], f'kill -{sig} $(cat {c.logs}/efsd.pid)')


def one(arm, rep, seed, cold_via):
    """One lost-reply create through a faults mount seeded at member `seed`; the arm's fault is already in place."""
    tag = f'{arm}{rep}'
    c.mount(seed, tag, src=a.faults_src, env=f'EFS_FAULT_CREATE_RETRY_FILE={marker}')
    d = f'{c.mnt_dir}/r{tag}'
    why = []
    got = c.py(c.client, f'os.mkdir("{d}")\nout = dict(err=0)\ntry:\n    fd = os.open("{d}/{NAME}", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)\n'
               f'    assert os.write(fd, b"k12-{tag}") == {len("k12-" + tag)}; os.close(fd)\nexcept OSError as e:\n    out["err"] = e.errno\n'
               f'out["list"] = sorted(os.listdir("{d}"))\ntry:\n    os.close(os.open("{d}/{NAME}", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)); out["second"] = 0\n'
               f'except OSError as e:\n    out["second"] = e.errno\nout["ino"] = os.stat("{d}/{NAME}").st_ino\nprint(json.dumps(out))')
    if got['err']:
        why.append(f'create returned -1 errno {got["err"]} ({errno.errorcode.get(got["err"])}), want a descriptor')
    log = c.sh(c.client, f'cat {c.logs}/fuse-{tag}.log')
    stages = re.findall(r'test-create-retry: stage=(\d) .* identical=1', log)
    if stages != ['0', '1', '2']:
        why.append(f'stages={stages} (want 0,1,2: the hook did not fire as designed)')
    if got['list'] != [NAME]:
        why.append(f'listing={got["list"]}')
    if got['second'] != errno.EEXIST:
        why.append(f'second O_EXCL create returned errno {got["second"]}, want EEXIST')
    if c.unmount():
        why.append('unmount of the faults mount failed')
    return got, why, tag


def cold(got, tag, via):
    c.mount(via, f'c{tag}')
    cd = f'{c.mnt}/c{tag}'
    r = c.py(c.client, f'try:\n    b = open("{cd}/r{tag}/{NAME}", "rb").read()\nexcept OSError:\n    b = None\n'
             f'print(json.dumps(dict(ok=b == b"k12-{tag}", ino=os.stat("{cd}/r{tag}/{NAME}").st_ino)))')
    why = []
    if not r['ok']:
        why.append('cold read differs')
    if r['ino'] != got['ino']:
        why.append(f'cold inode {r["ino"]} != warm {got["ino"]}')
    if c.unmount():
        why.append('unmount of the cold mount failed')
    return why


VMS = {'xefs1', 'xefs3'}  # D149 as narrowed for K012 (Dec 18, tech lead): seeds xefs1 and xefs3 only; xefs2 is never touched (K329, Astra)


class Netem:
    """Loss on one member's replies to the client on the VMs only; removed on every exit path; qdisc state compared before/after."""
    def __init__(self, host, client_ip, port, pct):
        assert host in VMS, f'{host}: netem is allowed on xefs1 and xefs3 only (D149, narrowed for K012 Dec 18); physical-loss arm NOTRUN here'
        self.h, self.cip, self.port, self.pct, self.on, self.dev = host, client_ip, port, pct, False, None
        assert c.sh(host, 'command -v tc >/dev/null && sudo -n -l tc >/dev/null && echo ok').strip() == 'ok', f'{host}: tc or passwordless sudo missing: stop, install nothing'
        self.dev = c.sh(host, f"ip -o route get {client_ip} | sed -n 's/.* dev \\([^ ]*\\).*/\\1/p'").strip()
        assert self.dev, f'{host}: no interface toward {client_ip}'
        self.before = self.show()
        assert re.search(r'^qdisc (noqueue|fq_codel|pfifo_fast|mq|fq) ', self.before), f'{host}: {self.dev} has a non-default root qdisc, not touching it:\n{self.before}'

    def show(self):
        return c.sh(self.h, f'sudo -n tc qdisc show dev {self.dev}').strip()

    def add(self):
        d = self.dev
        self.on = True
        c.sh(self.h, f'sudo -n tc qdisc replace dev {d} root handle 1: prio bands 3 priomap 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0\n'
             f'sudo -n tc qdisc add dev {d} parent 1:3 handle 30: netem loss {self.pct}%\n'
             f'sudo -n tc filter add dev {d} parent 1: protocol ip prio 1 u32 match ip protocol 6 0xff match ip sport {self.port} 0xffff '
             f'match ip dst {self.cip}/32 flowid 1:3')
        c.result.setdefault('netem', []).append(dict(host=self.h, dev=d, sport=self.port, dst=self.cip, loss_pct=self.pct, applied='egress of the seed member, replies to the client'))

    def remove(self):
        if self.on:
            c.sh(self.h, f'sudo -n tc qdisc del dev {self.dev} root', check=False)
            self.on = False
        after = self.show()
        c.result.setdefault('netem_restore', []).append(dict(host=self.h, dev=self.dev, before=self.before, after=after))
        assert after == self.before, f'RESTORE FAILED on {self.h} {self.dev}: before {self.before!r} after {after!r}: report to the tech lead at once'


def physical(rep, seed):
    """Plain (no hook) create() while the seed member's replies to the client are lost on the wire."""
    tag = f'physical{rep}'
    ip, port = c.eps[seed].split(':')
    cip = c.sh(c.client, "ip -o route get " + ip + " | sed -n 's/.* src \\([^ ]*\\).*/\\1/p'").strip()
    nm = Netem(c.hosts[seed], cip, int(port), a.loss_pct)
    c.mount(seed, tag)
    d = f'{c.mnt_dir}/r{tag}'
    c.py(c.client, f'os.mkdir("{d}")\nprint("[]")')
    res = f'{c.logs}/{tag}.res'
    try:
        nm.add()
        c.sh(c.client, f"rm -f {res}; nohup python3 - >/dev/null 2>&1 <<'EFS_PY' &\n{{PAYLOAD}}\nout = dict(err=0)\ntry:\n    fd = os.open(\"{d}/{NAME}\", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)\n"
             f"    os.write(fd, b\"k12-{tag}\"); os.close(fd)\nexcept OSError as e:\n    out[\"err\"] = e.errno\nopen(\"{res}.tmp\", \"w\").write(json.dumps(out)); os.rename(\"{res}.tmp\", \"{res}\")\nEFS_PY".replace('{PAYLOAD}', 'import json, os'))
        time.sleep(a.loss_seconds)     # the fault window only; the verdict below is not a duration
    finally:
        nm.remove()
    out = json.loads(c.until('create finished', lambda: c.sh(c.client, f'cat {res} 2>/dev/null; true').strip(), 300))
    why = []
    if out['err']:
        why.append(f'create returned -1 errno {out["err"]} ({errno.errorcode.get(out["err"])}) after {a.loss_pct}% loss of replies, want a descriptor')
    got = c.py(c.client, f'out = dict(list=sorted(os.listdir("{d}")))\ntry:\n    os.close(os.open("{d}/{NAME}", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)); out["second"] = 0\n'
               f'except OSError as e:\n    out["second"] = e.errno\nout["ino"] = os.stat("{d}/{NAME}").st_ino\nprint(json.dumps(out))')
    if got['list'] != [NAME]:
        why.append(f'listing={got["list"]}')
    if got['second'] != errno.EEXIST:
        why.append(f'second O_EXCL create returned errno {got["second"]}, want EEXIST')
    if c.unmount():
        why.append('unmount of the mount failed')
    return got, why, tag


try:
    c.form(3)
    c.sh(c.client, f'mkdir -p {c.logs} && touch {marker}')
    bad = []
    ran = {}
    for arm in arms:
        for rep in range(a.reps):
            ran[arm] = ran.get(arm, 0) + 1
            seed, victim = (0, 2) if rep % 2 == 0 else (1, 2)    # the mount's seed is never the victim
            other = 1 - seed
            if arm == 'stopped':
                pid_signal(victim, 'STOP')
            elif arm == 'killed':
                c.alive.discard(victim); pid_signal(victim, 'KILL')
            elif arm == 'starved':
                victim = 1 if seed == 0 else 0
                c.sh(c.hosts[victim], f'mkdir -p {c.logs} && cat >{c.logs}/noaccept.c <<\'EFS_C\'\n{SHIM}\nEFS_C\ncc -shared -fPIC -O1 -o {c.logs}/noaccept.so {c.logs}/noaccept.c -ldl')
                c.stop(victim)
                c.restart(victim, extra=f'export LD_PRELOAD={c.logs}/noaccept.so K106_NOACCEPT={c.logs}/noaccept.flag; ')
                c.sh(c.hosts[victim], f'touch {c.logs}/noaccept.flag')
                ip, port = c.eps[victim].split(':')
                c.until('victim raises its accept-starved flag', lambda: (c.py(c.client, f'import socket\nsocks = []\nfor _ in range(3):\n    s = socket.socket(); s.settimeout(2); s.connect(("{ip}", {port})); socks.append(s)\nprint("[]")') is not None)
                        and 'accept-starved: set' in c.log(victim), 30)
            try:
                got, why, tag = physical(rep, seed) if arm == 'physical' else one(arm, rep, seed, other)
            finally:
                if arm == 'stopped':
                    pid_signal(victim, 'CONT')
                elif arm == 'starved':
                    c.sh(c.hosts[victim], f'rm -f {c.logs}/noaccept.flag')
            via = victim if arm == 'killed' else other
            if arm == 'killed':
                c.restart(victim)
            if arm in ('killed', 'stopped', 'starved'):
                c.wait_status('Cluster state: OK (3 up, 0 down)', timeout=180)
            why += cold(got, tag, via)
            name = 'physical loss' if arm == 'physical' else arm   # the row's own name for the netem arm
            step_log[f'{name} {rep}'] = 'ok' if not why else why
            bad += [f'{name} {rep}: {w}' for w in why]
    assert not bad, bad
    assert all(ran.get(x) == a.reps for x in arms), f'arms not all run {a.reps}x: {ran}'
    c.result['ran'] = ran
    c.transport_shown()
except BaseException as exc:
    c.why.append(f'{type(exc).__name__}: {exc}')
c.result['steps'] = step_log
sys.exit(c.close())
