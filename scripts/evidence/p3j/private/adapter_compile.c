/* Native type/syntax check of the generated host adapter against real headers.
 * Minimal enclosing host layout only; no runtime host-semantic claim. */
#include "efs/raft.h"
#include "efs/protocol.h"
#include "efs/put_ticket.h"
#include "efs/checksum.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "group_view.h"
#include "apply_wait.h"
struct efs_raft_host { struct group_views gv; int raft_id; };
#include "host_adapter.h"
