"""Downstream metrics (architecture, findings, optimization, flows, impact) from the REAL engines of the code tree in cwd,
against the in-memory stand-in in cwd's tests/support/graph_standin.py (row order = insertion order unless --seed).
Same output shape as downstream_offline.py; used to compare two engine versions on the same footing (e.g. the working tree
vs a copy with the previous engine files). Never connects to Neo4j.

Usage (from a backend/ directory): python downstream_standin.py <workspace> [--out file.json] [--seed N]"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from tests.support.graph_standin import REPO, StandInGraph, install  # noqa: E402


def nodes(h):
    return 1 + sum(nodes(c) for c in h.children)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args()
    g = StandInGraph.from_workspace(a.workspace, a.seed)
    install(g)
    from analysis.execution_flow.engine import detect_entry_points, reconstruct_execution_flow
    from analysis.impact.engine import analyze_impact
    from analysis.optimization.engine import generate_optimization_report
    from analysis.reconstruction.engine import reconstruct_architecture
    from analysis.smells.detector import run_smell_detection

    arch = reconstruct_architecture(REPO)
    smells = run_smell_detection(REPO)
    tier = lambda c: "High" if c >= 0.7 else "Medium" if c >= 0.4 else "Low"
    opt = generate_optimization_report(REPO)
    entries = detect_entry_points(REPO, limit=20)
    flows = {e.qualified_name: nodes(reconstruct_execution_flow(REPO, e.uid).observed) for e in entries}
    impacts = []
    for q in ("src.flask.app.Flask.test_client", "src.flask.app.Flask.test_request_context", "examples.tutorial.flaskr.blog.update"):
        uid = next((u for u, n in g.nodes.items() if n["qualified_name"] == q), None)
        if uid:
            r = analyze_impact(REPO, uid)
            impacts.append({"target": q, "direct": len(r.direct_dependents), "indirect": len(r.indirect_dependents),
                            "apis": len(r.affected_apis), "tests": len(r.affected_tests), "risk": r.risk_level, "score": r.risk_score})
    out = {
        "architecture": {"components": len(arch.components), "relationships": len(arch.relationships)},
        "findings": {"total": len(smells), "severity": dict(collections.Counter(s.severity for s in smells)),
                     "confidence_tier_0.7_0.4": dict(collections.Counter(tier(s.confidence) for s in smells)),
                     "by_type": dict(collections.Counter(s.smell_type for s in smells))},
        "dead_code_candidates": sorted(s.title for s in smells if s.smell_type == "dead_code_candidate"),
        "non_dead_code_findings": sorted(f"{s.smell_type}|{s.severity}|{s.title}" for s in smells if s.smell_type != "dead_code_candidate"),
        "optimization": {"proposals": len(opt.proposals), "by_risk": dict(collections.Counter(p.risk_level for p in opt.proposals)),
                         "representative_symbols": [p.representative_impact.symbol_qualified_name if p.representative_impact else None for p in opt.proposals]},
        "flows": flows,
        "flow_size_distribution": sorted(flows.values()),
        "impact": impacts,
    }
    text = json.dumps(out, indent=1)
    print(text)
    if a.out:
        a.out.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
