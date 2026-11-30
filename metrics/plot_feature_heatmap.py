"""Feature x tool heatmap: which capability does each tool offer?"""
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap

from _common import FEATURES, TOOLS, save, score


def main() -> None:
    feats = list(FEATURES)
    data = [[score(t, f) for t in TOOLS] for f in feats]
    fig, ax = plt.subplots(figsize=(11, 6.5))
    ax.imshow(data, cmap=ListedColormap(["#ece9e4", "#f0c9a8", "#c4622d"]), vmin=0, vmax=2, aspect="auto")
    ax.set_xticks(range(len(TOOLS)), TOOLS, rotation=25, ha="left")
    ax.set_yticks(range(len(feats)), feats)
    ax.xaxis.tick_top()
    labels = {0: "-", 1: "partial", 2: "core"}
    for i, row in enumerate(data):
        for j, v in enumerate(row):
            ax.text(j, i, labels[v], ha="center", va="center", fontsize=8,
                    color="white" if v == 2 else "#333")
    ax.set_xticks([x - 0.5 for x in range(1, len(TOOLS))], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, len(feats))], minor=True)
    ax.grid(which="minor", color="white", linewidth=2)
    ax.tick_params(which="both", length=0)
    ax.set_title("Capability coverage by tool", pad=60, fontweight="bold")
    save(fig, "feature_heatmap")


if __name__ == "__main__":
    main()
    plt.show()
