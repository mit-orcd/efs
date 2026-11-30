#ifndef EFS_BUSY_PACE_H
#define EFS_BUSY_PACE_H

/* The client's pace for sending again after an answer that carries no verdict
 * (a server's BUSY): 50, 100, 200, 400, then 800 ms. */
#define EFS_BUSY_PACE_MS(attempt) (50u << ((attempt) < 4 ? (attempt) : 4))

#endif
