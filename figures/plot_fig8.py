"""Build the validated six-panel delivery-window / charging-cost figure.

All plotted values are read from Goal 21 Supplement CSV results. The script
does not re-run optimization and does not modify any source experiment files.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch


# ------------------------- Configurable paths/style -------------------------
OUT_DIR = Path(__file__).resolve().parent
INPUT_DIR = Path(__file__).resolve().parents[2] / "revision/goal_21/supplement"
PLOT_INPUT = INPUT_DIR / "fig4_final_validated_plot_data.csv"
SOLVER_INPUT = INPUT_DIR / "all_tightened_revalidation_results.csv"
THRESHOLD_INPUT = INPUT_DIR / "final_feasibility_thresholds.csv"
COST_INPUT = INPUT_DIR / "final_cost_advantage_analysis.csv"
GOAL21_VALIDATION_INPUT = INPUT_DIR / "goal_21_supplement_validation.json"

ROUTE_ORDER = ["g36NingLuo", "g12HuiWu", "g10SuiMan", "g20QingYin", "g5JingKun", "g30LianHuo"]
ROUTE_LABELS = {
    "g36NingLuo": "G36 NingLuo",
    "g12HuiWu": "G12 HuiWu",
    "g10SuiMan": "G10 SuiMan",
    "g20QingYin": "G20 QingYin",
    "g5JingKun": "G5 JingKun",
    "g30LianHuo": "G30 LianHuo",
}
GRACE_GRID = np.arange(0, 51, 5, dtype=int)
KEYS = ["corridor_id", "mode", "grace_period_pct"]
MODE_STYLE = {
    "Human Station": {"color": "#1f77b4", "linestyle": "-", "marker": "o", "label": "Human-driven stationary charging"},
    "Human Wireless": {"color": "#1f77b4", "linestyle": "--", "marker": "s", "label": "Human-driven wireless charging"},
    "Autonomous Station": {"color": "#d62728", "linestyle": "-", "marker": "^", "label": "Autonomous stationary charging"},
    "Autonomous Wireless": {"color": "#d62728", "linestyle": "--", "marker": "D", "label": "Autonomous wireless charging"},
}
SHADE_BOTH_INFEASIBLE = "#e7e7e7"
SHADE_AUTONOMOUS_ONLY = "#f6e6e6"
SHADE_HUMAN_ONLY = "#e6eef6"
FIGSIZE_IN = (180 / 25.4, 136 / 25.4)
DPI = 600

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 7.0,
    "axes.titlesize": 8.2,
    "axes.titleweight": "bold",
    "axes.labelsize": 7.4,
    "xtick.labelsize": 6.6,
    "ytick.labelsize": 6.6,
    "legend.fontsize": 6.5,
    "axes.linewidth": 0.72,
    "lines.solid_capstyle": "round",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
    "savefig.transparent": False,
})


def read_csv(path: Path) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def require_columns(df: pd.DataFrame, columns: list[str], label: str) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise KeyError(f"{label} missing columns: {missing}")


def assert_unique(df: pd.DataFrame, keys: list[str], label: str) -> None:
    dup = df.duplicated(keys, keep=False)
    if dup.any():
        raise ValueError(f"{label} has duplicate index keys: {df.loc[dup, keys].head().to_dict('records')}")


def as_bool(series: pd.Series) -> pd.Series:
    if series.dtype == bool:
        return series.fillna(False)
    return series.astype(str).str.strip().str.lower().isin({"true", "1", "yes"})


def fmt(value, digits=3):
    return None if pd.isna(value) else round(float(value), digits)


def load_and_validate() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    plot = read_csv(PLOT_INPUT)
    solver = read_csv(SOLVER_INPUT)
    thresholds = read_csv(THRESHOLD_INPUT)
    costs = read_csv(COST_INPUT)
    goal21_validation = json.loads(GOAL21_VALIDATION_INPUT.read_text(encoding="utf-8"))

    require_columns(plot, KEYS + ["corrected_UEC_CNY_per_km", "termination_condition", "final_optimality_proven", "plot_eligible_as_proven_optimum"], "validated plot data")
    require_columns(solver, KEYS + ["objective_UEC_CNY_per_km", "lower_bound_CNY_per_km", "upper_bound_CNY_per_km", "relative_gap", "termination_condition", "optimality_proven"], "tightened solver results")
    require_columns(thresholds, ["corridor_id", "mode", "first_feasible_tested_grace_pct", "first_feasible_optimality_proven"], "feasibility thresholds")
    require_columns(costs, ["corridor_id", "driving_mode", "grace_period_pct", "station_UEC_or_incumbent_CNY_per_km", "wireless_UEC_or_incumbent_CNY_per_km", "station_status", "wireless_status", "station_and_wireless_optimum_proven", "station_cost_reduction_pct_of_wireless_incumbent"], "cost comparison")

    for name, frame in (("plot", plot), ("solver", solver)):
        assert_unique(frame, KEYS, name)
        frame["corridor_id"] = frame["corridor_id"].astype(str).str.strip()
        frame["mode"] = frame["mode"].astype(str).str.strip()
        frame["grace_period_pct"] = pd.to_numeric(frame["grace_period_pct"], errors="raise").astype(int)

    merged = plot.merge(
        solver[[*KEYS, "objective_UEC_CNY_per_km", "lower_bound_CNY_per_km", "upper_bound_CNY_per_km", "relative_gap", "termination_condition", "optimality_proven", "source"]].rename(
            columns={
                "relative_gap": "solver_relative_gap",
                "termination_condition": "solver_termination_condition",
                "optimality_proven": "solver_optimality_proven",
                "source": "solver_result_source",
            }
        ),
        on=KEYS,
        how="outer",
        validate="one_to_one",
        indicator=True,
    )
    if len(merged) != 264 or not merged["_merge"].eq("both").all():
        raise ValueError(f"Plot/solver crosswalk is incomplete: rows={len(merged)}, merge={merged['_merge'].value_counts().to_dict()}")

    routes = set(merged.corridor_id)
    modes = set(merged["mode"])
    grace = set(merged.grace_period_pct)
    if routes != set(ROUTE_ORDER):
        raise ValueError(f"Unexpected corridor set: {sorted(routes)}")
    if modes != set(MODE_STYLE):
        raise ValueError(f"Unexpected mode set: {sorted(modes)}")
    if grace != set(GRACE_GRID):
        raise ValueError(f"Unexpected grace grid: {sorted(grace)}")
    if merged.groupby("corridor_id").size().ne(44).any():
        raise ValueError("Each corridor must contain 4 modes x 11 grace levels")

    merged["plot_UEC_CNY_per_km"] = pd.to_numeric(merged["objective_UEC_CNY_per_km"], errors="coerce")
    merged["plot_UEC_CNY_per_km_plotfile"] = pd.to_numeric(merged["corrected_UEC_CNY_per_km"], errors="coerce")
    merged["relative_gap"] = pd.to_numeric(merged["solver_relative_gap"], errors="coerce")
    merged["lower_bound_CNY_per_km"] = pd.to_numeric(merged["lower_bound_CNY_per_km"], errors="coerce")
    merged["upper_bound_CNY_per_km"] = pd.to_numeric(merged["upper_bound_CNY_per_km"], errors="coerce")
    merged["optimality_proven"] = as_bool(merged["solver_optimality_proven"])
    merged["plot_eligible_as_proven_optimum"] = as_bool(merged["plot_eligible_as_proven_optimum"])
    merged["final_optimality_proven"] = as_bool(merged["final_optimality_proven"])
    merged["is_feasible_incumbent"] = merged["plot_UEC_CNY_per_km"].notna() & merged["solver_termination_condition"].ne("infeasible")
    merged["is_proven_optimum"] = merged["optimality_proven"] & merged["solver_termination_condition"].eq("optimal") & merged["plot_eligible_as_proven_optimum"]
    merged["is_time_limited_incumbent"] = merged["is_feasible_incumbent"] & ~merged["is_proven_optimum"]

    if (merged["termination_condition"] != merged["solver_termination_condition"]).any():
        raise ValueError("Plot data and full solver result termination statuses disagree")
    opt_rows = merged[merged.plot_UEC_CNY_per_km.notna() & merged.plot_UEC_CNY_per_km_plotfile.notna()]
    uec_delta = (opt_rows.plot_UEC_CNY_per_km - opt_rows.plot_UEC_CNY_per_km_plotfile).abs()
    if len(opt_rows) != 213 or (len(uec_delta) and float(uec_delta.max()) > 1e-7):
        raise ValueError(f"Plot UEC does not match solver UEC: finite={len(opt_rows)}, max delta={uec_delta.max() if len(uec_delta) else None}")
    if merged.loc[merged.solver_termination_condition.eq("infeasible"), "plot_UEC_CNY_per_km"].notna().any():
        raise ValueError("Infeasible cases must not have plotted UEC values")
    if merged.is_proven_optimum.sum() != 203 or merged.is_time_limited_incumbent.sum() != 10:
        raise ValueError("Expected 203 proven optima and 10 feasible unproven incumbents")
    if (merged.is_proven_optimum != merged["final_optimality_proven"]).any():
        raise ValueError("Final optimality flags are inconsistent across sources")

    # Validate each stationary/wireless UEC and status against Goal 21's paired comparison table.
    assert_unique(costs, ["corridor_id", "driving_mode", "grace_period_pct"], "paired cost comparison")
    c_map = costs.set_index(["corridor_id", "driving_mode", "grace_period_pct"])
    cost_mismatches = []
    for row in merged.itertuples(index=False):
        drive = row.mode.split()[0]
        charge = row.mode.split()[1]
        pair = c_map.loc[(row.corridor_id, drive, row.grace_period_pct)]
        cost_col = "station_UEC_or_incumbent_CNY_per_km" if charge == "Station" else "wireless_UEC_or_incumbent_CNY_per_km"
        status_col = "station_status" if charge == "Station" else "wireless_status"
        expected = pd.to_numeric(pd.Series([pair[cost_col]]), errors="coerce").iloc[0]
        actual = row.plot_UEC_CNY_per_km
        if pair[status_col] != row.solver_termination_condition:
            cost_mismatches.append((row.corridor_id, row.mode, row.grace_period_pct, "status"))
        if pd.notna(expected) != pd.notna(actual) or (pd.notna(expected) and abs(float(expected) - float(actual)) > 1e-7):
            cost_mismatches.append((row.corridor_id, row.mode, row.grace_period_pct, "UEC"))
    if cost_mismatches:
        raise ValueError(f"Paired cost comparison mismatch: {cost_mismatches[:5]}")

    # Compute first feasible station/wireless grace points from the actual solver rows.
    computed_thresholds = []
    for rid in ROUTE_ORDER:
        route = merged[merged.corridor_id.eq(rid)]
        row_out = {"corridor_id": rid, "route_label": ROUTE_LABELS[rid]}
        for mode in MODE_STYLE:
            series = route[route["mode"].eq(mode)].sort_values("grace_period_pct")
            feasible = series[series.is_feasible_incumbent]
            first = int(feasible.iloc[0].grace_period_pct) if not feasible.empty else None
            row_out[f"{mode.replace(' ', '_')}_first_feasible_pct"] = first
            ref = thresholds[(thresholds.corridor_id.eq(rid)) & thresholds["mode"].eq(mode)]
            if len(ref) != 1 or first != int(ref.iloc[0].first_feasible_tested_grace_pct):
                raise ValueError(f"Computed threshold mismatch for {rid} {mode}: {first}")
            if not as_bool(ref["first_feasible_optimality_proven"]).iloc[0] or first is None:
                raise ValueError(f"Threshold is not a proven feasible tested point for {rid} {mode}")

        human_first = row_out["Human_Station_first_feasible_pct"]
        auto_first = row_out["Autonomous_Station_first_feasible_pct"]
        row_out["autonomous_station_feasibility_gain_percentage_points"] = human_first - auto_first
        human_wireless = row_out["Human_Wireless_first_feasible_pct"]
        auto_wireless = row_out["Autonomous_Wireless_first_feasible_pct"]
        row_out["human_and_autonomous_wireless_first_feasible_pct"] = min(human_wireless, auto_wireless)

        for grace in GRACE_GRID:
            h = route[(route["mode"].eq("Human Station")) & route.grace_period_pct.eq(grace)].iloc[0]
            a = route[(route["mode"].eq("Autonomous Station")) & route.grace_period_pct.eq(grace)].iloc[0]
            hf, af = bool(h.is_feasible_incumbent), bool(a.is_feasible_incumbent)
            if hf and af:
                state = "both_station_modes_feasible"
            elif af:
                state = "autonomous_station_only_feasible"
            elif hf:
                state = "human_station_only_feasible"
            else:
                state = "both_station_modes_infeasible"
            computed_thresholds.append({
                "corridor_id": rid,
                "route_label": ROUTE_LABELS[rid],
                "grace_period_pct": int(grace),
                "human_station_status": h.solver_termination_condition,
                "autonomous_station_status": a.solver_termination_condition,
                "human_station_feasible": hf,
                "autonomous_station_feasible": af,
                "station_feasibility_region": state,
                **row_out,
            })

    if goal21_validation.get("full_equivalent_tight_M_revalidation_complete") is not True or goal21_validation.get("full_equivalent_tight_M_case_rows") != 264:
        raise ValueError("Goal 21 validation JSON does not certify complete 264-case revalidation")
    actual_status = merged.solver_termination_condition.value_counts().to_dict()
    expected_status = goal21_validation.get("full_tightened_termination_counts", {})
    if actual_status != expected_status:
        raise ValueError(f"Solver status counts disagree with validation JSON: {actual_status} != {expected_status}")

    # Add plot-ready status/series fields while preserving actual outputs and bounds.
    merged["route_label"] = merged.corridor_id.map(ROUTE_LABELS)
    merged["panel_order"] = merged.corridor_id.map({r: i + 1 for i, r in enumerate(ROUTE_ORDER)})
    merged["driving_mode"] = merged["mode"].str.split().str[0]
    merged["charging_mode"] = merged["mode"].str.split().str[1]
    merged["series_label"] = merged["mode"].map({k: v["label"] for k, v in MODE_STYLE.items()})
    merged["marker_fill"] = np.where(merged.is_proven_optimum, "filled", np.where(merged.is_time_limited_incumbent, "open", "not_plotted"))
    merged["point_type"] = np.where(merged.is_proven_optimum, "proven_optimum", np.where(merged.is_time_limited_incumbent, "feasible_incumbent_unproven", "infeasible"))
    merged = merged.merge(pd.DataFrame(computed_thresholds).drop_duplicates("corridor_id")[[
        "corridor_id", "Human_Station_first_feasible_pct", "Autonomous_Station_first_feasible_pct",
        "Human_Wireless_first_feasible_pct", "Autonomous_Wireless_first_feasible_pct",
        "autonomous_station_feasibility_gain_percentage_points",
    ]], on="corridor_id", how="left", validate="many_to_one")
    merged = merged.sort_values(["panel_order", "mode", "grace_period_pct"]).reset_index(drop=True)

    summary = pd.DataFrame(computed_thresholds)
    first_summary = summary.drop_duplicates("corridor_id")
    # Key numeric checks requested for the figure/results description.
    exact_pairs = costs[costs.station_and_wireless_optimum_proven.astype(bool)]
    delta = pd.to_numeric(exact_pairs["wireless_minus_station_incumbent_CNY_per_km"], errors="coerce").dropna()
    if len(exact_pairs) != 77 or len(delta) != 77 or (delta <= 0).any():
        raise ValueError("Expected 77 proven station/wireless comparisons, all favoring station charging")

    wireless_change_rows = []
    for rid in ROUTE_ORDER:
        for drive in ("Human", "Autonomous"):
            g = merged[(merged.corridor_id.eq(rid)) & (merged["mode"].eq(f"{drive} Wireless"))]
            a, b = g[g.grace_period_pct.eq(0)].iloc[0], g[g.grace_period_pct.eq(50)].iloc[0]
            if a.is_proven_optimum and b.is_proven_optimum:
                reduction = (a.plot_UEC_CNY_per_km - b.plot_UEC_CNY_per_km) / a.plot_UEC_CNY_per_km * 100
                wireless_change_rows.append({"corridor_id": rid, "driving_mode": drive, "reduction_pct": float(reduction)})
    wireless_changes = pd.DataFrame(wireless_change_rows)

    auto_vs_human_at_endpoints = {}
    for grace in (0, 50):
        diffs = []
        for rid in ROUTE_ORDER:
            h = merged[(merged.corridor_id.eq(rid)) & merged["mode"].eq("Human Wireless") & merged.grace_period_pct.eq(grace)].iloc[0]
            a = merged[(merged.corridor_id.eq(rid)) & merged["mode"].eq("Autonomous Wireless") & merged.grace_period_pct.eq(grace)].iloc[0]
            if h.is_proven_optimum and a.is_proven_optimum:
                diffs.append((h.plot_UEC_CNY_per_km - a.plot_UEC_CNY_per_km) / h.plot_UEC_CNY_per_km * 100)
        auto_vs_human_at_endpoints[str(grace)] = {"n": len(diffs), "reduction_min_pct": float(min(diffs)), "reduction_max_pct": float(max(diffs)), "mean_reduction_pct": float(np.mean(diffs))} if diffs else {"n": 0}

    cost_margin = delta.to_numpy()
    g10 = costs[(costs.corridor_id.eq("g10SuiMan")) & costs.station_and_wireless_optimum_proven.astype(bool)]
    g30a = costs[(costs.corridor_id.eq("g30LianHuo")) & costs.driving_mode.eq("Autonomous") & costs.station_and_wireless_optimum_proven.astype(bool) & costs.grace_period_pct.between(25, 50)]

    metrics = {
        "scenario_count": int(len(merged)),
        "unique_index_count": int(merged[KEYS].drop_duplicates().shape[0]),
        "status_counts": {str(k): int(v) for k, v in actual_status.items()},
        "proven_optimal_points": int(merged.is_proven_optimum.sum()),
        "time_limited_feasible_incumbents": int(merged.is_time_limited_incumbent.sum()),
        "infeasible_points_not_plotted": int(merged.solver_termination_condition.eq("infeasible").sum()),
        "first_station_feasibility_grid_pct_by_corridor": first_summary[["corridor_id", "Human_Station_first_feasible_pct", "Autonomous_Station_first_feasible_pct", "autonomous_station_feasibility_gain_percentage_points"]].to_dict("records"),
        "wireless_first_feasible_pct_all_routes_both_driving_modes": bool((first_summary["Human_Wireless_first_feasible_pct"].eq(0) & first_summary["Autonomous_Wireless_first_feasible_pct"].eq(0)).all()),
        "station_lower_than_wireless_in_proven_matched_cases": {"count": int(len(delta)), "difference_min_CNY_per_km": float(delta.min()), "difference_max_CNY_per_km": float(delta.max())},
        "G10_station_saving_percent_range": [float(g10.station_cost_reduction_pct_of_wireless_incumbent.min()), float(g10.station_cost_reduction_pct_of_wireless_incumbent.max())],
        "G30_autonomous_station_saving_percent_range_25_to_50": [float(g30a.station_cost_reduction_pct_of_wireless_incumbent.min()), float(g30a.station_cost_reduction_pct_of_wireless_incumbent.max())],
        "wireless_UEC_reduction_0_to_50_percent_by_route_and_driving_mode": wireless_changes.to_dict("records"),
        "autonomous_wireless_vs_human_wireless_at_grace_endpoints": auto_vs_human_at_endpoints,
        "plot_UEC_uses": "objective_UEC_CNY_per_km from all_tightened_revalidation_results.csv; matches corrected_UEC_CNY_per_km from fig4_final_validated_plot_data.csv within 1e-7",
        "limit_points_are_hollow_incumbent_markers": True,
        "infeasible_values_are_not_plotted": True,
        "line_segments_bridge_only_adjacent_proven_optimal_grid_points": True,
        "no_interpolation_smoothing_or_cumulative_minimum": True,
    }
    return merged, summary, {"metrics": metrics, "costs": costs, "goal21_validation": goal21_validation}


def feasibility_regions(route: pd.DataFrame) -> dict[int, str]:
    states = {}
    for grace in GRACE_GRID:
        h = route[(route["mode"] == "Human Station") & (route.grace_period_pct == grace)].iloc[0]
        a = route[(route["mode"] == "Autonomous Station") & (route.grace_period_pct == grace)].iloc[0]
        hf, af = bool(h.is_feasible_incumbent), bool(a.is_feasible_incumbent)
        if hf and af:
            state = "both_station_modes_feasible"
        elif af:
            state = "autonomous_station_only_feasible"
        elif hf:
            state = "human_station_only_feasible"
        else:
            state = "both_station_modes_infeasible"
        states[int(grace)] = state
    return states


def add_feasibility_shading(ax, states: dict[int, str]) -> None:
    colors = {
        "both_station_modes_infeasible": SHADE_BOTH_INFEASIBLE,
        "autonomous_station_only_feasible": SHADE_AUTONOMOUS_ONLY,
        "human_station_only_feasible": SHADE_HUMAN_ONLY,
    }
    for grace, state in states.items():
        color = colors.get(state)
        if color is None:
            continue
        left, right = max(0, grace - 2.5), min(50, grace + 2.5)
        ax.axvspan(left, right, facecolor=color, edgecolor="none", alpha=0.72, zorder=0)


def draw_proven_segments(ax, sub: pd.DataFrame, style: dict) -> None:
    proven = sub[sub.is_proven_optimum & sub.plot_UEC_CNY_per_km.notna()].sort_values("grace_period_pct")
    if proven.empty:
        return
    rows = list(proven.itertuples(index=False))
    runs: list[list] = []
    current = [rows[0]]
    for row in rows[1:]:
        if int(row.grace_period_pct) - int(current[-1].grace_period_pct) == 5:
            current.append(row)
        else:
            runs.append(current)
            current = [row]
    runs.append(current)
    for run in runs:
        xs = [r.grace_period_pct for r in run]
        ys = [r.plot_UEC_CNY_per_km for r in run]
        ax.plot(
            xs, ys,
            color=style["color"],
            linestyle=style["linestyle"] if len(run) > 1 else "None",
            marker=style["marker"],
            lw=1.15,
            ms=2.9,
            markerfacecolor=style["color"],
            markeredgecolor=style["color"],
            markeredgewidth=0.45,
            zorder=4,
        )


def draw_panel(ax, route_id: str, df: pd.DataFrame, feasibility_summary: pd.DataFrame, panel_index: int) -> None:
    route = df[df.corridor_id.eq(route_id)].copy()
    states = feasibility_regions(route)
    add_feasibility_shading(ax, states)

    thresholds = feasibility_summary[feasibility_summary.corridor_id.eq(route_id)].iloc[0]
    station_thresholds = {
        "Human Station": int(thresholds.Human_Station_first_feasible_pct),
        "Autonomous Station": int(thresholds.Autonomous_Station_first_feasible_pct),
    }

    for mode, style in MODE_STYLE.items():
        sub = route[route["mode"].eq(mode)].sort_values("grace_period_pct")
        draw_proven_segments(ax, sub, style)
        uncertain = sub[sub.is_time_limited_incumbent & sub.plot_UEC_CNY_per_km.notna()]
        if not uncertain.empty:
            ax.plot(
                uncertain.grace_period_pct,
                uncertain.plot_UEC_CNY_per_km,
                linestyle="None",
                marker=style["marker"],
                ms=3.8,
                markerfacecolor="white",
                markeredgecolor=style["color"],
                markeredgewidth=0.9,
                zorder=6,
            )

    # Dotted top ticks and enlarged data markers identify tested first-feasible points.
    for mode, grace in station_thresholds.items():
        style = MODE_STYLE[mode]
        point = route[(route["mode"].eq(mode)) & route.grace_period_pct.eq(grace)].iloc[0]
        ax.axvline(grace, ymin=0.935, ymax=0.985, color=style["color"], linestyle=":", lw=0.9, alpha=0.95, zorder=2)
        ax.scatter([grace], [point.plot_UEC_CNY_per_km], s=24, facecolor=style["color"], edgecolor="black", linewidth=0.45, zorder=7)

    y = route.loc[route.plot_UEC_CNY_per_km.notna(), "plot_UEC_CNY_per_km"].astype(float)
    span = float(y.max() - y.min())
    pad = max(0.07, span * 0.07)
    ax.set_ylim(float(y.min() - pad), float(y.max() + pad))
    ax.set_xlim(0, 50)
    ax.set_xticks(np.arange(0, 51, 10))
    ax.set_title(ROUTE_LABELS[route_id], pad=3)
    ax.text(-0.105, 1.045, chr(ord("a") + panel_index), transform=ax.transAxes, fontsize=9.0, fontweight="bold", ha="left", va="bottom")
    ax.grid(True, color="#bfc4c8", linewidth=0.46, alpha=0.68)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#62676b")
    ax.tick_params(axis="both", which="major", width=0.65, length=2.2, pad=1.7, color="#62676b")


def make_figure(df: pd.DataFrame, feasibility_summary: pd.DataFrame) -> plt.Figure:
    fig, axes = plt.subplots(2, 3, figsize=FIGSIZE_IN, squeeze=False)
    for i, route in enumerate(ROUTE_ORDER):
        ax = axes.flat[i]
        draw_panel(ax, route, df, feasibility_summary, i)
        row, col = divmod(i, 3)
        if col == 0:
            ax.set_ylabel("UEC (CNY/km)")
        else:
            ax.set_ylabel("")
        if row == 1:
            ax.set_xlabel("Grace period (%)")
        else:
            ax.set_xlabel("")

    mode_handles = [
        Line2D([0], [0], color=s["color"], linestyle=s["linestyle"], marker=s["marker"], lw=1.15, ms=3.1, label=s["label"])
        for s in MODE_STYLE.values()
    ]
    fig.legend(handles=mode_handles, loc="upper center", bbox_to_anchor=(0.5, 0.987), ncol=2, frameon=False,
               handlelength=2.1, columnspacing=1.3, handletextpad=0.48, labelspacing=0.25, fontsize=6.5)

    key_handles = [
        Patch(facecolor=SHADE_BOTH_INFEASIBLE, edgecolor="none", label="Both station modes infeasible"),
        Patch(facecolor=SHADE_AUTONOMOUS_ONLY, edgecolor="none", label="Autonomous station only feasible"),
        Line2D([0], [0], color=MODE_STYLE["Human Station"]["color"], linestyle=":", lw=1.0, label="Human station first feasible"),
        Line2D([0], [0], color=MODE_STYLE["Autonomous Station"]["color"], linestyle=":", lw=1.0, label="Autonomous station first feasible"),
        Line2D([0], [0], color="#555555", marker="o", linestyle="None", markerfacecolor="#555555", ms=3.0, label="Filled: proven optimum"),
        Line2D([0], [0], color="#555555", marker="o", linestyle="None", markerfacecolor="white", markeredgewidth=0.8, ms=3.0, label="Open: time-limited feasible incumbent"),
    ]
    fig.legend(handles=key_handles, loc="lower center", bbox_to_anchor=(0.5, 0.055), ncol=3, frameon=False,
               handlelength=1.5, columnspacing=1.0, handletextpad=0.45, labelspacing=0.42, fontsize=6.25)

    fig.subplots_adjust(left=0.088, right=0.992, top=0.89, bottom=0.20, wspace=0.34, hspace=0.54)
    return fig


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    plot_data, feasibility_detail, validation_bundle = load_and_validate()
    metrics = validation_bundle["metrics"]
    costs = validation_bundle["costs"]

    # Add cell-state and first-feasible information to every plot-ready row.
    region_lookup = feasibility_detail.set_index(["corridor_id", "grace_period_pct"])["station_feasibility_region"].to_dict()
    plot_data["station_feasibility_region"] = [region_lookup[(r.corridor_id, int(r.grace_period_pct))] for r in plot_data.itertuples()]
    plot_data["UEC_unit"] = "CNY/km"
    plot_data["grace_unit"] = "%"
    plot_data["data_source"] = "all_tightened_revalidation_results.csv objective_UEC_CNY_per_km"
    keep = [
        "corridor_id", "route_label", "panel_order", "mode", "driving_mode", "charging_mode", "series_label",
        "grace_period_pct", "grace_unit", "plot_UEC_CNY_per_km", "UEC_unit", "plot_UEC_CNY_per_km_plotfile",
        "solver_termination_condition", "optimality_proven", "plot_eligible_as_proven_optimum", "is_feasible_incumbent",
        "is_proven_optimum", "is_time_limited_incumbent", "point_type", "marker_fill", "lower_bound_CNY_per_km",
        "upper_bound_CNY_per_km", "relative_gap", "actual_transport_time_h", "deadline_duration_h", "station_feasibility_region",
        "Human_Station_first_feasible_pct", "Autonomous_Station_first_feasible_pct", "Human_Wireless_first_feasible_pct",
        "Autonomous_Wireless_first_feasible_pct", "autonomous_station_feasibility_gain_percentage_points", "solver_result_source",
    ]
    plot_data[keep].to_csv(OUT_DIR / "delivery_window_plot_data.csv", index=False, encoding="utf-8-sig", float_format="%.12g")
    feasibility_detail.to_csv(OUT_DIR / "delivery_window_feasibility_summary.csv", index=False, encoding="utf-8-sig", float_format="%.12g")

    fig = make_figure(plot_data, feasibility_detail)
    fig.savefig(OUT_DIR / "p4.pdf", bbox_inches="tight", metadata={"Title": "Delivery-window and charging-cost comparison", "Subject": "Validated Goal 21 Supplement results"})
    fig.savefig(OUT_DIR / "p4.svg", bbox_inches="tight")
    fig.savefig(OUT_DIR / "p4.png", dpi=DPI, bbox_inches="tight")
    plt.close(fig)

    # Report metrics directly from the same validated data frame used by the figure.
    wireless = metrics["wireless_UEC_reduction_0_to_50_percent_by_route_and_driving_mode"]
    human_drops = [r["reduction_pct"] for r in wireless if r["driving_mode"] == "Human"]
    auto_drops = [r["reduction_pct"] for r in wireless if r["driving_mode"] == "Autonomous"]
    threshold_table = pd.DataFrame(metrics["first_station_feasibility_grid_pct_by_corridor"])
    threshold_rows = []
    for row in threshold_table.itertuples(index=False):
        threshold_rows.append(f"| {row.corridor_id} | {row.Human_Station_first_feasible_pct}% | {row.Autonomous_Station_first_feasible_pct}% | {row.autonomous_station_feasibility_gain_percentage_points}个百分点 |")
    endpoint = metrics["autonomous_wireless_vs_human_wireless_at_grace_endpoints"]
    g10_pct = costs[(costs.corridor_id.eq("g10SuiMan")) & costs.station_and_wireless_optimum_proven.astype(bool)]["station_cost_reduction_pct_of_wireless_incumbent"]
    g30_pct = costs[(costs.corridor_id.eq("g30LianHuo")) & costs.driving_mode.eq("Autonomous") & costs.station_and_wireless_optimum_proven.astype(bool) & costs.grace_period_pct.between(25, 50)]["station_cost_reduction_pct_of_wireless_incumbent"]
    summary = metrics["station_lower_than_wireless_in_proven_matched_cases"]

    report = f'''# Goal 22：运输交付宽限时间与充电经济性比较图核查报告

## 数据与图件

绘图程序读取Goal 21 Supplement的最终核验情景、求解状态、首次可行宽限和站充/无线比较数据。通过`corridor_id + mode + grace_period_pct`建立唯一索引，并将264个模型结果与Plot CSV逐项匹配；与成本比较表的132组站充/无线数据及24条阈值记录交叉核对。绘图UEC取实际优化目标`objective_UEC_CNY_per_km`，与`corrected_UEC_CNY_per_km`在213个可行情景中的差值不超过1e-7 CNY/km。历史`adjusted_UEC`未用于绘图。

核验结果：6条走廊×4种运行模式×11档宽限共264个唯一情景；最优203、不可行51、限时可行但未证最优10。不可行情景不绘制UEC；203个最优点采用实心标记；10个限时可行解保留其实际incumbent并用空心标记，且不与最优曲线连接。图中阴影只表示5个百分点离散测试格点上的固定站可行状态。

六面板顺序和配色沿用原`p4_1.py`：G36 NingLuo、G12 HuiWu、G10 SuiMan、G20 QingYin、G5 JingKun、G30 LianHuo；人工驾驶为蓝色，自动驾驶为红色，固定站为实线，无线为虚线。PDF/SVG保留矢量曲线和文字。

## 固定站可行性与自动驾驶影响

六条走廊的人工驾驶固定站首次可行宽限为20%–35%，自动驾驶为10%–25%。自动驾驶使离散测试网格上的首次可行点提前5–10个百分点（平均{threshold_table.autonomous_station_feasibility_gain_percentage_points.mean():.1f}个百分点）：

| 走廊 | 人工驾驶固定站首次可行 | 自动驾驶固定站首次可行 | 提前幅度 |
|---|---:|---:|---:|
{chr(10).join(threshold_rows)}

人工和自动驾驶无线充电在六条走廊的0%宽限点均可行。以上是5%步长网格中首次可行的测试点，不是连续时间意义上的精确阈值。

## 成本优势与宽限时间响应

在{summary['count']}个双方均可行且已证明最优的同走廊、同驾驶类别、同宽限点匹配中，固定站UEC全部低于无线充电，成本差（无线减固定站）为{summary['difference_min_CNY_per_km']:.3f}–{summary['difference_max_CNY_per_km']:.3f} CNY/km。G10的固定站相对无线成本优势为{g10_pct.min():.1f}%–{g10_pct.max():.1f}%；G30自动驾驶固定站在25%–50%已证最优的宽限点上约低{g30_pct.mean():.1f}%。

对0%和50%两端均已证最优的走廊，人工驾驶无线UEC下降{min(human_drops):.2f}%–{max(human_drops):.2f}%（n={len(human_drops)}，G30人工驾驶50%点未证最优，故未纳入）；自动驾驶无线下降{min(auto_drops):.2f}%–{max(auto_drops):.2f}%（n={len(auto_drops)}）。G10人工驾驶无线实际下降{next(r['reduction_pct'] for r in wireless if r['corridor_id']=='g10SuiMan' and r['driving_mode']=='Human'):.2f}%。

自动驾驶无线相较人工驾驶无线的差异随宽限而变：0%宽限下，在六条两种模式均已证最优的走廊中，UEC低{endpoint['0']['reduction_min_pct']:.2f}%–{endpoint['0']['reduction_max_pct']:.2f}%；50%宽限下，在五条两种模式均已证最优的走廊中，自动驾驶无线UEC反而高{abs(endpoint['50']['reduction_max_pct']):.2f}%–{abs(endpoint['50']['reduction_min_pct']):.2f}%。

Goal 21已核验的三个平坦最优区间在新图中保持真实值：G36自动驾驶固定站10%–50%为1.822775；G30自动驾驶固定站25%–50%为3.013948；G30自动驾驶无线20%–50%为3.924816 CNY/km。未使用平滑、累计最小值、插值或人为替换实验数据。

## 文件

- 绘图脚本：`{OUT_DIR / 'plot_delivery_window_analysis.py'}`
- 图件：`p4.pdf`、`p4.svg`、`p4.png`（600 dpi）
- 绘图数据：`delivery_window_plot_data.csv`
- 固定站可行性摘要：`delivery_window_feasibility_summary.csv`
- 机器可读核验：`goal_22_validation.json`

原论文p4图、实验源文件和Goal 21 Supplement数据均未覆盖；没有重新运行优化。
'''
    (OUT_DIR / "goal_22_report_中文.md").write_text(report, encoding="utf-8")

    validation = {
        **metrics,
        "plot_data_rows": int(len(plot_data)),
        "feasibility_summary_rows": int(len(feasibility_detail)),
        "plot_data_unique_keys": int(plot_data[KEYS].drop_duplicates().shape[0]),
        "paired_cost_comparison_rows": int(len(costs)),
        "plot_vs_solver_UEC_max_abs_delta_CNY_per_km": float((plot_data.plot_UEC_CNY_per_km - plot_data.plot_UEC_CNY_per_km_plotfile).abs().max()),
        "figure_size_mm": [180, 136],
        "png_dpi": DPI,
        "files": {},
    }
    for filename in ["p4.pdf", "p4.svg", "p4.png", "delivery_window_plot_data.csv", "delivery_window_feasibility_summary.csv", "goal_22_report_中文.md"]:
        path = OUT_DIR / filename
        validation["files"][filename] = {"exists": path.is_file(), "size_bytes": path.stat().st_size if path.is_file() else None}
    (OUT_DIR / "goal_22_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(validation, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
