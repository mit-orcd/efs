"""Make the exact disposable probe using this revision's adjacent evidence scripts."""
from pathlib import Path
import sys, hashlib

here=Path(__file__).resolve().parent
prior=here.parent/'ior-rpc-split'
if len(sys.argv)!=2:
    raise SystemExit('Usage: python3 -B compose_run.py DESTINATION')
dest=Path(sys.argv[1])
if not dest.is_dir() or (dest/'.git').exists():
    raise SystemExit('Use a fresh, unpacked source archive')
base=[prior/(f+'.py') for f in ('wire','client_probe','server_probe','tcpinfo')]
inside=[here/(f+'_probe.py') for f in ('submit','read','apply','commit')]
with (dest/'probe.py').open('xb') as f:
    f.write(b'\n\n'.join(s.read_bytes() for s in base+inside))
with (dest/'instrument.py').open('xb') as f:
    f.write((here.parent/'ior-session-lock/instrument.py').read_bytes())
for name in ('instrument.py','probe.py'):
    print(hashlib.sha256((dest/name).read_bytes()).hexdigest(),name)
