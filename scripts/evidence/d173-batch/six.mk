# In a clean source archive: make -j4 -f Makefile -f scripts/evidence/d173-batch/six.mk EXTRA_DEFS=-march=x86-64-v3 six
SIX_SRC := scripts/evidence/d173-batch/six.c
SIX_OPTS = $(CFLAGS) $(INCLUDES) -ffunction-sections -fdata-sections -Werror=format

six_client.o: $(SIX_SRC) src/client/efs_bench.c
	$(CC) $(SIX_OPTS) -c -o $@ $<

six_counters.o: $(SIX_SRC) src/client/inode_rpc.c
	$(CC) $(SIX_OPTS) -DSIX_COUNTERS -c -o $@ $<

six: six_client.o six_counters.o $(LIB)
	$(CC) $(SIX_OPTS) -Wl,--gc-sections -o $@ $^ $(LDFLAGS)
