"""K408. One reporting interval, before rendering or sink I/O."""
from k408_wait import function, root, run

src = (root / 'src/common/metrics.c').read_text()
loop = function(src, 'static void *report_main(')
run(src, r"""
static pthread_mutex_t report_mu;
static pthread_cond_t report_cv;
""", """
static void exercise(void)
{
    expected = 1000;
""" + loop[loop.index('struct timespec t;'):loop.index('pthread_mutex_unlock(&report_mu)')] + """
}
""", 1)
