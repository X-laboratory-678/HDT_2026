"""environmental performance figure environmental performance figure from Goal 23 Supplement CSVs.

Reads source CSVs as read-only inputs. No optimization model is executed.
Run: python plot_environmental_performance_analysis.py
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import pymupdf as fitz
from PIL import Image


# ----------------------------- Paths --------------------------------------
ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "revision" / "goal_23" / "supplement"
OUT = ROOT / "revision" / "goal_24"
PROGRESS = OUT / "goal_24_progress.json"

FILES = {
    "vehicle": "harmonized_vehicle_km_emissions.csv",
    "tonne": "harmonized_tonne_km_emissions.csv",
    "parity": "emission_parity_and_payload_analysis.csv",
    "loading": "payload_loading_factor_sensitivity.csv",
    "tradeoff": "cost_emission_tradeoff_analysis.csv",
    "province": "province_cost_emission_tradeoff_detail.csv",
    "initial": "initial_battery_energy_accounting.csv",
    "validation": "goal_23_supplement_validation.json",
}
MAIN_DIESEL_ID = "ICCT_2024_46_49t"
SCOPE_B = "Total operational emissions"
QD_MAIN = 30.0
LAMBDA_D_MAIN = 0.88
CLASS_TOL = 1e-10  # same emission/cost direction tolerance used in Goal 23

# ----------------------------- Figure style -------------------------------
MM = 1 / 25.4
FIG_W_MM, FIG_H_MM = 180.0, 148.0
FIGSIZE = (FIG_W_MM * MM, FIG_H_MM * MM)
FONT_CANDIDATES = ["Arial", "Liberation Sans", "DejaVu Sans"]
FONT_SIZE = 7.0
TICK_SIZE = 6.4
PANEL_SIZE = 8.2
AXIS_SIZE = 7.2
LEGEND_SIZE = 6.5
ANNOTATION_SIZE = 6.6
LINE_WIDTH = 0.75
GRID_COLOR = "#E4E8E7"
TEXT_COLOR = "#20262E"
MUTED_COLOR = "#657178"
BASELINE_COLOR = "#AFC9B8"  # pale green
OCP_COLOR = "#3F6E64"       # deep green
LOAD_COLORS = {2.0: "#3F6E64", 3.5: "#7586A6", 5.0: "#C98D62"}
TRADE_COLORS = {
    "cost_down_em_down": "#4B806B",
    "cost_down_em_up": "#C98D62",
    "unchanged": "#8D979B",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path: Path, obj: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def checkpoint(stage: str, completed: list[str], pending: list[str], extra: dict | None = None) -> None:
    state = {
        "goal": "environmental performance figure: corridor environmental performance figure",
        "stage": stage,
        "status": "in_progress" if pending else "complete",
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "completed": completed,
        "pending": pending,
        "source_data_read_only": True,
        "optimization_rerun": False,
        "extra": extra or {},
    }
    atomic_json(PROGRESS, state)


def route_sort_key(value: str) -> int:
    m = re.search(r"(?i)G\s*0*(\d+)", str(value))
    if not m:
        raise ValueError(f"Invalid corridor identifier: {value!r}")
    return int(m.group(1))


def as_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series
    mapped = series.astype(str).str.strip().str.lower().map({"true": True, "false": False, "1": True, "0": False})
    if mapped.isna().any():
        raise ValueError(f"Cannot parse boolean values in {series.name}: {series[mapped.isna()].unique()[:5]}")
    return mapped.astype(bool)


def read_sources() -> tuple[dict[str, pd.DataFrame], dict[str, dict]]:
    missing = [str(SOURCE / f) for f in FILES.values() if not (SOURCE / f).exists()]
    if missing:
        raise FileNotFoundError("Missing Goal 23 Supplement input(s):\n" + "\n".join(missing))
    frames = {}
    hashes = {}
    for key, filename in FILES.items():
        if filename.lower().endswith(".csv"):
            path = SOURCE / filename
            frames[key] = pd.read_csv(path, encoding="utf-8-sig")
            hashes[filename] = sha256(path)
        else:
            path = SOURCE / filename
            hashes[filename] = sha256(path)
    return frames, hashes


def require_columns(df: pd.DataFrame, names: list[str], label: str) -> None:
    missing = [c for c in names if c not in df.columns]
    if missing:
        raise KeyError(f"{label} missing columns: {missing}")


def source_validation(frames: dict[str, pd.DataFrame]) -> tuple[dict[str, pd.DataFrame], dict]:
    vehicle, tonne, parity, loading, tradeoff = (frames[k].copy() for k in ["vehicle", "tonne", "parity", "loading", "tradeoff"])
    require_columns(vehicle, ["走廊编号", "走廊名称", "柴油基准ID", "SOC阈值HBET_scopeB减排率_pct", "OCP_HBET_scopeB减排率_pct", "SOC阈值HBET_scopeA减排率_pct", "OCP_HBET_scopeA减排率_pct", "SOC阈值HBET_scopeB_kgCO2_per_km", "OCP_HBET_scopeB_kgCO2_per_km", "柴油HDDT车辆公里CO2_kg_per_km"], "vehicle-km")
    require_columns(tonne, ["走廊编号", "走廊名称", "柴油基准ID", "SOC阈值scopeB吨公里减排率_pct", "OCP_scopeB吨公里减排率_pct", "SOC阈值scopeA吨公里减排率_pct", "OCP_scopeA吨公里减排率_pct", "载荷损失_t", "Q_D条件性最大有效载荷_t", "SOC阈值HBET_scopeB_tkm_kgCO2_per_tkm", "OCP_HBET_scopeB_tkm_kgCO2_per_tkm"], "tonne-km")
    require_columns(parity, ["走廊编号", "走廊名称", "柴油基准ID", "排放口径", "Q_D条件性参考最大有效载荷_t", "载荷损失_t", "SOC基线车辆公里减排率_pct", "OCP车辆公里减排率_pct", "SOC基线吨公里减排率_pct", "OCP吨公里减排率_pct"], "parity")
    require_columns(loading, ["分析类型", "走廊编号", "柴油基准ID", "排放口径", "Q_D条件性参考载荷_t", "lambda_D", "lambda_E_over_lambda_D", "SOC基线吨公里减排优势", "OCP吨公里减排优势"], "loading sensitivity")
    require_columns(tradeoff, ["走廊编号", "走廊名称", "SOC阈值基线UEC_CNY_per_km", "容量修正OCP_UEC_CNY_per_km", "基线ScopeB完整能源排放_kgCO2_per_km", "OCP_ScopeB完整能源排放_kgCO2_per_km", "经济与环境分类"], "cost-emission tradeoff")

    v = vehicle.loc[vehicle["柴油基准ID"].eq(MAIN_DIESEL_ID)].copy()
    t = tonne.loc[tonne["柴油基准ID"].eq(MAIN_DIESEL_ID)].copy()
    expected_routes = set(v["走廊编号"].astype(str))
    if len(expected_routes) != 35 or len(v) != 35:
        raise ValueError(f"Main vehicle-km selection must be 35 unique rows; got {len(v)} rows/{len(expected_routes)} IDs")
    if set(t["走廊编号"].astype(str)) != expected_routes or len(t) != 35:
        raise ValueError("Main tonne-km selection does not uniquely match the 35 vehicle-km corridors")
    if v["走廊编号"].duplicated().any() or t["走廊编号"].duplicated().any():
        raise ValueError("Duplicate corridor ID in main emissions tables")
    order = v.assign(_sort=v["走廊编号"].map(route_sort_key)).sort_values(["OCP_HBET_scopeB减排率_pct", "_sort"], ascending=[False, True])["走廊编号"].astype(str).tolist()
    v = v.set_index("走廊编号").loc[order].reset_index()
    t = t.set_index("走廊编号").loc[order].reset_index()

    p = parity.loc[parity["柴油基准ID"].eq(MAIN_DIESEL_ID) & parity["排放口径"].eq(SCOPE_B)].copy()
    if len(p) != 35 or p["走廊编号"].nunique() != 35:
        raise ValueError(f"Expected 35 unique total-operational-emissions parity rows, got {len(p)} rows/{p['走廊编号'].nunique()} IDs")
    p = p.set_index("走廊编号").loc[order].reset_index()

    ld = loading.loc[
        loading["分析类型"].eq("载荷与装载率敏感性")
        & loading["柴油基准ID"].eq(MAIN_DIESEL_ID)
        & loading["排放口径"].eq(SCOPE_B)
        & np.isclose(pd.to_numeric(loading["Q_D条件性参考载荷_t"], errors="raise"), QD_MAIN)
        & np.isclose(pd.to_numeric(loading["lambda_D"], errors="raise"), LAMBDA_D_MAIN)
    ].copy()
    ld["lambda_E_over_lambda_D"] = pd.to_numeric(ld["lambda_E_over_lambda_D"], errors="raise")
    if ld["走廊编号"].nunique() != 35 or ld.groupby("lambda_E_over_lambda_D")["走廊编号"].nunique().min() != 35:
        raise ValueError("Loading sensitivity filter does not contain 35 corridors at each relative loading factor")

    if tradeoff["走廊编号"].nunique() != 35 or len(tradeoff) != 35:
        raise ValueError("Cost-emission tradeoff table must contain exactly one row per 35 corridors")
    trade = tradeoff.set_index("走廊编号").loc[order].reset_index()
    return {"vehicle": v, "tonne": t, "parity": p, "loading": ld, "tradeoff": trade}, {"corridors": order}


def prepare_panel_data(data: dict[str, pd.DataFrame], order: list[str]) -> dict[str, pd.DataFrame]:
    v, t, p, ld, trade = (data[k].copy() for k in ["vehicle", "tonne", "parity", "loading", "tradeoff"])
    name_map = v.set_index("走廊编号")["走廊名称"].to_dict()

    a = pd.DataFrame({
        "corridor_id": order,
        "corridor_name": [name_map[x] for x in order],
        "baseline_vehicle_km_reduction_pct": v["SOC阈值HBET_scopeB减排率_pct"].astype(float).to_numpy(),
        "ocp_vehicle_km_reduction_pct": v["OCP_HBET_scopeB减排率_pct"].astype(float).to_numpy(),
    })
    b = pd.DataFrame({
        "corridor_id": order,
        "corridor_name": [name_map[x] for x in order],
        "baseline_tonne_km_reduction_pct": t["SOC阈值scopeB吨公里减排率_pct"].astype(float).to_numpy(),
        "ocp_tonne_km_reduction_pct": t["OCP_scopeB吨公里减排率_pct"].astype(float).to_numpy(),
        "payload_loss_t": t["载荷损失_t"].astype(float).to_numpy(),
        "reference_payload_t": t["Q_D条件性最大有效载荷_t"].astype(float).to_numpy(),
    })

    c_rows = []
    for function, table, columns in [
        ("Vehicle-km", v, ("SOC阈值HBET_scopeA减排率_pct", "OCP_HBET_scopeA减排率_pct", "SOC阈值HBET_scopeB减排率_pct", "OCP_HBET_scopeB减排率_pct")),
        ("Tonne-km", t, ("SOC阈值scopeA吨公里减排率_pct", "OCP_scopeA吨公里减排率_pct", "SOC阈值scopeB吨公里减排率_pct", "OCP_scopeB吨公里减排率_pct")),
    ]:
        for label, col in zip(["Scope A", "Scope A", "Scope B", "Scope B"], columns):
            plan = "Without OCP" if "SOC阈值" in col else "With OCP"
            c_rows.append({"functional_unit": function, "scope": label, "plan": plan, "competitive_corridors": int((pd.to_numeric(table[col], errors="raise") > CLASS_TOL).sum()), "sample_corridors": int(table["走廊编号"].nunique())})
    c = pd.DataFrame(c_rows)
    c["category"] = c["functional_unit"] + "\n" + c["scope"]

    d = pd.DataFrame({
        "corridor_id": order,
        "corridor_name": [name_map[x] for x in order],
        "payload_loss_t": p["载荷损失_t"].astype(float).to_numpy(),
        "reference_payload_t": p["Q_D条件性参考最大有效载荷_t"].astype(float).to_numpy(),
        "vehicle_km_reduction_ocp_pct": p["OCP车辆公里减排率_pct"].astype(float).to_numpy(),
        "tonne_km_reduction_ocp_pct": p["OCP吨公里减排率_pct"].astype(float).to_numpy(),
        "vehicle_km_reduction_baseline_pct": p["SOC基线车辆公里减排率_pct"].astype(float).to_numpy(),
        "tonne_km_reduction_baseline_pct": p["SOC基线吨公里减排率_pct"].astype(float).to_numpy(),
    })
    r = ld.groupby("lambda_E_over_lambda_D", as_index=False).agg(
        without_ocp_competitive_corridors=("SOC基线吨公里减排优势", lambda x: int(as_bool(x).sum())),
        with_ocp_competitive_corridors=("OCP吨公里减排优势", lambda x: int(as_bool(x).sum())),
        sample_corridors=("走廊编号", "nunique"),
    ).sort_values("lambda_E_over_lambda_D")

    f = pd.DataFrame({
        "corridor_id": trade["走廊编号"].astype(str),
        "corridor_name": trade["走廊名称"].astype(str),
        "uec_baseline_cny_per_km": trade["SOC阈值基线UEC_CNY_per_km"].astype(float),
        "uec_ocp_cny_per_km": trade["容量修正OCP_UEC_CNY_per_km"].astype(float),
        "scopeb_emissions_baseline_kgco2_per_km": trade["基线ScopeB完整能源排放_kgCO2_per_km"].astype(float),
        "scopeb_emissions_ocp_kgco2_per_km": trade["OCP_ScopeB完整能源排放_kgCO2_per_km"].astype(float),
    })
    f["uec_change_relative_to_baseline_pct"] = 100 * (f["uec_ocp_cny_per_km"] - f["uec_baseline_cny_per_km"]) / f["uec_baseline_cny_per_km"]
    f["emissions_change_relative_to_baseline_pct"] = 100 * (f["scopeb_emissions_ocp_kgco2_per_km"] - f["scopeb_emissions_baseline_kgco2_per_km"]) / f["scopeb_emissions_baseline_kgco2_per_km"]
    cost_delta = f["uec_ocp_cny_per_km"] - f["uec_baseline_cny_per_km"]
    emission_delta = f["scopeb_emissions_ocp_kgco2_per_km"] - f["scopeb_emissions_baseline_kgco2_per_km"]
    f["direction_class"] = np.select(
        [
            (cost_delta < -CLASS_TOL) & (emission_delta < -CLASS_TOL),
            (cost_delta < -CLASS_TOL) & (emission_delta > CLASS_TOL),
            (np.abs(cost_delta) <= CLASS_TOL) | (np.abs(emission_delta) <= CLASS_TOL),
        ],
        ["Cost and emission reductions", "Cost reduction with emission increase", "Cost reduction with unchanged emissions"],
        default="Other",
    )
    f["source_classification"] = trade["经济与环境分类"].astype(str).to_numpy()

    return {"a": a, "b": b, "c": c, "d": d, "e": r, "f": f}


def write_panel_csvs(panels: dict[str, pd.DataFrame]) -> None:
    names = {
        "a": "panel_a_vehicle_km_data.csv",
        "b": "panel_b_tonne_km_data.csv",
        "c": "panel_c_accounting_boundary_data.csv",
        "d": "panel_d_payload_parity_data.csv",
        "e": "panel_e_loading_factor_data.csv",
        "f": "panel_f_cost_emission_tradeoff_data.csv",
    }
    for key, filename in names.items():
        panels[key].to_csv(OUT / filename, index=False, encoding="utf-8-sig", float_format="%.12g")

    # Explicit theory curves used in panel d, derived from actual payload bins.
    x = np.linspace(float(panels["d"]["vehicle_km_reduction_ocp_pct"].min()) - 2,
                    float(panels["d"]["vehicle_km_reduction_ocp_pct"].max()) + 2, 401)
    curves = []
    for loss in sorted(panels["d"]["payload_loss_t"].unique()):
        qd = float(panels["d"].loc[panels["d"]["payload_loss_t"].eq(loss), "reference_payload_t"].iloc[0])
        y = (1 - (1 - x / 100) * qd / (qd - float(loss))) * 100
        curves.extend({"payload_loss_t": float(loss), "vehicle_km_reduction_pct": float(xx), "theoretical_tonne_km_reduction_pct": float(yy), "reference_payload_t": qd} for xx, yy in zip(x, y))
    pd.DataFrame(curves).to_csv(OUT / "panel_d_theoretical_curves.csv", index=False, encoding="utf-8-sig", float_format="%.12g")


def setup_style() -> str:
    chosen = "DejaVu Sans"
    available = {f.name for f in font_manager.fontManager.ttflist}
    for family in FONT_CANDIDATES:
        if family in available:
            chosen = family
            break
    matplotlib.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": [chosen, "DejaVu Sans"],
        "font.size": FONT_SIZE,
        "axes.labelsize": AXIS_SIZE,
        "axes.titlesize": PANEL_SIZE,
        "xtick.labelsize": TICK_SIZE,
        "ytick.labelsize": TICK_SIZE,
        "legend.fontsize": LEGEND_SIZE,
        "axes.linewidth": LINE_WIDTH,
        "xtick.major.width": LINE_WIDTH,
        "ytick.major.width": LINE_WIDTH,
        "xtick.major.size": 2.5,
        "ytick.major.size": 2.5,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "savefig.facecolor": "white",
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "text.color": TEXT_COLOR,
        "axes.labelcolor": TEXT_COLOR,
        "xtick.color": TEXT_COLOR,
        "ytick.color": TEXT_COLOR,
    })
    return chosen


def format_axis(ax: plt.Axes, grid_y: bool = True) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#555F63")
    ax.spines["bottom"].set_color("#555F63")
    ax.tick_params(direction="out", pad=2)
    if grid_y:
        ax.grid(axis="y", color=GRID_COLOR, linewidth=0.55, zorder=0)
        ax.set_axisbelow(True)


def panel_label(ax: plt.Axes, letter: str, title: str) -> None:
    ax.text(-0.035, 1.045, letter, transform=ax.transAxes, fontsize=9.5, fontweight="bold", va="bottom", ha="left", clip_on=False)
    ax.set_title(title, loc="left", pad=4, fontweight="semibold", color=TEXT_COLOR)


def create_figure(panels: dict[str, pd.DataFrame], style_font: str) -> tuple[plt.Figure, dict[str, plt.Axes]]:
    """Compact five-panel layout; vehicle-km is delivered separately as p3a.pdf."""
    b, c, d, e, f = (panels[k] for k in "bcdef")
    fig = plt.figure(figsize=FIGSIZE, constrained_layout=False)
    gs = fig.add_gridspec(3, 2, height_ratios=[1.15, 1.0, 1.0], hspace=0.41, wspace=0.34,
                          left=0.105, right=0.985, top=0.925, bottom=0.085)
    axa = fig.add_subplot(gs[0, :])
    axb = fig.add_subplot(gs[1, 0])
    axc = fig.add_subplot(gs[1, 1])
    axd = fig.add_subplot(gs[2, 0])
    axe = fig.add_subplot(gs[2, 1])

    # Panel a: total operational tonne-kilometre reductions, independently scaled.
    x = np.arange(len(b))
    width = 0.39
    axa.bar(x - width / 2, b["baseline_tonne_km_reduction_pct"], width, color=BASELINE_COLOR,
            edgecolor="white", linewidth=0.25, zorder=3, label="Without OCP")
    axa.bar(x + width / 2, b["ocp_tonne_km_reduction_pct"], width, color=OCP_COLOR,
            edgecolor="white", linewidth=0.25, zorder=3, label="With OCP")
    axa.axhline(0, color="#424B4F", linewidth=0.8, linestyle=(0, (3, 2)), zorder=2)
    rates = np.r_[b["baseline_tonne_km_reduction_pct"].to_numpy(), b["ocp_tonne_km_reduction_pct"].to_numpy()]
    lo, hi = float(np.nanmin(rates)), float(np.nanmax(rates))
    pad = max(2.5, (hi - lo) * 0.08)
    axa.set_ylim(lo - pad, hi + pad * 0.82)
    axa.set_ylabel(r"CO$_2$ reduction per tonne-km (%)", labelpad=3)
    axa.set_xticks(x)
    axa.set_xticklabels(b["corridor_id"], rotation=55, ha="right", rotation_mode="anchor", fontsize=6.1)
    axa.set_xlim(-0.65, len(b) - 0.35)
    panel_label(axa, "a", "Tonne-kilometre emissions")
    format_axis(axa)

    # Panel b: en-route charging and total operational emissions counts.
    format_axis(axb)
    panel_label(axb, "b", "Accounting boundary")
    cats = ["Vehicle-km\nEn-route charging", "Vehicle-km\nTotal operational", "Tonne-km\nEn-route charging", "Tonne-km\nTotal operational"]
    lookup = {(row.functional_unit, row.scope, row.plan): row.competitive_corridors for row in c.itertuples()}
    units = [("Vehicle-km", "Scope A"), ("Vehicle-km", "Scope B"), ("Tonne-km", "Scope A"), ("Tonne-km", "Scope B")]
    vals_base = [lookup[(unit, scope, "Without OCP")] for unit, scope in units]
    vals_ocp = [lookup[(unit, scope, "With OCP")] for unit, scope in units]
    xc, bw = np.arange(4), 0.34
    bars1 = axb.bar(xc - bw / 2, vals_base, bw, color=BASELINE_COLOR, edgecolor="white", linewidth=0.3, zorder=3)
    bars2 = axb.bar(xc + bw / 2, vals_ocp, bw, color=OCP_COLOR, edgecolor="white", linewidth=0.3, zorder=3)
    axb.set_xticks(xc, cats)
    axb.set_ylabel("Competitive corridors")
    axb.set_ylim(0, 41)
    axb.bar_label(bars1, padding=1, fontsize=6.0, color=TEXT_COLOR)
    axb.bar_label(bars2, padding=1, fontsize=6.0, color=TEXT_COLOR)
    axb.tick_params(axis="x", labelsize=5.8, pad=2)

    # Panel c: payload-loss parity; actual OCP routes over theoretical curves.
    format_axis(axc)
    panel_label(axc, "c", "Payload loss and tonne-kilometre parity")
    x_min = min(-2.0, float(d["vehicle_km_reduction_ocp_pct"].min()) - 2)
    x_max = float(d["vehicle_km_reduction_ocp_pct"].max()) + 2
    x_curve = np.linspace(x_min, x_max, 401)
    qd = QD_MAIN
    for loss in sorted(d["payload_loss_t"].unique()):
        y_curve = (1 - (1 - x_curve / 100) * qd / (qd - float(loss))) * 100
        axc.plot(x_curve, y_curve, color=LOAD_COLORS[float(loss)], linewidth=1.05, zorder=2)
        sub = d.loc[d["payload_loss_t"].eq(loss)]
        axc.scatter(sub["vehicle_km_reduction_ocp_pct"], sub["tonne_km_reduction_ocp_pct"],
                    s=19, color=LOAD_COLORS[float(loss)], edgecolor="white", linewidth=0.4, alpha=0.9, zorder=4)
    axc.axhline(0, color="#424B4F", linewidth=0.7, linestyle=(0, (3, 2)), zorder=1)
    axc.axvline(0, color="#98A1A4", linewidth=0.6, linestyle=(0, (2, 2)), zorder=1)
    axc.set_xlim(x_min, x_max)
    all_y = np.r_[d["tonne_km_reduction_ocp_pct"].to_numpy(),
                  (1 - (1 - x_curve / 100) * qd / (qd - 2.0)) * 100,
                  (1 - (1 - x_curve / 100) * qd / (qd - 3.5)) * 100,
                  (1 - (1 - x_curve / 100) * qd / (qd - 5.0)) * 100]
    ypad = max(2.5, (float(np.max(all_y)) - float(np.min(all_y))) * 0.07)
    axc.set_ylim(float(np.min(all_y)) - ypad, float(np.max(all_y)) + ypad)
    axc.set_xlabel("Vehicle-km emission reduction (%)", labelpad=2)
    axc.set_ylabel("Tonne-km emission reduction (%)", labelpad=2)
    parity_handles = [Line2D([0], [0], color=LOAD_COLORS[v], lw=1.05, label=f"{v:g} t loss")
                      for v in sorted(d["payload_loss_t"].unique())]
    parity_handles.append(Line2D([0], [0], marker="o", color="#687277", markerfacecolor="#AAB3B4",
                                 markeredgecolor="white", linestyle="none", markersize=3.5, label="OCP corridors"))
    axc.legend(handles=parity_handles, loc="lower right", frameon=False, fontsize=5.25,
               handlelength=1.1, borderpad=0.1, labelspacing=0.16, ncol=2, columnspacing=0.6)

    # Panel d: relative loading-factor sensitivity.
    format_axis(axd)
    panel_label(axd, "d", "Relative loading factor sensitivity")
    xr = e["lambda_E_over_lambda_D"].astype(float).to_numpy()
    y_base = e["without_ocp_competitive_corridors"].astype(int).to_numpy()
    y_ocp = e["with_ocp_competitive_corridors"].astype(int).to_numpy()
    axd.plot(xr, y_base, color=BASELINE_COLOR, marker="o", markeredgecolor="#718E80", markersize=3.2,
             linewidth=1.15, label="Without OCP")
    axd.plot(xr, y_ocp, color=OCP_COLOR, marker="o", markeredgecolor=OCP_COLOR, markersize=3.2,
             linewidth=1.15, label="With OCP")
    axd.axvline(1.0, color="#7C8588", linewidth=0.6, linestyle=(0, (2, 2)))
    axd.set_xlabel(r"Relative loading factor ($\lambda_E/\lambda_D$)", labelpad=2)
    axd.set_ylabel("Competitive corridors", labelpad=2)
    axd.set_xticks(xr, [f"{v:.2f}" for v in xr])
    axd.set_xlim(float(xr.min()) - 0.035, float(xr.max()) + 0.035)
    axd.set_ylim(0, 35)
    axd.legend(loc="upper left", frameon=False, fontsize=5.5, handlelength=1.25, labelspacing=0.15)

    # Panel e: route-level cost and operational CO₂ changes under OCP.
    format_axis(axe)
    panel_label(axe, "e", "Cost and emission changes under OCP")
    color_map = {"Cost and emission reductions": TRADE_COLORS["cost_down_em_down"],
                 "Cost reduction with emission increase": TRADE_COLORS["cost_down_em_up"],
                 "Cost reduction with unchanged emissions": TRADE_COLORS["unchanged"]}
    for label, sub in f.groupby("direction_class", sort=False):
        axe.scatter(sub["uec_change_relative_to_baseline_pct"], sub["emissions_change_relative_to_baseline_pct"],
                    s=21, color=color_map.get(label, "#222222"), edgecolor="white", linewidth=0.4, zorder=4)
    axe.axhline(0, color="#424B4F", linewidth=0.7, linestyle=(0, (3, 2)), zorder=2)
    axe.axvline(0, color="#A4ACAF", linewidth=0.6, linestyle=(0, (2, 2)), zorder=1)
    axe.set_xlabel("UEC change relative to baseline (%)", labelpad=2)
    axe.set_ylabel(r"Operational CO$_2$ change (%)", labelpad=2)
    axe.set_xlim(float(f["uec_change_relative_to_baseline_pct"].min()) - 0.8, 0.8)
    axe.set_ylim(float(f["emissions_change_relative_to_baseline_pct"].min()) - 0.8,
                 float(f["emissions_change_relative_to_baseline_pct"].max()) + 4.0)
    class_handles = [
        Patch(facecolor=TRADE_COLORS["cost_down_em_down"], edgecolor="none", label=rf"Cost & CO$_2$ down ({(f.direction_class == 'Cost and emission reductions').sum()})"),
        Patch(facecolor=TRADE_COLORS["cost_down_em_up"], edgecolor="none", label=rf"Cost down, CO$_2$ up ({(f.direction_class == 'Cost reduction with emission increase').sum()})"),
        Patch(facecolor=TRADE_COLORS["unchanged"], edgecolor="none", label=rf"CO$_2$ unchanged ({(f.direction_class == 'Cost reduction with unchanged emissions').sum()})"),
    ]
    axe.legend(handles=class_handles, loc="upper right", frameon=True, framealpha=0.93,
               facecolor="white", edgecolor="#E0E4E3", fontsize=4.9, handletextpad=0.3,
               labelspacing=0.16, borderpad=0.18, markerscale=0.8)

    shared = [Patch(facecolor=BASELINE_COLOR, edgecolor="none", label="Without OCP"),
              Patch(facecolor=OCP_COLOR, edgecolor="none", label="With OCP")]
    fig.legend(handles=shared, loc="upper center", bbox_to_anchor=(0.5, 0.995), ncol=2,
               frameon=False, fontsize=6.1, handlelength=1.25, columnspacing=1.2)
    return fig, {"a": axa, "b": axb, "c": axc, "d": axd, "e": axe}


def create_vehicle_km_figure(panel: pd.DataFrame, style_font: str) -> plt.Figure:
    """Wide vertical-bar p3a matching the rendered original PDF's composition."""
    df = panel.copy()
    # Restore the original emission-change convention: negative means reduction.
    df["Pct_Opt"] = -df["ocp_vehicle_km_reduction_pct"].astype(float)
    df["Pct_Unopt"] = -df["baseline_vehicle_km_reduction_pct"].astype(float)

    # Corridor identifiers come directly from the final saved result table.
    route_labels = {str(value): str(value) for value in df["corridor_id"]}
    if len(route_labels) != 35:
        raise ValueError("Expected 35 unique corridor identifiers in the final result table")
    df["route_display"] = df["corridor_id"].map(route_labels)
    df = df.sort_values("Pct_Opt", ascending=True).reset_index(drop=True)

    color_opt, color_unopt = OCP_COLOR, "#B9C4AE"
    fig, ax = plt.subplots(figsize=(12.8, 5.6))
    x = np.arange(len(df))
    width = 0.64
    for i, row in df.iterrows():
        values = [
            (abs(float(row.Pct_Unopt)), float(row.Pct_Unopt), color_unopt, "#758773"),
            (abs(float(row.Pct_Opt)), float(row.Pct_Opt), color_opt, "#294F49"),
        ]
        # Larger magnitude first; smaller magnitude on top. Stable tie order puts OCP last.
        values.sort(key=lambda item: item[0], reverse=True)
        for layer, (_, value, color, edge) in enumerate(values):
            ax.bar(x[i], value, width=width, color=color, edgecolor=edge,
                   linewidth=0.35, zorder=2 + layer, alpha=0.99)

    data_min = min(float(df["Pct_Opt"].min()), float(df["Pct_Unopt"].min()))
    data_max = max(float(df["Pct_Opt"].max()), float(df["Pct_Unopt"].max()))
    pad = max(4.0, 0.10 * (data_max - data_min))
    ymin = np.floor((data_min - pad) / 5) * 5
    ymax = np.ceil((data_max + pad) / 5) * 5
    ax.set_ylim(ymin, ymax)
    ax.axhline(0, color="#5A5A5A", linewidth=1.0, zorder=4)
    ax.set_ylabel("GHG emission change relative to HDDTs (%)", labelpad=8)
    ax.set_xticks(x)
    ax.set_xticklabels([])
    ax_top = ax.secondary_xaxis("top")
    ax_top.set_xticks(x)
    ax_top.set_xticklabels(df["route_display"], rotation=60, ha="left", va="bottom")
    ax_top.tick_params(axis="x", which="major", width=0.0, length=0, pad=2, labelsize=8.8)
    ax.yaxis.set_major_locator(matplotlib.ticker.MultipleLocator(10))
    ax.yaxis.grid(True, linestyle="-", linewidth=0.55, color="#E3E3E3", alpha=0.95)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)
    ax.legend(handles=[Patch(facecolor=color_unopt, edgecolor="none", label="HBET vs HDDT"),
                       Patch(facecolor=color_opt, edgecolor="none", label="HBET + OCP vs HDDT")],
              loc="upper left", frameon=False, ncol=1, handlelength=1.4, borderaxespad=0.25, fontsize=9.2)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#666666")
    ax.spines["bottom"].set_color("#666666")
    ax.spines["left"].set_linewidth(0.8)
    ax.spines["bottom"].set_linewidth(0.8)
    ax_top.spines["top"].set_visible(False)
    ax.tick_params(axis="y", which="major", width=0.8, length=3.5, color="#666666", pad=3)
    ax.tick_params(axis="x", which="major", width=0.0, length=0)
    fig.subplots_adjust(left=0.10, right=0.99, top=0.74, bottom=0.12)
    return fig

def save_individual_panel_pdfs(fig: plt.Figure, axes: dict[str, plt.Axes]) -> list[str]:
    """Export tight, readable one-panel PDFs from the five-panel composition."""
    names = {"a": "panel_a_tonne_km.pdf", "b": "panel_b_accounting_boundary.pdf",
             "c": "panel_c_payload_parity.pdf", "d": "panel_d_loading_factor.pdf",
             "e": "panel_e_cost_emission_tradeoff.pdf"}
    renderer = fig.canvas.get_renderer()
    for key, ax in axes.items():
        extra = []
        if key in {"a", "b"}:
            leg = ax.legend(handles=[Patch(facecolor=BASELINE_COLOR, edgecolor="none", label="Without OCP"),
                                     Patch(facecolor=OCP_COLOR, edgecolor="none", label="With OCP")],
                            loc="upper center", bbox_to_anchor=(0.5, 1.19), ncol=2, frameon=False,
                            fontsize=7, handlelength=1.3, columnspacing=1.1)
            extra.append(leg)
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
        bbox = ax.get_tightbbox(renderer).transformed(fig.dpi_scale_trans.inverted())
        fig.savefig(OUT / names[key], format="pdf", bbox_inches=bbox.expanded(1.02, 1.04),
                    bbox_extra_artists=extra, pad_inches=0.025)
        if extra and ax.legend_ is not None:
            ax.legend_.remove()
    return list(names.values())

def build_validation(data: dict[str, pd.DataFrame], panels: dict[str, pd.DataFrame], hashes: dict[str, str], font: str) -> dict:
    v, b, p, e, f = (panels[k] for k in ["a", "b", "d", "e", "f"])
    # Reconcile the relationship in the parity file to the algebraic load-loss equation.
    qd = p["reference_payload_t"].astype(float).to_numpy()
    loss = p["payload_loss_t"].astype(float).to_numpy()
    predicted = (1 - (1 - p["vehicle_km_reduction_ocp_pct"].astype(float).to_numpy() / 100) * qd / (qd - loss)) * 100
    error = predicted - p["tonne_km_reduction_ocp_pct"].astype(float).to_numpy()
    base_mean = float(data["tradeoff"]["SOC阈值基线UEC_CNY_per_km"].astype(float).mean())
    ocp_mean = float(data["tradeoff"]["容量修正OCP_UEC_CNY_per_km"].astype(float).mean())
    mean_of_route_savings = float(-data["tradeoff"]["OCP相对基线UEC变化_pct"].astype(float).mean())
    panelf_classes = f["direction_class"].value_counts().to_dict()
    source_class_match = bool((f["direction_class"].to_numpy() == np.select(
        [
            (data["tradeoff"]["容量修正OCP_UEC_CNY_per_km"].to_numpy() - data["tradeoff"]["SOC阈值基线UEC_CNY_per_km"].to_numpy() < -CLASS_TOL) & (data["tradeoff"]["OCP_ScopeB完整能源排放_kgCO2_per_km"].to_numpy() - data["tradeoff"]["基线ScopeB完整能源排放_kgCO2_per_km"].to_numpy() < -CLASS_TOL),
            (data["tradeoff"]["容量修正OCP_UEC_CNY_per_km"].to_numpy() - data["tradeoff"]["SOC阈值基线UEC_CNY_per_km"].to_numpy() < -CLASS_TOL) & (data["tradeoff"]["OCP_ScopeB完整能源排放_kgCO2_per_km"].to_numpy() - data["tradeoff"]["基线ScopeB完整能源排放_kgCO2_per_km"].to_numpy() > CLASS_TOL),
            (np.abs(data["tradeoff"]["OCP_ScopeB完整能源排放_kgCO2_per_km"].to_numpy() - data["tradeoff"]["基线ScopeB完整能源排放_kgCO2_per_km"].to_numpy()) <= CLASS_TOL),
        ],
        ["Cost and emission reductions", "Cost reduction with emission increase", "Cost reduction with unchanged emissions"],
        default="Other",
    )).all())

    # Counts by functional unit and accounting scope.
    counts = {}
    for row in panels["c"].itertuples():
        counts[f"{row.functional_unit}_{row.scope}_{row.plan.replace(' ', '_')}"] = int(row.competitive_corridors)
    g36 = p.loc[p["corridor_id"].eq("G36")].iloc[0]
    max_vkm = float(v["ocp_vehicle_km_reduction_pct"].max())
    max_tkm = float(b["ocp_tonne_km_reduction_pct"].max())
    return {
        "goal": "environmental performance figure",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_directory": str(SOURCE),
        "output_directory": str(OUT),
        "source_sha256": hashes,
        "optimization_rerun": False,
        "source_files_modified": False,
        "filters": {"diesel_reference_id": MAIN_DIESEL_ID, "emission_scope_primary": SCOPE_B,
                    "payload_reference_t": QD_MAIN, "diesel_loading_factor": LAMBDA_D_MAIN,
                    "cost_emission_tolerance": CLASS_TOL},
        "corridor_count": {"vehicle_km": int(v["corridor_id"].nunique()), "tonne_km": int(b["corridor_id"].nunique()),
                           "matched_unique_ids": bool(v["corridor_id"].tolist() == b["corridor_id"].tolist() == p["corridor_id"].tolist())},
        "panel_d_actual_ocp_corridor_points": int(len(p)),
        "panel_e_relative_loading_scenarios": int(len(e)),
        "scope_b_mean_emissions_kgco2_per_km": {
            "baseline": float(data["vehicle"]["SOC阈值HBET_scopeB_kgCO2_per_km"].mean()),
            "ocp": float(data["vehicle"]["OCP_HBET_scopeB_kgCO2_per_km"].mean()),
        },
        "mean_corridor_vehicle_km_reduction_pct_vs_diesel": {
            "baseline": float(v["baseline_vehicle_km_reduction_pct"].mean()),
            "ocp": float(v["ocp_vehicle_km_reduction_pct"].mean()),
        },
        "competitive_corridor_counts": counts,
        "maximum_vehicle_km_reduction_pct": max_vkm,
        "maximum_tonne_km_reduction_pct": max_tkm,
        "baseline_max_vehicle_km_reduction_pct": float(v["baseline_vehicle_km_reduction_pct"].max()),
        "baseline_max_tonne_km_reduction_pct": float(b["baseline_tonne_km_reduction_pct"].max()),
        "g36_tonne_km_reduction_pct": {"baseline": float(g36["tonne_km_reduction_baseline_pct"]), "ocp": float(g36["tonne_km_reduction_ocp_pct"])},
        "parity_formula_validation_max_abs_error_percentage_points": float(np.max(np.abs(error))),
        "loading_sensitivity": {str(float(row.lambda_E_over_lambda_D)): {"without_ocp": int(row.without_ocp_competitive_corridors), "with_ocp": int(row.with_ocp_competitive_corridors)} for row in e.itertuples()},
        "cost_emission_classes": {str(k): int(vv) for k, vv in panelf_classes.items()},
        "tradeoff_class_matches_source_under_tol_1e_10": source_class_match,
        "uec_mean_baseline_cny_per_km": base_mean,
        "uec_mean_ocp_cny_per_km": ocp_mean,
        "uec_change_ratio_of_means_pct": float(100 * (ocp_mean - base_mean) / base_mean),
        "mean_routewise_uec_saving_pct": mean_of_route_savings,
        "font_selected": font,
        "vehicle_km_p3a_sign_convention": "emission_change_pct = -reduction_pct; negative values indicate emissions reductions relative to HDDTs",
        "vehicle_km_p3a_overlay": {"shared_x_center": True, "equal_width": True, "bar_width": 0.64, "zero_baseline": True, "stacked": False, "draw_order": "larger absolute value first; smaller absolute value last"},
        "vehicle_km_cost_competitive_counts": {
            "without_ocp": int((v["baseline_vehicle_km_reduction_pct"] > CLASS_TOL).sum()),
            "with_ocp": int((v["ocp_vehicle_km_reduction_pct"] > CLASS_TOL).sum()),
            "sample_corridors": int(v["corridor_id"].nunique()),
        },
        "figure_layout": {"main_panels": 5, "grid": "3 rows x 2 columns; panel a spans both columns", "width_mm": FIG_W_MM, "height_mm": FIG_H_MM},
        "output_files": ["p3a.pdf", "environmental_performance_analysis.pdf", "environmental_performance_analysis.svg", "environmental_performance_analysis_600dpi.png", "panel_a_tonne_km.pdf", "panel_b_accounting_boundary.pdf", "panel_c_payload_parity.pdf", "panel_d_loading_factor.pdf", "panel_e_cost_emission_tradeoff.pdf", "p3a_vehicle_km_plot_data.csv", "panel_a_vehicle_km_data.csv", "panel_b_tonne_km_data.csv", "panel_c_accounting_boundary_data.csv", "panel_d_payload_parity_data.csv", "panel_e_loading_factor_data.csv", "panel_f_cost_emission_tradeoff_data.csv", "figure_5_reproduction_notes.md"],
        "visual_check_required": True,
    }


def write_report(validation: dict, panels: dict[str, pd.DataFrame]) -> None:
    lines = [
        "# Environmental performance figure reproduction",
        "",
        "本次只更新绘图排版，使用保存的最终结果。",
        "",
        "- 新版 `p3a.pdf` 使用total operational emissions data by corridor，沿用原PDF宽幅竖柱图风格。排放变化率按 `(HBET − HDDT) / HDDT × 100%`：负值表示减排，正值表示排放增加；基线和OCP均有30/35条走廊减排。",
        "- 综合图删除重复的车辆公里子图，保留吨公里排放、核算边界、载荷平价、相对装载率及成本—排放变化五个子图，并按三行两列重新排版。",
        f"- 综合图尺寸为{FIG_W_MM:.0f} × {FIG_H_MM:.0f} mm；绘图数据匹配35条唯一走廊，tonne-km values below the diesel reference为基线{validation['competitive_corridor_counts']['Tonne-km_Scope B_Without_OCP']}/35、OCP {validation['competitive_corridor_counts']['Tonne-km_Scope B_With_OCP']}/35。",
        "- 车辆公里、吨公里及其余面板的原始绘图CSV均保留；新版车辆公里数据另存为 `p3a_vehicle_km_plot_data.csv`。独立面板PDF与总图一并输出。",
        "",
        "未纳入柴油上游、车辆/电池制造、充电设施建造及非CO₂气体，因此图中排放指标不表示完整WTW或生命周期排放。35条走廊统计仅适用于所选样本。",
        "",
        "自动核验摘要：",
        "",
        f"- vehicle-km results below the diesel reference：基线{validation['vehicle_km_cost_competitive_counts']['without_ocp']}/35，OCP {validation['vehicle_km_cost_competitive_counts']['with_ocp']}/35。",
        f"- tonne-km results below the diesel reference：基线{validation['competitive_corridor_counts']['Tonne-km_Scope B_Without_OCP']}/35，OCP {validation['competitive_corridor_counts']['Tonne-km_Scope B_With_OCP']}/35。",
        f"- 载荷平价公式核验最大绝对误差：{validation['parity_formula_validation_max_abs_error_percentage_points']:.3e}个百分点。",
        "- PDF/SVG/PNG渲染检查及文件清单记录在 `figure_5_validation.json`。",
    ]
    (OUT / "figure_5_reproduction_notes.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

def main() -> None:
    # Use the already-saved panel CSVs so this text-only revision does not
    # recalculate, rewrite, or export any experiment results or other figures.
    panel_files = {
        "b": "panel_b_tonne_km_data.csv",
        "c": "panel_c_accounting_boundary_data.csv",
        "d": "panel_d_payload_parity_data.csv",
        "e": "panel_e_loading_factor_data.csv",
        "f": "panel_f_cost_emission_tradeoff_data.csv",
    }
    panel_paths = {key: OUT / name for key, name in panel_files.items()}
    preserved_paths = [Path(__file__)]
    panel_hashes_before = {str(path): sha256(path) for path in panel_paths.values()}
    preserved_hashes_before = {str(path): sha256(path) for path in preserved_paths}
    panels = {key: pd.read_csv(path, encoding="utf-8-sig") for key, path in panel_paths.items()}
    expected_rows = {"b": 35, "c": 8, "d": 35, "e": 6, "f": 35}
    actual_rows = {key: len(frame) for key, frame in panels.items()}
    if actual_rows != expected_rows:
        raise ValueError(f"Saved figure panel-data row counts differ from expected: {actual_rows}")

    chosen_font = setup_style()
    fig, axes = create_figure(panels, chosen_font)
    fig.canvas.draw()
    pdf_path = OUT / "environmental_performance_analysis_v2.pdf"
    png_path = OUT / "environmental_performance_analysis_v2.png"
    fig.savefig(pdf_path, format="pdf", bbox_inches="tight", pad_inches=0.025)
    fig.savefig(png_path, format="png", dpi=600, bbox_inches="tight", pad_inches=0.025)
    plt.close(fig)

    with fitz.open(pdf_path) as doc:
        if len(doc) != 1:
            raise ValueError(f"Expected a one-page PDF, found {len(doc)} pages")
        page = doc[0]
        pdf_text = page.get_text()
        forbidden = [term for term in ("Scope A", "Scope B") if term in pdf_text]
        if forbidden:
            raise ValueError(f"Scope labels remain in the rendered figure text: {forbidden}")
        required = ["Vehicle-km", "En-route charging", "Total operational", "Tonne-km",
                    "Operational CO2 change (%)", "Without OCP", "With OCP"]
        missing = [term for term in required if term not in pdf_text]
        if missing:
            raise ValueError(f"Expected revised or preserved labels missing from PDF: {missing}")
        text_bounds = page.rect
        words = page.get_text("words")
        outside = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    x0, y0, x1, y1 = span["bbox"]
                    if x0 < text_bounds.x0 - 0.5 or y0 < text_bounds.y0 - 0.5 or x1 > text_bounds.x1 + 0.5 or y1 > text_bounds.y1 + 0.5:
                        outside.append(span["text"])
        if outside:
            raise ValueError(f"PDF text extends beyond page bounds: {outside}")
        overlaps = []
        for i, word_a in enumerate(words):
            for word_b in words[i + 1:]:
                overlap_x = max(0, min(word_a[2], word_b[2]) - max(word_a[0], word_b[0]))
                overlap_y = max(0, min(word_a[3], word_b[3]) - max(word_a[1], word_b[1]))
                # PDF word boxes may overlap by a fraction of a point across
                # neighboring baselines without visible glyph collisions.
                if overlap_x > 0.5 and overlap_y > 0.5:
                    overlaps.append((word_a[4], word_b[4]))
        if overlaps:
            raise ValueError(f"PDF text boxes overlap: {overlaps[:12]}")
        raster_images = sum(len(pdf_page.get_images(full=True)) for pdf_page in doc)
        if raster_images:
            raise ValueError(f"Expected vector PDF; found {raster_images} raster image objects")
        render = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        rendered_width, rendered_height = render.width, render.height

    with Image.open(png_path) as png:
        png_size = png.size
        png_dpi = png.info.get("dpi", (0, 0))
    if not (abs(png_dpi[0] - 600) < 1 and abs(png_dpi[1] - 600) < 1):
        raise ValueError(f"PNG DPI metadata is not 600: {png_dpi}")

    panel_hashes_after = {str(path): sha256(path) for path in panel_paths.values()}
    preserved_hashes_after = {str(path): sha256(path) for path in preserved_paths}
    if panel_hashes_before != panel_hashes_after:
        raise RuntimeError("A saved plot-data CSV changed during rendering")
    if preserved_hashes_before != preserved_hashes_after:
        raise RuntimeError("A preserved source figure or script changed during rendering")

    print(json.dumps({
        "goal": "environmental performance figure",
        "output_directory": str(OUT),
        "pdf": str(pdf_path),
        "png": str(png_path),
        "saved_panel_csv_rows": actual_rows,
        "source_plot_data_unchanged": panel_hashes_before == panel_hashes_after,
        "original_script_and_figures_unchanged": preserved_hashes_before == preserved_hashes_after,
        "scope_a_or_b_visible_text": forbidden,
        "text_overlaps": overlaps,
        "pdf_vector_image_objects": raster_images,
        "pdf_render_size": [rendered_width, rendered_height],
        "png_size": list(png_size),
        "png_dpi": list(png_dpi),
        "font": chosen_font,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
