import sys,re,glob,collections,subprocess
binary=sys.argv[1]; cache={}
def name(a):
    if a not in cache:
        cache[a]=subprocess.run(['addr2line','-f','-e',binary,hex(int(a,16)-1)],capture_output=True,text=True).stdout.split('\n')[0]
    return cache[a]
for f in sorted(sys.argv[2:]):
    for l in open(f,errors='replace'):
        m=re.search(r'POOL member_idx=(\d+) peak_busy=(\d+) peak_held=(\d+) at_peak:(.*)',l)
        if m:
            c=collections.Counter(name(a) for a in m.group(4).split() if a!='(nil)')
            print(f.split('/')[-1],'member',int(m.group(1))+1,'peak_busy',m.group(2),'peak_held',m.group(3),dict(c.most_common()))
