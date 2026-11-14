# K136 wave 97, Nov 14

[K136 wave 97, Nov 14](../k136-apply-cross-group-read-20261113.md): **PARTIAL (K136 stays open).** UTIMENS, APPEND_RSV and the S2 unlink/rmdir probe now read only their own group, and the detector gaps are closed; verified on amd and intel2 (gates, 8 of 8 mutants, ASan and TSan PASS); new site 4 (hashed-directory create reads the parent row of the other group) and truncate/close-drain are not fixed.
