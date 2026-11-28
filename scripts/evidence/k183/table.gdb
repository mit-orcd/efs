# K198: the client staging table (root and shard tabs) of a running efs-fuse.
set pagination off
python
import gdb
ex = gdb.parse_and_eval('g_client.export')
def n(v, f):
    return int(v[f])
tabs = loaded = chunks = chunk_cap = rows = 0
top = (0, 0, 0, 0)  # of the shard tab with the largest chunk array: capacity, count, rows, shard
if int(ex['shard_tabs']):
    for i in range(1, n(ex, 'shard_tab_cap')):
        t = ex['shard_tabs'][i]
        if int(t):
            loaded += 1
            chunks += n(t, 'chunk_count')
            chunk_cap += n(t, 'chunk_capacity')
            rows += n(t, 'inode_count')
            top = max(top, (n(t, 'chunk_capacity'), n(t, 'chunk_count'), n(t, 'inode_count'), i))
print('table root_chunks=%d root_chunk_cap=%d root_rows=%d staged_total=%d tabs=%d tab_chunks=%d tab_chunk_cap=%d tab_rows=%d chunk_entry_bytes=%d top_tab=%d top_chunks=%d top_chunk_cap=%d top_rows=%d'
      % (n(ex, 'chunk_count'), n(ex, 'chunk_capacity'), n(ex, 'inode_count'), n(ex, 'staged_total'), loaded, chunks,
         chunk_cap, rows, gdb.lookup_type('struct efs_chunk_entry').sizeof,
         top[3], top[1], top[0], top[2]))
end
