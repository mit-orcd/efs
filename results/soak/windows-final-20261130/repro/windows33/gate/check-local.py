from pathlib import Path
import ast,runpy,subprocess,sys,json,hashlib,types,time,tempfile
w=Path('work/w176-gate03');checks=[]
for p in sorted(w.glob('*.py')):compile(p.read_text(),str(p),'exec')
real=subprocess.run;argv=sys.argv[:]
try:
 for name in ['stage','start','collect','terminal']:
  for role in ['timed']:
   def intercept(cmd,**kw):
    assert cmd[0]=='ssh';shell=kw['input'].decode();code=shell.split('\n',1)[1].rsplit('\n',3)[0];compile(code,name+'-'+role+'-remote','exec');checks.append({'script':name,'role':role,'remote_bytes':len(code.encode()),'remote_sha256':hashlib.sha256(code.encode()).hexdigest()});raise RuntimeError('EXPECTED_INTERCEPT_NO_NETWORK')
   subprocess.run=intercept;sys.argv=[str(w/(name+'.py')),role]
   try:runpy.run_path(str(w/(name+'.py')),run_name='__main__')
   except RuntimeError as e:assert str(e)=='EXPECTED_INTERCEPT_NO_NETWORK'
finally:subprocess.run=real;sys.argv=argv
# Real admission callback refuses expired boundary, expired leases, drain, and malformed leases.
source=ast.parse((w/'cases.py').read_text());fn=next(n for n in source.body if isinstance(n,ast.FunctionDef) and n.name=='allowed');module=ast.Module(body=[fn],type_ignores=[])
with tempfile.TemporaryDirectory() as td:
 r=Path(td)
 for i in range(2):(r/('client'+str(i))).mkdir()
 ns={'r':r,'json':json,'time':time,'m':{'admission_deadline_monotonic':time.monotonic()+30}}
 exec(compile(module,'allowed','exec'),ns)
 def leases(valid):
  for i in range(2):(r/('client'+str(i))/'lease.json').write_text(json.dumps({'allow_write':True,'valid_until':time.time()+valid}))
 leases(30);assert ns['allowed']();ns['m']['admission_deadline_monotonic']=time.monotonic()-1;assert not ns['allowed']();ns['m']['admission_deadline_monotonic']=time.monotonic()+30
 leases(-1);assert not ns['allowed']();leases(30);(r/'client0/drain.request').touch();assert not ns['allowed']()
# Stop performs original660s script and30s join; no signal/alarm within root lifecycle.
assert not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr in ['signal','setitimer','alarm'] for n in ast.walk(source))
result={'status':'PASS','network_calls':0,'python_files_compiled':len(list(w.glob('*.py'))),'remote_payloads':checks,'admission_checks':['healthy','expired_boundary','expired_lease','drain'],'stop_async_alarm':False,'mounted_tests_run':False}
Path('outputs/w176-composition/gate/local-check.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
# The next lifecycle step is denied when either source reports surviving workers.
fn=next(n for n in source.body if isinstance(n,ast.FunctionDef) and n.name=='stage')
survivor_expr=next(n.value for n in ast.walk(fn) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='survivor' for t in n.targets))
verified_expr=next(n.value for n in ast.walk(fn) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='verified' for t in n.targets))
for detail,extra,expected in [('',[],True),('timeout60s',[],True),('worker group still alive after kill',[],False),('groups still alive:42',[],False),('',[42],False)]:
 ns={'rows':{'many_files_in_one_dir':('FAIL' if detail else 'PASS',detail)},'extra':extra}
 ns['survivor']=eval(compile(ast.Expression(survivor_expr),'survivor','eval'),ns)
 assert eval(compile(ast.Expression(verified_expr),'verified','eval'),ns)==expected
result['reap_gate_checks']=['PASS','ordinary_timeout_reaped','worker_group_survivor','signal_group_survivor','unexpected_cgroup_pid'];Path('outputs/w176-composition/gate/local-check.json').write_text(json.dumps(result,indent=2)+'\n')
