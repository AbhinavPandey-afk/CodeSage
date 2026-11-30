# Reliability Item 1 — IMPORTS relationship correctness (offline; uncommitted)

Baseline = committed `HEAD` (`5bdd97d`: Phase 3 + docs). "After" = working tree. Nothing here connected to, read from or wrote to Neo4j.
Date: 2026-10-12.

## What was wrong
Every parser created an import-statement symbol and then emitted the `IMPORTS` relationship with **no target**, only the dotted name.
`resolver.py` then bound it by `qualified_name == dotted`, using a dictionary in which the *last* symbol indexed under that name wins.
Because import symbols of the same dotted name exist in many files (`os`, `pytest`, `flask`, …), the edge from file A often ended on
the `os` node of file B. About half of all `IMPORTS` edges were cross-file in every repository measured.

## What changed
* `parsing/parsers/{python,java,javascript,typescript,cpp}/parser.py`: `add_import` now (1) gives each import **statement** a unique
  id through `dedupe_symbol_id` (two `require('x')` on one line used to collapse into one node) and (2) emits the `IMPORTS`
  relationship with `target_id` set to that symbol. Source stays the container (the file, or the function for a function-scoped import).
* `parsing/ir/resolver.py`: the repo-wide name matching for non-CALLS/INHERITS relationships (`_legacy_resolve`) is removed. CONTAINS and
  IMPORTS pass through already bound; an unbound relationship of any other type stays unresolved (confidence capped at 0.35).
* `graph/queries/relationship.py`: `IMPORTS` removed from `_DIRECT_REL_TYPES` (it was already excluded from the path types). An `IMPORTS`
  edge can only legitimately join a file to its own import node, never two explorer entities, and this also stops any legacy edge that
  already sits in an old Neo4j graph from producing a false DIRECT result.
* `backend/tests/test_imports_relationships.py`: 12 new tests. Against the pre-fix code, 11 of them fail (the 12th, "two files that
  both import `os` are not directly related", is an invariant guard that also passed before, because the old bug joined a file to a
  foreign *import node*, not to another file; the test that exposes it is the legacy-edge one).
* Not touched: `graph/loader.py` (it already writes exactly the resolved edges), the Neo4j schema, frontend, LLM, history, other analysis.

## Measured accounting (`scripts/imports_eval.py`, per repository; files in this directory)

| Repository | Import statements | Distinct import nodes (before → after) | IMPORTS edges (before → after) | Cross-file IMPORTS edges (before → after) | Unbound |
|---|---:|---:|---:|---:|---:|
| Flask | 648 | 648 → 648 | 648 → 648 | **325 → 0** | 0 |
| Spring PetClinic | 471 | 471 → 471 | 471 → 471 | 265 → 0 | 0 |
| requests | 578 | 578 → 578 | 578 → 578 | 218 → 0 | 0 |
| black | 1,188 | 1,188 → 1,188 | 1,188 → 1,188 | 584 → 0 | 0 |
| hackathon-starter (JS) | 218 | **217 → 218** | **217 → 218** | 118 → 0 | 0 |

* Flask: 648 import statements ↔ 648 distinct nodes ↔ 648 `IMPORTS` edges; 596 start at a File, 52 at the function that contains a
  function-scoped import. Expected result reached without forcing: the counts were already 648/648 before; what changed is where the edges end.
* hackathon-starter was the only repository where the numbers differed: one pair of imports shared an id (same statement text on the
  same line), so the graph would have silently merged two statements into one node. Now 218 = 218.

## Effect on relationship queries and findings
* Direct-relationship pairs (the set `find_relationship`'s DIRECT check can return), Flask: code↔code 1,796 → 1,796 and code↔file
  592 → 592 (unchanged). The pairs that disappear are only those involving an **import node**: file↔import 596 → 0 and code↔import
  52 → 0 (these were "file is directly related to its own import statement" results, plus, in old graphs, to *another file's* import
  node: 325 pairs on Flask).
* Indirect (path) relationships were never affected (they never used `IMPORTS`).
* Offline Flask evaluation vs the stored Phase 3 outputs: the five labelled call-resolution results (Flask A/B, Java P1/P2/P3) are
  **identical**; the downstream stand-in output is **identical** (components/relationships, 41 findings, 1 proposal, flow sizes,
  impact, `blog.index`); graph block identical (2,353 nodes, `IMPORTS` 648, `CALLS` 854). Findings were not affected because the
  analysis engines read import *symbols* by name (third-party dependencies, terminal reasons), never `IMPORTS` edges.
* One deliberate loss: in the old graphs a few `IMPORTS` edges landed on real **definitions** (requests 3, black 16; none in Flask,
  PetClinic or hackathon-starter), e.g. `from tests.util import assert_format` → function `tests.util.assert_format`. They were
  accurate, but only because the dotted text happened to equal a qualified name (the same last-writer-wins lookup that produced the
  wrong edges). A deliberate "import binds this repository definition/module" link would use the Python parser's `bound_path` with the
  resolver's import rules; that is a new relationship semantic and is **not** part of this item.

## Tests
`224 passed` (212 existing + 12 new), five parser suites `44 passed`; frontend `tsc` exit 0, lint 0 errors / 3 warnings (unchanged),
production build exit 0 (frontend files untouched).

## Limitations
* The graph still has no File→File "imports module" edge: `IMPORTS` goes from a file/function to its own import-statement node.
* JavaScript/TypeScript/C++ import symbols still record only the module specifier / include path (no imported names).
* Unit-level and stand-in evidence only; the live Aura graph was neither read nor changed.

## Live-graph migration (NOT performed; for your decision)
Existing Neo4j subgraphs (one per past ingest, each with its own `repo_id`) still hold the wrong edges and, for repositories ingested
before the Phase 2 parser fix, bogus duplicate import nodes. Options:
1. **Re-ingest** the repository (recommended). It creates a new `repo_id`; the old subgraph stays until separately removed.
2. In-place repair per `repo_id`, run first as read-only counts. These statements are documented, not executed:
```cypher
// 1. how many wrong edges? (read-only)
MATCH (a:Symbol {repo_id:$id})-[r:IMPORTS]->(b:Symbol {repo_id:$id}) WHERE a.file_path <> b.file_path RETURN count(r);
// 2. remove them
MATCH (a:Symbol {repo_id:$id})-[r:IMPORTS]->(b:Symbol {repo_id:$id}) WHERE a.file_path <> b.file_path DELETE r;
// 3. recreate each import statement's own edge from its file (a function-scoped import is attached to the file, losing the owning function)
MATCH (i:Import {repo_id:$id}) MATCH (f:File {repo_id:$id, file_path:i.file_path})
MERGE (f)-[r:IMPORTS {source_line:i.start_line}]->(i) SET r.confidence = 1.0, r.source_file = i.file_path;
```
The query layer is already safe against the legacy edges (IMPORTS is no longer a direct relationship type), so nothing breaks if
migration is postponed.

## Reproduce (from `backend/`, Git Bash)
```bash
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider                                   # 224 passed
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_imports_relationships.py   # 12 passed
E=../project_audit_2026_10_11; F=workspace/526e8042-1b3f-414e-9959-117464f02e02
.venv/Scripts/python.exe $E/scripts/imports_eval.py $F                                       # "after" numbers
# "before": extract the committed tree and run the same script from there
git -C .. archive HEAD backend | tar -x -C <scratch> ; (cd <scratch>/backend && <venv python> <abs>/scripts/imports_eval.py <abs>/backend/$F)
```
