"""Generate every comparison chart into metrics/output/.

    python metrics/run_all.py
"""
import matplotlib.pyplot as plt

import plot_category_radar
import plot_coverage_bars
import plot_feature_heatmap


def main() -> None:
    for module in (plot_feature_heatmap, plot_coverage_bars, plot_category_radar):
        module.main()
    plt.show()  # opens all three windows


if __name__ == "__main__":
    main()
