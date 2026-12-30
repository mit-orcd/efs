"""write.c's publication units, for the tests that compile them."""


def block(s):
    a = s.index('/* ---- W77 · atomic publication units (client_internal.h)')
    return s[a:s.index('/* Append admission has no fallible', a)]


def gate(s):
    """The declarations that precede the REPORT code: the carried and held unit rows, then the gate."""
    r = s.index('/* A unit the REPORT carries whole. */')
    rows = s[r:s.index('static int report_units_shape(', r)]
    a = s.index('/* While up, unit_begin refuses')
    end = 'static __thread __attribute__((unused)) int t_shape_capped; /* K190 piece C: the last shape held a whole file for the cap */\n'
    # These tracker fixtures have no uploads in flight.
    windows = r'''
static int put_win_open_in(efs_ino_t ino, uint32_t lo, uint32_t hi)
{ (void)ino; (void)lo; (void)hi; return 0; }
static uint64_t put_win_mark(void) { return 0; }
static int put_win_wait_ci_mark(efs_ino_t ino, uint32_t ci, uint64_t mark, unsigned ms)
{ (void)ino; (void)ci; (void)mark; (void)ms; abort(); }
'''
    return rows + s[a:s.index(end, a) + len(end)] + windows
