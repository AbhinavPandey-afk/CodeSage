"""In-memory stand-in for the read queries the analysis engines send to Neo4j. TEST/EVALUATION SUPPORT ONLY: it never
connects to anything, and it is built from parser output (symbols + resolved relationships) with the same write semantics
as graph/loader.py (resolved relationships only; one edge per (source, target, type, source_line)).

Its purpose is to exercise engines whose behaviour depends on the ORDER in which a database returns rows. A real database
may return rows of a query without ORDER BY in any order, and may break ties in an ORDER BY in any order, so:

  * with `shuffle_seed=None`  rows come back in graph insertion order (a stable, boring order);
  * with `shuffle_seed=<int>` every result set is first shuffled (seeded), and the underlying node/edge storage order is
    shuffled too; THEN the query's own `ORDER BY` (if any) is applied as a STABLE sort, then `LIMIT`.
    Rows tied under the query's ORDER BY therefore stay in shuffled order -- exactly the freedom a database has -- so an
    output that is identical across seeds is identical because the *query and engine* fully determine it.

`ORDER BY` support is deliberately small: comma-separated `name [ASC|DESC]` items, where `name` is a returned alias or a
property reference whose last segment is a key of the row (`s.qualified_name` -> `qualified_name`). Only the queries the
engines actually send are implemented; anything else raises NotImplementedError so a new query cannot silently pass.
"""
from __future__ import annotations

import collections
import random
import re
from pathlib import Path

from parsing.ir.models import RelationshipType, Symbol, SymbolType
from parsing.ir.resolver import resolve_relationships

REPO = "R"

_ENGINE_MODULES = (
    "analysis.execution_flow.engine", "analysis.impact.engine", "analysis.optimization.engine",
    "analysis.reconstruction.engine", "analysis.smells.detector",
)


class StandInGraph:
    def __init__(self, symbols: list[Symbol], relationships, shuffle_seed: int | None = None):
        resolved = resolve_relationships(symbols, relationships)
        self.rng = random.Random(shuffle_seed) if shuffle_seed is not None else None
        self.nodes: dict[str, dict] = {}
        for s in symbols:
            uid = f"{REPO}:{s.id}"
            self.nodes[uid] = {
                "uid": uid, "id": s.id, "repo_id": REPO, "symbol_type": s.symbol_type.value, "name": s.name,
                "qualified_name": s.qualified_name, "file_path": s.file_path, "start_line": s.start_line,
                "end_line": s.end_line, "language": s.language.value, "decorators": s.decorators,
                "unresolved_call_targets": None,
            }
        self.edges: dict[tuple, dict] = {}
        unresolved: dict[str, list[str]] = collections.defaultdict(list)
        for r in resolved:
            if r.target_id is None:
                if r.relationship_type == RelationshipType.CALLS:
                    unresolved[f"{REPO}:{r.source_id}"].append(r.target_name)
                continue
            key = (f"{REPO}:{r.source_id}", f"{REPO}:{r.target_id}", r.relationship_type.value.upper(), r.source_line)
            self.edges[key] = {"src": key[0], "dst": key[1], "type": key[2], "source_file": r.source_file,
                               "source_line": r.source_line, "confidence": r.confidence}
        for uid, targets in unresolved.items():
            self.nodes[uid]["unresolved_call_targets"] = targets
        if self.rng is not None:  # storage order is arbitrary in a real database
            items = list(self.nodes.items())
            self.rng.shuffle(items)
            self.nodes = dict(items)
            edge_items = list(self.edges.items())
            self.rng.shuffle(edge_items)
            self.edges = dict(edge_items)
        self.inc: dict[str, list[dict]] = collections.defaultdict(list)
        for e in self.edges.values():
            self.inc[e["dst"]].append(e)
        self.calls = [e for e in self.edges.values() if e["type"] == "CALLS"]
        self.file_nodes = [n for n in self.nodes.values() if n["symbol_type"] == "file"]

    # ---- construction helpers --------------------------------------------------------------------------
    @classmethod
    def from_parsed_files(cls, parsed_files, shuffle_seed: int | None = None) -> "StandInGraph":
        return cls([s for p in parsed_files for s in p.symbols], [r for p in parsed_files for r in p.relationships], shuffle_seed)

    @classmethod
    def from_workspace(cls, workspace: Path, shuffle_seed: int | None = None) -> "StandInGraph":
        from app.services.graph_pipeline import _parse_workspace
        return cls.from_parsed_files(_parse_workspace(workspace), shuffle_seed)

    def reseeded(self, parsed_files, shuffle_seed: int | None) -> "StandInGraph":
        return StandInGraph.from_parsed_files(parsed_files, shuffle_seed)

    def degree(self, uid: str, types=None) -> int:
        n = 0
        for e in self.edges.values():
            if (e["src"] == uid or e["dst"] == uid) and (types is None or e["type"] in types):
                n += 1
        return n

    # ---- result post-processing: arbitrary order, then the query's ORDER BY (stable), then LIMIT -----------
    def finish(self, rows: list[dict], query: str, params: dict) -> list[dict]:
        rows = list(rows)
        if self.rng is not None:
            self.rng.shuffle(rows)
        m = re.search(r"ORDER BY (.+?)(?: LIMIT\b|$)", query)
        if m:
            items = [i.strip() for i in m.group(1).split(",")]
            for item in reversed(items):  # stable multi-key sort: least significant key first
                parts = item.split()
                desc = len(parts) > 1 and parts[1].upper() == "DESC"
                key = parts[0].split(".")[-1]
                rows.sort(key=lambda r, k=key: r[k], reverse=desc)
        m = re.search(r"LIMIT (\$\w+|\d+)", query)
        if m:
            limit = params[m.group(1)[1:]] if m.group(1).startswith("$") else int(m.group(1))
            rows = rows[:limit]
        return rows


class _Result:
    def __init__(self, rows): self._rows = rows
    def data(self): return self._rows
    def single(self): return self._rows[0] if self._rows else None


class _Session:
    def __init__(self, g: StandInGraph): self.g = g
    def __enter__(self): return self
    def __exit__(self, *a): return False

    def run(self, q: str, **p):
        g, N = self.g, self.g.nodes
        q = " ".join(q.split())
        fin = lambda rows: _Result(g.finish(rows, q, p))
        if "MATCH (f:File {repo_id: $repo_id}) RETURN f.file_path AS file_path" in q:
            return fin([{"file_path": n["file_path"]} for n in g.file_nodes])
        if "WHERE s.symbol_type IN ['class', 'function', 'method'] RETURN s.file_path AS file_path" in q:
            return fin([{"file_path": n["file_path"], "qualified_name": n["qualified_name"], "symbol_type": n["symbol_type"],
                         "decorators": n["decorators"]} for n in N.values() if n["symbol_type"] in ("class", "function", "method")])
        if "symbol_type: 'import', file_path: $file_path" in q:
            return fin([{"dotted": d} for d in dict.fromkeys(n["name"] for n in N.values()
                        if n["symbol_type"] == "import" and n["file_path"] == p["file_path"])])
        if "symbol_type: 'import'}) RETURN s.file_path AS file_path, s.name AS dotted" in q:
            return fin([{"file_path": n["file_path"], "dotted": n["name"]} for n in N.values() if n["symbol_type"] == "import"])
        if "a.file_path <> b.file_path" in q:
            return fin([{"src_file": N[e["src"]]["file_path"], "dst_file": N[e["dst"]]["file_path"], "confidence": e["confidence"],
                         "source_file": e["source_file"], "source_line": e["source_line"]}
                        for e in g.calls if N[e["src"]]["file_path"] != N[e["dst"]]["file_path"]])
        if "a.uid AS src, b.uid AS dst, a.qualified_name AS src_name" in q:
            return fin([{"src": e["src"], "dst": e["dst"], "src_name": N[e["src"]]["qualified_name"], "src_file": N[e["src"]]["file_path"],
                         "src_line": N[e["src"]]["start_line"], "src_end": N[e["src"]]["end_line"], "rel_file": e["source_file"],
                         "rel_line": e["source_line"], "rel_confidence": e["confidence"]} for e in g.calls])
        if "a.uid AS src, b.uid AS dst, r.confidence AS confidence" in q:
            return fin([{"src": e["src"], "dst": e["dst"], "confidence": e["confidence"], "source_file": e["source_file"],
                         "source_line": e["source_line"]} for e in g.calls])
        if "(c:Class {repo_id: $repo_id})-[:CONTAINS]->(m:Method)" in q:
            counts = collections.Counter(e["src"] for e in g.edges.values() if e["type"] == "CONTAINS"
                                         and N[e["src"]]["symbol_type"] == "class" and N[e["dst"]]["symbol_type"] == "method")
            return fin([{"qname": N[u]["qualified_name"], "file_path": N[u]["file_path"], "start_line": N[u]["start_line"],
                         "end_line": N[u]["end_line"], "method_count": c} for u, c in counts.items() if c >= p["min_methods"]])
        if "AND (s.end_line - s.start_line) >= $min_lines" in q:
            return fin([{"qname": n["qualified_name"], "file_path": n["file_path"], "start_line": n["start_line"], "end_line": n["end_line"],
                         "line_count": n["end_line"] - n["start_line"]} for n in N.values()
                        if n["symbol_type"] in ("function", "method") and n["end_line"] - n["start_line"] >= p["min_lines"]])
        if "NOT EXISTS { MATCH ()-[:CALLS]->(s) }" in q:
            called = {e["dst"] for e in g.calls}
            return fin([{"qname": n["qualified_name"], "file_path": n["file_path"], "start_line": n["start_line"], "end_line": n["end_line"],
                         "line_count": n["end_line"] - n["start_line"]}
                        for n in N.values() if n["symbol_type"] in ("function", "method") and not n["name"].startswith("__")
                        and not n["name"].startswith("test_") and len(n["decorators"]) == 0 and n["uid"] not in called])
        if "size(s.decorators) > 0 RETURN s.uid AS uid" in q:
            return fin([{"uid": n["uid"], "qualified_name": n["qualified_name"], "file_path": n["file_path"],
                         "start_line": n["start_line"], "decorators": n["decorators"]} for n in N.values()
                        if n["symbol_type"] in ("function", "method") and len(n["decorators"]) > 0])
        if "s.unresolved_call_targets AS unresolved_call_targets" in q:
            return fin([{"uid": n["uid"], "qualified_name": n["qualified_name"], "file_path": n["file_path"], "language": n["language"],
                         "unresolved_call_targets": n["unresolved_call_targets"]} for n in N.values() if n["symbol_type"] in ("function", "method")])
        if "RETURN s.start_line AS start_line, s.decorators AS decorators" in q:
            n = N.get(p["uid"])
            return fin([{"start_line": n["start_line"], "decorators": n["decorators"]}] if n else [])
        if "OPTIONAL MATCH (t)-[r]-()" in q:
            n = N.get(p["uid"])
            if not n:
                return fin([])
            deg = g.degree(n["uid"]) + (1 if n["symbol_type"] == "file" else 0)  # Repository-[:CONTAINS]->File
            return fin([{"qualified_name": n["qualified_name"], "symbol_type": n["symbol_type"], "file_path": n["file_path"],
                         "decorators": n["decorators"], "degree": deg}])
        if "-[:CALLS|INHERITS*1.." in q:
            maxd = int(q.split("*1..")[1].split("]")[0])
            depth, frontier, level = {}, [p["uid"]], 0
            while frontier and level < maxd:
                level += 1
                nxt = []
                for u in frontier:
                    for e in g.inc.get(u, []):
                        if e["type"] in ("CALLS", "INHERITS") and e["src"] not in depth:
                            depth[e["src"]] = level
                            nxt.append(e["src"])
                frontier = nxt
            return fin([{"uid": u, "symbol_type": N[u]["symbol_type"], "name": N[u]["name"], "qualified_name": N[u]["qualified_name"],
                         "file_path": N[u]["file_path"], "start_line": N[u]["start_line"], "end_line": N[u]["end_line"],
                         "decorators": N[u]["decorators"], "depth": d} for u, d in depth.items()])
        if "OPTIONAL MATCH (s)-[r:CALLS|INHERITS]-()" in q:
            files = set(p["files"])
            return fin([{"uid": n["uid"], "qualified_name": n["qualified_name"], "degree": g.degree(n["uid"], ("CALLS", "INHERITS"))}
                        for n in N.values() if n["symbol_type"] in ("class", "function", "method") and n["file_path"] in files])
        raise NotImplementedError(f"stand-in graph has no handler for query: {q[:140]}")


class StandInDriver:
    def __init__(self, graph: StandInGraph): self.graph = graph
    def session(self): return _Session(self.graph)


def install(graph: StandInGraph, monkeypatch=None) -> StandInDriver:
    """Route the engines' `get_driver()` to the stand-in. With a pytest monkeypatch the patch is undone automatically;
    without one (scripts) it stays for the life of the process."""
    import importlib
    driver = StandInDriver(graph)
    for name in _ENGINE_MODULES:
        module = importlib.import_module(name)
        if monkeypatch is not None:
            monkeypatch.setattr(module, "get_driver", lambda driver=driver: driver)
        else:
            module.get_driver = lambda driver=driver: driver
    return driver
