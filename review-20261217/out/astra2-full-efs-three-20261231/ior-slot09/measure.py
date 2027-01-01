"""Compute device and process deltas over each verified easy-write window."""
from pathlib import Path
import csv
import json
import sys
from statistics import mean
from verify import HOSTS, checked


def member_samples(folder):
    e = folder/'evidence'
    events = [json.loads(l) for l in (e/'fcstor003/events.jsonl').read_text().splitlines()]
    for trial in checked(folder):
        tag, i = trial['leg'], trial['rep']-1
        seq = [x for x in events if x['tag']==tag]
        start,end = [[x['t'] for x in seq if x.get(k)=='write'][i] for k in ('begin','end')]
        for host in HOSTS:
            with (e/host/tag/'store-device.tsv').open() as f:
                points = [x for x in csv.DictReader(f,delimiter='\t')
                          if start <= int(x['epoch_ns'])/1e9 <= end]
            if len(points) < 10 or any(x['slot']!='/data1/09' for x in points):
                raise ValueError(f'invalid window {tag} {host}')
            def delta(k):
                vals = [x.get(k) for x in (points[0],points[-1])]
                return int(vals[-1])-int(vals[0]) if all(vals) else None
            elapsed = delta('ns')/1e9
            if abs(elapsed-(end-start)) > 0.6:
                raise ValueError('incomplete sampling window')
            proc = delta('process_write_bytes')
            temp = [int(x['temp_mC'])/1000 for x in points if x['temp_mC']]
            rec = {k:trial[k] for k in ('series','leg','transport','rep','writers_007_008_005',
                                        'slot','shared','other_work','wall_MiBs')}
            yield dict(**rec,host=host,device=points[0]['device'],seconds=round(elapsed,3),
                       writes=delta('writes'),reads=delta('reads'),flushes=delta('flushes'),
                       discards=delta('discards'),mean_write_ms=round(delta('write_ms')/delta('writes'),5),
                       mean_flush_ms=round(delta('flush_ms')/delta('flushes'),5) if delta('flushes') else None,
                       busy_pct=round(delta('busy_ms')/elapsed/10,2),
                       queue=round(delta('time_in_queue_ms')/elapsed/1000,3),
                       device_MiBs=round(delta('sectors')/elapsed/2048,3),
                       device_MiB=round(delta('sectors')/2048,3),
                       member_write_MiB=round(proc/2**20,3) if proc is not None else None,
                       member_cores=round((delta('utime')+delta('stime'))/int(points[0]['ticks_per_s'])/elapsed,3),
                       free_GiB=round(int(points[-1]['free_bytes'])/2**30,2),
                       min_C=min(temp) if temp else None, max_C=max(temp) if temp else None)


if __name__ == '__main__':
    rows = [x for arg in sys.argv[1:] for x in member_samples(Path(arg))]
    out = csv.DictWriter(sys.stdout, list(rows[0]), lineterminator='\n')
    out.writeheader()
    out.writerows(rows)
