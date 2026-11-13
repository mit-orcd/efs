import os,shutil,tempfile,sys
from pathlib import Path
r=Path('/tmp/efs-f4-oracle-20261113');dest=r/'raw/baseline-fixtures';dest.mkdir()
class Retain(tempfile.TemporaryDirectory):
 def cleanup(self):
  root=Path(self.name)
  if root.exists():
   for p in root.glob('*.log'):
    out=dest/root.name/p.name;out.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,out)
  super().cleanup()
tempfile.TemporaryDirectory=Retain
source=r/'src/tests/live/fragment_integrity.py';sys.path.insert(0,str(source.parent))
exec(compile((r/'baseline.py').read_bytes(),str(source),'exec'),dict(__name__='__main__',__file__=str(source)))
