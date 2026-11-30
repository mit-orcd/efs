/* Measurement only: LD_PRELOAD turns the 1 ms pause of efs_kv_lsm_scan_yield
 * (every usleep(1000)) into sched_yield(), to size that change before making it.
 * gcc -O2 -shared -fPIC noyield.c -o noyield.so */
#include <sched.h>
#include <time.h>
#include <unistd.h>
int usleep(useconds_t us)
{
    if (us == 1000) { sched_yield(); return 0; }
    struct timespec t = { us / 1000000, (long)(us % 1000000) * 1000 };
    return nanosleep(&t, 0);
}
