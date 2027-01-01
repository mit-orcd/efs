"""Verify every trial in a collected set and write compact CSVs."""
from pathlib import Path
import csv, json, re, statistics as st
from metrics import rows, read, hosts
from split import split


def save(folder,name,records):
    if not records:return
    fields=list(dict.fromkeys(k for r in records for k in r))
    with (folder/(name+'.csv')).open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields,lineterminator='\n')
        writer.writeheader()
        writer.writerows(records)


def park_stats(log):
    matches=re.findall(r'T1_POOL ([^\n]+)',log)
    if not matches:return {}
    assert len(matches)==1
    result={'t1_'+k:int(n) for k,n in re.findall(r'(\w+)=(\d+)',matches[0])}
    assert result['t1_left']==0 and result['t1_high']<=128
    return result


def sample_mixed(raw,opts,events):
    results=[]
    for tag in opts['legs']:
        arm=[r for r in events if r['tag']==tag]
        assert [r['mixed_ok'] for r in arm if 'mixed_ok' in r]==list(range(1,opts['mixed']+1))
        for rep in range(1,opts['mixed']+1):
            d=raw/'fcstor003'/tag/('mixed-%d'%rep)
            sample={'case':tag,'rep':rep}
            for mode in ['run','verify']:
                label='mixed-'+mode
                record,=[r for r in arm if r.get('mixed_rep')==rep and r.get('mixed',{}).get('mode')==mode]
                data=json.loads(read(d/(label+'.log')))
                assert data==record['mixed'] and data['ok'] and data['directory']==d.name
                if mode=='verify':assert data['verified_files']==12
                sample[mode+'_seconds']=data['seconds']
                sample[mode+'_mount_cpu_s']=round(record['mount_cpu_s'],3)
                sample[mode+'_detach_ms']=[r['detach_ms'] for r in arm if r.get('detach')==label][rep-1]
                sample.update({k:v for k,v in data.items() if k not in ('ops_ms','mode','ok','directory','seconds')})
                for k,v in data['ops_ms'].items():
                    for stat,val in v.items():sample[k+'_'+stat+('' if stat=='n' else '_ms')]=val
                log=read(d/(label+'.mount.log'))
                if mode=='run':
                    sample.update(park_stats(log))
                    if 'PUT_KEYS' in read(raw/'probe.py'):
                        parsed,=re.findall(r'PUT_KEYS (\d+ \d+ \d+ \d+ \d+)\s*$',log,re.M)
                        n,unique,extra,same,partial=map(int,parsed.split())
                        assert n==unique+extra and unique==11265 and extra>=16
                        sample.update(key_records=n,unique_keys=unique,repeat_keys=extra,repeat_same_order=same,partial=partial)
                for token in ['put tickets outstanding at unmount: 0 (settle rc=0)',
                              'requests of 30 s or more at unmount: 0',
                              'degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0']:
                    assert token in log,(tag,rep,mode,token)
                if 'rdma' in tag:
                    ctr=re.findall(r'post_setup_tcp=(\d+/\d+) violations=(\d+)',log)
                    assert ctr and set(ctr)=={('0/0','0')}
            phase=json.loads(read(d/'phase.json'))
            sample.update(phase_flags=phase['flags'],invalid_rows=phase['invalid_rows'],skipped_rows=phase['skipped_rows'],body_count=phase['metrics'][0][0])
            results.append(sample)
    return results


def analyze(a):
    opts=json.loads(read(a.folder/'options.json'))
    raw=a.folder/'evidence'
    client=raw/'fcstor003'
    vr=opts['reps'];mx=opts['mixed']
    events=[json.loads(l) for l in read(client/'events.jsonl').splitlines()]
    assert not [e for e in events if 'failure' in e or 'invalid' in e or e.get('rc',0) or e.get('detached')==False]
    assert [r['completed'] for r in events if 'completed' in r]==opts['legs']
    for host in hosts+['fcstor003']:
        assert read(raw/host/'run.exit').strip()=='0'
        assert read(raw/(host+'.steps')).splitlines()[-1]=='done'
    for f in ['driver.py','server.py','config.py','settings.py']+(['mixed.py'] if mx else []):
        assert (raw/f).read_bytes()==(a.folder/f).read_bytes()
    wr,mb,stats=rows(raw,vr,mx)
    assert len(wr)==vr*len(opts['legs']) and len(mb)==3*len(opts['legs'])
    report=read(raw/'member-checks.txt').split('@ ')[1:]
    assert len(report)==len(mb)
    for tag in opts['legs']:
        dev='ibs1f0' if 'tcp' in tag else 'ens10f0np0'
        assert 'dev '+dev+' ' in read(client/'run.out')
        assert len(list((client/tag).glob('final-s*.log')))==3
        for f in (client/tag).glob('final-s*.log'):
            if not mx:assert read(f).count('used=%d quota=68719476736'%(vr*2**32))==3
        for m in mb:
            if m['case']!=tag:continue
            assert not m['errors'] and read(raw/m['member']/tag/'member.exit').strip()=='0'
            if not mx:assert m['count']==vr*65536 and m['fragment_bytes']==m['count']*65536
            mlog,=[r for r in report if r.startswith(m['member']+'/'+tag+'/')]
            m['reported_telemetry_overflow']=max(map(int,re.findall(r'telemetry: overflow=(\d+)',mlog)),default=0)
    out=a.folder/'summary'
    out.mkdir(exist_ok=True)
    for r in wr:
        log=read(client/r['case']/('r%d'%r['rep'])/'write.mount.log')
        r.update(park_stats(log))
        assert r['expected_chunks']==65536
        r['extra_puts']=r['body_count']-r['expected_chunks']
        r['one_put_per_chunk']='FAIL' if r['extra_puts'] else 'PASS'
        if r['extra_puts']:
            print('FAIL one PUT per logical chunk',a.folder.name,r['case'],r['rep'],r['extra_puts'])
            assert r['extra_puts']>0
        if (raw/'probe.py').read_text().count('PUT_KEYS'):
            parsed,=re.findall(r'PUT_KEYS (\d+ \d+ \d+ \d+ \d+)\s*$',log,re.M)
            n,unique,extra,same,partial=map(int,parsed.split())
            assert n==r['body_count'] and unique==65536 and extra==r['extra_puts']
            r.update(keys=unique,repeat_same_order=same,partial=partial)
    mixed=sample_mixed(raw,opts,events)
    arm=a.folder.name
    for name,records in [('writes',wr),('members',mb),('mixed',mixed)]:
        save(out,name,[dict(arm=arm,**r) for r in records])
    adm=[];groups=[]
    for r in wr:
        assert r['body_count']==r['attempts'] and not any(r['failed']) and r['pauses']==0
        sample,lanes=split(client/r['case']/('r%d'%r['rep']))
        assert sample['tickets']==sample['attempted_tickets']==r['body_count']
        assert abs(r['mean_admit_ms']-sample['admit_ms'])<=0.000051
        prefix=dict(arm=arm,case=r['case'],rep=r['rep'])
        adm.append(dict(**prefix,**sample,active_senders=round(sample['send_ns']/1e9/r['ior_seconds'],4)))
        for g,x in lanes.items():groups.append(dict(**prefix,group=g,**x))
    save(out,'admission',adm)
    save(out,'groups',groups)
    for tag in opts['legs']:
        for records,fields in [(wr,['wall_MiBs','ior_MiBs','mount_cpu_s_per_GiB','write_detach_ms']),
                               (adm,['admit_ms','queue_ms','rpc_ms','return_ms','exchange_ms','tickets_per_batch','active_senders']),
                               (mixed,['read_MiBs','write_MiBs','copy_MiBs','writer_fsync_p95_ms','verify_MiBs'])]:
            if not records:continue
            print(arm,tag,'median', {k:round(st.median(x[k] for x in records if x['case']==tag),4) for k in fields if records[0].get(k) is not None})
    print('FAIL count, data verified' if any(r['extra_puts'] for r in wr) else 'PASS',len(wr),'writes',len(mixed),'mixed trials',len(mb),'member records')
