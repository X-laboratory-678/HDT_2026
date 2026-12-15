"""Build the Goal 15 sensitivity figure from saved CSV results only.

No optimization is performed and no source result file is modified.
Run with: python plot_sensitivity_analysis.py
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import json
import re
from datetime import datetime
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.ticker import MaxNLocator


# -----------------------------------------------------------------------------
# User-adjustable figure settings
# -----------------------------------------------------------------------------
FONT_FAMILY = "Arial"
FONT_FALLBACKS = ["Arial", "Helvetica", "DejaVu Sans"]
BASE_FONT_SIZE = 7.4
PANEL_TITLE_SIZE = 8.2
AXIS_LABEL_SIZE = 7.4
TICK_LABEL_SIZE = 7.0
LEGEND_SIZE = 7.0
ANNOTATION_SIZE = 7.0
CORRIDOR_LABEL_SIZE = 7.0
AXIS_LINE_WIDTH = 0.75
TICK_LINE_WIDTH = 0.65
TICK_LENGTH = 2.6
INTERVAL_LINE_WIDTH = 1.15
SERIES_LINE_WIDTH = 1.7
MARKER_SIZE = 4.3
FIGURE_SIZE = (7.09, 6.85)  # 180 mm full-width print size
PANEL_A_SIZE = (7.8, 5.3)
PANEL_B_SIZE = (6.4, 9.2)
PANEL_C_SIZE = (6.2, 4.8)
PANEL_D_SIZE = (6.2, 4.8)
FIGURE_DPI = 600
SUBPLOT_LEFT = 0.105
SUBPLOT_RIGHT = 0.99
SUBPLOT_BOTTOM = 0.095
SUBPLOT_TOP = 0.95
GRID_WSPACE = 0.34
GRID_HSPACE = 0.34
COLORBAR_PAD = 0.02
COLORBAR_SHRINK = 0.84
ANNOTATION_CELL_SIZE = 7.1
CELL_COUNT_SIZE = 8.0

PALETTE = {
    "heatmap": "YlGn",
    "corridor": "#3F6E64",
    "highlight": "#C46A42",
    "charging": "#3F6E64",
    "storage": "#B9C4AE",
    "grid": "#D95F02",
    "power_line": "#3F6E64",
    "storage_line": "#D95F02",
    "capex_line": "#7570B3",
    "zero": "#4B5563",
    "gridline": "#E3E3E3",
    "text": "#20262E",
}

ROOT = Path(__file__).resolve().parents[2]
GOAL15 = ROOT / "revision" / "goal_15"
SUPPLEMENT = GOAL15 / "supplement"
OUTPUT_DIR = Path(__file__).resolve().parent
PROGRESS_FILE = OUTPUT_DIR / "goal_16_publication_polish_progress.json"


def update_progress(stage: str, status: str, completed: list[str], pending: list[str], extra=None):
    """Write an atomic restart checkpoint after each major stage."""
    record = {
        "goal": "Goal 16: sensitivity analysis plots",
        "status": status,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "stage": stage,
        "completed": completed,
        "pending": pending,
        "source_data_read_only": True,
        "optimization_rerun": False,
    }
    if extra:
        record.update(extra)
    temp = PROGRESS_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(PROGRESS_FILE)


def configure_matplotlib():
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": FONT_FALLBACKS,
        "font.size": BASE_FONT_SIZE,
        "axes.labelsize": AXIS_LABEL_SIZE,
        "axes.titlesize": PANEL_TITLE_SIZE,
        "xtick.labelsize": TICK_LABEL_SIZE,
        "ytick.labelsize": TICK_LABEL_SIZE,
        "legend.fontsize": LEGEND_SIZE,
        "axes.linewidth": AXIS_LINE_WIDTH,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "xtick.major.width": TICK_LINE_WIDTH,
        "ytick.major.width": TICK_LINE_WIDTH,
        "xtick.major.size": TICK_LENGTH,
        "ytick.major.size": TICK_LENGTH,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "savefig.transparent": False,
        "savefig.facecolor": "white",
        "axes.facecolor": "white",
        "figure.facecolor": "white",
        "text.color": PALETTE["text"],
        "axes.labelcolor": PALETTE["text"],
        "xtick.color": PALETTE["text"],
        "ytick.color": PALETTE["text"],
    })


def read_inputs():
    paths = {
        "vehicle_cases": GOAL15 / "vehicle_sensitivity_315_cases.csv",
        "scenario_summary": GOAL15 / "vehicle_sensitivity_scenario_summary.csv",
        "classification": GOAL15 / "corridor_robustness_classification.csv",
        "infra_route_results": GOAL15 / "infrastructure_sensitivity_results.csv",
        "infra_summary": GOAL15 / "infrastructure_sensitivity_summary.csv",
        "vehicle_deepdive": SUPPLEMENT / "vehicle_corridor_sensitivity_deepdive.csv",
        "strict_checks": SUPPLEMENT / "vehicle_strict_tolerance_near_parity_checks.csv",
        "infra_focused": SUPPLEMENT / "infrastructure_sensitivity_focused_summary.csv",
    }
    missing = [str(p) for p in paths.values() if not p.exists()]
    if missing:
        raise FileNotFoundError("Required Goal 15 CSV files are missing: " + "; ".join(missing))
    tables = {key: pd.read_csv(path, encoding="utf-8-sig") for key, path in paths.items()}
    expected = {
        "vehicle_cases": 315,
        "scenario_summary": 9,
        "classification": 35,
        "infra_route_results": 315,
        "infra_summary": 9,
        "vehicle_deepdive": 35,
        "strict_checks": 6,
        "infra_focused": 6,
    }
    for name, expected_rows in expected.items():
        actual = len(tables[name])
        if actual != expected_rows:
            raise ValueError(f"{paths[name].name}: expected {expected_rows} rows, found {actual}")
    return paths, tables


def prepare_data(tables):
    cases = tables["vehicle_cases"].copy()
    scen = tables["scenario_summary"].copy()
    deep = tables["vehicle_deepdive"].copy()
    strict = tables["strict_checks"].copy()
    classification = tables["classification"].copy()
    infra_routes = tables["infra_route_results"].copy()
    infra_summary = tables["infra_summary"].copy()
    infra_focused = tables["infra_focused"].copy()

    # The scenario summary is the source for panel A.
    tariff_col = "分时电价整体乘数"
    life_col = "电池寿命相对系数"
    count_col = "经济性走廊数"
    mean_col = "平均HBET_UEC_CNY每km"
    required_a = [tariff_col, life_col, count_col, mean_col]
    if any(c not in scen.columns for c in required_a):
        raise KeyError("Missing vehicle summary fields required by panel A")
    scen = scen[required_a].copy()
    for c in required_a:
        scen[c] = pd.to_numeric(scen[c], errors="raise")
    if scen.duplicated([tariff_col, life_col]).any():
        raise ValueError("Vehicle scenario summary contains duplicate tariff/lifetime pairs")
    tariffs = sorted(scen[tariff_col].unique())
    lifetimes = sorted(scen[life_col].unique())
    if len(tariffs) != 3 or len(lifetimes) != 3:
        raise ValueError("Panel A requires the saved 3x3 tariff/lifetime scenarios")
    if not (scen[count_col].between(0, 35).all() and np.isfinite(scen[mean_col]).all()):
        raise ValueError("Panel A contains invalid counts or non-finite mean UEC values")

    # Validate the corridor-level summary against the full 315-row data.
    cases["分时电价整体乘数"] = pd.to_numeric(cases["分时电价整体乘数"], errors="raise")
    cases["电池寿命相对系数"] = pd.to_numeric(cases["电池寿命相对系数"], errors="raise")
    cases["HBET减HDDT_CNY每km"] = pd.to_numeric(cases["HBET减HDDT_CNY每km"], errors="raise")
    baseline_cases = cases[(cases[tariff_col] == 1.0) & (cases[life_col] == 1.0)].copy()
    if len(baseline_cases) != 35 or baseline_cases["路线名称"].duplicated().any():
        raise ValueError("Expected 35 unique baseline corridors in the full sensitivity data")
    base_mean_from_cases = pd.to_numeric(baseline_cases["HBET_UEC_CNY每km"], errors="raise").mean()
    base_summary = scen[(scen[tariff_col] == 1.0) & (scen[life_col] == 1.0)]
    if len(base_summary) != 1 or not np.isclose(base_mean_from_cases, float(base_summary.iloc[0][mean_col]), atol=1e-9):
        raise ValueError("Baseline mean UEC does not match between the scenario summary and 315-row file")

    # Use the strict-tolerance solutions for the six checked corridors. The
    # battery depreciation is route-constant, so lifetime scenarios are
    # recovered by shifting only that saved fixed cost; no model is rerun.
    route_col = "路线名称"
    strict_by_route = strict.set_index(route_col)
    cases["绘图UEC差_CNY每km"] = cases["HBET减HDDT_CNY每km"].astype(float)
    cases["严格结果用于绘图基准点"] = False
    strict_records = []
    for route, row in strict_by_route.iterrows():
        if route not in set(cases[route_col]):
            raise ValueError(f"Strict-check corridor {route} is absent from the 315-row data")
        strict_uec_life1 = float(row["严格求解UEC_life1_CNY每km"])
        diesel = float(row["柴油UEC_CNY每km"])
        route_mask = cases[route_col] == route
        tariff_one_mask = route_mask & np.isclose(cases[tariff_col], 1.0)
        if not np.allclose(cases.loc[tariff_one_mask, "HDDT_UEC_CNY每km"].astype(float), diesel, rtol=0, atol=1e-9):
            raise ValueError(f"Diesel comparator mismatch in strict check for {route}")
        route_base_batt = float(cases.loc[route_mask, "基准电池折旧成本率_CNY每km"].iloc[0])
        life_cost = pd.to_numeric(cases.loc[tariff_one_mask, "情景电池折旧成本率_CNY每km"], errors="raise")
        cases.loc[tariff_one_mask, "绘图UEC差_CNY每km"] = strict_uec_life1 + life_cost.to_numpy() - route_base_batt - diesel
        cases.loc[tariff_one_mask, "严格结果用于绘图基准点"] = True
        strict_records.append({
            "路线名称": route,
            "Strict_UEC_life1_CNY_per_km": strict_uec_life1,
            "Strict_baseline_difference_CNY_per_km": strict_uec_life1 - diesel,
            "Strict_classification": row["严格分类"],
            "Strict_gap_lifetime_adjusted": float(row["严格寿命调整后gap"]),
        })

    # Deep-dive file supplies the nine-scenario range; verify it against all
    # 315 saved cases, then recompute after the six strict replacements above.
    route_ranges = cases.groupby(route_col)["绘图UEC差_CNY每km"].agg(["min", "max"]).reset_index()
    deep = deep.merge(classification[["路线名称", "经济性鲁棒分类"]], on="路线名称", how="left", validate="one_to_one")
    deep = deep.merge(route_ranges, on=route_col, how="left", validate="one_to_one")
    if deep["经济性鲁棒分类"].isna().any():
        raise ValueError("Robustness classification is missing for one or more corridors")
    deep_min_error = np.abs(deep["九情景最小差_CNY每km"].astype(float) - deep["min"].astype(float))
    deep_max_error = np.abs(deep["九情景最大差_CNY每km"].astype(float) - deep["max"].astype(float))
    if not np.allclose(deep["九情景最小差_CNY每km"].astype(float), deep["min"].astype(float), atol=2e-8, rtol=0):
        raise ValueError(f"Deep-dive minimum range mismatch; max absolute difference={deep_min_error.max():.6g}; routes={deep.loc[deep_min_error > 2e-8, route_col].tolist()}")
    if not np.allclose(deep["九情景最大差_CNY每km"].astype(float), deep["max"].astype(float), atol=2e-8, rtol=0):
        raise ValueError(f"Deep-dive maximum range mismatch; max absolute difference={deep_max_error.max():.6g}; routes={deep.loc[deep_max_error > 2e-8, route_col].tolist()}")
    deep = deep.drop(columns=["柴油UEC_CNY每km", "基准HBET_UEC_CNY每km", "基准差值_CNY每km", "基准经济性", "九情景最小差_CNY每km", "九情景最大差_CNY每km"], errors="ignore")
    corridor_plot = deep.merge(
        cases[(cases[tariff_col] == 1.0) & (cases[life_col] == 1.0)][[route_col, "绘图UEC差_CNY每km", "HDDT_UEC_CNY每km"]],
        on=route_col, how="left", validate="one_to_one",
    ).rename(columns={
        "绘图UEC差_CNY每km": "基准差值_CNY每km",
        "HDDT_UEC_CNY每km": "柴油UEC_CNY每km",
        "min": "九情景最小差_CNY每km",
        "max": "九情景最大差_CNY每km",
    })
    corridor_plot["Corridor_ID"] = corridor_plot[route_col].astype(str).str.extract(r"(?i)^g(\d+)", expand=False).map(lambda x: f"G{int(x)}")
    if corridor_plot["Corridor_ID"].isna().any() or len(corridor_plot) != 35:
        raise ValueError("Could not identify all 35 corridor IDs")
    corridor_plot = corridor_plot.sort_values("基准差值_CNY每km", ascending=True).reset_index(drop=True)
    special = corridor_plot[corridor_plot["经济性鲁棒分类"] == "稳定不具备经济性"]
    if set(special["Corridor_ID"]) != {"G10", "G1"} or len(special) != 2:
        raise ValueError("Expected G10 and G1 to be the only corridors above the diesel benchmark in all nine scenarios")
    corridor_plot["Highlight"] = np.where(
        corridor_plot["经济性鲁棒分类"] == "稳定不具备经济性",
        "Above diesel benchmark in all scenarios",
        "Scenario-dependent competitiveness",
    )
    corridor_plot["Strict_UEC_Used"] = corridor_plot["路线名称"].isin(strict_by_route.index)

    # Reaggregate infrastructure route data and compare with both saved
    # infrastructure summary files before plotting.
    numeric_infra = [
        "电网接入建设成本乘数", "Capture_Rate乘数", "日均服务电动重卡数量_辆每日每站",
        "总装机充电功率_MW", "总储能容量_MWh", "充电设施建设投资_CNY",
        "储能建设投资_CNY", "电网接入建设投资_CNY", "基础设施总CAPEX_CNY",
    ]
    for c in numeric_infra:
        infra_routes[c] = pd.to_numeric(infra_routes[c], errors="raise")
    aggregated = infra_routes.groupby(["电网接入建设成本乘数", "Capture_Rate乘数"], as_index=False)[numeric_infra[2:]].sum()
    infra_saved = infra_summary.copy()
    focused = infra_focused.copy()
    focused["电网成本乘数"] = pd.to_numeric(focused["电网成本乘数"], errors="raise")
    focused["Capture_Rate"] = pd.to_numeric(focused["Capture_Rate"], errors="raise")
    for c in ["总CAPEX_CNY", "装机功率_MW", "储能_MWh", "充电设施_CNY", "储能投资_CNY", "接网投资_CNY"]:
        focused[c] = pd.to_numeric(focused[c], errors="raise")

    def focused_row(analysis_text: str, grid_multiplier: float, capture_rate: float):
        subset = focused[
            focused["分析"].astype(str).str.contains(analysis_text, regex=False)
            & np.isclose(focused["电网成本乘数"], grid_multiplier)
            & np.isclose(focused["Capture_Rate"], capture_rate)
        ]
        if len(subset) != 1:
            raise ValueError(f"Expected exactly one focused infrastructure row for {analysis_text}, grid={grid_multiplier}, capture={capture_rate}")
        return subset.iloc[0]

    # Cross-check focused table against the raw 35-corridor route results.
    for _, frow in focused.iterrows():
        grid_multiplier = float(frow["电网成本乘数"])
        capture_multiplier = float(frow["Capture_Rate"]) / 0.2
        match = aggregated[
            np.isclose(aggregated["电网接入建设成本乘数"], grid_multiplier)
            & np.isclose(aggregated["Capture_Rate乘数"], capture_multiplier)
        ]
        if len(match) != 1:
            raise ValueError("Focused infrastructure scenario is absent from the 315-row route table")
        raw = match.iloc[0]
        comparisons = [
            (raw["基础设施总CAPEX_CNY"], frow["总CAPEX_CNY"]),
            (raw["总装机充电功率_MW"], frow["装机功率_MW"]),
            (raw["总储能容量_MWh"], frow["储能_MWh"]),
            (raw["充电设施建设投资_CNY"], frow["充电设施_CNY"]),
            (raw["储能建设投资_CNY"], frow["储能投资_CNY"]),
            (raw["电网接入建设投资_CNY"], frow["接网投资_CNY"]),
        ]
        if not all(np.isclose(a, b, rtol=1e-10, atol=1e-4) for a, b in comparisons):
            raise ValueError("Focused infrastructure summary does not match the raw route-result sums")

    panel_c = focused[
        focused["分析"].astype(str).str.contains("固定Capture_Rate=0.2", regex=False)
    ].sort_values("电网成本乘数").reset_index(drop=True)
    if len(panel_c) != 3:
        raise ValueError("Panel C requires three fixed-Capture_Rate=0.2 scenarios")
    panel_d = focused[
        focused["分析"].astype(str).str.contains("改变Capture_Rate服务流量", regex=False)
    ].sort_values("Capture_Rate").reset_index(drop=True)
    if len(panel_d) != 3:
        raise ValueError("Panel D requires Capture_Rate values 0.1, 0.2, and 0.4")
    if not np.allclose(panel_d["Capture_Rate"].to_numpy(), [0.1, 0.2, 0.4], atol=1e-10):
        raise ValueError("Unexpected Capture_Rate values in panel D")

    # Infrastructure summary file is also checked against raw route aggregation.
    for _, row in infra_saved.iterrows():
        gm = float(row["电网接入建设成本乘数"])
        cm = float(row["Capture_Rate服务流量捕获率乘数"])
        agg = aggregated[np.isclose(aggregated["电网接入建设成本乘数"], gm) & np.isclose(aggregated["Capture_Rate乘数"], cm)]
        if len(agg) != 1:
            raise ValueError("Infrastructure summary is missing a route scenario")
        if not np.isclose(float(agg.iloc[0]["基础设施总CAPEX_CNY"]), float(row["基础设施总CAPEX_CNY_走廊汇总未去重"]), rtol=1e-10, atol=1e-4):
            raise ValueError("Infrastructure summary and raw route results disagree")

    for col in ["充电设施_CNY", "储能投资_CNY", "接网投资_CNY", "总CAPEX_CNY", "装机功率_MW", "储能_MWh"]:
        panel_c[col] = pd.to_numeric(panel_c[col], errors="raise")
    panel_c["总CAPEX_十亿元"] = panel_c["总CAPEX_CNY"] / 1e9
    panel_d["装机功率_MW"] = pd.to_numeric(panel_d["装机功率_MW"], errors="raise")
    panel_d["储能_MWh"] = pd.to_numeric(panel_d["储能_MWh"], errors="raise")
    panel_d["总CAPEX_CNY"] = pd.to_numeric(panel_d["总CAPEX_CNY"], errors="raise")
    base_d = panel_d[np.isclose(panel_d["Capture_Rate"], 0.2)].iloc[0]
    panel_d["Relative_Installed_Power"] = panel_d["装机功率_MW"] / float(base_d["装机功率_MW"])
    panel_d["Relative_Energy_Storage"] = panel_d["储能_MWh"] / float(base_d["储能_MWh"])
    panel_d["Relative_Infrastructure_CAPEX"] = panel_d["总CAPEX_CNY"] / float(base_d["总CAPEX_CNY"])

    return {
        "paths": {k: str(v) for k, v in {
            "vehicle_cases": GOAL15 / "vehicle_sensitivity_315_cases.csv",
            "scenario_summary": GOAL15 / "vehicle_sensitivity_scenario_summary.csv",
            "classification": GOAL15 / "corridor_robustness_classification.csv",
            "infra_route_results": GOAL15 / "infrastructure_sensitivity_results.csv",
            "infra_summary": GOAL15 / "infrastructure_sensitivity_summary.csv",
            "vehicle_deepdive": SUPPLEMENT / "vehicle_corridor_sensitivity_deepdive.csv",
            "strict_checks": SUPPLEMENT / "vehicle_strict_tolerance_near_parity_checks.csv",
            "infra_focused": SUPPLEMENT / "infrastructure_sensitivity_focused_summary.csv",
        }.items()},
        "scenario_summary": scen.sort_values([tariff_col, life_col]).reset_index(drop=True),
        "tariffs": tariffs,
        "lifetimes": lifetimes,
        "corridors": corridor_plot,
        "strict_records": strict_records,
        "panel_c": panel_c,
        "panel_d": panel_d,
        "raw_vehicle_cases": cases,
        "source_row_counts": {k: len(v) for k, v in tables.items()},
        "baseline_mean": float(base_mean_from_cases),
        "baseline_count": int(float(base_summary.iloc[0][count_col])),
    }


def add_panel_letter(ax, label):
    ax.annotate(
        f"({label})", xy=(0, 1), xycoords="axes fraction",
        xytext=(-5, 0), textcoords="offset points",
        ha="right", va="bottom", fontsize=PANEL_TITLE_SIZE + 0.4,
        fontweight="bold", color=PALETTE["text"], annotation_clip=False,
    )


def style_axis(ax, grid_axis=None):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_linewidth(AXIS_LINE_WIDTH)
        ax.spines[side].set_color("#505862")
    ax.tick_params(axis="both", which="major", direction="out", width=TICK_LINE_WIDTH, length=TICK_LENGTH, pad=2.5)
    if grid_axis:
        ax.grid(axis=grid_axis, color=PALETTE["gridline"], linewidth=0.55, alpha=0.9, zorder=0)
        ax.set_axisbelow(True)


def draw_panel_a(ax, data, label=True, colorbar=True):
    scen = data["scenario_summary"]
    tariffs = data["tariffs"]
    lifetimes = data["lifetimes"]
    count_matrix = scen.pivot(index="分时电价整体乘数", columns="电池寿命相对系数", values="经济性走廊数").loc[tariffs, lifetimes]
    mean_matrix = scen.pivot(index="分时电价整体乘数", columns="电池寿命相对系数", values="平均HBET_UEC_CNY每km").loc[tariffs, lifetimes]
    cell_edges = np.arange(len(lifetimes) + 1, dtype=float) - 0.5
    image = ax.pcolormesh(
        cell_edges, cell_edges, count_matrix.to_numpy(dtype=float),
        cmap=PALETTE["heatmap"], vmin=0, vmax=35,
        shading="flat", edgecolors="white", linewidth=0.8,
    )
    ax.set_xlim(-0.5, len(lifetimes) - 0.5)
    ax.set_ylim(len(tariffs) - 0.5, -0.5)
    ax.set_xticks(np.arange(len(lifetimes)))
    ax.set_xticklabels([f"{x:g}" for x in lifetimes])
    ax.set_yticks(np.arange(len(tariffs)))
    ax.set_yticklabels([f"{y:g}" for y in tariffs])
    ax.set_xlabel("Relative battery lifetime")
    ax.set_ylabel("Electricity tariff multiplier")
    ax.set_title("Electricity price and battery lifetime", loc="left", pad=5)
    ax.text(0.99, 1.035, "Mean UEC (CNY/km)", transform=ax.transAxes, ha="right", va="bottom", fontsize=7.0, color=PALETTE["text"])
    ax.set_xticks(np.arange(-0.5, len(lifetimes), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(tariffs), 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=1.2)
    ax.tick_params(which="minor", bottom=False, left=False)
    for r_i, tariff in enumerate(tariffs):
        for c_i, lifetime in enumerate(lifetimes):
            count = int(count_matrix.loc[tariff, lifetime])
            mean = float(mean_matrix.loc[tariff, lifetime])
            color = "white" if count >= 25 else PALETTE["text"]
            ax.text(c_i, r_i - 0.10, f"{count}/35", ha="center", va="center", color=color, fontsize=CELL_COUNT_SIZE, fontweight="bold")
            ax.text(c_i, r_i + 0.14, f"{mean:.3f}", ha="center", va="center", color=color, fontsize=ANNOTATION_CELL_SIZE)
    baseline = scen[(np.isclose(scen["分时电价整体乘数"], 1.0)) & (np.isclose(scen["电池寿命相对系数"], 1.0))].iloc[0]
    best = scen.sort_values(["经济性走廊数", "平均HBET_UEC_CNY每km"], ascending=[False, True]).iloc[0]
    def cell_index(row):
        return lifetimes.index(float(row["电池寿命相对系数"])), tariffs.index(float(row["分时电价整体乘数"]))
    for row, edge in [(baseline, "#183A32"), (best, "#111827")]:
        c_i, r_i = cell_index(row)
        ax.add_patch(Rectangle((c_i - 0.5, r_i - 0.5), 1, 1, fill=False, edgecolor=edge, linewidth=2.2, zorder=4))
    if colorbar:
        cb = ax.figure.colorbar(image, ax=ax, fraction=0.042, pad=COLORBAR_PAD, shrink=COLORBAR_SHRINK)
        cb.set_label("Number of cost-competitive corridors", fontsize=AXIS_LABEL_SIZE)
        cb.ax.tick_params(labelsize=TICK_LABEL_SIZE, width=TICK_LINE_WIDTH, length=TICK_LENGTH)
        cb.outline.set_linewidth(0.55)
        if cb.solids is not None:
            cb.solids.set_rasterized(False)
    if label:
        add_panel_letter(ax, "a")
    style_axis(ax)
    return {"baseline_count": int(baseline["经济性走廊数"]), "best_count": int(best["经济性走廊数"]), "best_tariff": float(best["分时电价整体乘数"]), "best_lifetime": float(best["电池寿命相对系数"])}


def draw_panel_b(ax, data, label=True, legend=True):
    df = data["corridors"].copy().sort_values("基准差值_CNY每km", ascending=True).reset_index(drop=True)
    y = np.arange(len(df))
    for i, row in df.iterrows():
        color = PALETTE["highlight"] if row["Highlight"] == "Above diesel benchmark in all scenarios" else PALETTE["corridor"]
        ax.hlines(y[i], float(row["九情景最小差_CNY每km"]), float(row["九情景最大差_CNY每km"]), color=color, linewidth=INTERVAL_LINE_WIDTH, alpha=0.92, zorder=2)
        ax.scatter(float(row["基准差值_CNY每km"]), y[i], color=color, edgecolor="white", linewidth=0.35, s=MARKER_SIZE**2 * 2.4, zorder=3)
    ax.axvline(0, color=PALETTE["zero"], linestyle=(0, (3.0, 2.2)), linewidth=0.85, zorder=1)
    ax.set_yticks(y)
    ax.set_yticklabels(df["Corridor_ID"], fontsize=CORRIDOR_LABEL_SIZE)
    ax.invert_yaxis()
    ax.set_xlabel("UEC difference relative to HDDTs (CNY/km)")
    ax.set_ylabel("Freight corridors")
    ax.set_title("Corridor-level UEC robustness", loc="left", pad=4)
    # Reserve a blank band above the first corridor for the two-category legend.
    ax.set_ylim(len(df) - 0.5, -4.0)
    low = min(float(df["九情景最小差_CNY每km"].min()), 0.0)
    high = max(float(df["九情景最大差_CNY每km"].max()), 0.0)
    pad = max((high - low) * 0.045, 0.025)
    ax.set_xlim(low - pad, high + pad)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=6))
    ax.grid(axis="x", color=PALETTE["gridline"], linewidth=0.55, alpha=0.9, zorder=0)
    if legend:
        handles = [
            Line2D([0], [0], color=PALETTE["corridor"], linewidth=INTERVAL_LINE_WIDTH, marker="o", markerfacecolor=PALETTE["corridor"], markeredgecolor="white", markersize=MARKER_SIZE, label="Scenario-dependent competitiveness"),
            Line2D([0], [0], color=PALETTE["highlight"], linewidth=INTERVAL_LINE_WIDTH, marker="o", markerfacecolor=PALETTE["highlight"], markeredgecolor="white", markersize=MARKER_SIZE, label="Above diesel benchmark in all scenarios"),
        ]
        ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.0, 0.995), ncol=1, frameon=False, fontsize=LEGEND_SIZE, handlelength=1.1, labelspacing=0.16, handletextpad=0.4, borderaxespad=0.0)
    if label:
        add_panel_letter(ax, "b")
    style_axis(ax, grid_axis="x")
    return df


def draw_panel_c(ax, data, label=True, legend=True):
    df = data["panel_c"].copy().sort_values("电网成本乘数").reset_index(drop=True)
    x = np.arange(len(df))
    charging = df["充电设施_CNY"].to_numpy(dtype=float) / 1e9
    storage = df["储能投资_CNY"].to_numpy(dtype=float) / 1e9
    grid = df["接网投资_CNY"].to_numpy(dtype=float) / 1e9
    total = df["总CAPEX_CNY"].to_numpy(dtype=float) / 1e9
    width = 0.58
    ax.bar(x, charging, width, color=PALETTE["charging"], edgecolor="white", linewidth=0.45, label="Charging facilities", zorder=2)
    ax.bar(x, storage, width, bottom=charging, color=PALETTE["storage"], edgecolor="white", linewidth=0.45, label="Energy storage", zorder=2)
    ax.bar(x, grid, width, bottom=charging + storage, color=PALETTE["grid"], edgecolor="white", linewidth=0.45, label="Grid connection", zorder=2)
    for i, value in enumerate(total):
        ax.text(x[i], value + total.max() * 0.018, f"{value:.2f}", ha="center", va="bottom", fontsize=7.1, color=PALETTE["text"])
    ax.set_xticks(x)
    ax.set_xticklabels([f"{v:g}" for v in df["电网成本乘数"]])
    ax.set_xlabel("Grid connection cost multiplier")
    ax.set_ylabel("Infrastructure CAPEX (billion CNY)")
    ax.set_title("Grid connection cost", loc="left", pad=5)
    ax.set_ylim(0, float(total.max()) * 1.45)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
    if legend:
        ax.legend(loc="upper left", frameon=False, fontsize=LEGEND_SIZE, handlelength=1.0, labelspacing=0.05, handletextpad=0.35, borderaxespad=0.15)
    if label:
        add_panel_letter(ax, "c")
    style_axis(ax, grid_axis="y")
    return df


def draw_panel_d(ax, data, label=True, legend=True):
    df = data["panel_d"].copy().sort_values("Capture_Rate").reset_index(drop=True)
    x = df["Capture_Rate"].to_numpy(dtype=float)
    series = [
        ("Relative_Installed_Power", "Installed power", PALETTE["power_line"], "o", "-"),
        ("Relative_Energy_Storage", "Storage capacity", PALETTE["storage_line"], "s", "--"),
        ("Relative_Infrastructure_CAPEX", "Infrastructure CAPEX", PALETTE["capex_line"], "D", "-.")
    ]
    for column, name, color, marker, linestyle in series:
        y = df[column].to_numpy(dtype=float)
        ax.plot(x, y, color=color, marker=marker, linestyle=linestyle, linewidth=SERIES_LINE_WIDTH, markersize=MARKER_SIZE, markeredgecolor="white", markeredgewidth=0.35, label=name, zorder=3)
        # Endpoint labels use distinct offsets where series converge.
        for point_i in (0, len(x) - 1):
            xi, yi = x[point_i], y[point_i]
            label_offset = {
                ("o", 0): (-10, 8), ("s", 0): (0, -11), ("D", 0): (10, 8),
                ("o", 2): (-12, -12), ("s", 2): (0, 10), ("D", 2): (12, -4),
            }[(marker, point_i)]
            ax.annotate(f"{yi:.2f}", (xi, yi), textcoords="offset points", xytext=label_offset, ha="center", va="bottom" if label_offset[1] > 0 else "top", fontsize=ANNOTATION_SIZE, color=color, bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.9, "pad": 0.35})
    ax.axhline(1.0, color="#8A929B", linestyle=(0, (2, 2)), linewidth=0.65, zorder=1)
    ax.annotate("1.00", (0.2, 1.0), textcoords="offset points", xytext=(0, 10), ha="center", va="bottom", fontsize=ANNOTATION_SIZE, color=PALETTE["text"], bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.9, "pad": 0.35})
    ax.set_xticks(x)
    ax.set_xticklabels([f"{value:.0%}" for value in x])
    ax.set_xlabel("Traffic capture rate")
    ax.set_ylabel("Relative capacity and investment")
    ax.set_title("Service scale", loc="left", pad=5)
    ymax = max(float(df[c].max()) for c, *_ in series)
    ax.set_ylim(0, ymax * 1.48)
    ax.set_xlim(float(x.min()) - 0.045, float(x.max()) + 0.045)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
    if legend:
        ax.legend(loc="upper left", frameon=False, fontsize=LEGEND_SIZE, handlelength=1.5, labelspacing=0.4, borderaxespad=0.2)
    if label:
        add_panel_letter(ax, "d")
    style_axis(ax, grid_axis="y")
    return df


def build_plot_data(data):
    rows = []
    scen = data["scenario_summary"]
    for _, row in scen.iterrows():
        rows.append({
            "Panel": "a",
            "Tariff_Multiplier": row["分时电价整体乘数"],
            "Relative_Battery_Lifetime": row["电池寿命相对系数"],
            "Competitive_Corridors_n_of_35": row["经济性走廊数"],
            "Mean_HBET_UEC_CNY_per_km": row["平均HBET_UEC_CNY每km"],
            "Source": "vehicle_sensitivity_scenario_summary.csv",
        })
    for _, row in data["corridors"].iterrows():
        rows.append({
            "Panel": "b",
            "Corridor_ID": row["Corridor_ID"],
            "Baseline_UEC_Difference_CNY_per_km": row["基准差值_CNY每km"],
            "Nine_Scenario_Min_Difference_CNY_per_km": row["九情景最小差_CNY每km"],
            "Nine_Scenario_Max_Difference_CNY_per_km": row["九情景最大差_CNY每km"],
            "Robustness_Class": row["经济性鲁棒分类"],
            "Plot_Category": row["Highlight"],
            "Strict_UEC_Used": bool(row["Strict_UEC_Used"]),
            "Source": "vehicle_corridor_sensitivity_deepdive.csv; vehicle_sensitivity_315_cases.csv; vehicle_strict_tolerance_near_parity_checks.csv",
        })
    for _, row in data["panel_c"].iterrows():
        rows.append({
            "Panel": "c",
            "Grid_Cost_Multiplier": row["电网成本乘数"],
            "Capture_Rate": row["Capture_Rate"],
            "Charging_Facilities_CNY": row["充电设施_CNY"],
            "Energy_Storage_CNY": row["储能投资_CNY"],
            "Grid_Connection_CNY": row["接网投资_CNY"],
            "Total_CAPEX_CNY": row["总CAPEX_CNY"],
            "Installed_Power_MW": row["装机功率_MW"],
            "Storage_Capacity_MWh": row["储能_MWh"],
            "Source": "infrastructure_sensitivity_focused_summary.csv; infrastructure_sensitivity_results.csv",
        })
    for _, row in data["panel_d"].iterrows():
        for column, metric in [
            ("Relative_Installed_Power", "Installed charging power"),
            ("Relative_Energy_Storage", "Energy storage capacity"),
            ("Relative_Infrastructure_CAPEX", "Infrastructure CAPEX"),
        ]:
            rows.append({
                "Panel": "d",
                "Capture_Rate": row["Capture_Rate"],
                "Metric": metric,
                "Relative_Value": row[column],
                "Installed_Power_MW": row["装机功率_MW"],
                "Storage_Capacity_MWh": row["储能_MWh"],
                "Total_CAPEX_CNY": row["总CAPEX_CNY"],
                "Source": "infrastructure_sensitivity_focused_summary.csv; infrastructure_sensitivity_results.csv",
            })
    result = pd.DataFrame(rows)
    result.to_csv(OUTPUT_DIR / "sensitivity_plot_data.csv", index=False, encoding="utf-8-sig")
    return result


def draw_composite(data):
    fig = plt.figure(figsize=FIGURE_SIZE)
    gs = GridSpec(2, 3, figure=fig, width_ratios=[0.95, 0.95, 1.45], height_ratios=[1, 1], wspace=GRID_WSPACE, hspace=GRID_HSPACE)
    ax_a = fig.add_subplot(gs[0, 0:2])
    ax_c = fig.add_subplot(gs[1, 0])
    ax_d = fig.add_subplot(gs[1, 1])
    ax_b = fig.add_subplot(gs[:, 2])
    panel_a_stats = draw_panel_a(ax_a, data)
    draw_panel_b(ax_b, data)
    draw_panel_c(ax_c, data)
    draw_panel_d(ax_d, data)
    fig.subplots_adjust(left=SUBPLOT_LEFT, right=SUBPLOT_RIGHT, bottom=SUBPLOT_BOTTOM, top=SUBPLOT_TOP, wspace=GRID_WSPACE, hspace=GRID_HSPACE)
    for suffix, kwargs in [("pdf", {}), ("svg", {}), ("png", {"dpi": FIGURE_DPI})]:
        # Keep the exported artwork at the specified 180 mm full-width size.
        fig.savefig(OUTPUT_DIR / f"sensitivity_analysis.{suffix}", **kwargs)
    plt.close(fig)
    return panel_a_stats


def draw_single_panel(name, size, draw_fn, data):
    fig, ax = plt.subplots(figsize=size)
    draw_fn(ax, data)
    if name == "b":
        fig.subplots_adjust(left=0.19, right=0.98, bottom=0.075, top=0.91)
    elif name == "a":
        fig.subplots_adjust(left=0.12, right=0.96, bottom=0.15, top=0.87)
    else:
        fig.subplots_adjust(left=0.16, right=0.97, bottom=0.16, top=0.86)
    fig.savefig(OUTPUT_DIR / f"sensitivity_panel_{name}.pdf", bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)


def write_figure_description(data, plot_stats):
    c = data["panel_c"]
    c_low = c.loc[np.isclose(c["电网成本乘数"], c["电网成本乘数"].min())].iloc[0]
    c_base = c.loc[np.isclose(c["电网成本乘数"], 1.0)].iloc[0]
    c_high = c.loc[np.isclose(c["电网成本乘数"], c["电网成本乘数"].max())].iloc[0]
    d = data["panel_d"]
    d_base = d.loc[np.isclose(d["Capture_Rate"], 0.2)].iloc[0]
    d_high = d.loc[np.isclose(d["Capture_Rate"], d["Capture_Rate"].max())].iloc[0]
    corr = data["corridors"]
    stable_economic = int((corr["经济性鲁棒分类"] == "稳定具备经济性").sum())
    critical = int((corr["经济性鲁棒分类"] == "临界经济性").sum())
    stable_none = int((corr["经济性鲁棒分类"] == "稳定不具备经济性").sum())
    g10 = corr[corr["Corridor_ID"] == "G10"].iloc[0]
    g1 = corr[corr["Corridor_ID"] == "G1"].iloc[0]
    report = f"""# Goal 16 综合敏感性分析图说明

## 数据与绘图边界

综合图按180 mm通栏尺寸制作，标注和刻度字号不低于7 pt。图中数据均由Python直接读取Goal 15及Supplement保存的CSV生成。基准车辆级结果由315行情景CSV和情景汇总交叉核验；逐走廊区间使用Supplement走廊级深度结果，并与315行情景重新汇总校验。六条严格容差复核走廊以严格解更新基准UEC点及其对应固定电池折旧情景。基础设施数据使用Goal 15原始逐走廊敏感性表、汇总表和Supplement指定情景表交叉核验。没有重新运行优化实验，没有修改源数据。

## 子图发现

### (a) 电价与电池寿命

每个单元格以粗体显示经济性走廊数量，下一行显示35条样本走廊平均HBET UEC，单位为CNY/km。基准情景（电价乘数1.0、寿命相对系数1.0）为{plot_stats['baseline_count']}/35；最有利情景（电价乘数{plot_stats['best_tariff']:g}、寿命相对系数{plot_stats['best_lifetime']:g}）为{plot_stats['best_count']}/35。电池寿命采用相对折旧系数，绝对寿命映射尚未确认。

### (b) 走廊经济性鲁棒区间

水平线为九种电价/寿命情景下HBET与柴油UEC差值范围，点为基准情景差值；零线表示成本平价。35条路线按基准UEC差值由低到高排序。图例区分情景依赖型竞争力与所有情景均高于柴油基准的走廊。鲁棒分类计数为：稳定具备经济性{stable_economic}条、临界经济性{critical}条、稳定不具备经济性{stable_none}条。G10的基准差值为{float(g10['基准差值_CNY每km']):+.3f} CNY/km，G1为{float(g1['基准差值_CNY每km']):+.3f} CNY/km。近乎平价点使用Goal 15 Supplement的严格容差复核结果。

### (c) 电网接入成本敏感性

固定Capture_Rate为0.2，堆叠柱显示充电设施、储能与电网接入CAPEX。接网成本乘数0.8、1.0、1.2时，总CAPEX分别为{float(c_low['总CAPEX_CNY'])/1e9:.3f}、{float(c_base['总CAPEX_CNY'])/1e9:.3f}和{float(c_high['总CAPEX_CNY'])/1e9:.3f}十亿元。三者之间的差异来自电网接入投资参数，容量配置保持不变。总额为35条样本走廊设施投资直接汇总，未跨走廊去重可能共用的物理站点。

### (d) 服务规模与基础设施配置

横坐标为10%、20%、40%，以20%作为1.0倍基准。在40%服务流量捕获情景下，装机充电功率相对值为{float(d_high['Relative_Installed_Power']):.2f}，储能容量为{float(d_high['Relative_Energy_Storage']):.2f}，基础设施CAPEX为{float(d_high['Relative_Infrastructure_CAPEX']):.2f}。储能需求增幅大于装机功率和CAPEX增幅。

## 输出说明

- sensitivity_analysis.pdf / .svg：四子图综合图，按180 mm通栏尺寸导出，矢量格式保留可编辑文字。
- sensitivity_analysis.png：600 dpi位图。
- sensitivity_panel_a.pdf至sensitivity_panel_d.pdf：单面板矢量图。
- sensitivity_plot_data.csv：各子图实际绘图数据和来源记录。
- plot_sensitivity_analysis.py：完整可运行绘图脚本，所有常用图形样式参数集中在文件开头。
"""
    (OUTPUT_DIR / "sensitivity_figure_description.md").write_text(report, encoding="utf-8")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    completed = ["Archived the previous script and figure outputs before overwriting", "Inspected original Fig. 2b, Fig. 3a, and Fig. 5 plot styles"]
    pending = ["Build and validate plot data", "Render the 180 mm composite and single-panel vector figures", "Inspect final print-size layout and record validation"]
    update_progress("reading saved Goal 15 CSVs", "in_progress", completed, pending)
    configure_matplotlib()
    paths, tables = read_inputs()
    data = prepare_data(tables)
    data["input_paths"] = paths
    plot_data = build_plot_data(data)
    completed.append("Read and cross-checked all required Goal 15 and Supplement CSVs")
    completed.append(f"Prepared {len(plot_data)} rows of panel-specific plotting data")
    update_progress("plot data prepared; rendering figures", "in_progress", completed, pending, {"plot_data_rows": len(plot_data), "source_row_counts": data["source_row_counts"]})

    panel_stats = draw_composite(data)
    draw_single_panel("a", PANEL_A_SIZE, draw_panel_a, data)
    draw_single_panel("b", PANEL_B_SIZE, draw_panel_b, data)
    draw_single_panel("c", PANEL_C_SIZE, draw_panel_c, data)
    draw_single_panel("d", PANEL_D_SIZE, draw_panel_d, data)
    write_figure_description(data, panel_stats)

    expected_outputs = [
        "sensitivity_analysis.pdf", "sensitivity_analysis.svg", "sensitivity_analysis.png",
        "sensitivity_panel_a.pdf", "sensitivity_panel_b.pdf", "sensitivity_panel_c.pdf", "sensitivity_panel_d.pdf",
        "sensitivity_plot_data.csv", "sensitivity_figure_description.md",
    ]
    output_info = []
    for name in expected_outputs:
        path = OUTPUT_DIR / name
        if not path.exists() or path.stat().st_size == 0:
            raise RuntimeError(f"Expected output was not created: {path}")
        output_info.append({"file": name, "bytes": path.stat().st_size})
    completed.append("Rendered PDF, SVG, 600 dpi PNG, four single-panel PDFs, and figure description")
    update_progress("publication-size figures rendered; visual QA pending", "in_progress", completed, ["Inspect composite and panel exports at final print size", "Record final visual and file validation"], {"outputs": output_info, "panel_a": panel_stats, "matplotlib": matplotlib.__version__, "figure_size_in": list(FIGURE_SIZE), "figure_width_mm": round(FIGURE_SIZE[0] * 25.4, 2), "minimum_target_font_pt": 7})
    print(json.dumps({"output_dir": str(OUTPUT_DIR), "panel_a": panel_stats, "plot_data_rows": len(plot_data), "source_row_counts": data["source_row_counts"], "outputs": output_info}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        update_progress("plot build failed", "failed", [], ["Review the error and resume from the saved Goal 16 progress file"], {"error": repr(exc)})
        raise

