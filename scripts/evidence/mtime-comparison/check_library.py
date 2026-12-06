"""Verify the exact private libfuse mapping whenever an owned test mount starts."""
import json
from pathlib import Path


def install(daemons, source, receipt, version):
    real_mount = daemons.Mount
    library = str(source/'deps/libfuse/lib'/f'libfuse3.so.{version}')
    receipt=Path(receipt)

    class CheckedMount(real_mount):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            try:
                proc=Path('/proc')/str(self.p.pid)
                start=int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
                maps=[line for line in (proc/'maps').read_text().splitlines() if '/libfuse3.so' in line]
                assert maps and all(line.split()[-1]==library for line in maps), maps
                assert start==int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])
                with receipt.open('a') as stream:
                    stream.write(json.dumps(dict(pid=self.p.pid,start_ticks=start,mount=str(self.path),
                                                path=library,maps=maps))+'\n')
            except BaseException:
                self.close()
                raise

    daemons.Mount=CheckedMount
