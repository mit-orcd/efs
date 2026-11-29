#!/usr/bin/env python3
import argparse,csv,importlib.util,json,re
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--src',type=Path,required=True);p.add_argument('--evidence',type=Path,required=True);a=p.parse_args()
spec=importlib.util.spec_from_file_location('candidate',a.src/'scripts/candidate_run.py');cr=importlib.util.module_from_spec(spec);spec.loader.exec_module(cr)
rows=[]
for r in json.loads((a.evidence/'k41-20/results.json').read_text()):
 log=a.evidence/'k41-20'/('run-%02d'%r['run'])/'console.log';text=log.read_text(errors='replace')
 failures=[l for l in text.splitlines() if 'AssertionError' in l or 'RuntimeError' in l or 'TimeoutExpired' in l]
 rows.append([r['run'],r['rc'],'%.3f'%r['seconds'],'PASS' if not cr.rep_unshown(text,'rxe0') else cr.rep_unshown(text,'rxe0'),'zero failed probes after step-1 packing (assert probes >= 1)' if 'assert probes >= 1' in text else ' ; '.join(failures)])
with (a.evidence/'k41-repetitions.tsv').open('w') as f:
 w=csv.writer(f,delimiter='\t');w.writerow(['run','rc','seconds','rdma_proof','failure']);w.writerows(rows)
rows=[]
attempt=a.evidence/'or-attempt-1'
for planned in sorted((attempt/'or').glob('*/planned.tsv')):
 part=planned.parent
 results={}
 if (part/'results.tsv').exists():
  results={(r['label'],int(r['i'])):r for r in csv.DictReader((part/'results.tsv').open(),delimiter='\t')}
 for plan in csv.DictReader(planned.open(),delimiter='\t'):
  for i in range(1,int(plan['reps'])+1):
   r=results.get((plan['label'],i));log=part/(plan['label']+'-'+str(i)+'.log')
   text=log.read_text(errors='replace') if log.exists() else ''
   proof=cr.rep_unshown(text,'rxe0')
   if not r:
    proof='NOTRUN: repetition incomplete or not started'
   elif plan['label']=='k14-torn-read' and r['rc']!='0' and 'MEMBER-TRANSPORT fuseB.log' not in text:
    proof='PARTIAL: mount B never started; three members and mount A show RDMA'
   failures=[l for l in text.splitlines() if 'AssertionError' in l or 'RuntimeError' in l or 'TimeoutExpired' in l or re.match(r'^VERDICT.*(?:FAIL|NOTRUN)',l)]
   reason=' ; '.join(failures[-5:])
   if plan['label']=='k05-fence-gate' and 'CHECK mount-A FAIL' in text and 'CHECK mount-B FAIL' in text:
    reason='both mounts failed; empty session UUIDs; subsequent checks ran on local directories, not EFS'
   elif plan['label']=='k14-torn-read' and r and r['rc']!='0' and 'MEMBER-TRANSPORT fuseB.log' not in text:
    reason='mount A session setup failed; mount B and torn-read workload not reached'
   if 'no usable RDMA device named by EFS_RDMA_DEV=rxe0' in text:
    reason='RDMA initialization refused: no usable rxe0; workload not reached'
    if plan['label']=='e2-peer-stop-loop-keep' and i==2:
     reason='12 of 20 stop iterations completed; peer 13 refused RDMA initialization'
     proof='PARTIAL: five members, primary and 12 peers show RDMA; peer 13 refused startup'
    elif r and r['rc']=='130':
     reason+='; harness interrupted after member startup death'
   rows.append([part.name,plan['label'],i,r['rc'] if r else 'NOTRUN',r['seconds'] if r else '',proof or 'PASS',reason])
with (a.evidence/'or-repetitions.tsv').open('w') as f:
 w=csv.writer(f,delimiter='\t');w.writerow(['command_file','label','run','rc','seconds','rdma_proof','failure']);w.writerows(rows)
print('K41 completed:',len(json.loads((a.evidence/'k41-20/results.json').read_text())))
print('OR planned:',len(rows),'completed:',sum(r[3]!='NOTRUN' for r in rows),'nonzero:',sum(r[3] not in ('0','NOTRUN') for r in rows))
# Show the OR contribution separately from whole-row verdicts: other groups
# were deliberately skipped and cannot be qualified by this one batch.
checks=cr.rep_checks(attempt,'OR','rxe0')
recorded={}
if (attempt/'results.tsv').exists():
 recorded={r['row']:r for r in csv.DictReader((attempt/'results.tsv').open(),delimiter='\t')}
group={}
if (attempt/'groups.tsv').exists():
 group=next((r for r in csv.DictReader((attempt/'groups.tsv').open(),delimiter='\t') if r['group']=='OR'),{})
row_table=[]
with (a.src/'scripts/candidate_plan.tsv').open() as f:
 for r in csv.DictReader((l for l in f if l.strip() and not l.startswith('#')),delimiter='\t'):
  if 'OR' not in r['groups'].split(','):continue
  names=cr.gates_for(r['reps'],'OR')
  parts=[]
  for name in names:
   if name=='*':
    parts=list(checks.values())+[(group.get('verdict','NOTRUN'),group.get('note','group not recorded'))]
   elif name=='-':parts.append(('NOTRUN','no OR repetition answers this row'))
   else:parts.append(checks.get(name,('NOTRUN',name+': absent')))
  verdict=max((p[0] for p in parts),key=lambda v:cr.RANK[v]) if parts else 'NOTRUN'
  if group.get('status')=='started' and verdict=='PASS':verdict='NOTRUN'
  reasons=' ; '.join(why for v,why in parts if v!='PASS') or 'all named OR repetitions passed with RDMA proof'
  row_table.append([r['row'],verdict,'+'.join(names),reasons,recorded.get(r['row'],{}).get('verdict','pending')])
with (a.evidence/'or-rows.tsv').open('w') as f:
 w=csv.writer(f,delimiter='\t');w.writerow(['row','OR_verdict','OR_labels','reason','whole_row_verdict']);w.writerows(row_table)
