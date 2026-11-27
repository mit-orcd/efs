/* Private archive only: one process-wide observer, shared by all instrumented TUs. */
#ifndef EFS_GHH_H
#define EFS_GHH_H
#include <stdint.h>
#include <stddef.h>
#include <pthread.h>
struct ghh_scope { uint64_t id, previous; const int *result; };
enum { GHH_CREATE=1, GHH_WRITE=2, GHH_FSYNC=3, GHH_CLOSE=4,
       GHH_ADMIT=5, GHH_PUT=6, GHH_PUBLISH=7, GHH_SETTLE=8,
       GHH_JOB=9, GHH_ENQUEUE=10, GHH_STATUS=11, GHH_BACKGROUND_PUBLISH=12, GHH_SERVER=50 };
uint64_t ghh_current(void);
void ghh_suppress(int delta);
int ghh_observe_raw(void);
void ghh_dependency(uint64_t waiter);
void ghh_depends_on(uint64_t owner);
struct ghh_scope ghh_begin(unsigned kind, uint64_t ino, uint64_t parent);
void ghh_end(struct ghh_scope *s, int rc);
void ghh_cleanup(struct ghh_scope *s);
uint64_t ghh_file(uint64_t export_id, uint64_t ino, uint64_t generation,
              const unsigned char *uuid, uint64_t epoch, uint64_t seq);
void ghh_outcome(uint64_t binding,unsigned phase,int confirmed,int rc);
void ghh_entry(unsigned kind,uint64_t group,uint64_t index,uint64_t term,uint64_t tag,int rc);
uint64_t ghh_send(int fd,unsigned type,const void *p,size_t n,const void *q,size_t m);
void ghh_sent(uint64_t id,int rc);
struct ghh_scope ghh_receive(int fd,unsigned type,const void *p,size_t n);
uint64_t ghh_reply_wait(int fd);
uint64_t ghh_wait(unsigned kind,uint64_t target);
void ghh_waited(uint64_t id,int rc);
int ghh_cond_wait(pthread_cond_t *c,pthread_mutex_t *m,uint64_t target);
#define GHH_AUTO(name, expression) struct ghh_scope name __attribute__((cleanup(ghh_cleanup))) = (expression)
#endif
