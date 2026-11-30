"""Order-independence of the analyses that select among tied candidates.

A database may return rows in any order and may break ties in an ORDER BY in any order. The in-memory stand-in
(tests/support/graph_standin.py) emulates that: with a seed it shuffles node/edge storage and every result set, then applies
the query's own ORDER BY as a stable sort and LIMIT. Each test runs the real engine under 50 distinct seeded permutations
and asserts the OBSERVABLE output is identical -- so removing an ORDER BY from a query or a tie-break from the engine makes
a test fail, not just a change to a sort call.
"""
import dataclasses
import random
from pathlib import Path

import pytest

from analysis.execution_flow.engine import (
    _build_children,
    detect_entry_points,
    reconstruct_execution_flow,
)
from analysis.optimization.engine import _top_symbol_uid, generate_optimization_report
from analysis.smells.detector import detect_dead_code_candidates
from analysis.reconstruction.engine import reconstruct_architecture
from parsing.parsers.python.parser import PythonParser
from tests.support.graph_standin import REPO, StandInGraph, install

SEEDS = list(range(1000, 1050))  # 50 distinct fixed seeds


def _parse_repo(tmp_path: Path, files: dict[str, str]):
    parsed = []
    for rel_path, source in files.items():
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
        parsed.append(PythonParser().parse_file(target, tmp_path))
    return parsed


def _as_data(obj):
    return dataclasses.asdict(obj) if dataclasses.is_dataclass(obj) else obj


# ---- 1. pure traversal: the rule, and independence from adjacency order ------------------------------------------


def _tied_adjacency():
    """Seven callees: three tie at the top confidence with distinct names, one name appears at two call sites, and a
    lower-confidence callee whose name sorts FIRST alphabetically (so confidence, not name, must win)."""
    edges = [
        ("u_zeta", 0.9, "f.py", 30), ("u_alpha", 0.9, "f.py", 20), ("u_mike", 0.9, "f.py", 10),
        ("u_alpha", 0.9, "f.py", 5),   # same callee called earlier in the body as well
        ("u_bravo", 0.9, "f.py", 40), ("u_aaa_low", 0.8, "f.py", 1), ("u_yankee", 0.95, "f.py", 50),
    ]
    meta = {"u_zeta": ("zeta", "f.py"), "u_alpha": ("alpha", "f.py"), "u_mike": ("mike", "f.py"), "u_bravo": ("bravo", "f.py"),
            "u_aaa_low": ("aaa", "f.py"), "u_yankee": ("yankee", "f.py"), "root": ("root", "f.py")}
    return edges, meta


def test_branch_cap_keeps_highest_confidence_then_name_then_line():
    edges, meta = _tied_adjacency()
    children, reason, omitted = _build_children("root", "root", 0, frozenset({"root"}), {"root": edges}, meta, {}, {}, [100])
    assert reason is None
    # 0.95 yankee first; then the 0.9 group by qualified name ascending, and within the same callee by call-site line ascending
    assert [(c.callee_qualified_name, c.source_line) for c in children] == [("yankee", 50), ("alpha", 5), ("alpha", 20)]
    assert omitted == len(edges) - 3  # the rest is disclosed, never silently dropped


def test_shuffled_adjacency_gives_exactly_the_same_tree():
    edges, meta = _tied_adjacency()
    # a second level with its own ties, so the choice at depth 1 also matters
    adjacency = {"root": edges, "u_alpha": [("u_x2", 0.9, "f.py", 3), ("u_x1", 0.9, "f.py", 9), ("u_x3", 0.9, "f.py", 1), ("u_x0", 0.9, "f.py", 7)]}
    meta.update({f"u_x{i}": (f"x{i}", "f.py") for i in range(4)})
    reference = _build_children("root", "root", 0, frozenset({"root"}), adjacency, meta, {}, {}, [100])
    seen, permutations = {repr(reference)}, set()
    for seed in SEEDS:
        rng = random.Random(seed)
        shuffled = {k: rng.sample(v, len(v)) for k, v in adjacency.items()}
        permutations.add(tuple(shuffled["root"]))
        seen.add(repr(_build_children("root", "root", 0, frozenset({"root"}), shuffled, meta, {}, {}, [100])))
    assert len(permutations) >= 40  # the 50 seeds really are many different input orders
    assert len(seen) == 1  # ...and every one of them yields exactly the same tree


# ---- 2. the engine against the stand-in graph -----------------------------------------------------------------------

FLOW_REPO = {
    "app/routes.py": (
        "def zeta():\n    zeta_helper()\n\ndef zeta_helper():\n    pass\n\n"
        "def alpha():\n    alpha_helper()\n\ndef alpha_helper():\n    pass\n\n"
        "def mike():\n    pass\n\ndef bravo():\n    pass\n\ndef charlie():\n    pass\n\ndef delta():\n    pass\n\n"
        "def ping():\n    pong()\n\ndef pong():\n    ping()\n\n"
        "def chain1():\n    chain2()\n\ndef chain2():\n    chain3()\n\ndef chain3():\n    chain4()\n\n"
        "def chain4():\n    chain5()\n\ndef chain5():\n    chain6()\n\ndef chain6():\n    chain7()\n\ndef chain7():\n    pass\n\n"
        "@bp.route('/checkout')\ndef checkout():\n    zeta()\n    alpha()\n    mike()\n    bravo()\n    charlie()\n    delta()\n    ping()\n\n"
        "@bp.route('/deep')\ndef deep():\n    chain1()\n"
    ),
}


def _flow_reports(tmp_path, seed):
    parsed = _parse_repo(tmp_path, FLOW_REPO) if not hasattr(_flow_reports, "_cache") else _flow_reports._cache
    _flow_reports._cache = parsed
    install(StandInGraph.from_parsed_files(parsed, seed))
    return {e.qualified_name: _as_data(reconstruct_execution_flow(REPO, e.uid)) for e in detect_entry_points(REPO)}


def _tree_size(hop):
    return 1 + sum(_tree_size(c) for c in hop["children"])


def test_stand_in_flow_output_is_identical_when_rows_are_shuffled(tmp_path):
    if hasattr(_flow_reports, "_cache"):
        del _flow_reports._cache
    reference = _flow_reports(tmp_path, None)
    assert set(reference) == {"app.routes.checkout", "app.routes.deep"}
    outputs = {repr(_flow_reports(tmp_path, seed)) for seed in SEEDS}
    assert outputs == {repr(reference)}
    del _flow_reports._cache


def test_traversal_limits_cycles_and_terminal_reasons_hold_under_shuffling(tmp_path):
    if hasattr(_flow_reports, "_cache"):
        del _flow_reports._cache
    checkout_children = None
    for seed in [None, *SEEDS[:10]]:
        reports = _flow_reports(tmp_path, seed)
        root = reports["app.routes.checkout"]["observed"]
        names = [c["callee_qualified_name"] for c in root["children"]]
        assert names == ["app.routes.alpha", "app.routes.bravo", "app.routes.charlie"]  # branch cap 3, name order on equal confidence
        assert root["children_omitted"] == 4  # delta, mike, ping, zeta exist but are not shown
        # alpha -> alpha_helper is followed; the leaf has no resolved callees
        alpha = root["children"][0]
        assert [c["callee_qualified_name"] for c in alpha["children"]] == ["app.routes.alpha_helper"]
        assert alpha["children"][0]["terminal_reason"] == "NO_RESOLVED_CALLEES"
        # depth limit: chain1..chain5 shown, the node at depth 5 is marked DEPTH_LIMIT rather than expanded further
        node, depth = reports["app.routes.deep"]["observed"], 0
        while node["children"]:
            node, depth = node["children"][0], depth + 1
        assert depth == 5 and node["terminal_reason"] == "DEPTH_LIMIT"
        checkout_children = names
    assert checkout_children
    del _flow_reports._cache


def test_mutually_recursive_calls_terminate_and_do_not_depend_on_row_order(tmp_path):
    files = {"app/loop.py": "@bp.route('/p')\ndef entry():\n    ping()\n\ndef ping():\n    pong()\n\ndef pong():\n    ping()\n"}
    parsed = _parse_repo(tmp_path, files)
    outputs = set()
    for seed in [None, *SEEDS[:20]]:
        install(StandInGraph.from_parsed_files(parsed, seed))
        (entry,) = detect_entry_points(REPO)
        report = reconstruct_execution_flow(REPO, entry.uid)
        outputs.add(repr(_as_data(report)))
        names = []
        node = report.observed
        while node.children:
            node = node.children[0]
            names.append(node.callee_qualified_name)
        assert names == ["app.loop.ping", "app.loop.pong"]  # the call back to ping is cut, not followed forever
    assert len(outputs) == 1


# ---- 3. dead-code candidate selection ---------------------------------------------------------------------------------

def _dead_code_repo():
    funcs = []
    for i in range(30):  # 30 uncalled functions of distinct sizes (and one pair with identical size/name prefix)
        body = "".join(f"    x{j} = {j}\n" for j in range(i + 1))
        funcs.append(f"def orphan_{i:02d}():\n{body}\n")
    src = "".join(funcs)
    src += "def called():\n    pass\n\ndef user():\n    called()\n\n"
    src += "@decorated\ndef framework_hook():\n    x = 1\n    y = 2\n    z = 3\n\n"
    src += "def test_something():\n    a = 1\n    b = 2\n    c = 3\n\n"
    src += "class K:\n    def __init__(self):\n        self.a = 1\n        self.b = 2\n        self.c = 3\n"
    return {"app/orphans.py": src}


def test_dead_code_selection_under_the_limit_is_stable_across_input_orders(tmp_path):
    parsed = _parse_repo(tmp_path, _dead_code_repo())
    selections = set()
    for seed in [None, *SEEDS]:
        graph = StandInGraph.from_parsed_files(parsed, seed)
        install(graph)
        found = detect_dead_code_candidates(REPO, reconstruct_architecture(REPO))
        selections.add(tuple(s.title for s in found))
        assert len(found) == 20  # the existing limit is unchanged
    assert len(selections) == 1
    (titles,) = selections
    joined = " ".join(titles)
    # detection rules are unchanged: called, decorated, test_ and dunder symbols are never candidates
    for excluded in ("called ", "framework_hook", "test_something", "__init__", "user "):
        assert excluded not in joined.replace("app.orphans.", "")
    # the documented selection: the 20 LARGEST uncalled functions (orphan_10 .. orphan_29), largest first
    assert [t.split(" ")[0] for t in titles] == [f"app.orphans.orphan_{i:02d}" for i in range(29, 9, -1)]


# ---- 4. optimization: representative symbol and proposals ---------------------------------------------------------------

# api -> service -> (nothing) and api -> repository directly: a layer skip. The service module imports nothing, because the
# role heuristic reads any non-stdlib import as evidence of an external integration. Component sizes (2 / 4 / 6 symbols)
# and relationship call counts (1 / 2) are all distinct so reconstruction itself has no ties to confound the test.
LAYERED = {
    "app/api/routes.py": "\n".join(
        ['from app.repository.user_repository import UserRepository', 'from app.service.user_service import UserService', '', "@bp.route('/users')", 'def list_users(repo: UserRepository, svc: UserService):', '    svc.run()', '    repo.find()', '    repo.save()', '', "@bp.route('/health')", 'def health():', '    pass', '']
    ),
    "app/service/user_service.py": "\n".join(
        ['class UserService:', '    def run(self):', '        pass', '', '    def extra(self):', '        pass', '', '    def more(self):', '        pass', '']
    ),
    "app/repository/user_repository.py": "\n".join(
        ['class UserRepository:', '    def find(self):', '        pass', '', '    def save(self):', '        pass', '', '    def delete(self):', '        pass', '', '    def list(self):', '        pass', '', '    def count(self):', '        pass', '']
    ),
}


def test_optimization_representative_symbol_is_stable_when_degrees_tie(tmp_path):
    parsed = _parse_repo(tmp_path, LAYERED)
    chosen = set()
    for seed in [None, *SEEDS]:
        install(StandInGraph.from_parsed_files(parsed, seed))
        chosen.add(_top_symbol_uid(REPO, ["app/repository/user_repository.py"]))
    assert chosen == {f"{REPO}:app.repository.user_repository.UserRepository.find"}  # find and save tie on degree; smaller qualified name wins


def test_optimization_proposals_and_proposed_flow_are_stable_across_row_orders(tmp_path):
    parsed = _parse_repo(tmp_path, LAYERED)
    reports, flows = set(), set()
    for seed in [None, *SEEDS]:
        install(StandInGraph.from_parsed_files(parsed, seed))
        report = generate_optimization_report(REPO)
        assert len(report.proposals) >= 1
        reports.add(repr([(p.id, p.finding_id, p.goal, p.risk_level, round(p.confidence, 4), p.affected_components,
                           _as_data(p.representative_impact)) for p in report.proposals]))
        entry = next(e for e in detect_entry_points(REPO) if e.qualified_name.endswith("list_users"))
        flow = reconstruct_execution_flow(REPO, entry.uid)
        flows.add(repr((_as_data(flow.observed), _as_data(flow.proposed))))
    assert len(reports) == 1 and len(flows) == 1
