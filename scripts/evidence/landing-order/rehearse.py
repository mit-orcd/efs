#!/usr/bin/env python3
"""Rehearse landing several branches in one order. Merges only in a throwaway worktree; no branch is changed.

Usage: rehearse.py HEADS DEVEL_SHA OUTDIR   (HEADS: lines "item branch sha", in landing order)
Prints, per head, its own conflicts with DEVEL, then the chain: conflicts per step ("num" = the two sides differ only
in numbers or comments). A conflicted step is redone with -X theirs, so everything after the first conflict is
approximate (counts and version numbers most of all). OUTDIR/r.json also has, per pair of heads, the files that
conflict and the src/include functions both change."""
import subprocess, re, json, collections, sys, tempfile, atexit
HEADS, DEV, S = sys.argv[1:4]
W = tempfile.mkdtemp(prefix='efs-land-') + '/wt'
subprocess.run(['git', 'worktree', 'add', '-q', '--detach', W, DEV], check=True)
atexit.register(lambda: subprocess.run(['git', 'worktree', 'remove', '--force', W]))
def g(*a, ok=True):
    r=subprocess.run(['git','-C',W,*a],capture_output=True,text=True,errors='replace')
    if ok and r.returncode: raise SystemExit(f'git {a}: {r.stderr}')
    return r
heads=[l.split() for l in open(HEADS)]
def kind(f):
    if f in ('tests/sanitizer_check.sh','tests/sanitizer_run.py','tests/budgets.tsv'): return 'list'
    if f=='Makefile': return 'Makefile'
    if re.match(r'(src|include)/',f): return 'CODE'
    if f.startswith(('tests/','scripts/')): return 'test'
    if f.startswith('docs/how-it-works/') or f in('docs/settings.md',): return 'generated/how-it-works'
    return 'docs'
def confs(a,b):
    r=g('merge-tree','--write-tree','--name-only','--no-messages',a,b,ok=False)
    out=r.stdout.split('\n')
    return out[0], [x for x in out[1:] if x] if r.returncode==1 else []
def show(t,f):
    return g('show',f'{t}:{f}',ok=False).stdout
def lists(t):
    s=show(t,'tests/sanitizer_check.sh'); n={}
    for m in ('asan','tsan'):
        i=s.index(f'default_list_{m}()'); j=s.index('\nLEOF',i)
        body=s[i:j].split("LEOF'\n",1)[1]
        n[m]=sum(1 for l in body.split('\n') if l and not l.startswith('#') and '|' in l)
    e=re.search(r"EXPECTED = \{'asan': (\d+), 'tsan': (\d+)\}",show(t,'tests/sanitizer_run.py'))
    return (n['asan'],int(e[1]),n['tsan'],int(e[2])) if e else (n['asan'],None,n['tsan'],None)
def proto(t):
    m=re.search(r'#define EFS_PROTOCOL_VERSION (\d+)',show(t,'include/efs/protocol.h'))
    return int(m[1]) if m else None
def funcs(text):
    L=text.split('\n'); out=[]; i=0
    while i<len(L):
        l=L[i]
        m=re.match(r'^(?:struct|enum|union)\s+(\w+)\s*\{',l)
        if not m and re.match(r'^[A-Za-z_]',l) and '(' in l and not l.startswith(('typedef','#')):
            h=l; j=i
            while '{' not in h and ';' not in h and j+1<len(L): j+=1; h+=' '+L[j]
            if '{' in h and ';' not in h.split('{')[0]:
                m=re.search(r'(\w+)\s*\(',h)
        if m:
            j=i
            while j<len(L) and not L[j].startswith('}') and not (j==i and L[j].rstrip().endswith('}')): j+=1
            out.append((i+1,j+1,m[1])); i=j+1; continue
        i+=1
    return out
def touched(t,base=DEV):
    res=collections.defaultdict(set)
    d=g('diff','-U0',base,t,'--','src','include').stdout
    f=None
    for l in d.split('\n'):
        if l.startswith('+++ '): f=l[6:] if l!='+++ /dev/null' else None; fn=funcs(show(t,f)) if f else []
        elif l.startswith('@@') and f:
            m=re.search(r'\+(\d+)(?:,(\d+))?',l); a=int(m[1]); n=int(m[2] or 1)
            for x in range(a,a+max(n,1)):
                res[f].add(next((nm for s,e,nm in fn if s<=x<=e),'(file scope)'))
    return res
info={}
for name,br,sha in heads:
    tree,c=confs(DEV,sha)
    if c:
        g('checkout','-q','--detach',DEV)
        g('merge','--no-commit','--no-ff','-X','theirs',sha,ok=False)
        left=g('diff','--name-only','--diff-filter=U').stdout.split()
        for f in left: g('checkout','--theirs','--',f,ok=False); g('add','-A','--',f,ok=False)
        tree=g('write-tree').stdout.strip(); g('merge','--abort',ok=False); g('reset','-q','--hard',DEV)
    R=g('commit-tree',tree,'-p',DEV,'-p',sha,'-m','r '+name).stdout.strip()
    t=touched(R)
    info[name]=dict(br=br,sha=sha,R=R,solo=c,files=sorted(g('diff','--name-only',DEV,R).stdout.split()),
                    touched={k:sorted(v) for k,v in t.items()},proto=proto(R),lists=lists(R))
    print(name,sha,'proto',proto(R),'lists',lists(R),'files',len(info[name]['files']),'src',len(t),'SOLO:',' '.join(f'{kind(f)}:{f}' for f in c))
print('devel proto',proto(DEV),'lists',lists(DEV))
pairs=[]
N=list(info)
for i,a in enumerate(N):
    for b in N[i+1:]:
        _,c=confs(info[a]['R'],info[b]['R'])
        sf=sorted(set(info[a]['touched'])&set(info[b]['touched']))
        fn={f:sorted(set(info[a]['touched'][f])&set(info[b]['touched'][f])) for f in sf}
        pairs.append(dict(a=a,b=b,conf=c,src=sf,fn={k:v for k,v in fn.items() if v}))
# chain in Mike's order
print('--- chain')
g('checkout','-q','--detach',DEV)
chain=[]
for name in N:
    before=g('rev-parse','HEAD').stdout.strip()
    if g('merge-base','--is-ancestor',info[name]['sha'],'HEAD',ok=False).returncode==0:
        print(name,'already in'); chain.append(dict(n=name,already=True)); continue
    r=g('merge','--no-ff','--no-edit',info[name]['sha'],ok=False); c=[]; nums={}
    if r.returncode:
        c=g('diff','--name-only','--diff-filter=U').stdout.split()
        nums={}
        for f in c:
            try: t=open(W+'/'+f,errors='replace').read()
            except OSError: nums[f]=False; continue
            hs=re.findall(r'^<<<<<<<[^\n]*\n(.*?)^=======\n(.*?)^>>>>>>>',t,re.M|re.S)
            strip=lambda x: re.sub(r'\d+','#',re.sub(r'/\*.*?(\*/|$)|#.*$','',x,flags=re.M)).split()
            nums[f]=bool(hs) and all(strip(a)==strip(b) for a,b in hs)
        g('merge','--abort')
        r=g('merge','--no-ff','--no-edit','-X','theirs',info[name]['sha'],ok=False)
        if r.returncode:
            for f in g('diff','--name-only','--diff-filter=U').stdout.split():
                if g('checkout','--theirs','--',f,ok=False).returncode: g('rm','-q','--',f,ok=False)
                else: g('add','--',f)
            g('commit','-q','--no-edit')
    L=lists('HEAD'); P=proto('HEAD')
    chain.append(dict(n=name,conf=c,nums=[f for f in c if nums.get(f)],lists=L,proto=P))
    print(name,'proto',P,'lists',L,' '.join(f"{'num' if nums.get(f) else kind(f)}:{f}" for f in c))
json.dump(dict(info=info,pairs=pairs,chain=chain,head=g('rev-parse','HEAD').stdout.strip()),open(S+'/r.json','w'),indent=1)
