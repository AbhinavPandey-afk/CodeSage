"""Radar chart: coverage per capability category for each tool."""
import math

import matplotlib.pyplot as plt

from _common import OURS, OURS_COLOR, TOOLS, categories, category_pct, save


def main() -> None:
    cats = categories()
    angles = [2 * math.pi * i / len(cats) for i in range(len(cats))]
    angles.append(angles[0])
    fig, ax = plt.subplots(figsize=(8, 7), subplot_kw={"polar": True})
    palette = plt.cm.tab10.colors
    for i, tool in enumerate(TOOLS):
        vals = [category_pct(tool, c) for c in cats]
        vals.append(vals[0])
        ours = tool == OURS
        color = OURS_COLOR if ours else palette[(i + 3) % 10]
        ax.plot(angles, vals, label=tool, color=color, linewidth=3 if ours else 1.4,
                alpha=1 if ours else 0.8)
        if ours:
            ax.fill(angles, vals, color=OURS_COLOR, alpha=0.15)
    ax.set_xticks(angles[:-1], cats)
    ax.set_ylim(0, 100)
    ax.set_yticks([25, 50, 75, 100], ["25%", "50%", "75%", "100%"], fontsize=7)
    ax.set_title("Coverage by capability category", pad=24, fontweight="bold")
    ax.legend(loc="upper right", bbox_to_anchor=(1.35, 1.1), fontsize=8)
    save(fig, "category_radar")


if __name__ == "__main__":
    main()
    plt.show()
