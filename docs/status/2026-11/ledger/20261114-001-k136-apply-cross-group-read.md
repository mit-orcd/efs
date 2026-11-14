# K136 wave 97, Nov 14

[K136 wave 97, Nov 14](../k136-apply-cross-group-read-20261113.md): **PARTIAL (K136 stays open).** UTIMENS, the S2 unlink/rmdir probe and the name's group at the unlink/rmdir apply now read only their own group, APPEND_RSV is a retired tag refused before the log, and the detector gaps are closed (review round after fc80625c7); verified on amd and intel2 (gates, 13 of 13 mutants, ASan and TSan PASS); new site 4 (hashed-directory create reads the parent row of the other group) and truncate/close-drain are not fixed.
