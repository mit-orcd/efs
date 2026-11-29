/* Measurement control only: LD_PRELOAD makes the durability calls no-ops.
 * gcc -O2 -shared -fPIC nofsync.c -o nofsync.so */
#include <sys/types.h>
int sync_file_range(int fd, off_t o, off_t n, unsigned f)
{ (void)fd; (void)o; (void)n; (void)f; return 0; }
int fsync(int fd) { (void)fd; return 0; }
int fdatasync(int fd) { (void)fd; return 0; }
