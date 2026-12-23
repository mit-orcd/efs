import csv,sys,glob,re
d=sys.argv[1]
for f in sorted(glob.glob(f'{d}/sample-*.csv')):
    rows=[r for r in csv.reader(open(f)) if len(r)>=3 and r[0][:1].isdigit()]
    j0=float(sys.argv[2])  # journal-empty time for this member
    pre=[r for r in rows if float(r[0])<=j0+0.5]
    post=[r for r in rows if float(r[0])>j0+0.5]
    if not pre or not post: print(f, 'no coverage'); continue
    a=pre[-1]; b=post[-1]
    chg=[(round(float(r[0])-j0,1),int(r[1])) for r in post if r[1]!=a[1]]
    print(f.split('/')[-1], 'inodes_at_j0', a[1], 'final', b[1], 'residual_inodes', int(a[1])-int(b[1]), 'residual_MiB', round((int(a[2])-int(b[2]))/2**20,1), 'last_change_at_s', chg[0][0] if chg else None)
