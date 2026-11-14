"""K136: compare three-way KV dumps (dump-n1..3.txt in the directory argument): per member the class of keys
only in one and the value hash differences against n3."""
import sys,collections
d=sys.argv[1]
def load(n):
    hdr=[];m={}
    for l in open(f'{d}/dump-n{n}.txt'):
        if l.startswith('#'): hdr.append(l.strip()); continue
        p=l.split(); m[p[0]]=(p[1],p[2])
    return hdr,m
def cls(k):
    b=bytes.fromhex(k); return (b[0]<<8|b[1], b[2])
H={};M={}
for n in (1,2,3): H[n],M[n]=load(n)
for n in (1,2,3): print(n,[h[2:60] for h in H[n]],len(M[n]))
for a,b in ((3,2),(3,1)):
    A,B=M[a],M[b]
    oa=set(A)-set(B); ob=set(B)-set(A); df=[k for k in set(A)&set(B) if A[k]!=B[k]]
    print(f'n{a} vs n{b}: only{a}={len(oa)} only{b}={len(ob)} valdiff={len(df)}',dict(collections.Counter(cls(k)[1] for k in oa)),dict(collections.Counter(cls(k)[1] for k in ob)),dict(collections.Counter(cls(k)[1] for k in df)))
