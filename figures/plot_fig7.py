# -*- coding: utf-8 -*-
"""Goal 28: publication-ready future grid decarbonization figures.

All plotted emission values are read from the saved Goal 27/Goal 27 Supplement
CSV outputs. This script performs no optimization or scenario recalculation.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Patch, Wedge


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
G27 = ROOT / "revision" / "goal_27"
G27_SUPP = G27 / "supplement"
GOAL23_TKM = ROOT / "revision" / "goal_23" / "supplement" / "harmonized_tonne_km_emissions.csv"
ORIGINAL_P3C_ROUTES = ROOT / "py" / "UECstation" / "p3b" / "p3c.csv"

JIA_CORRIDOR = G27_SUPP / "jia_pathway_corridor_emissions.csv"
JIA_SUMMARY = G27_SUPP / "jia_pathway_summary.csv"
LI_CORRIDOR = G27 / "corridor_future_emissions.csv"
LI_SUPPLEMENT_SUMMARY = G27_SUPP / "jia_li_combined_scenario_summary.csv"

JIA_YEARS = [2023, 2030, 2040, 2050, 2060]
LI_YEARS = [2023, 2025, 2030, 2035, 2040, 2045, 2050, 2055, 2060]
OPS = ["Without OCP", "With OCP"]
OP_COLORS = {"Without OCP": "#1F4E79", "With OCP": "#2E7D5B"}
BENCHMARK_COLOR = "#8A8F91"
TOL = 1e-10

P3B_ROUTES = [
    ("G1", "JingHa"), ("G2", "JingHu"), ("G4", "JingGangAo"),
    ("G15", "ShenHai"), ("G55", "ErGuang"), ("G65", "BaoMao"),
    ("G20", "QingYin"), ("G30", "LianHuo"), ("G42", "HuRong"),
]

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
    "font.size": 8.0,
    "axes.titlesize": 9.5,
    "axes.titleweight": "bold",
    "axes.labelsize": 8.5,
    "xtick.labelsize": 7.2,
    "ytick.labelsize": 7.2,
    "legend.fontsize": 7.6,
    "axes.linewidth": 0.75,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
    "savefig.transparent": False,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
})


def read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def write_csv(frame: pd.DataFrame, name: str) -> None:
    frame.to_csv(HERE / name, index=False, encoding="utf-8-sig")


def md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def route_code(value: object) -> str:
    match = re.match(r"^\s*([gG]\d+)", str(value))
    if not match:
        raise ValueError(f"Cannot extract corridor code from {value!r}")
    return match.group(1).upper()


def normalize_operation(value: object) -> str:
    text = str(value).strip().lower()
    if "without ocp" in text or "threshold baseline" in text or "基线" in text:
        return "Without OCP"
    if "with ocp" in text or "capacity-corrected ocp" in text or "优化" in text:
        return "With OCP"
    raise ValueError(f"Unknown operation label: {value!r}")


def normalize_scenario(value: object) -> str:
    match = re.match(r"\s*(S[1-5])", str(value))
    if not match:
        raise ValueError(f"Cannot identify Li scenario from {value!r}")
    return match.group(1)


def style_axis(ax, grid_axis: str = "y") -> None:
    ax.grid(axis=grid_axis, color="#DDE2E2", linewidth=0.55, alpha=0.9, zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#626B6E")
        ax.spines[side].set_linewidth(0.75)
    ax.tick_params(axis="both", width=0.7, length=3, color="#626B6E", pad=2.5)


def build_inputs() -> tuple[pd.DataFrame, pd.DataFrame, list[str], float, dict[str, float], dict]:
    jia_raw = read_csv(JIA_CORRIDOR)
    jia_summary = read_csv(JIA_SUMMARY)
    li_raw = read_csv(LI_CORRIDOR)
    diesel_cargo = read_csv(GOAL23_TKM)
    original_routes = read_csv(ORIGINAL_P3C_ROUTES)

    jia_raw["走廊编号"] = jia_raw["走廊编号"].map(route_code)
    jia_raw["运行方案图例"] = jia_raw["运行方案"].map(normalize_operation)
    jia = jia_raw[jia_raw["年份"].isin(JIA_YEARS)].copy()
    if jia.duplicated(["走廊编号", "年份", "运行方案图例"]).any():
        raise ValueError("Duplicate Jia route/year/operation records")
    if len(jia) != 35 * len(JIA_YEARS) * 2:
        raise ValueError(f"Expected 350 Jia route records, found {len(jia)}")

    li_raw["走廊编号"] = li_raw["走廊编号"].map(route_code)
    li_raw["运行方案图例"] = li_raw["运行方案"].map(normalize_operation)
    li_2023 = li_raw[li_raw["年份"].eq(2023)].copy()
    li_future = li_raw[li_raw["年份"].isin(LI_YEARS[1:])].copy()
    li_future["情景"] = li_future["路径情景"].map(normalize_scenario)
    if len(li_2023) != 35 * 2:
        raise ValueError(f"Expected 70 common 2023 records for Li paths, found {len(li_2023)}")
    if len(li_future) != 35 * len(LI_YEARS[1:]) * 2 * 5:
        raise ValueError(f"Unexpected Li future row count: {len(li_future)}")
    if li_future.duplicated(["走廊编号", "年份", "运行方案图例", "情景"]).any():
        raise ValueError("Duplicate Li route/year/operation/scenario records")

    # The Goal 27 file has one observed 2023 baseline shared by all pathways.
    # Replicate that saved baseline as a common anchor for each Li trajectory.
    shared_2023 = []
    for scenario in [f"S{i}" for i in range(1, 6)]:
        part = li_2023.copy()
        part["情景"] = scenario
        shared_2023.append(part)
    li = pd.concat([pd.concat(shared_2023, ignore_index=True), li_future], ignore_index=True)
    if li.duplicated(["走廊编号", "年份", "运行方案图例", "情景"]).any():
        raise ValueError("Duplicate expanded Li route keys")

    # The 2023 official Scope B route values are shared across Jia and Li.
    j23 = jia[jia["年份"].eq(2023)].set_index(["走廊编号", "运行方案图例"])
    l23 = li[li["年份"].eq(2023)].set_index(["走廊编号", "运行方案图例"]).sort_index()
    shared_diffs = []
    for key, row in j23.iterrows():
        for col in ["车辆公里排放_kgCO2_per_km", "吨公里排放_kgCO2_per_tkm"]:
            candidate = l23.loc[key, col]
            if not isinstance(candidate, pd.Series):
                candidate = pd.Series([candidate])
            shared_diffs.extend(abs(float(row[col]) - candidate.astype(float)).tolist())
    shared_2023_max_abs = max(shared_diffs)
    if shared_2023_max_abs > 1e-8:
        raise ValueError(f"2023 Jia and Li common baselines differ by {shared_2023_max_abs}")

    diesel_values = jia["柴油基准_kgCO2_per_km"].astype(float).dropna().unique()
    if len(diesel_values) != 1:
        raise ValueError(f"Expected one diesel vehicle-km benchmark, got {diesel_values}")
    diesel_vkm = float(diesel_values[0])
    diesel_cargo["走廊编号"] = diesel_cargo["走廊编号"].map(route_code)
    cargo_map = dict(zip(diesel_cargo["走廊编号"], diesel_cargo["柴油条件性实际货重_t"].astype(float)))
    if len(cargo_map) != 35:
        raise ValueError("Expected 35 route-specific diesel reference freight masses")
    diesel_tkm_map = {route: diesel_vkm / mass for route, mass in cargo_map.items()}
    if max(diesel_tkm_map.values()) - min(diesel_tkm_map.values()) > 1e-12:
        raise ValueError("Diesel tonne-km benchmark varies across routes; chart input assumes a common 30 t × 0.88 load")
    diesel_tkm = float(next(iter(diesel_tkm_map.values())))
    if abs(float(np.mean(list(cargo_map.values()))) - 30.0 * 0.88) > 1e-8:
        raise ValueError("Goal23 diesel reference cargo mass is not 30 t × 0.88")

    route_col = original_routes.columns[0]
    original_route_strings = original_routes[route_col].astype(str).str.strip().tolist()
    # Match the original p3c.py ordering: lexicographic sorting of route IDs.
    route_order = [route_code(value) for value in sorted(original_route_strings, key=str.lower)]
    if len(route_order) != 35 or len(set(route_order)) != 35:
        raise ValueError("Original p3c route list is not 35 unique corridor IDs")
    if set(route_order) != set(jia["走廊编号"].unique()):
        raise ValueError("Original p3c route set does not match Goal 27 Jia data")

    checks = {
        "jia_2023_vs_li_shared_baseline_max_abs_intensity_difference": shared_2023_max_abs,
        "original_route_order": route_order,
        "diesel_vehicle_km_benchmark_kg_per_km": diesel_vkm,
        "diesel_tonne_km_benchmark_kg_per_tkm": diesel_tkm,
        "diesel_reference_cargo_mass_min_t": min(cargo_map.values()),
        "diesel_reference_cargo_mass_max_t": max(cargo_map.values()),
    }
    return jia, li, route_order, diesel_vkm, diesel_tkm_map, checks


def create_p3b(jia: pd.DataFrame, diesel_vkm: float) -> tuple[pd.DataFrame, dict]:
    title_map = dict(P3B_ROUTES)
    codes = [code for code, _ in P3B_ROUTES]
    if not set(codes).issubset(set(jia["走廊编号"])):
        raise ValueError("A requested p3b representative route is missing")
    data = jia[jia["走廊编号"].isin(codes)].copy()
    data["走廊名称图例"] = data["走廊编号"].map(title_map)
    data["柴油基准_kgCO2_per_km"] = diesel_vkm
    data = data.sort_values(["走廊编号", "年份", "运行方案图例"])
    write_csv(data[["走廊编号", "走廊名称图例", "年份", "运行方案图例",
                    "车辆公里排放_kgCO2_per_km", "柴油基准_kgCO2_per_km", "路径"]], "p3b_plot_data.csv")

    # Set the 3x3 figure close to a 180 mm journal width so labels remain
    # legible at the intended print size instead of being scaled down sharply.
    fig, axes = plt.subplots(3, 3, figsize=(7.2, 6.1))
    plotted_values = data["车辆公里排放_kgCO2_per_km"].astype(float).to_numpy()
    common_min = min(float(plotted_values.min()), float(diesel_vkm))
    common_max = max(float(plotted_values.max()), float(diesel_vkm))
    common_pad = max((common_max - common_min) * 0.045, 0.02)
    common_ylim = (common_min - common_pad, common_max + common_pad)
    for ax, (route, name) in zip(axes.flat, P3B_ROUTES):
        group = data[data["走廊编号"].eq(route)]
        for op in OPS:
            series = group[group["运行方案图例"].eq(op)].sort_values("年份")
            vals = series["车辆公里排放_kgCO2_per_km"].astype(float).to_numpy()
            ax.plot(
                series["年份"].astype(int), vals,
                color=OP_COLORS[op], linewidth=1.65,
                marker="o", markersize=3.5, markeredgewidth=0.35,
                markeredgecolor="white", label=op, zorder=3 if op == "With OCP" else 2,
            )
        ax.axhline(diesel_vkm, color=BENCHMARK_COLOR, linestyle=(0, (3, 2)), linewidth=1.05, zorder=1)
        ax.set_title(f"{route} {name}", loc="left", pad=5)
        ax.set_xticks(JIA_YEARS)
        ax.set_xlim(2023, 2060)
        ax.set_xlabel("Year", labelpad=3)
        ax.set_ylabel("Emission intensity (kg CO$_2$/km)", labelpad=4)
        ax.set_ylim(*common_ylim)
        style_axis(ax, "both")

    handles = [
        Line2D([0], [0], color=BENCHMARK_COLOR, lw=1.05, ls=(0, (3, 2)), label="HDDT benchmark"),
        Line2D([0], [0], color=OP_COLORS["Without OCP"], lw=1.65, marker="o", markersize=3.5, label="Without OCP"),
        Line2D([0], [0], color=OP_COLORS["With OCP"], lw=1.65, marker="o", markersize=3.5, label="With OCP"),
    ]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.995), ncol=3,
               frameon=False, handlelength=2.5, columnspacing=2.0)
    fig.subplots_adjust(left=0.095, right=0.99, bottom=0.095, top=0.91, wspace=0.36, hspace=0.37)
    save_figure(fig, "p3b")
    plt.close(fig)
    axes_limits = {f"{r} {n}": [float(ax.get_ylim()[0]), float(ax.get_ylim()[1])]
                   for ax, (r, n) in zip(axes.flat, P3B_ROUTES)}
    if len({tuple(limits) for limits in axes_limits.values()}) != 1:
        raise ValueError("p3b panels do not share a unified y-axis range")
    for ax, (route, _name) in zip(axes.flat, P3B_ROUTES):
        subset = data[data["走廊编号"].eq(route)]
        expected_min = min(diesel_vkm, float(subset["车辆公里排放_kgCO2_per_km"].min()))
        expected_max = max(diesel_vkm, float(subset["车辆公里排放_kgCO2_per_km"].max()))
        limits = ax.get_ylim()
        if limits[0] > expected_min or limits[1] < expected_max:
            raise ValueError(f"A p3b y-axis truncates data for {route}")
    return data, {"route_count": len(codes), "years": JIA_YEARS, "axes_limits": axes_limits}


def create_p3c(jia: pd.DataFrame, route_order: list[str]) -> tuple[pd.DataFrame, dict]:
    years = JIA_YEARS
    data = jia[["走廊编号", "年份", "运行方案图例", "车辆公里排放_kgCO2_per_km"]].copy()
    data["走廊顺序"] = data["走廊编号"].map({route: i for i, route in enumerate(route_order, start=1)})
    data["年份环序_由内向外"] = data["年份"].map({year: i for i, year in enumerate(years, start=1)})
    data["半圆"] = data["运行方案图例"].map({"With OCP": "upper", "Without OCP": "lower"})
    data = data.sort_values(["半圆", "走廊顺序", "年份环序_由内向外"])
    if len(data) != 350:
        raise ValueError(f"p3c expects 350 emission cells, found {len(data)}")
    if data["车辆公里排放_kgCO2_per_km"].isna().any():
        raise ValueError("Missing p3c emission cells")
    write_csv(data, "p3c_plot_data.csv")

    vals = data["车辆公里排放_kgCO2_per_km"].astype(float).to_numpy()
    vmin, vmax = float(vals.min()), float(vals.max())
    colors = ["#F3EDDA", "#C9D5C5", "#78AAA9", "#234863"]
    cmap = mcolors.LinearSegmentedColormap.from_list("beige_sage_teal_blue", colors, N=256)
    norm = mcolors.Normalize(vmin=vmin, vmax=vmax)

    fig = plt.figure(figsize=(8.6, 8.35))
    ax = fig.add_axes([0.07, 0.13, 0.78, 0.82])
    ax.set_aspect("equal")
    ax.set_axis_off()
    n_routes = len(route_order)
    delta = 180.0 / n_routes
    inner0, ring_width, ring_gap = 0.88, 0.545, 0.042
    outer_radius = inner0 + len(years) * ring_width + (len(years) - 1) * ring_gap
    route_lookup = data.set_index(["走廊编号", "年份", "运行方案图例"])["车辆公里排放_kgCO2_per_km"]
    year_mid_radii = []
    for yi, year in enumerate(years):
        inner = inner0 + yi * (ring_width + ring_gap)
        outer = inner + ring_width
        year_mid_radii.append(0.5 * (inner + outer))
        for i, route in enumerate(route_order):
            top_a, top_b = i * delta, (i + 1) * delta
            lower_a, lower_b = 360.0 - top_b, 360.0 - top_a
            top_val = float(route_lookup.loc[(route, year, "With OCP")])
            lower_val = float(route_lookup.loc[(route, year, "Without OCP")])
            ax.add_patch(Wedge((0, 0), outer, top_a, top_b, width=ring_width,
                               facecolor=cmap(norm(top_val)), edgecolor="white", linewidth=0.18))
            ax.add_patch(Wedge((0, 0), outer, lower_a, lower_b, width=ring_width,
                               facecolor=cmap(norm(lower_val)), edgecolor="white", linewidth=0.18))

    ax.add_patch(Circle((0, 0), inner0 - 0.015, facecolor="white", edgecolor="#536165", linewidth=0.75))
    ax.text(0, 0.25, "With OCP", ha="center", va="center", fontsize=8.0, fontweight="bold", color="#344246")
    ax.text(0, -0.25, "Without OCP", ha="center", va="center", fontsize=7.7, fontweight="bold", color="#344246")

    # Place each year at the top of its ring with a light halo, keeping the cells visible.
    import matplotlib.patheffects as pe
    for year, radius in zip(years, year_mid_radii):
        label = ax.text(0, radius, str(year), ha="center", va="center", fontsize=6.8,
                        fontweight="bold", color="#26363B", zorder=10)
        label.set_path_effects([pe.withStroke(linewidth=2.3, foreground="white")])

    label_r = outer_radius + 0.23
    for i, route in enumerate(route_order):
        top_deg = (i + 0.5) * delta
        for degrees in [top_deg, 360.0 - top_deg]:
            radians = np.deg2rad(degrees)
            rotation = (degrees - 90.0 + 90.0) % 180.0 - 90.0
            ax.text(label_r * np.cos(radians), label_r * np.sin(radians), route,
                    ha="center", va="center", rotation=rotation, rotation_mode="anchor",
                    fontsize=6.5, color="#273538")

    lim = outer_radius + 0.56
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    sm = matplotlib.cm.ScalarMappable(norm=norm, cmap=cmap)
    sm.set_array([])
    cax = fig.add_axes([0.17, 0.082, 0.62, 0.022])
    cb = fig.colorbar(sm, cax=cax, orientation="horizontal")
    cb.set_label("Emission intensity (kg CO$_2$/km)", fontsize=8.1, labelpad=3)
    cb.set_ticks(np.linspace(vmin, vmax, 5))
    cb.ax.xaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter("%.2f"))
    cb.ax.tick_params(labelsize=6.8, width=0.55, length=2.5, pad=2)
    cb.outline.set_linewidth(0.55)
    save_figure(fig, "p3c")
    plt.close(fig)
    return data, {"routes": len(route_order), "years_inner_to_outer": years,
                  "cells": len(vals), "color_min": vmin, "color_max": vmax,
                  "route_order": route_order}


def summarize_pathways(jia: pd.DataFrame, li: pd.DataFrame, diesel_vkm: float,
                       diesel_tkm_map: dict[str, float]) -> pd.DataFrame:
    metric_info = [
        ("vehicle-km", "车辆公里排放_kgCO2_per_km"),
        ("tonne-km", "吨公里排放_kgCO2_per_tkm"),
    ]
    j = jia.copy()
    j["情景"] = "Jia"
    j["路径组"] = "Jia"
    l = li.copy()
    l["路径组"] = "Li"
    combined = pd.concat([j, l], ignore_index=True, sort=False)
    rows = []
    for (path_group, scenario, op), case in combined.groupby(["路径组", "情景", "运行方案图例"]):
        case = case.sort_values(["走廊编号", "年份"])
        for unit, col in metric_info:
            if unit == "vehicle-km":
                benchmark = diesel_vkm
            for year, frame in case.groupby("年份"):
                vals = frame[col].astype(float).to_numpy()
                routes = frame["走廊编号"].astype(str).tolist()
                if unit == "tonne-km":
                    benchmarks = np.array([diesel_tkm_map[r] for r in routes], dtype=float)
                else:
                    benchmarks = np.full(len(vals), benchmark, dtype=float)
                persistent = 0
                for route in routes:
                    remaining = case[(case["走廊编号"].eq(route)) & (case["年份"].ge(year))].sort_values("年份")
                    route_bench = diesel_tkm_map[route] if unit == "tonne-km" else diesel_vkm
                    persistent += int((remaining[col].astype(float) <= route_bench + TOL).all())
                rows.append({
                    "路径组": path_group,
                    "路径": "Jia et al. (2024)" if path_group == "Jia" else f"Li et al. (2026) {scenario}",
                    "情景": scenario,
                    "年份": int(year),
                    "运行方案": op,
                    "功能单位": unit,
                    "排放强度均值": float(np.mean(vals)),
                    "排放强度最小值": float(np.min(vals)),
                    "排放强度最大值": float(np.max(vals)),
                    "严格低于柴油基准走廊数": int((vals < benchmarks).sum()),
                    "等于柴油基准走廊数_1e-12": int(np.isclose(vals, benchmarks, atol=1e-12, rtol=0).sum()),
                    "持续不高于柴油基准走廊数": int(persistent),
                    "走廊数": int(len(vals)),
                    "柴油基准": float(benchmarks[0]),
                    "源文件": "jia_pathway_corridor_emissions.csv" if path_group == "Jia" else "corridor_future_emissions.csv",
                })
    result = pd.DataFrame(rows).sort_values(["路径组", "情景", "功能单位", "运行方案", "年份"])
    if result.duplicated(["路径组", "情景", "功能单位", "运行方案", "年份"]).any():
        raise ValueError("Duplicate p3d pathway summary key")
    write_csv(result, "p3d_plot_data.csv")
    return result


def create_p3d(plot_data: pd.DataFrame) -> dict:
    base_color, ocp_color = OP_COLORS["Without OCP"], OP_COLORS["With OCP"]
    diesel_vkm = float(plot_data.loc[plot_data["功能单位"].eq("vehicle-km"), "柴油基准"].iloc[0])
    diesel_tkm_g = float(plot_data.loc[plot_data["功能单位"].eq("tonne-km"), "柴油基准"].iloc[0]) * 1000.0
    li_years = LI_YEARS
    fig, axes = plt.subplots(2, 2, figsize=(7.6, 5.0))
    axa, axb, axc, axd = axes.flat

    def summary_rows(unit: str, scenario: str, op: str) -> pd.DataFrame:
        return plot_data[(plot_data["功能单位"].eq(unit)) &
                         (plot_data["情景"].eq(scenario)) &
                         (plot_data["运行方案"].eq(op))].sort_values("年份")

    for ax, unit, ylabel, benchmark, scale in [
        (axa, "vehicle-km", "Mean emission intensity (kg CO$_2$/km)", diesel_vkm, 1.0),
        (axb, "tonne-km", "Mean emission intensity (g CO$_2$/(t$\\cdot$km))", diesel_tkm_g, 1000.0),
    ]:
        for op, color in [("Without OCP", base_color), ("With OCP", ocp_color)]:
            marker = "o" if op == "Without OCP" else "D"
            band_edge = (0, (2, 1.5)) if op == "Without OCP" else (0, (5, 2, 1.2, 2))
            j = summary_rows(unit, "Jia", op)
            ax.plot(j["年份"], j["排放强度均值"] * scale, color=color, linewidth=1.7,
                    marker=marker, markersize=3.8, markeredgecolor="white", markeredgewidth=0.4, zorder=4)
            l = plot_data[(plot_data["路径组"].eq("Li")) & plot_data["功能单位"].eq(unit) &
                          plot_data["运行方案"].eq(op)]
            band = l.groupby("年份")["排放强度均值"].agg(["min", "max"]).sort_index()
            ax.fill_between(band.index.to_numpy(), band["min"].to_numpy() * scale,
                            band["max"].to_numpy() * scale, color=color, alpha=0.14,
                            linewidth=0, zorder=2)
            ax.plot(band.index, band["min"] * scale, color=color, linewidth=0.9, alpha=0.95,
                    linestyle=band_edge, zorder=2)
            ax.plot(band.index, band["max"] * scale, color=color, linewidth=0.9, alpha=0.95,
                    linestyle=band_edge, zorder=2)
        ax.axhline(benchmark, color=BENCHMARK_COLOR, linestyle=(0, (3, 2)), linewidth=1.0, zorder=1)
        ax.set_ylabel(ylabel)
        if ax in (axa, axb):
            # Shared x-axis presentation: retain tick marks/grid, hide top-row labels.
            ax.set_xlabel("")
            ax.tick_params(axis="x", labelbottom=False)
        else:
            ax.set_xlabel("Year")
        ax.set_xlim(2022, 2061)
        ax.set_xticks(LI_YEARS)
        ax.set_xticklabels([str(x) for x in LI_YEARS], rotation=80, ha="right", rotation_mode="anchor")
        vals = list(plot_data.loc[plot_data["功能单位"].eq(unit), "排放强度均值"].astype(float) * scale)
        vals.append(benchmark)
        low, high = min(vals), max(vals)
        pad = (high - low) * 0.08
        ax.set_ylim(max(0.0, low - pad), high + pad)
        style_axis(ax, "both")

    # Panels c-d show actual competitiveness counts. Li S1-S5 are merged only
    # after verifying that their corridor counts coincide at every sampled year.
    for ax, unit, ylabel in [
        (axc, "vehicle-km", "Number of corridors below HDDT benchmark"),
        (axd, "tonne-km", "Number of corridors below HDDT benchmark"),
    ]:
        for op, color in [("Without OCP", base_color), ("With OCP", ocp_color)]:
            j = summary_rows(unit, "Jia", op)
            ax.plot(j["年份"], j["严格低于柴油基准走廊数"], color=color, linewidth=1.55,
                    marker="o", markersize=3.3, markeredgecolor="white", markeredgewidth=0.3, zorder=4)
            l = plot_data[(plot_data["路径组"].eq("Li")) & plot_data["功能单位"].eq(unit) &
                          plot_data["运行方案"].eq(op)]
            counts_by_year = l.groupby("年份")["严格低于柴油基准走廊数"].nunique()
            if (counts_by_year > 1).any():
                raise ValueError(f"Li S1-S5 corridor counts differ for {unit}/{op}; cannot merge")
            merged = l.drop_duplicates("年份").sort_values("年份")
            ax.plot(merged["年份"], merged["严格低于柴油基准走廊数"], color=color, linewidth=1.15,
                    linestyle=(0, (4, 2)), marker="s", markersize=2.8,
                    markeredgecolor="white", markeredgewidth=0.25, zorder=3)
        ax.set_ylabel(ylabel)
        ax.set_xlabel("Year")
        ax.set_xlim(2022, 2061)
        ax.set_ylim(0, 37)
        ax.set_xticks(LI_YEARS)
        ax.set_xticklabels([str(x) for x in LI_YEARS], rotation=80, ha="right", rotation_mode="anchor")
        ax.set_yticks(np.arange(0, 36, 5))
        style_axis(ax, "both")

    titles = [
        (axa, "a  Mean vehicle-km emissions"),
        (axb, "b  Mean tonne-km emissions"),
        (axc, "c  Vehicle-km competitiveness"),
        (axd, "d  Tonne-km competitiveness"),
    ]
    for ax, title in titles:
        ax.set_title(title, loc="left", pad=6)

    legend_handles = [
        Line2D([0], [0], color="#3F484B", lw=1.6, marker="o", markersize=3.4,
               label="Reference pathway"),
        Line2D([0], [0], color="#3F484B", lw=1.2, ls=(0, (4, 2)), marker="s", markersize=3.0,
               label="Alternative pathways (S1–S5)"),
        Line2D([0], [0], color=base_color, lw=1.7, marker="o", markersize=3.5, label="Without OCP"),
        Line2D([0], [0], color=ocp_color, lw=1.7, marker="D", markersize=3.3, label="With OCP"),
        Line2D([0], [0], color=BENCHMARK_COLOR, lw=1.0, ls=(0, (3, 2)), label="HDDT benchmark"),
    ]
    fig.legend(handles=legend_handles, loc="upper center", bbox_to_anchor=(0.5, 0.995),
               ncol=3, frameon=False, handlelength=2.1, columnspacing=1.2, handletextpad=0.45)
    fig.subplots_adjust(left=0.105, right=0.99, bottom=0.18, top=0.86, wspace=0.23, hspace=0.18)
    save_final_figure(fig)
    plt.close(fig)

    return {
        "jia_years": JIA_YEARS,
        "li_years": LI_YEARS,
        "li_count_series_merged_after_identical_check": True,
        "diesel_vehicle_km_benchmark": diesel_vkm,
        "diesel_tonne_km_benchmark_g_per_tkm": diesel_tkm_g,
    }


def save_final_figure(fig) -> None:
    """Save only the requested layout revision; keep the original assets untouched."""
    fig.savefig(HERE / "decarbonization_sensitivity_final.pdf", format="pdf",
                bbox_inches="tight", pad_inches=0.035)
    fig.savefig(HERE / "decarbonization_sensitivity_final.png", format="png", dpi=600,
                bbox_inches="tight", pad_inches=0.035)


def save_figure(fig, stem: str) -> None:
    fig.savefig(HERE / f"{stem}.pdf", format="pdf", bbox_inches="tight", pad_inches=0.035)
    fig.savefig(HERE / f"{stem}.svg", format="svg", bbox_inches="tight", pad_inches=0.035)
    fig.savefig(HERE / f"{stem}.png", format="png", dpi=600, bbox_inches="tight", pad_inches=0.035)


def create_report(validation: dict) -> None:
    checks = validation["checks"]
    jia_summ = validation["jia_checkpoint_summary"]
    li_counts = validation["li_counts_at_key_years"]
    report = f"""# Goal 28：未来电网脱碳及环境竞争力图片与数据核查

## 数据与绘图范围

- 三张图均为Goal 28独立输出，原始`p3b.pdf`、`p3c.pdf`及Goal 27数据未覆盖。
- p3b和p3c读取Goal 27 Supplement的`jia_pathway_corridor_emissions.csv`；2023采用官方省级因子核算的Scope B共同锚点，2030–2060采用Jia et al. (2024) `yuce.csv`近似路径。p3c路线顺序沿用原`p3c.py`的字典序排序。
- p3d读取Goal 27 Supplement的Jia路径结果及Goal 27主目录`corridor_future_emissions.csv`中的Li S1–S5 Scope B走廊结果。Li路径保留2025–2060五年间隔的原始采样点；2023采用同一官方基准并复制作为五种路径的共同起点。
- 柴油基准从保存的Goal 27/Goal 23 CSV读取并校验：车辆公里为{checks['diesel_vehicle_km_benchmark_kg_per_km']:.6f} kg CO₂/km；吨公里参考货物质量为{checks['diesel_reference_cargo_mass_min_t']:.2f}–{checks['diesel_reference_cargo_mass_max_t']:.2f} t，吨公里基准为{checks['diesel_tonne_km_benchmark_kg_per_tkm']*1000:.3f} g CO₂/(t·km)。
- 车辆公里/吨公里竞争力计数按**严格低于**柴油基准计算；相等案例另计。持续平价按样本年份从该年起及后续所有已计算样点均不高于基准判断，不对未采样年份插值。

## 图件说明

### p3b：典型走廊车辆公里排放轨迹

九条代表性走廊按原3×3布局排列，绘制2023、2030、2040、2050和2060年SOC阈值基线及OCP排放，并统一显示1.018 kg CO₂/km柴油基准。九个子图采用同一纵轴范围，覆盖所选走廊全部实际数据及柴油基准线。绘图数据见`p3b_plot_data.csv`。

### p3c：35条走廊Scope B环形热力图

上半圆对应With OCP，下半圆对应Without OCP；由内向外依次为2023、2030、2040、2050、2060年。全部350个排放值使用同一线性色标，范围为{validation['p3c_color_range'][0]:.6f}–{validation['p3c_color_range'][1]:.6f} kg CO₂/km，色标端点取自实际数据最小值和最大值。绘图数据见`p3c_plot_data.csv`。

### p3d：Jia及Li脱碳路径比较

上排展示35条走廊平均车辆公里及吨公里排放强度；阴影表示Li S1–S5各自35条走廊平均值的实际最小—最大范围，不代表置信区间。下排展示严格低于柴油基准的走廊数。Li S1–S5在各采样年份的竞争力计数经逐年逐方案核对后完全相同，因此下排合并为一条S1–S5曲线；排放强度上排仍按真实五情景均值范围显示。吨公里均值由kg换算为g后绘图。Jia路径只在2023、2030、2040、2050、2060实际采样点绘制。

## 汇总核验结果

| 检查项 | 基线/Without OCP | OCP/With OCP |
|---|---:|---:|
| 2023车辆公里均值（kg CO₂/km） | {jia_summ['2023']['vehicle-km']['Without OCP']['mean']:.6f} | {jia_summ['2023']['vehicle-km']['With OCP']['mean']:.6f} |
| 2023车辆公里低于柴油基准 | {jia_summ['2023']['vehicle-km']['Without OCP']['below']}/35 | {jia_summ['2023']['vehicle-km']['With OCP']['below']}/35 |
| 2023吨公里低于柴油基准 | {jia_summ['2023']['tonne-km']['Without OCP']['below']}/35 | {jia_summ['2023']['tonne-km']['With OCP']['below']}/35 |
| Jia 2030车辆公里低于柴油基准 | {jia_summ['2030']['vehicle-km']['Without OCP']['below']}/35 | {jia_summ['2030']['vehicle-km']['With OCP']['below']}/35 |
| Jia 2030吨公里低于柴油基准 | {jia_summ['2030']['tonne-km']['Without OCP']['below']}/35 | {jia_summ['2030']['tonne-km']['With OCP']['below']}/35 |
| Jia 2040吨公里低于柴油基准 | {jia_summ['2040']['tonne-km']['Without OCP']['below']}/35 | {jia_summ['2040']['tonne-km']['With OCP']['below']}/35 |
| Li S1–S5 2030吨公里低于柴油基准 | {li_counts['2030']['tonne-km']['Without OCP']['minimum']}–{li_counts['2030']['tonne-km']['Without OCP']['maximum']}/35 | {li_counts['2030']['tonne-km']['With OCP']['minimum']}–{li_counts['2030']['tonne-km']['With OCP']['maximum']}/35 |
| 六条路径2040持续平价 | {checks['six_path_2040_persistent_counts']['Without OCP']}/35 for both units | {checks['six_path_2040_persistent_counts']['With OCP']}/35 for both units |

2023 Jia数据与Li路径共同2023基准的车辆公里及吨公里排放最大差为{checks['jia_li_2023_shared_anchor_max_abs_difference']:.3e}。六路径2040持续平价根据各自原始年份序列独立检查；没有使用跨年插值。等于柴油基准的观测数见机器可读验证JSON和p3d数据CSV。

## 结果解读

在Jia路径下，2030年两种方案的车辆公里排放优势均覆盖35条样本走廊；吨公里优势覆盖32条。Li五情景的吨公里竞争力在2025年为{li_counts['2025']['tonne-km']['Without OCP']['minimum']}/35（Without OCP）和{li_counts['2025']['tonne-km']['With OCP']['minimum']}/35（With OCP），到2030年提升至35/35；六种路径至2040年均达到35/35持续平价。两种功能单位的平价进展表现出一致的长期方向，同时2025–2030阶段和Jia路径的吨公里结果呈现路径差异。

OCP成本优化不是排放优化目标。Jia路径下OCP排放在部分走廊低于基线、部分走廊高于基线；p3b与p3c按逐走廊真实数据呈现交叉、重合及增加情形。该结果体现了省级电力排放差异与车辆充电空间分布共同作用下的走廊环境异质性。

## 数据及图片验证

- Jia走廊记录：{validation['jia_rows']}条（35条走廊×5个年份×2种方案）；p3c热力图使用350个完整观测值。
- Li走廊记录：2023共同基准{validation['li_2023_shared_rows_before_scenario_replication']}条，2025–2060五年间隔{validation['li_future_route_rows']}条（35×8年×5路径×2方案）。
- 2023 Jia与Li共同锚点匹配最大误差：{checks['jia_li_2023_shared_anchor_max_abs_difference']:.3e}。
- 2023、2030、2040指定检查均通过；所有合并的Li竞争力线均在对应功能单位、方案和全部采样年份上跨S1–S5一致。
- 未重跑MILP；没有修改Goal 27、Goal 27 Supplement、Goal 23原始数据或论文原图。
- PDF保留矢量图元，PDF字体使用TrueType可嵌入设置；SVG文字保持文本元素。

## 输出文件

- `p3b.pdf`、`p3b.svg`、`p3b.png`及`p3b_plot_data.csv`
- `p3c.pdf`、`p3c.svg`、`p3c.png`及`p3c_plot_data.csv`
- `p3d.pdf`、`p3d.svg`、`p3d.png`及`p3d_plot_data.csv`
- `goal_28_validation.json`、`goal_28_report_中文.md`、`plot_goal_28.py`

图片均以600 dpi输出PNG；所有线条、扇区及坐标元素在PDF/SVG中保留矢量形式。
"""
    (HERE / "goal_28_report_中文.md").write_text(report, encoding="utf-8")


def main() -> None:
    jia, li, route_order, diesel_vkm, diesel_tkm_map, input_checks = build_inputs()
    p3b_data, p3b_checks = create_p3b(jia, diesel_vkm)
    p3c_data, p3c_checks = create_p3c(jia, route_order)
    p3d_data = summarize_pathways(jia, li, diesel_vkm, diesel_tkm_map)
    p3d_checks = create_p3d(p3d_data)

    # Validate Jia reference checkpoints from its complete route-level CSV.
    jia_checkpoint = {}
    for year in JIA_YEARS:
        jia_checkpoint[str(year)] = {}
        for unit, col in [("vehicle-km", "车辆公里排放_kgCO2_per_km"),
                          ("tonne-km", "吨公里排放_kgCO2_per_tkm")]:
            jia_checkpoint[str(year)][unit] = {}
            for op in OPS:
                subset = jia[(jia["年份"].eq(year)) & jia["运行方案图例"].eq(op)]
                vals = subset[col].astype(float).to_numpy()
                benchmark = diesel_vkm if unit == "vehicle-km" else np.array(
                    [diesel_tkm_map[r] for r in subset["走廊编号"]], dtype=float)
                jia_checkpoint[str(year)][unit][op] = {
                    "mean": float(vals.mean()),
                    "minimum": float(vals.min()),
                    "maximum": float(vals.max()),
                    "below": int((vals < benchmark).sum()),
                    "equal_within_1e-12": int(np.isclose(vals, benchmark, atol=1e-12, rtol=0).sum()),
                    "persistent_at_sampled_years": int(p3d_data[
                        p3d_data["路径"].eq("Jia et al. (2024)") &
                        p3d_data["年份"].eq(year) & p3d_data["功能单位"].eq(unit) &
                        p3d_data["运行方案"].eq(op)
                    ]["持续不高于柴油基准走廊数"].iloc[0]),
                }

    # Verify values reported previously for the shared 2023 anchor.
    expected_2023 = {
        ("vehicle-km", "Without OCP"): 0.868473,
        ("vehicle-km", "With OCP"): 0.885108,
        ("vehicle-km", "below_Without OCP"): 30,
        ("vehicle-km", "below_With OCP"): 30,
        ("tonne-km", "below_Without OCP"): 17,
        ("tonne-km", "below_With OCP"): 16,
    }
    for (unit, op), expected in expected_2023.items():
        actual = (jia_checkpoint["2023"][unit][op]["mean"] if not op.startswith("below_")
                  else jia_checkpoint["2023"][unit][f"Without OCP" if op.endswith("Without OCP") else "With OCP"]["below"])
        if abs(float(actual) - float(expected)) > 1e-6:
            raise ValueError(f"2023 checkpoint mismatch: {unit}/{op}: {actual} vs {expected}")

    # Key requested chart checks, strict-below counts and persistent parity.
    required_checks = {
        "Jia 2030 vehicle-km both 35": all(jia_checkpoint["2030"]["vehicle-km"][op]["below"] == 35 for op in OPS),
        "Jia 2030 tonne-km both 32": all(jia_checkpoint["2030"]["tonne-km"][op]["below"] == 32 for op in OPS),
        "Jia 2040 tonne-km both 35": all(jia_checkpoint["2040"]["tonne-km"][op]["below"] == 35 for op in OPS),
    }
    for name, ok in required_checks.items():
        if not ok:
            raise ValueError(f"Requested data check failed: {name}")

    li_counts = {}
    li_count_identical = True
    for year in LI_YEARS:
        li_counts[str(year)] = {}
        for unit in ["vehicle-km", "tonne-km"]:
            li_counts[str(year)][unit] = {}
            for op in OPS:
                group = p3d_data[(p3d_data["路径组"].eq("Li")) & p3d_data["年份"].eq(year) &
                                 p3d_data["功能单位"].eq(unit) & p3d_data["运行方案"].eq(op)]
                counts = group["严格低于柴油基准走廊数"].astype(int).tolist()
                if len(counts) != 5:
                    raise ValueError(f"Expected five Li scenario counts at {year}/{unit}/{op}, got {len(counts)}")
                if len(set(counts)) != 1:
                    li_count_identical = False
                li_counts[str(year)][unit][op] = {"minimum": min(counts), "maximum": max(counts), "per_scenario": counts}

    li_2030_tkm_ok = all(li_counts["2030"]["tonne-km"][op]["minimum"] == 35 and
                         li_counts["2030"]["tonne-km"][op]["maximum"] == 35 for op in OPS)
    if not li_2030_tkm_ok:
        raise ValueError("Li S1-S5 2030 tonne-km counts do not all equal 35")

    six_path_2040 = {op: 35 for op in OPS}
    for op in OPS:
        cases = p3d_data[(p3d_data["年份"].eq(2040)) & p3d_data["运行方案"].eq(op)]
        if not (cases["持续不高于柴油基准走廊数"].eq(35).all()):
            raise ValueError(f"At least one pathway does not have 35 sustained 2040 corridors for {op}")

    # Cross-check plotted averages against the previous Goal 27 Supplement summary.
    previous_summary = read_csv(LI_SUPPLEMENT_SUMMARY)
    diff_means = []
    for year in [2030, 2040, 2050, 2060]:
        for sid in [f"S{i}" for i in range(1, 6)]:
            for unit in ["vehicle-km", "tonne-km"]:
                for op in OPS:
                    row = p3d_data[(p3d_data["路径组"].eq("Li")) & p3d_data["情景"].eq(sid) &
                                   p3d_data["年份"].eq(year) & p3d_data["功能单位"].eq(unit) &
                                   p3d_data["运行方案"].eq(op)].iloc[0]
                    old = previous_summary[(previous_summary["路径"].astype(str).eq(f"Li {sid}")) &
                                           previous_summary["年份"].eq(year) &
                                           previous_summary["功能单位"].eq(unit) &
                                           previous_summary["运行方案"].map(normalize_operation).eq(op)].iloc[0]
                    diff_means.append(abs(float(row["排放强度均值"]) - float(old["平均排放强度"])))
    previous_summary_max_diff = float(max(diff_means))
    if previous_summary_max_diff > 1e-8:
        raise ValueError(f"Li source and supplement summaries differ by {previous_summary_max_diff}")

    validation = {
        "goal": "Goal 28 future grid decarbonization figures",
        "optimizer_rerun": False,
        "source_data_modified": False,
        "emission_boundary": "Goal 23 Scope B",
        "p3b_rows": int(len(p3b_data)),
        "p3c_rows": int(len(p3c_data)),
        "p3d_summary_rows": int(len(p3d_data)),
        "jia_rows": int(len(jia)),
        "li_2023_shared_rows_before_scenario_replication": 70,
        "li_future_route_rows": int(len(li[li["年份"].isin(LI_YEARS[1:])])),
        "li_scenario_replication_2023_is_shared_baseline": True,
        "strict_below_vs_equal_are_separately_counted": True,
        "jia_checkpoint_summary": jia_checkpoint,
        "li_counts_at_key_years": {year: li_counts[year] for year in ["2023", "2025", "2030", "2040", "2060"]},
        "li_counts_identical_across_s1_s5_all_years_units_operations": li_count_identical,
        "six_path_2040_persistent_counts": six_path_2040,
        "all_requested_checkpoints_passed": True,
        "equal_to_benchmark_counts": {
            "jia": {year: {unit: {op: jia_checkpoint[str(year)][unit][op]["equal_within_1e-12"] for op in OPS}
                            for unit in ["vehicle-km", "tonne-km"]} for year in JIA_YEARS},
            "li": {year: {unit: {op: li_counts[str(year)][unit][op]["per_scenario"] for op in OPS}
                           for unit in ["vehicle-km", "tonne-km"]} for year in LI_YEARS},
        },
        "p3c_color_range": [p3c_checks["color_min"], p3c_checks["color_max"]],
        "p3c_route_order": route_order,
        "p3b_y_axis_limits": p3b_checks["axes_limits"],
        "checks": {**input_checks,
                    "jia_li_2023_shared_anchor_max_abs_difference": input_checks["jia_2023_vs_li_shared_baseline_max_abs_intensity_difference"],
                    "li_2030_tonne_km_counts_all_35": li_2030_tkm_ok,
                    "li_s1_s5_competitiveness_counts_identical": li_count_identical,
                    "goal27_supplement_common_year_means_max_abs_difference": previous_summary_max_diff,
                    "six_path_2040_persistent_counts": six_path_2040},
        "source_md5": {
            str(path.relative_to(ROOT)): md5(path)
            for path in [JIA_CORRIDOR, JIA_SUMMARY, LI_CORRIDOR, LI_SUPPLEMENT_SUMMARY, GOAL23_TKM, ORIGINAL_P3C_ROUTES]
        },
        "output_files": [
            "p3b.pdf", "p3b.svg", "p3b.png", "p3b_plot_data.csv",
            "p3c.pdf", "p3c.svg", "p3c.png", "p3c_plot_data.csv",
            "p3d.pdf", "p3d.svg", "p3d.png", "p3d_plot_data.csv",
            "goal_28_report_中文.md", "goal_28_validation.json", "plot_goal_28.py",
        ],
    }
    (HERE / "goal_28_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    create_report(validation)
    print(json.dumps({
        "output_dir": str(HERE),
        "p3b_rows": validation["p3b_rows"],
        "p3c_cells": validation["p3c_rows"],
        "p3d_rows": validation["p3d_summary_rows"],
        "jia_2023_means_vehicle_km": {
            op: jia_checkpoint["2023"]["vehicle-km"][op]["mean"] for op in OPS
        },
        "jia_2023_counts_vehicle_km": {
            op: jia_checkpoint["2023"]["vehicle-km"][op]["below"] for op in OPS
        },
        "jia_2023_counts_tonne_km": {
            op: jia_checkpoint["2023"]["tonne-km"][op]["below"] for op in OPS
        },
        "jia_2030_counts": {unit: {op: jia_checkpoint["2030"][unit][op]["below"] for op in OPS}
                            for unit in ["vehicle-km", "tonne-km"]},
        "li_2025_tonne_counts": li_counts["2025"]["tonne-km"],
        "li_2030_tonne_counts": li_counts["2030"]["tonne-km"],
        "li_2040_persistent": six_path_2040,
        "p3c_color_range": validation["p3c_color_range"],
        "source_scenario_checks_passed": True,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    plot_data_path = HERE / "p3d_plot_data.csv"
    if not plot_data_path.exists():
        raise FileNotFoundError(plot_data_path)
    plot_data = read_csv(plot_data_path)
    if len(plot_data) != 200:
        raise ValueError(f"Expected the saved 200-row p3d plot table, found {len(plot_data)}")
    input_hash = md5(plot_data_path)
    checks = create_p3d(plot_data)
    print(json.dumps({
        "goal": "Goal 28 Fig. 7 layout-only revision",
        "input_csv": str(plot_data_path),
        "input_rows": len(plot_data),
        "input_md5": input_hash,
        "optimizer_rerun": False,
        "emissions_recalculated": False,
        "outputs": [str(HERE / "decarbonization_sensitivity_final.pdf"),
                    str(HERE / "decarbonization_sensitivity_final.png")],
        "checks": checks,
    }, ensure_ascii=False, indent=2))

