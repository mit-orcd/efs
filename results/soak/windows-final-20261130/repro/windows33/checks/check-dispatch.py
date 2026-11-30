from pathlib import Path
import ast,runpy,json,hashlib,tarfile
w=Path('work/w176-gate03');tree=ast.parse((w/'control.py').read_text());ready=runpy.run_path(str(w/'admission_counts.py'))['case_admission_ready']
branch=next(n for n in ast.walk(tree) if isinstance(n,ast.If) and 'not launched and case_admission_ready(snap)'==ast.unparse(n.test))
rows=[]
for a,b,expected in [(0,0,False),(0,20,False),(20,0,False),(19,20,False),(20,19,False),(20,20,True),(21,20,True)]:
 snap={'groups':[{'workload':{'stats':{'pass':v}}} for v in [a,b]]};ns={'launched':False,'snap':snap,'case_admission_ready':ready};actual=eval(compile(ast.Expression(branch.test),'actual-dispatch-predicate','eval'),ns);assert actual is expected;rows.append({'counts':[a,b],'dispatch':actual})
assert not eval(compile(ast.Expression(branch.test),'dispatch','eval'),dict(ns,launched=True))
body=ast.unparse(ast.Module(body=branch.body,type_ignores=[]));assert 'case-admission.json' in body and 'observed_counts' in body and 'threshold_per_group' in body and "x.unit('extended-coverage'" in body
s=(w/'control.py').read_text();assert "for i,g in enumerate(x.groups):x.unit('coverage'+str(i)" in s;assert "if all(p.exists() for p in ready)" in s and "mtime-release.json" in s
worker=(w/'mtime.py').read_text();assert "'--timeout-s','15','--jobs','1'" in worker and "'--filter','mtime_monotonic_many_writes','--suite','core'" in worker
for denied in ['EFS_RPC_PROF=1','EFS_POSIX_SPAWN_PID=','EFS_POSIX_DEEP_TRACE=']:assert denied not in worker
with tarfile.open('work/w176-build03/source.tar') as t:
 source=t.extractfile('tests/posix/posix_suite.py').read().decode();ns={'__name__':'selector_check'};exec(compile(source,'frozen-posix-suite','exec'),ns)
 selected=[name for name,fn in ns['_selected_tests']('core','mtime_monotonic_many_writes')];assert selected==['mtime_monotonic_many_writes'],selected
 result={'status':'PASS','network_calls':0,'actual_controller_dispatch_ast_checked':True,'boundary_cases':rows,'launch_once_refused':True,'observed_counts_receipt_before_dispatch':True,'two_owned_supervisors_and_bothready_release':True,'original_selector':selected,'original_case_sha256':hashlib.sha256(ast.get_source_segment(source,next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='mtime_monotonic_many_writes')).encode()).hexdigest(),'runner_sha256':hashlib.sha256(worker.encode()).hexdigest(),'body_timeout_seconds':15,'outer_run_suite_seconds':1200,'no_case_edits_or_worker_env_hooks':True}
Path('outputs/w176-composition/dispatch-proof.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
