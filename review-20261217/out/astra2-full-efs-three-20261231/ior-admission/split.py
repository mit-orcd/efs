"""Read the admission probes in one IOR write directory. Times are per ticket."""
from pathlib import Path
import json
import re
import sys

FIELDS = ('tickets queue_ns dispatch_ns batch_ns return_ns single_ns batches '
          'batch_tickets singles rpc_errors fallbacks send_ns rejected').split()
WIRE = 'attempts attempted_tickets conn_ns exchange_ns'.split()


def records(text, prefix, fields):
    groups = {}
    for s in re.findall(r'(?:^|\s)' + prefix + r' ([0-9 ]+)$', text, re.M):
        group, *values = map(int, s.split())
        assert len(values) == len(fields) and group in (0, 2) and group not in groups
        groups[group] = dict(zip(fields, values))
    assert groups
    return groups


def split(folder):
    phase = json.loads((folder / 'phase.json').read_text())
    assert not any(phase[k] for k in ('flags','invalid_rows','skipped_rows'))
    count, completed, outstanding, total, _, good, *_ = phase['metrics'][1]
    assert count == completed == good and not outstanding
    log = (folder / 'write.mount.log').read_text(errors='replace')
    groups = records(log, 'ADMIT_SPLIT', FIELDS)
    wire = records(log, 'ADMIT_WIRE', WIRE)
    assert groups.keys() == wire.keys()
    for g, row in groups.items():
        row.update(wire[g])
        assert not row['rpc_errors'] and not row['rejected']
        assert row['batch_tickets'] + row['singles'] == row['tickets']
        assert row['fallbacks'] == row['singles']
        assert row['attempts'] >= row['batches'] + row['singles']
        assert row['attempted_tickets'] >= row['tickets']
    sums = {f: sum(r[f] for r in groups.values()) for f in FIELDS + WIRE}
    assert sums['tickets'] == count
    rpc = sums['batch_ns'] + sums['single_ns']
    rest = total - rpc - sum(sums[k] for k in ('queue_ns','dispatch_ns','return_ns'))
    assert rest >= 0 and rpc >= sums['conn_ns'] + sums['exchange_ns']
    ms = lambda ns: round(ns / count / 1e6, 6)
    result = dict(admit_ms=ms(total),queue_ms=ms(sums['queue_ns']),
                  dispatch_ms=ms(sums['dispatch_ns']),rpc_ms=ms(rpc),
                  return_ms=ms(sums['return_ns']),other_ms=ms(rest),
                  conn_ms=ms(sums['conn_ns']),exchange_ms=ms(sums['exchange_ns']),
                  tickets_per_batch=round(sums['batch_tickets']/sums['batches'],3),
                  per_batch_rpc_ms=round(sums['send_ns']/sums['batches']/1e6,6),
                  admission_ns=total,**sums)
    return result, groups


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Enable Python assertions.')
    for arg in sys.argv[1:]:
        print(arg, json.dumps(split(Path(arg))[0]))
