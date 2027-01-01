O1 — Three local failure exits and seven conditional member-result exits in the ordinary metadata path. Rename adds none after lookup. Two local exits share an 8 MiB budget.
O2 — 31 ENOMEM calls (21 stat, 10 rename). All hit the 8 MiB metadata budget at bufpool.c:730. The first was at 742,269 files in minute 36.
O3 — The first ENOMEM came in minute 10 at 212,304 files in C, versus minute 36 in O2 and minute 38 in D. C had 28 calls and D had 4. D slab count NOTRUN, not readable.
O4 — Both affected paths passed stat on both mounts. Each old name appeared once at 4,096 bytes. Neither new name appeared.
