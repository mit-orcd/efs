"""Join PUT admission timings after the ordinary round analysis.

Run python3 -B trace.py rounds/r08 [rounds/r09 ...]. Only durations from
one clock are subtracted. The client transfer envelope runs from just before
send through return of receive. Removing the server's complete-frame to reply
handoff interval leaves both transport paths, including queues, copies, hook
and scheduling time. The response send call can overlap receipt and is a
diagnostic only. The opaque submit interval lies inside server time.

In trace.csv unprefixed means and nearest-rank percentiles weight each
exchange by ticket count. call_* means count each call once. The full RPC
boundary is recorded by ADMIT_SPLIT in aggregate, so it and its client
residual have no per-call quantiles or size breakdown. trace_sizes.csv gives
means inside the transfer envelope and exact unweighted sums in ns.
"""
import csv
from collections import defaultdict
import json
from pathlib import Path
import re
from statistics import median
import sys

KEY = 'uuid epoch seq n group'.split()
CLIENT = KEY + 'attempt nid lost conn_ns exchange_ns send_ns await_ns recv_ns'.split()
TCP = 'tcp_valid tcp_before tcp_after tcp_rto'.split()
SERVER = KEY + 'member rc server_ns submit_ns send_ns'.split()
HOSTS = {'61': 'fcstor007', '62': 'fcstor008', '59': 'fcstor005'}
COLUMNS = 'client transport server submit rpc'.split()


def require(ok, *why):
    if not ok:
        raise ValueError(' '.join(map(str, why)))


def save(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def trace_rows(path, fields):
    with path.open(newline='') as f:
        reader = csv.reader(f, delimiter='\t')
        header = next(reader, None)
        if fields == CLIENT and header == CLIENT + TCP:
            fields = header
        require(header == fields, path, 'unexpected trace header')
        for i, record in enumerate(reader, 2):
            require(len(record) == len(fields) and re.fullmatch('[0-9a-f]{32}', record[0]),
                    path, i, 'invalid or incomplete trace', record[:2])
            row = dict(zip(fields, [record[0]] + list(map(int, record[1:]))))
            key = tuple(row[k] for k in KEY)
            require(row['epoch'] > 0 and row['seq'] > 0 and 1 <= row['n'] <= 32
                    and row['group'] in (0, 2), path, i, 'bad identity', key)
            require(all(v >= 0 for k, v in row.items() if k.endswith('_ns')),
                    path, i, 'negative timer', key)
            yield key, row


def mount_sessions(base):
    sessions = {}
    for file in sorted(base.glob('*/*.mount.log')):
        log = file.read_text(errors='replace')
        ids = re.findall(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', log)
        require(len(ids) == 1, file, 'expected one mount session')
        session = ids[0][0], int(ids[0][1])
        require(session not in sessions, file, 'reused mount session', session)
        nodes = {int(n): HOSTS[ip] for n, ip in re.findall(
            r'node id=(\d+) (?:10\.1|172\.16)\.223\.(61|62|59):2635[123]\b', log)}
        kind = file.name.split('.')[0]
        if kind == 'write':
            require(set(nodes.values()) == set(HOSTS.values()), file, 'missing node map')
        sessions[session] = (file.parent.name, kind, nodes)
    return sessions


def servers(evidence, tag, sessions):
    direct = {}
    excluded = defaultdict(lambda: [0, 0, 0])
    for host in HOSTS.values():
        path = evidence / host / tag / 'admit-server.tsv'
        for key, row in trace_rows(path, SERVER):
            require(key[:2] in sessions, path, 'unknown session', key)
            directory, kind, _ = sessions[key[:2]]
            require(row['member'] in (0, 1) and row['submit_ns'] <= row['server_ns'],
                    path, 'invalid member or nested interval', key)
            if kind != 'write' or row['member']:
                counts = excluded[(directory, kind, host, row['member'])]
                counts[0] += 1
                counts[1] += row['n']
                counts[2] += int(row['rc'] != 0)
                continue
            require(key not in direct and row['rc'] == 0, path,
                    'duplicate or failed direct request', key, row['rc'])
            direct[key] = (host, row)
    return direct, excluded


def join(base, rep, sessions, direct):
    rows, seen = [], set()
    path = base / ('r' + rep) / 'admit-client.tsv'
    for key, c in trace_rows(path, CLIENT):
        require(key[:2] in sessions, path, 'unknown session', key)
        directory, kind, nodes = sessions[key[:2]]
        require((directory, kind) == (path.parent.name, 'write'), path, 'wrong mount', key)
        require(key[:3] not in seen and not c['attempt'] and not c['lost'],
                path, 'duplicate, retried or lost request', key)
        seen.add(key[:3])
        require(key in direct, path, 'missing direct server record', key)
        host, s = direct.pop(key)
        require(nodes.get(c['nid']) == host, path, 'wrong server', key, host, c['nid'])
        envelope = c['send_ns'] + c['await_ns'] + c['recv_ns']
        require(0 < s['submit_ns'] <= s['server_ns'] <= envelope <= c['exchange_ns'],
                path, 'inconsistent intervals', key, s['submit_ns'], s['server_ns'],
                envelope, c['exchange_ns'])
        rows.append(dict(n=c['n'], group=c['group'], transport=envelope - s['server_ns'],
                         server=s['server_ns'], submit=s['submit_ns'], envelope=envelope,
                         conn=c['conn_ns'], exchange=c['exchange_ns'], send=c['send_ns'],
                         await_ns=c['await_ns'], recv=c['recv_ns'], reply_send=s['send_ns']))
        if 'tcp_valid' in c:
            require(c['tcp_valid'] in (0, 1) and c['tcp_after'] >= c['tcp_before'] >= 0
                    and c['tcp_rto'] >= 0, path, 'bad TCP_INFO', key)
            rows[-1].update({k: c[k] for k in TCP})
    require(rows, path, 'empty client trace')
    return rows


def totals(rows, counts=None):
    """Return unrounded sums, for per-ticket and per-exchange means."""
    fields = [k for k in rows[0] if k not in ('n', 'group') and k not in TCP]
    tickets = sum(x['n'] for x in rows)
    weighted = {k: sum(x[k] * x['n'] for x in rows) for k in fields}
    once = {k: sum(x[k] for x in rows) for k in fields}
    if counts is not None:
        def get(name):
            return int(counts[name])
        singles = sum(x['n'] == 1 for x in rows)
        expected = dict(tickets=tickets, attempted_tickets=tickets, attempts=len(rows),
                        batches=len(rows) - singles, batch_tickets=tickets - singles,
                        singles=singles, fallbacks=singles, rpc_errors=0, rejected=0,
                        conn_ns=weighted['conn'], exchange_ns=weighted['exchange'])
        for field, actual in expected.items():
            require(actual == get(field), 'timing reconciliation failed', field, actual, get(field))
        # ADMIT_SPLIT send_ns is elapsed per batch RPC, NOT a send syscall timer.
        weighted['rpc'] = get('batch_ns') + get('single_ns')
        once['rpc'] = get('send_ns') + get('single_ns')
        for sums in (weighted, once):
            sums['client'] = sums['rpc'] - sums['envelope']
            require(sums['client'] >= sums['conn'] + sums['exchange'] - sums['envelope'],
                    'negative local RPC residual', sums)
    return tickets, weighted, once


def quantiles(rows, field, tickets):
    values = sorted((x[field], x['n']) for x in rows)
    result = {}
    for p in (50, 95, 99):
        threshold = (tickets * p + 99) // 100
        for time, weight in values:
            threshold -= weight
            if threshold <= 0:
                result[f'{field}_p{p}_us'] = time / 1000
                break
    return result


def summarize(rows, counts):
    tickets, weighted, once = totals(rows, counts)
    result = dict(calls=len(rows), tickets=tickets)
    for prefix, sums, denom in [('', weighted, tickets), ('call_', once, len(rows))]:
        for k in dict.fromkeys(COLUMNS + list(sums)):
            col = 'await' if k == 'await_ns' else k
            result[prefix + col + '_us'] = round(sums[k] / denom / 1000, 6)
    for k in ('transport', 'server', 'submit'):
        result.update(quantiles(rows, k, tickets))
    return result


def analyze(folder):
    folder = Path(folder)
    evidence, out = folder / 'evidence', folder / 'summary'
    options = json.loads((folder / 'options.json').read_text())
    with (out / 'admission.csv').open(newline='') as f:
        admissions = list(csv.DictReader(f))
    with (out / 'groups.csv').open(newline='') as f:
        groups = list(csv.DictReader(f))
    expected = [(tag, str(i)) for tag in options['legs'] for i in range(1, options['reps'] + 1)]
    require(expected and sorted((x['case'], x['rep']) for x in admissions) == sorted(expected)
            and all(x['arm'] == folder.name for x in admissions), folder, 'missing or duplicate trials')
    results, sizes, excluded = [], [], []
    for tag in options['legs']:
        base = evidence / 'fcstor003' / tag
        sessions = mount_sessions(base)
        trial_ids = sorted('r' + rep for case, rep in expected if case == tag)
        require(trial_ids == sorted(d for d, kind, _ in sessions.values() if kind == 'write')
                == sorted(f.parent.name for f in base.glob('*/admit-client.tsv')),
                tag, 'timed mount coverage mismatch')
        direct, others = servers(evidence, tag, sessions)
        if not others:
            others[('', 'none', '', '')] = [0, 0, 0]
        for (d, kind, host, member), (calls, n, failures) in sorted(others.items()):
            excluded.append(dict(arm=folder.name, case=tag, directory=d, kind=kind, host=host,
                                 member=member, calls=calls, tickets=n, failures=failures))
        for trial in (a for a in admissions if a['case'] == tag):
            rep = trial['rep']
            ids = dict(arm=folder.name, case=tag, rep=rep)
            rows = join(base, rep, sessions, direct)
            lanes = [g for g in groups if all(g[k] == v for k, v in ids.items())]
            require(sorted(int(g['group']) for g in lanes) == sorted({x['group'] for x in rows}),
                    ids, 'per-group coverage mismatch')
            for lane in lanes:
                totals([x for x in rows if x['group'] == int(lane['group'])], lane)
            results.append(dict(**ids, **summarize(rows, trial)))
            for lo, hi in ((1, 1), (2, 8), (9, 16), (17, 24), (25, 32)):
                subset = [x for x in rows if lo <= x['n'] <= hi]
                if not subset:
                    continue
                tickets, weighted, once = totals(subset)
                size = dict(**ids, lo=lo, hi=hi, calls=len(subset), tickets=tickets)
                for k in ('transport', 'server', 'submit', 'envelope'):
                    size[k + '_ns'] = once[k]
                    size[k + '_us'] = round(weighted[k] / tickets / 1000, 6)
                sizes.append(size)
        require(not direct, tag, 'unmatched direct requests', len(direct), next(iter(direct), None))
    save(out / 'trace.csv', results)
    save(out / 'trace_sizes.csv', sizes)
    save(out / 'trace_other.csv', excluded)
    for tag in options['legs']:
        trials = [r for r in results if r['case'] == tag]
        medians = {k: round(median(r[k + '_us'] for r in trials), 3) for k in COLUMNS}
        print(folder.name, tag, sum(r['calls'] for r in trials), 'matched calls,',
              sum(r['tickets'] for r in trials), 'tickets,',
              sum(r['calls'] for r in excluded if r['case'] == tag), 'excluded,',
              'median ticket means (us)', medians)
    return results


if __name__ == '__main__':
    if not sys.argv[1:]:
        raise SystemExit('Usage: python3 -B trace.py rounds/r08 [rounds/r09 ...]')
    for arg in sys.argv[1:]:
        analyze(arg)
