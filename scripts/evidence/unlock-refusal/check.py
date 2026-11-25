#!/usr/bin/env python3
"""Supplemental unlock controls; extracted deployed owners, controlled transport.
No mounts/network. Run with Python assertions enabled. No natural-cause claim.
"""
import hashlib,json,pathlib,subprocess,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'tests'))
import test_u4_wait_close as fixture
code=fixture.code[:fixture.code.index('int main(void)')]
needle='if(r->op&EFS_FLOCK_UN){raw_unlocks++;*known=1;return EFS_OK;}'
if code.count(needle)!=1:raise RuntimeError('fixture unlock seam changed')
code=code.replace(needle,'if(r->op&EFS_FLOCK_UN){raw_unlocks++;last_unlock_seq=r->q.id.seq;*known=unlock_known;return unlock_rc;}')
code=code.replace('static int lease_begins,raw_calls,raw_unlocks;','static int lease_begins,raw_calls,raw_unlocks;\nstatic int unlock_known=1,unlock_rc=EFS_OK;static uint64_t last_unlock_seq;')
code+=r'''
int main(void){
 (void)foreground;g_client.export_id=1;
 for(int scenario=0;scenario<4;scenario++) {
  create_row();description=(struct efs_file_handle){.ino=42};
  assert(!efs_open_flock_call(42,EFS_FLOCK_EX|EFS_FLOCK_NB,500,&description));
  pthread_mutex_lock(&edge);assert(!efs_open_release_pending(42));pthread_mutex_unlock(&edge);
  assert(row->waits->held&&!row->waits->pending&&!g_open_wait_nodes);
  int before=raw_unlocks;
  if(scenario==0)g_open_wait_nodes=EFS_OPID_REPLY_CACHE; /* controlled row-cap seam */
  if(scenario==1)expired=1;
  if(scenario==2){unlock_known=0;unlock_rc=EFS_ERR_BUSY;}
  if(scenario==3){unlock_known=0;unlock_rc=EFS_ERR_AGAIN;}
  int rc=efs_open_flock_call(42,EFS_FLOCK_UN,500,&description);
  assert(rc==(scenario==3?EFS_ERR_AGAIN:EFS_ERR_BUSY));
  assert(raw_unlocks-before==(scenario>=2));
  assert(row->waits->held&&row->waits->release_after&&row->wait_pending==1);
  uint64_t seq=row->waits->request.q.id.seq;
  if(scenario>=2)assert(row->waits->request.attempted&&!row->waits->request.complete&&g_open_wait_nodes==1);
  printf("case=%d rc=%d sends=%d release_retained=1\n",scenario,rc,raw_unlocks-before);
  if(scenario==0)g_open_wait_nodes=0;
  expired=0;unlock_known=1;unlock_rc=EFS_OK;
  pthread_mutex_lock(&edge);
  assert(!efs_open_release_pending(42)&&!row->wait_count&&!g_open_wait_nodes);
  /* Transport retry of an unknown request retains its sequence. */
  if(scenario>=2)assert(g_client.opid_next==seq+1&&last_unlock_seq==seq);
  int leased=0;assert(efs_close_note(42,&leased)&&leased);assert(!efs_open_release_pending(42)&&!row);
  pthread_mutex_unlock(&edge);
 }
 puts("PASS: row cap/deadline are unsent; unknown BUSY/AGAIN retain release and identity until explicit later drain");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-unlock-refusal-') as tmp:
 p=pathlib.Path(tmp);src=p/'test.c';exe=p/'test';src.write_text(code)
 cmd=['cc','-std=gnu11','-D_GNU_SOURCE','-Wall','-Wextra','-Werror','-pthread','-I'+str(ROOT/'include'),'-I'+str(ROOT/'src/client'),str(src),str(ROOT/'src/sim/opid.c'),'-o',str(exe)]
 subprocess.run(cmd,check=True,timeout=30)
 result=subprocess.run([str(exe)],capture_output=True,text=True,timeout=5)
 print(result.stdout,end='');print(result.stderr,end='',file=sys.stderr)
 print(json.dumps({'source':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'generated_sha256':hashlib.sha256(code.encode()).hexdigest(),'binary_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),'exit':result.returncode,'scope':'controlled seams; no natural attribution'}))
 sys.exit(result.returncode)
