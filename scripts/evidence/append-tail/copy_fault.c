/* Qualification-only LD_PRELOAD shim. An owned one-shot marker injects a
 * positive short copy or ENOMEM at the real libfuse copy boundary. */
#define _GNU_SOURCE
#define FUSE_USE_VERSION 35
#include <fuse3/fuse_lowlevel.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
static ssize_t (*real_copy)(struct fuse_bufvec *,struct fuse_bufvec *,enum fuse_buf_copy_flags);
static pthread_once_t once=PTHREAD_ONCE_INIT;
static void resolve(void){*(void **)(&real_copy)=dlsym(RTLD_NEXT,"fuse_buf_copy");}
ssize_t fuse_buf_copy(struct fuse_bufvec *dst,struct fuse_bufvec *src,enum fuse_buf_copy_flags flags)
{
 pthread_once(&once,resolve);
 if(!real_copy)return -EIO;
 const char *path=getenv("EFS_QUALIFY_COPY_MARKER");
 if(path&&dst->count==1&&dst->buf[0].size==32){
  int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
  if(fd>=0){char mode=0;ssize_t n=read(fd,&mode,1);close(fd);
   if(n==1&&unlink(path)==0){
    if(mode=='E'){dprintf(2,"qualify-copy refusal=-ENOMEM requested=32\n");return -ENOMEM;}
    if(mode=='S'){dst->buf[0].size=16;ssize_t rc=real_copy(dst,src,flags);dprintf(2,"qualify-copy short requested=32 copied=%zd\n",rc);return rc;}
    return -EINVAL;
   }
  }
 }
 return real_copy(dst,src,flags);
}
