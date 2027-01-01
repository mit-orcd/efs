#!/usr/bin/env python3
"""K665: when a new chunk takes a way of a full two-way bucket, a body already read goes before a read-ahead body that
still waits for its reader, as in rdcache_steal_body(). Uses the cache model of tests/test_rdcache_steal.py."""
from pathlib import Path

here = Path(__file__).resolve().parent
text = (here / "test_rdcache_steal.py").read_text()

def sub(a, b):
    global text
    assert text.count(a) == 1, a
    text = text.replace(a, b)

sub("function('int efs_rdcache_copy('))",
    "function('int efs_rdcache_copy(') +\n"
    "        'static uint8_t *rdcache_steal_body(uint32_t len);\\n' +\n"
    "        acquire_definition() + function('static int rdcache_claim('))")

text = text.replace('code = (cache', 'def acquire_definition():\n    a = s.rindex("static int rdcache_acquire(")\n    return s[a:s.index("\\n}\\n", a) + 3]\n\ncode = (cache', 1)

main = r'''
static uint32_t same[3];
static void find_same(void)
{
    unsigned n = 0;
    uint32_t slot = rdcache_slot(47, 0);
    for (uint32_t ci = 0; n < 3; ci++)
        if (rdcache_slot(47, ci) == slot)
            same[n++] = ci;
}
/* way 0: read-ahead not yet read; way 1: a newer body that has been read. LRU alone takes way 0. */
static void prepare(void)
{
    drop_all();
    budget = 64;
    g_rdcache_steal_cursor = 0;
    ahead(47, same[0]);
    put(47, same[1]);
    assert(held(same[0]) && held(same[1]));
}
static int fails;
static void check(const char *name, int ok)
{
    printf("K665 %-52s %s\n", name, ok ? "ok" : "FAIL");
    if (!ok) fails++;
}
int main(void)
{
    find_same();
    uint8_t *dst = malloc(LEN);
    uint64_t published = 0;
    assert(dst);

    prepare();
    ahead(47, same[2]);
    check("read-ahead store keeps the unread body", held(same[0]) && !held(same[1]) && held(same[2]));

    prepare();
    check("demand acquires a way", rdcache_acquire(47, same[2], dst, LEN, &published) == 1);
    check("demand keeps the unread body of the bucket", held(same[0]) && !held(same[1]));

    prepare();
    check("claim takes a way", rdcache_claim(47, same[2], 7) == 1);
    check("claim keeps the unread body of the bucket", held(same[0]) && !held(same[1]));

    /* Only unread bodies: the oldest still goes, or nothing new is cached. */
    drop_all();
    ahead(47, same[0]);
    ahead(47, same[1]);
    ahead(47, same[2]);
    check("only unread bodies: oldest replaced", !held(same[0]) && held(same[1]) && held(same[2]));

    /* Protection ends after 1,024 updates of the cache clock. */
    prepare();
    g_rdcache.tick += 1024;
    ahead(47, same[2]);
    check("unread body after 1,024 ticks is replaced", !held(same[0]) && held(same[1]) && held(same[2]));

    /* Pinned and pending ways are never taken. */
    prepare();
    struct rdcache_ent *p = rdcache_find(rdcache_slot(47, same[1]), 47, same[1]);
    p->pins = 1;
    ahead(47, same[2]);
    check("pinned body stays", held(same[1]) && held(same[2]) && !held(same[0]));
    p = rdcache_find(rdcache_slot(47, same[1]), 47, same[1]);
    if (p) p->pins = 0;

    drop_all();
    check("no buffer left", live == 0);
    free(dst);
    printf("K665 %s\n", fails ? "FAIL" : "PASS");
    return fails ? 1 : 0;
}
'''
a = text.index("int main(void)")
b = text.index("'''\n\nwith tempfile.TemporaryDirectory", a)
text = text[:a] + main + text[b:]
sub("    subprocess.run(wrap() + [str(exe)], check=True)",
    "    raise SystemExit(subprocess.run(wrap() + [str(exe)]).returncode)")
text = text.replace("static uint64_t rdcache_map_gen(efs_ino_t ino, uint32_t ci)",
                    "static int get_wait_budget(pthread_cond_t *cv, pthread_mutex_t *mu) { (void)cv; (void)mu; return 0; }\n"
                    "static uint64_t rdcache_map_gen(efs_ino_t ino, uint32_t ci)", 1)
exec(compile(text, str(here / "test_rdcache_steal.py"), "exec"))

