"""Join verified IOR timing records to mount traffic and whole-device counters."""
from pathlib import Path
import csv
import json
import sys
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'ior-resume'))
from extract import holds, HOSTS, CLIENT, check_ior


def phases(folder):
    e = folder/'evidence'
    shared,work = holds(folder)
    events = [json.loads(line) for line in (e/CLIENT/'events.jsonl').read_text().splitlines()]
    for tag in dict.fromkeys(r['tag'] for r in events):
        files = [e/h/tag/'store-device.tsv' for h in HOSTS]
        samples = []
        for path in files:
            with path.open() as f:
                samples.append(list(csv.DictReader(f, delimiter='\t')))
        arm = [x for x in events if x['tag']==tag]
        for item in arm:
            if 'ior' not in item:
                continue
            rep,op = item['rep'],item['ior']
            sub=e/CLIENT/tag/('r%d'%rep)
            check_ior(sub/('ior-'+op+'.log'),item)
            start,end = [next(x['t'] for x in arm if x.get(k)=='ior-'+op and
                              x['folder']==item['folder']) for k in ('begin','end')]
            with (sub/('write.mount.log' if op=='easy_write' else 'easy_read.mount.log')).open() as f:
                pressure=sum('dcache-pressure live=' in line for line in f) if op.endswith('write') else ''
            net=item['network']['ibs1f0']
            row=dict(suite=folder.name, tag=tag, rep=rep, operation=op,
                     wall_MiBs=round(item['mibs'],2), phase_MiBs=item['phase'],
                     mount_cpu_s=item['mount_cpu_s'],pressure_lines=pressure,
                     ib_tx_MiB=round(net['tx_bytes']/2**20,2), ib_rx_MiB=round(net['rx_bytes']/2**20,2),
                     shared=shared, other_work=work)
            for h,trace in zip(HOSTS,samples):
                pts=[r for r in trace if start<=int(r['epoch_ns'])/1e9<=end]
                if len(pts)<2 or any(r['slot']!='/data1/09' for r in pts):
                    raise ValueError((h,tag,rep,op))
                def delta(key):
                    return int(pts[-1][key])-int(pts[0][key])
                duration=delta('ns')/1e9
                if abs(duration-(end-start))>.6:
                    raise ValueError('partial trace')
                row.update({h+'_'+key:round(val,3) for key,val in dict(
                    seconds=duration,busy_pct=delta('busy_ms')/duration/10,
                    write_MiB=delta('sectors')/2048,
                    read_MiB=delta('read_sectors')/2048,read_ios=delta('reads'),
                    write_ms=delta('write_ms')/max(1,delta('writes')),
                    read_ms=delta('read_ms')/max(1,delta('reads'))).items()})
            yield row


if __name__=='__main__':
    rows=[x for f in sys.argv[1:] for x in phases(Path(f))]
    out=csv.DictWriter(sys.stdout,list(rows[0]),lineterminator='\n')
    out.writeheader()
    out.writerows(rows)
    for tag in dict.fromkeys(x['tag'] for x in rows):
        subset=[x for x in rows if x['tag']==tag]
        for op in dict.fromkeys(x['operation'] for x in subset):
            group=[x for x in subset if x['operation']==op]
            keys=['wall_MiBs','phase_MiBs','mount_cpu_s','pressure_lines','ib_tx_MiB','ib_rx_MiB',
                  'fcstor008_write_MiB','fcstor008_read_MiB','fcstor008_busy_pct']
            print(tag,op,*(round(median(x[k] for x in group),1) if group[0][k]!='' else '-'
                           for k in keys),file=sys.stderr)
