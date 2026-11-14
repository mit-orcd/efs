#ifndef EFS_TEST_TICKET_PROBE_MUTATION_H
#define EFS_TEST_TICKET_PROBE_MUTATION_H
#include "efs/put_ticket.h"

/* Test-only semantic mutations. Never select the final serialized byte:
 * appended transport fields need not belong to immutable identity. Decode and
 * re-encode preserve every other field as the production layout evolves. */
enum ticket_probe_field { TICKET_PROBE_BODY_DIGEST, TICKET_PROBE_ORDER };
static inline int ticket_probe_mutate(const uint8_t *wire, uint32_t bytes,
                                      enum ticket_probe_field field,
                                      uint8_t out[EFS_PUT_TICKET_WIRE_LEN])
{
    struct efs_put_ticket ticket;
    int rc = efs_put_ticket_decode(wire, bytes, &ticket);
    if (rc != EFS_OK) return rc;
    if (field == TICKET_PROBE_BODY_DIGEST) ticket.body_digest[0] ^= 1;
    else if (field == TICKET_PROBE_ORDER) ticket.order ^= 1;
    else return EFS_ERR_INVAL;
    return efs_put_ticket_encode(&ticket, out);
}
#endif
