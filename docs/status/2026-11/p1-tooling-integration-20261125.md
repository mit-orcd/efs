# P1 tooling integration — November 25, 2026

Tooling-only integration on devel 3bcebdcc8; Stage 3 acceptance remains OPEN. Historical baseline: [IOR scaling](ior-scaling-baseline-20261124.md). [Harness and local controls](../../../scripts/evidence/ior/README.md).

Selected original net commit 76b056def plus corrections 635e849ff, eeac7227d, b29717ee3. No K170 product, include or src changes selected. Tested integration source 82156a12c. Parent independently reviewed rank accounting, comparison identity, owned process closure and isolated fio scratch cleanup.

Local macOS checks: 16 lifecycle tests, six configuration tests, four stub-fio ownership tests, harness selftest and bash syntax checks PASS. The lifecycle native child only runs Python; fio controls use a stub. No real EFS, MPI or fio workload ran. The corrected survivor and failed-unmount cases prevent false closure and further read phases; fresh exclusive fio children preserve pre-existing parent files on success and failure. All failed work stays retained.

Review limitations: exact Linux EFS/MPI/FUSE execution, escaped-session descendants, live host measurements, frozen performance comparisons and affected Stage 2 gates NOT RUN. K170 HOLD remains separate: unrelated pool refusal can mask real malloc failure. The user-stopped soak remains stopped; no push, activation or resource grant.

Integration checks: documentation generation/check and canonical graph rebuild/tests are required before shared merge. This page records code readiness, not live qualification.

Offline controls: [lifecycle](../../../scripts/evidence/ior/test_lifecycle.py), [configuration](../../../scripts/evidence/ior/test_validation.py), [fio ownership](../../../scripts/evidence/ior/test_disk_ceiling.py).
