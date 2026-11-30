"""Throwaway build only: the background flusher never picks chunk 3 of any file. Run from the root of a copy of the
tree, then make. (Measured: another path still stores that chunk, about 100 chunks later.)"""
from pathlib import Path
p = Path('src/client/write.c')
s = p.read_text()
a = '                        if (!e->dirty || !e->data || !e->have_base ||\n                            e->reclaim_claimed)\n                            continue;\n'
assert s.count(a) == 1, s.count(a)
p.write_text(s.replace(a, a + '                        if (e->ci == 3)\n                            continue;\n'))
print('skip_chunk3 applied')
