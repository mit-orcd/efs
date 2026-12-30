"""K408. No kick or shutdown, one eviction pass at expiry."""
from k408_wait import function, root, run

src = (root / 'src/client/stage_evict.c').read_text()
loop = function(src, 'static void *stage_evict_main(')
run(src, r"""
static pthread_mutex_t g_evict_mu;
static pthread_cond_t g_evict_cv;
static int g_evict_stop, g_evict_kick;
""", """
static void exercise(void)
{
    expected = 1000;
""" + loop[loop.index('while (!g_evict_stop'):loop.index('if (g_evict_stop)')] + """
}
""", 1)
