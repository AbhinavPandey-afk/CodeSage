# Reliability Item 2 — deterministic traversal and selection ordering (offline; uncommitted)

Baseline = the Item 1 working tree (engines unchanged from `HEAD`); "after" = Item 1 + Item 2. Item 1 (IMPORTS) and Item 2 touch
disjoint files and can be reviewed/committed independently. Nothing connected to Neo4j; every run used the in-memory stand-in
(`backend/tests/support/graph_standin.py`). Date: 2026-10-12.

## Ordering rules (exact)
| Where | Rule |
|---|---|
| `execution_flow/engine.py` `_edge_order`, used by `_build_children` | When a symbol has more resolved callees than the per-hop cap (3): **confidence descending** (rounded to 6 d.p.); ties → **callee qualified name ascending** (plain string order, A→Z, uppercase before lowercase); ties → **call-site line ascending** (earlier call in the caller first); ties → **callee uid ascending**. A total order, so database row order cannot matter. Callees that are not function/method symbols (no qualified name in the metadata) sort by their uid string. |
| `execution_flow/engine.py` `_fetch_call_adjacency` | Query now ends `ORDER BY src, dst, source_line` (defence in depth; the sort above is the guarantee). |
| `execution_flow/engine.py` `detect_entry_points` | Sorted by (qualified name, uid) — uid only breaks ties between same-named symbols. |
| `smells/detector.py` dead-code query | `ORDER BY line_count DESC, qname ASC, file_path ASC, start_line ASC` **before** `LIMIT 20`: the 20 **largest** uncalled functions/methods, then name/file/line. Detection rules and the limit are unchanged. |
| `optimization/engine.py` `_top_symbol_uid` | `ORDER BY degree DESC, s.qualified_name ASC, s.uid ASC LIMIT 1`: highest CALLS\|INHERITS degree; tie → smallest qualified name; tie → smallest uid. Risk scoring and proposal rules are unchanged. |

The Cypher edits are standard (`ORDER BY` on returned aliases / on `s` after `WITH s, count(r) AS degree`) but could **not** be run against
a real database in this task (no Neo4j access); only the stand-in executed them. See "Limitations".

## New tests (`backend/tests/test_determinism.py`, 8 tests; 50 fixed seeds each, 40+ distinct permutations checked)
| Test | Observable guarantee |
|---|---|
| `test_branch_cap_keeps_highest_confidence_then_name_then_line` | with ties, the kept hops and their order are exactly (0.95 callee, then the 0.9 group A→Z, then same-callee by line); a low-confidence callee that sorts first alphabetically is not kept; `children_omitted` discloses the rest |
| `test_shuffled_adjacency_gives_exactly_the_same_tree` | the full child tree (two levels, with ties and a repeated callee) is byte-identical for 50 shuffles of the adjacency lists |
| `test_stand_in_flow_output_is_identical_when_rows_are_shuffled` | full flow reports (observed trees) for every entry point of a synthetic repo are identical across 50 shuffled stand-in graphs (node/edge storage order and every result set shuffled) |
| `test_traversal_limits_cycles_and_terminal_reasons_hold_under_shuffling` | branch cap 3, `children_omitted`, depth limit (`DEPTH_LIMIT` at depth 5) and `NO_RESOLVED_CALLEES` leaves are unchanged under shuffling |
| `test_mutually_recursive_calls_terminate_and_do_not_depend_on_row_order` | a call cycle is cut (not followed) and the tree is identical across 20 shuffles |
| `test_dead_code_selection_under_the_limit_is_stable_across_input_orders` | 30 candidates, limit 20: the selected list is identical for 51 orderings; called/decorated/`test_`/dunder symbols are never selected; the selection is the 20 largest |
| `test_optimization_representative_symbol_is_stable_when_degrees_tie` | with `find`/`save` tied on degree, the same symbol (smaller qualified name) is chosen for 51 orderings |
| `test_optimization_proposals_and_proposed_flow_are_stable_across_row_orders` | proposals (id, finding id, goal, risk, confidence, representative impact) and the observed + PROPOSED flow are identical for 51 orderings |

Against copies of the three engine files reverted to `HEAD`, 7 of these 8 tests fail (the cycle test is a guard that cycle handling
did not change). Existing tests are unchanged and pass: the 15 execution-flow tests (limits, terminal reasons, cycles, hop budget,
branch-limit disclosure, PROPOSED splice), the optimization and smell tests.

## Acceptance run: 20 Flask entry points × 61 orderings × 3 hash-seed processes
`scripts/determinism_acceptance.py`; each ordering is a seeded shuffle of the node/edge storage and of every query result (seed `None`
= insertion order, plus 60 seeds). Processes ran with `PYTHONHASHSEED` = 0, 7, 424242.

| Output category | Distinct outputs over 61 orderings — before | after |
|---|---:|---:|
| flow-size vectors (20 entry points) | 57 | **1** |
| full flow trees (observed + proposed, every hop field) | 61 | **1** |
| dead-code candidates selected | 61 | **1** |
| findings as a set (id, type, severity, confidence) | 61 | **1** |
| proposals (ids, risk, confidence, representative symbol) | 1 | 1 |
| findings, as an ordered list | 61 | 42 ← not in scope, see below |
| architecture component / relationship order | 2 | 2 ← not in scope, see below |

Before: 5 of 20 entry points changed size with row order (e.g. `auth.login` 4–10 nodes, `blog.update` 5–11). After: **0 entry points vary**.
Flow-size vector (entry points in qualified-name order) and its SHA-256, identical in all three processes:

```
[3, 1, 1, 1, 1, 2, 3, 1, 4, 8, 4, 4, 5, 4, 5, 1, 1, 1, 1, 1]
sha256 917db1930baddfd7953dda4ed3215d386c434f604b344460335ff43aa10008fe
digest of the complete flow output (every hop, 20 entry points): 67d871a19d7a4bd1
```
Raw outputs: `before_engine_changes.json`, `final_hashseed_{0,7,424242}.json`.

## Before / after on Flask (same stand-in, insertion order; `downstream_item{1,2}_engines.json`)
| Metric | Item 1 engines | Item 2 engines | Why |
|---|---|---|---|
| Flow sizes, sorted | 1×10,2,3,3,4,4,5,5,8,9,9 | 1×10,2,3,3,4,4,4,4,5,5,8 | only `auth.login` and `auth.register` changed, 9 → 4 nodes each (below) |
| Findings (total, severity, tiers, types, the 12 non-dead-code findings) | 41; 0/12/29 | identical | detection rules untouched |
| Dead-code candidates | 20 (storage-order sample) | 20 (the 20 largest) | only **1 of 20** is common: the old 20 were whichever rows came first, so overlap is chance |
| Proposals / representative symbol | 1 HIGH | identical | no tie occurs on this graph; the tie rule only matters in the synthetic test |
| Architecture (8 components, 6 relationships) | | identical | |
| Impact: `test_client` 27 (HIGH), `test_request_context` 8 (MEDIUM), `blog.update` 0 (LOW) | | identical | impact reads no ordered/limited query |

`auth.login` has five equally confident (0.90) resolved callees (`flash`, `get_db`, `redirect`, `url_for`, …) and the branch cap keeps three.
The old code kept whichever three the database returned first (`get_db`, `redirect`, `url_for`, which expands into the nine-node
`url_for → Flask.url_for → …` chain); the new rule keeps the first three by name (`db.get_db`, `helpers.flash`, `helpers.redirect`), so the tree
is 4 nodes and `omitted=2` discloses the cut. **Both are samples of the same call tree; neither is more correct.** The new one is simply
reproducible. The rule you specified is name-based; a call-site-order rule (earliest call in the function body first) would arguably read more
naturally and is a one-line change if you prefer it.

**Deterministic ≠ correct.** The dead-code list is now the 20 largest uncalled functions, and several are public Flask API that users call
(`Flask.run`, `stream_with_context`, `Config.from_file`, `copy_current_request_context`, …): likely false positives for a library. Their
confidence is already low and flagged `DYNAMIC_DISPATCH_RISK`, and the detection rules were deliberately not changed here, but the list is a
reproducible set of leads, not verified dead code.

## Verification
* Backend: **232 passed** (224 after Item 1 + 8 new); five parser suites **44 passed**; Item 1 tests (12) and the resolver / typed-receiver /
  execution-flow / optimization / smell suites pass.
* Frontend (untouched): `tsc` exit 0; lint 0 errors, 3 warnings (unchanged); production build exit 0.
* Call-resolution results (Flask A/B, Java P1/P2/P3) identical to Phase 3; frozen Java label hashes intact.
* Item 1 intact: Flask 648 import statements = 648 nodes = 648 `IMPORTS` edges, 0 cross-file.
* Neo4j: never accessed. Tests and the acceptance script also ran with `NEO4J_URI` pointed at a dead address and succeeded.
* No file under `frontend/`, `app/`, `ai/`, `graph/loader.py`, `analysis/history`, `analysis/impact` or `analysis/reconstruction` was changed.

## Remaining nondeterminism (found, deliberately NOT fixed — outside the three named sites)
1. **Architecture order.** `reconstruct_architecture` sorts relationships by `call_count` only; Flask has two relationships tied at 6, so
   their order follows row order (2 distinct orders). The same function ranks components with ties broken by arbitrary order (and selects via a
   `set`); it only matters when sizes tie. Consumers: violation order, optimization proposal order/ids (`opt-0…` are positional), and the
   service component used for the PROPOSED flow (`service_components[0]`).
2. **Findings list order.** Detectors for god classes and large functions order by `method_count` / `line_count` only. On Flask 4 god-class,
   7 + 9 large-function findings tie within their severity. The *set* of findings is stable (1 distinct); the frontend's own sort
   (severity, then confidence) hides most of this in the UI.
Both are ordering-only fixes (add tie-break keys) and could be a small follow-up; I did not touch `analysis/reconstruction` or the other
detectors because they were outside the stated scope.

## Limitations
* The new Cypher (`ORDER BY` clauses) was exercised only through the stand-in, which implements a small `ORDER BY`/`LIMIT` subset; it has not been
  executed on Neo4j. The stand-in matches the live database for everything but tie order (shown in Phase 2 reviews).
* Name-ascending selection is deterministic but arbitrary with respect to usefulness (see `auth.login`).
* "50 orderings" are random shuffles of storage and result order, not an exhaustive proof; combined with total-order sort keys they cover the
  mechanism, and the unit tests cover the rule itself.

## Reproduce (from `backend/`)
```bash
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider                                    # 232 passed
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_determinism.py          # 8 passed
F=workspace/526e8042-1b3f-414e-9959-117464f02e02; E=../project_audit_2026_10_11
for hs in 0 7 424242; do PYTHONHASHSEED=$hs .venv/Scripts/python.exe $E/scripts/determinism_acceptance.py $F --orderings 60; done
.venv/Scripts/python.exe $E/scripts/downstream_standin.py $F                                  # Item 2 metrics
# Item 1 engines for comparison: copy backend/ to a scratch dir, `git show HEAD:backend/<file>` over the three engine files, run the same scripts there
```
