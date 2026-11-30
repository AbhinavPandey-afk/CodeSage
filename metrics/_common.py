"""Shared helpers for the metrics charts."""
from pathlib import Path


import matplotlib.pyplot as plt  # noqa: E402

from comparison_data import FEATURES, OURS, TOOLS  # noqa: E402,F401

OUT_DIR = Path(__file__).parent / "output"
OUT_DIR.mkdir(exist_ok=True)

NOTE = ("Capability presence only (0 none, 1 partial, 2 core) - not a quality or "
        "accuracy measure. Ratings of other tools are unverified; see comparison_data.py.")

OURS_COLOR = "#c4622d"
OTHER_COLOR = "#8a8f98"


def score(tool: str, feature: str) -> int:
    return FEATURES[feature][1].get(tool, 0)


def total(tool: str) -> int:
    return sum(score(tool, f) for f in FEATURES)


def categories() -> list[str]:
    seen: list[str] = []
    for cat, _ in FEATURES.values():
        if cat not in seen:
            seen.append(cat)
    return seen


def category_pct(tool: str, category: str) -> float:
    feats = [f for f, (c, _) in FEATURES.items() if c == category]
    return 100 * sum(score(tool, f) for f in feats) / (2 * len(feats))


def save(fig, name: str) -> Path:
    fig.text(0.5, 0.005, NOTE, ha="center", va="bottom", fontsize=7.5, color="#555")
    path = OUT_DIR / f"{name}.png"
    fig.savefig(path, dpi=160, bbox_inches="tight")
    print(f"wrote {path}")
    return path
