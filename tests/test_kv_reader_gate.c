/* A KVLSM2 MANIFEST carries reader requirements. This build implements
 * PACK_V2 and atomic symlink targets: it refuses capability 1 (the archived
 * packing format), unknown requirements and malformed headers rather
 * than misread them, keeps writing plain KVLSM1 until a requirement is
 * set, and keeps a set requirement across writes and reopen. */
#include "efs/kv.h"
#include "../src/kv/kv_lsm_internal.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/txn.h"
#include "efs/kv_snap.h"
#include <assert.h>
#include <ftw.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "test_tmpdir.h"
static void header(const char *dir,char out[128])
{
    char path[8192];snprintf(path,sizeof(path),"%s/MANIFEST",dir);
    FILE *f=fopen(path,"r");assert(f && fgets(out,128,f));assert(!fclose(f));
}
static unsigned long long fnv_bytes(unsigned long long h,const char *s,size_t n)
{
    for(size_t i=0;i<n;i++) h=(h^(unsigned char)s[i])*1099511628211ull;
    return h;
}
static void replace_header(const char *dir,const char *first)
{
    /* Keep the segment list, swap only the version line, and recompute the end line (K418: its hash covers the header). */
    char path[8192],body[65536],rows[65536];snprintf(path,sizeof(path),"%s/MANIFEST",dir);
    FILE *f=fopen(path,"r");assert(f);
    char line[128];assert(fgets(line,sizeof(line),f));
    size_t n=fread(body,1,sizeof(body),f);assert(!fclose(f));
    size_t m=0;unsigned long long nrows=0;
    for(size_t p=0;p<n;){
        size_t len=0;while(p+len<n && body[p+len]!='\n') len++;
        len=p+len<n?len+1:len;
        if(!(len>=4 && !memcmp(body+p,"END ",4))){memcpy(rows+m,body+p,len);m+=len;nrows++;}
        p+=len;
    }
    unsigned long long h=fnv_bytes(1469598103934665603ull,first,strlen(first));
    h=fnv_bytes(h,rows,m);
    f=fopen(path,"w");assert(f && fputs(first,f)>=0 && fwrite(rows,1,m,f)==m && fprintf(f,"END %llu %016llx\n",nrows,h)>0);assert(!fclose(f));
}
static int cleanup(const char *path,const struct stat *st,int kind,struct FTW *f)
{(void)st;(void)f;return kind==FTW_DP?rmdir(path):unlink(path);}
int main(void)
{
    char dir[EFS_TEST_PATH],line[128];efs_test_path(dir,sizeof(dir),"efs-kv-reader-gate-XXXXXX");assert(efs_test_mkdtemp(dir));
    struct efs_kv *kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    const uint8_t key[]={0,1,250},value[]={41};
    assert(!efs_kv_put(kv,key,sizeof(key),value,sizeof(value)));assert(!efs_kv_lsm_flush(kv));
    efs_kv_lsm_close(kv);
    header(dir,line);unsigned long long seq;
    unsigned req=0;
    assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==EFS_KV_READER_SUPPORTED);
    char saved[128];snprintf(saved,sizeof(saved),"KVLSM2 %llu 8\n",seq);
    /* A header without the numbered-log requirement (an older store) and every unknown version or
     * requirement are refused, never opened as an empty or partial store. */
    char required[128];snprintf(required,sizeof(required),"KVLSM2 %llu 9\n",seq);
    char padded[128];snprintf(padded,sizeof(padded),"KVLSM2 %llu 08\n",seq);
    char unnumbered[128];snprintf(unnumbered,sizeof(unnumbered),"KVLSM1 %llu\n",seq);
    const char *bad[]={required,padded,unnumbered,"KVLSM3 1 8\n","KVLSM2 1 0\n","KVLSM2 1 2\n",
        "KVLSM2 1 4294967304\n","KVLSM2 1 10 extra\n","KVLSM2 1 -1\n","KVLSM2 1 40\n","KVLSM2 1 15\n"};
    for(unsigned i=0;i<sizeof(bad)/sizeof(bad[0]);i++) {
        replace_header(dir,bad[i]);assert(!efs_kv_lsm_open(dir,NULL));
    }
    /* Restoring the plain header recovers the same data: refusal is read-only. */
    replace_header(dir,saved);
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    uint8_t got[1];uint32_t bytes=sizeof(got);
    assert(!efs_kv_get(kv,key,sizeof(key),got,&bytes) && got[0]==41);
    assert(!efs_kv_put(kv,key,sizeof(key),value,sizeof(value)));assert(!efs_kv_lsm_flush(kv));
    efs_kv_lsm_close(kv);
    header(dir,line);assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==EFS_KV_READER_WAL_NUMBERED);
    /* A store written with fewer capabilities (the bulk tool's) still gets one raised durably. Requiring PACK_V2 is durable, idempotent and survives writes and
     * reopen; only PACK_V2 may be required. */
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    assert(efs_kv_lsm_require_reader(kv,1)==EFS_ERR_INVAL);
    assert(efs_kv_lsm_require_reader(kv,3)==EFS_ERR_INVAL);
    assert(!efs_kv_lsm_require_reader(kv,EFS_KV_READER_PACK_V2));
    header(dir,line);req=0;
    assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==(EFS_KV_READER_WAL_NUMBERED|EFS_KV_READER_PACK_V2));
    assert(!efs_kv_lsm_require_reader(kv,EFS_KV_READER_PACK_V2));
    assert(!efs_kv_put(kv,key,sizeof(key),value,sizeof(value)));assert(!efs_kv_lsm_flush(kv));
    assert(!efs_kv_lsm_compact(kv));efs_kv_lsm_close(kv);
    header(dir,line);req=0;
    assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==(EFS_KV_READER_WAL_NUMBERED|EFS_KV_READER_PACK_V2));
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);bytes=sizeof(got);
    assert(!efs_kv_get(kv,key,sizeof(key),got,&bytes) && got[0]==41);
    efs_kv_lsm_close(kv);
    header(dir,line);assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2);
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    assert(efs_kv_lsm_require_reader(kv,32)==EFS_ERR_INVAL);
    assert(!efs_kv_lsm_require_reader(kv,EFS_KV_READER_SYMLINK));
    header(dir,line);assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==14);
    efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    assert(!efs_kv_lsm_require_reader(kv,EFS_KV_READER_OPID32));
    efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    assert(!efs_kv_lsm_require_reader(kv,EFS_KV_READER_PACK_V2));
    header(dir,line);assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==EFS_KV_READER_SUPPORTED);
    bytes=sizeof(got);assert(!efs_kv_get(kv,key,sizeof(key),got,&bytes) && got[0]==41);
    efs_kv_lsm_close(kv);
    assert(!nftw(dir,cleanup,32,FTW_DEPTH|FTW_PHYS));
    efs_test_path(dir,sizeof(dir),"efs-kv-link-gate-XXXXXX");assert(efs_test_mkdtemp(dir));
    kv=efs_kv_lsm_open(dir,NULL);assert(kv);
    assert(!efs_kv_lsm_require_reader(kv,EFS_KV_READER_SYMLINK));
    header(dir,line);assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==EFS_KV_READER_SUPPORTED);
    efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);efs_kv_lsm_close(kv);
    assert(!nftw(dir,cleanup,32,FTW_DEPTH|FTW_PHYS));
    for(int batch=0;batch<2;batch++) {
        efs_test_path(dir,sizeof(dir),"efs-kv-intent-gate-XXXXXX");assert(efs_test_mkdtemp(dir));
        kv=efs_kv_lsm_open(dir,NULL);assert(kv);
        uint8_t tk[EFS_KV_KEY_MAX],ik[EFS_KV_KEY_MAX],buf[EFS_TXN_RECORD_MAX];
        uint32_t tl=0,il=0,bn=sizeof(buf);
        efs_ino_t ino=1;uint32_t sh=efs_kv_inode_shard(ino);
        assert(!efs_kv_key_symlink(sh,ino,1,tk,&tl));
        assert(!efs_kv_key_intent(tk,tl,ik,&il));
        struct efs_txid t={.bytes={88}};struct efs_txn_parts parts={.n=1,.shard={sh}};
        struct efs_txn_value_cas q={.key=tk,.klen=tl,.expected_len=EFS_TXN_ABSENT,.op=EFS_TXN_PUT,.new_value=(const uint8_t *)"a",.new_len=1};
        q.new_value=(const uint8_t *)"";
        int rc=batch?efs_txn_prepare_excl_batch(kv,&t,&parts,&q,1):efs_txn_prepare_excl(kv,&t,&parts,tk,tl,0,EFS_TXN_PUT,q.new_value,1);
        assert(rc==EFS_ERR_INVAL);
        assert(efs_kv_get(kv,ik,il,buf,&bn)==EFS_ERR_NOT_FOUND);
        uint8_t target[EFS_TXN_VALUE_MAX];memset(target,'a',sizeof(target));
        q.new_value=target;q.new_len=sizeof(target);
        rc=batch?efs_txn_prepare_excl_batch(kv,&t,&parts,&q,1):efs_txn_prepare_excl(kv,&t,&parts,tk,tl,0,EFS_TXN_PUT,q.new_value,q.new_len);
        assert(!rc);header(dir,line);
        assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==EFS_KV_READER_SUPPORTED);
        efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);
        bn=sizeof(buf);assert(!efs_kv_get(kv,ik,il,buf,&bn));
        uint8_t *image=NULL;uint32_t image_len=0;
        assert(!efs_kv_group_export(kv,efs_raft_shard_group(sh),16384,&image,&image_len));
        char dest[EFS_TEST_PATH],input[EFS_TEST_PATH+16],local[EFS_TEST_PATH+16];
        efs_test_path(dest,sizeof(dest),"efs-kv-intent-import-XXXXXX");assert(efs_test_mkdtemp(dest));
        struct efs_kv *copy=efs_kv_lsm_open(dest,NULL);assert(copy);
        image[image_len-1]=0;
        assert(efs_kv_group_import(copy,efs_raft_shard_group(sh),image,image_len)==EFS_ERR_PROTO);
        image[image_len-1]='a';
        if(!batch)assert(!efs_kv_group_import(copy,efs_raft_shard_group(sh),image,image_len));
        else {
            snprintf(input,sizeof(input),"%s/in.kvx",dest);snprintf(local,sizeof(local),"%s/lo.kvx",dest);
            FILE *f=fopen(input,"wb");assert(f&&fwrite(image,1,image_len,f)==image_len);fclose(f);
            uint8_t empty[KV_IMG_HDR];kv_img_hdr_put(empty,0);f=fopen(local,"wb");assert(f&&fwrite(empty,1,sizeof(empty),f)==sizeof(empty));fclose(f);
            struct efs_kv_import *im=NULL;assert(!efs_kv_import_open(copy,efs_raft_shard_group(sh),input,local,&im));
            int done=0;while(!done)assert(!efs_kv_import_step(im,&done));efs_kv_import_close(im);
        }
        free(image);header(dest,line);
        assert(sscanf(line,"KVLSM2 %llu %u",&seq,&req)==2 && req==EFS_KV_READER_SUPPORTED);
        efs_kv_lsm_close(copy);copy=efs_kv_lsm_open(dest,NULL);assert(copy);
        assert(!efs_txn_decide(copy,sh,&t,EFS_TXN_COMMIT));assert(!efs_txn_resolve(copy,&t,sh,EFS_TXN_COMMIT));
        bn=sizeof(buf);assert(!efs_kv_get(copy,tk,tl,buf,&bn)&&bn==sizeof(target)&&!memcmp(buf,target,bn));
        efs_kv_lsm_close(copy);assert(!nftw(dest,cleanup,32,FTW_DEPTH|FTW_PHYS));
        assert(!efs_txn_decide(kv,sh,&t,EFS_TXN_COMMIT));
        assert(!efs_txn_resolve(kv,&t,sh,EFS_TXN_COMMIT));
        bn=sizeof(buf);assert(!efs_kv_get(kv,tk,tl,buf,&bn) && bn==sizeof(target) && !memcmp(buf,target,bn));
        efs_kv_lsm_close(kv);assert(!nftw(dir,cleanup,32,FTW_DEPTH|FTW_PHYS));
    }
    /* A store that has only the unnumbered "wal" is refused and left untouched. */
    efs_test_path(dir,sizeof(dir),"efs-kv-old-wal-XXXXXX");assert(efs_test_mkdtemp(dir));
    char old[EFS_TEST_PATH+16];snprintf(old,sizeof(old),"%s/wal",dir);
    FILE *w=fopen(old,"wb");assert(w&&!fclose(w));
    assert(!efs_kv_lsm_open(dir,NULL));
    snprintf(old,sizeof(old),"%s/MANIFEST",dir);assert(access(old,F_OK));
    assert(!nftw(dir,cleanup,32,FTW_DEPTH|FTW_PHYS));
    puts("KV reader gate: unsupported KVLSM2 and malformed MANIFESTs refused, every store requires the numbered log, an unnumbered one is refused, PACK_V2/SYMLINK requirements durable PASS");
    return 0;
}
