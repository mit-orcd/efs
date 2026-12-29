/* K549: two level 1 segments over one key range, written by hand. Used by test_k549_pair_merge and by
 * scripts/evidence/k549/pair.c, which compiles it against the released 1.0.1 library. */
static void row(uint32_t i, uint8_t *k, uint32_t *kl, uint8_t *v, char fill)
{
    assert(efs_kv_key_inode(5, i + 10, k, kl) == EFS_OK);
    memset(v, fill, 100);
}

static void segment(const char *dir, unsigned long long seq, uint32_t from, uint32_t count, char fill)
{
    char path[EFS_TEST_PATH + 96];
    snprintf(path, sizeof(path), "%s/seg-1-%010llu.sst", dir, seq);
    struct kv_seg_w *w;
    assert(kv_seg_w_open(path, &w) == EFS_OK);
    for (uint32_t i = from; i < from + count; i++) {
        uint8_t k[EFS_KV_KEY_MAX], v[100];
        uint32_t kl = 0;
        row(i, k, &kl, v, fill);
        assert(kv_seg_w_add(w, KV_OP_PUT, k, kl, v, sizeof(v)) == EFS_OK);
    }
    assert(kv_seg_w_finish(w) == EFS_OK);
}

/* Add the segments (two, or three) to the MANIFEST of the empty store. */
static void list_pair(const char *dir, int three)
{
    char path[EFS_TEST_PATH + 96], text[4096] = "", line[256];
    unsigned long long h = 1469598103934665603ull, rows = 0;
    int header = 1;
    snprintf(path, sizeof(path), "%s/MANIFEST", dir);
    FILE *f = fopen(path, "r");
    assert(f);
    while (fgets(line, sizeof(line), f) && strncmp(line, "END ", 4)) {
        strcat(text, line);
        rows += !header;
        header = 0;
    }
    fclose(f);
    strcat(text, "1 9000001\n1 9000002\n");
    rows += 2;
    if (three) {
        strcat(text, "1 9000003\n");
        rows++;
    }
    for (const char *p = text; *p; p++)
        h = (h ^ (uint8_t)*p) * 1099511628211ull;
    f = fopen(path, "w");
    assert(f);
    fprintf(f, "%sEND %llu %016llx\n", text, rows, h);
    assert(fclose(f) == 0);
}
