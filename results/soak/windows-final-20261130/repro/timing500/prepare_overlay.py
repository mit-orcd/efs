"""Generate a test-only overlay from a pinned git archive; no product edits."""
from pathlib import Path
import hashlib,json,sys,tarfile
b=Path(__file__).resolve().parent;archive=Path(sys.argv[1]);out=b/'overlay';out.mkdir(exist_ok=True)
with tarfile.open(archive) as t:
 files={name:t.extractfile('tests/posix/'+name).read() for name in ['posix_persist.py','posix_suite.py']}
needle=b'if __name__ == "__main__":\n    sys.exit(main())'
replacement=b'if __name__ == "__main__":\n    if os.environ.get("EFS_500_TIMING_DIR"):\n        from timing500 import install\n        install(globals())\n    sys.exit(main())'
assert files['posix_persist.py'].count(needle)==1
(out/'posix_persist.py').write_bytes(files['posix_persist.py'].replace(needle,replacement))
(out/'posix_suite.py').write_bytes(files['posix_suite.py'])
(out/'timing500.py').write_bytes((b/'timing500.py').read_bytes())
manifest={'archive':str(archive.resolve()),'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'source':'4e655404b7bf6dfbb5232ffec5fb2ea165b9d03d','original_sha256':{n:hashlib.sha256(v).hexdigest() for n,v in files.items()},'overlay_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir() if p.is_file()},'scope':'test-only entry hook; original TESTS/500count/64B/buffering/fsync/timeout/lifecycle remain; helper selectedprepareworker only'}
(b/'overlay-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');print(json.dumps(manifest))
