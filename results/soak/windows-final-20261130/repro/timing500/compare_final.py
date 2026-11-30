"""Offline descriptive comparison; does not infer a causal performance effect."""
import argparse,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('final_analysis');p.add_argument('--output',required=True);a=p.parse_args()
base=Path(__file__).resolve().parent
paths={'current4e':base/'timed02/analysis/timing-analysis.json','permissionDDD':base/'candidate-ddd52/timed/analysis/timing-analysis.json','final70c1':Path(a.final_analysis)}
r={}
for label,path in paths.items():
 d=json.loads(path.read_text());assert len(d['workers'])==1
 w=d['workers'][0]
 r[label]={'path':str(path.resolve()),'pid':w['pid'],'attempted_opens':w['attempted_file_opens'],'completed_closes':w['completed_file_closes'],'overflow':d['trace_overflow'],'last_inflight':w['last_inflight'],'spawn_return_to_case_begin_ms':w.get('spawn_return_to_case_begin_ms'),'stages':w['stages'],'metadata':w['metadata'],'case_other_setup_loop_and_instrumentation_ms':w.get('case_other_setup_loop_and_instrumentation_ms')}
out={'runs':r,'limitations':['Observed runs use different source/build, caches, workload timing and preceding context; descriptive comparison only','Default Python64B write is buffered; context close includes implicit buffer flush and kernel/FUSE operations','No added explicit file flush/fsync; ancestry and result publication are measured separately inside original case deadline','Historical60s failure was not captured with this helper; later pass does not establish its cause','REPORT wait race has deterministic old-fail/new-pass source regression, separately from performance attribution']}
Path(a.output).write_text(json.dumps(out,indent=2)+'\n');print(json.dumps({k:{x:y for x,y in v.items() if x in ['pid','attempted_opens','completed_closes','stages']} for k,v in r.items()},indent=2))
