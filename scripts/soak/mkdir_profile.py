"""Bounded aggregates of sampled mkdir namespace and selected caller callbacks."""
import re


def summarize(lines, caller_pids=()):
    groups={}; invalid=0; overflow=0
    for line in lines:
        namespace='namespace-prof: mkdir ' in line
        callback='PATH-PROF ' in line
        if not namespace and not callback:continue
        fields=dict(re.findall(r'(\w+)=([^\s]+)',line))
        try:
            if namespace:
                placement=tuple(int(fields[k]) for k in ('psh','csh','dsh'))
                if any(not 0<=x<=65535 for x in placement):raise ValueError()
                key='namespace/shards='+','.join(map(str,placement))
                values={k:int(fields[k]) for k in ('total_us','session_us','prep_us','wait_us','commit_us')}
            else:
                if int(fields['pid']) not in caller_pids:continue
                op=fields['op'].lower()
                if op not in ('mkdir','lookup','getattr','access','rmdir','open','release','read','write','flush','forget','readdir','opendir','releasedir'):continue
                key='callback/'+op
                values={k:int(fields[k]) for k in ('elapsed_ns','reply_ns')}
            if any(v<0 for v in values.values()):raise ValueError()
            if key not in groups and len(groups)>=64:overflow+=1;continue
            g=groups.setdefault(key,dict(samples=0,errors=0,totals={},maxima={}))
            g['samples']+=1;g['errors']+=int(fields['rc'])!=0
            for k,v in values.items():
                g['totals'][k]=g['totals'].get(k,0)+v
                g['maxima'][k]=max(g['maxima'].get(k,0),v)
        except (ValueError,KeyError):invalid+=1
    return dict(groups=groups,invalid=invalid,overflow=overflow,
                scope='retained sampled namespace lines across workload; callback lines only for phase worker-entry PIDs; shard tuples are not inferred group placement; residual is not allocator attribution')
