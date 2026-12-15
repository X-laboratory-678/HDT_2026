"""Render the hydrogen-truck cost comparison from the final saved results."""
from __future__ import annotations

from pathlib import Path
import re

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
ECONOMIC = ROOT / "results" / "economic" / "comparison.csv"
HYDROGEN = ROOT / "results" / "hydrogen" / "uec_final_result.csv"
FIGURES = ROOT / "figures"
HYDROGEN_OUT = ROOT / "results" / "hydrogen"

FIGURE_WIDTH = 3.54
FIGURE_HEIGHT = 5.55
COLORS = {
    "HDDT": "#6E6E6E",
    "HBET": "#5AA6D1",
    "HBET+OCP": "#264B96",
    "Grey HFCT": "#C65D3A",
    "Green HFCT": "#2E8B57",
}
MARKERS = {"HDDT": "o", "HBET": "X", "HBET+OCP": "P", "Grey HFCT": "s", "Green HFCT": "D"}
SERIES = ["HDDT", "HBET+OCP", "HBET", "Grey HFCT", "Green HFCT"]
OFFSETS = {"HDDT": -0.16, "HBET+OCP": -0.08, "HBET": 0.0, "Grey HFCT": 0.08, "Green HFCT": 0.16}


def corridor_key(value: object) -> str:
    match = re.match(r"(?i)^g\s*0*(\d+)", str(value).strip())
    if not match:
        raise ValueError(f"Cannot parse corridor ID from {value!r}")
    return f"G{int(match.group(1))}"


def load_data() -> pd.DataFrame:
    economic = pd.read_csv(ECONOMIC, encoding="utf-8-sig")
    hydrogen = pd.read_csv(HYDROGEN, encoding="utf-8-sig")
    expected = {
        "corridor_id", "route_name", "distance_km",
        "HDDT_diesel_benchmark_UEC_CNY_per_km",
        "SOC_threshold_baseline_UEC_CNY_per_km",
        "capacity_corrected_OCP_UEC_CNY_per_km",
    }
    missing = expected - set(economic.columns)
    if missing:
        raise KeyError(f"Final economic table is missing fields: {sorted(missing)}")
    required_h2 = {"scenario", "route_file", "UEC_yuan_per_km"}
    if required_h2 - set(hydrogen.columns):
        raise KeyError(f"Hydrogen results are missing fields: {sorted(required_h2-set(hydrogen.columns))}")
    economic["_key"] = economic["corridor_id"].map(corridor_key)
    hydrogen["_key"] = hydrogen["route_file"].map(corridor_key)
    if len(economic) != 35 or economic["_key"].duplicated().any():
        raise ValueError("Final economic table must contain 35 unique corridors")
    if len(hydrogen) != 70 or hydrogen.duplicated(["_key", "scenario"]).any():
        raise ValueError("Hydrogen table must contain one grey and one green result for each corridor")
    if set(hydrogen["scenario"]) != {"H2_grey", "H2_green"}:
        raise ValueError("Unexpected hydrogen scenarios")
    h2 = hydrogen.pivot(index="_key", columns="scenario", values="UEC_yuan_per_km").reset_index()
    merged = economic.merge(h2, on="_key", validate="one_to_one")
    if len(merged) != 35 or merged[["H2_grey", "H2_green"]].isna().any().any():
        raise ValueError("Hydrogen results do not match the final economic corridor set")
    merged = merged.sort_values("HDDT_diesel_benchmark_UEC_CNY_per_km", kind="mergesort").reset_index(drop=True)
    merged["route_label"] = merged["_key"].astype(str)
    merged["HDDT"] = pd.to_numeric(merged["HDDT_diesel_benchmark_UEC_CNY_per_km"], errors="raise")
    merged["HBET"] = pd.to_numeric(merged["SOC_threshold_baseline_UEC_CNY_per_km"], errors="raise")
    merged["HBET+OCP"] = pd.to_numeric(merged["capacity_corrected_OCP_UEC_CNY_per_km"], errors="raise")
    merged["Grey HFCT"] = pd.to_numeric(merged["H2_grey"], errors="raise")
    merged["Green HFCT"] = pd.to_numeric(merged["H2_green"], errors="raise")
    if not np.isfinite(merged[SERIES].to_numpy(dtype=float)).all():
        raise ValueError("Final UEC data contain non-finite values")
    return merged


def plot(data: pd.DataFrame) -> None:
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
        "font.size": 6.8, "axes.labelsize": 7.2, "xtick.labelsize": 6.4,
        "ytick.labelsize": 6.4, "legend.fontsize": 6.0,
        "pdf.fonttype": 42, "ps.fonttype": 42, "axes.linewidth": 0.55,
    })
    FIGURES.mkdir(parents=True, exist_ok=True)
    HYDROGEN_OUT.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, FIGURE_HEIGHT))
    n = len(data)
    for i in range(n):
        if i % 2 == 0:
            ax.axhspan(i - 0.5, i + 0.5, color="#F6F6F6", zorder=0)
    y = np.arange(n)
    for i, row in data.iterrows():
        values = row[SERIES].to_numpy(dtype=float)
        ax.hlines(i, values.min(), values.max(), color="#BEBEBE", linewidth=0.52, zorder=1)
    for series in SERIES:
        ax.scatter(data[series], y + OFFSETS[series], s=16, marker=MARKERS[series],
                   color=COLORS[series], edgecolor="white", linewidth=0.38, zorder=3, label=series)
    ax.set_yticks(y)
    ax.set_yticklabels(data["route_label"])
    ax.invert_yaxis()
    ax.set_ylim(n - 0.42, -0.42)
    ax.set_xlabel(r"UEC (CNY km$^{-1}$)")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.grid(axis="x", color="#DDDDDD", linewidth=0.45, alpha=0.85)
    ax.tick_params(axis="y", length=0, pad=1.2)
    ax.tick_params(axis="x", pad=1.2)
    ax.set_xlim(float(data[SERIES].min().min()) - 0.14, float(data[SERIES].max().max()) + 0.14)
    handles = [Line2D([0], [0], marker=MARKERS[s], linestyle="None", markersize=4.5,
                      markerfacecolor=COLORS[s], markeredgecolor="white", markeredgewidth=0.45,
                      color=COLORS[s], label=s) for s in SERIES]
    ax.legend(handles=handles, ncol=3, loc="lower left", bbox_to_anchor=(0.0, 0.995),
              frameon=False, columnspacing=0.55, handletextpad=0.28, borderaxespad=0, labelspacing=0.20)
    fig.subplots_adjust(left=0.29, right=0.98, bottom=0.07, top=0.955)
    fig.savefig(FIGURES / "fig9.pdf", bbox_inches="tight", facecolor="white", pad_inches=0.01)
    fig.savefig(FIGURES / "fig9.png", dpi=600, bbox_inches="tight", facecolor="white", pad_inches=0.01)
    plt.close(fig)


def main() -> None:
    data = load_data()
    export = data[["_key", "route_name", "distance_km", *SERIES]].rename(columns={"_key": "corridor_id"})
    export.to_csv(HYDROGEN_OUT / "hydrogen_comparison_plot_data.csv", index=False, encoding="utf-8-sig")
    plot(data)
    print(f"Rendered the final five-scenario cost comparison for {len(data)} corridors from saved results.")


if __name__ == "__main__":
    main()
