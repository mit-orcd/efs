# usage: bash rtpatch.sh TREE  -- private build for the restart measure: cap 128 and one client print. Never committed.
cd "$1" || exit 9
sed -i 's/define EFS_SERVER_MAX_CONNS 4096/define EFS_SERVER_MAX_CONNS 128/' src/server/server_internal.h
sed -i '/int verdict = node_exchange(p->host, p->port, p->idx, 1);/a\        if (verdict == NODE_EX_ANSWERED) fprintf(stderr, "K395D node=%u by=probe r=ok\\n", (unsigned)g_client.nodes[p->idx].id);' src/client/node_cache.c
grep -n "MAX_CONNS 128" src/server/server_internal.h; grep -n "K395D" src/client/node_cache.c
mkdir -p tests/rt
