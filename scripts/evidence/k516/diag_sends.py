# client diag, never committed: one line per PUT fragment sent (K516: is the third sent twice?)
p='src/client/write.c'; s=open(p).read(); a='        pending[i] = 1;\n'
assert s.count(a)==1
open(p,'w').write(s.replace(a,a+'        if (getenv("K516_SENDS")) fprintf(stderr, "k516send ino=%llu ci=%u fi=%d node=%u gen=%llx\\n", (unsigned long long)ino, chunk_index, i, (unsigned)nodes[i], (unsigned long long)ticket->object);\n'))
