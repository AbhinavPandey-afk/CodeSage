"""Total capability coverage per tool, as a share of the maximum score."""
import matplotlib.pyplot as plt

from _common import FEATURES, OTHER_COLOR, OURS, OURS_COLOR, TOOLS, save, total


def main() -> None:
    ordered = sorted(TOOLS, key=total)
    maximum = 2 * len(FEATURES)
    pct = [100 * total(t) / maximum for t in ordered]
    fig, ax = plt.subplots(figsize=(9, 4.8))
    bars = ax.barh(ordered, pct, color=[OURS_COLOR if t == OURS else OTHER_COLOR for t in ordered])
    for bar, t in zip(bars, ordered):
        ax.text(bar.get_width() + 1, bar.get_y() + bar.get_height() / 2,
                f"{total(t)}/{maximum}", va="center", fontsize=9)
    ax.set_xlim(0, 110)
    ax.set_xlabel("Share of maximum capability score (%)")
    ax.set_title("Overall capability coverage", fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False)
    save(fig, "coverage_bars")


if __name__ == "__main__":
    main()
    plt.show()
