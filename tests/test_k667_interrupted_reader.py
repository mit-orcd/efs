#!/usr/bin/env python3
"""K667: one in-order reader keeps its read-ahead while twenty random reads on the same open file come between each
of its reads. Uses the model of tests/test_k401_prefetch.py (k401-losses-20261224, "Named loss beside nine streams")."""
from pathlib import Path

here = Path(__file__).resolve().parent
text = (here / 'test_k401_prefetch.py').read_text()
a = text.index("int main(void){\n")
b = text.index("'''\nwith tempfile.TemporaryDirectory", a)
main = r'''static void k667_case(const char *name, unsigned first, uint64_t seed, int roaming){
 fresh(1u<<20);rng=seed;roam=roaming;unsigned long waited=0;
 for(unsigned i=0;i<64;i++){unsigned long before=demand;do_read(0,(uint64_t)(first+i)*CS,CS);if(demand>before)waited++;
  for(int k=0;k<20;k++)do_read(0,(4096+rnd((1u<<20)-8192))*CS,CS);}
 roam=0;
 printf("K667 %s: %lu of 64 in-order reads waited, %lu chunk fetches in all\n",name,waited,fetched);
 if(waited>3||fetched>1400)bad=1;
}
int main(void){
 pthread_mutex_init(&g_client.idx_mu,NULL);
 k667_case("from the start",0,401,0);
 k667_case("from the middle",2000,667,0);
 k667_case("from the middle, a thread per read",2000,668,1);
 random_reads("K667 random 128 KiB",1u<<20,CS,1,0);
 printf("K667 %s\n",bad?"FAIL":"PASS");
 return bad;
}
'''
text = text[:a] + main + text[b:]
exec(compile(text, str(here / 'test_k401_prefetch.py'), 'exec'), {'__file__': str(here / 'test_k401_prefetch.py'), '__name__': '__main__'})

