"""Offline IMPORTS accounting + direct-relationship pair counts for a workspace, using the code tree in cwd
(parsers, resolver and graph/queries/relationship.py of THAT tree). Never connects to Neo4j: edges are built the way
graph/loader.py writes them (resolved relationships only, MERGE on (source, target, type, line)).

Usage (from a backend/ directory):  python imports_eval.py <workspace> [--json out.json]
Reports, per workspace:
  import_statements        IMPORT symbols produced by the parsers
  imports_relationships    raw IMPORTS relationships emitted
  distinct_import_nodes    distinct import symbol ids (== statements when ids are unique)
  imports_edges            IMPORTS edges in the graph
  cross_file_imports_edges edges whose target import node lives in a different file than the edge's source
  unbound_imports          IMPORTS relationships left without a target
  direct_pairs_*           unordered node pairs that find_relationship's DIRECT check would report, by endpoint kinds,
                           using this tree's _DIRECT_REL_TYPES
"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from app.services.graph_pipeline import _parse_workspace  # noqa: E402
from graph.queries import relationship as rq  # noqa: E402
from parsing.ir.models import RelationshipType as RT  # noqa: E402
from parsing.ir.models import SymbolType  # noqa: E402
from parsing.ir.resolver import resolve_relationships  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("workspace", type=Path)
ap.add_argument("--json", type=Path)
a = ap.parse_args()

pfs = _parse_workspace(a.workspace)
symbols = [s for p in pfs for s in p.symbols]
rels = [r for p in pfs for r in p.relationships]
by = {s.id: s for s in symbols}
resolved = resolve_relationships(symbols, rels)

edges = {}
for r in resolved:
    if r.target_id is not None:
        edges[(r.source_id, r.target_id, r.relationship_type.value.upper(), r.source_line)] = r

imports_edges = [k for k in edges if k[2] == "IMPORTS"]
cross = [k for k in imports_edges if by[k[1]].file_path != by[k[0]].file_path]
direct_types = set(rq._DIRECT_REL_TYPES.split("|"))
kind = lambda s: "import" if s.symbol_type == SymbolType.IMPORT else "file" if s.symbol_type == SymbolType.FILE else "code"
pairs = collections.defaultdict(set)
for (src, dst, typ, _line) in edges:
    if typ in direct_types and src != dst:
        pairs[frozenset((src, dst))].add(typ)
kinds = collections.Counter(tuple(sorted((kind(by[x]) for x in p))) for p in pairs)
cross_file_pairs_with_import_node = sum(
    1 for p in pairs if any(by[x].symbol_type == SymbolType.IMPORT for x in p) and len({by[x].file_path for x in p}) > 1)

out = {
    "import_statements": sum(1 for s in symbols if s.symbol_type == SymbolType.IMPORT),
    "imports_relationships": sum(1 for r in rels if r.relationship_type == RT.IMPORTS),
    "distinct_import_nodes": len({s.id for s in symbols if s.symbol_type == SymbolType.IMPORT}),
    "imports_edges": len(imports_edges),
    "cross_file_imports_edges": len(cross),
    "unbound_imports": sum(1 for r in resolved if r.relationship_type == RT.IMPORTS and r.target_id is None),
    "direct_rel_types": sorted(direct_types),
    "direct_pairs_by_endpoint_kinds": {"+".join(k): v for k, v in sorted(kinds.items())},
    "direct_pairs_linking_an_import_node_of_another_file": cross_file_pairs_with_import_node,
}
text = json.dumps(out, indent=1)
print(text)
if a.json:
    a.json.write_text(text, encoding="utf-8")
