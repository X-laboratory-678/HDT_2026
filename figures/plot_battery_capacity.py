"""Publication figure for corridor-specific battery capacity results.

Reads saved capacity results and configuration. It does not call an optimizer.
Run with: python plot_battery_capacity.py
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import math
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib.lines import Line2D
from PIL import Image
from matplotlib.patches import Patch


# ------------------------------ Paths ------------------------------------
ROOT = Path(__file__).resolve().parents[2]
REV = ROOT / "revision"
G19 = REV / "goal_19"
OUT = REV / "goal_20"
SUPP = G19 / "supplement"
MAIN_CSV = G19 / "corridor_minimum_battery_capacity.csv"
PACK_CSV = G19 / "commercial_pack_feasibility_35_corridors.csv"
PACK_DETAIL_CSV = G19 / "g2_g30_commercial_pack_comparison.csv"
FINDINGS_CSV = SUPP / "corridor_capacity_findings.csv"
RUN_CONFIG = ROOT / "data" / "parameters" / "battery_capacity_run_config.json"
MODEL_PY = ROOT / "py" / "UECstation" / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py"

# ------------------------------ Style ------------------------------------
MM = 1 / 25.4
# The tight export trims unused canvas margins; this canvas yields an exported
# vector page close to 180 mm wide while retaining a ~165–170 mm page height.
FIG_W_MM, FIG_H_MM = 187.2, 165.0
FONT = "Arial"
FS_BASE = 7.2
FS_TICK = 7.0
FS_LABEL = 7.4
FS_TITLE = 8.0
FS_NOTE = 5.7
LW = 0.75
GRID = "#E3E7E8"
TEXT = "#20262E"
MUTED = "#626D73"
CAP_REF = "#59656B"
CAP_MEAN = "#A4573B"
COLORS = {1.50: "#3F6E64", 1.56: "#7570B3", 1.62: "#C46A42"}
CAPACITY_PALE = "#C9D5D2"
PACK_LOW = "#B6C0C3"
PACK_VALID = "#3F6E64"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def route_id(value: str) -> str:
    m = re.search(r"(?i)G\s*0*(\d+)", str(value))
    if not m:
        raise ValueError(f"Cannot extract corridor ID from {value!r}")
    return f"G{int(m.group(1))}"


def read_sources():
    required = [MAIN_CSV, PACK_CSV, PACK_DETAIL_CSV, FINDINGS_CSV, RUN_CONFIG, MODEL_PY]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        raise FileNotFoundError("Required Goal 19 source files missing: " + "; ".join(missing))

    main = pd.read_csv(MAIN_CSV, encoding="utf-8-sig")
    pack = pd.read_csv(PACK_CSV, encoding="utf-8-sig")
    pack_detail = pd.read_csv(PACK_DETAIL_CSV, encoding="utf-8-sig")
    findings = pd.read_csv(FINDINGS_CSV, encoding="utf-8-sig")
    config = json.loads(RUN_CONFIG.read_text(encoding="utf-8"))
    source_text = MODEL_PY.read_text(encoding="utf-8")

    main_required = ["走廊编号及名称", "单程距离_km", "最大连续未补能距离_km",
                     "理论容量下界_kWh", "最低可行额定容量_kWh", "容量求解状态",
                     "容量求解下界_kWh", "容量求解相对间隙"]
    finding_required = ["走廊编号及名称", "由容量与站间距反推的模型能耗_kWh_per_km"]
    pack_required = ["走廊编号及名称", "最低可行容量_kWh", "选定最小标准容量_kWh",
                     "固定站网运行可行", "求解状态"]
    detail_required = ["走廊", "容量配置_kWh", "是否可行", "求解状态"]
    for df, cols, label in ((main, main_required, "main capacity CSV"),
                            (findings, finding_required, "supplement findings CSV"),
                            (pack, pack_required, "commercial pack CSV"),
                            (pack_detail, detail_required, "G2/G30 pack detail CSV")):
        absent = [c for c in cols if c not in df.columns]
        if absent:
            raise KeyError(f"{label} lacks columns: {absent}; actual columns={list(df.columns)}")

    for df in (main, findings, pack):
        df["corridor_id"] = df["走廊编号及名称"].map(route_id)
        if df["corridor_id"].duplicated().any():
            dup = df.loc[df["corridor_id"].duplicated(False), "corridor_id"].tolist()
            raise ValueError(f"Duplicate corridor IDs: {dup}")
    findings = findings[["corridor_id", "由容量与站间距反推的模型能耗_kWh_per_km"]].copy()
    merged = main.merge(findings, on="corridor_id", how="outer", validate="one_to_one", indicator="finding_merge")
    if not (merged["finding_merge"] == "both").all():
        raise ValueError("Main capacity and Supplement findings do not match 1:1")
    pack = pack[["corridor_id", "最低可行容量_kWh", "选定最小标准容量_kWh", "固定站网运行可行", "求解状态"]].copy()
    merged = merged.merge(pack, on="corridor_id", how="outer", validate="one_to_one", indicator="pack_merge")
    if not (merged["pack_merge"] == "both").all():
        raise ValueError("Main capacity and pack feasibility do not match 1:1")

    num_cols = ["单程距离_km", "最大连续未补能距离_km", "理论容量下界_kWh",
                "最低可行额定容量_kWh", "容量求解下界_kWh", "容量求解相对间隙",
                "由容量与站间距反推的模型能耗_kWh_per_km", "最低可行容量_kWh",
                "选定最小标准容量_kWh"]
    for c in num_cols:
        merged[c] = pd.to_numeric(merged[c], errors="coerce")
    merged["model_energy_kWh_per_km"] = merged["由容量与站间距反推的模型能耗_kWh_per_km"]
    merged["min_capacity_kWh"] = merged["最低可行额定容量_kWh"]
    merged["max_gap_km"] = merged["最大连续未补能距离_km"]
    merged["theory_capacity_kWh"] = merged["理论容量下界_kWh"]

    soc_initial = float(config["soc_start_fraction"])
    soc_min = float(config["soc_min_fraction"])
    soc_window = soc_initial - soc_min
    if not 0 < soc_window <= 1:
        raise ValueError(f"Invalid SOC window: {soc_initial}, {soc_min}")
    merged["soc_initial"] = soc_initial
    merged["soc_minimum"] = soc_min
    merged["soc_window"] = soc_window
    merged["capacity_saving_pct_calc"] = (750 - merged["min_capacity_kWh"]) / 750 * 100
    merged["theory_capacity_calc_kWh"] = merged["model_energy_kWh_per_km"] * merged["max_gap_km"] / soc_window

    tiers = sorted(merged["model_energy_kWh_per_km"].dropna().unique().tolist())
    expected_tiers = [1.50, 1.56, 1.62]
    if len(tiers) != 3 or not np.allclose(tiers, expected_tiers, atol=1e-8, rtol=0):
        raise ValueError(f"Unexpected energy tiers {tiers}; expected tiers from Goal 19 model")
    # Check the actual implementation that forms the three route-distance tiers.
    required_code = ["energy_penalty_per_ton = 0.04", "if total_dist < 1000:",
                     "elif total_dist < 2000:", "e_km_adjusted = e_km_base + (3.5 - 2.0) * energy_penalty_per_ton",
                     "e_km_adjusted = e_km_base + (5.0 - 2.0) * energy_penalty_per_ton"]
    for snippet in required_code:
        if snippet not in source_text:
            raise ValueError(f"Could not verify energy tier code in {MODEL_PY}: {snippet}")

    return merged, pack_detail, config, source_text


def make_validation(data, pack_detail, config):
    optimal_main = data["容量求解状态"].astype(str).str.lower().eq("optimal")
    optimal_pack = data["求解状态"].astype(str).str.lower().eq("optimal")
    pack_full = data["固定站网运行可行"].astype(str).str.lower().isin(["true", "1"])
    lower_bound_match = np.isclose(data["min_capacity_kWh"], data["theory_capacity_calc_kWh"], atol=2e-6, rtol=0)
    solver_lb_match = np.isclose(data["min_capacity_kWh"], data["容量求解下界_kWh"], atol=2e-6, rtol=0)

    detail = pack_detail.copy()
    detail["corridor_id"] = detail["走廊"].map(route_id)
    detail["容量配置_kWh"] = pd.to_numeric(detail["容量配置_kWh"], errors="coerce")
    low_options = detail[detail["容量配置_kWh"].isin([423, 513, 600])]
    reference_options = detail[detail["容量配置_kWh"].eq(750)]
    # Whole-sample low-pack infeasibility comes from the 35 solved lower bounds,
    # not from independent 35-corridor MILP runs for each smaller pack.
    counts = data["min_capacity_kWh"].notna().sum()
    pack_scenarios = []
    for cap in [423, 513, 600, 750]:
        if cap < data["min_capacity_kWh"].min():
            n = 0
            basis = "所有35条走廊已求得最低可行容量均高于该容量；由容量下界判定，不是逐走廊独立MILP求解"
        elif cap == 750:
            n = int((pack_full & optimal_pack & data["选定最小标准容量_kWh"].eq(750)).sum())
            basis = "35条走廊固定OCP站网下完整运行模型验证"
        else:
            n = int((data["min_capacity_kWh"] <= cap + 1e-9).sum())
            basis = "依据已求得的最低可行容量下界判定；需单独运行验证固定配置"
        pack_scenarios.append({"capacity_kWh": cap, "feasible_corridors": n, "total_corridors": 35,
                               "evidence_basis": basis})

    checks = {
        "corridors_35_and_unique_ids": len(data) == 35 and data["corridor_id"].nunique() == 35,
        "three_source_tables_matched_one_to_one": len(data) == 35,
        "minimum_capacity_solver_optimal_all_35": int(optimal_main.sum()) == 35,
        "commercial_pack_solver_optimal_all_35": int(optimal_pack.sum()) == 35,
        "minimum_capacity_equals_soc_energy_distance_lower_bound_all_35": bool(lower_bound_match.all()),
        "minimum_capacity_matches_solver_lower_bound_all_35": bool(solver_lb_match.all()),
        "750_reference_full_fixed_network_validation_all_35": int((pack_full & optimal_pack & data["选定最小标准容量_kWh"].eq(750)).sum()) == 35,
        "all_423_513_600_below_minimum_capacity": bool(all(cap < data["min_capacity_kWh"].min() for cap in [423, 513, 600])),
        "G2_G30_pack_detail_has_low_and_reference_scenarios": set([423, 513, 600, 750]).issubset(set(detail["容量配置_kWh"].dropna().astype(int))),
    }
    if not all(checks.values()):
        raise AssertionError(f"Goal 20 validation failed: {[k for k,v in checks.items() if not v]}")
    return {
        "goal": "Goal 20",
        "status": "validated_pending_visual_review",
        "source_files": {str(p): sha256(p) for p in [MAIN_CSV, PACK_CSV, PACK_DETAIL_CSV, FINDINGS_CSV, RUN_CONFIG, MODEL_PY]},
        "source_row_counts": {"minimum_capacity": len(data), "commercial_pack_35": len(data), "g2_g30_pack_scenarios": len(pack_detail)},
        "verified_results": {
            "corridors": int(counts),
            "minimum_feasible_capacity_min_kWh": float(data["min_capacity_kWh"].min()),
            "minimum_feasible_capacity_max_kWh": float(data["min_capacity_kWh"].max()),
            "minimum_feasible_capacity_mean_kWh": float(data["min_capacity_kWh"].mean()),
            "minimum_feasible_capacity_median_kWh": float(data["min_capacity_kWh"].median()),
            "capacity_saving_vs_750_min_pct": float(data["capacity_saving_pct_calc"].min()),
            "capacity_saving_vs_750_max_pct": float(data["capacity_saving_pct_calc"].max()),
            "capacity_saving_vs_750_mean_pct": float(data["capacity_saving_pct_calc"].mean()),
            "max_lower_bound_abs_difference_kWh": float((data["min_capacity_kWh"] - data["theory_capacity_calc_kWh"]).abs().max()),
            "energy_tier_counts": {f"{float(k):.2f}": int(v) for k,v in data["model_energy_kWh_per_km"].value_counts().sort_index().items()},
            "max_uninterrupted_distance_range_km": [float(data["max_gap_km"].min()), float(data["max_gap_km"].max())],
            "pack_feasibility": pack_scenarios,
            "soc_initial_fraction": float(config["soc_start_fraction"]),
            "soc_minimum_fraction": float(config["soc_min_fraction"]),
        },
        "checks": checks,
        "optimization_rerun": False,
        "source_data_modified": False,
        "visual_review": "pending",
    }


def make_plot_data(data):
    records = []
    # Corridor values used by panel a and panel b.
    for _, r in data.sort_values("min_capacity_kWh").iterrows():
        records.append({"record_type": "corridor_result", "corridor_id": r["corridor_id"],
            "corridor_name": r["走廊编号及名称"], "distance_km": r["单程距离_km"],
            "maximum_uninterrupted_distance_km": r["max_gap_km"],
            "energy_kWh_per_km": r["model_energy_kWh_per_km"],
            "minimum_feasible_capacity_kWh": r["min_capacity_kWh"],
            "theoretical_lower_bound_kWh": r["theory_capacity_calc_kWh"],
            "capacity_saving_vs_750_pct": r["capacity_saving_pct_calc"],
            "solver_status": r["容量求解状态"], "solver_relative_gap": r["容量求解相对間隙"] if "容量求解相對間隙" in r else r["容量求解相对间隙"],
            "evidence": "Goal19 fixed OCP network; minimum-capacity MILP; saved result"})
    # Actual-domain lower-bound lines for panel b (no extrapolation).
    dmin, dmax = float(data["max_gap_km"].min()), float(data["max_gap_km"].max())
    for tier in sorted(data["model_energy_kWh_per_km"].unique()):
        for d in np.linspace(dmin, dmax, 101):
            records.append({"record_type": "theory_curve", "corridor_id": "", "corridor_name": "",
                "maximum_uninterrupted_distance_km": float(d), "energy_kWh_per_km": float(tier),
                "minimum_feasible_capacity_kWh": np.nan,
                "theoretical_lower_bound_kWh": float(tier * d / data["soc_window"].iloc[0]),
                "capacity_saving_vs_750_pct": np.nan, "solver_status": "", "solver_relative_gap": np.nan,
                "evidence": "B_lower=e*d/(SOC_ini-SOC_min), plotted only across observed distance range"})
    # Coincident exact coordinates are represented once in plot and explicitly counted.
    groups = data.groupby(["max_gap_km", "min_capacity_kWh", "model_energy_kWh_per_km"], as_index=False).agg(
        coincident_corridors=("corridor_id", lambda s: ";".join(sorted(s))),
        coincident_count=("corridor_id", "size"))
    for _, r in groups.iterrows():
        records.append({"record_type": "coincident_scatter_group", "corridor_id": r["coincident_corridors"],
            "corridor_name": "", "maximum_uninterrupted_distance_km": r["max_gap_km"],
            "energy_kWh_per_km": r["model_energy_kWh_per_km"],
            "minimum_feasible_capacity_kWh": r["min_capacity_kWh"],
            "theoretical_lower_bound_kWh": r["min_capacity_kWh"], "capacity_saving_vs_750_pct": np.nan,
            "coincident_count": int(r["coincident_count"]), "solver_status": "",
            "solver_relative_gap": np.nan, "evidence": "Exact coordinate group; no jitter"})
    # Feasibility counts and evidence basis for panel c.
    for cap in [423, 513, 600, 750]:
        if cap < data["min_capacity_kWh"].min():
            n, basis = 0, "All 35 corridor minima exceed capacity; lower-bound inference"
        else:
            feasible = data["固定站网运行可行"].astype(str).str.lower().isin(["true", "1"])
            n = int((feasible & data["求解状态"].astype(str).str.lower().eq("optimal") & data["选定最小标准容量_kWh"].eq(cap)).sum())
            basis = "Full fixed-network operation model verification"
        records.append({"record_type": "pack_option", "capacity_option_kWh": cap,
            "feasible_corridors": n, "total_corridors": 35, "minimum_feasible_capacity_kWh": np.nan,
            "evidence": basis})
    return pd.DataFrame.from_records(records)


def style_axis(ax):
    ax.tick_params(axis="both", labelsize=FS_TICK, width=LW, length=2.3, direction="out", colors=TEXT)
    for s in ax.spines.values():
        s.set_color("#768187")
        s.set_linewidth(LW)
    ax.xaxis.label.set_size(FS_LABEL)
    ax.yaxis.label.set_size(FS_LABEL)
    ax.xaxis.label.set_color(TEXT)
    ax.yaxis.label.set_color(TEXT)


def plot_figure(data, plot_data):
    matplotlib.rcParams.update({
        "font.family": FONT, "font.size": FS_BASE, "axes.labelsize": FS_LABEL,
        "axes.titlesize": FS_TITLE, "axes.titleweight": "normal", "text.color": TEXT,
        "axes.labelcolor": TEXT, "xtick.color": TEXT, "ytick.color": TEXT,
        "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
        "axes.unicode_minus": False, "savefig.facecolor": "white",
    })
    fig = plt.figure(figsize=(FIG_W_MM * MM, FIG_H_MM * MM), facecolor="white")
    gs = fig.add_gridspec(2, 2, width_ratios=[1.28, 1.0], height_ratios=[1, 1],
                          left=0.115, right=0.985, bottom=0.14, top=0.96,
                          wspace=0.38, hspace=0.43)
    axa = fig.add_subplot(gs[:, 0])
    axb = fig.add_subplot(gs[0, 1])
    axc = fig.add_subplot(gs[1, 1])

    # (a) Corridor-specific capacities, sorted by the actual minimum capacity.
    a = data.sort_values(["min_capacity_kWh", "corridor_id"]).reset_index(drop=True)
    y = np.arange(len(a))
    for yi, (_, r) in zip(y, a.iterrows()):
        axa.hlines(yi, r["min_capacity_kWh"], 750, color=CAPACITY_PALE, linewidth=0.8, zorder=1)
    for tier in sorted(COLORS):
        subset = a["model_energy_kWh_per_km"].eq(tier)
        axa.scatter(a.loc[subset, "min_capacity_kWh"], y[subset], s=19, color=COLORS[tier],
                    edgecolors="white", linewidths=0.42, zorder=3,
                    label=f"{tier:.2f} kWh/km")
    axa.axvline(750, color=CAP_REF, linestyle=(0, (3.0, 2.2)), linewidth=1.0, zorder=0)
    mean_cap = float(a["min_capacity_kWh"].mean())
    axa.axvline(mean_cap, color=CAP_MEAN, linestyle=(0, (2.4, 2.0)), linewidth=1.0, zorder=0)
    axa.set_xlim(650, 755)
    axa.set_ylim(-0.8, len(a)-0.2)
    axa.invert_yaxis()
    axa.set_yticks(y)
    axa.set_yticklabels(a["corridor_id"], fontsize=7.0)
    axa.set_xticks([650, 675, 700, 725, 750])
    axa.set_xlabel("Minimum feasible battery capacity (kWh)", labelpad=4)
    axa.set_ylabel("Freight corridor", labelpad=5)
    axa.grid(axis="x", color=GRID, linewidth=0.55, zorder=0)
    axa.set_axisbelow(True)
    axa.set_title("", pad=0)
    axa.text(-0.13, 1.035, "a", transform=axa.transAxes, fontsize=10.3,
             fontweight="bold", va="bottom", ha="left", color=TEXT)
    axa.text(mean_cap-1.5, -0.1, f"Mean {mean_cap:.1f}", color=CAP_MEAN, fontsize=FS_NOTE,
             ha="right", va="bottom", clip_on=False)
    axa.text(749.2, -0.1, "750-kWh reference", color=CAP_REF, fontsize=FS_NOTE,
             ha="right", va="bottom", clip_on=False)
    handles = [Line2D([0], [0], marker="o", linestyle="", markersize=4.0,
                      markerfacecolor=COLORS[t], markeredgecolor="white", label=f"{t:.2f} kWh/km")
               for t in sorted(COLORS)]
    # The lower-left corner has no corridor markers or reference connectors;
    # placing the key there keeps the high-capacity points fully visible.
    axa.legend(handles=handles, title="Route energy", frameon=False, fontsize=FS_NOTE,
               title_fontsize=FS_NOTE, loc="lower left", borderaxespad=0.25,
               handletextpad=0.35, labelspacing=0.3)
    # Exact affine inverse: secondary axis is capacity saving relative to 750 kWh.
    def cap_to_save(x): return (750 - np.asarray(x)) / 750 * 100
    def save_to_cap(x): return 750 - np.asarray(x) * 750 / 100
    sec = axa.secondary_xaxis("top", functions=(cap_to_save, save_to_cap))
    sec.set_xlabel("Capacity saving vs 750-kWh reference (%)", fontsize=FS_LABEL, labelpad=4)
    primary_ticks = [650, 675, 700, 725, 750]
    sec_ticks = [float(cap_to_save(x)) for x in primary_ticks]
    sec.set_xticks(sec_ticks)
    sec.set_xticklabels([f"{x:.1f}" for x in sec_ticks], fontsize=FS_TICK)
    sec.tick_params(width=LW, length=2.3, direction="out", colors=TEXT)
    sec.spines["top"].set_color("#768187")
    sec.spines["top"].set_linewidth(LW)

    # (b) Physical lower-bound mechanism and exact MILP result coordinates.
    b = data.copy()
    dmin, dmax = float(b["max_gap_km"].min()), float(b["max_gap_km"].max())
    xcurve = np.linspace(dmin, dmax, 150)
    for tier in sorted(COLORS):
        ycurve = tier * xcurve / float(b["soc_window"].iloc[0])
        axb.plot(xcurve, ycurve, color=COLORS[tier], linewidth=1.1, alpha=0.82,
                 label=f"{tier:.2f} kWh/km")
    groups = b.groupby(["max_gap_km", "min_capacity_kWh", "model_energy_kWh_per_km"], as_index=False).agg(
        n=("corridor_id", "size"), ids=("corridor_id", lambda s: ",".join(sorted(s))))
    for tier in sorted(COLORS):
        g = groups[groups["model_energy_kWh_per_km"].eq(tier)]
        sizes = 25 + (g["n"].to_numpy() - 1) * 12
        axb.scatter(g["max_gap_km"], g["min_capacity_kWh"], s=sizes, color=COLORS[tier],
                    edgecolors="white", linewidths=0.55, zorder=3)
        for _, r in g[g["n"] > 1].iterrows():
            axb.annotate(f"n={int(r['n'])}", (r["max_gap_km"], r["min_capacity_kWh"]),
                         xytext=(3, 4), textcoords="offset points", fontsize=FS_NOTE,
                         color=TEXT, ha="left", va="bottom")
    axb.set_xlim(dmin - 1, dmax + 1)
    ymax = max(float(b["min_capacity_kWh"].max()), max(t * dmax / float(b["soc_window"].iloc[0]) for t in COLORS))
    axb.set_ylim(640, ymax + 14)
    xtick_min = math.ceil(dmin / 5) * 5
    axb.set_xticks(np.arange(xtick_min, dmax + 0.01, 5))
    axb.set_xlabel("Maximum uninterrupted travel distance (km)", labelpad=3)
    axb.set_ylabel("Minimum feasible battery capacity (kWh)", labelpad=3)
    axb.grid(color=GRID, linewidth=0.5)
    axb.set_axisbelow(True)
    axb.text(-0.12, 1.035, "b", transform=axb.transAxes, fontsize=10.3,
             fontweight="bold", va="bottom", ha="left", color=TEXT)
    axb.legend(frameon=False, fontsize=FS_NOTE, ncol=1, loc="upper left",
               borderaxespad=0.25, handlelength=1.7, labelspacing=0.28,
               title="Theory and MILP results", title_fontsize=FS_NOTE)

    # (c) Pack-size evidence.  Smaller choices are lower-bound inferences;
    # the 750-kWh reference is directly validated in the full fixed-network model.
    capacities = [423, 513, 600, 750]
    feasible_counts = [0, 0, 0, int((b["固定站网运行可行"].astype(str).str.lower().isin(["true", "1"]) &
                                      b["求解状态"].astype(str).str.lower().eq("optimal") &
                                      b["选定最小标准容量_kWh"].eq(750)).sum())]
    yy = np.arange(len(capacities))
    colors = [PACK_LOW, PACK_LOW, PACK_LOW, PACK_VALID]
    axc.barh(yy, feasible_counts, height=0.58, color=colors, edgecolor="none", zorder=2)
    axc.set_yticks(yy)
    axc.set_yticklabels([f"{c} kWh" for c in capacities], fontsize=FS_TICK)
    axc.invert_yaxis()
    axc.set_xlim(0, 39)
    axc.set_xticks([0, 10, 20, 30, 35])
    axc.set_xlabel("Number of feasible corridors", labelpad=3)
    axc.set_ylabel("Battery capacity option", labelpad=3)
    axc.grid(axis="x", color=GRID, linewidth=0.5, zorder=0)
    axc.set_axisbelow(True)
    axc.text(-0.12, 1.035, "c", transform=axc.transAxes, fontsize=10.3,
             fontweight="bold", va="bottom", ha="left", color=TEXT)
    for i, (cap, n) in enumerate(zip(capacities, feasible_counts)):
        xpos = n + 0.7 if n > 0 else 0.7
        axc.text(xpos, i, f"{n}/35", va="center", ha="left", fontsize=FS_TICK,
                 color=TEXT, fontweight="bold" if cap == 750 else "normal")
    for ax in (axa, axb, axc):
        style_axis(ax)
    fig.savefig(OUT / "battery_capacity_analysis.pdf", bbox_inches="tight", metadata={
        "Title": "Corridor-specific battery capacity requirements",
        "Author": "Goal 20 post-processing from saved Goal 19 results"})
    fig.savefig(OUT / "battery_capacity_analysis.svg", bbox_inches="tight")
    fig.savefig(OUT / "battery_capacity_analysis.png", dpi=600, bbox_inches="tight")
    plt.close(fig)


def write_report(validation):
    v = validation["verified_results"]
    pack_lines = "\n".join(f"| {r['capacity_kWh']} | {r['feasible_corridors']}/35 | {r['evidence_basis']} |" for r in v["pack_feasibility"])
    text = f"""# Goal 20：走廊电池容量配置综合分析图

## 结果摘要

基于Goal 19已保存的35条走廊固定OCP站网最低容量结果，最低可行额定容量为 **{v['minimum_feasible_capacity_min_kWh']:.3f}–{v['minimum_feasible_capacity_max_kWh']:.3f} kWh**，平均值 **{v['minimum_feasible_capacity_mean_kWh']:.3f} kWh**，中位数 **{v['minimum_feasible_capacity_median_kWh']:.3f} kWh**。相对于750 kWh参考容量，容量节约范围为 **{v['capacity_saving_vs_750_min_pct']:.2f}%–{v['capacity_saving_vs_750_max_pct']:.2f}%**，平均 **{v['capacity_saving_vs_750_mean_pct']:.2f}%**。

35条结果均为最优状态；每条走廊最低可行容量与SOC可用窗口下的理论能量下界一致，最大绝对差为 **{v['max_lower_bound_abs_difference_kWh']:.3g} kWh**。最大连续未补能距离为 **{v['max_uninterrupted_distance_range_km'][0]:.3f}–{v['max_uninterrupted_distance_range_km'][1]:.3f} km**。模型采用SOC初始值{v['soc_initial_fraction']:.0%}、最低SOC {v['soc_minimum_fraction']:.0%}，理论下界按 `B_lower=e×d_max/(SOC_ini−SOC_min)` 计算。

## 图中各面板

- **(a)** 按最低可行容量排序展示35条走廊。颜色表示模型中依据路线里程分档形成的能耗1.50、1.56、1.62 kWh/km；容量轴顶部给出相对于750 kWh参考配置的节约率。该节约率是“相对参考容量”的容量差，不表示OCP站网相对未优化站网的降幅。
- **(b)** 将固定OCP站网下的MILP最低容量结果叠加到三种能耗档位的理论下界线上。完全重合的点按真实坐标合并并标注样本数，没有抖动或回归拟合。容量结果同时受SOC可用窗口、能耗和最大连续未补能距离约束；图示不把差异单独归因为站间距。
- **(c)** 展示容量选项的样本可行性证据。423、513、600 kWh低于全部35条走廊已求得的最低容量，因此以容量下界判断0/35，未声称对这三种容量逐走廊各自进行了35次MILP验证。750 kWh作为参考配置，基于Goal 19固定OCP站网完整运行模型验证为{v['pack_feasibility'][3]['feasible_corridors']}/35。

## 容量选项证据

| 容量选项 (kWh) | 可行走廊数 | 证据口径 |
|---:|---:|---|
{pack_lines}

## 数据来源与可复现性

绘图脚本从以下Goal 19文件读取数据及模型设置：

- `{MAIN_CSV}`
- `{PACK_CSV}`
- `{PACK_DETAIL_CSV}`
- `{FINDINGS_CSV}`
- `{RUN_CONFIG}`
- 能耗分档核查程序：`{MODEL_PY}`

走廊以编号唯一匹配，三张35走廊表均一对一匹配；全部输出绘图数据另存于`{OUT / 'battery_capacity_plot_data.csv'}`。绘图没有重新求解优化模型，也未修改任何来源数据。

## 文件及检查

- 绘图脚本：`{OUT / 'plot_battery_capacity.py'}`
- PDF矢量图：`{OUT / 'battery_capacity_analysis.pdf'}`
- SVG矢量图：`{OUT / 'battery_capacity_analysis.svg'}`
- 600 dpi PNG：`{OUT / 'battery_capacity_analysis.png'}`
- 实际绘图数据：`{OUT / 'battery_capacity_plot_data.csv'}`
- 自动核验：`{OUT / 'goal_20_validation.json'}`

PDF采用TrueType字体嵌入设置，SVG保留可编辑文字。导出的PNG及PDF需进行人工目视检查；检查状态及导出属性记录于`goal_20_validation.json`。
"""
    (OUT / "goal_20_report_中文.md").write_text(text, encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    data, pack_detail, config, _ = read_sources()
    data = data.sort_values("corridor_id", key=lambda s: s.map(lambda x: int(x[1:]))).reset_index(drop=True)
    validation = make_validation(data, pack_detail, config)
    pdata = make_plot_data(data)
    pdata.to_csv(OUT / "battery_capacity_plot_data.csv", index=False, encoding="utf-8-sig", float_format="%.9g")
    plot_figure(data, pdata)
    validation["status"] = "outputs_created_pending_visual_review"
    validation["output_files"] = {}
    for name in ["plot_battery_capacity.py", "battery_capacity_analysis.pdf", "battery_capacity_analysis.svg",
                 "battery_capacity_analysis.png", "battery_capacity_plot_data.csv"]:
        p = OUT / name
        validation["output_files"][name] = {"exists": p.exists(), "bytes": p.stat().st_size if p.exists() else 0}
    validation["plot_data_rows"] = int(len(pdata))
    validation["plot_data_record_counts"] = {str(k): int(v) for k,v in pdata["record_type"].value_counts().items()}
    validation["font"] = {"requested": FONT, "resolved": font_manager.findfont(FONT, fallback_to_default=True)}
    write_report(validation)
    pdf_path = OUT / "battery_capacity_analysis.pdf"
    pdf_bytes = pdf_path.read_bytes()
    media_box = re.search(rb"/MediaBox\s*\[\s*[-+0-9.]+\s+[-+0-9.]+\s+([-+0-9.]+)\s+([-+0-9.]+)", pdf_bytes)
    if not media_box:
        raise ValueError("Could not read PDF MediaBox")
    pdf_w_pt, pdf_h_pt = map(float, media_box.groups())
    with Image.open(OUT / "battery_capacity_analysis.png") as png:
        png_size = list(png.size)
    svg_text = (OUT / "battery_capacity_analysis.svg").read_text(encoding="utf-8")
    validation["export_validation"] = {
        "pdf_page_size_mm": [pdf_w_pt / 72 * 25.4, pdf_h_pt / 72 * 25.4],
        "pdf_embedded_truetype_font_marker": (b"/FontFile2" in pdf_bytes),
        "svg_retains_editable_text": "<text" in svg_text and "Minimum feasible battery capacity" in svg_text,
        "png_pixel_size_at_600dpi": png_size,
        "visual_review": "pending",
    }
    validation["output_files"]["goal_20_report_中文.md"] = {"exists": True, "bytes": (OUT / "goal_20_report_中文.md").stat().st_size}
    validation["output_files"]["goal_20_validation.json"] = {"exists": True, "bytes": 0}
    (OUT / "goal_20_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    validation["output_files"]["goal_20_validation.json"]["bytes"] = (OUT / "goal_20_validation.json").stat().st_size
    (OUT / "goal_20_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    progress = {
        "goal": "Goal 20",
        "status": "pending_visual_review",
        "checkpoints": [
            {"step": "source_schema_and_35_corridor_id_match", "status": "complete"},
            {"step": "capacity_and_lower_bound_validation", "status": "complete"},
            {"step": "plot_data_csv_and_python_script", "status": "complete"},
            {"step": "pdf_svg_png_export", "status": "complete"},
            {"step": "visual_review_and_final_report", "status": "pending"},
        ],
        "last_checkpoint": "pdf_svg_png_export",
        "updated_at_local": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(),
        "source_data_modified": False,
        "optimization_rerun": False,
    }
    (OUT / "goal_20_progress.json").write_text(json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "outputs_created", "verified_results": validation["verified_results"],
                      "checks": validation["checks"], "plot_data_rows": len(pdata),
                      "font": validation["font"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
