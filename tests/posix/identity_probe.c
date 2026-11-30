#include <stdio.h>
#include <unistd.h>
int main(void) { printf("%ld %ld %ld %ld\n", (long)getuid(), (long)geteuid(), (long)getgid(), (long)getegid()); return 0; }
