#!/usr/bin/env python3
"""Run the unchanged K129 test, retaining native logs before its usual cleanup."""
import os, runpy, shutil, sys
from pathlib import Path
root=Path(__file__).resolve().parents[3]
out=Path(sys.argv[1]);out.mkdir(exist_ok=False)
original=shutil.rmtree
def retain(path,*args,**kwargs):
 p=Path(path)
 if p.name.startswith('efs-k129-') and p.parent==Path(os.environ['TMPDIR']):
  for log in (p/'c').glob('*.log'):
   if log.is_file() and not log.is_symlink():shutil.copyfile(log,out/log.name)
 return original(path,*args,**kwargs)
shutil.rmtree=retain
runpy.run_path(str(root/'tests/test_k129_idle_appender.py'),run_name='__main__')
