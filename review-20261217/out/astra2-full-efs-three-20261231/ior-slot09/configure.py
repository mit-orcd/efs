"""Build a copy of the standard driver with pre-unmount RSS and optional cache limits."""
import argparse
import ast
from pathlib import Path

def render(src, tuned=False):
    at = '            yield proc.pid\n'
    env = '        m_env=env\n'
    if src.count(at) != 1 or src.count(env) != 1:
        raise ValueError('expected the standard ior-resume driver')
    src = src.replace(at,at+'''            raw = Path('/proc/%d/status' % proc.pid).read_text()
            high, = re.findall(r'^VmHWM:\\s*(\\d+) kB', raw, re.M)
            log(mount_name=name, peak_rss_MiB=round(int(high)/1024, 1))
''')
    if tuned:
        src = src.replace(env,'''        m_env=dict(env, EFS_DCACHE_BYTES='268435456',
                   EFS_DCACHE_HARD_BYTES='536870912', EFS_BUF_BUDGET_TRACE='1')
''')
    ast.parse(src,feature_version=(3,9))
    return src

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('destination',type=Path)
    p.add_argument('--tuned',action='store_true',help='use the 256 MiB soft and 512 MiB hard limits')
    a=p.parse_args()
    driver=render(a.source.read_text(),a.tuned)
    with a.destination.open('x') as f:
        f.write(driver)
