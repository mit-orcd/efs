"""Wall-time analysis of the scoped500-file trace, not a product verdict oracle."""
from pathlib import Path
import csv,json,sys
from decode_timing import decode
root=Path(sys.argv[1]);out=Path(sys.argv[2]) if len(sys.argv)>2 else root;out.mkdir(exist_ok=True,parents=True)
traces=[decode(p) for p in sorted(root.glob('*.bin'))];parents=[x for x in traces if x['metadata']['role']=='parent'];workers=[x for x in traces if x['metadata']['role']=='worker'];analysis=[]
for w in workers:
    events=w['events'];pid=w['pid'];spawn=[];finish=[];verdict=[]
    for p in parents:
        spawn.extend(r for r in p['events'] if r['stage']=='spawn' and r['event']==2 and r['aux']==pid)
        finish.extend(r for r in p['events'] if r['stage']=='finish_reap' and r['aux']==pid)
        verdict.extend(r for r in p['events'] if r['stage']=='case_verdict')
    cancel_bound=next((r['mono_ns'] for r in finish if r['event']==1),None)
    first_case=next((r for r in events if r['stage']=='case_body' and r['event']==1),None)
    row={k:v for k,v in w.items() if k!='events'}
    row['parent_spawn_return']=spawn;row['parent_finish_reap']=finish;row['parent_verdict_events']=verdict
    row['phase_note']='Buffered write is not kernel WRITE. Context-close includes implicit flush/WRITE/FUSE close; no inserted file flush/fsync.'
    row['timer_note']='Spawn-return is adjacent to, not exactly, the original pool timer start. Incomplete begin may be interrupted at an observer boundary.'
    if first_case and spawn:row['spawn_return_to_case_begin_ms']=(first_case['mono_ns']-spawn[0]['end_ns'])/1e6
    if w['last_inflight'] and cancel_bound:row['last_inflight_marker_to_finish_start_ms']=(cancel_bound-w['last_inflight']['mono_ns'])/1e6
    completed_ms=sum(w['stages'].get(k,{}).get('sum_ms',0) for k in ['mkdir_sub','payload','open','buffered_write','context_close'])
    body=w['stages'].get('case_body',{}).get('sum_ms')
    row['completed_leaf_stage_sum_ms']=completed_ms
    row['case_other_setup_loop_and_instrumentation_ms']=None if body is None else body-completed_ms
    analysis.append(row)
    files={}
    for r in events:
        if r['stage'] in ['payload','open','buffered_write','context_close']:
            f=files.setdefault(r['index'],{'index':r['index'],'name':'f%04d'%r['index']})
            if r['event']==1:f[r['stage']+'_begin_ns']=r['mono_ns']
            elif r['event'] in [2,3]:f.update({r['stage']+'_ms':(r['end_ns']-r['start_ns'])/1e6,r['stage']+'_status':'complete' if r['event']==2 else 'error',r['stage']+'_errno':r['aux'] if r['event']==3 else 0})
    columns=['index','name']+[stage+suffix for stage in ['payload','open','buffered_write','context_close'] for suffix in ['_begin_ns','_ms','_status','_errno']]
    with (out/f'files-{pid}.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader();writer.writerows(files[k] for k in sorted(files))
result={'scope':'operation wall times and last-in-flight evidence; original TSV/owner lifecycle supply PASS/FAIL and reap verdict','trace_paths':[t['path'] for t in traces],'trace_overflow':any(t['overflow'] for t in traces),'workers':analysis}
(out/'timing-analysis.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'workers':[{'pid':w['pid'],'opens':w['attempted_file_opens'],'closed':w['completed_file_closes'],'stages':w['stages'],'last_inflight':w['last_inflight']} for w in analysis],'overflow':result['trace_overflow']}))
