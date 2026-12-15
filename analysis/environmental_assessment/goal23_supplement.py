#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Goal 23 Supplement: emissions-boundary harmonization and freight-service post-processing.

Reads only saved experiment outputs and parameter sources. This script never creates
or solves an optimization model and writes only under revision/goal_23/supplement.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
REV = ROOT / "revision"
OUT = REV / "goal_23" / "supplement"
UEC = ROOT / "py" / "UECstation"
OCP_DIR = UEC / "reviewer3_comment1_full35_capacity" / "results" / "ocp_capacity_corrected"
BASE_DIR = UEC / "reviewer3_comment1_full35_capacity" / "results" / "terminal_matched_baseline"
ROUTE_DIR = UEC / "route" / "kml"
P3A = UEC / "p3a"
GOAL23 = REV / "goal_23"
GOAL01 = REV / "goal_01"
GOAL11 = REV / "goal_11"
GOAL19 = REV / "goal_19"

ETA_FALLBACK = 0.95
XIZANG_OFFICIAL_PROXY = 0.2472
XIZANG_HISTORICAL_MID = 0.2268
DEFAULT_LEGACY_FACTOR = 0.5703
QD_SCENARIOS_T = (29.70, 30.00, 31.23)
LOAD_FACTORS_D = (0.87, 0.88)
RELATIVE_EV_LOAD = (0.70, 0.80, 0.85, 0.90, 1.00, 1.10)
TOL = 1e-8

HDDT_REFERENCES = [
    {
        "id": "Historical_HFO",
        "label": "原Fig.3 HFO历史值（含义及生成边界未追溯）",
        "kind": "route_specific_historical",
        "kgCO2_per_km": None,
        "year": "unknown",
        "url": "",
        "note": "逐路线取原p3a_2.csv的HFO/Distance_km；不将HFO自行解释为特定燃料类型。",
    },
    {
        "id": "ICCT_2024_46_49t",
        "label": "2024年46–49 t牵引列车销量加权CO2均值",
        "kind": "primary_external_reference",
        "kgCO2_per_km": 1.018,
        "year": 2024,
        "url": "https://theicct.org/wp-content/uploads/2025/11/ID-457-%E2%80%93-China-diesel-HDVs_report_final.pdf#page=17",
        "note": "ICCT报告第11页/图7；中国46,000–49,000 kg GCW牵引列车类型核准CO2排放的2024年销量加权均值，非本项目逐路线实测。",
    },
    {
        "id": "ICCT_Stage3_limit",
        "label": "ICCT图7 Stage 3参考限值",
        "kind": "regulatory_reference_line",
        "kgCO2_per_km": 1.020,
        "year": "Stage 3",
        "url": "https://theicct.org/wp-content/uploads/2025/11/ID-457-%E2%80%93-China-diesel-HDVs_report_final.pdf#page=17",
        "note": "图7中46–49 t车型类别的CO2限值参考线，不是平均实际排放值。",
    },
    {
        "id": "ICCT_Stage4_limit",
        "label": "ICCT图7 Stage 4参考限值",
        "kind": "regulatory_reference_line",
        "kgCO2_per_km": 0.900,
        "year": "Stage 4",
        "url": "https://theicct.org/wp-content/uploads/2025/11/ID-457-%E2%80%93-China-diesel-HDVs_report_final.pdf#page=17",
        "note": "图7中46–49 t车型类别的CO2限值参考线；用于参照敏感性，不代表当前样本车队均值。Stage 4于2025年7月生效。",
    },
]


def route_key(value: object) -> str:
    m = re.search(r"(?i)g\s*(\d+)", str(value))
    if not m:
        raise ValueError(f"Cannot parse corridor ID from {value!r}")
    return f"G{int(m.group(1))}"


def read_csv(path: Path) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def atomic_csv(path: Path, rows: list[dict] | pd.DataFrame) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    pd.DataFrame(rows).to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(path)


def atomic_text(path: Path, value: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(value, encoding="utf-8")
    tmp.replace(path)


def progress(state: dict, stage: str, note: str, outputs: list[str] | None = None) -> None:
    state["current_stage"] = stage
    done = {x["stage"] for x in state.get("completed_stages", [])}
    if stage not in done:
        state.setdefault("completed_stages", []).append({
            "stage": stage,
            "note": note,
            "saved_at_local": datetime.now().astimezone().isoformat(timespec="seconds"),
            "outputs": outputs or [],
        })
    state["last_checkpoint_local"] = datetime.now().astimezone().isoformat(timespec="seconds")
    atomic_json(OUT / "goal_23_supplement_progress.json", state)


def fnum(value: object) -> float:
    return float(pd.to_numeric(value, errors="raise"))


def classification(reduction: float, tol: float = 1e-10) -> str:
    if reduction > tol:
        return "低于柴油参考（具车辆/吨公里排放优势）"
    if reduction < -tol:
        return "高于或等于平价线（无排放优势）"
    return "平价（容差内）"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    progress_path = OUT / "goal_23_supplement_progress.json"
    if progress_path.exists():
        state = json.loads(progress_path.read_text(encoding="utf-8"))
        if state.get("script_version") != "2026-12-03-v1":
            state = {"completed_stages": []}
    else:
        state = {"completed_stages": []}
    state.update({
        "goal": "Goal 23 Supplement",
        "script_version": "2026-12-03-v1",
        "purpose": "saved-result emissions-boundary harmonization and equivalent freight-service post-processing",
        "optimizer_rerun": False,
        "source_data_modified": False,
    })

    ocp_summary_path = OCP_DIR / "uec_final_result.csv"
    ocp_plans = sorted(OCP_DIR.glob("charging_*.csv"))
    baseline_summary_path = BASE_DIR / "terminal_matched_baseline_results.csv"
    baseline_detail_path = BASE_DIR / "terminal_matched_charging_detail.csv"
    current_goal23_path = GOAL23 / "corridor_vehicle_km_emissions.csv"
    province_goal23_path = GOAL23 / "corridor_province_grid_emissions.csv"
    hist_path = P3A / "p3a_2.csv"
    hist_decomp_path = P3A / "p3a_2023.csv"
    hist_hfo_path = UEC / "p3b" / "HFO.csv"
    old_factor_path = UEC / "price" / "grid_emissions_2023.csv"
    official_factor_path = GOAL01 / "verified_emission_factors_2023.csv"
    truck_path = UEC / "truck.json"
    emission_code_path = UEC / "co2_3a.py"
    diesel_cost_code_path = UEC / "HFO_base.py"
    payload_sources_path = GOAL23 / "payload_parameter_sources.md"
    goal13_baseline_code = UEC / "reviewer3_comment1_full35_capacity" / "run_terminal_matched_baseline.py"
    goal13_ocp_code = UEC / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py"
    goal11_summary_candidates = list(GOAL11.glob("all_routes_emissions_common_soc.csv"))
    source_paths = [
        ocp_summary_path, *ocp_plans, baseline_summary_path, baseline_detail_path,
        current_goal23_path, province_goal23_path, hist_path, hist_decomp_path,
        hist_hfo_path, old_factor_path, official_factor_path, truck_path,
        emission_code_path, diesel_cost_code_path, payload_sources_path,
        goal13_baseline_code, goal13_ocp_code, *goal11_summary_candidates,
    ]
    hashes = {str(p): sha256(p) for p in source_paths if p.is_file()}
    state["input_sha256"] = hashes
    state["inputs"] = [str(p) for p in source_paths if p.is_file()]
    progress(state, "inputs_fingerprinted", "输入文件清单和SHA256已保存；仅作后处理。")

    ocp_sum = read_csv(ocp_summary_path)
    base_sum = read_csv(baseline_summary_path)
    base_detail = read_csv(baseline_detail_path)
    current_goal23 = read_csv(current_goal23_path)
    old_hist = read_csv(hist_path)
    old_hist_decomp = read_csv(hist_decomp_path)
    old_hfo_detail = read_csv(hist_hfo_path) if hist_hfo_path.exists() else pd.DataFrame()
    official_df = read_csv(official_factor_path)
    old_factor_df = read_csv(old_factor_path)
    truck = json.loads(truck_path.read_text(encoding="utf-8-sig"))

    eta = fnum(truck.get("eta_ch", ETA_FALLBACK))
    cap = fnum(truck.get("Cap_kWh", 750.0))
    soc0 = fnum(truck.get("SOC0", 1.0)) * cap
    socmin = fnum(truck.get("SOCmin", 0.2))
    energy_base = fnum(truck.get("e_per_km_kWh", 1.5))
    battery_mfg_factor = fnum(truck.get("battery_mfg_emission", 120.0))
    battery_life_km = fnum(truck.get("lifetime_km", 1_000_000.0))
    if not 0 < eta <= 1 or battery_life_km <= 0:
        raise ValueError("Invalid charging efficiency or battery lifetime.")

    for frame, col, label in [
        (ocp_sum, "route_file", "OCP"), (base_sum, "Route_ID", "SOC threshold baseline"),
        (old_hist, "Route", "historical Fig3"), (current_goal23, "走廊编号", "Goal23 current"),
    ]:
        frame["route_id"] = frame[col].map(route_key)
        if len(frame) != 35 or frame["route_id"].nunique() != 35:
            raise ValueError(f"{label} source is not 35 rows with unique route IDs.")
    old_hist_decomp["route_id"] = old_hist_decomp["Route"].map(route_key)
    if old_hist_decomp["route_id"].nunique() != 35:
        raise ValueError("Historical decomposition table does not have 35 unique routes.")

    ocp_ids = set(ocp_sum.route_id)
    if not (ocp_ids == set(base_sum.route_id) == set(old_hist.route_id) == set(current_goal23.route_id)):
        raise ValueError("Corridor IDs differ across current and historical sources.")
    if len(ocp_plans) != 35:
        raise ValueError(f"Expected 35 saved corrected OCP plans, found {len(ocp_plans)}.")

    ocp_by = ocp_sum.set_index("route_id").to_dict("index")
    base_by = base_sum.set_index("route_id").to_dict("index")
    hist_by = old_hist.set_index("route_id").to_dict("index")
    current23_by = current_goal23.set_index("route_id").to_dict("index")
    hist_decomp_by = old_hist_decomp.set_index("route_id").to_dict("index")
    official = dict(zip(official_df["province_en"].astype(str).str.strip(), pd.to_numeric(official_df["verified_2023_kgCO2_per_kWh"])))
    legacy = dict(zip(old_factor_df["province"].astype(str).str.strip(), pd.to_numeric(old_factor_df["Emission_Factor"])))
    official["Xizang"] = XIZANG_OFFICIAL_PROXY

    route_origin: dict[str, str] = {}
    route_origin_status: dict[str, str] = {}
    route_frame: dict[str, pd.DataFrame] = {}
    for route_path in sorted(ROUTE_DIR.glob("g*.csv")):
        key = route_key(route_path.stem)
        rdf = read_csv(route_path).sort_values("km_marker")
        if rdf.empty:
            raise ValueError(f"Empty route source: {route_path}")
        raw_origin = rdf.iloc[0]["province"]
        if pd.notna(raw_origin) and str(raw_origin).strip():
            route_origin[key] = str(raw_origin).strip()
            route_origin_status[key] = "路线km=0节点省份字段"
        else:
            known = rdf.loc[rdf["province"].notna() & rdf["province"].astype(str).str.strip().ne("")]
            if known.empty:
                raise ValueError(f"No province annotation in route {route_path}")
            route_origin[key] = str(known.iloc[0]["province"]).strip()
            route_origin_status[key] = f"km=0省份缺失；采用首个已标注节点{fnum(known.iloc[0]['km_marker']):g}km的省份代理"
        route_frame[key] = rdf
    if len(route_origin) != 35:
        raise ValueError(f"Expected 35 route input files, found {len(route_origin)}.")

    ocp_detail_by: dict[str, pd.DataFrame] = {}
    for plan_path in ocp_plans:
        key = route_key(plan_path.stem)
        if key in ocp_detail_by:
            raise ValueError(f"Duplicate corrected OCP plan for {key}")
        od = read_csv(plan_path)
        od["route_id"] = key
        ocp_detail_by[key] = od
    base_detail["route_id"] = base_detail["route_file"].map(route_key)
    hist_hfo_by = {}
    if not old_hfo_detail.empty:
        old_hfo_detail["route_id"] = old_hfo_detail["Route"].map(route_key)
        hist_hfo_by = old_hfo_detail.set_index("route_id").to_dict("index")

    progress(state, "source_and_route_validation", "35条路线、最新OCP、基线、历史环境表已按走廊编号唯一匹配。")

    province_rows: list[dict] = []
    initial_rows: list[dict] = []
    current_rows: list[dict] = []
    historical_rows: list[dict] = []
    payload_rows: list[dict] = []
    energy_balance_errors: list[float] = []
    q_pair_errors: list[float] = []
    terminal_errors: list[float] = []
    official_factor_fallbacks: set[str] = set()
    old_factor_fallbacks: set[str] = set()

    def ledger(route_id: str, mode: str, details: pd.DataFrame, qcol: str, costcol: str, tariffcol: str | None) -> dict:
        d = details.copy()
        d[qcol] = pd.to_numeric(d[qcol], errors="raise").fillna(0.0)
        d = d.loc[d[qcol] > TOL].copy()
        if d.empty:
            return {"q_batt": 0.0, "q_grid": 0.0, "modeled_cost": 0.0, "weighted_tariff": math.nan, "n_charge_stops": 0, "by_province": {}}
        d[costcol] = pd.to_numeric(d[costcol], errors="coerce").fillna(0.0)
        if tariffcol and tariffcol in d.columns:
            d["effective_tariff"] = pd.to_numeric(d[tariffcol], errors="coerce").fillna(0.0)
        else:
            d["effective_tariff"] = d[costcol] / d[qcol]
        groups = d.groupby("province", as_index=False).agg(q_batt=(qcol, "sum"), modeled_cost=(costcol, "sum"))
        out_prov = {}
        for row in groups.to_dict("records"):
            prov = str(row["province"]).strip()
            q = float(row["q_batt"])
            model_cost = float(row["modeled_cost"])
            tariff = model_cost / q if q else math.nan
            if prov in official:
                ef = float(official[prov])
                ef_status = "西藏沿用项目既有西南代理" if prov == "Xizang" else "官方2023省级因子"
            else:
                official_factor_fallbacks.add(prov)
                raise ValueError(f"No official/proxy electricity factor for charging province {prov}.")
            if prov == "Xizang":
                ef_old = XIZANG_HISTORICAL_MID
                old_status = "原程序西藏Mid情景"
            elif prov in legacy:
                ef_old = float(legacy[prov])
                old_status = "旧项目英文因子表"
            else:
                ef_old = DEFAULT_LEGACY_FACTOR
                old_factor_fallbacks.add(prov)
                old_status = "原程序default_grid_emission回退值"
            q_grid = q / eta
            out_prov[prov] = {
                "q_batt": q, "q_grid": q_grid, "cost": model_cost,
                "tariff": tariff, "ef": ef, "ef_status": ef_status,
                "ef_old": ef_old, "ef_old_status": old_status,
                "old_batt_em": q * ef_old, "old_grid_em": q_grid * ef_old,
                "new_grid_em": q_grid * ef,
            }
            province_rows.append({
                "走廊编号": route_id, "运行方案": mode, "充电省份": prov,
                "电池侧途中充电量_kWh": q, "充电效率": eta,
                "估算网侧购电量_kWh": q_grid,
                "官方2023因子或既有西藏代理_kgCO2_per_kWh": ef,
                "当前因子来源状态": ef_status,
                "旧项目因子_kgCO2_per_kWh": ef_old,
                "旧因子来源状态": old_status,
                "模型计入充电电费_CNY": model_cost,
                "模型应用的电量加权单价_CNY_per_battery_kWh": tariff,
                "旧因子电池侧口径排放_kgCO2": q * ef_old,
                "旧因子网侧购电口径排放_kgCO2": q_grid * ef_old,
                "当前因子网侧购电排放_kgCO2": q_grid * ef,
            })
        q_total = float(d[qcol].sum())
        cost_total = float(d[costcol].sum())
        return {
            "q_batt": q_total,
            "q_grid": q_total / eta,
            "modeled_cost": cost_total,
            "weighted_tariff": cost_total / q_total if q_total else math.nan,
            "n_charge_stops": int((d[qcol] > TOL).sum()),
            "by_province": out_prov,
        }

    for rid in sorted(ocp_ids, key=lambda x: int(x[1:])):
        o, b, h, c23 = ocp_by[rid], base_by[rid], hist_by[rid], current23_by[rid]
        od = ocp_detail_by[rid]
        bd = base_detail.loc[base_detail["route_id"].eq(rid)].copy()
        ocp_l = ledger(rid, "Goal13容量约束修正OCP", od, "charge_kWh", "charge_cost_yuan", None)
        base_l = ledger(rid, "Goal13终端SOC匹配SOC阈值基线", bd, "charge_kWh", "charge_cost_yuan", "charge_tariff_yuan_per_kWh")
        q_pair_errors.append(abs(ocp_l["q_batt"] - base_l["q_batt"]))

        initial_o = fnum(o["initial_SOC_kWh"])
        end_o = fnum(o["terminal_SOC_kWh"])
        initial_b = fnum(b["baseline_initial_SOC_kWh"])
        end_b = fnum(b["baseline_terminal_SOC_kWh"])
        terminal_errors.append(max(abs(initial_o - initial_b), abs(end_o - end_b)))
        if abs(end_o - end_b) > 1e-4:
            raise ValueError(f"Initial/terminal energy mismatch between paired strategies for {rid}.")

        dist = fnum(o["total_dist_km"])
        loss = 2.0 if dist < 1000 else 3.5 if dist < 2000 else 5.0
        e_adj = energy_base + (loss - 2.0) * 0.04
        traction_kwh = initial_o + ocp_l["q_batt"] - end_o
        balance = traction_kwh - dist * e_adj
        energy_balance_errors.append(abs(balance))
        if abs(balance) > 1e-4:
            raise ValueError(f"Current OCP battery energy balance failed for {rid}: {balance} kWh")
        if abs((initial_b + base_l["q_batt"] - end_b) - dist * e_adj) > 1e-4:
            raise ValueError(f"SOC threshold baseline energy balance failed for {rid}.")

        origin = route_origin[rid]
        if origin not in official:
            raise ValueError(f"No official/proxy origin factor for {origin} ({rid}).")
        origin_ef = float(official[origin])
        origin_status = "西藏沿用项目既有西南代理" if origin == "Xizang" else "官方2023省级因子"
        if route_origin_status[rid] != "路线km=0节点省份字段":
            origin_status = route_origin_status[rid] + "；因子取该省官方2023值"
        initial_net_o = initial_o - end_o
        initial_net_b = initial_b - end_b

        def total_from_ledger(x: dict, net_start: float, ef_start: float) -> dict:
            em_a = sum(v["new_grid_em"] for v in x["by_province"].values())
            old_batt = sum(v["old_batt_em"] for v in x["by_province"].values())
            old_grid = sum(v["old_grid_em"] for v in x["by_province"].values())
            initial_em = (net_start / eta) * ef_start
            return {
                "scope_a": em_a,
                "scope_b": em_a + initial_em,
                "old_factor_battery_q": old_batt,
                "old_factor_grid_q_eta": old_grid,
                "initial_net_grid_kwh": net_start / eta,
                "initial_emission": initial_em,
            }
        eo, eb = total_from_ledger(ocp_l, initial_net_o, origin_ef), total_from_ledger(base_l, initial_net_b, origin_ef)

        # Additional separate rows: one per current plan, with source-energy inventory and full energy balance.
        for mode, summary, lgr, tot, net, term in [
            ("SOC阈值基线", b, base_l, eb, initial_net_b, end_b),
            ("OCP容量约束修正", o, ocp_l, eo, initial_net_o, end_o),
        ]:
            initial_rows.append({
                "走廊编号": rid, "运行方案": mode, "距离_km": dist,
                "路线起点省份": origin, "起点因子_kgCO2_per_kWh": origin_ef,
                "起点因子来源状态": origin_status,
                "初始电池电量_kWh": initial_o if mode.startswith("OCP") else initial_b,
                "终端电池电量_kWh": term,
                "初始电量净消耗_kWh_初始减终端": net,
                "起点前实际充电记录是否存在": False,
                "初始库存归属说明": "scope B将净库存下降归属至路线起点省份电网；不是实际出发前充电观测。",
                "充电效率": eta,
                "初始净消耗等效网侧电量_kWh": tot["initial_net_grid_kwh"],
                "途中电池侧充电量_kWh": lgr["q_batt"],
                "途中网侧估算购电量_kWh": lgr["q_grid"],
                "途中充电排放_scopeA_kgCO2": tot["scope_a"],
                "初始库存净消耗排放_scopeB增量_kgCO2": tot["initial_emission"],
                "完整任务运行能源排放_scopeB_kgCO2": tot["scope_b"],
                "电池能量平衡行驶能耗_kWh": (initial_o if mode.startswith("OCP") else initial_b) + lgr["q_batt"] - term,
                "模型分档行驶能耗_kWh": dist * e_adj,
                "电量平衡残差_kWh": ((initial_o if mode.startswith("OCP") else initial_b) + lgr["q_batt"] - term) - dist * e_adj,
            })

        # Emissions/cost per corridor. Current official factor and q/eta are Scope A.
        base_cost_model = fnum(b["baseline_charge_electricity_cost_yuan"])
        ocp_cost_model = fnum(o["energy_cost_yuan"])
        if abs(base_cost_model - base_l["modeled_cost"]) > 1e-4:
            raise ValueError(f"Baseline charge costs do not reconcile for {rid}.")
        if abs(ocp_cost_model - ocp_l["modeled_cost"]) > 1e-4:
            raise ValueError(f"OCP charge costs do not reconcile for {rid}.")
        current_rows.append({
            "走廊编号": rid, "走廊名称": str(o["route_name"]), "距离_km": dist,
            "载荷损失_t": loss, "分档行驶能耗_kWh_per_km": e_adj,
            "起点省份": origin, "起点排放因子_kgCO2_per_kWh": origin_ef,
            "初始电量_kWh": initial_o, "终端电量_kWh": end_o,
            "初始SOC净电量消耗_kWh": initial_net_o,
            "途中电池侧充电量_SOC基线_kWh": base_l["q_batt"],
            "途中电池侧充电量_OCP_kWh": ocp_l["q_batt"],
            "途中网侧购电量_SOC基线_kWh": base_l["q_grid"],
            "途中网侧购电量_OCP_kWh": ocp_l["q_grid"],
            "起点净库存网侧等效电量_kWh": initial_net_o / eta,
            "SOC基线ScopeA途中购电排放_kgCO2": eb["scope_a"],
            "OCP_ScopeA途中购电排放_kgCO2": eo["scope_a"],
            "ScopeB起点库存归属排放增量_kgCO2": eo["initial_emission"],
            "SOC基线ScopeB完整运行能源排放_kgCO2": eb["scope_b"],
            "OCP_ScopeB完整运行能源排放_kgCO2": eo["scope_b"],
            "SOC基线ScopeA车辆公里排放_kgCO2_per_km": eb["scope_a"] / dist,
            "OCP_ScopeA车辆公里排放_kgCO2_per_km": eo["scope_a"] / dist,
            "SOC基线ScopeB车辆公里排放_kgCO2_per_km": eb["scope_b"] / dist,
            "OCP_ScopeB车辆公里排放_kgCO2_per_km": eo["scope_b"] / dist,
            "SOC基线ScopeB_起点前实际记录缺失": True,
            "原始模型SOC基线类型": "SOC阈值规则模拟；非MILP",
            "OCP求解状态": str(o["termination_condition"]),
            "OCP相对最优间隙": fnum(o["relative_gap"]),
            "SOC基线UEC_CNY_per_km": fnum(b["baseline_UEC_yuan_per_km"]),
            "OCP修正UEC_CNY_per_km": fnum(o["UEC_yuan_per_km"]),
            "OCP减SOC基线UEC_CNY_per_km": fnum(o["UEC_yuan_per_km"]) - fnum(b["baseline_UEC_yuan_per_km"]),
            "电量平衡残差_kWh": balance,
        })

        # Same current itinerary evaluated under successive formula/factor choices, to separate accounting effects.
        hist_dec = hist_decomp_by[rid]
        h = hist_by[rid]
        route_distance_historical = fnum(h["Distance_km"])
        old_mfg_trip = fnum(hist_dec["Abs_Battery_kg"])
        old_mfg_per_km = old_mfg_trip / fnum(hist_dec["Distance_km"])
        historical_rows.append({
            "走廊编号": rid, "走廊名称": str(o["route_name"]),
            "历史距离_km": route_distance_historical, "Goal13当前距离_km": dist,
            "原Fig3柴油HFO单程排放_kgCO2": fnum(h["HFO"]),
            "原Fig3柴油HFO车辆公里排放_kgCO2_per_km": fnum(h["HFO"]) / route_distance_historical,
            "原Fig3未优化ET单程排放_kgCO2": fnum(h["ET"]),
            "原Fig3未优化ET车辆公里排放_kgCO2_per_km": fnum(h["ET"]) / route_distance_historical,
            "原Fig3优化ETplusOCP单程排放_kgCO2": fnum(h["ET+OCP"]),
            "原Fig3优化ETplusOCP车辆公里排放_kgCO2_per_km": fnum(h["ET+OCP"]) / route_distance_historical,
            "p3a2023优化行驶排放_kgCO2": fnum(hist_dec["Abs_Drive_Mid_kg"]),
            "p3a2023电池制造分摊_kgCO2": old_mfg_trip,
            "p3a2023两项合计_kgCO2": fnum(hist_dec["Abs_Emission_Mid_kg"]),
            "p3a2023电池制造分摊_kgCO2_per_km": old_mfg_per_km,
            "历史ETplusOCP与p3a2023合计差_kgCO2": fnum(h["ET+OCP"]) - fnum(hist_dec["Abs_Emission_Mid_kg"]),
            "历史优化相较历史ET排放变化_pct": (fnum(h["ET+OCP"]) / fnum(h["ET"]) - 1.0) * 100.0,
            "历史ET生成程序状态": "全项目Python代码检索仅找到co2_3a.py写p3a.csv；p3a_2.csv的ET生成程序未找到，p3a.py仅读取绘图。",
            "历史OCP逐站充电计划可追溯": False,
            "SOC基线当前ScopeA_kgCO2": eb["scope_a"], "OCP当前ScopeA_kgCO2": eo["scope_a"],
            "SOC基线当前ScopeB_kgCO2": eb["scope_b"], "OCP当前ScopeB_kgCO2": eo["scope_b"],
            "SOC基线当前ScopeA_kgCO2_per_km": eb["scope_a"] / dist, "OCP当前ScopeA_kgCO2_per_km": eo["scope_a"] / dist,
            "SOC基线当前ScopeB_kgCO2_per_km": eb["scope_b"] / dist, "OCP当前ScopeB_kgCO2_per_km": eo["scope_b"] / dist,
            "SOC基线当前旧因子电池侧q口径_kgCO2": eb["old_factor_battery_q"],
            "OCP当前旧因子电池侧q口径_kgCO2": eo["old_factor_battery_q"],
            "SOC基线当前旧因子q除效率口径_kgCO2": eb["old_factor_grid_q_eta"],
            "OCP当前旧因子q除效率口径_kgCO2": eo["old_factor_grid_q_eta"],
            "SOC基线因子更新影响_旧因子q_eta到官方_kgCO2": eb["scope_a"] - eb["old_factor_grid_q_eta"],
            "OCP因子更新影响_旧因子q_eta到官方_kgCO2": eo["scope_a"] - eo["old_factor_grid_q_eta"],
            "SOC基线效率折算影响_旧因子q到q_eta_kgCO2": eb["old_factor_grid_q_eta"] - eb["old_factor_battery_q"],
            "OCP效率折算影响_旧因子q到q_eta_kgCO2": eo["old_factor_grid_q_eta"] - eo["old_factor_battery_q"],
            "当前电池制造排放单独叠加情景_kgCO2_per_km": battery_mfg_factor * cap / battery_life_km,
            "历史与Goal13运行方案可否同公式逐站重算": False,
            "无法同公式重算原因": "原Fig3未保存历史未优化及优化方案完整逐站充电位置/电量/省份记录；历史终端SOC也未保存。",
        })

        # Baseline equal freight service: QD=30 t, both load factors 0.88; each diesel reference.
        qd_main, lambda_d_main = 30.0, 0.88
        q_loss = loss
        q_ev_main = (qd_main - q_loss) * lambda_d_main
        q_d_main = qd_main * lambda_d_main
        for ref in HDDT_REFERENCES:
            did = ref["id"]
            c_d = fnum(h["HFO"]) / route_distance_historical if did == "Historical_HFO" else float(ref["kgCO2_per_km"])
            for scope in ("A", "B"):
                c_b = (eb["scope_a"] if scope == "A" else eb["scope_b"]) / dist
                c_o = (eo["scope_a"] if scope == "A" else eo["scope_b"]) / dist
                r_v_b, r_v_o = 1 - c_b / c_d, 1 - c_o / c_d
                r_t_b = 1 - (c_b / c_d) * q_d_main / q_ev_main
                r_t_o = 1 - (c_o / c_d) * q_d_main / q_ev_main
                threshold_b = (c_b / c_d) * qd_main / (qd_main - q_loss)
                threshold_o = (c_o / c_d) * qd_main / (qd_main - q_loss)
                baseline_a_ratio = 1 - ((eb["scope_a"] / dist) / c_d) * qd_main / (qd_main - q_loss)
                baseline_b_ratio = 1 - ((eb["scope_b"] / dist) / c_d) * qd_main / (qd_main - q_loss)
                ocp_a_ratio = 1 - ((eo["scope_a"] / dist) / c_d) * qd_main / (qd_main - q_loss)
                ocp_b_ratio = 1 - ((eo["scope_b"] / dist) / c_d) * qd_main / (qd_main - q_loss)
                parity_rows = {
                    "走廊编号": rid, "走廊名称": str(o["route_name"]), "柴油基准ID": did,
                    "柴油基准名称": ref["label"], "排放口径": f"Scope {scope}",
                    "柴油车辆公里排放_kgCO2_per_km": c_d,
                    "SOC基线HBET车辆公里排放_kgCO2_per_km": c_b,
                    "OCP_HBET车辆公里排放_kgCO2_per_km": c_o,
                    "Q_D条件性参考最大有效载荷_t": qd_main, "载荷损失_t": q_loss,
                    "柴油装载率_lambda_D": lambda_d_main, "HBET装载率_lambda_E": lambda_d_main,
                    "柴油实际运输货重_t": q_d_main, "HBET条件性实际货重_t": q_ev_main,
                    "车辆公里减排优势门槛_同装载率_pct": q_loss / qd_main * 100,
                    "SOC基线车辆公里减排率_pct": r_v_b * 100, "OCP车辆公里减排率_pct": r_v_o * 100,
                    "SOC基线吨公里排放_kgCO2_per_tkm": c_b / q_ev_main,
                    "OCP吨公里排放_kgCO2_per_tkm": c_o / q_ev_main,
                    "柴油吨公里排放_kgCO2_per_tkm": c_d / q_d_main,
                    "SOC基线吨公里减排率_pct": r_t_b * 100, "OCP吨公里减排率_pct": r_t_o * 100,
                    "SOC基线所需最低lambdaE_lambdaD": threshold_b,
                    "OCP所需最低lambdaE_lambdaD": threshold_o,
                    "SOC基线等装载率允许最大载荷损失_t": qd_main * r_v_b,
                    "OCP等装载率允许最大载荷损失_t": qd_main * r_v_o,
                    "SOC基线平价余量_车辆减排减载荷门槛_pp": (r_v_b - q_loss / qd_main) * 100,
                    "OCP平价余量_车辆减排减载荷门槛_pp": (r_v_o - q_loss / qd_main) * 100,
                    "SOC基线吨公里分类": classification(r_t_b), "OCP吨公里分类": classification(r_t_o),
                    "SOC基线ScopeA转ScopeB分类变化": "变化" if classification(baseline_a_ratio) != classification(baseline_b_ratio) else "无变化",
                    "OCP_ScopeA转ScopeB分类变化": "变化" if classification(ocp_a_ratio) != classification(ocp_b_ratio) else "无变化",
                }
                payload_rows.append(parity_rows)

        for qd_s in QD_SCENARIOS_T:
            if qd_s <= q_loss:
                continue
            for ld in LOAD_FACTORS_D:
                for rel in RELATIVE_EV_LOAD:
                    le = ld * rel
                    cargo_d, cargo_e = qd_s * ld, (qd_s - q_loss) * le
                    for scope in ("A", "B"):
                        c_b = (eb["scope_a"] if scope == "A" else eb["scope_b"]) / dist
                        c_o = (eo["scope_a"] if scope == "A" else eo["scope_b"]) / dist
                        for ref in HDDT_REFERENCES:
                            c_d = fnum(h["HFO"]) / route_distance_historical if ref["id"] == "Historical_HFO" else float(ref["kgCO2_per_km"])
                            threshold_b = (c_b / c_d) * qd_s / (qd_s - q_loss)
                            threshold_o = (c_o / c_d) * qd_s / (qd_s - q_loss)
                            payload_rows.append({
                                "分析类型": "载荷与装载率敏感性",
                                "走廊编号": rid, "走廊名称": str(o["route_name"]), "柴油基准ID": ref["id"],
                                "柴油基准名称": ref["label"], "排放口径": f"Scope {scope}",
                                "Q_D条件性参考载荷_t": qd_s, "模型载荷损失_t": q_loss,
                                "lambda_D": ld, "lambda_E": le, "lambda_E_over_lambda_D": rel,
                                "柴油条件性货重_t": cargo_d, "电动条件性货重_t": cargo_e,
                                "柴油车辆公里排放_kgCO2_per_km": c_d,
                                "SOC基线HBET车辆公里排放_kgCO2_per_km": c_b,
                                "OCP_HBET车辆公里排放_kgCO2_per_km": c_o,
                                "柴油吨公里排放_kgCO2_per_tkm": c_d / cargo_d,
                                "SOC基线吨公里排放_kgCO2_per_tkm": c_b / cargo_e,
                                "OCP吨公里排放_kgCO2_per_tkm": c_o / cargo_e,
                                "SOC基线最低相对装载率平价门槛": threshold_b,
                                "OCP最低相对装载率平价门槛": threshold_o,
                                "SOC基线吨公里减排优势": (c_b / cargo_e) < (c_d / cargo_d),
                                "OCP吨公里减排优势": (c_o / cargo_e) < (c_d / cargo_d),
                                "评价说明": "固定Goal13车辆公里能耗后处理；载荷、装载率不反馈到行驶能耗。",
                            })

    # Reconcile Goal23 previously saved current emissions to independent recomputation.
    current23_by_key = current_goal23.set_index("route_id")
    current_reconcile: list[float] = []
    for r in current_rows:
        x = current23_by_key.loc[r["走廊编号"]]
        current_reconcile.extend([
            abs(r["SOC基线ScopeA车辆公里排放_kgCO2_per_km"] - fnum(x["SOC阈值基线核验车辆公里排放_kgCO2_per_km"])),
            abs(r["OCP_ScopeA车辆公里排放_kgCO2_per_km"] - fnum(x["OCP核验车辆公里排放_kgCO2_per_km"])),
        ])
    if max(current_reconcile) > 1e-8:
        raise ValueError(f"Independent Goal23 Scope A does not reconcile; max diff={max(current_reconcile)}")
    if max(q_pair_errors) > 1e-4:
        raise ValueError(f"Baseline/OCP total battery-side charge differs by up to {max(q_pair_errors)} kWh.")

    # Historical comparison rows are written first as a durable checkpoint.
    atomic_csv(OUT / "historical_vs_current_emission_audit.csv", historical_rows)
    atomic_csv(OUT / "initial_battery_energy_accounting.csv", initial_rows)
    atomic_csv(OUT / "province_energy_emission_cost_detail.csv", province_rows)
    progress(state, "historical_and_initial_energy_audit", "历史ET/ET+OCP拆分、起点净库存归属及逐省电量第一批结果已保存。", [
        "historical_vs_current_emission_audit.csv", "initial_battery_energy_accounting.csv", "province_energy_emission_cost_detail.csv"])

    # Diesel source and accounting-boundary evidence.
    diesel_audit = [
        {
            "基准ID": "Historical_HFO", "本分析用途": "仅历史复现/对照，不作为已验证柴油因子",
            "排放值或参数": "逐走廊读取p3a_2.csv中的HFO列；p3b/HFO.csv另有HFO_km列",
            "单位": "HFO列按单程kgCO2处理以复现历史表；列名来源未说明",
            "年份": "无法确认", "覆盖车辆": "原论文历史柴油基准，车型/载荷边界未完整说明",
            "数值来源": str(hist_path), "生成程序/参数证据": "未找到HFO列生成程序或其燃油消耗率、排放因子映射；不推测HFO字面含义。",
            "范围": "是否为尾气/WTW/是否含制造无法确认",
            "状态": "历史结果存在；因子与边界不可追溯",
            "URL": "",
        },
        {
            "基准ID": "HFO_base_cost_only", "本分析用途": "仅说明项目成本模型参数，不用于排放基准",
            "排放值或参数": 0.33, "单位": "L/km", "年份": "未注明",
            "覆盖车辆": "HFO_base.py设置的柴油成本情景，是否为特定车型未说明",
            "数值来源": str(diesel_cost_code_path), "生成程序/参数证据": "DIESEL_PARAMS.fuel_consumption_L_per_km；代码用于柴油成本UEC计算，不含CO2排放计算。",
            "范围": "不含排放因子，不能独立生成CO2基准",
            "状态": "已核实成本输入，不用于本次排放主结果",
            "URL": "",
        },
    ]
    for ref in HDDT_REFERENCES[1:]:
        diesel_audit.append({
            "基准ID": ref["id"], "本分析用途": "可追溯柴油车辆公里CO2参考情景",
            "排放值或参数": ref["kgCO2_per_km"], "单位": "kg CO2/km",
            "年份": str(ref["year"]), "覆盖车辆": "46,000–49,000 kg GCW牵引列车类",
            "数值来源": "ICCT, Driving with cleaner engines: The evolution of diesel heavy-duty vehicles in China, 2014–2024, Figure 7",
            "生成程序/参数证据": ref["note"],
            "范围": "类型核准车辆运行CO2；不含柴油上游生产/运输、车辆制造及其他温室气体；非逐路线实测。",
            "状态": "可追溯参考；主基准为2024销量加权均值",
            "URL": ref["url"],
        })
    atomic_csv(OUT / "diesel_emission_source_audit.csv", diesel_audit)

    boundary_rows = [
        ["沿途电网购电发电相关CO2", "包含；历史算法为电池侧q乘项目旧因子", "Included；q/eta乘2023省级因子（西藏用既有代理）", "Included；沿途部分同Scope A", "沿途充电站省份逐站分配；官方因子不代表小时边际排放"],
        ["初始车载电池净库存下降的电力排放", "历史未保存初末SOC，不能确认/重算", "Excluded", "Included as scenario allocation；(E0−Eend)/eta乘起点省份因子", "无出发前充电原始记录；Scope B是起点电网归属情景，不是观测"],
        ["终端电池剩余库存", "历史终端SOC未保存", "不单列；沿途排放按购电量", "通过E0−Eend的净库存记账保留", "终端剩余电量不作为本次行驶消耗重复计费"],
        ["柴油车辆运行CO2", "历史HFO列含义和排放边界未追溯", "不适用电动方案；新比较采用ICCT类型核准46–49t参考", "同左", "柴油参考是车辆公里TTW/型式核准运行CO2；不是完整WTW"],
        ["充电器效率/充电损失", "原co2_3a.py用q×EF，未折算q/eta", "Included through q/eta grid purchase", "Included through q/eta", "eta来自truck.json=0.95；该边界包含模型充电效率折算，不含另行T&D损失"],
        ["电池制造与更换", "原p3a_2023的Abs_Battery可核实为120 kg/kWh×750 kWh/1,000,000 km=0.09 kg/km；优化总值含该项", "Excluded", "Excluded", "仅历史拆分列/同等0.09情景可另行核对，不混入运行能源主结果"],
        ["柴油开采、炼制、运输、分配", "HFO原边界未知", "Excluded", "Excluded", "ICCT参考不提供本研究所需完整柴油上游因子"],
        ["车辆制造及报废", "Excluded/未见项目计算", "Excluded", "Excluded", "不属于本次运行能源CO2评价"],
        ["充电站、储能、电网升级建设", "Excluded/未见纳入Fig.3运行CO2", "Excluded", "Excluded", "基础设施建造排放未计算"],
        ["CH4、N2O等非CO2气体/CO2e", "未能确认；数据表以CO2字段记录", "Excluded", "Excluded", "本报告只称CO2，不称CO2e或全生命周期排放"],
    ]
    boundary_df = pd.DataFrame(boundary_rows, columns=["排放阶段", "历史Fig3边界", "最新口径A_途中购电", "最新口径B_起点库存情景", "边界说明"])
    atomic_csv(OUT / "emission_accounting_boundary.csv", boundary_df)
    progress(state, "diesel_and_boundary_audit", "柴油基准证据和三种边界对照已写入。", ["diesel_emission_source_audit.csv", "emission_accounting_boundary.csv"])

    # Vehicle-km / tonne-km harmonized tables and freight-service parity sensitivities.
    current_by_id = {x["走廊编号"]: x for x in current_rows}
    hist_raw_by_id = old_hist.set_index("route_id").to_dict("index")
    vehicle_rows: list[dict] = []
    tonne_rows: list[dict] = []
    parity_base_rows = payload_rows[:]  # base parity rows have already been appended.
    for rid in sorted(ocp_ids, key=lambda x: int(x[1:])):
        cur = current_by_id[rid]
        h = hist_raw_by_id[rid]
        dh = fnum(h["Distance_km"])
        c_hist = fnum(h["HFO"]) / dh
        for ref in HDDT_REFERENCES:
            c_d = c_hist if ref["id"] == "Historical_HFO" else float(ref["kgCO2_per_km"])
            baseA = cur["SOC基线ScopeA车辆公里排放_kgCO2_per_km"]
            ocpA = cur["OCP_ScopeA车辆公里排放_kgCO2_per_km"]
            baseB = cur["SOC基线ScopeB车辆公里排放_kgCO2_per_km"]
            ocpB = cur["OCP_ScopeB车辆公里排放_kgCO2_per_km"]
            row = {
                "走廊编号": rid, "走廊名称": cur["走廊名称"], "距离_km": cur["距离_km"],
                "柴油基准ID": ref["id"], "柴油基准名称": ref["label"],
                "柴油HDDT车辆公里CO2_kg_per_km": c_d,
                "SOC阈值HBET_scopeA_kgCO2_per_km": baseA,
                "OCP_HBET_scopeA_kgCO2_per_km": ocpA,
                "SOC阈值HBET_scopeB_kgCO2_per_km": baseB,
                "OCP_HBET_scopeB_kgCO2_per_km": ocpB,
                "SOC阈值HBET_scopeA减排率_pct": (1 - baseA / c_d) * 100,
                "OCP_HBET_scopeA减排率_pct": (1 - ocpA / c_d) * 100,
                "SOC阈值HBET_scopeB减排率_pct": (1 - baseB / c_d) * 100,
                "OCP_HBET_scopeB减排率_pct": (1 - ocpB / c_d) * 100,
                "scopeB相对scopeA初始库存排放增量_SOC基线_kgCO2_per_km": baseB - baseA,
                "scopeB相对scopeA初始库存排放增量_OCP_kgCO2_per_km": ocpB - ocpA,
                "柴油范围说明": ref["note"],
            }
            vehicle_rows.append(row)
            qd, ld, loss = 30.0, 0.88, cur["载荷损失_t"]
            freight_d, freight_e = qd * ld, (qd - loss) * ld
            tkm = {
                "走廊编号": rid, "走廊名称": cur["走廊名称"], "距离_km": cur["距离_km"],
                "柴油基准ID": ref["id"], "柴油基准名称": ref["label"],
                "Q_D条件性最大有效载荷_t": qd, "载荷损失_t": loss,
                "lambda_D=lambda_E": ld, "柴油条件性实际货重_t": freight_d,
                "HBET条件性实际货重_t": freight_e,
                "柴油车辆公里排放_kgCO2_per_km": c_d,
                "SOC阈值ScopeA车辆公里排放_kgCO2_per_km": baseA,
                "OCP_ScopeA车辆公里排放_kgCO2_per_km": ocpA,
                "SOC阈值ScopeB车辆公里排放_kgCO2_per_km": baseB,
                "OCP_ScopeB车辆公里排放_kgCO2_per_km": ocpB,
                "柴油ScopeA_B吨公里排放_kgCO2_per_tkm": c_d / freight_d,
                "SOC阈值HBET_scopeA_tkm_kgCO2_per_tkm": baseA / freight_e,
                "OCP_HBET_scopeA_tkm_kgCO2_per_tkm": ocpA / freight_e,
                "SOC阈值HBET_scopeB_tkm_kgCO2_per_tkm": baseB / freight_e,
                "OCP_HBET_scopeB_tkm_kgCO2_per_tkm": ocpB / freight_e,
                "SOC阈值scopeA吨公里减排率_pct": (1 - (baseA / freight_e) / (c_d / freight_d)) * 100,
                "OCP_scopeA吨公里减排率_pct": (1 - (ocpA / freight_e) / (c_d / freight_d)) * 100,
                "SOC阈值scopeB吨公里减排率_pct": (1 - (baseB / freight_e) / (c_d / freight_d)) * 100,
                "OCP_scopeB吨公里减排率_pct": (1 - (ocpB / freight_e) / (c_d / freight_d)) * 100,
                "OCP相较SOC基线_scopeB吨公里排放变化_pct": (ocpB / baseB - 1) * 100,
                "等效货运服务参数类型": "条件性评价情景：QD=30 t、lambdaD=lambdaE=0.88；不是路线实测载荷。",
            }
            tonne_rows.append(tkm)

    # Separate parity file: base case rows only (2 modes x references x scope per route).
    parity_base_rows = [r for r in payload_rows if r.get("分析类型") != "载荷与装载率敏感性"]
    atomic_csv(OUT / "harmonized_vehicle_km_emissions.csv", vehicle_rows)
    atomic_csv(OUT / "harmonized_tonne_km_emissions.csv", tonne_rows)
    atomic_csv(OUT / "emission_parity_and_payload_analysis.csv", parity_base_rows)
    atomic_csv(OUT / "payload_loading_factor_sensitivity.csv", [r for r in payload_rows if r.get("分析类型") == "载荷与装载率敏感性"])
    progress(state, "harmonized_emissions_and_payload", "Scope A/B的车辆公里、吨公里及载荷/装载率平价表已保存。", [
        "harmonized_vehicle_km_emissions.csv", "harmonized_tonne_km_emissions.csv",
        "emission_parity_and_payload_analysis.csv", "payload_loading_factor_sensitivity.csv"])

    # Cost-emission tradeoff and province-by-province source attribution.
    cost_rows: list[dict] = []
    tradeoff_detail: list[dict] = []
    base_province = {}
    ocp_province = {}
    for p in province_rows:
        k = (p["走廊编号"], p["运行方案"], p["充电省份"])
        if "SOC阈值" in p["运行方案"]:
            base_province[k[0], k[2]] = p
        else:
            ocp_province[k[0], k[2]] = p
    for rid in sorted(ocp_ids, key=lambda x: int(x[1:])):
        o, b = ocp_by[rid], base_by[rid]
        cur = current_by_id[rid]
        provinces = sorted({p for rr, p in base_province if rr == rid} | {p for rr, p in ocp_province if rr == rid})
        for prov in provinces:
            bp = base_province.get((rid, prov), {})
            op = ocp_province.get((rid, prov), {})
            q_b = float(bp.get("估算网侧购电量_kWh", 0.0))
            q_o = float(op.get("估算网侧购电量_kWh", 0.0))
            e_b = float(bp.get("当前因子网侧购电排放_kgCO2", 0.0))
            e_o = float(op.get("当前因子网侧购电排放_kgCO2", 0.0))
            c_b_p = float(bp.get("模型计入充电电费_CNY", 0.0))
            c_o_p = float(op.get("模型计入充电电费_CNY", 0.0))
            factor = op.get("官方2023因子或既有西藏代理_kgCO2_per_kWh", bp.get("官方2023因子或既有西藏代理_kgCO2_per_kWh", math.nan))
            tradeoff_detail.append({
                "走廊编号": rid, "省份": prov, "当前网侧排放因子_kgCO2_per_kWh": factor,
                "SOC阈值网侧购电_kWh": q_b, "OCP网侧购电_kWh": q_o,
                "网侧购电量变化_OCP减基线_kWh": q_o - q_b,
                "SOC阈值沿途购电排放_kgCO2": e_b, "OCP沿途购电排放_kgCO2": e_o,
                "沿途排放变化_OCP减基线_kgCO2": e_o - e_b,
                "SOC阈值模型电费_CNY": c_b_p, "OCP模型电费_CNY": c_o_p,
                "模型电费变化_OCP减基线_CNY": c_o_p - c_b_p,
                "归因说明": "逐省购电空间分布变化乘以该省平均CO2因子；两个方案总电池侧充电量经核验相同。",
            })
        cost_diff = fnum(o["UEC_yuan_per_km"]) - fnum(b["baseline_UEC_yuan_per_km"])
        em_diff = cur["OCP_ScopeB车辆公里排放_kgCO2_per_km"] - cur["SOC基线ScopeB车辆公里排放_kgCO2_per_km"]
        cost_state = "下降" if cost_diff < -1e-10 else "上升" if cost_diff > 1e-10 else "相同"
        em_state = "下降" if em_diff < -1e-10 else "上升" if em_diff > 1e-10 else "相同"
        if cost_state == "相同" or em_state == "相同":
            quadrant = f"成本{cost_state}、排放{em_state}"
        else:
            quadrant = f"成本{cost_state}、排放{em_state}"
        cost_rows.append({
            "走廊编号": rid, "走廊名称": cur["走廊名称"], "距离_km": cur["距离_km"],
            "SOC阈值基线UEC_CNY_per_km": fnum(b["baseline_UEC_yuan_per_km"]),
            "容量修正OCP_UEC_CNY_per_km": fnum(o["UEC_yuan_per_km"]),
            "OCP减基线UEC_CNY_per_km": cost_diff,
            "OCP相对基线UEC变化_pct": cost_diff / fnum(b["baseline_UEC_yuan_per_km"]) * 100,
            "基线充电电费_CNY": fnum(b["baseline_charge_electricity_cost_yuan"]),
            "OCP充电电费_CNY": fnum(o["energy_cost_yuan"]),
            "基线网服费用_CNY": fnum(b["baseline_grid_service_cost_yuan"]),
            "OCP网服费用_CNY": fnum(o["grid_cost_yuan"]),
            "基线电池折旧_CNY": fnum(b["baseline_battery_cost_yuan"]),
            "OCP电池折旧_CNY": fnum(o["batt_cost_yuan"]),
            "基线货运损失_CNY": fnum(b["baseline_cargo_loss_cost_yuan"]),
            "OCP货运损失_CNY": fnum(o["cargo_cost_yuan"]),
            "基线总电池侧充电量_kWh": fnum(b["baseline_total_charged_kWh"]),
            "OCP总电池侧充电量_kWh": fnum(o["charged_energy_kWh"]),
            "基线估算网侧购电量_kWh": fnum(b["baseline_total_charged_kWh"]) / eta,
            "OCP估算网侧购电量_kWh": fnum(o["charged_energy_kWh"]) / eta,
            "基线正充电停靠次数": int(b["baseline_charge_count"]),
            "OCP正充电停靠次数": int(o["num_charge_events"]),
            "基线运输时间_h": fnum(b["baseline_transport_time_h"]),
            "OCP运输时间_h": fnum(o["total_time_h"]),
            "基线终端电量_kWh": fnum(b["baseline_terminal_SOC_kWh"]),
            "OCP终端电量_kWh": fnum(o["terminal_SOC_kWh"]),
            "基线电量加权平均购电因子_kgCO2_per_kWh": cur["SOC基线ScopeA途中购电排放_kgCO2"] / cur["途中网侧购电量_SOC基线_kWh"],
            "OCP电量加权平均购电因子_kgCO2_per_kWh": cur["OCP_ScopeA途中购电排放_kgCO2"] / cur["途中网侧购电量_OCP_kWh"],
            "基线模型应用的电量加权电价_CNY_per_battery_kWh": fnum(b["baseline_charge_electricity_cost_yuan"]) / fnum(b["baseline_total_charged_kWh"]),
            "OCP模型应用的电量加权电价_CNY_per_battery_kWh": fnum(o["energy_cost_yuan"]) / fnum(o["charged_energy_kWh"]),
            "基线ScopeA途中购电排放_kgCO2_per_km": cur["SOC基线ScopeA车辆公里排放_kgCO2_per_km"],
            "OCP_ScopeA途中购电排放_kgCO2_per_km": cur["OCP_ScopeA车辆公里排放_kgCO2_per_km"],
            "基线ScopeB完整能源排放_kgCO2_per_km": cur["SOC基线ScopeB车辆公里排放_kgCO2_per_km"],
            "OCP_ScopeB完整能源排放_kgCO2_per_km": cur["OCP_ScopeB车辆公里排放_kgCO2_per_km"],
            "OCP减基线ScopeB排放变化_kgCO2_per_km": em_diff,
            "排放变化_pct": em_diff / cur["SOC基线ScopeB车辆公里排放_kgCO2_per_km"] * 100,
            "经济与环境分类": quadrant,
            "范围说明": "UEC为车辆级口径；ScopeB起点电量为归属情景；未包含基础设施CAPEX。",
            "总电量核对差_OCP减基线_kWh": fnum(o["charged_energy_kWh"]) - fnum(b["baseline_total_charged_kWh"]),
        })
    atomic_csv(OUT / "cost_emission_tradeoff_analysis.csv", cost_rows)
    atomic_csv(OUT / "province_cost_emission_tradeoff_detail.csv", tradeoff_detail)
    progress(state, "cost_emission_tradeoff", "逐走廊UEC、碳排放、充电省份分布和成本/排放分类已保存。", [
        "cost_emission_tradeoff_analysis.csv", "province_cost_emission_tradeoff_detail.csv"])

    # Compact audit of source parameter definitions and source path/URL references.
    sources_md = f"""# Goal 23 Supplement 参数与数据来源\n\n核查及后处理日期：2026-12-03。脚本：`goal23_supplement_analysis.py`。不调用优化器。\n\n## 运行方案与能源参数\n\n- 最新OCP逐站计划：`{OCP_DIR}` 中的35个 `charging_*.csv`，与 `{ocp_summary_path}` 按G编号配对。\n- SOC阈值规则基线汇总和逐节点充电记录：`{baseline_summary_path}`、`{baseline_detail_path}`。基线是确定性SOC规则模拟，不是MILP。\n- 车辆参数：`{truck_path}`，Cap={cap:g} kWh，SOC0={soc0/cap:.2f}，SOCmin={socmin:.2f}，eta={eta:.3f}，基础能耗={energy_base:g} kWh/km；基线/OCP继承Goal13载荷分档。\n- 起点省份：从 `{ROUTE_DIR}` 各走廊里程0节点读取。未找到出发前实际充电/储能来源记录。Scope B按净库存下降 `(E_initial-E_terminal)/eta` 乘路线起点省级因子分配；终端高于初始时净库存项按负值抵扣。\n\n## 电力因子\n\nGoal 1核验表：`{official_factor_path}`；官方来源为[生态环境部、国家统计局2023年省级电力CO2排放因子公告](https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202512/t20251231_1139517.html)。该公告说明这些因子供核算电力消费CO2排放参考；本表对应年度省级平均因子。Xizang无同表官方省值，本项目沿用Goal 9/11的西南地区代理0.2472 kg CO2/kWh，标作代理，不称官方西藏因子。\n\n旧因子表：`{old_factor_path}`；与官方表存在历史差异，旧原程序西藏取Mid情景0.2268；缺值时使用 `co2_3a.py` 的default 0.5703。\n\n## 柴油参考\n\n主参考为ICCT *Driving with cleaner engines: The evolution of diesel heavy-duty vehicles in China, 2014–2024*，Figure 7：46,000–49,000 kg GCW牵引列车2024年销量加权CO2均值为1,018 g/km（1.018 kg/km）。报告说明此类别按类型核准车型排放，并将燃料消耗数据按2,600 g CO2/L转换为CO2；这是车型运行尾气/型式核准参考，不是本项目路线实测，也不含柴油上游。来源：[ICCT报告 Figure 7 页面](https://theicct.org/wp-content/uploads/2025/11/ID-457-%E2%80%93-China-diesel-HDVs_report_final.pdf#page=17)。\n\n同图Stage 3/Stage 4限值参考线1.020/0.900 kg CO2/km保留为情景比较，不解释为车队实测均值。原论文 `p3a_2.csv` 的HFO按历史列名保留，但定义、燃耗和排放边界未找到生成证据。`HFO_base.py` 的0.33 L/km仅为成本计算输入，不含排放因子，故不拿它替代历史HFO。\n\n## 载荷与装载率情景\n\n`{payload_sources_path}` 总结Goal 19已核查资料：Q_D=30 t及29.70–31.23 t来自未匹配车型部件的条件性质量情景，不是核准实车有效载荷；lambda=0.88取自该资料所列中国全国货车平台HFT样本结果，0.87为高速HFT比较数据，两者均非35条走廊实测。lambdaE/lambdaD=0.70–1.10是分析网格，非实测。原模型载荷损失按小于1000 km为2 t、1000至小于2000 km为3.5 t、不小于2000 km为5 t。\n\n## 成本与碳排放对接\n\nUEC读取Goal13基线/OCP汇总。模型应用的加权电价用逐站电费除以电池侧充电量还原；Goal13成本口径沿用其现有实现，电费表不再乘以1/eta。本报告不把此加权单价称为实际网侧计费单价；碳核算网侧电量按q/eta。基础设施CAPEX未计入车辆UEC。\n"""
    sources_md = sources_md.replace(
        "未找到出发前实际充电/储能来源记录。Scope B按",
        "G3的km=0省份缺失，使用首个已标注60 km节点Fujian作为起点因子代理；未找到出发前实际充电/储能来源记录。Scope B按",
    )
    atomic_text(OUT / "emission_parameter_sources.md", sources_md)

    # Aggregate result statistics and core checks.
    curr_df = pd.DataFrame(current_rows)
    cost_df = pd.DataFrame(cost_rows)
    vkm_df = pd.DataFrame(vehicle_rows)
    tkm_df = pd.DataFrame(tonne_rows)
    sens_df = pd.DataFrame([r for r in payload_rows if r.get("分析类型") == "载荷与装载率敏感性"])
    main_diesel_id = "ICCT_2024_46_49t"
    main_tkm = tkm_df.loc[tkm_df["柴油基准ID"].eq(main_diesel_id)]
    current_vkm_main = vkm_df.loc[vkm_df["柴油基准ID"].eq(main_diesel_id)]
    hfo_data = [hist_by[x] for x in sorted(hist_by, key=lambda x: int(x[1:]))]
    hist_un_count = sum(fnum(r["ET"]) < fnum(r["HFO"]) for r in hfo_data)
    hist_ocp_count = sum(fnum(r["ET+OCP"]) < fnum(r["HFO"]) for r in hfo_data)
    hist_reduction = [(fnum(r["ET"]) - fnum(r["ET+OCP"])) / fnum(r["ET"]) * 100 for r in hfo_data]
    batt_mfg_per_km = battery_mfg_factor * cap / battery_life_km
    mean_base_a = curr_df["SOC基线ScopeA车辆公里排放_kgCO2_per_km"].mean()
    mean_ocp_a = curr_df["OCP_ScopeA车辆公里排放_kgCO2_per_km"].mean()
    mean_base_b = curr_df["SOC基线ScopeB车辆公里排放_kgCO2_per_km"].mean()
    mean_ocp_b = curr_df["OCP_ScopeB车辆公里排放_kgCO2_per_km"].mean()
    base_total = curr_df["SOC基线ScopeB车辆公里排放_kgCO2_per_km"].to_numpy()
    ocp_total = curr_df["OCP_ScopeB车辆公里排放_kgCO2_per_km"].to_numpy()
    delta_emission = ocp_total - base_total
    baseline_uec = cost_df["SOC阈值基线UEC_CNY_per_km"].to_numpy()
    ocp_uec = cost_df["容量修正OCP_UEC_CNY_per_km"].to_numpy()
    delta_cost = ocp_uec - baseline_uec
    quadrants = {}
    for c, e in zip(delta_cost, delta_emission):
        cs = "降低" if c < -1e-10 else "上升" if c > 1e-10 else "相同"
        es = "降低" if e < -1e-10 else "上升" if e > 1e-10 else "相同"
        label = f"成本{cs}、排放{es}"
        quadrants[label] = quadrants.get(label, 0) + 1

    def competitive_counts(df: pd.DataFrame, ref_id: str, scope: str) -> dict:
        v = df.loc[(df["柴油基准ID"] == ref_id)]
        if "scopeA" in scope:
            bcol, ocol = "SOC阈值HBET_scopeA减排率_pct", "OCP_HBET_scopeA减排率_pct"
        else:
            bcol, ocol = "SOC阈值HBET_scopeB减排率_pct", "OCP_HBET_scopeB减排率_pct"
        return {"baseline": int((v[bcol] > 1e-10).sum()), "ocp": int((v[ocol] > 1e-10).sum())}

    parity_main = pd.DataFrame(parity_base_rows)
    main_scope_b_parity = parity_main.loc[(parity_main["柴油基准ID"] == main_diesel_id) & (parity_main["排放口径"] == "Scope B")]
    baseline_tkm_count = int((main_scope_b_parity["SOC基线吨公里分类"] == "低于柴油参考（具车辆/吨公里排放优势）").sum())
    ocp_tkm_count = int((main_scope_b_parity["OCP吨公里分类"] == "低于柴油参考（具车辆/吨公里排放优势）").sum())
    baseline_to_ocp_gain = int(((main_scope_b_parity["SOC基线吨公里分类"] != "低于柴油参考（具车辆/吨公里排放优势）") & (main_scope_b_parity["OCP吨公里分类"] == "低于柴油参考（具车辆/吨公里排放优势）")).sum())
    baseline_to_ocp_loss = int(((main_scope_b_parity["SOC基线吨公里分类"] == "低于柴油参考（具车辆/吨公里排放优势）") & (main_scope_b_parity["OCP吨公里分类"] != "低于柴油参考（具车辆/吨公里排放优势）")).sum())
    emissions_ratio_means = {
        "baseline_scopeA_mean_kg_per_km": float(mean_base_a),
        "ocp_scopeA_mean_kg_per_km": float(mean_ocp_a),
        "ocp_vs_baseline_scopeA_mean_ratio_pct": float((mean_ocp_a / mean_base_a - 1) * 100),
        "baseline_scopeB_mean_kg_per_km": float(mean_base_b),
        "ocp_scopeB_mean_kg_per_km": float(mean_ocp_b),
        "ocp_vs_baseline_scopeB_mean_ratio_pct": float((mean_ocp_b / mean_base_b - 1) * 100),
        "mean_routewise_scopeB_change_pct": float((((ocp_total / base_total) - 1) * 100).mean()),
        "ocp_lower_routes_scopeB": int((delta_emission < -1e-10).sum()),
        "ocp_higher_routes_scopeB": int((delta_emission > 1e-10).sum()),
        "ocp_equal_routes_scopeB": int((abs(delta_emission) <= 1e-10).sum()),
        "scopeB_main_benchmark_tkm_competitive_baseline": baseline_tkm_count,
        "scopeB_main_benchmark_tkm_competitive_ocp": ocp_tkm_count,
        "ocp_gain_tkm_routes_vs_baseline": baseline_to_ocp_gain,
        "ocp_lost_tkm_routes_vs_baseline": baseline_to_ocp_loss,
    }
    q_base_total = curr_df["途中网侧购电量_SOC基线_kWh"].sum()
    q_ocp_total = curr_df["途中网侧购电量_OCP_kWh"].sum()
    q_weight_factor_base = curr_df["SOC基线ScopeA途中购电排放_kgCO2"].sum() / q_base_total
    q_weight_factor_ocp = curr_df["OCP_ScopeA途中购电排放_kgCO2"].sum() / q_ocp_total
    metrics = {
        "historical_original_HFO_unoptimized_competitive_corridors": hist_un_count,
        "historical_original_HFO_OCP_competitive_corridors": hist_ocp_count,
        "historical_OCP_reduction_range_percent": [float(min(hist_reduction)), float(max(hist_reduction))],
        "historical_p3a_ETplusOCP_vs_p3a_2023_max_abs_kg": float(pd.DataFrame(historical_rows)["历史ETplusOCP与p3a2023合计差_kgCO2"].abs().max()),
        "current_scopeA_and_scopeB_means": emissions_ratio_means,
        "current_scopeA_factor_weighted_kg_per_grid_kWh": {"SOC_threshold": float(q_weight_factor_base), "OCP": float(q_weight_factor_ocp)},
        "current_charge_total_battery_side_sum_kWh": {"SOC_threshold": float(curr_df["途中电池侧充电量_SOC基线_kWh"].sum()), "OCP": float(curr_df["途中电池侧充电量_OCP_kWh"].sum())},
        "current_charge_total_grid_side_sum_kWh": {"SOC_threshold": float(q_base_total), "OCP": float(q_ocp_total)},
        "current_start_terminal_energy": {"Cap_kWh": cap, "initial_kWh_min_max": [float(curr_df["初始电量_kWh"].min()), float(curr_df["初始电量_kWh"].max())], "terminal_kWh_min_max": [float(curr_df["终端电量_kWh"].min()), float(curr_df["终端电量_kWh"].max())], "eta": eta, "start_energy_source_records": 0},
        "energy_balance_max_abs_residual_kWh": float(max(energy_balance_errors)),
        "paired_strategy_max_charge_energy_diff_kWh": float(max(q_pair_errors)),
        "paired_strategy_max_initial_terminal_mismatch_kWh": float(max(terminal_errors)),
        "independent_scopeA_reconciliation_max_abs_kg_per_km": float(max(current_reconcile)),
        "battery_manufacturing_overlay_kgCO2_per_km": batt_mfg_per_km,
        "cost_emission_quadrants": quadrants,
        "economic_cost_UEC_mean_CNY_per_km": {"SOC_threshold": float(cost_df["SOC阈值基线UEC_CNY_per_km"].mean()), "OCP": float(cost_df["容量修正OCP_UEC_CNY_per_km"].mean())},
        "mean_UEC_delta_OCP_minus_baseline_CNY_per_km": float(cost_df["OCP减基线UEC_CNY_per_km"].mean()),
        "input_fallbacks": {"Xizang_official_factor_proxy": XIZANG_OFFICIAL_PROXY, "legacy_factor_default_provinces": sorted(old_factor_fallbacks), "official_factor_missing_provinces": sorted(official_factor_fallbacks)},
        "hddt_benchmarks": [{k: v for k, v in r.items()} for r in HDDT_REFERENCES[1:]],
        "scope_definitions": {
            "A": "途中电池侧q除以eta并乘充电省份2023电力CO2平均因子",
            "B": "Scope A加(E_initial-E_terminal)/eta乘路线起点省份因子；仅为缺少真实起点充电记录时的库存归属情景",
        },
        "main_equal_freight_scenario": {"Q_D_t": 30.0, "lambda_D": 0.88, "lambda_E": 0.88, "note": "conditional scenario, not corridor observations or confirmed payload capacity"},
        "payload_sensitivity_row_count": int(len(sens_df)),
        "parity_main_rows": int(len(parity_base_rows)),
        "historical_plans_recoverable": False,
        "Goal11_G22_separate_experiment": "保留Goal23报告中既有Goal11结果，不与Goal13_SOC-threshold/OCP比较合并。",
    }

    # Report based on computed stats only; no inferred claims beyond checked evidence.
    hfo_base_stats = current_vkm_main
    comp_vkm = competitive_counts(current_vkm_main, main_diesel_id, "scopeB")
    tb = main_scope_b_parity
    changed_routes = tb.loc[tb["SOC基线吨公里分类"] != tb["OCP吨公里分类"], "走廊编号"].tolist()
    cost_down_em_down = quadrants.get("成本降低、排放降低", 0)
    cost_down_em_up = quadrants.get("成本降低、排放上升", 0)
    cost_up_em_down = quadrants.get("成本上升、排放降低", 0)
    cost_up_em_up = quadrants.get("成本上升、排放上升", 0)
    mean_charge_factor_change = q_weight_factor_ocp - q_weight_factor_base

    main_scope_a_parity = parity_main.loc[(parity_main["柴油基准ID"] == main_diesel_id) & (parity_main["排放口径"] == "Scope A")]
    baseline_tkm_scope_a_count = int((main_scope_a_parity["SOC基线吨公里分类"] == "低于柴油参考（具车辆/吨公里排放优势）").sum())
    ocp_tkm_scope_a_count = int((main_scope_a_parity["OCP吨公里分类"] == "低于柴油参考（具车辆/吨公里排放优势）").sum())
    vkm_scope_a_counts = competitive_counts(current_vkm_main, main_diesel_id, "scopeA")
    vkm_scope_b_counts = competitive_counts(current_vkm_main, main_diesel_id, "scopeB")
    a_to_b_baseline = main_scope_a_parity[["走廊编号", "SOC基线吨公里分类"]].merge(
        main_scope_b_parity[["走廊编号", "SOC基线吨公里分类"]], on="走廊编号", suffixes=("_A", "_B"))
    a_to_b_ocp = main_scope_a_parity[["走廊编号", "OCP吨公里分类"]].merge(
        main_scope_b_parity[["走廊编号", "OCP吨公里分类"]], on="走廊编号", suffixes=("_A", "_B"))
    baseline_scope_b_loss = a_to_b_baseline.loc[
        (a_to_b_baseline["SOC基线吨公里分类_A"] == "低于柴油参考（具车辆/吨公里排放优势）") &
        (a_to_b_baseline["SOC基线吨公里分类_B"] != "低于柴油参考（具车辆/吨公里排放优势）"), "走廊编号"].tolist()
    ocp_scope_b_loss = a_to_b_ocp.loc[
        (a_to_b_ocp["OCP吨公里分类_A"] == "低于柴油参考（具车辆/吨公里排放优势）") &
        (a_to_b_ocp["OCP吨公里分类_B"] != "低于柴油参考（具车辆/吨公里排放优势）"), "走廊编号"].tolist()
    threshold_cols = main_scope_b_parity[["SOC基线所需最低lambdaE_lambdaD", "OCP所需最低lambdaE_lambdaD"]]
    threshold_change = threshold_cols["OCP所需最低lambdaE_lambdaD"] - threshold_cols["SOC基线所需最低lambdaE_lambdaD"]
    threshold_lower_count = int((threshold_change < -1e-10).sum())
    threshold_higher_count = int((threshold_change > 1e-10).sum())
    threshold_equal_count = int((abs(threshold_change) <= 1e-10).sum())
    loading_base = sens_df.loc[
        (sens_df["柴油基准ID"] == main_diesel_id) & (sens_df["排放口径"] == "Scope B") &
        (sens_df["Q_D条件性参考载荷_t"] == 30.0) & (sens_df["lambda_D"] == 0.88)]
    loading_ratio_summary = []
    for rel in RELATIVE_EV_LOAD:
        g = loading_base.loc[loading_base["lambda_E_over_lambda_D"].eq(rel)]
        loading_ratio_summary.append({
            "lambda_E_over_lambda_D": rel,
            "baseline_competitive_corridors": int(g["SOC基线吨公里减排优势"].sum()),
            "ocp_competitive_corridors": int(g["OCP吨公里减排优势"].sum()),
        })
    qd_summary = []
    for qd_s in QD_SCENARIOS_T:
        g = sens_df.loc[
            (sens_df["柴油基准ID"] == main_diesel_id) & (sens_df["排放口径"] == "Scope B") &
            (sens_df["Q_D条件性参考载荷_t"] == qd_s) & (sens_df["lambda_D"] == 0.88) &
            (sens_df["lambda_E_over_lambda_D"] == 1.0)]
        qd_summary.append({
            "Q_D_t": qd_s,
            "baseline_competitive_corridors": int(g["SOC基线吨公里减排优势"].sum()),
            "ocp_competitive_corridors": int(g["OCP吨公里减排优势"].sum()),
        })
    goal11_summary = None
    if goal11_summary_candidates:
        g11 = read_csv(goal11_summary_candidates[0])
        g11row = g11.loc[g11["route_code"].astype(str).str.upper().eq("G22")]
        if len(g11row) == 1:
            gr = g11row.iloc[0]
            goal11_summary = {
                "route_km": fnum(gr["distance_km"]),
                "free_emissions_kg": fnum(gr["free_siting_grid_CO2_kg"]),
                "fixed_emissions_kg": fnum(gr["fixed_network_grid_CO2_kg"]),
                "free_minus_fixed_kg": fnum(gr["grid_CO2_difference_free_minus_fixed_kg"]),
                "free_emissions_kg_per_km": fnum(gr["free_siting_grid_CO2_kg"]) / fnum(gr["distance_km"]),
                "fixed_emissions_kg_per_km": fnum(gr["fixed_network_grid_CO2_kg"]) / fnum(gr["distance_km"]),
                "charge_energy_free_kwh": fnum(gr["free_siting_battery_charge_kwh"]),
                "charge_energy_fixed_kwh": fnum(gr["fixed_network_battery_charge_kwh"]),
            }
    scope_b_initial_increment = mean_base_b - mean_base_a
    hist_audit_df = pd.DataFrame(historical_rows)
    avg_efficiency_correction_per_km = {
        "SOC_threshold": float((hist_audit_df["SOC基线当前旧因子q除效率口径_kgCO2"] - hist_audit_df["SOC基线当前旧因子电池侧q口径_kgCO2"]).div(hist_audit_df["Goal13当前距离_km"]).mean()),
        "OCP": float((hist_audit_df["OCP当前旧因子q除效率口径_kgCO2"] - hist_audit_df["OCP当前旧因子电池侧q口径_kgCO2"]).div(hist_audit_df["Goal13当前距离_km"]).mean()),
    }
    avg_factor_update_per_km = {
        "SOC_threshold": float((hist_audit_df["SOC基线当前ScopeA_kgCO2"] - hist_audit_df["SOC基线当前旧因子q除效率口径_kgCO2"]).div(hist_audit_df["Goal13当前距离_km"]).mean()),
        "OCP": float((hist_audit_df["OCP当前ScopeA_kgCO2"] - hist_audit_df["OCP当前旧因子q除效率口径_kgCO2"]).div(hist_audit_df["Goal13当前距离_km"]).mean()),
    }
    loading_ratio_table = "\n".join(
        f"| {r['lambda_E_over_lambda_D']:.2f} | {r['baseline_competitive_corridors']}/35 | {r['ocp_competitive_corridors']}/35 |"
        for r in loading_ratio_summary)
    qd_sensitivity_table = "\n".join(
        f"| {r['Q_D_t']:.2f} | {r['baseline_competitive_corridors']}/35 | {r['ocp_competitive_corridors']}/35 |"
        for r in qd_summary)
    diesel_reference_summary = []
    for ref in HDDT_REFERENCES[1:]:
        gv = vkm_df.loc[vkm_df["柴油基准ID"].eq(ref["id"])]
        gt = tkm_df.loc[tkm_df["柴油基准ID"].eq(ref["id"])]
        diesel_reference_summary.append({
            "reference_id": ref["id"], "label": ref["label"],
            "scopeA_vkm_baseline": int((gv["SOC阈值HBET_scopeA减排率_pct"] > 1e-10).sum()),
            "scopeA_vkm_ocp": int((gv["OCP_HBET_scopeA减排率_pct"] > 1e-10).sum()),
            "scopeB_vkm_baseline": int((gv["SOC阈值HBET_scopeB减排率_pct"] > 1e-10).sum()),
            "scopeB_vkm_ocp": int((gv["OCP_HBET_scopeB减排率_pct"] > 1e-10).sum()),
            "scopeA_tkm_baseline": int((gt["SOC阈值HBET_scopeA_tkm_kgCO2_per_tkm"] < gt["柴油ScopeA_B吨公里排放_kgCO2_per_tkm"]).sum()),
            "scopeA_tkm_ocp": int((gt["OCP_HBET_scopeA_tkm_kgCO2_per_tkm"] < gt["柴油ScopeA_B吨公里排放_kgCO2_per_tkm"]).sum()),
            "scopeB_tkm_baseline": int((gt["SOC阈值HBET_scopeB_tkm_kgCO2_per_tkm"] < gt["柴油ScopeA_B吨公里排放_kgCO2_per_tkm"]).sum()),
            "scopeB_tkm_ocp": int((gt["OCP_HBET_scopeB_tkm_kgCO2_per_tkm"] < gt["柴油ScopeA_B吨公里排放_kgCO2_per_tkm"]).sum()),
        })
    diesel_reference_table = "\n".join(
        f"| {r['label']} | {r['scopeA_vkm_baseline']}/35, {r['scopeA_vkm_ocp']}/35 | {r['scopeA_tkm_baseline']}/35, {r['scopeA_tkm_ocp']}/35 | {r['scopeB_vkm_baseline']}/35, {r['scopeB_vkm_ocp']}/35 | {r['scopeB_tkm_baseline']}/35, {r['scopeB_tkm_ocp']}/35 |"
        for r in diesel_reference_summary)
    g22_detail = (
        f"Goal11既有G22结果为{goal11_summary['route_km']:.3f} km：灵活选址{goal11_summary['free_emissions_kg']:.3f} kg CO2（{goal11_summary['free_emissions_kg_per_km']:.4f} kg/km），固定网络{goal11_summary['fixed_emissions_kg']:.3f} kg（{goal11_summary['fixed_emissions_kg_per_km']:.4f} kg/km），灵活减排{abs(goal11_summary['free_minus_fixed_kg']):.3f} kg；两方案电池侧充电量分别为{goal11_summary['charge_energy_free_kwh']:.3f}和{goal11_summary['charge_energy_fixed_kwh']:.3f} kWh。"
        if goal11_summary else "Goal11 G22数据文件未找到，故仅保留此前报告中的引用，不在本次重算。")
    metrics.update({
        "scopeA_main_benchmark_vkm_competitive_baseline_ocp": vkm_scope_a_counts,
        "scopeB_main_benchmark_vkm_competitive_baseline_ocp": vkm_scope_b_counts,
        "scopeA_main_benchmark_tkm_competitive_baseline": baseline_tkm_scope_a_count,
        "scopeA_main_benchmark_tkm_competitive_ocp": ocp_tkm_scope_a_count,
        "scopeA_to_scopeB_tkm_advantage_lost_routes": {"baseline": baseline_scope_b_loss, "ocp": ocp_scope_b_loss},
        "relative_loading_threshold_change_routes_scopeB": {"lower_after_ocp": threshold_lower_count, "higher_after_ocp": threshold_higher_count, "equal": threshold_equal_count},
        "relative_loading_sensitivity_counts_scopeB_QD30_lambdaD088": loading_ratio_summary,
        "reference_payload_sensitivity_counts_scopeB_lambdaD088_lambda_ratio_1": qd_summary,
        "diesel_reference_scenario_competitive_corridor_counts": diesel_reference_summary,
        "Goal11_G22_numeric_result_separate": goal11_summary,
        "legacy_factor_efficiency_correction_mean_kgCO2_per_km": avg_efficiency_correction_per_km,
        "legacy_to_official_factor_update_mean_kgCO2_per_km": avg_factor_update_per_km,
        "mean_origin_inventory_emission_increment_kgCO2_per_km": float(scope_b_initial_increment),
    })

    report = f"""# Goal 23 Supplement：等效货运服务与排放核算边界统一\n\n## 结论摘要\n\n本补充对35条走廊的Goal13 SOC阈值基线和容量约束修正OCP既有充电结果做只读后处理，没有重跑充电模型。两方案各路线初始电量均为{curr_df['初始电量_kWh'].min():.0f} kWh，终端电量均为{curr_df['终端电量_kWh'].min():.0f} kWh，电池侧途中充电总量逐路线最大差为{max(q_pair_errors):.3g} kWh。由此可将两方案差异归因于逐省购电位置、而不是总途中充电电量。\n\n新建两个统一边界：**Scope A**只计途中充电对应的电力CO2；**Scope B**在A上加入初始至终端电量净下降的起点电网归属情景。Scope B不是起点实际充电记录，出发前充电来源没有记录。两种口径下，样本平均车辆公里CO2分别为：基线{mean_base_a:.4f}、OCP {mean_ocp_a:.4f} kg CO2/km（A）；基线{mean_base_b:.4f}、OCP {mean_ocp_b:.4f} kg CO2/km（B）。OCP相对基线平均排放变化（两组均值比）为Scope A {((mean_ocp_a/mean_base_a-1)*100):+.2f}%，Scope B {((mean_ocp_b/mean_base_b-1)*100):+.2f}%；逐路线Scope B变化的算术均值为{metrics['current_scopeA_and_scopeB_means']['mean_routewise_scopeB_change_pct']:+.2f}%。35条中OCP相对基线排放降低{metrics['current_scopeA_and_scopeB_means']['ocp_lower_routes_scopeB']}条、增加{metrics['current_scopeA_and_scopeB_means']['ocp_higher_routes_scopeB']}条、相同{metrics['current_scopeA_and_scopeB_means']['ocp_equal_routes_scopeB']}条。\n\n以可追溯的2024年中国46–49 t牵引列车销量加权CO2均值1.018 kg/km作为主柴油参考时，Scope B车辆公里排放优势为基线{comp_vkm['baseline']}/35、OCP {comp_vkm['ocp']}/35。等效货运主情景为条件性Q_D=30 t、双方装载率0.88；吨公里减排走廊数为基线{baseline_tkm_count}/35、OCP {ocp_tkm_count}/35，基线到OCP净增加{baseline_to_ocp_gain}条、净减少{baseline_to_ocp_loss}条，分类变化走廊：{', '.join(changed_routes) if changed_routes else '无'}。载荷参数不是走廊实测或已核实的具体列车核准有效载荷。\n\n成本和环境方向不一致：在Scope B下，OCP使UEC降低且CO2排放降低的走廊有{cost_down_em_down}条，UEC降低但CO2增加有{cost_down_em_up}条，UEC上升但CO2降低有{cost_up_em_down}条，二者均上升有{cost_up_em_up}条；另有相同值类别时单独列示于验证JSON/CSV。OCP是成本优化方案，不是碳优化方案。\n\n## 1. 历史与最新结果差异\n\n原Fig.3历史表按逐走廊HFO列复现：历史未优化ET低于HFO为{hist_un_count}/35，历史ET+OCP低于HFO为{hist_ocp_count}/35；历史优化相对ET变化范围为{min(hist_reduction):.3f}%至{max(hist_reduction):.3f}%。原`p3a_2.csv`中的ET+OCP与`p3a_2023.csv`的`Abs_Emission_Mid_kg`最大绝对差为{metrics['historical_p3a_ETplusOCP_vs_p3a_2023_max_abs_kg']:.4g} kg；后者可拆为行驶排放和电池制造分摊，电池制造项约为{batt_mfg_per_km:.3f} kg CO2/km（120 kg CO2/kWh×750 kWh÷1,000,000 km）。\n\n当前与历史的差异不能归因于单一因素。可确认的差异包括：当前SOC基线是SOC阈值规则，历史ET的充电规则及历史逐站方案均未完整保存；Goal13 OCP加入充电后容量约束，充电位置与省份分布可变；旧历史程序`co2_3a.py`用电池侧q乘旧省级因子，未除以充电效率；当前口径按q/0.95估算网侧购电，并用官方2023省级平均因子（西藏使用既有代理）；历史OCP总值含电池制造分摊，当前Scope A/B均不含；历史终端SOC未保存，当前逐路线匹配至150 kWh。\n\n为拆分可计算因素，报告对**当前**两套充电方案逐一用旧因子×q、旧因子×q/eta、官方因子×q/eta进行重算，并另列0.09 kg/km电池制造情景。因为历史ET及ET+OCP没有完整逐站充电省份/电量和终端SOC记录，历史运行方案无法按当前统一公式逐站重算，无法严谨分解历史15→32结论与Goal13差异中由策略、因子、效率、终端电量或制造边界分别贡献的份额。不能把制造排放的增减单独认定为两方案相对减排方向变化的原因。逐路线证据见`historical_vs_current_emission_audit.csv`。\n\n## 2. 起点电池库存与能量平衡\n\n逐方案计算净库存下降：`E_net,start = E_initial − E_terminal`；Scope B换算为网侧等效电量`E_net,start/eta`，并乘路线起点省份因子。净库存增加（若存在）按负排放信用处理。本次35条路线初始和终端能量范围分别为{curr_df['初始电量_kWh'].min():.0f}–{curr_df['初始电量_kWh'].max():.0f} kWh、{curr_df['终端电量_kWh'].min():.0f}–{curr_df['终端电量_kWh'].max():.0f} kWh；净库存下降为{(curr_df['初始电量_kWh']-curr_df['终端电量_kWh']).min():.0f}–{(curr_df['初始电量_kWh']-curr_df['终端电量_kWh']).max():.0f} kWh。实际出发前充电来源记录数为0，故Scope B明确属于归属情景。\n\n以电池能量守恒复核：`E_initial + Q_battery − E_terminal = L × e_adjusted`。35条路线最大残差为{max(energy_balance_errors):.3g} kWh；基线和OCP逐路线途中电池侧充电量最大差为{max(q_pair_errors):.3g} kWh。Scope A与Scope B相加时使用净库存，不把初始750 kWh和途中电量重复计入；终端150 kWh库存留在车上，不计作已消耗电量。详见`initial_battery_energy_accounting.csv`。\n\n## 3. 柴油基准与排放边界\n\n原Fig.3的HFO列和`p3b/HFO.csv`的HFO_km可复现历史数值，但项目内没有追溯出HFO的燃料定义、油耗来源、柴油排放因子或尾气/上游边界。`HFO_base.py`的0.33 L/km只用于柴油成本，不生成排放；本报告不将该数值擅自转换后替代历史基准。\n\n新主参考采用ICCT报告中的2024年46–49 t GCW牵引列车销量加权CO2均值1.018 kg/km。报告将燃油消耗换算为CO2，适合作为中国同质量等级的运行CO2参考，但不是35条走廊的实测柴油排放、也不覆盖燃料上游。1.020和0.900 kg/km分别作为同报告图7 Stage 3/Stage 4标准限值线的敏感性参照，不当作市场平均值。参见[ICCT报告 Figure 7](https://theicct.org/wp-content/uploads/2025/11/ID-457-%E2%80%93-China-diesel-HDVs_report_final.pdf#page=17)。\n\nScope A/B均只比较运行CO2：电动侧含电力生产对应排放，柴油侧用类型核准运行CO2参考；两边供应链深度并不完全对称。燃料开采炼制运输、电池生产和更换、车辆制造、充电设施/储能/电网升级及非CO2气体均未纳入最新运行主结果。故结果不是完整WTW或LCA，不称CO2e。边界逐项表见`emission_accounting_boundary.csv`。\n\n## 4. 等效货运服务与减排平价\n\n令柴油车辆公里排放为`c_D`、HBET为`c_E`，共同装载率时，吨公里优势门槛为`1−c_E/c_D > Δq/Q_D`；一般装载率下，需`lambda_E/lambda_D > (c_E/c_D)×Q_D/(Q_D−Δq)`。基准Q_D=30 t下，模型载荷损失2.0/3.5/5.0 t对应最低车辆公里减排率门槛6.67%/11.67%/16.67%。逐走廊的车辆公里/吨公里强度、允许最大载荷损失、相对装载率门槛及分类见`emission_parity_and_payload_analysis.csv`；Q_D=29.70/30/31.23 t、lambda_D=0.87/0.88、lambda_E/lambda_D=0.70–1.10的组合敏感性见`payload_loading_factor_sensitivity.csv`。\n\n本次固定原模型能耗，未让载荷变化反向改变车辆能耗。绝对`t·km`结果仅是条件性货运服务归一化；30 t、0.88不是本项目车辆或路线观测值。\n\n## 5. 经济性优化与环境结果\n\nGoal13车辆级UEC均值为SOC规则基线{cost_df['SOC阈值基线UEC_CNY_per_km'].mean():.4f}、容量修正OCP {cost_df['容量修正OCP_UEC_CNY_per_km'].mean():.4f} CNY/km，平均变化{cost_df['OCP减基线UEC_CNY_per_km'].mean():+.4f} CNY/km。逐省核查显示总途中电池侧充电量相同但省份分布变化；Scope A排放因子按总网侧购电量加权的均值为基线{q_weight_factor_base:.4f}、OCP {q_weight_factor_ocp:.4f} kg CO2/kWh，变化{mean_charge_factor_change:+.4f} kg/kWh。逐省变化量和电费位置见`province_cost_emission_tradeoff_detail.csv`。\n\nGoal13电费按模型现有实现读取；模型的逐站费用除以电池侧q得到“模型应用的加权单价”，并不把这项成本核算改成q/eta。本次碳排放使用网侧等效电量q/eta。各走廊成本/排放象限及分项费用见`cost_emission_tradeoff_analysis.csv`，分省归因见`province_cost_emission_tradeoff_detail.csv`。\n\nGoal11的G22固定网络与灵活选址是另一套既有共同SOC比较，不与本次SOC规则基线/OCP配对结果合并。其既有结果仍保留在`revision/goal_11`及Goal23主报告中。\n\n## 6. 文件索引和结论适用范围\n\n- `historical_vs_current_emission_audit.csv`：历史统计与当前方案在可统一公式下的可拆分对照。\n- `initial_battery_energy_accounting.csv`：逐走廊初始、终端、途中电量、网侧等效电量、起点归属和能量平衡。\n- `diesel_emission_source_audit.csv`：HFO不确定性、成本用柴油参数与ICCT外部参考。\n- `emission_accounting_boundary.csv`：纳入/排除阶段。\n- `harmonized_vehicle_km_emissions.csv`、`harmonized_tonne_km_emissions.csv`：35条走廊与各柴油参考情景的统一结果。\n- `emission_parity_and_payload_analysis.csv`、`payload_loading_factor_sensitivity.csv`：平价门槛和载荷条件敏感性。\n- `cost_emission_tradeoff_analysis.csv`、`province_cost_emission_tradeoff_detail.csv`：逐路线经济与环境差异。\n- `emission_parameter_sources.md`：参数URL及适用范围。\n- `goal_23_supplement_validation.json`：文件SHA256、数量、平衡和统计核验。\n\n可以用于正文/回复的结论：原历史15→32可以复现但无法与最新边界作无缝因果比较；统一Scope A/B并纳入省份差异后，Goal13成本优化OCP总体UEC下降而平均运行CO2上升；在条件性30 t、0.88相同装载率下，吨公里优势走廊为基线{baseline_tkm_count}/35、OCP {ocp_tkm_count}/35。该证据支持“经济优化与环境表现需分开评价，并受充电省份碳强度及货运载荷约束影响”，不支持称OCP整体带来环境改善。所有走廊统计只代表项目选取的35条样本。\n"""
    report += f"""

## 7. 统一柴油参考与核算口径带来的分类变化

以ICCT 2024主参考1.018 kg CO2/km为例，在Scope A中，车辆公里减排路线为SOC阈值基线{vkm_scope_a_counts['baseline']}/35、OCP {vkm_scope_a_counts['ocp']}/35；吨公里减排路线为{baseline_tkm_scope_a_count}/35和{ocp_tkm_scope_a_count}/35。Scope B将起点净库存计入后，车辆公里优势均为{vkm_scope_b_counts['baseline']}/35，吨公里优势变为{baseline_tkm_count}/35和{ocp_tkm_count}/35。Scope A→B的吨公里优势分类中，基线失去优势的走廊为{', '.join(baseline_scope_b_loss) if baseline_scope_b_loss else '无'}；OCP为{', '.join(ocp_scope_b_loss) if ocp_scope_b_loss else '无'}。这说明初始车载电量归属假设会显著改变绝对排放强度及柴油比较分类，必须随结果同时报告。

在主Scope B情景中，SOC基线吨公里优势为{baseline_tkm_count}/35，OCP为{ocp_tkm_count}/35；具体基线与OCP之间发生变化的走廊为{', '.join(changed_routes) if changed_routes else '无'}。Scope A中OCP使G45由无优势转为有优势，但G25和G55由有优势转为无优势；Scope B中G36由有优势转为无优势。这些均是35条样本走廊结果，不能推及全国车队。

## 8. 柴油参考情景敏感性

下表分别用2024年销量加权均值和同类标准参考线作柴油车辆公里基准；每组数字顺序为SOC阈值基线/OCP。Stage 3、Stage 4是图示标准线，不是市场平均值。列中的吨公里数采用同一个条件性Q_D=30 t、双方装载率0.88。

| 柴油参考 | Scope A车辆公里 | Scope A吨公里 | Scope B车辆公里 | Scope B吨公里 |
|---|---:|---:|---:|---:|
{diesel_reference_table}

历史HFO另按逐路线原值列入CSV，仅供复现，因其燃耗来源和边界未追溯，不作为有来源的柴油参考情景。

## 9. 参数敏感性及运输服务平价

主条件Q_D=30 t、lambda_D=0.88、Scope B下，将电动装载率按相对柴油装载率变化时，具吨公里优势的路线数量为：

| lambda_E/lambda_D | SOC阈值基线 | OCP |
|---:|---:|---:|
{loading_ratio_table}

固定双方lambda=0.88、相对装载率为1时，仅改变条件性柴油参考载荷Q_D，得到：

| Q_D (t) | SOC阈值基线 | OCP |
|---:|---:|---:|
{qd_sensitivity_table}

在Scope B与ICCT参考下，OCP所需最低lambda_E/lambda_D相对基线下降{threshold_lower_count}条、上升{threshold_higher_count}条、相同{threshold_equal_count}条。该需求门槛由逐路线c_E/c_D及载荷损失公式直接决定；装载率敏感性只是固定能耗下的后处理网格，不是电动车实测装载率。

## 10. 可量化的核算因素影响与独立G22结果

将当前两套保存的运行计划代入旧因子和旧效率公式后，平均效率折算`q`到`q/eta`对车辆公里排放的影响为基线{avg_efficiency_correction_per_km['SOC_threshold']:+.4f}、OCP {avg_efficiency_correction_per_km['OCP']:+.4f} kg/km；固定q/eta再把旧因子表替换为当前官方因子/代理，平均变化为基线{avg_factor_update_per_km['SOC_threshold']:+.4f}、OCP {avg_factor_update_per_km['OCP']:+.4f} kg/km。这些是把**当前充电方案**代入公式的敏感分解，不是历史Fig.3结果的归因；历史方案逐站记录缺失，因此不声称还原其策略贡献。将电池制造项单独加回时，Goal13当前参考电池情景为{batt_mfg_per_km:.3f} kg/km；不混入Scope A/B运行主结果。

全项目Python代码检索中，唯一同时计算省级运行CO2与电池制造分摊的`co2_3a.py`写出的是`p3a.csv`；`p3a_2.csv`的合并/生成脚本没有找到，`p3a.py`读取它作图。因此历史`ET`未优化充电方案仍无法从程序证据确定，`ET+OCP`只能通过分解表验证其结果恒等，不代表逐站原模型已完整复现。

起点省份字段中，G3的km=0路线节点未填省份。本补充对G3采用第一个已标注的60 km节点省份Fujian作为起点因子代理，并保留在`initial_battery_energy_accounting.csv`的来源状态列中；真实起点储能来源仍未知。

{g22_detail}该G22对照来自Goal11的固定/灵活站网实验，与本补充Goal13 SOC规则基线/OCP不是同一比较，故单独报告而未混表。

## 11. 经济与环境权衡分类

在Goal13现有车辆级UEC口径下，35条中OCP的平均UEC由{cost_df['SOC阈值基线UEC_CNY_per_km'].mean():.4f}降至{cost_df['容量修正OCP_UEC_CNY_per_km'].mean():.4f} CNY/km，平均下降{abs(cost_df['OCP相对基线UEC变化_pct'].mean()):.2f}%。Scope B下的联合方向实际为：成本下降且排放下降{cost_down_em_down}条，成本下降且排放上升{cost_down_em_up}条，成本下降且排放相同{quadrants.get('成本降低、排放相同', 0)}条；成本上升且排放下降/上升分别为{cost_up_em_down}/{cost_up_em_up}条。两方案的总途中网侧估算购电量分别为{q_base_total:.3f}和{q_ocp_total:.3f} kWh，逐路线几乎相同；区域因子加权均值从{q_weight_factor_base:.4f}升至{q_weight_factor_ocp:.4f} kg CO2/kWh，故排放差主要来自充电省份空间分配。

"""
    atomic_text(OUT / "goal_23_supplement_report_中文.md", report)

    # Run validation and save final checkpoint.
    required = [
        "goal_23_supplement_report_中文.md", "historical_vs_current_emission_audit.csv",
        "initial_battery_energy_accounting.csv", "diesel_emission_source_audit.csv",
        "emission_accounting_boundary.csv", "harmonized_vehicle_km_emissions.csv",
        "harmonized_tonne_km_emissions.csv", "emission_parity_and_payload_analysis.csv",
        "payload_loading_factor_sensitivity.csv", "cost_emission_tradeoff_analysis.csv",
        "province_energy_emission_cost_detail.csv", "province_cost_emission_tradeoff_detail.csv",
        "emission_parameter_sources.md", "goal23_supplement_analysis.py",
    ]
    missing = [name for name in required if not (OUT / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing required outputs: {missing}")
    validation = {
        "goal": "Goal 23 Supplement",
        "created_at_local": datetime.now().astimezone().isoformat(timespec="seconds"),
        "optimizer_rerun": False,
        "source_data_modified": False,
        "corridor_count": len(curr_df),
        "unique_corridor_ids": len(set(curr_df["走廊编号"])),
        "historical_vs_current_rows": len(historical_rows),
        "initial_energy_rows": len(initial_rows),
        "vehicle_km_rows": len(vehicle_rows),
        "tonne_km_rows": len(tonne_rows),
        "emission_parity_rows": len(parity_base_rows),
        "payload_sensitivity_rows": len(sens_df),
        "cost_tradeoff_rows": len(cost_rows),
        "province_tradeoff_detail_rows": len(tradeoff_detail),
        "energy_balance_max_abs_residual_kWh": float(max(energy_balance_errors)),
        "paired_charge_energy_max_abs_difference_kWh": float(max(q_pair_errors)),
        "independent_scopeA_reconciliation_max_abs_kg_per_km": float(max(current_reconcile)),
        "terminal_soc_match_all_35": bool(max(terminal_errors) <= 1e-4),
        "all_origin_source_records_present": False,
        "official_province_factors_resolved_or_proxy": True,
        "current_main_stats": metrics,
        "four_way_cost_emission_counts": quadrants,
        "output_files": required + ["goal_23_supplement_validation.json", "goal_23_supplement_progress.json"],
        "input_sha256": hashes,
        "notes": [
            "Scope B initial-energy emissions are an origin-grid allocation scenario, not observed pre-trip charging.",
            "Original Fig.3 HFO definition and complete boundary remain untraceable; ICCT 2024 is a separate type-approved class reference.",
            "Payload and loading factors are conditional scenarios, not observed corridor truck loads.",
            "No optimization model was rebuilt or solved.",
        ],
    }
    atomic_json(OUT / "goal_23_supplement_validation.json", validation)
    progress(state, "complete", "所有补充表格、报告、来源和验证摘要已保存。", required)
    print(json.dumps({"out_dir": str(OUT), "validation": {k: v for k, v in validation.items() if k not in ("input_sha256", "output_files")}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
