"""Native descriptor lifecycle and independent identity negative controls."""
import json,os,subprocess,tempfile,unittest
from pathlib import Path
from discriminator import classify_bound,instrument_main
HERE=Path(__file__).resolve().parent
class CaptureTests(unittest.TestCase):
 def test_native(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);src=root/'capture.c';exe=root/'capture'
   src.write_text('#define EFS_ENOMEM_DIAGNOSTIC_IMPLEMENTATION\n#include "capture.h"\nint main(void){if(enomem_capture_start())return 125;struct enomem_context c;enomem_begin(&c,7);enomem_pressure(3,42,-2);enomem_end(&c,-ENOMEM);return enomem_capture_finish()?125:0;}')
   subprocess.run(['cc','-Wall','-Wextra','-Werror','-pthread','-I'+str(HERE),'-DENOMEM_BUILD_ID="'+('b'*64)+'"','-DENOMEM_SOURCE_ID="'+('c'*64)+'"',str(src),'-o',str(exe)],check=True,timeout=15)
   dest=root/'capture.jsonl';fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
   env=dict(os.environ,EFS_CAPTURE_NONCE='a'*32,EFS_CAPTURE_PRODUCER='d'*32,EFS_CAPTURE_PROCESS_START='e'*64,EFS_CAPTURE_FD=str(fd))
   try:
    p=subprocess.Popen([str(exe)],env=env,pass_fds=(fd,));self.assertEqual(p.wait(timeout=5),0)
   finally:os.close(fd)
   expected=dict(nonce='a'*32,producer_instance='d'*32,build_digest='b'*64,source_digest='c'*64,process_start_digest='e'*64,pid=p.pid)
   text=dest.read_text();self.assertTrue(classify_bound(text,expected)['complete'])
   for key in expected:
    wrong=expected.copy();wrong[key]=0 if key=='pid' else 'f'*len(wrong[key])
    self.assertFalse(classify_bound(text,wrong)['complete'],key)
   self.assertFalse(classify_bound(text+text,expected)['complete'])
   self.assertFalse(classify_bound(text.replace('"schema":1','"schema":1,"schema":1'),expected)['complete'])
   self.assertFalse(classify_bound(' '*524289,expected)['complete'])
   self.assertEqual(subprocess.run([str(exe)],env={},timeout=5).returncode,125)
   fd=os.open(dest,os.O_WRONLY)
   try:
    env['EFS_CAPTURE_FD']=str(fd)
    self.assertEqual(subprocess.run([str(exe)],env=env,pass_fds=(fd,),timeout=5).returncode,125)
   finally:os.close(fd)
 def test_current_main(self):
  main=(HERE.parents[2]/'src/client/efs_fuse/main.c').read_text()
  generated=instrument_main(main)
  self.assertIn('efs_fuse_main_mt(fuse_argc, fuse_argv);\n    if (enomem_capture_finish())',generated)
  self.assertEqual(generated.count('if (enomem_capture_start())'),1)
  with self.assertRaises(ValueError):instrument_main(main.replace('int ret = efs_fuse_main_mt','int result = efs_fuse_main_mt'))
if __name__=='__main__':unittest.main()
