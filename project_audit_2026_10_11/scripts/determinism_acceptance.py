"""Determinism acceptance run (offline). Runs the REAL analysis engines against the in-memory graph stand-in
(backend/tests/support/graph_standin.py) under many randomised row/edge orderings and counts, per output category, how many
DISTINCT outputs appear. 1 distinct value == fully deterministic. Never connects to Neo4j or the network.

Usage (from backend/):
  python ../project_audit_2026_10_11/scripts/determinism_acceptance.py <workspace> [--orderings 60] [--seed0 1000] [--json out.json]

Use PYTHONHASHSEED=<n> in the environment to repeat the run in a differently-hash-randomised process.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from app.services.graph_pipeline import _parse_workspace  # noqa: E402
from tests.support.graph_standin import REPO, StandInGraph, install  # noqa: E402


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def serialise(hop):
    return [hop.label, hop.callee_qualified_name, hop.relationship_type, hop.source_file, hop.source_line,
            round(hop.confidence, 4), hop.terminal_kind, hop.terminal_reason, hop.children_omitted, hop.component_role,
            hop.component_name, [serialise(c) for c in hop.children]]


def nodes(hop):
    return 1 + sum(nodes(c) for c in hop.children)


def run_once(parsed, seed):
    from analysis.execution_flow.engine import detect_entry_points, reconstruct_execution_flow
    from analysis.optimization.engine import generate_optimization_report
    from analysis.reconstruction.engine import reconstruct_architecture
    from analysis.smells.detector import detect_dead_code_candidates, run_smell_detection

    install(StandInGraph.from_parsed_files(parsed, seed))
    entries = detect_entry_points(REPO, limit=20)
    flows, sizes = [], []
    for e in entries:
        rep = reconstruct_execution_flow(REPO, e.uid)
        flows.append([e.qualified_name, serialise(rep.observed), serialise(rep.proposed) if rep.proposed else None, rep.truncated])
        sizes.append(nodes(rep.observed))
    smells = run_smell_detection(REPO)
    model = reconstruct_architecture(REPO)
    opt = generate_optimization_report(REPO)
    model_for_dead = model
    dead = detect_dead_code_candidates(REPO, model_for_dead)
    return {
        "entry_points": [e.qualified_name for e in entries],
        "flow_sizes": sizes,
        "flows": digest(flows),
        "findings_ordered": digest([(s.id, s.smell_type, s.severity, round(s.confidence, 4)) for s in smells]),
        "findings_as_set": digest(sorted((s.id, s.smell_type, s.severity, round(s.confidence, 4)) for s in smells)),
        "dead_code_selected": digest(sorted(s.title for s in dead)),
        "proposals_ordered": digest([(p.id, p.finding_id, p.risk_level, round(p.confidence, 4),
                                      p.representative_impact.symbol_qualified_name if p.representative_impact else None) for p in opt.proposals]),
        "architecture_order": digest([[c.id for c in model.components], [(r.source_id, r.target_id, r.call_count) for r in model.relationships]]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workspace", type=Path)
    ap.add_argument("--orderings", type=int, default=60)
    ap.add_argument("--seed0", type=int, default=1000)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()

    parsed = _parse_workspace(a.workspace)
    runs = [run_once(parsed, None)] + [run_once(parsed, a.seed0 + i) for i in range(a.orderings)]
    categories = ["flow_sizes", "flows", "findings_ordered", "findings_as_set", "dead_code_selected", "proposals_ordered", "architecture_order"]
    distinct = {c: len({json.dumps(r[c]) for r in runs}) for c in categories}
    size_vectors = sorted({tuple(r["flow_sizes"]) for r in runs})
    per_entry_variation = {}
    for i, name in enumerate(runs[0]["entry_points"]):
        values = {r["flow_sizes"][i] for r in runs}
        if len(values) > 1:
            per_entry_variation[name] = [min(values), max(values)]
    reference = runs[0]
    out = {
        "orderings_tested": len(runs), "distinct_outputs_per_category": distinct,
        "entry_points": len(reference["entry_points"]),
        "entry_points_whose_flow_size_varied": per_entry_variation,
        "distinct_flow_size_vectors": len(size_vectors),
        "reference_flow_size_vector": reference["flow_sizes"],
        "flow_size_vector_sha256": hashlib.sha256(json.dumps(reference["flow_sizes"]).encode()).hexdigest(),
        "full_flow_output_digest(first run)": reference["flows"],
        "digests(first run)": {c: reference[c] for c in categories if c != "flow_sizes"},
        "entry_point_names": reference["entry_points"],
    }
    text = json.dumps(out, indent=1)
    print(text)
    if a.json:
        a.json.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
