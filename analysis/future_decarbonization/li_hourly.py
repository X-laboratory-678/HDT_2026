#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Apply a traceable published provincial electricity-CO2 pathway to Goal 23 schedules.

This is post-processing only: it never runs or modifies an OCP/baseline optimizer.
The undocumented local yuce.csv remains excluded from future formal calculations.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import calendar
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "revision" / "goal_27"
SOURCE = OUT / "reference_data" / "figshare_28953545_v3"
G23 = ROOT / "revision" / "goal_23"
G23S = G23 / "supplement"
G1_EF = ROOT / "revision" / "goal_01" / "verified_emission_factors_2023.csv"
SCENARIOS = {
    "S1": "Published S1 reference/normal development",
    "S2": "Published S2 high load growth",
    "S3": "Published S3 low load growth",
    "S4": "Published S4 high carbon budget (less stringent budget)",
    "S5": "Published S5 low carbon budget (more stringent budget)",
}
YEARS = [2025, 2030, 2035, 2040, 2045, 2050, 2055, 2060]
TARGET_YEARS = [2023, 2030, 2040, 2050, 2060]
ETA = 0.95
HDDT_VKM = 1.018
TIBET_PROXY = 0.2472


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


def write_csv(df: pd.DataFrame, name: str) -> None:
    df.to_csv(OUT / name, index=False, encoding="utf-8-sig")


def canonical_province(name: object) -> str:
    value = str(name).strip()
    return {
        "Tibet": "Xizang", "Xizang": "Xizang",
        "NeiMongol": "Inner Mongolia",
        "NingxiaHui": "Ningxia",
        "XinjiangUygur": "Xinjiang",
    }.get(value, value)


def categorize_scheme(value: object) -> str:
    s = str(value)
    if "OCP" in s or "优化" in s:
        return "OCP"
    if "基线" in s or "threshold" in s.lower():
        return "Baseline"
    raise ValueError(f"Unrecognized Goal23 operation: {value}")


def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def extract_published_factors() -> tuple[pd.DataFrame, dict[str, dict[int, dict[str, float]]], dict[str, dict[int, dict[str, dict]]], dict]:
    """Read five Figshare scenario workbooks and aggregate hourly EF by province-year.

    The workbook unit is tCO2/MWh, numerically identical to kgCO2/kWh.
    Each annual value below is an unweighted arithmetic mean over the actual
    hourly rows stored for that calendar year; this is an explicitly stated annual-representative-factor
    convention, not an energy-weighted re-aggregation of the power system.
    """
    manifest_path = SOURCE / "download_manifest.csv"
    manifest = read_csv(manifest_path)
    manifest_ok = bool(manifest["Match"].astype(str).str.lower().isin(["true"]).all())
    if not manifest_ok:
        raise ValueError("Figshare downloaded-file MD5 manifest has at least one mismatch")

    records: list[dict] = []
    lookups: dict[str, dict[int, dict[str, float]]] = {}
    quality_lookups: dict[str, dict[int, dict[str, dict]]] = {}
    source_checks: dict[str, dict] = {}
    scenario_means_by_year: dict[str, dict[int, dict[str, float]]] = {}
    expected_provinces: set[str] | None = None
    for scenario, description in SCENARIOS.items():
        workbook_path = SOURCE / f"CEF data for Scenario {scenario}.xlsx"
        workbook_md5 = md5(workbook_path)
        workbook = load_workbook(workbook_path, read_only=True, data_only=True)
        if [int(x) for x in workbook.sheetnames] != YEARS:
            raise ValueError(f"Unexpected year sheets in {workbook_path.name}: {workbook.sheetnames}")
        scenario_means_by_year[scenario] = {}
        quality_lookups[scenario] = {}
        sheet_checks = {}
        for year in YEARS:
            sheet = workbook[str(year)]
            iterator = sheet.iter_rows(values_only=True)
            header = list(next(iterator))
            if header[0] != "Time" or "Mainland China" not in header:
                raise ValueError(f"Unexpected header in {scenario}-{year}")
            province_cols = {canonical_province(name): i for i, name in enumerate(header)
                             if name not in ("Time", "Mainland China")}
            province_names = set(province_cols)
            if len(province_cols) != 31:
                raise ValueError(f"Expected 31 province columns, got {len(province_cols)}")
            if expected_provinces is None:
                expected_provinces = province_names
            elif province_names != expected_provinces:
                raise ValueError("Province columns differ across scenario sheets")
            rows = list(iterator)
            expected_hours = 8784 if calendar.isleap(year) else 8760
            if len(rows) != expected_hours:
                raise ValueError(f"Expected {expected_hours} calendar-hour rows in {scenario}-{year}, got {len(rows)}")
            matrix = np.asarray(rows, dtype=float)
            if not np.isfinite(matrix[:, 0]).all() or np.isinf(matrix).any():
                raise ValueError(f"Invalid time index or infinite values found in {scenario}-{year}")
            provincial_matrix = matrix[:, list(province_cols.values())]
            if np.nanmin(provincial_matrix) < -1e-12:
                raise ValueError(f"Negative provincial EF found in {scenario}-{year}")
            means: dict[str, float] = {}
            quality_lookups[scenario][year] = {}
            for province, col in province_cols.items():
                series = matrix[:, col]
                valid = series[np.isfinite(series)]
                if len(valid) == 0:
                    raise ValueError(f"No non-missing EF values in {scenario}-{year}-{province}")
                missing_hours = int(len(series) - len(valid))
                mean = float(valid.mean())
                observed_min = float(valid.min())
                observed_max = float(valid.max())
                # Bounds assume each missing hourly value lies within the observed
                # hourly range of the same province/scenario/year. No value is imputed.
                mean_lower = float((valid.sum() + missing_hours * observed_min) / len(series))
                mean_upper = float((valid.sum() + missing_hours * observed_max) / len(series))
                means[province] = mean
                quality_lookups[scenario][year][province] = {
                    "mean": mean, "lower": mean_lower, "upper": mean_upper,
                    "valid_hours": int(len(valid)), "missing_hours": missing_hours,
                    "total_hours": int(len(series)),
                    "observed_min": observed_min, "observed_max": observed_max,
                }
                records.append({
                    "省份": province, "年份": year, "路径/情景": scenario,
                    "情景说明": description,
                    "小时因子年算术均值_kgCO2_per_kWh": mean,
                    "小时因子标准差_kgCO2_per_kWh": float(series.std(ddof=1)),
                    "小时因子最小值_kgCO2_per_kWh": float(series.min()),
                    "小时因子最大值_kgCO2_per_kWh": float(series.max()),
                    "小时数": len(rows), "有效小时数": int(len(valid)), "缺失小时数": missing_hours,
                    "缺失值边界假设年均下界_kgCO2_per_kWh": mean_lower,
                    "缺失值边界假设年均上界_kgCO2_per_kWh": mean_upper,
                    "聚合方式": f"unweighted arithmetic mean of {len(valid)} available hourly CEF rows; no imputation",
                    "源单位": "tCO2/MWh (= kgCO2/kWh)",
                    "来源文件": workbook_path.relative_to(ROOT).as_posix(),
                    "来源文件MD5": workbook_md5,
                    "来源DOI": "10.6084/m9.figshare.28953545.v3",
                })
            scenario_means_by_year[scenario][year] = means
            china_col = header.index("Mainland China")
            sheet_checks[str(year)] = {
                "rows": len(rows),
                "mainland_arithmetic_mean_tCO2_per_MWh": float(matrix[:, china_col].mean()),
                "missing_province_hour_cells": int(np.isnan(provincial_matrix).sum()),
                "province_missing_hours": {p: q["missing_hours"] for p, q in quality_lookups[scenario][year].items() if q["missing_hours"]},
            }
        workbook.close()
        source_checks[scenario] = {
            "workbook": workbook_path.name,
            "md5": workbook_md5,
            "year_sheets": sheet_checks,
        }
    return pd.DataFrame(records), scenario_means_by_year, quality_lookups, {
        "download_manifest_all_md5_match": manifest_ok,
        "scenario_workbooks": source_checks,
        "province_count": len(expected_provinces or []),
        "years": YEARS,
        "unit_conversion": "1 tCO2/MWh = 1 kgCO2/kWh",
        "annual_aggregation": "unweighted arithmetic mean among available actual calendar-hour rows in each sheet, with no imputation; 8760 non-leap and 8784 leap-year rows where complete",
        "article_vs_workbook_row_count_note": "Paper Data Records text says 8760 hours/year, but 2040 and 2060 workbook sheets contain 8784 rows, consistent with leap years; workbook rows retained as published.",
    }


def main() -> None:
    factors, factor_lookup, factor_quality, extract_checks = extract_published_factors()
    write_csv(factors[factors["缺失小时数"].gt(0)].copy(), "future_factor_data_quality.csv")
    missing_factor_rows = int(factors["缺失小时数"].gt(0).sum())
    missing_factor_cells = int(factors["缺失小时数"].sum())
    max_missing_hours = int(factors["缺失小时数"].max())
    old_pathways = read_csv(OUT / "provincial_emission_pathways.csv")
    if "来源DOI" in old_pathways.columns:
        old_pathways = old_pathways[old_pathways["来源DOI"].astype(str).ne("10.6084/m9.figshare.28953545.v3")]
    published_records = factors.to_dict("records")
    all_pathways = pd.concat([old_pathways, pd.DataFrame(published_records)], ignore_index=True, sort=False)
    write_csv(all_pathways, "provincial_emission_pathways.csv")

    source_audit_path = OUT / "historical_decarbonization_source_audit.csv"
    source_audit = read_csv(source_audit_path)
    audit_title = "High temporal and spatial resolution projected electricity carbon emission factors of China from 2025-2060"
    audit_row = {
        "证据对象": audit_title,
        "证据类型": "independent published future pathway and open dataset",
        "状态": "verified as independent source; not verified as yuce.csv origin",
        "定位": "Li et al. 2026, Scientific Data 13, 926, pp. 1-7 and 13; Figshare DOI 10.6084/m9.figshare.28953545.v3; local verified download: " + str(SOURCE),
        "可确认内容": "Yaowang Li et al. (2026), DOI 10.1038/s41597-026-07272-6; five provincial hourly CEF scenario files S1-S5, unit tCO2/MWh; download MD5s match Figshare API records. S1 reference; S2/S3 load growth; S4/S5 high/low carbon budget.",
        "不可确认内容": "This dataset is not evidence of the origin of local yuce.csv. Several late-year Gansu/Xinjiang hourly cells are blank; those values were not imputed. Future means use available rows and range bounds are retained.",
        "作用": "Used only as an independently sourced conditional future pathway for Scope B post-processing; no MILP rerun or local source-data modification.",
    }
    if "证据对象" not in source_audit.columns:
        raise ValueError("Unexpected historical source audit schema")
    source_audit = source_audit[~source_audit["证据对象"].astype(str).eq(audit_title)]
    source_audit = pd.concat([source_audit, pd.DataFrame([{c: audit_row.get(c, np.nan) for c in source_audit.columns}])], ignore_index=True)
    write_csv(source_audit, "historical_decarbonization_source_audit.csv")

    province_ledger = read_csv(G23 / "corridor_province_grid_emissions.csv")
    province_ledger["_op"] = province_ledger["运行方案"].map(categorize_scheme)
    initial = read_csv(G23S / "initial_battery_energy_accounting.csv")
    initial["_op"] = initial["运行方案"].map(categorize_scheme)
    tkm = read_csv(G23S / "harmonized_tonne_km_emissions.csv")
    tkm = tkm[tkm["柴油基准ID"].eq("ICCT_2024_46_49t")].drop_duplicates("走廊编号")
    vkm = read_csv(G23S / "harmonized_vehicle_km_emissions.csv")
    vkm = vkm[vkm["柴油基准ID"].eq("ICCT_2024_46_49t")].drop_duplicates("走廊编号")
    current = read_csv(OUT / "corridor_future_emissions.csv")
    current = current[current["年份"].eq(2023)].copy()
    current["_op"] = current["运行方案"].map(categorize_scheme)
    if len(current) != 70:
        raise ValueError(f"Expected 70 validated 2023 Scope B rows, found {len(current)}")

    official = read_csv(G1_EF)
    ef_2023 = {canonical_province(r["province_en"]): float(r["verified_2023_kgCO2_per_kWh"])
               for _, r in official.iterrows()}
    ef_2023["Xizang"] = TIBET_PROXY

    # Independently rebuild the 2023 result and make sure the published factor update
    # starts from the already-validated Goal23 schedule and energy inventory.
    current_by_key = current.set_index(["走廊编号", "_op"])
    scopeb_2023_residual = 0.0
    for route in province_ledger["走廊编号"].unique():
        for op in ("Baseline", "OCP"):
            ledger_rows = province_ledger[(province_ledger["走廊编号"].eq(route)) & (province_ledger["_op"].eq(op))]
            origin_rows = initial[(initial["走廊编号"].eq(route)) & (initial["_op"].eq(op))]
            scope_a = sum(float(r["电池侧充电量_kWh"]) / float(r["充电效率"]) * ef_2023[canonical_province(r["省份"])]
                          for _, r in ledger_rows.iterrows())
            origin = origin_rows.iloc[0]
            scope_b_origin = float(origin["初始净消耗等效网侧电量_kWh"]) * ef_2023[canonical_province(origin["路线起点省份"])]
            calc = scope_a + scope_b_origin
            saved = float(current_by_key.loc[(route, op), "单程排放_kgCO2"])
            scopeb_2023_residual = max(scopeb_2023_residual, abs(calc - saved))
    if not np.isfinite(scopeb_2023_residual) or scopeb_2023_residual > 1e-6:
        raise ValueError(f"2023 Scope B reconstruction mismatch: {scopeb_2023_residual}")

    meta_tkm = tkm.set_index("走廊编号")
    meta_vkm = vkm.set_index("走廊编号")
    future_rows: list[dict] = []
    schedule_energy_residual = 0.0
    route_scopeb_2023_recon: dict[tuple[str, str], float] = {}
    for scenario, years in factor_lookup.items():
        for year, province_factors in years.items():
            for route in sorted(province_ledger["走廊编号"].unique(), key=lambda x: int(re.search(r"\d+", str(x)).group())):
                for op in ("Baseline", "OCP"):
                    p = province_ledger[(province_ledger["走廊编号"].eq(route)) & (province_ledger["_op"].eq(op))]
                    inv = initial[(initial["走廊编号"].eq(route)) & (initial["_op"].eq(op))]
                    if p.empty or len(inv) != 1:
                        raise ValueError(f"Missing route/province or initial energy rows: {route}/{op}")
                    route_charge = 0.0
                    route_charge_lower = 0.0
                    route_charge_upper = 0.0
                    used_missing: dict[str, int] = {}
                    for _, pr in p.iterrows():
                        province = canonical_province(pr["省份"])
                        factor = province_factors[province]
                        quality = factor_quality[scenario][year][province]
                        battery_q = float(pr["电池侧充电量_kWh"])
                        eta = float(pr["充电效率"])
                        grid_q = battery_q / eta
                        saved_grid_q = float(pr["估算电网购电量_kWh"])
                        schedule_energy_residual = max(schedule_energy_residual, abs(grid_q - saved_grid_q))
                        route_charge += grid_q * factor
                        route_charge_lower += grid_q * quality["lower"]
                        route_charge_upper += grid_q * quality["upper"]
                        if quality["missing_hours"]:
                            used_missing[province] = quality["missing_hours"]
                    ir = inv.iloc[0]
                    origin = canonical_province(ir["路线起点省份"])
                    net_inventory_grid_kwh = float(ir["初始净消耗等效网侧电量_kWh"])
                    origin_emissions = net_inventory_grid_kwh * province_factors[origin]
                    origin_quality = factor_quality[scenario][year][origin]
                    origin_emissions_lower = net_inventory_grid_kwh * origin_quality["lower"]
                    origin_emissions_upper = net_inventory_grid_kwh * origin_quality["upper"]
                    total = route_charge + origin_emissions
                    total_lower = route_charge_lower + origin_emissions_lower
                    total_upper = route_charge_upper + origin_emissions_upper
                    distance = float(ir["距离_km"])
                    vkm_intensity = total / distance
                    tm = meta_tkm.loc[route]
                    if isinstance(tm, pd.DataFrame):
                        tm = tm.iloc[0]
                    actual_hbet_load = float(tm["HBET条件性实际货重_t"])
                    tkm_intensity = total / (actual_hbet_load * distance)
                    diesel_tkm = float(tm["柴油ScopeA_B吨公里排放_kgCO2_per_tkm"])
                    ocp_change = np.nan
                    future_rows.append({
                        "走廊编号": route, "走廊名称": str(meta_vkm.loc[route, "走廊名称"]),
                        "运行方案": "SOC-threshold baseline" if op == "Baseline" else "capacity-corrected OCP",
                        "年份": year, "路径情景": f"{scenario}: {SCENARIOS[scenario]}",
                        "距离_km": distance, "柴油基准_kgCO2_per_km": HDDT_VKM,
                        "单程排放_kgCO2": total, "ScopeA途中购电排放_kgCO2": route_charge,
                        "ScopeB初始库存净消耗排放_kgCO2": origin_emissions,
                        "单程ScopeB排放下界_缺失因子观测范围假设_kgCO2": total_lower,
                        "单程ScopeB排放上界_缺失因子观测范围假设_kgCO2": total_upper,
                        "车辆公里排放_kgCO2_per_km": vkm_intensity,
                        "吨公里排放_kgCO2_per_tkm": tkm_intensity,
                        "车辆公里排放下界_kgCO2_per_km": total_lower / distance,
                        "车辆公里排放上界_kgCO2_per_km": total_upper / distance,
                        "吨公里排放下界_kgCO2_per_tkm": total_lower / (actual_hbet_load * distance),
                        "吨公里排放上界_kgCO2_per_tkm": total_upper / (actual_hbet_load * distance),
                        "车辆公里减排率_pct": (1.0 - vkm_intensity / HDDT_VKM) * 100.0,
                        "吨公里减排率_pct": (1.0 - tkm_intensity / diesel_tkm) * 100.0,
                        "OCP相较SOC基线排放变化_pct": ocp_change,
                        "ScopeB明细独立重算差_kgCO2": np.nan,
                        "计算状态": "published_pathway_point_estimate_with_missing_hourly_factor_rows" if used_missing or origin_quality["missing_hours"] else "published_pathway_postprocess_complete_factor_rows",
                        "缺失小时因子省份": ";".join(sorted(set(used_missing) | ({origin} if origin_quality["missing_hours"] else set()))),
                        "缺失省份有效小时数范围": ";".join(f"{prv}:{factor_quality[scenario][year][prv]['valid_hours']}/{factor_quality[scenario][year][prv]['total_hours']}" for prv in sorted(set(used_missing) | ({origin} if origin_quality["missing_hours"] else set()))) if (used_missing or origin_quality["missing_hours"]) else "",
                        "路径来源": "Li et al. 2026 Figshare S1-S5; available-hour annual arithmetic mean; missing values not imputed",
                        "因子情景": scenario, "终端货运质量_t": actual_hbet_load,
                    })
                    if year == 2025:
                        route_scopeb_2023_recon[(route, op)] = total

    future = pd.DataFrame(future_rows)
    # Add within-year OCP-vs-baseline route change after both strategies are present.
    future_key = ["走廊编号", "年份", "因子情景"]
    totals = future.pivot(index=future_key, columns="运行方案", values="单程排放_kgCO2")
    change = ((totals["capacity-corrected OCP"] / totals["SOC-threshold baseline"] - 1.0) * 100.0).rename("_ocp_change")
    future = future.merge(change.reset_index(), on=future_key, validate="many_to_one")
    future["OCP相较SOC基线排放变化_pct"] = future["_ocp_change"]
    future.drop(columns=["_ocp_change"], inplace=True)

    # Keep 2023 exact Goal23 results, and replace annual placeholders with the
    # five published, discrete scenario pathways (2025 onward; no yearly interpolation).
    current_for_parity = current.copy()
    current_output = current.drop(columns=["_op"], errors="ignore")
    future_out = pd.concat([current_output, future], ignore_index=True, sort=False)
    write_csv(future_out, "corridor_future_emissions.csv")

    # Check the source workbook’s S1 national 2030 mean against the article’s rounded
    # text value (about 0.3576 tCO2/MWh); this is a source extraction check only.
    s1_2030_mainland = float(pd.read_excel(SOURCE / "CEF data for Scenario S1.xlsx", sheet_name="2030", usecols=["Mainland China"])["Mainland China"].mean())

    # Parity is reported at observed/source sample years only. A parity year is
    # called persistent only if all later sampled values remain at or below HDDT.
    parity_rows: list[dict] = []
    years_evaluated = [2023] + YEARS
    for scenario in ["Observed 2023"] + list(SCENARIOS):
        for route in sorted(vkm["走廊编号"].unique(), key=lambda x: int(re.search(r"\d+", str(x)).group())):
            for op in ("Baseline", "OCP"):
                if scenario == "Observed 2023":
                    selected = current_for_parity[(current_for_parity["走廊编号"].eq(route)) & (current_for_parity["_op"].eq(op))]
                    r23 = selected.iloc[0]
                    values = {"vehicle-km": float(r23["车辆公里排放_kgCO2_per_km"]),
                              "tonne-km": float(r23["吨公里排放_kgCO2_per_tkm"])}
                    series_values = {unit: [value] for unit, value in values.items()}
                    series_lower = {unit: [value] for unit, value in values.items()}
                    series_upper = {unit: [value] for unit, value in values.items()}
                    missing_sample_count = 0
                    sampled_years = [2023]
                else:
                    subset = future[(future["走廊编号"].eq(route)) & (future["因子情景"].eq(scenario)) &
                                    (future["运行方案"].map(categorize_scheme).eq(op))].sort_values("年份")
                    r23 = current[(current["走廊编号"].eq(route)) & (current["运行方案"].map(categorize_scheme).eq(op))].iloc[0]
                    series_values = {
                        "vehicle-km": [float(r23["车辆公里排放_kgCO2_per_km"])] + subset["车辆公里排放_kgCO2_per_km"].astype(float).tolist(),
                        "tonne-km": [float(r23["吨公里排放_kgCO2_per_tkm"])] + subset["吨公里排放_kgCO2_per_tkm"].astype(float).tolist(),
                    }
                    series_lower = {
                        "vehicle-km": [float(r23["车辆公里排放_kgCO2_per_km"])] + subset["车辆公里排放下界_kgCO2_per_km"].astype(float).tolist(),
                        "tonne-km": [float(r23["吨公里排放_kgCO2_per_tkm"])] + subset["吨公里排放下界_kgCO2_per_tkm"].astype(float).tolist(),
                    }
                    series_upper = {
                        "vehicle-km": [float(r23["车辆公里排放_kgCO2_per_km"])] + subset["车辆公里排放上界_kgCO2_per_km"].astype(float).tolist(),
                        "tonne-km": [float(r23["吨公里排放_kgCO2_per_tkm"])] + subset["吨公里排放上界_kgCO2_per_tkm"].astype(float).tolist(),
                    }
                    missing_sample_count = int(subset["缺失小时因子省份"].fillna("").ne("").sum())
                    sampled_years = years_evaluated
                for unit, values in series_values.items():
                    benchmark = HDDT_VKM if unit == "vehicle-km" else float(meta_tkm.loc[route, "柴油ScopeA_B吨公里排放_kgCO2_per_tkm"])
                    flags = [val <= benchmark + 1e-12 for val in values]
                    interval_ambiguous = any(lo <= benchmark + 1e-12 and hi > benchmark + 1e-12
                                             for lo, hi in zip(series_lower[unit], series_upper[unit]))
                    first_persistent = None
                    for i, passed in enumerate(flags):
                        if passed and all(flags[i:]):
                            first_persistent = sampled_years[i]
                            break
                    any_pass = any(flags)
                    status = ("already_competitive_2023" if first_persistent == 2023 else
                              "2023_not_competitive_future_not_assessed" if scenario == "Observed 2023" else
                              "persistent_at_sampled_years" if first_persistent is not None else
                              "temporary_or_reversal" if any_pass else "not_reached_by_2060_sample")
                    first_any = next((sampled_years[i] for i, f in enumerate(flags) if f), None)
                    robust_flags = [val <= benchmark + 1e-12 for val in series_upper[unit]]
                    first_robust = None
                    for i, passed in enumerate(robust_flags):
                        if passed and all(robust_flags[i:]):
                            first_robust = sampled_years[i]
                            break
                    if scenario == "Observed 2023":
                        robust_status = "2023 status only; future not assessed"
                    elif first_robust is not None:
                        robust_status = "persistent parity robust to missing-factor range"
                    elif first_persistent is not None:
                        robust_status = "point-estimate parity; not robustly resolved by missing-factor range"
                    elif interval_ambiguous:
                        robust_status = "parity classification ambiguous at one or more samples due to missing-factor range"
                    else:
                        robust_status = "no robust persistent parity in sampled years"
                    parity_rows.append({
                        "走廊编号": route,
                        "运行方案": "SOC-threshold baseline" if op == "Baseline" else "capacity-corrected OCP",
                        "功能单位": unit,
                        "路径情景": scenario,
                        "柴油排放基准": benchmark,
                        "首次平价评价年份_离散样点": first_any,
                        "首次持续平价评价年份_离散样点": first_persistent,
                        "首次持续平价年份_对缺失因子区间稳健": first_robust,
                        "前一评价样点年份": sampled_years[sampled_years.index(first_persistent)-1] if first_persistent in sampled_years and sampled_years.index(first_persistent)>0 else None,
                        "平价状态": status,
                        "缺失因子情景样点数": missing_sample_count,
                        "缺失因子区间稳健状态": robust_status,
                        "检查年份": ";".join(map(str, sampled_years)),
                        "说明": "仅为2023实测基线及源数据五年样点；无年度插值。持续平价指该样点及所有后续样点均不高于柴油基准。",
                    })
    parity = pd.DataFrame(parity_rows)
    parity_key = ["走廊编号", "功能单位", "路径情景"]
    base_parity = parity[parity["运行方案"].eq("SOC-threshold baseline")].set_index(parity_key)
    ocp_parity = parity[parity["运行方案"].eq("capacity-corrected OCP")].set_index(parity_key)
    parity["OCP相对基线持续平价变化"] = ""
    parity["OCP相对基线平价变化_缺失因子区间稳健"] = ""
    for idx in base_parity.index:
        b = base_parity.loc[idx, "首次持续平价评价年份_离散样点"]
        o = ocp_parity.loc[idx, "首次持续平价评价年份_离散样点"]
        b_robust = base_parity.loc[idx, "首次持续平价年份_对缺失因子区间稳健"]
        o_robust = ocp_parity.loc[idx, "首次持续平价年份_对缺失因子区间稳健"]
        if idx[2] == "Observed 2023":
            label = "仅比较2023状态，未评估未来"
            robust_label = label
        elif pd.notna(b) and pd.notna(o):
            label = "提前" if float(o) < float(b) else "推迟" if float(o) > float(b) else "相同"
        elif pd.notna(o) and pd.isna(b):
            label = "仅OCP达到持续平价"
        elif pd.notna(b) and pd.isna(o):
            label = "基线达到而OCP未达到持续平价"
        else:
            label = "均未达到持续平价"
        if idx[2] == "Observed 2023":
            robust_label = "仅比较2023状态，未评估未来"
        elif pd.notna(b_robust) and pd.notna(o_robust):
            robust_label = "提前" if float(o_robust) < float(b_robust) else "推迟" if float(o_robust) > float(b_robust) else "相同"
        elif pd.notna(o_robust) and pd.isna(b_robust):
            robust_label = "仅OCP稳健达到持续平价"
        elif pd.notna(b_robust) and pd.isna(o_robust):
            robust_label = "仅基线稳健达到持续平价"
        else:
            robust_label = "无双方均稳健平价年份可比"
        mask = (parity["走廊编号"].eq(idx[0]) & parity["功能单位"].eq(idx[1]) & parity["路径情景"].eq(idx[2]))
        parity.loc[mask, "OCP相对基线持续平价变化"] = label
        parity.loc[mask, "OCP相对基线平价变化_缺失因子区间稳健"] = robust_label
    write_csv(parity, "corridor_emission_parity_years.csv")

    # Summaries for all published pathways and the verified 2023 baseline.
    summary_rows: list[dict] = []
    for yr in [2023] + YEARS:
        data = current if yr == 2023 else future[future["年份"].eq(yr)]
        scenarios = ["Observed 2023"] if yr == 2023 else list(SCENARIOS)
        for scenario in scenarios:
            zscenario = data if yr == 2023 else data[data["因子情景"].eq(scenario)]
            for unit, col, benchmark_col in [
                ("vehicle-km", "车辆公里排放_kgCO2_per_km", "柴油基准_kgCO2_per_km"),
                ("tonne-km", "吨公里排放_kgCO2_per_tkm", None),
            ]:
                for op_label in ["SOC-threshold baseline", "capacity-corrected OCP"]:
                    z = zscenario[zscenario["运行方案"].eq(op_label)]
                    if len(z) != 35:
                        raise ValueError(f"Expected 35 route rows for {yr}/{scenario}/{unit}/{op_label}, got {len(z)}")
                    if unit == "vehicle-km":
                        benchmarks = z[benchmark_col].astype(float).to_numpy()
                        point_values = z[col].astype(float).to_numpy()
                        low_values = z.get("车辆公里排放下界_kgCO2_per_km", z[col]).astype(float).fillna(z[col].astype(float)).to_numpy()
                        high_values = z.get("车辆公里排放上界_kgCO2_per_km", z[col]).astype(float).fillna(z[col].astype(float)).to_numpy()
                    else:
                        benchmarks = np.asarray([float(meta_tkm.loc[rid, "柴油ScopeA_B吨公里排放_kgCO2_per_tkm"]) for rid in z["走廊编号"]])
                        point_values = z[col].astype(float).to_numpy()
                        low_values = z.get("吨公里排放下界_kgCO2_per_tkm", z[col]).astype(float).fillna(z[col].astype(float)).to_numpy()
                        high_values = z.get("吨公里排放上界_kgCO2_per_tkm", z[col]).astype(float).fillna(z[col].astype(float)).to_numpy()
                    comp = int((point_values <= benchmarks + 1e-12).sum())
                    definite_comp = int((high_values <= benchmarks + 1e-12).sum())
                    definite_noncomp = int((low_values > benchmarks + 1e-12).sum())
                    ambiguous_comp = int(35 - definite_comp - definite_noncomp)
                    summary_rows.append({
                        "年份": yr, "脱碳路径情景": scenario,
                        "情景说明": "2023 official annual provincial factors plus Goal23 Xizang proxy" if yr == 2023 else SCENARIOS[scenario],
                        "功能单位": unit, "运行方案": op_label,
                        "平均排放强度": float(z[col].mean()), "最小排放强度": float(z[col].min()),
                        "最大排放强度": float(z[col].max()), "样本标准差": float(z[col].std(ddof=1)),
                        "柴油平价走廊数": comp, "平价走廊数_点估计含等于": comp,
                        "因子缺失区间下确定平价走廊数": definite_comp,
                        "因子缺失区间下无法分类走廊数": ambiguous_comp,
                        "使用因子存在缺失的走廊数": int(z.get("缺失小时因子省份", pd.Series([""] * len(z))).fillna("").ne("").sum()),
                        "样本走廊数": 35,
                        "状态": "validated_2023_only" if yr == 2023 else "validated_published_pathway_sampled_year",
                    })
            # route-wise OCP vs baseline change in both functional units
            for unit, col in [("vehicle-km", "车辆公里排放_kgCO2_per_km"),
                              ("tonne-km", "吨公里排放_kgCO2_per_tkm")]:
                wide = zscenario.pivot(index="走廊编号", columns="运行方案", values=col)
                delta = (wide["capacity-corrected OCP"] / wide["SOC-threshold baseline"] - 1.0) * 100.0
                summary_rows.append({
                    "年份": yr, "脱碳路径情景": scenario, "情景说明": "OCP relative to baseline",
                    "功能单位": unit, "运行方案": "OCP相较SOC阈值基线_走廊相对变化_pct",
                    "平均排放强度": float(delta.mean()), "最小排放强度": float(delta.min()),
                    "最大排放强度": float(delta.max()), "样本标准差": float(delta.std(ddof=1)),
                    "柴油平价走廊数": np.nan, "样本走廊数": 35,
                    "OCP排放降低走廊数": int((delta < -1e-10).sum()),
                    "OCP排放增加走廊数": int((delta > 1e-10).sum()),
                    "OCP排放基本不变走廊数": int((delta.abs() <= 1e-10).sum()),
                    "状态": "validated_2023_only" if yr == 2023 else "validated_published_pathway_sampled_year",
                })
    summary = pd.DataFrame(summary_rows)
    write_csv(summary, "future_scenario_summary.csv")

    # Long-form representative routes, including both strategies for the four routes
    # named in the review response and all published scenarios/sample years.
    rep_ids = ["G30", "G4", "G16", "G12"]
    rep = future[future["走廊编号"].isin(rep_ids)].copy()
    rep_current = current[current["走廊编号"].isin(rep_ids)].copy()
    rep_all = pd.concat([rep_current, rep], ignore_index=True, sort=False)
    write_csv(rep_all, "representative_corridor_future_emissions.csv")

    # Enhance, rather than overwrite, the original audit/2023 validation JSON.
    validation_path = OUT / "goal_27_validation.json"
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    current_recon_max = float(current["ScopeB明细独立重算差_kgCO2"].abs().max())
    validation.update({
        "original_yuce_pathway_verified": False,
        "future_pathway_verified": True,
        "future_pathway_source": "Li et al. (2026), Scientific Data 13, 926; Figshare 10.6084/m9.figshare.28953545.v3",
        "future_pathway_source_workbooks_md5_verified": extract_checks["download_manifest_all_md5_match"],
        "future_pathway_scenarios_used": list(SCENARIOS),
        "future_sample_years": YEARS,
        "future_values_computed": int(len(future)),
        "future_parity_rows_computed": int(len(parity)),
        "future_parity_years_computed": int(parity[(parity["路径情景"].ne("Observed 2023")) & parity["首次持续平价评价年份_离散样点"].notna()].shape[0]),
        "future_annual_emission_rows_with_status": int(len(future_out)),
        "path_sensitivity_scenarios_computed": len(SCENARIOS),
        "future_factor_province_year_scenario_rows_with_missing_hours": missing_factor_rows,
        "future_factor_missing_hour_cells_total": missing_factor_cells,
        "future_factor_max_missing_hours_in_one_province_year_scenario": max_missing_hours,
        "future_route_scenario_rows_using_incomplete_province_factors": int(future["缺失小时因子省份"].fillna("").ne("").sum()),
        "annual_factor_aggregation": extract_checks["annual_aggregation"],
        "factor_unit_conversion": extract_checks["unit_conversion"],
        "goal23_schedule_grid_energy_max_abs_difference_kWh": schedule_energy_residual,
        "2023_scopeB_reconciliation_max_abs_kg_after_independent_rebuild": scopeb_2023_residual,
        "published_S1_mainland_2030_arithmetic_mean_tCO2_per_MWh": s1_2030_mainland,
        "published_S1_mainland_2030_within_0_0003_tCO2_per_MWh_of_article_value_0_3576": bool(abs(s1_2030_mainland - 0.3576) <= 0.0003),
        "published_S1_mainland_2030_absolute_difference_from_article_value_tCO2_per_MWh": abs(s1_2030_mainland - 0.3576),
        "no_optimizer_rerun": True,
        "original_yuce_used_for_future_results": False,
        "future_pathway_block_reason": "The local yuce.csv remains unverified and is excluded. A separate, independently published Figshare provincial CEF dataset is used for conditional future pathway post-processing.",
        "future_yearly_interpolation_used": False,
        "unmodeled_years": [2024, 2026, 2027, 2028, 2029, 2031, 2032, 2033, 2034, 2036, 2037, 2038, 2039, 2041, 2042, 2043, 2044, 2046, 2047, 2048, 2049, 2051, 2052, 2053, 2054, 2056, 2057, 2058, 2059],
        "future_pathway_limitations": [
            "External published pathway is an independent alternative source, not verified as the origin of local yuce.csv.",
            "Future route emissions use an unweighted annual arithmetic mean of hourly provincial factors because the future trip calendar date is not specified.",
            "Published pathway outputs are discrete 5-year samples from 2025 to 2060; parity is reported only at these samples, with no interpolation.",
            "2023 origin-stock attribution retains Goal23 assumption and Xizang proxy; future origin EF uses the same source scenario/year factor.",
            "2023 official MEE factors and future published factors are joined as actual baseline plus conditional scenarios; no factor is supplied for 2024.",
            "The article states 8760 hourly factors per year, while the downloaded 2040 and 2060 leap-year sheets contain 8784 hourly rows; all actual workbook rows were retained.",
        ],
        "references_reviewed": sorted(set(validation.get("references_reviewed", [])) | {"10.1038/s41597-026-07272-6", "10.6084/m9.figshare.28953545.v3"}),
        "source_extraction_checks": extract_checks,
    })
    validation_path.write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")

    # Update the human report to distinguish the unrecoverable original file from
    # the independently sourced, verified conditional scenarios.
    report_path = OUT / "goal_27_report_中文.md"
    report = report_path.read_text(encoding="utf-8")
    old_para = "因此，本报告**没有**将`yuce.csv`当作经验证的参考路径，不生成2030–2060正式排放结果、排放平价年份或Slow/Reference/Fast数值敏感性。按任务要求，未验证的路径不应进入可用于论文的正式结果。已完成可审计的历史图表算术核查及Goal 23 Scope B 2023结果复核，并在所需输出CSV中把未来数据明确标记为“未计算”。"
    new_para = ("因此，原始`yuce.csv`仍不作为经验证路径，也没有把它用于未来计算。进一步核实到一套独立的、可公开下载的Li et al. (2026)省级小时级电力CO₂因子数据，五种情景工作簿均已下载并通过Figshare记录MD5校验。以下新增未来结果只使用该独立公开数据集，不声称其为原论文`yuce.csv`来源；结果是固定Goal 13运行方案、给定电力系统情景下的条件性后处理。2023使用Goal 23已核验官方因子（西藏沿用其代理值），未来采用2025–2060五年间隔样点。")
    report = report.replace(old_para, new_para)
    marker = "### 1.2 文献路径核对"
    insert_after = "故目前只能列为候选依据，不能认定为原始路径。"
    source_para = ("\n\n另发现可直接用于**独立未来情景分析**的公开数据集：Li et al. (2026), *High temporal and spatial resolution projected electricity carbon emission factors of China from 2025–2060*, Scientific Data 13, 926, DOI `10.1038/s41597-026-07272-6`; 数据集 DOI `10.6084/m9.figshare.28953545.v3`。论文第2页说明数据覆盖31省、2025–2060年五年间隔的逐小时因子；第5–6页说明其单位为tCO₂/MWh、五种电力规划情景及与2021–2023官方因子的比较验证；第13页给出数据下载及代码可用性。此来源提供的是消费侧电力碳流因子，单位换算后数值上等于kg CO₂/kWh，可用于固定运行方案的独立情景后处理。五个Excel情景文件、输入参数表和注释PDF均保存在`revision/goal_27/reference_data/figshare_28953545_v3/`，文件MD5与Figshare API元数据一致。\n\n将S1作为文献的参考/常规发展情景，S2/S3作为高/低负荷增长情景，S4作为高碳预算（较宽松预算）情景，S5作为低碳预算（较严格预算）情景。这里的“慢/快脱碳”只用于解释S4/S5在实得因子上的相对路径，不把它们改称外部机构的独立预测。S1 2030年中国大陆小时因子算术均值为`" + f"{s1_2030_mainland:.6f}" + " tCO₂/MWh`，比论文正文约`0.3576`低`0.000233` tCO₂/MWh；仅作为近似数据提取校验，并非精确复现。")
    if "公开数据集" not in report:
        report = report.replace(insert_after, insert_after + source_para)
    # The report updater is intentionally idempotent: after one successful run,
    # the legacy placeholder heading has already been replaced by the final section.
    section_start = "## 4. 最新核算边界下的未来路径结果"
    legacy_section_start = "## 4. 排放平价与情景敏感性状态"
    if section_start in report:
        start = report.index(section_start)
    else:
        start = report.index(legacy_section_start)
    end = report.index("## 5. 对论文结论的处理建议")
    summary = read_csv(OUT / "future_scenario_summary.csv")
    parity_df = read_csv(OUT / "corridor_emission_parity_years.csv")
    key_rows = summary[(summary["年份"].isin(TARGET_YEARS)) & summary["脱碳路径情景"].isin(["Observed 2023", "S1", "S4", "S5"]) & summary["运行方案"].isin(["SOC-threshold baseline", "capacity-corrected OCP"])].copy()
    table_lines = ["| 年份 | 情景 | 功能单位 | SOC阈值基线平均值 | 基线平价数（点估计；确定；不确定） | OCP平均值 | OCP平价数（点估计；确定；不确定） |",
                   "|---:|---|---|---:|---:|---:|---:|"]
    for (yr, sc, unit), grp in key_rows.groupby(["年份", "脱碳路径情景", "功能单位"], sort=True):
        if len(grp) < 2:
            continue
        b = grp[grp["运行方案"].eq("SOC-threshold baseline")].iloc[0]
        o = grp[grp["运行方案"].eq("capacity-corrected OCP")].iloc[0]
        unit_text = "kg CO₂/km" if unit == "vehicle-km" else "kg CO₂/(t·km)"
        b_comp = f"{int(b['柴油平价走廊数'])}/35 ({int(b['因子缺失区间下确定平价走廊数'])}确定; {int(b['因子缺失区间下无法分类走廊数'])}不确定)"
        o_comp = f"{int(o['柴油平价走廊数'])}/35 ({int(o['因子缺失区间下确定平价走廊数'])}确定; {int(o['因子缺失区间下无法分类走廊数'])}不确定)"
        table_lines.append(f"| {int(yr)} | {sc} | {unit_text} | {b['平均排放强度']:.6f} | {b_comp} | {o['平均排放强度']:.6f} | {o_comp} |")
    parity_counts = (parity_df[parity_df["路径情景"].isin(["S1", "S4", "S5"])].groupby(["路径情景", "功能单位", "运行方案", "平价状态"], dropna=False).size().reset_index(name="走廊数"))
    parity_lines = ["| 情景 | 功能单位 | 运行方案 | 持续平价分类 | 走廊数 |", "|---|---|---|---|---:|"]
    for _, r in parity_counts.iterrows():
        parity_lines.append(f"| {r['路径情景']} | {r['功能单位']} | {r['运行方案']} | {r['平价状态']} | {int(r['走廊数'])} |")
    parity_years = (parity_df[
        parity_df["路径情景"].isin(["S1", "S4", "S5"])
        & parity_df["首次持续平价评价年份_离散样点"].notna()
    ].groupby(["路径情景", "功能单位", "运行方案", "首次持续平价评价年份_离散样点"], dropna=False)
      .size().reset_index(name="走廊数"))
    parity_year_lines = ["| 情景 | 功能单位 | 运行方案 | 首次持续平价离散样点 | 走廊数 |", "|---|---|---|---:|---:|"]
    for _, r in parity_years.iterrows():
        parity_year_lines.append(f"| {r['路径情景']} | {r['功能单位']} | {r['运行方案']} | {int(r['首次持续平价评价年份_离散样点'])} | {int(r['走廊数'])} |")
    parity_effect = (parity_df[parity_df["路径情景"].isin(["S1", "S4", "S5"]) & parity_df["运行方案"].eq("capacity-corrected OCP")].groupby(["路径情景", "功能单位", "OCP相对基线持续平价变化"]).size().reset_index(name="n"))
    effect_lines = ["| 情景 | 功能单位 | OCP相对基线持续平价变化 | 走廊数 |", "|---|---|---|---:|"]
    for _, r in parity_effect.iterrows():
        effect_lines.append(f"| {r['路径情景']} | {r['功能单位']} | {r['OCP相对基线持续平价变化']} | {int(r['n'])} |")
    change_summary = summary[
        summary["运行方案"].eq("OCP相较SOC阈值基线_走廊相对变化_pct")
        & summary["功能单位"].eq("vehicle-km")
        & summary["年份"].isin([2023, 2030, 2040, 2050, 2060])
        & summary["脱碳路径情景"].isin(["Observed 2023", "S1", "S4", "S5"])
    ]
    change_lines = ["| 年份 | 情景 | OCP减排走廊数 | OCP增排走廊数 | 基本不变走廊数 | 走廊平均排放变化 |", "|---:|---|---:|---:|---:|---:|"]
    for _, r in change_summary.iterrows():
        change_lines.append(
            f"| {int(r['年份'])} | {r['脱碳路径情景']} | {int(r['OCP排放降低走廊数'])} | "
            f"{int(r['OCP排放增加走廊数'])} | {int(r['OCP排放基本不变走廊数'])} | {r['平均排放强度']:+.3f}% |"
        )
    new_section = ("## 4. 最新核算边界下的未来路径结果\n\n"
        "### 4.1 计算口径与路径定义\n\n"
        "固定Goal 13容量修正后的SOC阈值基线和OCP充电方案、路线、SOC、能耗、载荷及休息条件，只更新省级电力因子。Scope B包括途中电池侧充电量除以0.95后的网侧购电排放，以及`(初始SOC电量−终端SOC电量)/0.95`按起点省份情景年因子归属的初始库存净消耗排放；起点充电来源仍是Goal 23的能源归属假设，不是实测记录。柴油车辆公里排放固定为1.018 kg CO₂/km，吨公里柴油基准及载荷情景沿用Goal 23。\n\n"
        "2023采用Goal 23正式因子及其西藏代理；未来采用公开数据集逐小时因子的年度算术平均，数据单位`1 tCO₂/MWh = 1 kgCO₂/kWh`。该平均没有按电力负荷加权，作为年度省级代表因子使用。文章Data Records统述每年8760小时，但原始工作簿中2040和2060为8784行（闰年），本分析按工作簿实际行数保留。S1为参考/常规发展；S2/S3为高/低负荷增长；S4/S5为高/低累计碳预算（130/78 Gt，S1为105.63 Gt）。为了对比脱碳力度，S4可称较宽松预算路径、S5较严格预算路径；这是对源情景方向的解释。输出只覆盖2023实际基线和2025、2030、…、2060样点，**不对2024或样点间年份插值**。因此平价年份是持续满足条件的首次离散评价年，不是精确的连续年度预测。\n\n"
        "工作簿包括5个情景×8个年份×31省，共`" + str(len(factors)) + "`条省级年度因子记录；所有源文件的MD5核验通过。S1大陆2023不在数据表中；S1大陆2030小时均值`" + f"{s1_2030_mainland:.6f}" + "` tCO₂/MWh，与论文报告约0.3576相差`" + f"{abs(s1_2030_mainland - 0.3576):.6f}" + " tCO₂/MWh，仅作为近似提取校验，不是精确复现。工作簿含`" + str(missing_factor_cells) + "`个空省级小时因子单元格，涉及`" + str(missing_factor_rows) + "`条省份×情景×年份记录，单条最多缺`" + str(max_missing_hours) + "`小时；未插补，年均值使用可用小时，并按同省同情景同年已观测小时最小—最大值形成缺失值边界。涉及这些省份的走廊情景行单独标记，表中“确定/不确定”平价数按该范围判断。细节见`future_factor_data_quality.csv`。Goal23 2023 Scope B独立重算差为`" + f"{scopeb_2023_residual:.3e}" + "` kg；逐站网侧电量字段与电池侧/效率换算的最大差为`" + f"{schedule_energy_residual:.3e}" + "` kWh。\n\n"
        "### 4.2 关键年份走廊排放与平价数量\n\n" + "\n".join(table_lines) + "\n\n"
        "上表只列S1参考、S4较宽松碳预算和S5较严格碳预算；S2/S3完整结果保存在CSV。走廊数只代表35条样本。\n\n"
        "### 4.3 离散样点持续平价分布\n\n" + "\n".join(parity_lines) + "\n\n"
        "### 4.4 首次持续平价离散年份分布\n\n" + "\n".join(parity_year_lines) + "\n\n"
        "### 4.5 OCP对持续平价时间的影响\n\n" + "\n".join(effect_lines) + "\n\n"
        "### 4.6 OCP相对SOC阈值基线的排放变化（车辆公里）\n\n" + "\n".join(change_lines) + "\n\n"
        "各走廊逐年数值、平均/极值/标准差、车辆公里与吨公里竞争数量、OCP相对排放变化和四条代表走廊均已写入CSV。只有当首次通过样点及其后所有采样点都维持平价时才登记“持续平价”；只短暂低于后又反弹的走廊单独标为temporary_or_reversal。对存在缺失小时因子的省份，CSV同时提供点估计与观测范围边界；平价是否在该边界内稳健可由`首次持续平价年份_对缺失因子区间稳健`和`缺失因子区间稳健状态`区分。")
    report = report[:start] + new_section + "\n\n" + report[end:]
    old_recommendations = "1. 2030、2050的历史范围以及G16/G12/G4保存点可作为“历史图表文件的算术复核”保留，但不应宣称其为最新Scope B。\n2. G30“2020年已越过柴油基准”与保存数据不一致，应删除或改写；“2030年前”只能在明确采用线性插值时作为条件性估算，不能由原绘图脚本声称为精确结果。\n3. G4在原离散图上两方案均于2030样点越过旧HFO；OCP约提前3.7年只在十年点线性插值下成立，不能写成已由原模型逐年求出的年份。\n4. 目前不能保留2060确定性预测或完整路径敏感性结论。应将未来结论暂缓至获得可核实的省级情景矩阵后再更新。"
    new_recommendations = ("1. 历史p3b数值仍只能作为历史绘图表算术复核；不要与最新Scope B混写。\n"
        "2. 本地`yuce.csv`来源未恢复，不应继续作为原始路径依据；旧图结论中G30 2020已平价与保存数据不符。\n"
        "3. Li et al.公开数据集现可支持一组独立、条件性的2025–2060省级因子情景分析；论文应明确来源、S1/S4/S5或其余情景、年度小时均值聚合、2023锚点和五年离散采样，避免称作确定性预测。\n"
        "4. 原p3b/p3c若使用新路径，需要按新情景结果重绘并重写相关结论；旧版2030/2050范围及平价年份不能直接移植。任何精确年度平价只能在新增且明确标注的插值分析后报告。")
    report = report.replace(old_recommendations, new_recommendations)
    report = report.replace("该复核只证明2023口径对齐，不提供未来路径。", "该复核验证2023基线与Goal 23一致；未来条件性路径结果见第4节。")
    report = report.replace("`provincial_emission_pathways.csv`：2023已核验因子及被隔离标注的yuce候选表。", "`provincial_emission_pathways.csv`：官方2023因子、隔离标记的本地yuce候选值及Li et al. S1–S5逐省逐年均值。")
    report = report.replace("`corridor_future_emissions.csv`、`corridor_emission_parity_years.csv`、`future_scenario_summary.csv`：2023已验证数据与未来待补状态。", "`corridor_future_emissions.csv`、`corridor_emission_parity_years.csv`、`future_scenario_summary.csv`：2023基线与Li et al.五情景后处理结果（2025–2060离散样点）。")
    report = report.replace("- `goal_27_validation.json`：机器可读验证摘要。", "- `representative_corridor_future_emissions.csv`：G30、G4、G16、G12在未来五情景的逐年细表。\n- `future_factor_data_quality.csv`：原始小时因子缺失的省份、年份、情景及边界范围。\n- `goal27_published_pathway_analysis.py`：公开数据集读取、MD5/字段校验、Scope B后处理、平价分析和报告更新。\n- `run_goal_27_all.py`：按顺序重建本地审计和公开路径结果。\n- `reference_data/figshare_28953545_v3/`：Figshare公开原始文件、API元数据和MD5清单。\n- `goal_27_validation.json`：机器可读验证摘要。")
    report_path.write_text(report, encoding="utf-8")

    print(json.dumps({
        "province_year_scenario_rows": len(factors),
        "future_route_emission_rows": len(future),
        "future_parity_rows": len(parity),
        "future_summary_rows": len(summary),
        "scopeb_2023_reconciliation_max_abs_kg": current_recon_max,
        "schedule_grid_energy_max_abs_kwh": schedule_energy_residual,
        "S1_mainland_2030_hourly_mean_tCO2_per_MWh": s1_2030_mainland,
        "published_file_md5_all_match": extract_checks["download_manifest_all_md5_match"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
