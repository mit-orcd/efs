/^        uint64_t v;$/i\
        uint64_t lo = UINT64_MAX, hi = 0;\
        for (uint64_t w = 0; w < rlen / 8; w++) {\
            uint64_t x = buf[w] >> 32;\
            lo = x < lo ? x : lo;\
            hi = x > hi ? x : hi;\
        }\
        fprintf(o, "X %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 "\\n", t0, t1, oo, lo, hi);
