/* Diagnostic lifecycle only. Start before workers; finish after FUSE loop joins.
 * The supervisor supplies an exclusively created regular-file descriptor.
 * Foreground execution is required: a daemon fork invalidates producer PID.
 * Build ID is the immutable build-input manifest digest, not a circular hash of
 * the resulting binary; the supervisor separately pins the executable digest. */
#ifndef ENOMEM_CAPTURE_H
#define ENOMEM_CAPTURE_H
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <fcntl.h>
#include "terminal.h"
#ifndef ENOMEM_BUILD_ID
#error diagnostic build must bind ENOMEM_BUILD_ID
#endif
#ifndef ENOMEM_SOURCE_ID
#error diagnostic build must bind ENOMEM_SOURCE_ID
#endif
static FILE *capture_out;
static pid_t capture_pid;
static char capture_nonce[33],capture_producer[33],capture_start[65];
static int capture_hex(const char *s,size_t n)
{
    if(!s || strlen(s)!=n)return 0;
    for(size_t i=0;i<n;i++)if(!((s[i]>='0'&&s[i]<='9')||(s[i]>='a'&&s[i]<='f')))return 0;
    return 1;
}
static int enomem_capture_start(void)
{
    const char *nonce=getenv("EFS_CAPTURE_NONCE"),*producer=getenv("EFS_CAPTURE_PRODUCER");
    const char *start=getenv("EFS_CAPTURE_PROCESS_START");
    const char *descriptor=getenv("EFS_CAPTURE_FD");
    if(capture_out || !capture_hex(nonce,32) || !capture_hex(producer,32) ||
       !capture_hex(start,64) || !capture_hex(ENOMEM_SOURCE_ID,64) || !capture_hex(ENOMEM_BUILD_ID,64) || !descriptor || !*descriptor)return -1;
    char *end;long fd=strtol(descriptor,&end,10);
    if(*end || fd<3 || fd>1048576)return -1;
    struct stat st;
    int flags=fcntl((int)fd,F_GETFL);
    if(flags<0 || (flags&O_ACCMODE)!=O_WRONLY || fstat((int)fd,&st) ||
       !S_ISREG(st.st_mode) || st.st_uid!=geteuid() || st.st_nlink!=1 ||
       (st.st_mode&0777)!=0600 || st.st_size!=0)return -1;
    int copy=fcntl((int)fd,F_DUPFD_CLOEXEC,3);
    if(copy<0)return -1;
    capture_out=fdopen(copy,"w");
    if(!capture_out){close(copy);return -1;}
    close((int)fd); /* descriptor ownership transfers to this collector */
    memcpy(capture_nonce,nonce,33);memcpy(capture_producer,producer,33);
    memcpy(capture_start,start,65);capture_pid=getpid();return 0;
}
static int enomem_capture_finish(void)
{
    if(!capture_out || getpid()!=capture_pid)return -1;
    fprintf(capture_out,"{\"type\":\"producer\",\"schema\":1,\"nonce\":\"%s\",\"producer_instance\":\"%s\",\"build_digest\":\"%s\",\"source_digest\":\"%s\",\"process_start_digest\":\"%s\",\"pid\":%ld}\n",
            capture_nonce,capture_producer,ENOMEM_BUILD_ID,ENOMEM_SOURCE_ID,capture_start,(long)capture_pid);
    enomem_dump(capture_out,1);
    int failed=ferror(capture_out);failed|=fclose(capture_out)!=0;capture_out=NULL;
    return failed?-1:0;
}
#endif
