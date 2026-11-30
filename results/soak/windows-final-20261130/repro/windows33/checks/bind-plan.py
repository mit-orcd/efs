from pathlib import Path
import json,hashlib,tarfile,runpy,subprocess,difflib
out=Path('outputs/w176-composition');w=Path('work/w176-gate03');p=json.loads((out/'unbound-plan.json').read_text());v=json.loads((out/'build/archive-verification.json').read_text());p.update(status='BOUND_AWAITING_REVIEW_NO_TRANSFER_BUILD_OR_RUN',source=v['source'],tree=v['tree'],archive=v['provided_archive'],archive_sha256=v['transport_gzip_sha256'],raw_tar_sha256=v['archive_sha256'],archive_verification=v)
p['normal_build']=json.loads((out/'build/stage-build-plan.json').read_text());p['gate']={'identity':'windows-final-gate-20261130-3fdce1dd-03','remote_root':'/home/mike/efs-artifacts/windows-final-gate-20261130-3fdce1dd-03','build_root':'/tmp/efs-windows-final-gate-20261130-3fdce1dd-03-build','prefix':'efs-win-finalgate-3fdc-03-','fresh_stores':True,'predecessor_required_closed':'windows-final-full-20261130-0da6848f-02','case_order':'identity29;500prepare;originalcleanstop/join;remount500verify;originalcleanstop/join;two concurrentnormalUID1000mtimecases;alloriginalclosure','units':'13 establishedfocused units plus2usercoverage supervisorunits; no newmountsfor mtime','outer_owner_deadline_seconds':900,'body_limits':'identity original limits;50060s/mtime15s unchanged','strict_result':'FAIL if any33nonPASS including2ACLNOTRUN; no relabeling/waiver','commands':['python3 work/w176-build03/stage.py','python3 work/w176-build03/launch.py','python3 work/w176-build03/collect.py','python3 work/w176-gate03/stage.py timed','python3 work/w176-gate03/start.py timed','python3 work/w176-gate03/collect.py timed','python3 work/w176-gate03/terminal.py timed']}
p['admission_review_note']='Explicitrunnerdelta:case_admission_ready requiresbothgroups>=20; priorlogic>0 but reviewedpriorobservations20/20. ActualdispatchAST proof and recordedobservedstartcounts required; original900sadmissionboundary unchanged.'
p['dispatch_proof']=json.loads((out/'dispatch-proof.json').read_text());p['gate_local_check']=json.loads((out/'gate/local-check.json').read_text())
p['mtime_context']['schedule']='After500coldremountverify+stop, bothnormalusercoverage supervisors publishready; controller requiresbothready then writesone sharedrelease marker. Eachoriginalsuite starts its own15s body budget; acceptedbackgroundworkloadcontinues. Controller retainsready/release/suite-start/reap/end receipts.'
p['mtime_context']['overhead']='No worker envhooks orcasechanges. On existingoriginal250ms run_suite admissioncallback, boundedread-only ownership/status/argv/UID receipts forPIDs inowncgroup; eachPIDrecordedonce. This is lifecycleownership metadata; no phase/RPC/retirementcollection. Service.py parentandmtime supervisor areallowed orchestrators; allothercgroupPIDs mustbereaped.'
p['freshness']='Format3 freshstores/newidentities; exactnewnormalbinary hashes validated in build andgate; old0da storesneverreused.'
old=json.loads(Path('outputs/combined-final-validation/bound-plan.json').read_text());testnames=list(old['full']['test_hashes'])+['scripts/soak/continuous_coverage.py']
with tarfile.open('work/w176-build03/source.tar') as t,tarfile.open('work/combined-build02/source.tar') as prev:
 p['source_asset_hashes']={n:hashlib.sha256(t.extractfile(n).read()).hexdigest() for n in testnames}
 assert all(t.extractfile(n).read()==prev.extractfile(n).read() for n in testnames)
 p['source_assets_byte_identical_0da']=True
 assert p['source_asset_hashes']['scripts/soak/store_usage.py']==p['guard_sha256']
p['timing_assets']={str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in (w/'overlay').glob('*.py')};assert all(f.read_bytes()==(Path('work/combined-gate02/overlay')/f.name).read_bytes() for f in (w/'overlay').glob('*.py'))
p['script_inventory']={};diffs=[]
for now,prior in [('w176-build03','combined-build02'),('w176-gate03','combined-gate02')]:
 for f in sorted((Path('work')/now).rglob('*.py')):
  if '__pycache__' in f.parts:continue
  p['script_inventory'][str(f)]=hashlib.sha256(f.read_bytes()).hexdigest();before=Path('work')/prior/f.relative_to(Path('work')/now)
  diffs.append(''.join(difflib.unified_diff(before.read_text().splitlines(True) if before.exists() else [],f.read_text().splitlines(True),fromfile=str(before) if before.exists() else '/dev/null',tofile=str(f))))
(out/'runner-recipe.diff').write_text(''.join(diffs));p['recipe_diff_sha256']=hashlib.sha256((out/'runner-recipe.diff').read_bytes()).hexdigest()
real=subprocess.run;checks=[]
try:
 for name in ['stage','launch','collect']:
  def intercept(cmd,**kw):
   assert cmd[0]=='ssh';code=kw['input'].decode().split('\n',1)[1].rsplit('\n',3)[0];compile(code,name,'exec');checks.append({'script':name,'sha256':hashlib.sha256(code.encode()).hexdigest()});raise RuntimeError('NO_NETWORK')
  subprocess.run=intercept
  try:runpy.run_path('work/w176-build03/'+name+'.py',run_name='__main__')
  except RuntimeError as e:assert str(e)=='NO_NETWORK'
finally:subprocess.run=real
p['build_dry_check']={'status':'PASS','network_calls':0,'generated_payloads':checks};p['executed_so_far']='Localonly archive/tree/all4948blob/modeverification; selector/admissionactualAST/bothreadybarrier checks andgeneratedSSHsyntax interceptions. No hostaction/transfer/build/run.'
(out/'bound-plan.json').write_text(json.dumps(p,indent=2)+'\n');print('BOUND_PLAN_SHA256',hashlib.sha256((out/'bound-plan.json').read_bytes()).hexdigest())
