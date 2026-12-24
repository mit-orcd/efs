"""K20 ORCD supervision for the existing distinct_hosts cell."""
import shlex
from rc import RC


class Supervised(RC):
    def sh(self, host, cmd, timeout=120, check=True):
        # Use a fresh command log and socket directory on each host.
        prefix = (f'mkdir -p {self.logs}/tmp && cd {self.logs} || exit 1\n'
                  'export TMPDIR="$PWD/tmp" SCREENDIR="$PWD/screens" PYTHONDONTWRITEBYTECODE=1\n'
                  'mkdir -pm700 "$SCREENDIR" || exit 1\n')
        if host == self.client and ('/scripts/client.sh ' in cmd or '/scripts/b_checks.py ' in cmd):
            self.sequence = getattr(self, 'sequence', 0) + 1
            tag = f'{self.a.run}-client-{self.sequence}'
            job = f'bash -c {shlex.quote(cmd)} >{tag}.log 2>&1; echo $? >{tag}.rc'
            cmd = (f'screen -DmS {tag} bash -c {shlex.quote(job)}; '
                   f'cat {tag}.log; test -s {tag}.rc || exit 1; exit "$(cat {tag}.rc)"')
        return super().sh(host, prefix + cmd, timeout, check)

    def start(self, i, join=None, extra='', quota=None):
        assert not extra
        endpoint = f'--join {join} --listen {self.eps[i]}' if join else self.eps[i]
        worker = (f'{self.efsd} {endpoint} {self.store} --quota {quota or self.quota} '
                  '--discovery-port 0 >efsd.log 2>&1 & pid=$!; echo "$pid" >efsd.pid; '
                  'wait "$pid"; echo $? >efsd.rc')
        self.sh(self.hosts[i], f'set -e; mkdir -p {self.logs}; mkdir {self.store}; '
                f'cd {self.logs}; test ! -e efsd.pid; '
                f'screen -dmS {self.a.run}-m{i} bash -c {shlex.quote(worker)}')
        self.started.add(i)
        self.until(f'member {i+1} listens', lambda: self.sh(
            self.hosts[i], f'cd {self.logs} && test -s efsd.pid && '
            f'ss -ltnpH | grep -F "{self.eps[i]} " | grep -F "pid=$(cat efsd.pid),"',
            check=False)[0] == 0, 60)
        self.alive.add(i)

    def mount(self, *args, **kwargs):
        # Failure can leave a mount even before the helper returns.
        self.mount_in_progress = True
        path = super().mount(*args, **kwargs)
        self.mount_in_progress = False
        return path

    def stop(self, i):
        if (self.mounted or getattr(self, 'mount_in_progress', False)
                or any(not rec['checked'] for rec in self.mount_recs)):
            self.why.append(f'member {i} retained until all mounts stop normally')
            return 'retained'
        self.alive.discard(i)
        rc, output = self.sh(self.hosts[i],
            f'cd {self.logs} || exit 1; pid=$(cat efsd.pid) || exit 1; '
            'if ! test -s efsd.rc; then '
            f'test "$(readlink -f /proc/$pid/exe)" = "$(readlink -f {self.efsd})" && '
            f'tr "\\0" "\\n" </proc/$pid/cmdline | grep -Fxq {self.store} && '
            'kill -TERM "$pid" || exit 1; fi; '
            'for n in $(seq 600); do if test -s efsd.rc; then cat efsd.rc; exit 0; fi; '
            'sleep 0.2; done; exit 1', 180, check=False)
        if rc or output.strip() != '0':
            self.why.append(f'member {i} orderly exit unconfirmed: {rc} {output}')
        return output.strip()
