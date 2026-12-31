# In a clean source archive: make -j4 -f Makefile -f scripts/evidence/d173-batch/six.mk EXTRA_DEFS=-march=x86-64-v3 six
SIX_SRC := scripts/evidence/d173-batch/six.c
SIX_OPTS = $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Werror=format

ifeq ($(WAITS),1)
SIX_OPTS += -DSIX_WAITS
SIX_FUNCS := efs_client_stage_evict_ino efs_client_table_lock efs_export_forget_ino \
    efs_export_unlink_name_ex efs_client_rpc_lookup efs_client_rpc_rename_at \
    efs_client_rpc_unlink efs_client_rpc_create efs_client_stat_refresh pthread_mutex_lock
SIX_LINK := $(foreach name,$(SIX_FUNCS),-Wl,--wrap=$(name))
endif

six_client.o: $(SIX_SRC) scripts/evidence/d173-batch/six_wait.h src/client/efs_bench.c
	$(CC) $(SIX_OPTS) -c -o $@ $<

six_counters.o: $(SIX_SRC) src/client/inode_rpc.c
	$(CC) $(SIX_OPTS) -DSIX_COUNTERS -c -o $@ $<

six: six_client.o six_counters.o $(LIB)
	$(CC) $(SIX_OPTS) -Wl,--gc-sections -o $@ $^ $(SIX_LINK) $(LDFLAGS)
