"""Read-only: print the OBSERVED flow trees (call-site source lines, omitted-branch counts) for chosen entry points using the
engine of the code tree in cwd and the stand-in graph module at --standin (loaded by path so it works from an extracted
older tree that has no tests/support). Rows are returned in graph insertion order (no shuffling) unless --seed is given.

Usage (from a backend/ directory):
  python flow_trees_standin.py <workspace> --standin <backend>/tests/support/graph_standin.py [--entry SUBSTR ...] [--seed N]"""
import argparse
import importlib.util
import linecache
import sys
from pathlib import Path

sys.path.insert(0, ".")
ap = argparse.ArgumentParser()
ap.add_argument("workspace", type=Path)
ap.add_argument("--standin", type=Path, required=True)
ap.add_argument("--entry", nargs="*", default=[])
ap.add_argument("--seed", type=int, default=None)
a = ap.parse_args()

spec = importlib.util.spec_from_file_location("graph_standin", a.standin)
si = importlib.util.module_from_spec(spec)
spec.loader.exec_module(si)
si.install(si.StandInGraph.from_workspace(a.workspace, a.seed))
from analysis.execution_flow.engine import detect_entry_points, reconstruct_execution_flow  # noqa: E402


def size(h):
    return 1 + sum(size(c) for c in h.children)


def walk(h, depth=0):
    site = ""
    if h.source_file and h.source_line and h.relationship_type == "CALLS":
        site = linecache.getline(str(a.workspace / h.source_file), h.source_line).strip()[:55]
    omitted = f" omitted={h.children_omitted}" if h.children_omitted else ""
    print("  " * depth + f"{h.callee_qualified_name.replace('src.flask.', 'sf.')} [{h.confidence:.2f} stop={h.terminal_reason}{omitted}] :: {site}")
    for c in h.children:
        walk(c, depth + 1)


for e in detect_entry_points(si.REPO, limit=20):
    if a.entry and not any(s in e.qualified_name for s in a.entry):
        continue
    rep = reconstruct_execution_flow(si.REPO, e.uid)
    print(f"=== {e.qualified_name} ({size(rep.observed)} nodes)")
    walk(rep.observed)
