"""Audit the original Figure 5 inputs and render a current, independent copy.

The script reads saved Goal 13/14/15 CSV results only. It does not run any
vehicle or optimization model and never writes to source directories.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D


ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = Path(__file__).resolve().parent
P5_DIR = ROOT / "py" / "UECstation" / "h2" / "p5"
P2B_FILE = P5_DIR / "p2b.csv"
ORIGINAL_H2_FILE = P5_DIR / "uec_final_result.csv"
ORIGINAL_PLOT_SCRIPT = P5_DIR / "p5.py"
ORIGINAL_PDF = P5_DIR / "figure5_optionA_compact_output" / "p5.pdf"
G13_FILE = ROOT / "py" / "UECstation" / "reviewer3_comment1_full35_capacity" / "results" / "35走廊完整经济性对照表_中文列名.csv"
G14_FILE = ROOT / "revision" / "goal_14" / "Fig5灰氢绿氢逐走廊成本核查.csv"
G15_FILE = ROOT / "revision" / "goal_15" / "supplement" / "hydrogen_comparison_latest_ocp.csv"
REVISED_PLOT_DATA_FILE = P5_DIR / "figure5_revised_output" / "Figure5_revised_data.csv"
PROGRESS_FILE = OUTPUT_DIR / "goal_17_progress.json"

FIGURE_WIDTH = 3.54
FIGURE_HEIGHT = 5.55
DPI = 600
FONT_FAMILY = "sans-serif"
FONT_FALLBACKS = ["Arial", "Helvetica", "DejaVu Sans"]
COLORS = {
    "HDDT": "#6E6E6E",
    "HBET": "#5AA6D1",
    "HBET+OCP": "#264B96",
    "Green HFCT": "#2E8B57",
    "Grey HFCT": "#C65D3A",
}
MARKERS = {
    "HDDT": "o",
    "HBET": "X",
    "HBET+OCP": "P",
    "Green HFCT": "D",
    "Grey HFCT": "s",
}
SERIES_ORDER = ["HDDT", "HBET+OCP", "HBET", "Grey HFCT", "Green HFCT"]
SERIES_OFFSETS = {
    "HDDT": -0.16,
    "HBET+OCP": -0.08,
    "HBET": 0.00,
    "Grey HFCT": 0.08,
    "Green HFCT": 0.16,
}


def update_progress(stage: str, completed: list[str], pending: list[str], **extra):
    record = {
        "goal": "Goal 17: hydrogen comparison plot audit",
        "status": "in_progress",
        "stage": stage,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "completed": completed,
        "pending": pending,
        "source_files_read_only": True,
        "experiments_rerun": False,
        "source_outputs_modified": False,
    }
    record.update(extra)
    temporary = PROGRESS_FILE.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(PROGRESS_FILE)


def csv_read(path: Path) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def corridor_key(value) -> str | None:
    match = re.search(r"(?i)(g\d+)", str(value))
    return match.group(1).lower() if match else None


def check_route_table(df: pd.DataFrame, column: str, label: str, expected_rows: int = 35):
    if column not in df.columns:
        raise KeyError(f"{label}: missing route ID column {column!r}")
    result = df.copy()
    result["_key"] = result[column].map(corridor_key)
    if len(result) != expected_rows or result["_key"].isna().any() or result["_key"].duplicated().any():
        raise ValueError(f"{label}: expected {expected_rows} unique valid corridor IDs")
    return result


def check_scenario_table(df: pd.DataFrame, route_col: str, scenario_col: str, value_col: str, scenarios: set[str], label: str):
    if not {route_col, scenario_col, value_col}.issubset(df.columns):
        missing = sorted({route_col, scenario_col, value_col} - set(df.columns))
        raise KeyError(f"{label}: missing columns {missing}")
    result = df.copy()
    result["_key"] = result[route_col].map(corridor_key)
    if result["_key"].isna().any():
        raise ValueError(f"{label}: one or more route IDs could not be parsed")
    if set(result[scenario_col].astype(str)) != scenarios:
        raise ValueError(f"{label}: unexpected scenario labels {sorted(result[scenario_col].astype(str).unique())}")
    if result.duplicated(["_key", scenario_col]).any():
        raise ValueError(f"{label}: duplicate route/scenario rows")
    counts = result.groupby("_key")[scenario_col].nunique()
    if len(counts) != 35 or not (counts == len(scenarios)).all():
        raise ValueError(f"{label}: expected each of 35 corridors to have all scenarios")
    pivot = result.pivot(index="_key", columns=scenario_col, values=value_col).reset_index()
    return result, pivot


def numeric_complete(df: pd.DataFrame, cols: list[str], label: str):
    for col in cols:
        df[col] = pd.to_numeric(df[col], errors="raise")
        if not np.isfinite(df[col].to_numpy(dtype=float)).all():
            raise ValueError(f"{label}: non-finite values in {col}")


def load_and_validate_data():
    p2b = check_route_table(csv_read(P2B_FILE), "Route_ID", "original p2b.csv")
    h2_raw, h2_pivot = check_scenario_table(
        csv_read(ORIGINAL_H2_FILE), "route_name", "scenario", "UEC_yuan_per_km",
        {"H2_grey", "H2_green"}, "original hydrogen results",
    )
    g13 = check_route_table(csv_read(G13_FILE), "走廊编号", "Goal 13 corrected results")
    g14, g14_pivot = check_scenario_table(
        csv_read(G14_FILE), "走廊名称", "情景", "UEC_CNY每km", {"灰氢", "绿氢"}, "Goal 14 hydrogen audit",
    )
    g15, g15_pivot = check_scenario_table(
        csv_read(G15_FILE), "走廊名称", "情景", "氢车UEC_CNY每km", {"灰氢", "绿氢"}, "Goal 15 latest OCP comparison",
    )

    g13_fields = [
        "路线名称", "里程_km", "原论文柴油车UEC_元每km",
        "新终端SOC匹配基线UEC_元每km", "容量约束修正OCP_元每km",
    ]
    g15_fields = ["最新OCP_UEC_CNY每km", "柴油UEC_CNY每km"]
    if not set(g13_fields).issubset(g13.columns):
        raise KeyError(f"Goal 13 table missing fields: {sorted(set(g13_fields) - set(g13.columns))}")
    if not set(g15_fields).issubset(g15.columns):
        raise KeyError(f"Goal 15 comparison missing fields: {sorted(set(g15_fields) - set(g15.columns))}")

    # Repeated OCP/diesel values in the 70-row Goal 15 table must be route-constant.
    route_checks = g15.groupby("_key")
    for col in g15_fields:
        if (route_checks[col].nunique(dropna=False) != 1).any():
            raise ValueError(f"Goal 15 comparison has inconsistent repeated values in {col}")
    g15_route = route_checks.first().reset_index()[["_key", *g15_fields]]

    keys = set(p2b["_key"])
    source_keys = {
        "original hydrogen": set(h2_raw["_key"]),
        "Goal 13": set(g13["_key"]),
        "Goal 14": set(g14["_key"]),
        "Goal 15": set(g15["_key"]),
    }
    for label, other in source_keys.items():
        if other != keys:
            raise ValueError(f"Corridor ID mismatch with {label}: missing={sorted(keys-other)}, extra={sorted(other-keys)}")

    # Translate hydrogen scenario names to the source model's H2_* labels.
    g14_by_route = g14_pivot.rename(columns={"灰氢": "Goal14_Grey_HFCT", "绿氢": "Goal14_Green_HFCT"})
    g15_by_route = g15_pivot.rename(columns={"灰氢": "Goal15_Grey_HFCT", "绿氢": "Goal15_Green_HFCT"})
    merged = p2b[["Route_ID", "_key", "total_dist_km", "UEC_es", "UEC_youhua", "UEC_chaiyou"]].merge(
        g13[["_key", *g13_fields]], on="_key", how="left", validate="one_to_one"
    ).merge(
        h2_pivot.rename(columns={"H2_grey": "Grey_HFCT_UEC_CNY_per_km", "H2_green": "Green_HFCT_UEC_CNY_per_km"}),
        on="_key", how="left", validate="one_to_one"
    ).merge(g14_by_route, on="_key", how="left", validate="one_to_one").merge(
        g15_by_route, on="_key", how="left", validate="one_to_one"
    ).merge(g15_route, on="_key", how="left", validate="one_to_one")

    numeric_cols = [
        "total_dist_km", "UEC_es", "UEC_youhua", "UEC_chaiyou", "里程_km",
        "原论文柴油车UEC_元每km", "新终端SOC匹配基线UEC_元每km", "容量约束修正OCP_元每km",
        "Grey_HFCT_UEC_CNY_per_km", "Green_HFCT_UEC_CNY_per_km",
        "Goal14_Grey_HFCT", "Goal14_Green_HFCT", "Goal15_Grey_HFCT", "Goal15_Green_HFCT",
        "最新OCP_UEC_CNY每km", "柴油UEC_CNY每km",
    ]
    numeric_complete(merged, numeric_cols, "merged figure data")

    if not np.allclose(merged["Grey_HFCT_UEC_CNY_per_km"], merged["Goal14_Grey_HFCT"], rtol=0, atol=1e-10):
        raise ValueError("Grey hydrogen UEC does not match Goal 14 audit")
    if not np.allclose(merged["Green_HFCT_UEC_CNY_per_km"], merged["Goal14_Green_HFCT"], rtol=0, atol=1e-10):
        raise ValueError("Green hydrogen UEC does not match Goal 14 audit")
    if not np.allclose(merged["Grey_HFCT_UEC_CNY_per_km"], merged["Goal15_Grey_HFCT"], rtol=0, atol=1e-10):
        raise ValueError("Grey hydrogen UEC does not match Goal 15 preferred comparison")
    if not np.allclose(merged["Green_HFCT_UEC_CNY_per_km"], merged["Goal15_Green_HFCT"], rtol=0, atol=1e-10):
        raise ValueError("Green hydrogen UEC does not match Goal 15 preferred comparison")
    if not np.allclose(merged["最新OCP_UEC_CNY每km"], merged["容量约束修正OCP_元每km"], rtol=0, atol=1e-10):
        raise ValueError("Goal 15 OCP differs from the Goal 13 corrected OCP result")
    if not np.allclose(merged["柴油UEC_CNY每km"], merged["原论文柴油车UEC_元每km"], rtol=0, atol=1e-10):
        raise ValueError("Goal 15 diesel baseline differs from Goal 13")

    # If the earlier revised figure data are present, verify their five plotted
    # series against the current keyed values. These remain read-only inputs.
    revised_checks = {"available": REVISED_PLOT_DATA_FILE.is_file()}
    if REVISED_PLOT_DATA_FILE.is_file():
        revised = check_route_table(csv_read(REVISED_PLOT_DATA_FILE), "Route", "previous revised plot data")
        if set(revised["_key"]) != keys:
            raise ValueError("Previously revised plot has mismatched route IDs")
        merged = merged.merge(revised[["_key", "HBET", "HBET+OCP", "HDDT", "Grey HFCT", "Green HFCT"]], on="_key", validate="one_to_one")
        revised_checks.update({
            "HBET_matches_latest_baseline": bool(np.allclose(merged["HBET"], merged["新终端SOC匹配基线UEC_元每km"], rtol=0, atol=1e-10)),
            "OCP_matches_latest_corrected": bool(np.allclose(merged["HBET+OCP"], merged["容量约束修正OCP_元每km"], rtol=0, atol=1e-10)),
            "HDDT_matches_latest_diesel": bool(np.allclose(merged["HDDT"], merged["原论文柴油车UEC_元每km"], rtol=0, atol=1e-10)),
            "Grey_matches_raw_hydrogen": bool(np.allclose(merged["Grey HFCT"], merged["Grey_HFCT_UEC_CNY_per_km"], rtol=0, atol=1e-10)),
            "Green_matches_raw_hydrogen": bool(np.allclose(merged["Green HFCT"], merged["Green_HFCT_UEC_CNY_per_km"], rtol=0, atol=1e-10)),
        })

    merged = merged.sort_values("原论文柴油车UEC_元每km", kind="mergesort").reset_index(drop=True)
    merged["绘图排序"] = np.arange(1, len(merged) + 1)
    merged["走廊编号"] = merged["_key"].str.upper()
    merged["路线图标签"] = merged["Route_ID"].astype(str).str.replace(r"(?i)^g", "G", regex=True)
    merged["HBET_without_OCP_UEC_CNY_per_km"] = merged["新终端SOC匹配基线UEC_元每km"]
    merged["HBET_with_OCP_UEC_CNY_per_km"] = merged["容量约束修正OCP_元每km"]
    merged["HDDT_UEC_CNY_per_km"] = merged["原论文柴油车UEC_元每km"]
    merged["OCP_minus_baseline_CNY_per_km"] = merged["HBET_with_OCP_UEC_CNY_per_km"] - merged["HBET_without_OCP_UEC_CNY_per_km"]
    merged["OCP_saving_vs_baseline_percent"] = (merged["HBET_without_OCP_UEC_CNY_per_km"] - merged["HBET_with_OCP_UEC_CNY_per_km"]) / merged["HBET_without_OCP_UEC_CNY_per_km"] * 100
    merged["Grey_HFCT_minus_OCP_CNY_per_km"] = merged["Grey_HFCT_UEC_CNY_per_km"] - merged["HBET_with_OCP_UEC_CNY_per_km"]
    merged["Green_HFCT_minus_OCP_CNY_per_km"] = merged["Green_HFCT_UEC_CNY_per_km"] - merged["HBET_with_OCP_UEC_CNY_per_km"]
    merged["Grey_HFCT_minus_HDDT_CNY_per_km"] = merged["Grey_HFCT_UEC_CNY_per_km"] - merged["HDDT_UEC_CNY_per_km"]
    merged["Green_HFCT_minus_HDDT_CNY_per_km"] = merged["Green_HFCT_UEC_CNY_per_km"] - merged["HDDT_UEC_CNY_per_km"]
    return merged, revised_checks, {"p2b": p2b, "h2": h2_raw, "g13": g13, "g14": g14, "g15": g15}


def make_summary(data: pd.DataFrame):
    series = {
        "HDDT": "HDDT_UEC_CNY_per_km",
        "HBET_without_OCP": "HBET_without_OCP_UEC_CNY_per_km",
        "HBET_with_OCP": "HBET_with_OCP_UEC_CNY_per_km",
        "Grey_HFCT": "Grey_HFCT_UEC_CNY_per_km",
        "Green_HFCT": "Green_HFCT_UEC_CNY_per_km",
    }
    means = {label: float(data[col].mean()) for label, col in series.items()}
    below_baseline = int((data[series["HBET_without_OCP"]] < data[series["HDDT"]]).sum())
    below_ocp = int((data[series["HBET_with_OCP"]] < data[series["HDDT"]]).sum())
    grey_gap = data["Grey_HFCT_minus_OCP_CNY_per_km"]
    green_gap = data["Green_HFCT_minus_OCP_CNY_per_km"]
    grey_diesel = data["Grey_HFCT_minus_HDDT_CNY_per_km"]
    green_diesel = data["Green_HFCT_minus_HDDT_CNY_per_km"]
    summary = {
        "route_count": int(len(data)),
        "means_CNY_per_km": means,
        "competitive_routes_below_diesel": {"HBET_without_OCP": below_baseline, "HBET_with_OCP": below_ocp},
        "OCP_mean_reduction_vs_baseline_CNY_per_km": float(means["HBET_without_OCP"] - means["HBET_with_OCP"]),
        "OCP_mean_reduction_vs_baseline_percent": float((means["HBET_without_OCP"] - means["HBET_with_OCP"]) / means["HBET_without_OCP"] * 100),
        "OCP_mean_advantage_vs_grey_CNY_per_km": float(grey_gap.mean()),
        "OCP_mean_reduction_vs_grey_percent": float(grey_gap.mean() / means["Grey_HFCT"] * 100),
        "OCP_mean_advantage_vs_green_CNY_per_km": float(green_gap.mean()),
        "OCP_mean_reduction_vs_green_percent": float(green_gap.mean() / means["Green_HFCT"] * 100),
        "OCP_cost_lower_than_both_HFCT_routes": int(((grey_gap > 0) & (green_gap > 0)).sum()),
        "grey_HFCT_above_diesel_routes": int((grey_diesel > 0).sum()),
        "green_HFCT_above_diesel_routes": int((green_diesel > 0).sum()),
        "grey_minus_OCP_range_CNY_per_km": {"mean": float(grey_gap.mean()), "min": float(grey_gap.min()), "max": float(grey_gap.max())},
        "green_minus_OCP_range_CNY_per_km": {"mean": float(green_gap.mean()), "min": float(green_gap.min()), "max": float(green_gap.max())},
        "grey_minus_diesel_mean_CNY_per_km": float(grey_diesel.mean()),
        "green_minus_diesel_mean_CNY_per_km": float(green_diesel.mean()),
    }
    return summary


def build_validation(data, tables, revised_checks, summary):
    old = tables["p2b"].merge(
        tables["h2"].pivot(index="_key", columns="scenario", values="UEC_yuan_per_km").reset_index(),
        on="_key", validate="one_to_one",
    )
    old_by_key = old.set_index("_key").loc[data["_key"].tolist()]
    old_means = {
        "HDDT": float(old["UEC_chaiyou"].mean()),
        "HBET_using_original_UEC_es": float(old["UEC_es"].mean()),
        "HBET_OCP_using_original_UEC_youhua": float(old["UEC_youhua"].mean()),
        "Grey_HFCT": float(old["H2_grey"].mean()),
        "Green_HFCT": float(old["H2_green"].mean()),
    }
    new_means = summary["means_CNY_per_km"]
    checks = {
        "source_rows_and_unique_keys_35": all(len(tables[k]) == 35 and tables[k]["_key"].nunique() == 35 for k in ["p2b", "g13"]),
        "hydrogen_source_rows_70_35_corridors": len(tables["h2"]) == 70 and tables["h2"]["_key"].nunique() == 35,
        "Goal14_hydrogen_matches_original_raw": bool(np.allclose(data["Grey_HFCT_UEC_CNY_per_km"], data["Goal14_Grey_HFCT"], rtol=0, atol=1e-10) and np.allclose(data["Green_HFCT_UEC_CNY_per_km"], data["Goal14_Green_HFCT"], rtol=0, atol=1e-10)),
        "Goal15_hydrogen_matches_original_raw": bool(np.allclose(data["Grey_HFCT_UEC_CNY_per_km"], data["Goal15_Grey_HFCT"], rtol=0, atol=1e-10) and np.allclose(data["Green_HFCT_UEC_CNY_per_km"], data["Goal15_Green_HFCT"], rtol=0, atol=1e-10)),
        "Goal15_corrected_OCP_matches_Goal13": bool(np.allclose(data["最新OCP_UEC_CNY每km"], data["HBET_with_OCP_UEC_CNY_per_km"], rtol=0, atol=1e-10)),
        "Goal15_diesel_matches_Goal13": bool(np.allclose(data["柴油UEC_CNY每km"], data["HDDT_UEC_CNY_per_km"], rtol=0, atol=1e-10)),
        "previous_revised_plot_matches_all_five_series": bool(revised_checks.get("available") and all(revised_checks.get(k, False) for k in ["HBET_matches_latest_baseline", "OCP_matches_latest_corrected", "HDDT_matches_latest_diesel", "Grey_matches_raw_hydrogen", "Green_matches_raw_hydrogen"])),
        "baseline_mean_approximately_2_930": abs(new_means["HBET_without_OCP"] - 2.930) < 0.001,
        "corrected_ocp_mean_approximately_2_648": abs(new_means["HBET_with_OCP"] - 2.648) < 0.001,
        "diesel_mean_approximately_2_615": abs(new_means["HDDT"] - 2.615) < 0.001,
        "grey_mean_approximately_4_316": abs(new_means["Grey_HFCT"] - 4.316) < 0.001,
        "green_mean_approximately_5_497": abs(new_means["Green_HFCT"] - 5.497) < 0.001,
        "economic_routes_increase_1_to_18": summary["competitive_routes_below_diesel"]["HBET_without_OCP"] == 1 and summary["competitive_routes_below_diesel"]["HBET_with_OCP"] == 18,
        "OCP_below_both_hydrogen_paths_on_all_35": summary["OCP_cost_lower_than_both_HFCT_routes"] == 35,
        "both_hydrogen_paths_above_diesel_on_all_35": summary["grey_HFCT_above_diesel_routes"] == 35 and summary["green_HFCT_above_diesel_routes"] == 35,
    }
    return {
        "goal": "Goal 17 hydrogen comparison plot data consistency audit",
        "status": "pass" if all(checks.values()) else "fail",
        "checks": checks,
        "original_p5_means_CNY_per_km": old_means,
        "latest_means_CNY_per_km": new_means,
        "original_vs_latest_max_abs_difference_CNY_per_km": {
            "HBET_UEC_es_vs_latest_SOC_threshold_baseline": float(np.max(np.abs(old_by_key["UEC_es"].to_numpy() - data["HBET_without_OCP_UEC_CNY_per_km"].to_numpy()))),
            "original_UEC_youhua_vs_latest_corrected_OCP": float(np.max(np.abs(old_by_key["UEC_youhua"].to_numpy() - data["HBET_with_OCP_UEC_CNY_per_km"].to_numpy()))),
        },
        "summary": summary,
        "evidence_files": {label: str(path) for label, path in {
            "original_pdf": ORIGINAL_PDF,
            "original_script": ORIGINAL_PLOT_SCRIPT,
            "original_p2b": P2B_FILE,
            "original_hydrogen_results": ORIGINAL_H2_FILE,
            "goal13_latest_corrected_results": G13_FILE,
            "goal14_hydrogen_audit": G14_FILE,
            "goal15_preferred_hydrogen_comparison": G15_FILE,
            "previous_revised_plot_data": REVISED_PLOT_DATA_FILE,
        }.items()},
        "source_files_read_only": True,
        "optimization_rerun": False,
    }


def save_plot_data(data: pd.DataFrame):
    columns = [
        "绘图排序", "走廊编号", "路线图标签", "路线名称", "里程_km",
        "HDDT_UEC_CNY_per_km", "HBET_without_OCP_UEC_CNY_per_km", "HBET_with_OCP_UEC_CNY_per_km",
        "Grey_HFCT_UEC_CNY_per_km", "Green_HFCT_UEC_CNY_per_km",
        "原图_UEC_es_HBET", "原图_UEC_youhua_OCP", "原图_UEC_chaiyou_HDDT",
        "OCP_minus_baseline_CNY_per_km", "OCP_saving_vs_baseline_percent",
        "Grey_HFCT_minus_OCP_CNY_per_km", "Green_HFCT_minus_OCP_CNY_per_km",
        "Grey_HFCT_minus_HDDT_CNY_per_km", "Green_HFCT_minus_HDDT_CNY_per_km",
    ]
    export = data.copy().rename(columns={
        "UEC_es": "原图_UEC_es_HBET",
        "UEC_youhua": "原图_UEC_youhua_OCP",
        "UEC_chaiyou": "原图_UEC_chaiyou_HDDT",
        "路线名称": "Goal13路线名称",
    })
    export["路线名称"] = export["Goal13路线名称"]
    export["里程_km"] = export["里程_km"]
    export["原图_UEC_es_HBET"] = export["原图_UEC_es_HBET"]
    export["原图_UEC_youhua_OCP"] = export["原图_UEC_youhua_OCP"]
    export["原图_UEC_chaiyou_HDDT"] = export["原图_UEC_chaiyou_HDDT"]
    export[columns].to_csv(OUTPUT_DIR / "hydrogen_comparison_plot_data.csv", index=False, encoding="utf-8-sig")


def set_journal_style():
    plt.rcParams.update({
        "font.family": FONT_FAMILY,
        "font.sans-serif": FONT_FALLBACKS,
        "font.size": 6.8,
        "axes.labelsize": 7.2,
        "axes.titlesize": 7.5,
        "xtick.labelsize": 6.4,
        "ytick.labelsize": 6.4,
        "legend.fontsize": 6.0,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "axes.linewidth": 0.55,
        "xtick.major.width": 0.55,
        "ytick.major.width": 0.55,
        "xtick.major.size": 2.2,
        "ytick.major.size": 0,
    })


def plot(data: pd.DataFrame):
    set_journal_style()
    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, FIGURE_HEIGHT))
    n = len(data)
    for i in range(n):
        if i % 2 == 0:
            ax.axhspan(i - 0.5, i + 0.5, color="#F6F6F6", zorder=0)
    y = np.arange(n)
    for i, row in data.iterrows():
        values = row[SERIES_ORDER].to_numpy(dtype=float)
        ax.hlines(i, values.min(), values.max(), color="#BEBEBE", linewidth=0.52, zorder=1)
    for series in SERIES_ORDER:
        ax.scatter(
            data[series], y + SERIES_OFFSETS[series], s=16, marker=MARKERS[series],
            color=COLORS[series], edgecolor="white", linewidth=0.38, zorder=3, label=series,
        )
    ax.set_yticks(y)
    ax.set_yticklabels(data["路线图标签"])
    ax.invert_yaxis()
    ax.set_ylim(n - 0.42, -0.42)
    ax.set_xlabel(r"UEC (CNY km$^{-1}$)")
    ax.set_ylabel("")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.grid(axis="x", color="#DDDDDD", linewidth=0.45, alpha=0.85)
    ax.tick_params(axis="y", length=0, pad=1.2)
    ax.tick_params(axis="x", pad=1.2)
    x_min = data[SERIES_ORDER].min().min()
    x_max = data[SERIES_ORDER].max().max()
    ax.set_xlim(x_min - 0.14, x_max + 0.14)

    handles = [
        Line2D([0], [0], marker=MARKERS[s], linestyle="None", markersize=4.5,
               markerfacecolor=COLORS[s], markeredgecolor="white", markeredgewidth=0.45,
               color=COLORS[s], label=s)
        for s in SERIES_ORDER
    ]
    ax.legend(handles=handles, ncol=3, loc="lower left", bbox_to_anchor=(0.0, 0.995),
              frameon=False, columnspacing=0.55, handletextpad=0.28, borderaxespad=0,
              labelspacing=0.20)
    fig.subplots_adjust(left=0.29, right=0.98, bottom=0.07, top=0.955)
    for ext, kwargs in [("pdf", {}), ("svg", {}), ("png", {"dpi": DPI})]:
        fig.savefig(OUTPUT_DIR / f"p5.{ext}", bbox_inches="tight", facecolor="white", pad_inches=0.01, **kwargs)
    plt.close(fig)


def write_report(data, validation):
    s = validation["summary"]
    old = validation["original_p5_means_CNY_per_km"]
    diff = validation["original_vs_latest_max_abs_difference_CNY_per_km"]
    text = f"""# Goal 17：Fig. 5氢能经济性比较图数据一致性核查

## 核查结论

原始 `p5.pdf` 不宜直接作为最新结果图使用。原始绘图程序 `p5.py` 将 `p2b.csv` 的 `UEC_es` 与 `UEC_youhua` 直接作为HBET未优化及OCP系列。按该脚本对35条路线排序并连接原始氢车结果后，原图对应均值为：柴油 {old['HDDT']:.6f}、HBET/UEC_es {old['HBET_using_original_UEC_es']:.6f}、HBET/OCP/UEC_youhua {old['HBET_OCP_using_original_UEC_youhua']:.6f}、灰氢 {old['Grey_HFCT']:.6f}、绿氢 {old['Green_HFCT']:.6f} CNY/km。

最新数据应使用Goal 13容量约束修正35走廊表中的柴油、SOC阈值基线和修正OCP，氢车UEC则使用Goal 15优先对照表并与Goal 14及原始 `uec_final_result.csv` 逐走廊核验。35个唯一走廊编号均成功匹配。新系列均值为柴油 {s['means_CNY_per_km']['HDDT']:.6f}、HBET未优化 {s['means_CNY_per_km']['HBET_without_OCP']:.6f}、HBET with OCP {s['means_CNY_per_km']['HBET_with_OCP']:.6f}、灰氢 {s['means_CNY_per_km']['Grey_HFCT']:.6f}、绿氢 {s['means_CNY_per_km']['Green_HFCT']:.6f} CNY/km。

原始图和最新结果在HBET两系列存在差异。原图的 `UEC_es` 对最新SOC阈值基线最大逐路线差异为 {diff['HBET_UEC_es_vs_latest_SOC_threshold_baseline']:.6f} CNY/km；原图 `UEC_youhua` 对最新容量修正OCP最大差异为 {diff['original_UEC_youhua_vs_latest_corrected_OCP']:.6f} CNY/km。原始柴油列以及灰、绿氢列与最新数据一致。已在Goal 17目录新绘制 `p5.pdf`、`p5.svg` 和600 dpi `p5.png`，原图文件未覆盖。

## 定量结果

- OCP使低于柴油UEC的走廊数量由未优化基线的 **{s['competitive_routes_below_diesel']['HBET_without_OCP']}/35** 增至 **{s['competitive_routes_below_diesel']['HBET_with_OCP']}/35**。
- OCP平均UEC比SOC阈值基线低 **{s['OCP_mean_reduction_vs_baseline_CNY_per_km']:.6f} CNY/km（{s['OCP_mean_reduction_vs_baseline_percent']:.2f}%）**。
- OCP平均UEC比灰氢低 **{s['OCP_mean_advantage_vs_grey_CNY_per_km']:.6f} CNY/km（相对灰氢低{s['OCP_mean_reduction_vs_grey_percent']:.2f}%）**；逐走廊差值范围为{s['grey_minus_OCP_range_CNY_per_km']['min']:.6f}至{s['grey_minus_OCP_range_CNY_per_km']['max']:.6f} CNY/km。
- OCP平均UEC比绿氢低 **{s['OCP_mean_advantage_vs_green_CNY_per_km']:.6f} CNY/km（相对绿氢低{s['OCP_mean_reduction_vs_green_percent']:.2f}%）**；逐走廊差值范围为{s['green_minus_OCP_range_CNY_per_km']['min']:.6f}至{s['green_minus_OCP_range_CNY_per_km']['max']:.6f} CNY/km。
- 修正OCP在 **{s['OCP_cost_lower_than_both_HFCT_routes']}/35** 条走廊上均低于两种HFCT。灰氢和绿氢分别在 **{s['grey_HFCT_above_diesel_routes']}/35**、**{s['green_HFCT_above_diesel_routes']}/35** 条走廊高于柴油UEC；平均高出柴油分别为{s['grey_minus_diesel_mean_CNY_per_km']:.6f}和{s['green_minus_diesel_mean_CNY_per_km']:.6f} CNY/km。

## 数据来源与口径

- 原图：`{ORIGINAL_PDF}`；脚本：`{ORIGINAL_PLOT_SCRIPT}`。脚本按柴油UEC升序排列35条走廊，将原始 `p2b.csv` 的 `UEC_es`、`UEC_youhua`、`UEC_chaiyou` 与 `uec_final_result.csv` 的 `H2_grey`、`H2_green` 按走廊编号连接。
- 最新车辆UEC：`{G13_FILE}`，按唯一走廊编号读取原论文柴油、Goal 13 SOC阈值基线和容量约束修正OCP列。
- 氢能首选比较表：`{G15_FILE}`；独立交叉核查：`{G14_FILE}` 和原始氢车结果 `{ORIGINAL_H2_FILE}`。
- 所有源数据及原图均只读。没有重新运行氢车模型或任何优化实验。

氢车UEC沿用已保存模型的计算口径：Goal 14核查指出UEC按途中购氢量计价，初始车载氢的净消耗成本未计入，氢站建设及运维也未纳入；51/77 CNY/kg的交付链费用是否包含在氢价中无法确认。因此，图中比较反映现有模型价格情景，不代表已计入完整氢能供应链和加氢设施成本的全生命周期比较。

## 输出文件

- `hydrogen_comparison_plot_data.csv`：按走廊编号合并的35行绘图数据，含原图HBET/OCP值供对照。
- `plot_hydrogen_comparison.py`：读取原始与最新CSV、检查唯一键/一致性并生成独立新版图。
- `p5.pdf`、`p5.svg`、`p5.png`：更新图件；PDF/SVG为矢量格式，PNG为600 dpi。
- `goal_17_validation.json`：均值、匹配、差异及研究结论检查结果。
"""
    (OUTPUT_DIR / "goal_17_report_中文.md").write_text(text, encoding="utf-8")


def file_sha256(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    completed = ["Created isolated Goal 17 directory and checkpoint"]
    pending = ["Read and validate source data", "Generate plot data and evidence report", "Render updated figure and inspect exports", "Finalize validation and checkpoint"]
    update_progress("source audit in progress", completed, pending)
    data, revised_checks, tables = load_and_validate_data()
    completed.append("Matched 35 corridors across original, Goal 13, Goal 14, and Goal 15 files by unique corridor ID")
    update_progress("source data matched; summaries pending", completed, pending, route_count=len(data), revised_plot_checks=revised_checks)

    series = {
        "HDDT": "HDDT_UEC_CNY_per_km",
        "HBET": "HBET_without_OCP_UEC_CNY_per_km",
        "HBET+OCP": "HBET_with_OCP_UEC_CNY_per_km",
        "Grey HFCT": "Grey_HFCT_UEC_CNY_per_km",
        "Green HFCT": "Green_HFCT_UEC_CNY_per_km",
    }
    for label, col in series.items():
        data[label] = data[col]
    summary = make_summary(data)
    validation = build_validation(data, tables, revised_checks, summary)
    if validation["status"] != "pass":
        raise RuntimeError("One or more Goal 17 consistency checks failed")
    save_plot_data(data)
    write_report(data, validation)
    (OUTPUT_DIR / "goal_17_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    completed.append("Wrote the 35-route plot CSV, quantification report, and validation JSON")
    update_progress("source comparison validated; rendering figure", completed, pending, summary=summary)

    plot(data)
    outputs = ["goal_17_report_中文.md", "hydrogen_comparison_plot_data.csv", "goal_17_validation.json", "plot_hydrogen_comparison.py", "p5.pdf", "p5.svg", "p5.png"]
    info = []
    for name in outputs:
        path = OUTPUT_DIR / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Missing or empty output: {path}")
        info.append({"file": name, "bytes": path.stat().st_size, "sha256": file_sha256(path)})
    completed.append("Rendered isolated updated PDF/SVG/600 dpi PNG using saved data only")
    update_progress("figure rendered; final visual QA pending", completed, ["Inspect the exported p5 figure", "Finalize validation/checkpoint"], outputs=info, summary=summary, matplotlib_version=matplotlib.__version__)
    print(json.dumps({"output_dir": str(OUTPUT_DIR), "summary": summary, "revised_plot_checks": revised_checks, "outputs": info}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        update_progress("build failed", [], ["Review error and resume Goal 17"], error=repr(exc))
        raise
