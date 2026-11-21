#ifndef EFS_PUT_PHASE_LAYOUT_H
#define EFS_PUT_PHASE_LAYOUT_H
#include <stdint.h>
#define PP_SLOTS 256u
#define PP_WORDS 128u
#define PP_HEADER 16u
#define PP_METRICS 20u
#define PP_PHASES 6u
#define PP_MAGIC UINT64_C(0x4546535055543031)
enum { PP_CAPACITY=1, PP_DEPTH=2, PP_CLOCK=4, PP_OVERFLOW=8, PP_INVALID=16 };
/* Host-endian, schema 1; exact matching encoding required. No identifiers
 * except producer PID/start clock. Row identity is an anonymous fixed slot.
 * Header: magic/schema/slots/row words/phases/metric words/pid/start_ns/flags.
 * Row: claimed/sequence, then phases: entered/completed/in_flight/total/max,
 * rc[6], histogram[8], flags. Unused words must remain zero. */
struct pp_file { uint64_t h[PP_HEADER]; uint64_t row[PP_SLOTS][PP_WORDS]; };
_Static_assert(sizeof(struct pp_file)==262272, "snapshot schema");
_Static_assert(__atomic_always_lock_free(sizeof(uint64_t), 0), "no atomic library locks");
#endif
