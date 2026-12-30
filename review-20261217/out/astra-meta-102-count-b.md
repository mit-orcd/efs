# Cluster B • verify the original directory listing

The first run used 32 workers on fcstor011, TCP loopback, `50c3616d14d7`, no mount. The loader reported 1,048,576 successful creates then counted 200,002 entries in parent 1328 for 200,000 expected. Retained log `/data1/09/astra102-measure3-20261229/B/create-01.log`. No new fill for this check.

The original fill_count in src/client/efs_bench.c:1464–1478 added each page length. During a split the local pass comes first to prevent omissions, so a name can move to a lane before the listing reaches that lane (src/meta/meta_apply/readdir.c:35–45). The mount checks for repeated names in readdir_collect_page (src/client/efs_fuse/getattr.c:284–297).

Part D commit `a781aa891e2e7ad015021b857a3f3fa9cbf520e2` adds both counts and checks every sorted distinct name against the planned sequence (src/client/efs_bench.c, fill_count:1470–1511, run_fill:1556–1604). The new bound permits a batch to end at 2²⁷. Zero writers selects verification on existing directories. One client, shared fcstor011, TCP loopback. Command `./efs-bench --meta-fill 127.0.0.1:24220 200000 0 1048576 0`. This scans all six parents of the failed batch once. Store paths `/data1/07/astra102-measure3-20261229/B/n1`, `/data1/08/astra102-measure3-20261229/B/n2`, `/data1/09/astra102-measure3-20261229/B/n3`. Controller, logs and binary checksums in `/data1/09/astra102-count4-20261230`.


| Parent | First file number | Raw entries | Distinct names | Expected | Exact names |
|---:|---:|---:|---:|---:|---|
| 435 | 0 | 200,000 | 200,000 | 200,000 | yes |
| 1,328 | 200,000 | 200,000 | 200,000 | 200,000 | yes |
| 1,717 | 400,000 | 200,000 | 200,000 | 200,000 | yes |
| 3,922 | 600,000 | 200,000 | 200,000 | 200,000 | yes |
| 2,295 | 800,000 | 200,000 | 200,000 | 200,000 | yes |
| 3,844 | 1,000,000 | 48,576 | 48,576 | 48,576 | yes |

**Step 5.0 settled the verification failure.** Parent 1328 now lists exactly 200,000 names, all distinct. All 1,048,576 planned names matched. The old loader treated raw page entries as unique files. The earlier excess is consistent with the documented split window. The original pages were not kept, so this check cannot identify the two entries or prove when they moved. No excess stored name or mounted POSIX defect demonstrated. Steps 5a–5f skipped by the stated rule. Three orderly stops, no failed exit checks. Continue from this verified checkpoint with the corrected counter.

### Separate observation during step 7

Later, while continuing B under the exclusive hold, the same counter saw five listings in which the raw sum exceeded the exact plan by one. Each distinct set matched. No extra user file was demonstrated. These were other parents, so the original two excess entries remain unidentified. TCP loopback, fcstor011, 32 writers, `fc0d21c1cb7a`, [fill and commands](astra-meta-102-fill-3.md). Raw evidence `/data1/09/astra102-bfill4-20261230`.

```text
B/create-02.log parent 1865 first 1200000 listed 200001 distinct 200000 expected 200000 plan ok
B/create-02.log parent 747 first 1600000 listed 200001 distinct 200000 expected 200000 plan ok
B/create-03.log parent 1604 first 2000000 listed 200001 distinct 200000 expected 200000 plan ok
B/create-03.log parent 1830 first 2400000 listed 200001 distinct 200000 expected 200000 plan ok
B/create-04.log parent 2962 first 3200000 listed 200001 distinct 200000 expected 200000 plan ok
```
