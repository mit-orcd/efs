"""Qualification-only bootstrap: preserve PID while awaiting the parent manifest."""
import os,sys,time
from pathlib import Path
manifest=Path(sys.argv[1]);deadline=time.monotonic()+30
while not manifest.exists():
    if time.monotonic()>deadline:raise RuntimeError('manifest admission timeout')
    time.sleep(.05)
os.execv(sys.executable,[sys.executable,str(Path(__file__).with_name('supervisor.py')),'--owned-unit',str(manifest)])
