"""Summarize member CPU and whole-device samples inside each IOR easy-write interval."""
import csv
import json
from pathlib import Path
import sys


def measurements(folder):
    data = folder / 'evidence'
    with (data / 'fcstor003/events.jsonl').open() as stream:
        events = [json.loads(line) for line in stream]
    for tag in dict.fromkeys(x['tag'] for x in events):
        leg = [x for x in events if x['tag'] == tag]
        writes = [x for x in leg if x.get('ior') == 'easy_write']
        start = [x for x in leg if x.get('begin') in ('ior-easy_write', 'write')]
        stop = [x for x in leg if x.get('end') in ('ior-easy_write', 'write')]
        assert len(writes) == len(start) == len(stop) == 3
        for host in ('fcstor007', 'fcstor008', 'fcstor005'):
            with (data / host / tag / 'store-device.tsv').open() as stream:
                device = list(csv.DictReader(stream, delimiter='\t'))
            for write, a, b in zip(writes, start, stop):
                samples = [x for x in device if a['t'] <= int(x['epoch_ns'])/1e9 <= b['t']]
                assert len(samples) >= 10
                def delta(field):
                    return int(samples[-1][field]) - int(samples[0][field])
                duration = delta('ns') / 1e9
                assert samples[0]['slot'] == samples[-1]['slot'] == '/data1/09'
                assert delta('writes') > 0 and duration > 0
                cpu = (delta('utime') + delta('stime')) / int(samples[0]['ticks_per_s'])
                yield dict(suite=folder.name, leg=tag, rep=write['rep'], shared='fcstor003',
                           other_work='K380 6 member TCP private reclaim journal loss and replay measurement',
                           host=host, device=samples[0]['device'], seconds=round(duration, 3),
                           logical_MiBs=round(write['mibs'], 2), client_load1=a['load'][0],
                           writes_per_sec=round(delta('writes')/duration, 1),
                           device_write_MiBs=round(delta('sectors')/2048/duration, 2),
                           mean_write_ms=round(delta('write_ms')/delta('writes'), 4),
                           device_busy_pct=round(delta('busy_ms')/10/duration, 2),
                           device_queue=round(delta('time_in_queue_ms')/1000/duration, 3),
                           member_cores=round(cpu/duration, 3))


if __name__ == '__main__':
    rows = [r for arg in sys.argv[1:] for r in measurements(Path(arg)) if '-pre' not in r['leg']]
    w = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
