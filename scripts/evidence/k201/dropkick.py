"""Throwaway build only: drop the first flush kick of chunks 3 and 7 in each process, the lost kick that
tests/test_k201_mounted.py must survive. Run from the root of a copy of the tree, then make."""
from pathlib import Path
p = Path('src/client/write.c')
s = p.read_text()
guard = '{ static int n3, n7; if (!((ci == 3 && !__atomic_exchange_n(&n3, 1, 0)) || (ci == 7 && !__atomic_exchange_n(&n7, 1, 0)))) dcache_kick_complete(); }'
a = '    dcache_kick_complete();\n    return 0;\n'
assert s.count(a) == 2, s.count(a)
p.write_text(s.replace(a, '    ' + guard + '\n    return 0;\n'))
print('dropkick applied')
