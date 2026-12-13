#!/usr/bin/env python3
"""K21 W119 shape on distinct hosts, run as a qualify plugin (scripts/evidence/k21/seven_clients.py on one host).

Every mount of the cluster description runs `tests/posix/posix_suite.py MOUNT --suite all --jobs JOBS --timeout-s 30` at
the same time; while its suite runs, `.efs/stats --json` is read on that mount every second (exit 0, or 75 "not indexed
yet"). Then all mounts are stopped at once with `scripts/client.sh stop` (each exit 0 within 600 s, unmounted, its client
log with `session revoked at unmount ... rc=0` and no `stop-refused`), then the members by SIGTERM (no SIGKILL). The
metadata leaders are recorded before and after (a directory-test timeout with one member leading both groups: K300).
PASS only if all of that holds. After a pass the members and mounts are started again, for the driver's final identity
read; its teardown stops and removes them."""
import argparse, json, re, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gd_lib
from gd_lib import ssh, leaders, finish, collect

SUITE = r'''
import subprocess, sys, time, json
suite, mnt, jobs, out = sys.argv[1:5]
p = subprocess.Popen([sys.executable, suite, mnt, '--suite', 'all', '--jobs', jobs, '--timeout-s', '30', '--tag', 'k21',
                      '--results', out + '.tsv'], stdout=open(out + '.out', 'w'), stderr=subprocess.STDOUT)
rcs = []
while p.poll() is None:
    try: rcs.append(subprocess.run([sys.executable, mnt + '/.efs/stats', '--json'], capture_output=True, timeout=60).returncode)
    except subprocess.TimeoutExpired: rcs.append('timeout')
    time.sleep(1)
text = open(out + '.out').read()
print(json.dumps(dict(rc=p.returncode, queries=len(rcs), answers=sorted(set(map(str, rcs))),
                      bad=[r for r in rcs if r not in (0, 75)][:5], tail=text[-600:])))
'''


def together(mounts, fn):
    out = [None] * len(mounts)

    def run(k, m):
        try: out[k] = fn(k, m)
        except Exception as e: out[k] = (1, f'{type(e).__name__}: {e}')
    ts = [threading.Thread(target=run, args=km) for km in enumerate(mounts)]
    [t.start() for t in ts]; [t.join() for t in ts]
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--cluster', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--source', required=True); ap.add_argument('--jobs', type=int, default=8); a = ap.parse_args()
    cl = json.load(open(a.cluster)); out = Path(a.out); out.mkdir(parents=True, exist_ok=True); gd_lib.use(cl)
    control, g = gd_lib.control(cl)
    mounts, bad = cl['mounts'], []
    src = lambda m: cl.get('sources', {}).get(m['host'], cl['source'])
    before = leaders(cl, a.source)

    def suite(k, m):
        rc, text, err = ssh(m['host'], f'python3 - {src(m)}/tests/posix/posix_suite.py {m["path"]} {a.jobs} '
                            f'{Path(m["path"]).parent}/k21-{Path(m["path"]).name}', stdin=SUITE, timeout=3600)
        return rc, text if not rc else err
    t0 = time.time()
    suites = []
    for m, (rc, text) in zip(mounts, together(mounts, suite)):
        name = f'{m["host"]}:{Path(m["path"]).name}'
        try: r = json.loads(text.strip().splitlines()[-1])
        except Exception: bad.append(f'{name}: suite not run, rc={rc}: {text.strip()[-200:]}'); continue
        suites.append(dict(mount=name, **r))
        if r['rc']: bad.append(f'{name}: suite rc={r["rc"]}: {r["tail"][-300:]}')
        if r['bad'] or not r['queries']: bad.append(f'{name}: {r["queries"]} queries, bad answers {r["bad"]}')
    suite_s = round(time.time() - t0, 1)
    after = leaders(cl, a.source)

    def stop(k, m):
        t1 = time.time()
        rc, text, err = ssh(m['host'], f'cd {src(m)} && {control.client_env()} scripts/client.sh stop {m["path"]} && '
                            f'! mountpoint -q {m["path"]}', timeout=600)
        return rc, f'{time.time() - t1:.1f} s ' + (text + err)[-300:]
    stops = together(mounts, stop)
    for m, (rc, text) in zip(mounts, stops):
        name = f'{m["host"]}:{Path(m["path"]).name}'
        if rc: bad.append(f'{name}: stop rc={rc}: {text}'); continue
        log = gd_lib.client_log(m)
        if not re.search(r'session revoked at unmount.* rc=0', log) or 'stop-refused' in log:
            bad.append(f'{name}: no clean revoke, or stop-refused in the client log')
    # never stop members under a mount whose stop failed
    if not any(rc for rc, _ in stops):
        rc, text = control.stop_cluster(g)
        if rc: bad.append(f'member stop rc={rc}: {text[-300:]}')
    collect(cl, out)
    if not bad:  # the driver reads identities after its gates: hand it back a running cluster and mounts
        rc, text = control.start_cluster(g)
        for m in mounts:
            if not rc: rc, text = control.client_start(g, m)
        if rc: bad.append(f'restart for the driver failed rc={rc}: {text[-300:]}')
    lead = lambda d: {str(g_): addr for g_, (_, addr, _t) in d.items()}
    doc = dict(summary=dict(transport=cl.get('transport'), clients=len(mounts), suite_s=suite_s,
                            leaders_before=lead(before), leaders_after=lead(after), stops=[t for _, t in stops]), suites=suites)
    finish(out, 'FAIL' if bad else 'PASS',
           '; '.join(bad) or f'{len(mounts)} suites rc 0 in {suite_s} s, clean stops and member stops', doc)


main()
