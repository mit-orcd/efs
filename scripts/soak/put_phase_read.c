/* Standalone native atomic reader. Build independently of the product:
 * cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o work/put-phase-read
 * Invoked by put_phase_snapshot.py with an inherited read-only file descriptor.
 * No writer/process signaling, no loops waiting for a coherent row. */
#include "put_phase_snapshot.h"
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
static uint64_t clock_ns(void)
{
    struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;
    return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;
}
int main(int argc,char **argv)
{
    if(argc!=3)return 2;
    char *end;long fd=strtol(argv[1],&end,10);if(*end || fd<0 || fd>2147483647)return 2;
    uint64_t pid=strtoull(argv[2],&end,10);if(*end || !pid)return 2;
    struct stat st;if(fstat((int)fd,&st) || !S_ISREG(st.st_mode) || st.st_size!=(off_t)sizeof(struct pp_file))return 2;
    const struct pp_file *src=mmap(NULL,sizeof(*src),PROT_READ,MAP_SHARED,(int)fd,0);
    if(src==MAP_FAILED)return 2;
    uint64_t start=clock_ns();struct pp_snapshot out;
    int rc=pp_snapshot_read(src,pid,&out);uint64_t finish=clock_ns();
    munmap((void *)src,sizeof(*src));if(rc || !start || !finish)return 2;
    /* Fixed numeric schema: <4KiB even with every value UINT64_MAX. All output
     * is on this independent reader, never the operation path. */
    printf("{\"pid\":%llu,\"producer_start_ns\":%llu,\"flags\":%llu,\"claimed_rows\":%llu,\"skipped_rows\":%llu,\"invalid_rows\":%llu,\"read_attempts\":%llu,\"scan_start_ns\":%llu,\"scan_end_ns\":%llu,\"metrics\":[",
           (unsigned long long)out.pid,(unsigned long long)out.start_ns,(unsigned long long)out.flags,
           (unsigned long long)out.claimed,(unsigned long long)out.skipped,(unsigned long long)out.invalid,
           (unsigned long long)out.attempts,(unsigned long long)start,(unsigned long long)finish);
    for(unsigned i=0;i<PP_PHASES;i++) {
        printf("%s[",i?",":"");
        for(unsigned n=0;n<PP_METRICS;n++)printf("%s%llu",n?",":"",(unsigned long long)out.phase[i][n]);
        printf("]");
    }
    puts("]}");return ferror(stdout)?2:0;
}
