"""IMPORTS relationships belong to the importing file and are never matched by name.

Background: parsers used to emit IMPORTS with no target and the resolver bound it to whichever import symbol of that dotted
name was indexed last, so roughly half of all IMPORTS edges ended on ANOTHER file's import node (Flask: 325 of 648).
Now every parser binds the edge to the import symbol it just created in the same file.
"""
import re
from pathlib import Path

import pytest

import graph.queries.relationship as relationship_query
from parsing.ir.models import Relationship, RelationshipType, Symbol, SymbolType
from parsing.ir.resolver import resolve_relationships
from parsing.parsers.cpp.parser import CppParser
from parsing.parsers.java.parser import JavaParser
from parsing.parsers.javascript.parser import JavaScriptParser
from parsing.parsers.python.parser import PythonParser
from parsing.parsers.typescript.parser import TypeScriptParser

# language -> (parser, file name, source, minimum number of import statements it contains)
SAMPLES = {
    "python": (PythonParser, "pkg/a.py", "import os\nfrom pkg.mod import thing\n\ndef f():\n    import json\n", 3),
    "java": (JavaParser, "src/A.java", "package p;\nimport java.util.List;\nimport static a.B.c;\npublic class A {}\n", 2),
    "javascript": (JavaScriptParser, "web/a.js",
                   "import { a } from './x';\nconst fs = require('fs');\nconst p = require('x'), q = require('x');\n", 4),
    "typescript": (TypeScriptParser, "web/a.ts", "import { A } from './a';\nimport B from 'b';\n", 2),
    "cpp": (CppParser, "src/a.cpp", '#include <vector>\n#include "local.h"\nint main() { return 0; }\n', 2),
}


def _parse(tmp_path: Path, parser_cls, rel_path: str, source: str):
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding="utf-8")
    return parser_cls().parse_file(target, tmp_path)


@pytest.mark.parametrize("language", sorted(SAMPLES))
def test_every_imports_relationship_targets_an_import_symbol_of_the_importing_file(tmp_path, language):
    parser_cls, rel_path, source, minimum = SAMPLES[language]
    pf = _parse(tmp_path, parser_cls, rel_path, source)
    by_id = {s.id: s for s in pf.symbols}
    import_symbols = [s for s in pf.symbols if s.symbol_type == SymbolType.IMPORT]
    imports = [r for r in pf.relationships if r.relationship_type == RelationshipType.IMPORTS]

    assert len(import_symbols) >= minimum
    assert len(imports) == len(import_symbols)  # one relationship per import statement
    assert len({s.id for s in import_symbols}) == len(import_symbols)  # no two statements share a node id
    for rel in imports:
        assert rel.target_id is not None  # bound by the parser, not left for name matching
        target = by_id[rel.target_id]
        assert target.symbol_type == SymbolType.IMPORT
        assert target.file_path == rel.source_file == pf.file_path  # the importing file's own statement
        assert target.name == rel.target_name
        assert by_id[rel.source_id].file_path == pf.file_path  # source is the file or a function inside it
    assert {r.target_id for r in imports} == {s.id for s in import_symbols}  # every statement is the target of one


def test_two_require_calls_on_one_line_stay_two_distinct_import_nodes(tmp_path):
    pf = _parse(tmp_path, JavaScriptParser, "web/a.js", "const p = require('x'), q = require('x');\n")
    imports = [s for s in pf.symbols if s.symbol_type == SymbolType.IMPORT]
    assert len(imports) == 2 and len({s.id for s in imports}) == 2


def test_function_scoped_import_is_owned_by_the_function_but_still_targets_its_own_statement(tmp_path):
    pf = _parse(tmp_path, PythonParser, "pkg/a.py", "def f():\n    import json\n")
    by_id = {s.id: s for s in pf.symbols}
    rel = next(r for r in pf.relationships if r.relationship_type == RelationshipType.IMPORTS)
    assert by_id[rel.source_id].symbol_type == SymbolType.FUNCTION
    assert by_id[rel.target_id].file_path == "pkg/a.py"


# ---- resolver ------------------------------------------------------------------------------------------------


def _two_files_importing_os(tmp_path):
    symbols, rels = [], []
    for rel_path, source in (("pkg/a.py", "import os\n"), ("pkg/b.py", "import os\nimport sys\n")):
        pf = _parse(tmp_path, PythonParser, rel_path, source)
        symbols += pf.symbols
        rels += pf.relationships
    return symbols, resolve_relationships(symbols, rels)


def test_resolver_keeps_each_file_import_edge_on_its_own_import_node(tmp_path):
    symbols, resolved = _two_files_importing_os(tmp_path)
    by_id = {s.id: s for s in symbols}
    imports = [r for r in resolved if r.relationship_type == RelationshipType.IMPORTS]
    assert len(imports) == 3
    assert all(by_id[r.target_id].file_path == r.source_file for r in imports)  # zero cross-file IMPORTS edges
    os_targets = {r.target_id for r in imports if r.target_name == "os"}
    assert len(os_targets) == 2  # the two `import os` statements are two nodes, not one shared node


def test_resolver_never_binds_an_unbound_imports_relationship_by_name(tmp_path):
    symbols, _ = _two_files_importing_os(tmp_path)
    stray = Relationship(source_id="pkg.a", target_id=None, target_name="os", relationship_type=RelationshipType.IMPORTS,
                         source_file="pkg/a.py", source_line=1, confidence=1.0)
    [out] = resolve_relationships(symbols, [stray])
    assert out.target_id is None and out.confidence <= 0.35  # no repo-wide name guess exists any more


# ---- relationship query ----------------------------------------------------------------------------------------


class _FakeSession:
    """Just enough of the three read queries in graph/queries/relationship.py:find_relationship."""

    def __init__(self, nodes, edges):
        self.nodes, self.edges = nodes, edges  # nodes: uid -> Symbol; edges: list of (src_uid, dst_uid, type)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def _rel_row(self, edge):
        src, _dst, kind = edge
        return {"rel_type": kind, "start_uid": src, "source_file": None, "source_line": 1, "confidence": 1.0}

    def run(self, query, **params):
        class Result:
            def __init__(self, rows):
                self.rows = rows

            def single(self):
                return self.rows[0] if self.rows else None

            def data(self):
                return self.rows

        a, b = params["source_uid"], params["target_uid"]
        if "shortestPath" in query:
            allowed = set(re.search(r"\[:([A-Z|]+)\*", query).group(1).split("|"))
            queue, seen = [(a, [a], [])], {a}
            while queue:
                node, path, rels = queue.pop(0)
                if node == b and rels:
                    return Result([{"path_nodes": [{"uid": u, "qualified_name": self.nodes[u].qualified_name} for u in path],
                                    "path_rels": [self._rel_row(e) for e in rels]}])
                for edge in self.edges:
                    if edge[2] not in allowed or node not in edge[:2]:
                        continue
                    nxt = edge[1] if edge[0] == node else edge[0]
                    if nxt not in seen:
                        seen.add(nxt)
                        queue.append((nxt, path + [nxt], rels + [edge]))
            return Result([])
        if "startNode(r).uid AS start_uid" in query:
            allowed = set(re.search(r"-\[r:([A-Z|]+)\]-", query).group(1).split("|"))
            return Result([self._rel_row(e) for e in self.edges if e[2] in allowed and {e[0], e[1]} == {a, b}])
        sa, sb = self.nodes[a], self.nodes[b]
        return Result([{"a_uid": a, "a_type": sa.symbol_type.value, "a_qname": sa.qualified_name, "a_file": sa.file_path,
                        "b_uid": b, "b_type": sb.symbol_type.value, "b_qname": sb.qualified_name, "b_file": sb.file_path}])


def _graph_from(symbols, resolved, extra_edges=()):
    nodes = {f"R:{s.id}": s for s in symbols}
    edges = [(f"R:{r.source_id}", f"R:{r.target_id}", r.relationship_type.value.upper()) for r in resolved if r.target_id]
    return nodes, edges + list(extra_edges)


@pytest.fixture
def two_os_files(tmp_path, monkeypatch):
    symbols, resolved = _two_files_importing_os(tmp_path)
    by_name = {(s.file_path, s.name): f"R:{s.id}" for s in symbols if s.symbol_type in (SymbolType.FILE, SymbolType.IMPORT)}

    def install(extra_edges=()):
        nodes, edges = _graph_from(symbols, resolved, extra_edges)
        monkeypatch.setattr(relationship_query, "get_driver", lambda: type("D", (), {"session": lambda self: _FakeSession(nodes, edges)})())

    return install, by_name


def test_two_files_that_both_import_os_are_not_directly_related(two_os_files):
    install, uid = two_os_files
    install()
    file_a, file_b = uid[("pkg/a.py", "a.py")], uid[("pkg/b.py", "b.py")]
    result = relationship_query.find_relationship("R", file_a, file_b)
    assert result.connected is False and result.relationship_kind is None and result.steps == []


def test_a_legacy_cross_file_imports_edge_cannot_create_a_direct_relationship(two_os_files):
    # Simulates a graph ingested before the fix: file A's IMPORTS edge ends on file B's `os` import node.
    install, uid = two_os_files
    legacy = (uid[("pkg/a.py", "a.py")], uid[("pkg/b.py", "os")], "IMPORTS")
    install(extra_edges=[legacy])
    file_a, file_b = uid[("pkg/a.py", "a.py")], uid[("pkg/b.py", "b.py")]
    assert relationship_query.find_relationship("R", file_a, file_b).connected is False
    # ...and selecting that foreign import node directly no longer reports a DIRECT relationship either
    assert relationship_query.find_relationship("R", file_a, uid[("pkg/b.py", "os")]).connected is False


def test_direct_relationship_types_no_longer_include_imports():
    assert "IMPORTS" not in relationship_query._DIRECT_REL_TYPES.split("|")
    assert "IMPORTS" not in relationship_query._PATH_REL_TYPES.split("|")
    assert set(relationship_query._DIRECT_REL_TYPES.split("|")) == {"CALLS", "INHERITS", "CONTAINS"}
