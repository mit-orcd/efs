import copy,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from workload_result import summarize
class WorkloadResultTests(unittest.TestCase):
 def fixture(self,p):
  (p/'truncate.tsv').write_text('test\tresult\tdetail\ntruncate_big_o_trunc_honest\tPASS\tok\n')
  result=[]
  for w in range(4):
   rows=[]
   for seq in range(64):
    log=p/(str(w)+'-'+str(seq));log.write_text(json.dumps(dict(ok=True,deleted=True,written=262144)))
    rows.append(dict(log=str(log),exit=0,timeout=False))
   result.append({'worker':w,'rows':rows})
  result.append({'worker':None,'rows':[dict(exit=0,timeout=False)]});return result
 def test_success_and_semantic_failure_with_exit_zero(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p);self.assertTrue(summarize(r,p)['complete'])
   (p/'0-0').write_text(json.dumps(dict(ok=False,errno=12)))
   self.assertFalse(summarize(r,p)['complete'])
 def test_skipped_duplicate_or_missing_truncate_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p)
   for content in ('test\tresult\tdetail\ntruncate_big_o_trunc_honest\tSKIP\tmissing\n','test\tresult\tdetail\n','test\tresult\tdetail\ntruncate_big_o_trunc_honest\tPASS\tok\nother\tPASS\tok\n'):
    (p/'truncate.tsv').write_text(content);self.assertFalse(summarize(r,p)['complete'])
 def test_missing_worker_and_timeout_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p);self.assertFalse(summarize(r[:-1],p)['complete'])
   r[0]['rows'][0]['timeout']=True;self.assertFalse(summarize(r,p)['complete'])
 def test_worker_ids_require_exact_integer_types(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p)
   for value in ('0',False,0.0):
    bad=copy.deepcopy(r);bad[0]['worker']=value
    with self.subTest(value=value):self.assertFalse(summarize(bad,p)['complete'])
 def test_duplicate_json_keys_refused(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p)
   for event in ('{"ok":false,"ok":true,"deleted":true,"written":0}',
                 '{"ok":true,"deleted":false,"deleted":true,"written":0}',
                 '{"ok":true,"deleted":true,"written":-1,"written":0}'):
    (p/'0-0').write_text(event)
    with self.subTest(event=event):self.assertFalse(summarize(r,p)['complete'])
 def test_exact_tsv_column_count(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p)
   for tail in ('', '\tok\textra'):
    (p/'truncate.tsv').write_text('test\tresult\tdetail\ntruncate_big_o_trunc_honest\tPASS'+tail+'\n')
    with self.subTest(tail=tail):self.assertFalse(summarize(r,p)['complete'])
 def test_malformed_shapes_are_incomplete(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p)
   malformed=[None,1,{},'text',[None]*5]
   for rows in (None,1,{},'text',[None]*64,[[]]*64):
    bad=copy.deepcopy(r);bad[0]['rows']=rows;malformed.append(bad)
   for bad in malformed:
    with self.subTest(shape=repr(bad)[:80]):self.assertFalse(summarize(bad,p)['complete'])
   for event in ('null','true','7','[]','"text"','['*1100+'0'+']'*1100):
    (p/'0-0').write_text(event)
    with self.subTest(event=event[:40]):self.assertFalse(summarize(r,p)['complete'])
 def test_log_symlinks_and_fifos_refused_without_blocking(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);r=self.fixture(p)
   for name in ('0-0','truncate.tsv'):
    path=p/name;original=path.read_bytes();saved=p/(name+'.saved');saved.write_bytes(original)
    for kind in ('symlink','fifo'):
     path.unlink()
     if kind=='symlink':path.symlink_to(saved)
     else:os.mkfifo(path)
     code='import json,sys;from pathlib import Path;from workload_result import summarize;print(json.dumps(summarize(json.load(sys.stdin),Path(sys.argv[1]))))'
     command=[sys.executable]+(['-O'] if sys.flags.optimize else [])+['-c',code,str(p)]
     with self.subTest(name=name,kind=kind):
      reply=subprocess.run(command,input=json.dumps(r),text=True,capture_output=True,
                           cwd=Path(__file__).resolve().parent,timeout=3,check=True)
      self.assertFalse(json.loads(reply.stdout)['complete'])
    path.unlink();path.write_bytes(original)
if __name__=='__main__':unittest.main()
