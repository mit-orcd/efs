"""Prepare one replay in the current scratch parent. Does not launch a job."""
from pathlib import Path
import argparse
import re
import shutil

here=Path(__file__).resolve().parent
hosts=['fcstor007','fcstor008','fcstor005','fcstor003']
plans={
    'q01':'ref8 one16 one32 all0 all16 ref9',
    'q02':'one4 alt8 alt85 ref8',
    'q03':'alt857-q01 alt857-ready alt857-balance alt857-align alt857-combine alt758-q01',
    'q04':'alt857-q01 alt857-w192 alt857-w256 alt758-q01',
    'p05':'ref8 alt857',
}
def layout(tag,prefix):
    main='f01' if tag=='p05' else 'q01'
    run=dict(builds={},after=None,legs=[],placements={},writers={},settings={},
             reps=3,mixed=int(tag=='q04'),name=prefix+'-'+tag,build=prefix+'-'+main+'-build')
    for pair in plans[tag].split():
        spec,_,variant=pair.partition('-')
        for tr in ['rdma','tcp']:
            leg='128-'+tr+'-'+pair+('-ib' if tr=='tcp' else '')
            run['legs'].append(leg)
            if variant:
                run['builds'][leg]=prefix+'-'+variant+'-build'
            slots={}
            if spec.startswith('alt'):
                slots={'fcstor00'+n:9 for n in spec[3:]}
            run['placements'][leg]=slots
            run['writers'][leg]={h:int(spec[3:]) for h in hosts[:3]
                    if spec.startswith('all') or (spec.startswith('one') and h=='fcstor008')}
    return run

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('tag',choices=plans)
    p.add_argument('prefix',help='new short name beginning astra2-f3-')
    args=p.parse_args()
    if not re.fullmatch('astra2-f3-[a-z0-9-]{1,10}',args.prefix):
        p.error('invalid run prefix')
    run=layout(args.tag,args.prefix)
    dest=Path(run['name'])
    dest.mkdir(mode=0o700)
    for h in hosts:
        (dest/h).mkdir(mode=0o700)
        (dest/(h+'.steps')).touch(exist_ok=False)
    for name in ('config.py','device.py','server.py'):
        shutil.copyfile(here/name,dest/name)
    shutil.copyfile(here/('production.py' if args.tag=='p05' else 'driver.py'),dest/'driver.py')
    if run['mixed']:
        shutil.copyfile(here.parent/'ior-rpc-split/mixed.py',dest/'mixed.py')
    (dest/'settings.py').write_text(''.join(k+'='+repr(v)+'\n' for k,v in run.items()))
    print(dest)

if __name__=='__main__':
    main()
