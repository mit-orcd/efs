import subprocess,time,json
from pathlib import Path
R=Path(__file__).resolve().parent
time.sleep(20)
p=subprocess.run(["/usr/bin/python3",str(R/"measure_mtime.py"),str(R/"mount-a")],capture_output=True,text=True,timeout=90)
(R/"coverage.json").write_text(json.dumps({"purpose":"aggregateRPCprofile and mtime timing; notPOSIXgate","exit":p.returncode,"timing":json.loads(p.stdout),"stderr":p.stderr[-500:]}))
