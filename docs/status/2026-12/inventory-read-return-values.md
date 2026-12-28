# Read-path return values

Source is `src/client/read.c` at `fc76d414e1`. Lines refer to that revision.
First value marks initialization of a status slot, including when it starts
with a member or helper result. Member outcomes include reply validation.
Local statuses include cache and queue sentinels; numeric values retain the
meaning of their own helper. Geometry, pointers, timestamps and pure predicates
are outside the inventory. A dash in the diagnostic column means there is no
associated print at that site.

| Function | Line | Code set or returned | Condition | Origin | Diagnostic line |
| --- | ---: | --- | --- | --- | --- |
| `read_retry_pause` | 47 | `EFS_ERR_BUSY` | No wait budget | Local status | — |
| `read_retry_pause` | 49 | `EFS_ERR_BUSY / EFS_OK` | Deadline expired after sleep / budget remains | Local status | — |
| `frag_get_thread` | 76 | `j->rc = efs_client_get_fragment(...)` | Single fragment fetch completes | Member outcome | — |
| `frag_get_thread` | 81 | `j->rc = EFS_ERR_CHECKSUM` | Successful GET disagrees with captured digest | Member outcome | — |
| `get_one_reply` | 140 | `j->rc = EFS_ERR_NET` | Receive failed or wrong message type | Transport outcome | 689 if profiled |
| `get_one_reply` | 141 | `-1` | Receive failed or wrong message type | Local status | — |
| `get_one_reply` | 152 | `j->rc = EFS_ERR_CHECKSUM` | Member signaled integrity refusal | Member outcome | 149; 689 if profiled |
| `get_one_reply` | 153 | `0` | Integrity refusal consumed | Local status | — |
| `get_one_reply` | 156 | `j->rc = EFS_ERR_NOT_FOUND` | Member sent another non-OK status | Member outcome | 689 if profiled |
| `get_one_reply` | 157 | `0` | Non-OK reply consumed | Local status | — |
| `get_one_reply` | 161 | `j->rc = EFS_ERR_CHECKSUM` | Reply digest disagrees with mapping or payload | Member outcome | 689 if profiled |
| `get_one_reply` | 162 | `0` | Digest failure reply consumed | Local status | — |
| `get_one_reply` | 165 | `j->rc = EFS_OK` | Reply and digests accepted | Member outcome | 689 if profiled |
| `get_one_reply` | 166 | `0` | Verified reply consumed | Local status | — |
| `get_pair_start` | 194 | `0 / 1` | Connection unavailable or send failed / reply expected | Local status | — |
| `get_two_parallel_run` | 205 | `jobs[i].rc = EFS_ERR_NET` | Start each preferred slot; survives skip, checkout/send/watch failure or no reply unless remapped | First value | 689 if profiled |
| `get_two_parallel_run` | 208 | `jobs[i].rc = EFS_ERR_BUSY` | Budget expired before peer admission | Local status | 689 if profiled |
| `get_two_parallel` | 318 | `jobs[i].rc = EFS_ERR_BUSY` | Pair budget expired and slot still reports NET | Local status | 689 if profiled |
| `packed_fetch_run` | 346 | `EFS_ERR_BUSY` | Budget exhausted before fetch | Local status | — |
| `packed_fetch_run` | 347 | `EFS_ERR_NET` | Node marked down | Local status | — |
| `packed_fetch_run` | 349 | `EFS_ERR_NET` | Connection checkout failed | Transport outcome | — |
| `packed_fetch_run` | 361 | `EFS_ERR_NET` | Segment GET send failed | Transport outcome | — |
| `packed_fetch_run` | 365 | `rc = efs_conn_recv_segment_reply(...)` | Segment reply receive completes | First value, member outcome | 453 if short |
| `packed_fetch_run` | 369 | `EFS_ERR_NET` | Receive reported NET | Transport outcome | 453 if short |
| `packed_fetch_run` | 376 | `rc = EFS_ERR_PROTO` | Successful reply has wrong fragment length | Member outcome | — |
| `packed_fetch_run` | 379 | `rc = efs_packed_fragment_verify(...)` | Successful reply has expected length | Member outcome | 381 on mismatch |
| `packed_fetch_run` | 386 | `EFS_ERR_BUSY` | Budget expired after receive or verification | Local status | — |
| `packed_fetch_run` | 387 | `rc` | Receive or validation failed with budget remaining | Forwarded status | — |
| `packed_fetch_run` | 391 | `EFS_OK` | Fragment verified within budget | Member outcome | 453 if short |
| `packed_fetch` | 405 | `EFS_ERR_BUSY` | Inherited deadline already expired | Local status | — |
| `packed_fetch` | 411 | `rc = packed_fetch_run(...)` | Bounded segment attempt completes | First value, forwarded status | — |
| `packed_fetch` | 415 | `rc = EFS_ERR_NET` | Attempt reported BUSY but enclosing deadline remains | Local status | 453 if short |
| `packed_fetch` | 418 | `pc->rc[fi] = rc` | Fragment index is in range | Forwarded status | 453 if short |
| `packed_fetch` | 421 | `rc` | Bounded attempt result after deadline translation | Forwarded status | — |
| `packed_short` | 438 | `prc` | Packed reader verdict other than NET or NOT_FOUND | Forwarded status | — |
| `packed_short` | 444 | `prc (EFS_ERR_NET)` | NET and no tried holder counted as answering | Forwarded status | — |
| `packed_short` | 460 | `EFS_ERR_IO` | NOT_FOUND or NET with a tried holder counted as answering | Local status | 453 |
| `efs_client_decode_placed_chunk_attempts` | 517 | `EFS_ERR_PROTO` | Packed row has nonzero index, wrong inode or wrong record generation | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 519 | `EFS_ERR_PROTO` | Invalid or oversized packed scratch requirement | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 520 | `EFS_ERR_BUSY` | Budget exhausted before packed allocation | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 522 | `EFS_ERR_BUSY` | Packed scratch allocation yielded no buffer | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 523 | `pctx.rc[] = 0` | Initialize packed context before first attempt | First value | — |
| `efs_client_decode_placed_chunk_attempts` | 524 | `prc = efs_packed_read_base_scratch(...)` | First packed read completes | First value, forwarded status | — |
| `efs_client_decode_placed_chunk_attempts` | 549 | `pctx.rc[] = 0` | Reset packed context for recovered-holder retry | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 550 | `prc = efs_packed_read_base_scratch(...)` | A holder recovered or answered its probe | Forwarded status | — |
| `efs_client_decode_placed_chunk_attempts` | 559 | `packed_short(...)` | Packed attempt or retry finished | Forwarded status | 453 if short |
| `efs_client_decode_placed_chunk_attempts` | 569 | `EFS_OK` | Zero-digest hole shortcut enabled and all three match | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 577 | `EFS_ERR_PROTO` | Missing row or invalid stored fragment placement | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 591 | `EFS_ERR_NOMEM` | Ordinary decode scratch allocation failed | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 612 | `rc = EFS_ERR_DECODE` | Before ordinary attempts | First value | — |
| `efs_client_decode_placed_chunk_attempts` | 617 | `EFS_ERR_BUSY` | Budget exhausted at attempt entry | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 642 | `jobs[i].rc = EFS_ERR_NET` | Prepare each preferred slot before paired fetch | First value | 689 if profiled |
| `efs_client_decode_placed_chunk_attempts` | 672 | `jobs[2].rc = EFS_ERR_NET` | Prepare fallback slot before optional third GET | First value | 689 if profiled |
| `efs_client_decode_placed_chunk_attempts` | 743 | `EFS_ERR_BUSY` | Budget exhausted during retry backoff | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 748 | `rc = EFS_OK` | Two accepted fragments decode successfully | Local status | — |
| `efs_client_decode_placed_chunk_attempts` | 752 | `EFS_ERR_CHECKSUM / rc` | Decode unsuccessful with integrity evidence / otherwise accumulated OK or DECODE | Local or forwarded status | — |
| `efs_client_fetch_published_chunk` | 802 | `efs_client_fetch_published_chunk_obs(...)` | Wrapper without observation outputs | Forwarded status | — |
| `efs_client_fetch_published_chunk_obs` | 819 | `row = efs_client_row_refresh(...) / 0` | Valid whole-chunk buffer / refresh skipped | First value, forwarded status | — |
| `efs_client_fetch_published_chunk_obs` | 821 | `row` | Own-row refresh returned an error | Forwarded status | — |
| `efs_client_fetch_published_chunk_obs` | 829 | `fetch_mapping(...)` | Refresh supplied own row | Forwarded status | — |
| `efs_client_fetch_published_chunk_obs` | 831 | `EFS_OK` | Refresh authoritatively found absence; zero-filled | Local status | — |
| `efs_client_fetch_published_chunk_obs` | 833 | `rc = fetch_published_once(...)` | No own-row override | First value, forwarded status | 879 if retry fails |
| `efs_client_fetch_published_chunk_obs` | 836 | `rc` | First fetch returned OK, INVAL or NOMEM | Forwarded status | — |
| `efs_client_fetch_published_chunk_obs` | 852 | `prc = efs_client_pull_chunks_range_absent(...)` | First fetch produced a retryable error | First value, member outcome | 879 on successful pull and failed retry |
| `efs_client_fetch_published_chunk_obs` | 854 | `prc` | Authoritative row pull failed | Forwarded status | — |
| `efs_client_fetch_published_chunk_obs` | 858 | `EFS_ERR_NOT_FOUND` | Pulled row absent with this reader's PUT in flight | Local status | — |
| `efs_client_fetch_published_chunk_obs` | 867 | `EFS_OK` | Pulled row absent without an in-flight PUT; zero-filled | Local status | — |
| `efs_client_fetch_published_chunk_obs` | 869 | `rc2 = fetch_published_once(...)` | Successful pull did not report absence | First value, forwarded status | 879 if failed |
| `efs_client_fetch_published_chunk_obs` | 871 | `EFS_OK` | Second fetch succeeded | Forwarded status | — |
| `efs_client_fetch_published_chunk_obs` | 889 | `rc2` | Second fetch failed | Forwarded status | 879 |
| `fetch_mapping` | 927 | `rc = efs_client_decode_placed_chunk_attempts(...)` | Stored base is fetched | First value, forwarded status | — |
| `fetch_mapping` | 930 | `rc` | Stored-base decode failed | Forwarded status | — |
| `fetch_mapping` | 933 | `EFS_OK` | Mapping absent; zero-filled | Local status | — |
| `fetch_mapping` | 938 | `EFS_ERR_PROTO` | Read-view chunk size, part count or base extent invalid | Local status | — |
| `fetch_mapping` | 942 | `overlay_chunk_deltas_ce(...)` | Base available or zero-filled for mapped spans | Forwarded status | — |
| `fetch_published_once` | 951 | `EFS_ERR_INVAL` | Invalid buffer or whole-chunk length | Local status | — |
| `fetch_published_once` | 982 | `fetch_mapping(...)` | Local published-row lookup complete | Forwarded status | 978 when observed row absent |
| `get_fragment_run` | 993 | `EFS_ERR_INVAL` | Zero node ID or expected fragment length | Local status | — |
| `get_fragment_run` | 998 | `EFS_ERR_NET` | Node marked down | Local status | — |
| `get_fragment_run` | 1002 | `EFS_ERR_BUSY` | Budget exhausted at attempt entry | Local status | — |
| `get_fragment_run` | 1010 | `EFS_ERR_BUSY` | Checkout retry backoff exceeded budget | Local status | — |
| `get_fragment_run` | 1013 | `EFS_ERR_NET` | Third checkout failed | Transport outcome | — |
| `get_fragment_run` | 1047 | `EFS_ERR_BUSY` | Transport retry backoff exceeded budget | Local status | — |
| `get_fragment_run` | 1050 | `EFS_ERR_NET` | Third send/receive/type check failed | Transport outcome | — |
| `get_fragment_run` | 1059 | `EFS_ERR_CHECKSUM` | Member signaled integrity refusal | Member outcome | 1056 |
| `get_fragment_run` | 1061 | `EFS_ERR_NOT_FOUND` | Member sent another non-OK status | Member outcome | — |
| `get_fragment_run` | 1069 | `EFS_ERR_CHECKSUM` | Payload fails reply digest verification | Member outcome | — |
| `get_fragment_run` | 1074 | `EFS_OK` | Successful reply verified | Member outcome | — |
| `get_fragment_run` | 1076 | `EFS_ERR_NET` | Loop fallthrough fallback | Local status | — |
| `efs_client_get_fragment` | 1094 | `rc = get_fragment_run(...)` | Bounded fragment attempt completes | First value, forwarded status | — |
| `efs_client_get_fragment` | 1098 | `rc` | Enclosing deadline restored | Forwarded status | — |
| `overlay_one_delta_ex` | 1326 | `EFS_ERR_INVAL` | Invalid delta extent | Local status | — |
| `overlay_one_delta_ex` | 1333 | `EFS_ERR_NOMEM` | Delta scratch allocation failed | Local status | — |
| `overlay_one_delta_ex` | 1345 | `grc = efs_client_get_fragment(...)` | Delta fragment from a listed holder fetched | First value, member outcome | — |
| `overlay_one_delta_ex` | 1383 | `EFS_ERR_CHECKSUM / EFS_ERR_DECODE` | Delta cannot decode and integrity evidence exists / otherwise | Local status | — |
| `overlay_one_delta_ex` | 1388 | `EFS_OK` | Decoded delta applied | Local status | — |
| `overlay_one_delta` | 1394 | `overlay_one_delta_ex(...)` | Wrapper without transient output | Forwarded status | — |
| `efs_client_overlay_span` | 1404 | `rc = overlay_one_delta_ex(...)` | Span overlay completes | First value, forwarded status | — |
| `efs_client_overlay_span` | 1406 | `EFS_ERR_NET / rc` | DECODE with transient fragment failure / otherwise | Local or forwarded status | — |
| `overlay_chunk_deltas_ce` | 1415 | `rc = EFS_OK` | Before applying any mapped delta | First value | — |
| `overlay_chunk_deltas_ce` | 1429 | `EFS_ERR_PROTO` | Read-view chunk size or part count mismatches delta map | Local status | — |
| `overlay_chunk_deltas_ce` | 1432 | `EFS_ERR_PROTO` | Read-view part has different offset or exceeds delta length | Local status | — |
| `overlay_chunk_deltas_ce` | 1437 | `rc = overlay_one_delta(...)` | Next eligible delta applied | Forwarded status | — |
| `overlay_chunk_deltas_ce` | 1439 | `rc` | All deltas applied or first overlay failed | Forwarded status | — |
| `efs_rdcache_get` | 1449 | `0` | Dirty cache served bytes | Local status | — |
| `efs_rdcache_get` | 1451 | `-1` | Read cache unavailable | Local status | — |
| `efs_rdcache_get` | 1454 | `-1` | No current mapping key | Local status | — |
| `efs_rdcache_get` | 1463 | `0` | Matching cache body copied | Local status | — |
| `efs_rdcache_get` | 1466 | `-1` | No matching cache body | Local status | — |
| `efs_rdcache_copy` | 1475 | `-1` | Read cache unavailable | Local status | — |
| `efs_rdcache_copy` | 1478 | `-1` | No current mapping key | Local status | — |
| `efs_rdcache_copy` | 1487 | `0` | Matching cache slice copied | Local status | — |
| `efs_rdcache_copy` | 1490 | `-1` | No matching cache slice | Local status | — |
| `rdcache_put_inner` | 1503 | `0` | Source is null or length is zero | Local status | — |
| `rdcache_put_inner` | 1534 | `0` | Existing matching entry has pinned bytes | Local status | — |
| `rdcache_put_inner` | 1554 | `0` | No eligible victim | Local status | — |
| `rdcache_put_inner` | 1598 | `0` | No buffer for copied body | Local status | — |
| `rdcache_put_inner` | 1615 | `took (0 / 1)` | Insertion completed; reports whether caller's buffer was adopted | Local status | — |
| `efs_rdcache_put_owned` | 1632 | `rdcache_put_inner(...) / 0` | Mapping key available / unavailable | Forwarded or local status | — |
| `get_wait_budget` | 1721 | `EFS_OK / EFS_ERR_IO` | Unbounded condition wait succeeds / fails | Local status | — |
| `get_wait_budget` | 1724 | `EFS_ERR_BUSY` | Deadline already reached | Local status | — |
| `get_wait_budget` | 1730 | `rc = pthread_cond_timedwait(...)` | Timed condition wait finishes | First value | — |
| `get_wait_budget` | 1732 | `EFS_ERR_IO` | Timed wait gives error other than ETIMEDOUT | Local status | — |
| `get_wait_budget` | 1733 | `EFS_ERR_BUSY / EFS_OK` | Deadline expired after wait / remains | Local status | — |
| `rdcache_exact` | 1747 | `rc = EFS_OK` | Before exact-key cache lookup | First value | — |
| `rdcache_exact` | 1763 | `rc = get_wait_budget(...)` | Matching entry still pending | Forwarded status | — |
| `rdcache_exact` | 1766 | `rc / found (0 / 1)` | Wait failed / cache miss or hit | Forwarded or local status | — |
| `rdcache_claim` | 1781 | `0` | Matching slot already has an owner or body | Local status | — |
| `rdcache_claim` | 1796 | `0 / 1` | No eligible slot / slot claimed | Local status | — |
| `get_exact` | 1804 | `EFS_OK` | Owned job needs no fetch because claim declined | Local status | — |
| `get_exact` | 1805 | `rc = fetch_mapping(...)` | Owned job proceeds to fetch | First value, forwarded status | — |
| `get_exact` | 1809 | `rc` | Owned job fetch finished | Forwarded status | — |
| `get_exact` | 1811 | `rc = rdcache_exact(...) / 0` | Demand job with key / no key | First value, forwarded status | — |
| `get_exact` | 1813 | `rc / EFS_OK` | Cache wait error / cache hit | Forwarded or local status | — |
| `get_exact` | 1814 | `rc = fetch_mapping(...)` | No exact cache hit | Forwarded status | — |
| `get_exact` | 1817 | `rc` | Demand mapping fetch finished | Forwarded status | — |
| `chunk_overlay` | 1832 | `efs_dcache_overlay(...)` | Overlay mount-local cache after any aside copy | Forwarded status | — |
| `chunk_get_local` | 1839 | `job->rc = fetch_mapping(...)` | Own saved row available and export row absent | Forwarded status | — |
| `chunk_get_local` | 1846 | `row = efs_client_row_refresh(...)` | Check current own-row override | First value, forwarded status | — |
| `chunk_get_local` | 1848 | `job->rc = row / EFS_OK` | Refresh failed / refresh handled row or absence | Forwarded or local status | — |
| `chunk_get_local` | 1852 | `job->rc = fetch_mapping(...)` | Refresh supplied own row | Forwarded status | — |
| `chunk_get_local` | 1864 | `acq = rdcache_acquire(...)` | Try cache under current mapping | First value, forwarded status | — |
| `chunk_get_local` | 1866 | `job->rc = acq` | Cache acquisition failed | Forwarded status | — |
| `chunk_get_local` | 1876 | `job->rc = EFS_ERR_STALE` | Cached base lacks a current matching key | Local status | — |
| `chunk_get_local` | 1878 | `job->rc = EFS_OK` | Cached published image already matches key | Local status | — |
| `chunk_get_local` | 1880 | `job->rc = overlay_chunk_deltas_ce(...)` | Cached image still needs mapped spans | Forwarded status | — |
| `chunk_get_local` | 1908 | `job->rc = EFS_ERR_NOT_FOUND` | Row still absent with demand PUT in flight | Local status | — |
| `chunk_get_local` | 1933 | `job->rc = EFS_OK` | Row absent; hole zero-filled and locally overlaid | Local status | 1927 |
| `chunk_get_local` | 1944 | `job->rc = efs_client_fetch_published_chunk_obs(...)` | Published mapping needs fetching | Forwarded status | — |
| `chunk_get_worker` | 1977 | `job->rc = efs_client_rpc_getattr(...)` | Attribute job completes | Member outcome | — |
| `chunk_get_worker` | 1981 | `job->rc = get_exact(...)` | Exact-map job completes | Forwarded status | — |
| `chunk_get_worker` | 1987 | `job->rc = EFS_OK` | Dirty cache served full chunk | Local status | — |
| `chunk_get_worker` | 1991 | `job->rc = EFS_OK / efs_dcache_own_aside(...)` | Aside supplied / acquire own bytes | Local or forwarded status | — |
| `get_job_run` | 2007 | `job->rc = EFS_ERR_BUSY` | Job deadline expired before work | Local status | — |
| `get_job_run` | 2009 | `job->rc = efs_client_pull_chunks_range(...)` | Mapping-only job runs within budget | Member outcome | — |
| `get_pool_ensure` | 2082 | `0` | Pool already has workers | Local status | — |
| `get_pool_ensure` | 2086 | `0` | Pool ready after taking initialization lock | Local status | — |
| `get_pool_ensure` | 2108 | `0` | Pool startup succeeded | Local status | — |
| `get_pool_ensure` | 2126 | `-1` | Pool startup failed and unwound | Local status | — |
| `get_pool_run_budgeted` | 2164 | `0` | Single job or unavailable pool handled inline | Local status | — |
| `get_pool_run_budgeted` | 2167 | `jobs[i].rc = EFS_ERR_IO` | Batch mutex initialization failed | Local status | — |
| `get_pool_run_budgeted` | 2168 | `0` | Batch mutex failure reported through jobs | Local status | — |
| `get_pool_run_budgeted` | 2172 | `jobs[i].rc = EFS_ERR_IO` | Batch condition initialization failed | Local status | — |
| `get_pool_run_budgeted` | 2173 | `0` | Batch condition failure reported through jobs | Local status | — |
| `get_pool_run_budgeted` | 2179 | `rc = EFS_OK` | Start admission for this job | First value | — |
| `get_pool_run_budgeted` | 2183 | `rc = get_wait_budget(...)` | Queue full and pool running | Forwarded status | — |
| `get_pool_run_budgeted` | 2187 | `rc = EFS_ERR_IO` | Pool shut down during admission | Local status | — |
| `get_pool_run_budgeted` | 2189 | `rc = EFS_ERR_BUSY` | Admission budget exhausted | Local status | — |
| `get_pool_run_budgeted` | 2192 | `jobs[i].rc = rc` | Job admission failed | Forwarded status | — |
| `get_pool_run_budgeted` | 2212 | `0` | All submitted jobs drained | Local status | — |
| `get_pool_run` | 2217 | `0` | Empty batch | Local status | — |
| `get_pool_run` | 2225 | `rc = get_pool_run_budgeted(...)` | Nonempty batch completes | First value, forwarded status | — |
| `get_pool_run` | 2227 | `rc` | Enclosing deadline restored | Forwarded status | — |
| `get_pool_try_submit` | 2236 | `-1` | Pool unavailable | Local status | — |
| `get_pool_try_submit` | 2242 | `-1` | Pool shut down or shard half full | Local status | — |
| `get_pool_try_submit` | 2250 | `0` | Prefetch job queued | Local status | — |
| `rdcache_acquire` | 2311 | `1` | Cache bypassed | Local status | — |
| `rdcache_acquire` | 2332 | `0` | Matching cached bytes copied | Local status | — |
| `rdcache_acquire` | 2335 | `rc = get_wait_budget(...)` | Matching entry pending | First value, forwarded status | — |
| `rdcache_acquire` | 2338 | `rc` | Pending-slot wait failed | Forwarded status | — |
| `rdcache_acquire` | 2365 | `1` | Cache miss; caller must fetch | Local status | — |
| `prefetch_ahead` | 2435 | `job->rc = EFS_ERR_IO` | Initialize prefetch job before admission | First value | — |
| `read_round_check` | 2534 | `rc = efs_client_epoch_seen(...)` | Query highest seen epoch | First value, forwarded status | — |
| `read_round_check` | 2536 | `rc` | Epoch query failed | Forwarded status | — |
| `read_round_check` | 2548 | `EFS_OK` | Neither size nor mapping is old | Local status | — |
| `read_round_check` | 2551 | `EFS_OK` | Only mapping is old and local data remains unpublished | Local status | — |
| `read_round_check` | 2555 | `rc = efs_client_stat_refresh(...)` | Size old and no unpublished data | Member outcome | — |
| `read_round_check` | 2557 | `rc` | Refresh failed with error other than NOT_FOUND | Forwarded status | — |
| `read_round_check` | 2560 | `EFS_OK` | Invalidated view and flagged movement | Local status | — |
| `read_view_paired` | 2674 | `0` | Known view fails fast-path checks | Local status | — |
| `read_view_paired` | 2677 | `0` | Request crosses chunk groups | Local status | — |
| `read_view_paired` | 2686 | `map_rc = EFS_OK / efs_client_pull_chunks_range(...)` | Mapping is held / pull mapping | First value, member outcome | — |
| `read_view_paired` | 2687 | `rc = efs_client_rpc_getattr_recv(...)` | Paired GETATTR receive completes | First value, member outcome | — |
| `read_view_paired` | 2696 | `map_rc = efs_client_pull_chunks_range(...)` | Held mapping needs a pull after revalidation | Member outcome | — |
| `read_view_paired` | 2717 | `ok (0 / 1)` | Paired view failed / passed validation | Local status | — |
| `read_open_view` | 2728 | `EFS_OK` | Paired view validated | Local status | — |
| `read_open_view` | 2731 | `rc = efs_client_data_view(...)` | Paired path did not supply a view | First value, member outcome | — |
| `read_open_view` | 2735 | `EFS_OK` | Owner says missing but local unlinked inode remains open | Local status | — |
| `read_open_view` | 2738 | `rc` | Data view failed without lease fallback | Forwarded status | — |
| `read_open_view` | 2742 | `EFS_OK` | Empty request or offset at or past owner EOF | Local status | — |
| `read_open_view` | 2745 | `efs_client_pull_chunks_range(...)` | Pull maps for nonempty in-file range | Member outcome | — |
| `efs_client_read_refs` | 2755 | `EFS_ERR_INVAL` | Null refs or nonpositive ref capacity | Local status | — |
| `efs_client_read_refs` | 2757 | `EFS_ERR_BUSY` | Read deadline expired | Local status | — |
| `efs_client_read_refs` | 2759 | `0` | Nonempty extent invalid | Local status | — |
| `efs_client_read_refs` | 2762 | `0` | Unsupported geometry, alignment, length, capacity or metadata inode | Local status | — |
| `efs_client_read_refs` | 2765 | `0` | Some requested chunk is not cache-ready | Local status | — |
| `efs_client_read_refs` | 2768 | `rc = read_open_view(...)` | Cache preflight passed | First value, forwarded status | — |
| `efs_client_read_refs` | 2770 | `rc` | Open view failed | Forwarded status | — |
| `efs_client_read_refs` | 2772 | `0` | Leased view or range extends past EOF | Local status | — |
| `efs_client_read_refs` | 2775 | `0` | PUT window overlaps request | Local status | — |
| `efs_client_read_refs` | 2783 | `0` | Mapping snapshot failed | Local status | — |
| `efs_client_read_refs` | 2810 | `0` | Incomplete pins, changed snapshot, failed check or stale view | Local status | — |
| `efs_client_read_refs` | 2821 | `got` | All requested refs pinned and validated | Local status | — |
| `read_wait_misses` | 2836 | `rc = put_win_wait_ci_mark(...)` | Uncached requested chunk has a relevant write window | First value, forwarded status | — |
| `read_wait_misses` | 2838 | `rc` | PUT wait failed | Forwarded status | — |
| `read_wait_misses` | 2842 | `EFS_OK` | No failed PUT waits | Local status | — |
| `read_lost_fetch` | 2851 | `0` | Fetch error ineligible for replacement retry | Local status | — |
| `read_lost_fetch` | 2855 | `0` | No evidence of new mapping or relevant PUT | Local status | — |
| `read_lost_fetch` | 2862 | `0` | Same loss persisted for eight seconds | Local status | — |
| `read_lost_fetch` | 2864 | `w = put_win_wait_ci_mark(...)` | PUT window still open | First value, forwarded status | — |
| `read_lost_fetch` | 2866 | `w` | PUT wait failed | Forwarded status | — |
| `read_lost_fetch` | 2868 | `1` | Retry justified within loss bound | Local status | — |
| `client_read_run` | 2880 | `EFS_ERR_INVAL` | Missing output length pointer | Local status | — |
| `client_read_run` | 2883 | `EFS_ERR_INVAL` | Invalid nonempty extent | Local status | — |
| `client_read_run` | 2885 | `EFS_ERR_BUSY` | Nonempty read already past deadline | Local status | — |
| `client_read_run` | 2891 | `EFS_OK` | Empty request | Local status | — |
| `client_read_run` | 2912 | `stat_rc = efs_client_stat_ino(...)` | No input view or local inode row | First value, member outcome | — |
| `client_read_run` | 2915 | `stat_rc` | Inode lookup failed with error other than NOT_FOUND | Forwarded status | — |
| `client_read_run` | 2926 | `EFS_OK` | Missing inode but single-chunk dirty or kept bytes served | Local status | — |
| `client_read_run` | 2930 | `EFS_OK` | Missing inode and no eligible local data; EOF | Local status | — |
| `client_read_run` | 2941 | `urc = efs_client_size_unpublished(...)` | Newer epoch seen while local data unpublished | First value, member outcome | — |
| `client_read_run` | 2945 | `EFS_ERR_IO` | Unpublished size lookup failed with error other than NOT_FOUND | Local status | — |
| `client_read_run` | 2960 | `EFS_OK` | Offset past cached EOF but unpublished bytes served | Local status | — |
| `client_read_run` | 2964 | `read_round_check(...)` | EOF without eligible dirty bytes | Forwarded status | — |
| `client_read_run` | 2993 | `prc = EFS_OK / layout pull result` | Single-chunk map fresh / needs refresh | First value, member outcome | — |
| `client_read_run` | 2996 | `prc` | Single-chunk pull failed, except NOT_FOUND on an ordinary inode | Forwarded status | — |
| `client_read_run` | 2997 | `wrc = read_wait_misses(...)` | Single-chunk layout ready | First value, forwarded status | — |
| `client_read_run` | 2999 | `wrc` | Single-chunk PUT wait failed | Forwarded status | — |
| `client_read_run` | 3002 | `crc = read_round_check(...)` | Dirty-cache copy succeeds | First value, forwarded status | — |
| `client_read_run` | 3004 | `crc` | Dirty-cache round check failed or view moved | Forwarded status | — |
| `client_read_run` | 3007 | `EFS_OK` | Dirty-cache copy and round validated | Local status | — |
| `client_read_run` | 3020 | `crc = read_round_check(...)` | Eligible pinned-cache copy succeeds | First value, forwarded status | — |
| `client_read_run` | 3022 | `crc` | Pinned-cache round check failed or view moved | Forwarded status | — |
| `client_read_run` | 3025 | `EFS_OK` | Pinned-cache copy and round validated | Local status | — |
| `client_read_run` | 3038 | `src = efs_client_map_snapshot(...)` | Snapshot eligible chunk range | First value, forwarded status | — |
| `client_read_run` | 3041 | `EFS_OK` | Snapshot changing with budget left; mark retry | Local status | — |
| `client_read_run` | 3044 | `EFS_ERR_BUSY / src` | Snapshot changing at deadline / other snapshot error | Local or forwarded status | — |
| `client_read_run` | 3078 | `EFS_ERR_BUSY / EFS_ERR_NOMEM` | Chunk allocation failed with expired deadline / otherwise | Local status | — |
| `client_read_run` | 3081 | `jobs[batch].rc = EFS_ERR_IO` | Initialize demand job before submission | First value | — |
| `client_read_run` | 3122 | `prc = EFS_OK` | Start batch refresh for missing or stale maps | First value | — |
| `client_read_run` | 3125 | `prc = efs_dcache_own_aside(...)` | Preserve own bytes before pull while status OK | Forwarded status | — |
| `client_read_run` | 3127 | `prc = efs_client_pull_chunks_range_mine(...)` | Aside preparation succeeded | Member outcome | — |
| `client_read_run` | 3165 | `prc` | Aside or layout refresh failed without usable cached fallback | Forwarded status | 3156 |
| `client_read_run` | 3184 | `wrc = EFS_OK / read_wait_misses(...)` | Already waited / wait on batch PUT misses | First value, forwarded status | — |
| `client_read_run` | 3193 | `wrc` | Batch PUT wait failed | Forwarded status | — |
| `client_read_run` | 3203 | `again = read_lost_fetch(...)` | A chunk job failed | First value, forwarded status | — |
| `client_read_run` | 3208 | `again / jobs[i].rc` | Retry wait failed / retry unjustified | Forwarded status | — |
| `client_read_run` | 3210 | `EFS_OK` | Replacement retry justified; mark movement | Local status | — |
| `client_read_run` | 3233 | `EFS_OK` | Final snapshot keys changed; mark movement | Local status | — |
| `client_read_run` | 3235 | `crc = read_round_check(...)` | Batch copy finished and snapshot still matches | First value, forwarded status | — |
| `client_read_run` | 3237 | `crc` | Final round check failed or view moved | Forwarded status | — |
| `client_read_run` | 3239 | `EFS_OK` | Stable batch copy complete | Local status | — |
| `shared_maps` | 3250 | `EFS_ERR_NOMEM` | Cannot allocate wire records | Local status | — |
| `shared_maps` | 3252 | `rc = efs_client_rpc_getchunks_fileid(...)` | Authoritative group GETCHUNKS completes | First value, member outcome | — |
| `shared_maps` | 3271 | `rc = efs_pack_ref_decode(...)` | Returned row has packed reference | Member outcome | — |
| `shared_maps` | 3274 | `rc` | Group pull and record decoding finished | Forwarded status | — |
| `shared_read_round` | 3301 | `EFS_ERR_INVAL` | Missing output length pointer | Local status | — |
| `shared_read_round` | 3304 | `EFS_ERR_INVAL` | Missing buffer for nonempty read or invalid extent | Local status | — |
| `shared_read_round` | 3306 | `EFS_OK` | Empty request | Local status | — |
| `shared_read_round` | 3308 | `rc = efs_client_rpc_getattr(...)` | Opening authoritative GETATTR completes | First value, member outcome | — |
| `shared_read_round` | 3310 | `rc` | Opening GETATTR failed or offset at or past EOF | Forwarded status | — |
| `shared_read_round` | 3317 | `EFS_ERR_OVERFLOW` | Mapping count exceeds allocation or 32-bit limit | Local status | — |
| `shared_read_round` | 3333 | `EFS_ERR_NOMEM` | Cannot allocate map array | Local status | — |
| `shared_read_round` | 3342 | `rc = shared_maps(...)` | Pull next mapping window | Forwarded status | — |
| `shared_read_round` | 3348 | `rc = EFS_ERR_NOMEM` | Cannot allocate earlier-window comparison array | Local status | — |
| `shared_read_round` | 3349 | `rc = shared_maps(...)` | Re-pull earlier window for comparison | Forwarded status | — |
| `shared_read_round` | 3358 | `attr_rc = EFS_OK` | Before closing attribute job | First value | — |
| `shared_read_round` | 3377 | `rc = EFS_ERR_BUSY / EFS_ERR_NOMEM` | Partial chunk buffer unavailable at deadline / otherwise | Local status | — |
| `shared_read_round` | 3381 | `jobs[n].rc = EFS_ERR_IO` | Initialize data job | First value | — |
| `shared_read_round` | 3386 | `jobs[n].rc = EFS_ERR_IO` | Initialize closing attribute job | First value | — |
| `shared_read_round` | 3390 | `attr_rc = jobs[n].rc` | Batch includes closing attribute job | Forwarded status | — |
| `shared_read_round` | 3393 | `rc = jobs[j].rc` | Prior status OK and map has not moved | Forwarded status | — |
| `shared_read_round` | 3400 | `probe = shared_maps(...)` | Chunk failure warrants authoritative map check | First value, forwarded status | — |
| `shared_read_round` | 3402 | `rc = probe` | Replacement probe failed | Forwarded status | — |
| `shared_read_round` | 3406 | `rc = EFS_OK` | Authoritative mapping changed; mark retry | Local status | — |
| `shared_read_round` | 3421 | `rc = attr_rc` | Closing job exists after stable successful data work | Forwarded status | — |
| `shared_read_round` | 3435 | `job->rc = EFS_ERR_IO` | Initialize shared read-ahead job | First value | — |
| `shared_read_round` | 3446 | `EFS_ERR_PROTO` | Stable successful round lacks closing check | Local status | — |
| `shared_read_round` | 3451 | `rc` | Mapping and data work finished or movement detected | Forwarded status | — |
| `efs_client_read` | 3465 | `EFS_ERR_BUSY` | Cancelled at round entry | Local status | — |
| `efs_client_read` | 3467 | `rc = shared_read_round(...) / client_read_run(...)` | Strict inode / ordinary inode | First value, forwarded status | — |
| `efs_client_read` | 3470 | `EFS_ERR_NO_QUORUM / rc` | Shared round returned BUSY / other failed round | Local or forwarded status | — |
| `efs_client_read` | 3482 | `size_rc = efs_client_size_catch_up(...)` | First short ordinary result | First value, member outcome | — |
| `efs_client_read` | 3484 | `size_rc` | Catch-up failed and inode matches strict inode at recheck | Forwarded status | — |
| `efs_client_read` | 3490 | `EFS_OK` | Stable result after any size catch-up | Local status | — |
| `efs_client_read` | 3494 | `EFS_ERR_NO_QUORUM / EFS_ERR_BUSY` | Round limit exhausted on shared / ordinary read | Local status | — |
| `efs_client_read_open` | 3505 | `EFS_ERR_INVAL` | Missing output, missing nonempty buffer or invalid nonempty extent | Local status | — |
| `efs_client_read_open` | 3508 | `EFS_OK` | Empty request | Local status | — |
| `efs_client_read_open` | 3512 | `efs_client_read(...)` | Strict inode uses shared path | Forwarded status | — |
| `efs_client_read_open` | 3518 | `EFS_ERR_IO` | Cancelled at open-read round entry | Local status | — |
| `efs_client_read_open` | 3521 | `rc = read_open_view(...)` | Obtain fresh read view for this round | First value, forwarded status | — |
| `efs_client_read_open` | 3523 | `EFS_ERR_IO` | Could not obtain open read view | Local status | — |
| `efs_client_read_open` | 3524 | `rc = client_read_run(...)` | Open view available; leased read uses local path | Forwarded status | — |
| `efs_client_read_open` | 3527 | `EFS_ERR_IO / rc` | Read returned BUSY or NET / other read error | Local or forwarded status | — |
| `efs_client_read_open` | 3529 | `EFS_OK` | Round succeeded with stable view | Local status | — |
| `efs_client_read_open` | 3533 | `EFS_ERR_IO` | Open-read round limit exhausted | Local status | — |

| Line | Printed format | Associated codes | Environment switch and print guard |
| ---: | --- | --- | --- |
| 149 | `read: I25 node refused fragment ino=%llu ci=%u fi=%u; using the other fragments` | `EFS_GET_CHUNK_INTEGRITY` → `EFS_ERR_CHECKSUM` | None. First 64 paired refusals. |
| 381 | `efs: packed read segment id=%016llx gen=%llx fi=%u node=%u: %s digest mismatch` | `EFS_ERR_CHECKSUM` from packed verification. The digest is labeled `reply` or `mapping`. | None. Verification fails. |
| 453 | `efs: packed read ino=%llu segment g%u id=%016llx gen=%llx: %d of 3 fragments read (node %u rc=%s, node %u rc=%s, node %u rc=%s; need 2): EIO` | `EFS_ERR_IO` from `packed_short`. Slots print their recorded `packed_fetch` status or `untried`. | None. Short-read conversion, gated by changed segment ID or 10 seconds since last print. |
| 689 | `read-fragments: ino=%llu ci=%u attempt=%d nodes=%u/%u/%u fi=%d/%d/%d rc=%d/%d/%d len=%u/%u/%u expected=%u deadline=%llu` | Each job's current status, including `EFS_OK`, `EFS_ERR_NET`, `EFS_ERR_BUSY`, `EFS_ERR_NOT_FOUND`, `EFS_ERR_CHECKSUM` or a single-GET argument error `EFS_ERR_INVAL`. | `EFS_READ_FRAG_PROF`, nonempty and different from `0`. First 64 attempts with fewer than two usable fragments. |
| 782 | `efs: read rounds ino=%llu rounds=%u ms=%llu` | None. | None. New maximum round count above the initial four. |
| 786 | `efs: read slow ino=%llu ms=%llu rounds=%u slow_reads=%llu` | None. | None. Read took more than 8,000 ms. |
| 879 | `efs: fetch published ino=%llu ci=%u rc=%d then pull rc=%d rc=%d map before gen=%llx nd=%u seq=%llx (%d) after gen=%llx nd=%u seq=%llx (%d)` | First fetch error (`rc`), successful pull (`prc = EFS_OK`), then second fetch error (`rc2`). Fetch codes come from `fetch_published_once`. | None. Retry failed and more than one second elapsed since last print. |
| 978 | `efs: merge base norow ino=%llu ci=%u n=%llu` | No code printed. Absent mapping subsequently returns `EFS_OK`. | None. Observation requested, row absent and more than one second since last print. |
| 1056 | `read: I25 node %u refused fragment ino=%llu ci=%u fi=%u` | `EFS_GET_CHUNK_INTEGRITY` → `EFS_ERR_CHECKSUM` | None. Single GET receives integrity refusal. |
| 1927 | `efs: read hole ino=%llu ci=%u holes=%llu` | No code printed. Hole branch sets `EFS_OK`. | None. Row absent outside in-flight PUT branch, rate-limited to one line per second. |
| 3156 | `efs: read ino=%llu ci=%u..%u layout pull rc=%d, failing read instead of zero-filling` | Non-OK `prc` from aside preparation or layout pull, forwarded as the read error. | None. Failed refresh without usable cached fallback. |
