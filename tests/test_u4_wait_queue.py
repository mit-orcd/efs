#!/usr/bin/env python3
"""Actual hosted WAIT queue ownership; wire/cancellation contract excluded."""
from pathlib import Path
import os,subprocess,sys,tempfile
root=Path(__file__).resolve().parents[1]
def run(out):
 # The witness bounds its run at 5 s itself; a second 5 s here also timed the compile.
 subprocess.run([sys.executable,str(root/'scripts/evidence/u4/wait_queue_witness.py'),str(out)],check=True)
if __name__=='__main__':
 if os.environ.get('EFS_U4_RAW_DIR'):run(Path(os.environ['EFS_U4_RAW_DIR']))
 else:
  with tempfile.TemporaryDirectory(prefix='efs-u4-wait-queue-') as d:run(Path(d)/'raw')
