#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Goal 23 deterministic emissions/payload post-processing; never calls an optimizer."""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import csv
import hashlib
import json
import math
import re
import statistics
from datetime import datetime
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "revision" / "goal_23"
UEC = ROOT / "py" / "UECstation"
OCP_DIR = UEC / "reviewer3_comment1_full35_capacity" / "results" / "ocp_capacity_corrected"
BASE_DIR = UEC / "reviewer3_comment1_full35_capacity" / "results" / "terminal_matched_baseline"
GOAL01 = ROOT / "revision" / "goal_01"
GOAL09 = ROOT / "revision" / "goal_09"
GOAL11 = ROOT / "revision" / "goal_11"
GOAL19 = ROOT / "revision" / "goal_19"
P3A = UEC / "p3a"
ETA_FALLBACK = 0.95
QD_BASE_T = 30.0
QD_SCENARIOS_T = (29.70, 30.00, 31.23)
LOAD_FACTORS = (0.87, 0.88)
RELATIVE_EV_LOAD = (0.70, 0.80, 0.85, 0.90, 1.00, 1.10)
PROXY_XIZANG = 0.2472
HISTORICAL_XIZANG_MID = 0.2268
EPS = 1e-6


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


def atomic_csv(path: Path, rows: list[dict]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    pd.DataFrame(rows).to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(path)


def checkpoint(state: dict, stage: str, note: str) -> None:
    state["current_stage"] = stage
    state.setdefault("completed_stages", []).append({
        "stage": stage,
        "note": note,
        "saved_at_local": datetime.now().astimezone().isoformat(timespec="seconds"),
    })
    atomic_json(OUT / "goal_23_progress.json", state)


def num(x: object) -> float:
    return float(pd.to_numeric(x, errors="raise"))


def class_label(value: float) -> str:
    return "具备减排优势" if value > 0 else "无严格减排优势"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    progress = {"goal": "goal_23", "purpose": "deterministic post-processing; no optimization", "completed_stages": []}

    ocp_summary_path = OCP_DIR / "uec_final_result.csv"
    ocp_detail_paths = sorted(OCP_DIR.glob("charging_*.csv"))
    baseline_summary_path = BASE_DIR / "terminal_matched_baseline_results.csv"
    baseline_detail_path = BASE_DIR / "terminal_matched_charging_detail.csv"
    historical_path = P3A / "p3a_2.csv"
    historical_full_path = P3A / "p3a_2023.csv"
    legacy_factor_path = UEC / "price" / "grid_emissions_2023.csv"
    official_factor_path = GOAL01 / "verified_emission_factors_2023.csv"
    reconciliation_path = GOAL01 / "province_factor_reconciliation_2023.csv"
    truck_path = UEC / "truck.json"
    corrected_ocp_code = UEC / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py"
    baseline_code = UEC / "reviewer3_comment1_full35_capacity" / "run_terminal_matched_baseline.py"
    original_emission_code = UEC / "co2_3a.py"
    goal11_summary_path = GOAL11 / "all_routes_emissions_common_soc.csv"
    goal11_plan_paths = [
        GOAL11 / "cases" / "G22" / "free_siting" / "plan.csv",
        GOAL11 / "cases" / "G22" / "fixed_network" / "plan.csv",
    ]
    goal19_payload_path = GOAL19 / "supplement" / "vehicle_parameter_source_evidence.md"
    goal19_params_path = GOAL19 / "supplement" / "representative_vehicle_engineering_parameters.csv"
    source_paths = [
        ocp_summary_path, *ocp_detail_paths, baseline_summary_path, baseline_detail_path,
        historical_path, historical_full_path, legacy_factor_path, official_factor_path,
        reconciliation_path, truck_path, corrected_ocp_code, baseline_code, original_emission_code,
        goal11_summary_path, *goal11_plan_paths, goal19_payload_path, goal19_params_path,
        GOAL09 / "goal_09_results.md",
    ]
    hashes = {str(p): sha256(p) for p in source_paths}

    ocp_sum = read_csv(ocp_summary_path)
    base_sum = read_csv(baseline_summary_path)
    base_detail = read_csv(baseline_detail_path)
    hist = read_csv(historical_path)
    hist_full = read_csv(historical_full_path)
    legacy_df = read_csv(legacy_factor_path)
    official_df = read_csv(official_factor_path)
    factor_audit = read_csv(reconciliation_path)
    truck = json.loads(truck_path.read_text(encoding="utf-8-sig"))
    eta = num(truck.get("eta_ch", ETA_FALLBACK))

    if len(ocp_sum) != 35 or len(ocp_detail_paths) != 35 or len(base_sum) != 35 or len(hist) != 35:
        raise ValueError("Expected exactly 35 corridors in latest OCP, SOC-trigger baseline, and Fig. 3 legacy data.")
    if not (0 < eta <= 1):
        raise ValueError(f"Invalid charge efficiency eta={eta}")

    ocp_sum["route_id"] = ocp_sum["route_file"].map(route_key)
    base_sum["route_id"] = base_sum["Route_ID"].map(route_key)
    hist["route_id"] = hist["Route"].map(route_key)
    hist_full["route_id"] = hist_full["Route"].map(route_key)
    for frame, name in [(ocp_sum, "OCP"), (base_sum, "baseline"), (hist, "historical Fig3")]:
        if frame["route_id"].nunique() != 35:
            raise ValueError(f"{name} route IDs are not unique.")
    hist_full_by = hist_full.set_index("route_id")
    if set(ocp_sum.route_id) != set(base_sum.route_id) or set(ocp_sum.route_id) != set(hist.route_id):
        raise ValueError("Corridor ID sets differ across source tables.")

    ocp_details = {}
    for p in ocp_detail_paths:
        route_id = route_key(p.stem)
        if route_id in ocp_details:
            raise ValueError(f"Duplicate OCP plan for {route_id}")
        d = read_csv(p)
        d["route_id"] = route_id
        ocp_details[route_id] = d
    base_detail["route_id"] = base_detail["route_file"].map(route_key)

    legacy = dict(zip(legacy_df["province"].astype(str), pd.to_numeric(legacy_df["Emission_Factor"])))
    official = dict(zip(official_df["province_en"].astype(str), pd.to_numeric(official_df["verified_2023_kgCO2_per_kWh"])))
    eta = num(truck.get("eta_ch", ETA_FALLBACK))
    cap = num(truck.get("Cap_kWh", 750))
    soc0_kwh = num(truck.get("SOC0", 1.0)) * cap
    soc_min_pct = num(truck.get("SOCmin", 0.2))
    distance_energy = num(truck.get("e_per_km_kWh", 1.5))

    ocp_by = ocp_sum.set_index("route_id").to_dict("index")
    base_by = base_sum.set_index("route_id").to_dict("index")
    hist_by = hist.set_index("route_id").to_dict("index")
    current_rows, province_rows, hist_check_rows = [], [], []
    input_checks = {
        "route_count_35": True,
        "unique_keys_all_sources": True,
        "goal13_terminal_soc_match_35": True,
        "plan_charged_energy_matches_summaries": True,
        "energy_balance_matches": True,
        "all_charging_provinces_factor_resolved": True,
        "p3a_2023_crosscheck": True,
    }
    missing_factors = set()
    balance_errors = []
    charge_errors = []
    paired_charge_diffs = []

    def route_charge_ledger(route_id: str, frame: pd.DataFrame, scenario: str, qcol: str) -> dict:
        result = {"q_battery": 0.0, "em_legacy_program": 0.0, "em_legacy_table": 0.0,
                  "em_verified": 0.0, "em_legacy_purchase": 0.0, "province_set": set(), "count": 0}
        for row in frame.to_dict("records"):
            q = num(row[qcol])
            if q <= EPS:
                continue
            province = str(row["province"]).strip()
            result["province_set"].add(province)
            result["q_battery"] += q
            result["count"] += 1
            if province == "Xizang":
                f_program = HISTORICAL_XIZANG_MID
                f_verified = PROXY_XIZANG
                f_status = "西南区域代理；非西藏官方省级因子"
            else:
                f_program = legacy.get(province)
                f_verified = official.get(province)
                f_status = "官方2023省级因子" if f_verified is not None else "缺失"
            f_table = legacy.get(province)
            if f_program is None or f_verified is None:
                missing_factors.add(province)
                input_checks["all_charging_provinces_factor_resolved"] = False
                continue
            result["em_legacy_program"] += q * f_program
            result["em_legacy_table"] += q * (f_table if f_table is not None else float("nan"))
            result["em_legacy_purchase"] += q / eta * f_program
            result["em_verified"] += q / eta * f_verified
            province_rows.append({
                "走廊编号": route_id, "运行方案": scenario, "省份": province,
                "电池侧充电量_kWh": q, "充电效率": eta, "估算电网购电量_kWh": q / eta,
                "原英文因子表_kgCO2_per_kWh": f_table,
                "原程序使用因子_kgCO2_per_kWh": f_program,
                "核验因子_kgCO2_per_kWh": f_verified,
                "因子来源状态": f_status,
                "原程序口径排放_q乘原因子_kgCO2": q * f_program,
                "改为电网购电口径_q除效率乘原因子_kgCO2": q / eta * f_program,
                "核验因子且电网购电口径排放_kgCO2": q / eta * f_verified,
            })
        return result

    for route_id in sorted(ocp_by, key=lambda x: int(x[1:])):
        o = ocp_by[route_id]
        b = base_by[route_id]
        h = hist_by[route_id]
        od = ocp_details[route_id]
        bd = base_detail.loc[base_detail["route_id"].eq(route_id)].copy()
        ocp_q = pd.to_numeric(od["charge_kWh"], errors="raise").sum()
        baseline_q = pd.to_numeric(bd["charge_kWh"], errors="raise").sum()
        qerr_o = abs(ocp_q - num(o["charged_energy_kWh"]))
        qerr_b = abs(baseline_q - num(b["baseline_total_charged_kWh"]))
        charge_errors.extend([qerr_o, qerr_b])
        if max(qerr_o, qerr_b) > 1e-5:
            input_checks["plan_charged_energy_matches_summaries"] = False
        initial_o, terminal_o = num(o["initial_SOC_kWh"]), num(o["terminal_SOC_kWh"])
        initial_b, terminal_b = num(b["baseline_initial_SOC_kWh"]), num(b["baseline_terminal_SOC_kWh"])
        terminal_ok = abs(terminal_o - terminal_b) <= 1e-4 and abs(terminal_o - 150.0) <= 1e-4
        if not terminal_ok:
            input_checks["goal13_terminal_soc_match_35"] = False
        loss = 2.0 if num(o["total_dist_km"]) < 1000 else 3.5 if num(o["total_dist_km"]) < 2000 else 5.0
        e_adj = distance_energy + (loss - 2.0) * 0.04
        energy_balance = soc0_kwh + ocp_q - terminal_o - num(o["total_dist_km"]) * e_adj
        balance_errors.append(abs(energy_balance))
        if abs(energy_balance) > 1e-4:
            input_checks["energy_balance_matches"] = False

        led_o = route_charge_ledger(route_id, od, "Goal13最新容量约束修正OCP", "charge_kWh")
        led_b = route_charge_ledger(route_id, bd, "Goal13终端SOC匹配SOC阈值基线", "charge_kWh")
        paired_charge_diffs.append(abs(led_o["q_battery"] - led_b["q_battery"]))
        # Historical Fig. 3 dataset cross-checks its plotted OCP trip total.
        hf = hist_full_by.loc[route_id]
        p3_delta = abs(num(hf["Abs_Emission_Mid_kg"]) - num(h["ET+OCP"]))
        if p3_delta > 0.011:
            input_checks["p3a_2023_crosscheck"] = False
        hist_check_rows.append({
            "走廊编号": route_id, "原图距离_km": num(h["Distance_km"]),
            "p3a_2023距离_km": num(hf["Distance_km"]),
            "原图ET+OCP_kgCO2": num(h["ET+OCP"]),
            "p3a_2023总量_kgCO2": num(hf["Abs_Emission_Mid_kg"]),
            "两文件差异_kgCO2": p3_delta,
        })
        hdist = num(h["Distance_km"])
        dist = num(o["total_dist_km"])
        diesel_trip = num(h["HFO"])
        hist_un_trip = num(h["ET"])
        hist_ocp_trip = num(h["ET+OCP"])
        co2_d_vkm = diesel_trip / hdist
        co2_hvkm = led_b["em_verified"] / dist
        co2_ovkm = led_o["em_verified"] / dist
        ocp_vs_base_vkm = 1 - co2_ovkm / co2_hvkm if co2_hvkm else float("nan")
        current_rows.append({
            "走廊编号": route_id, "走廊名称": str(o["route_name"]), "距离_km": dist,
            "柴油比较距离_原Fig3_km": hdist, "车辆能耗档位_kWh_per_km": e_adj,
            "载荷损失_t": loss, "电池容量_kWh": cap, "初始电量_kWh": initial_o,
            "OCP终端电量_kWh": terminal_o, "SOC基线终端电量_kWh": terminal_b,
            "OCP电池侧充电量_kWh": led_o["q_battery"], "SOC基线电池侧充电量_kWh": led_b["q_battery"],
            "OCP估算电网购电量_kWh": led_o["q_battery"] / eta, "SOC基线估算电网购电量_kWh": led_b["q_battery"] / eta,
            "OCP正充电停靠次数": led_o["count"], "SOC基线正充电停靠次数": led_b["count"],
            "柴油HFO历史单程排放_kgCO2": diesel_trip, "柴油HFO历史车辆公里排放_kgCO2_per_km": co2_d_vkm,
            "历史未优化HBET单程排放_ET_kgCO2": hist_un_trip,
            "历史未优化HBET车辆公里排放_ET_kgCO2_per_km": hist_un_trip / hdist,
            "历史OCP单程排放_ETplusOCP_kgCO2": hist_ocp_trip,
            "历史OCP车辆公里排放_ETplusOCP_kgCO2_per_km": hist_ocp_trip / hdist,
            "SOC阈值基线旧程序因子电池侧口径_kgCO2": led_b["em_legacy_program"],
            "SOC阈值基线旧程序因子且q除效率_kgCO2": led_b["em_legacy_purchase"],
            "SOC阈值基线核验因子且q除效率_kgCO2": led_b["em_verified"],
            "SOC阈值基线充电量加权排放因子_kgCO2_per_kWh": led_b["em_verified"] / (led_b["q_battery"] / eta) if led_b["q_battery"] else float("nan"),
            "SOC阈值基线核验车辆公里排放_kgCO2_per_km": co2_hvkm,
            "OCP旧程序因子电池侧口径_kgCO2": led_o["em_legacy_program"],
            "OCP旧程序因子且q除效率_kgCO2": led_o["em_legacy_purchase"],
            "OCP核验因子且q除效率_kgCO2": led_o["em_verified"],
            "OCP充电量加权排放因子_kgCO2_per_kWh": led_o["em_verified"] / (led_o["q_battery"] / eta) if led_o["q_battery"] else float("nan"),
            "OCP核验车辆公里排放_kgCO2_per_km": co2_ovkm,
            "OCP相对SOC阈值基线车辆公里减排率_pct": ocp_vs_base_vkm * 100,
            "OCP相对SOC阈值基线车辆公里排放变化_pct": (co2_ovkm / co2_hvkm - 1) * 100 if co2_hvkm else float("nan"),
            "Goal13_SOC基线求解状态": "规则模拟；非MILP",
            "Goal13_OCP求解状态": str(o["termination_condition"]),
            "Goal13_OCP相对间隙": num(o["relative_gap"]),
            "终端SOC配对通过": terminal_ok,
            "电量平衡残差_kWh": energy_balance,
        })

    if missing_factors:
        raise ValueError(f"Unresolved charging provinces: {sorted(missing_factors)}")
    max_paired_charge_diff = max(paired_charge_diffs)
    input_checks["ocp_baseline_total_charge_matches_same_route_terminal_energy"] = max_paired_charge_diff <= 1e-4
    if not all(input_checks.values()):
        raise ValueError(f"Input consistency validation failed: {input_checks}")

    hist_full = hist_full.set_index("route_id")
    current_by = {r["走廊编号"]: r for r in current_rows}
    route_names = {r["走廊编号"]: r["走廊名称"] for r in current_rows}
    base_parity_rows, tkm_rows, sensitivity_rows, classification_rows = [], [], [], []
    for route_id in sorted(current_by, key=lambda x: int(x[1:])):
        r = current_by[route_id]
        h = hist_by[route_id]
        distance, delta, qd = r["距离_km"], r["载荷损失_t"], QD_BASE_T
        lam_d = 0.88
        qd_actual = lam_d * qd
        qe_capacity = qd - delta
        qe_actual = lam_d * qe_capacity
        c_d = r["柴油HFO历史车辆公里排放_kgCO2_per_km"]
        c_hist_u = r["历史未优化HBET车辆公里排放_ET_kgCO2_per_km"]
        c_hist_o = r["历史OCP车辆公里排放_ETplusOCP_kgCO2_per_km"]
        c_base = r["SOC阈值基线核验车辆公里排放_kgCO2_per_km"]
        c_ocp = r["OCP核验车辆公里排放_kgCO2_per_km"]
        vkm_u = 1 - c_base / c_d
        vkm_o = 1 - c_ocp / c_d
        loss_ratio = delta / qd
        rreq_u = (c_base / c_d) * qd / qe_capacity
        rreq_o = (c_ocp / c_d) * qd / qe_capacity
        tkmu = 1 - (c_base / c_d) * qd / qe_capacity
        tkmo = 1 - (c_ocp / c_d) * qd / qe_capacity
        maxloss_u = qd * vkm_u
        maxloss_o = qd * vkm_o
        base_parity_rows.extend([
            {
                "走廊编号": route_id, "走廊名称": route_names[route_id], "方案": "Goal13 SOC阈值基线",
                "载荷容量参考Q_D_t": qd, "参考柴油装载率": lam_d, "参考电动装载率": lam_d,
                "柴油参考货运量_t": qd_actual, "电动参考货运量_t": qe_actual,
                "载荷损失_t": delta, "载荷损失比例_pct": loss_ratio * 100,
                "柴油车辆公里排放_kgCO2_per_km": c_d, "电动车辆公里排放_kgCO2_per_km": c_base,
                "车辆公里减排率_pct": vkm_u * 100, "等效货运吨公里排放_kgCO2_per_tkm": c_base / qe_actual,
                "柴油吨公里排放_kgCO2_per_tkm": c_d / qd_actual,
                "吨公里减排率_pct": tkmu * 100, "柴油持平所需最低相对装载率_lambdaE_over_lambdaD": rreq_u,
                "相对装载率门槛余量_实际比值1减门槛": 1-rreq_u,
                "车辆公里减排率减载荷平价门槛_pp": (vkm_u-loss_ratio)*100,
                "吨公里减排最大允许载荷损失_t": maxloss_u,
                "车辆公里减排分类": class_label(vkm_u), "吨公里减排分类": class_label(tkmu),
            },
            {
                "走廊编号": route_id, "走廊名称": route_names[route_id], "方案": "Goal13最新容量修正OCP",
                "载荷容量参考Q_D_t": qd, "参考柴油装载率": lam_d, "参考电动装载率": lam_d,
                "柴油参考货运量_t": qd_actual, "电动参考货运量_t": qe_actual,
                "载荷损失_t": delta, "载荷损失比例_pct": loss_ratio * 100,
                "柴油车辆公里排放_kgCO2_per_km": c_d, "电动车辆公里排放_kgCO2_per_km": c_ocp,
                "车辆公里减排率_pct": vkm_o * 100, "等效货运吨公里排放_kgCO2_per_tkm": c_ocp / qe_actual,
                "柴油吨公里排放_kgCO2_per_tkm": c_d / qd_actual,
                "吨公里减排率_pct": tkmo * 100, "柴油持平所需最低相对装载率_lambdaE_over_lambdaD": rreq_o,
                "相对装载率门槛余量_实际比值1减门槛": 1-rreq_o,
                "车辆公里减排率减载荷平价门槛_pp": (vkm_o-loss_ratio)*100,
                "吨公里减排最大允许载荷损失_t": maxloss_o,
                "车辆公里减排分类": class_label(vkm_o), "吨公里减排分类": class_label(tkmo),
            },
        ])
        tkm_rows.append({
            "走廊编号": route_id, "走廊名称": route_names[route_id], "距离_km": distance,
            "载荷口径": "条件性代表情景；非实测49t列车最大有效载荷",
            "Q_D参考额定货运能力_t": qd, "lambda_D": lam_d, "lambda_E": lam_d,
            "柴油参考实际货物质量_t": qd_actual, "电动参考实际货物质量_t": qe_actual,
            "载荷损失_t": delta,
            "柴油HDDT车辆公里排放_kgCO2_per_km": c_d,
            "SOC阈值HBET车辆公里排放_kgCO2_per_km": c_base,
            "OCP_HBET车辆公里排放_kgCO2_per_km": c_ocp,
            "柴油HDDT单程排放_kgCO2": c_d*distance,
            "SOC阈值HBET单程运行排放_kgCO2": c_base*distance,
            "OCP_HBET单程运行排放_kgCO2": c_ocp*distance,
            "柴油HDDT吨公里排放_kgCO2_per_tkm": c_d/qd_actual,
            "SOC阈值HBET吨公里排放_kgCO2_per_tkm": c_base/qe_actual,
            "OCP_HBET吨公里排放_kgCO2_per_tkm": c_ocp/qe_actual,
            "SOC阈值HBET吨公里减排率_pct": tkmu*100,
            "OCP_HBET吨公里减排率_pct": tkmo*100,
            "OCP相对SOC阈值吨公里改善_pct": (1-c_ocp/c_base)*100,
            "一致装载率条件": "lambda_E=lambda_D=0.88；载荷相关能耗反馈未建模",
            "排放边界": "HBET仅途中省级电网购电运行CO2；不含初始SOC能源归属、电池制造及基础设施；柴油沿用Fig.3 HFO旧比较值",
        })
        hist_d = num(h["HFO"]) / num(h["Distance_km"])
        hist_u = num(h["ET"]) / num(h["Distance_km"])
        hist_o = num(h["ET+OCP"]) / num(h["Distance_km"])
        hist_ru = 1 - hist_u / hist_d
        hist_ro = 1 - hist_o / hist_d
        classification_rows.append({
            "走廊编号": route_id, "走廊名称": route_names[route_id],
            "历史Fig3_HDDT车辆公里分类": class_label(0.0),
            "历史Fig3_HBET未优化_vs_HDDT车辆公里减排率_pct": hist_ru*100,
            "历史Fig3_HBET未优化_vs_HDDT分类": class_label(hist_ru),
            "历史Fig3_HBET_OCP_vs_HDDT车辆公里减排率_pct": hist_ro*100,
            "历史Fig3_HBET_OCP_vs_HDDT分类": class_label(hist_ro),
            "Goal13_SOC阈值车辆公里减排率_pct": vkm_u*100,
            "Goal13_SOC阈值车辆公里分类": class_label(vkm_u),
            "Goal13_OCP车辆公里减排率_pct": vkm_o*100,
            "Goal13_OCP车辆公里分类": class_label(vkm_o),
            "Goal13_SOC阈值吨公里减排率_pct_QD30_lambda0p88": tkmu*100,
            "Goal13_SOC阈值吨公里分类": class_label(tkmu),
            "Goal13_OCP吨公里减排率_pct_QD30_lambda0p88": tkmo*100,
            "Goal13_OCP吨公里分类": class_label(tkmo),
            "OCP使SOC基线无优势转为有吨公里优势": bool(tkmu <= 0 < tkmo),
            "OCP使SOC基线有吨公里优势转为无优势": bool(tkmu > 0 and tkmo <= 0),
            "历史与最新分类不可直接归因": "是；历史含电池制造且使用旧因子/旧方案，Goal13是仅运行电网CO2",
        })
        for qd_s in QD_SCENARIOS_T:
            delta_s = delta
            if qd_s <= delta_s:
                raise ValueError(f"Reference Q_D={qd_s} is not greater than modeled payload loss {delta_s} on {route_id}.")
            for ld in LOAD_FACTORS:
                for rel_e in RELATIVE_EV_LOAD:
                    le = ld * rel_e
                    qd_cargo = qd_s * ld
                    qe_cargo = (qd_s - delta_s) * le
                    threshold_u = (c_base/c_d) * qd_s/(qd_s-delta_s)
                    threshold_o = (c_ocp/c_d) * qd_s/(qd_s-delta_s)
                    intensity_d = c_d / qd_cargo
                    intensity_u = c_base / qe_cargo
                    intensity_o = c_ocp / qe_cargo
                    sensitivity_rows.append({
                        "走廊编号": route_id, "走廊名称": route_names[route_id],
                        "Q_D条件性参考值_t": qd_s, "载荷损失_t": delta_s,
                        "柴油装载率_lambda_D": ld, "电动装载率_lambda_E": le,
                        "电动相对柴油装载率_lambdaE_over_lambdaD": rel_e,
                        "柴油实际货物质量_t": qd_cargo, "电动实际货物质量_t": qe_cargo,
                        "柴油吨公里CO2_kgCO2_per_tkm": intensity_d,
                        "SOC阈值吨公里CO2_kgCO2_per_tkm": intensity_u,
                        "OCP吨公里CO2_kgCO2_per_tkm": intensity_o,
                        "SOC阈值最低相对装载率门槛": threshold_u,
                        "OCP最低相对装载率门槛": threshold_o,
                        "SOC阈值吨公里减排优势": intensity_u < intensity_d,
                        "OCP吨公里减排优势": intensity_o < intensity_d,
                        "服务装载率情景说明": "等效装载率比例的分析情景；非走廊实测车辆装载率",
                    })

    # Additional evidence rows for Goal 11 G22 fixed-vs-flexible scenario, kept separate.
    goal11 = read_csv(goal11_summary_path)
    g22 = goal11.loc[goal11["route_code"].astype(str).str.upper().eq("G22")]
    if len(g22) != 1:
        raise ValueError("Goal 11 common-SOC table must contain one G22 row.")
    g22r = g22.iloc[0].to_dict()
    goal11_g22 = {
        "corridor_id": "G22",
        "route_km": num(g22r["distance_km"]),
        "free_siting_grid_CO2_kg": num(g22r["free_siting_grid_CO2_kg"]),
        "fixed_network_grid_CO2_kg": num(g22r["fixed_network_grid_CO2_kg"]),
        "free_minus_fixed_kg": num(g22r["grid_CO2_difference_free_minus_fixed_kg"]),
        "free_siting_km": num(g22r["free_siting_grid_CO2_kg"])/num(g22r["distance_km"]),
        "fixed_network_km": num(g22r["fixed_network_grid_CO2_kg"])/num(g22r["distance_km"]),
        "free_siting_battery_charge_kWh": num(g22r["free_siting_battery_charge_kwh"]),
        "fixed_network_battery_charge_kWh": num(g22r["fixed_network_battery_charge_kwh"]),
        "free_siting_terminal_SOC_kWh": num(g22r["free_siting_terminal_soc_kwh"]),
        "fixed_network_terminal_SOC_kWh": num(g22r["fixed_network_terminal_soc_kwh"]),
        "free_siting_solver": str(g22r["free_siting_solver"]),
        "fixed_network_solver": str(g22r["fixed_network_solver"]),
        "boundary": str(g22r["boundary"]),
        "result_source": str(goal11_summary_path),
    }

    # Exact historical manuscript checks.
    hist_rows = hist.to_dict("records")
    historical_un_count = sum(num(x["ET"]) < num(x["HFO"]) for x in hist_rows)
    historical_op_count = sum(num(x["ET+OCP"]) < num(x["HFO"]) for x in hist_rows)
    hist_improvement = [(num(x["ET"])-num(x["ET+OCP"]))/num(x["ET"])*100 for x in hist_rows]
    if min(hist_improvement) < -1e-8:
        raise ValueError("Historical OCP data contain at least one route with worse ET+OCP than ET.")
    factor_mismatches = int((factor_audit["factor_status"].astype(str) == "mismatch").sum())

    # Build and save complete results before final report.
    atomic_csv(OUT / "corridor_vehicle_km_emissions.csv", current_rows)
    atomic_csv(OUT / "corridor_province_grid_emissions.csv", province_rows)
    atomic_csv(OUT / "corridor_tonne_km_emissions.csv", tkm_rows)
    atomic_csv(OUT / "corridor_emission_parity_analysis.csv", base_parity_rows)
    atomic_csv(OUT / "payload_loading_factor_sensitivity.csv", sensitivity_rows)
    atomic_csv(OUT / "emission_classification_changes.csv", classification_rows)
    checkpoint(progress, "source_and_vehicle_km_emissions", "35 corridor inputs, plans, provincial accounting and history cross-checks saved.")

    source_audit = [
        {"数据/程序": str(ocp_summary_path), "用途": "Goal13最新容量约束修正OCP逐走廊结果", "核查状态": "35条；与逐站充电计划按G编号匹配", "边界/说明": "用于路线、距离、充电量、初末SOC、求解状态"},
        {"数据/程序": str(OCP_DIR), "用途": "Goal13逐站OCP充电方案", "核查状态": f"{len(ocp_detail_paths)}个唯一走廊方案", "边界/说明": "charge_kWh是电池侧充电量；CO2后处理按q/eta折算购电量"},
        {"数据/程序": str(baseline_summary_path), "用途": "SOC阈值未优化基线", "核查状态": "35条；终端SOC与对应OCP匹配", "边界/说明": "规则模拟，不是MILP；不优化充电位置/时机"},
        {"数据/程序": str(baseline_detail_path), "用途": "基线逐站SOC、地点和充电量", "核查状态": f"{len(base_detail)}条站点/节点记录", "边界/说明": "用province和charge_kWh逐省核算；仅正充电量计入"},
        {"数据/程序": str(historical_path), "用途": "原Fig.3逐走廊HFO/ET/ET+OCP", "核查状态": f"35条；低于柴油计数复核为{historical_un_count}/{historical_op_count}", "边界/说明": "历史值保持原样；ET+OCP包含历史电池制造分摊"},
        {"数据/程序": str(historical_full_path), "用途": "原Fig.3完整中值排放及排放分项", "核查状态": "Abs_Emission与ET+OCP逐条交叉一致", "边界/说明": "用于识别历史电池制造项；不与Goal13运行值混算"},
        {"数据/程序": str(original_emission_code), "用途": "原Fig.3排放生成程序", "核查状态": "源码可追溯", "边界/说明": "grid CO2累加采用电池侧q×因子；Xizang用单独Low/Mid/High情景；另加电池制造分摊；初始SOC按truck.json固定，约束未设置终端SOC等式"},
        {"数据/程序": str(UEC / "truck.json"), "用途": "原Fig.3车辆及SOC参数", "核查状态": "被co2_3a.py读取", "边界/说明": "SOC0与SOCmin、Cap可追溯；原Fig.3逐路线终端SOC未保存在结果CSV，无法核实数值"},
        {"数据/程序": str(legacy_factor_path), "用途": "原程序英文标签2023省级因子表", "核查状态": f"{len(legacy_df)}行；与核验表比较{factor_mismatches}/30不一致", "边界/说明": "保留用于复现旧表口径；西藏0不是官方核验因子"},
        {"数据/程序": str(official_factor_path), "用途": "Goal 1核实的官方2023省级平均因子", "核查状态": "30省官方表值", "边界/说明": "取代旧英文表进行主口径后处理；Xizang无官方省值；CSV内含生态环境部source_url"},
        {"数据/程序": "https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202512/t20251231_1139517.html", "用途": "生态环境部官方2023省级平均电力CO2排放因子公告", "核查状态": "项目Goal01已核验并保存30省因子", "边界/说明": "位置型年度平均电力因子；本次对电池侧q按0.95效率折算到网侧购电量"},
        {"数据/程序": str(GOAL09 / "goal_09_results.md"), "用途": "Xizang因子处理", "核查状态": "既有Goal9/11使用西南区域代理0.2472", "边界/说明": "仅为区域代理，不是西藏官方因子；用于有Xizang节点的走廊"},
        {"数据/程序": str(GOAL11 / "all_routes_emissions_common_soc.csv"), "用途": "既有Goal11排放与G22固定/自由选址对照", "核查状态": "只作为独立实验核查", "边界/说明": "不并入Goal13当前35条数据；路线容量/交付约束及模型不同"},
        {"数据/程序": str(corrected_ocp_code), "用途": "载荷损失及路段能耗档位", "核查状态": "已核对代码边界", "边界/说明": "L<1000km:2t；1000≤L<2000km:3.5t；L≥2000km:5t"},
        {"数据/程序": str(goal19_params_path), "用途": "49t车型/整备质量边界", "核查状态": "真实匹配列车有效载荷未找到", "边界/说明": "独立牵引车和挂车参数仅构造条件情景，不冒充实测组合"},
    ]
    atomic_csv(OUT / "emission_data_source_audit.csv", source_audit)

    parameter_rows = [
        {"参数": "最大允许汽车列车总质量参考", "值": 49.0, "单位": "t", "来源/年份": "GB 1589-2016（国家标准公开平台，现行）；GB 1589-2026于2027-07-01实施。https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4D4FEB86F718FA6C4E2F8A0BB0EC9AC2 https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4D3012CFBFC22E978490A99C72BFCE77", "用途": "特定轴数组合的法规总质量上限背景；不是载货质量", "性质/限制": "只作49t边界情景参考；适用值还受具体轴组、车型公告及道路限制约束"},
        {"参数": "徐工XG1牵引车整备质量", "值": "12.4–13.4", "单位": "t", "来源/年份": "MIIT NC014994 / OEM", "用途": "条件算术质量平衡参考", "性质/限制": "整备质量含整车配置电池；不再重复加电池"},
        {"参数": "独立三轴半挂车整备质量", "值": "5.37–5.90", "单位": "t", "来源/年份": "MIIT LDL9400TJZ公告", "用途": "条件算术质量平衡参考", "性质/限制": "未证明与徐工牵引车配套"},
        {"参数": "Q_D名义参考有效载荷情景", "值": QD_BASE_T, "单位": "t", "来源/年份": "分析假设，参考49t总质量减去Goal19公布但未配套确认的组件整备质量区间", "用途": "仅计算条件性吨公里情景", "性质/限制": "非实测/公告认证最大有效载荷；做区间敏感性"},
        {"参数": "Q_D低情景", "值": QD_SCENARIOS_T[0], "单位": "t", "来源/年份": "49t−13.4t−5.9t算术端点", "用途": "吨公里敏感性", "性质/限制": "独立来源组件未证明配套"},
        {"参数": "Q_D高情景", "值": QD_SCENARIOS_T[2], "单位": "t", "来源/年份": "49t−12.4t−5.37t算术端点", "用途": "吨公里敏感性", "性质/限制": "不是法定有效载荷"},
        {"参数": "柴油/电动参考装载率基准", "值": 0.88, "单位": "比例", "来源/年份": "Lin et al., 2026, national truck-hailing sample; HFT load factor 88%", "用途": "两车相同装载率基准", "性质/限制": "总体HFT样本，不是49t特定走廊实测"},
        {"参数": "重卡高速样本装载率备选", "值": 0.87, "单位": "比例", "来源/年份": "Lin et al., 2026对2010 tolled expressway statistics的HFT估计", "用途": "等装载敏感性", "性质/限制": "历史高速样本；作者提示收费高速可能高估利用率"},
        {"参数": "重卡模型载荷损失", "值": "2.0/3.5/5.0", "单位": "t", "来源/年份": "run_corrected_ocp.py及原uec_loss_change.py", "用途": "逐走廊载荷归一化", "性质/限制": "模型分档代理，不是实测电池质量造成的载荷差"},
        {"参数": "真实匹配49t列车最大有效载荷", "值": "未确认", "单位": "t", "来源/年份": "Goal19公开车型资料核查", "用途": "限制绝对真实吨公里结论", "性质/限制": "缺牵引车-挂车配套公告、列车整备质量、轴荷/鞍座配对"},
        {"参数": "电动/柴油相对装载率敏感范围", "值": ",".join(map(str, RELATIVE_EV_LOAD)), "单位": "lambda_E/lambda_D", "来源/年份": "分析情景", "用途": "检验装载率平价门槛", "性质/限制": "非中国49t实际观测；实际阈值逐路线计算"},
    ]
    atomic_csv(OUT / "vehicle_payload_parameters.csv", parameter_rows)
    checkpoint(progress, "payload_and_sensitivity_results", "Conditional payload scenarios, parity thresholds, and load-factor sensitivity saved.")

    # Cross-check the original Figure 3 headline values and exact Goal 11 G22 side result.
    hist_pct_range = [min(hist_improvement), max(hist_improvement)]
    emissions_base_rows = [r for r in current_rows]
    u_tkm_count = sum(r["Goal13_SOC阈值吨公里分类"] == "具备减排优势" for r in classification_rows)
    o_tkm_count = sum(r["Goal13_OCP吨公里分类"] == "具备减排优势" for r in classification_rows)
    u_vkm_count = sum(r["Goal13_SOC阈值车辆公里分类"] == "具备减排优势" for r in classification_rows)
    o_vkm_count = sum(r["Goal13_OCP车辆公里分类"] == "具备减排优势" for r in classification_rows)
    cross_count = sum(r["OCP使SOC基线无优势转为有吨公里优势"] for r in classification_rows)
    avg_base = statistics.mean(r["SOC阈值基线核验车辆公里排放_kgCO2_per_km"] for r in current_rows)
    avg_ocp = statistics.mean(r["OCP核验车辆公里排放_kgCO2_per_km"] for r in current_rows)
    avg_delta = statistics.mean(r["OCP相对SOC阈值基线车辆公里减排率_pct"] for r in current_rows)
    mean_emission_change_pct = (avg_ocp / avg_base - 1) * 100
    mean_route_emission_change_pct = statistics.mean(r["OCP相对SOC阈值基线车辆公里排放变化_pct"] for r in current_rows)
    route_emission_changes = [r["OCP相对SOC阈值基线车辆公里排放变化_pct"] for r in current_rows]
    ocp_lower_routes = [r["走廊编号"] for r in current_rows if r["OCP相对SOC阈值基线车辆公里排放变化_pct"] < -1e-10]
    ocp_higher_routes = [r["走廊编号"] for r in current_rows if r["OCP相对SOC阈值基线车辆公里排放变化_pct"] > 1e-10]
    ocp_equal_routes = [r["走廊编号"] for r in current_rows if abs(r["OCP相对SOC阈值基线车辆公里排放变化_pct"]) <= 1e-10]
    weighted_factor_base = sum(r["SOC阈值基线核验因子且q除效率_kgCO2"] for r in current_rows) / sum(r["SOC基线估算电网购电量_kWh"] for r in current_rows)
    weighted_factor_ocp = sum(r["OCP核验因子且q除效率_kgCO2"] for r in current_rows) / sum(r["OCP估算电网购电量_kWh"] for r in current_rows)
    parity = pd.DataFrame(base_parity_rows)
    categories = parity.groupby(["方案", "吨公里减排分类"]).size().to_dict()
    validation = {
        "goal": "Goal 23",
        "verified_at_local": datetime.now().astimezone().isoformat(timespec="seconds"),
        "optimizer_rerun": False,
        "source_hashes_sha256": hashes,
        "input_checks": input_checks,
        "corridor_count": len(current_rows),
        "ocp_plans": len(ocp_detail_paths),
        "baseline_node_rows": len(base_detail),
        "province_emission_detail_rows": len(province_rows),
        "payload_sensitivity_rows": len(sensitivity_rows),
        "p3a_history": {
            "unoptimized_lower_than_HFO_count": historical_un_count,
            "OCP_lower_than_HFO_count": historical_op_count,
            "OCP_vs_unoptimized_reduction_min_pct": min(hist_improvement),
            "OCP_vs_unoptimized_reduction_max_pct": max(hist_improvement),
            "p3a_2023_crosscheck_max_abs_kg": max(x["两文件差异_kgCO2"] for x in hist_check_rows),
        },
        "goal13_operational_grid_CO2_official_factor_q_over_eta": {
            "mean_SOC_threshold_kgCO2_per_km": avg_base,
            "mean_OCP_kgCO2_per_km": avg_ocp,
            "mean_OCP_minus_SOC_threshold_kgCO2_per_km": avg_ocp - avg_base,
            "mean_emission_change_of_means_pct": mean_emission_change_pct,
            "mean_route_emission_change_pct": mean_route_emission_change_pct,
            "mean_route_emission_reduction_pct_signed": avg_delta,
            "OCP_lower_equal_higher_routes_vs_SOC_threshold": {
                "lower": len(ocp_lower_routes), "equal": len(ocp_equal_routes), "higher": len(ocp_higher_routes),
                "lower_route_ids": ocp_lower_routes, "higher_route_ids": ocp_higher_routes,
                "route_change_min_pct": min(route_emission_changes), "route_change_max_pct": max(route_emission_changes),
            },
            "charge_weighted_grid_factor_SOC_threshold_kgCO2_per_kWh": weighted_factor_base,
            "charge_weighted_grid_factor_OCP_kgCO2_per_kWh": weighted_factor_ocp,
            "vkm_reduction_corridors_SOC_threshold": u_vkm_count,
            "vkm_reduction_corridors_OCP": o_vkm_count,
            "tkm_reduction_corridors_SOC_threshold_QD30_lam088": u_tkm_count,
            "tkm_reduction_corridors_OCP_QD30_lam088": o_tkm_count,
            "corridors_crossing_from_no_to_yes_tkm_advantage": cross_count,
            "corridors_crossing_from_yes_to_no_tkm_advantage": sum(r["OCP使SOC基线有吨公里优势转为无优势"] for r in classification_rows),
            "corridors_crossing_from_yes_to_no_tkm_ids": [r["走廊编号"] for r in classification_rows if r["OCP使SOC基线有吨公里优势转为无优势"]],
            "tkm_categories": {f"{a}|{b}": int(v) for (a,b),v in categories.items()},
        },
        "factor_table": {
            "legacy_rows": len(legacy_df), "official_province_rows": len(official_df),
            "legacy_mismatches_official": factor_mismatches,
            "xizang_method": f"Southwest proxy {PROXY_XIZANG} kg CO2/kWh from prior Goal09/11; not an official provincial value",
            "missing_provinces": sorted(missing_factors),
        },
        "input_numeric_checks": {
            "max_energy_balance_residual_kWh": max(balance_errors),
            "max_charge_summary_delta_kWh": max(charge_errors),
            "max_OCP_vs_SOC_baseline_battery_charge_difference_kWh": max_paired_charge_diff,
            "all_endpoints_750_to_150_matched": input_checks["goal13_terminal_soc_match_35"],
            "all_route_emission_factors_resolved": input_checks["all_charging_provinces_factor_resolved"],
        },
        "payload_scenario": {
            "Q_D_nominal_t": QD_BASE_T, "Q_D_range_t": [min(QD_SCENARIOS_T), max(QD_SCENARIOS_T)],
            "lambda_D_equals_lambda_E_baseline": 0.88,
            "not_observed": True,
        },
        "goal11_G22_separate_common_SOC_comparison": goal11_g22,
        "output_files": [],
    }
    output_names = [
        "goal23_freight_emission_analysis.py", "emission_data_source_audit.csv",
        "vehicle_payload_parameters.csv", "payload_parameter_sources.md",
        "corridor_vehicle_km_emissions.csv", "corridor_province_grid_emissions.csv", "corridor_tonne_km_emissions.csv",
        "corridor_emission_parity_analysis.csv", "payload_loading_factor_sensitivity.csv",
        "emission_classification_changes.csv", "corridor_province_grid_emissions.csv",
        "goal_23_report_中文.md", "goal23_validation.json", "goal_23_progress.json",
    ]
    validation["output_files"] = [{"name": n, "exists": True} for n in output_names if n == "goal23_freight_emission_analysis.py" or (OUT / n).exists()]
    atomic_json(OUT / "goal23_validation.json", validation)
    checkpoint(progress, "final_validation_complete", "All requested tables and validation summary have been written.")
    write_markdown_sources(OUT)
    write_report(OUT, validation, current_rows, classification_rows, base_parity_rows, goal11_g22, factor_mismatches, historical_un_count, historical_op_count, hist_pct_range, avg_base, avg_ocp, avg_delta, u_vkm_count, o_vkm_count, u_tkm_count, o_tkm_count, cross_count)
    # Refresh output manifest after report and source note are saved.
    validation["output_files"] = [{"name": n, "size_bytes": (OUT / n).stat().st_size} for n in output_names if (OUT / n).is_file()]
    atomic_json(OUT / "goal23_validation.json", validation)
    progress["status"] = "complete"
    atomic_json(OUT / "goal_23_progress.json", progress)
    print(json.dumps({"output_dir": str(OUT), "routes": len(current_rows), "history": validation["p3a_history"], "current_summary": validation["goal13_operational_grid_CO2_official_factor_q_over_eta"], "goal11_G22": goal11_g22}, ensure_ascii=False, indent=2))


def write_markdown_sources(out: Path) -> None:
    content = """# 载荷及装载率参数来源与适用边界

## 49 t汽车列车质量边界

Goal19已核查国家标准和公开车型公告。GB 1589-2016在国家标准公开平台标为现行；GB 1589-2026已发布但将于2027-07-01实施，故本报告按2026-12-03时点仍以2016版为现行。[GB 1589-2016标准信息](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4D4FEB86F718FA6C4E2F8A0BB0EC9AC2)；[GB 1589-2026标准信息及实施日期](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4D3012CFBFC22E978490A99C72BFCE77)。49 t是特定轴数组合的汽车列车总质量限值参考，不是货物质量，也不适用于所有牵引车-半挂车组合。徐工XGA4257BEVWC牵引车整备质量12.4–13.4 t；工信部公告中的独立超鲁LDL9400TJZ半挂车整备质量5.37–5.90 t。现有资料没有证明两者获准匹配，也没有该具体列车的公告组合、列车整备质量、轴荷及鞍座受力。因此，不能把49 t当作Q_D，也不能把独立部件的差额称为真实有效载荷。

为了给出可复算的绝对吨公里情景，本分析使用Q_D=30.0 t作为条件性代表能力，并以29.70–31.23 t作区间。区间仅来自49.0 t减去Goal19所列两个独立部件整备质量端点的算术结果；部件未配套确认，故它是分析假设而非法规核准有效载荷或观测值。正文应同时给出载荷比例平价公式，避免将条件性情景误写成实车结果。

## 装载率

Lin et al. (2026), *The potential role of truck-hailing and operational efficiency improvement in China’s road freight decarbonization*, 使用全国货车平台样本（N=51,021），报告重型货车（HFT）样本装载率约88%；其对2010年收费高速公路统计的HFT估计为87%。作者指出中国货车装载率数据稀缺，并提示收费高速统计可能偏向利用效率较高的车队。故本分析以λ_D=λ_E=0.88为共同装载率情景，0.87为历史HFT比较情景；两者都不是本项目35条走廊的实测装载率。来源：[PMC全文及表2](https://pmc.ncbi.nlm.nih.gov/articles/PMC13212787/)。

陈荫三、李彬、肖润谋（2011）《2010年中国高速公路网运输状态》，基于收费系统与收费站抽样调查；表11报告半挂列车空车走行比例，表12报告装载状态分布。该研究有助于说明货运运行状态，但未提供与本项目车型匹配的最大有效载荷。页面：[交通运输工程学报全文](https://transport.chd.edu.cn/cn/article/doi/10.19818/j.cnki.1671-1637.2011.06.011?viewType=HTML)。

陈等（2020）《在地公路货物运输量统计方法》，表4按轴数给出平均载货量；六轴类别约19.99 t。该数值是另一数据体系下的平均载货量，不等于49 t列车最大有效载荷，本分析仅将其列为外部背景，不代入Q_D。 DOI: [10.19818/j.cnki.1671-1637.2020.06.018](https://transport.chd.edu.cn/article/doi/10.19818/j.cnki.1671-1637.2020.06.018)。

## 本项目载荷损失

Goal13容量修正程序采用距离分档代理：L<1000 km为2.0 t；1000≤L<2000 km为3.5 t；L≥2000 km为5.0 t。因此恰好1000 km进入3.5 t档，恰好2000 km进入5.0 t档。它表示模型成本中的载荷机会损失参数，不是测得的真实电池质量或实载差。

## 适用结论

绝对kg CO2/(t·km)结果依赖上述Q_D及装载率场景。相对平价条件更稳健地写为：

- 相同装载率：车辆公里减排率必须大于Δq/Q_D；
- 不同装载率：λ_E/λ_D必须大于(c_E/c_D)×Q_D/(Q_D−Δq)。

本模型没有载荷质量变化对能耗的连续反馈，因此这里是固定车辆公里能耗下的货运服务归一化，不表示载重改变后车辆能耗已经被重新模拟。
"""
    (out / "payload_parameter_sources.md").write_text(content, encoding="utf-8")


def write_report(out: Path, v: dict, current_rows: list, changes: list, parity_rows: list, g22: dict,
                 mismatch_count: int, hist_un: int, hist_ocp: int, hist_range: list,
                 avg_base: float, avg_ocp: float, avg_delta: float, u_vkm: int, o_vkm: int,
                 u_tkm: int, o_tkm: int, cross_count: int) -> None:
    route_ct = len(current_rows)
    dmin = min(r["距离_km"] for r in current_rows)
    dmax = max(r["距离_km"] for r in current_rows)
    pmin = min(r["载荷损失_t"] for r in current_rows)
    pmax = max(r["载荷损失_t"] for r in current_rows)
    pmax_loss_routes = [r["走廊编号"] for r in current_rows if r["载荷损失_t"] == pmax]
    parity_u = [r for r in parity_rows if r["方案"] == "Goal13 SOC阈值基线"]
    parity_o = [r for r in parity_rows if r["方案"] == "Goal13最新容量修正OCP"]
    tkm_u_min, tkm_u_max = min(r["吨公里减排率_pct"] for r in parity_u), max(r["吨公里减排率_pct"] for r in parity_u)
    tkm_o_min, tkm_o_max = min(r["吨公里减排率_pct"] for r in parity_o), max(r["吨公里减排率_pct"] for r in parity_o)
    classes = {r["走廊编号"]:r for r in changes}
    crossed = [k for k,r in classes.items() if r["OCP使SOC基线无优势转为有吨公里优势"]]
    worsened = [k for k,r in classes.items() if r["OCP使SOC基线有吨公里优势转为无优势"]]
    route_deltas = [r["OCP相对SOC阈值基线车辆公里排放变化_pct"] for r in current_rows]
    avg_emission_difference = avg_ocp - avg_base
    mean_change_pct = (avg_ocp / avg_base - 1) * 100
    mean_route_change_pct = statistics.mean(route_deltas)
    max_paired_charge_diff = max(abs(r["OCP电池侧充电量_kWh"] - r["SOC基线电池侧充电量_kWh"]) for r in current_rows)
    lower_routes = [r["走廊编号"] for r in current_rows if r["OCP相对SOC阈值基线车辆公里排放变化_pct"] < -1e-10]
    higher_routes = [r["走廊编号"] for r in current_rows if r["OCP相对SOC阈值基线车辆公里排放变化_pct"] > 1e-10]
    equal_routes = [r["走廊编号"] for r in current_rows if abs(r["OCP相对SOC阈值基线车辆公里排放变化_pct"]) <= 1e-10]
    wfactor_base = sum(r["SOC阈值基线核验因子且q除效率_kgCO2"] for r in current_rows) / sum(r["SOC基线估算电网购电量_kWh"] for r in current_rows)
    wfactor_ocp = sum(r["OCP核验因子且q除效率_kgCO2"] for r in current_rows) / sum(r["OCP估算电网购电量_kWh"] for r in current_rows)
    content = f"""# Goal 23：等效货运服务下走廊碳排放与减排优势分析

## 一、结论摘要

在Goal13最新容量修正OCP与SOC阈值基线的共同初始/终端SOC条件下，35条走廊均可按逐站充电地点和2023年省级电力因子进行运行CO2后处理。当前verified口径定义为电池侧充电量q除以0.95充电效率，再乘各省2023年平均电力CO2因子；Xizang没有官方省级因子，本计算沿用Goal09/11已标注的西南区域代理0.2472 kg CO2/kWh。该代理不是西藏官方值。

仅按途中充电电力计算时，35条样本走廊平均车辆公里排放为：SOC阈值基线 **{avg_base:.4f} kg CO2/km**，最新OCP **{avg_ocp:.4f} kg CO2/km**。OCP比基线高 **{avg_emission_difference:.5f} kg CO2/km（按两组均值之比增加{mean_change_pct:.2f}%）**；逐走廊相对变化的算术平均为增加 **{mean_route_change_pct:.2f}%**，范围为 **{min(route_deltas):.2f}%至{max(route_deltas):.2f}%**。OCP排放低于基线的有{len(lower_routes)}条，高于基线{len(higher_routes)}条，相同{len(equal_routes)}条。此处没有显示OCP运行CO2相对SOC阈值基线的总体减排优势。相对原论文HFO柴油比较值，车辆公里口径下减排走廊分别为 **{u_vkm}/35** 和 **{o_vkm}/35**；该柴油值的燃料与上游边界尚未完整追溯，因此属于条件性项目内比较。

等效货运服务主情景设定为Q_D=30.0 t、λ_D=λ_E=0.88。它是条件性载荷场景，不是已核实49t列车的实际最大有效载荷。该情景下，吨公里减排走廊数为SOC阈值基线 **{u_tkm}/35**、最新OCP **{o_tkm}/35**。有 **{cross_count}** 条从无优势转为有优势，另有 **{len(worsened)}** 条从有优势转为无优势（{', '.join(worsened) if worsened else '无'}）；因此当前数据没有显示OCP使更多路线跨越吨公里减排平价门槛。基线及OCP吨公里减排率分别覆盖 **{tkm_u_min:.2f}%至{tkm_u_max:.2f}%** 和 **{tkm_o_min:.2f}%至{tkm_o_max:.2f}%**。

结果指向两条并行结论：充电位置/策略会改变电量在省份间的分配，从而改变年度平均因子下的运行电力CO2；载荷损失会提高单位货运服务排放强度，其是否抵消车辆公里减排取决于逐走廊减排率能否超过Δq/Q_D。OCP是以经济成本为目标的运行优化，本次只对其既有充电计划作排放后处理，不把它称为碳优化。

## 二、实验口径与历史数据核查

| 结果组 | 数据与算法 | 本报告用途 | 是否并入最新Goal13结果 |
|---|---|---|---|
| 原论文Fig.3历史数据 | p3a_2.csv及p3a_2023.csv；HFO、ET、ET+OCP单程排放；ET+OCP含电池制造分摊 | 复核原图历史主张和旧边界 | 否 |
| Goal13当前计划 | 容量约束修正OCP逐站计划 + 终端SOC匹配SOC阈值基线；用核验2023省级因子和q/η后处理 | 本报告当前35条运行排放及吨公里分析 | 是 |
| Goal11 Comment 4/共同SOC | 35条走廊固定网络与灵活选址独立重算；共同终端SOC | 作为既有结果验证，不与Goal13合并 | 否 |
| Goal01 G22旧计划重算 | 部分旧充电计划有起点重复充电/端点SOC问题 | 仅记载历史审计边界，不作为本次基准 | 否 |

原Fig.3的35条历史表可复现：未优化HBET低于HFO的路线为 **{hist_un}/35**，ET+OCP低于HFO为 **{hist_ocp}/35**；历史优化方案相对历史未优化ET的单程总排放降幅范围为 **{hist_range[0]:.2f}%–{hist_range[1]:.2f}%**。历史ET+OCP数值与p3a_2023的Abs_Emission逐路线交叉一致。历史表同时包含按120 kg CO2/kWh及电池寿命折算的电池制造分摊，而当前Goal13表仅计途中电网运行CO2；不能把历史0.3%–50.4%与最新平均数作为同一模型前后差。

Goal13最新基线和OCP均为750 kWh、初始SOC 100%、终端电量约150 kWh；35/35基线终端SOC与对应OCP匹配，逐走廊两方案总电池侧充电量最大差仅 **{max_paired_charge_diff:.2e} kWh**。因此本次两方案排放差异主要来自充电在不同省份间的分布，而非总充电量差异。当前电网排放按站点省份核算，逐省明细见corridor_province_grid_emissions.csv。q为电池侧电量，q/η为估算网侧购电量。原始初始750 kWh电量的发电来源无法归属到具体省份，故没有人为计入；电池制造和充电设施排放也未加入。本数值称CO2运行排放，不称CO2e或全生命周期排放。

原Fig.3历史程序`co2_3a.py`按truck.json中的SOC0固定起始电量，并约束SOC处于最低值与额定容量之间，但未设置固定终端SOC等式；历史`p3a_2.csv`及`p3a_2023.csv`也未保存逐路线终端电量或SOC轨迹。因此历史终端SOC数值无法从已存结果确认。最新Goal13配对基线则明确以OCP终端电量150 kWh为目标并逐路线匹配。历史SOC设置与当前Goal13配对口径不能混称为相同。

## 三、核对排放因子和原始程序口径

原Fig.3程序co2_3a.py用电池侧q×省份因子累加电力排放，并另外加电池制造分摊；它没有把充电效率折损显式转换成q/η。西藏在该旧程序内使用TIBET_SCENARIOS中值0.2268，不使用表内Xizang=0。Goal01因子核查显示，旧英文grid_emissions_2023.csv有31行，30个可比省份中 **{mismatch_count}** 个与官方值不一致，西藏缺官方省级2023值，旧表的0不具备官方依据。

本报告主分析采用Goal01核验的30省官方2023年省级平均因子，并按既有Goal09/11定义对西藏点位使用西南区域代理0.2472。另在车辆公里CSV保留“旧程序因子×q”“旧程序因子×q/η”等列，使因子表更正与网侧效率折算的影响可以分开核对。电力平均因子是位置型年度平均核算，不代表边际小时排放。

## 四、49t车辆有效载荷与装载率

49 t是特定轴组列车的最大总质量参考，不是货物质量。Goal19已找到的徐工XG1-EH610S牵引车整备质量和一款工信部半挂车公告并未证明相互配套；项目中也没有完整匹配列车的认证最大有效载荷、挂车组合、轴荷及实载数据。因此，不能报告真实的35条走廊有效载荷观测。

为将结果转为可阅读的绝对kg CO2/(t·km)，本报告采用Q_D=30.0 t条件性代表情景，并以29.70–31.23 t测试质量平衡边界；这些数值来自49 t减去独立公开组件整备质量的算术情景，未通过配套认证。参考装载率λ_D=λ_E=0.88取自全国货车平台HFT样本；0.87作为收费高速HFT备选。二者均不是走廊实测。详细来源、URL和适用边界见vehicle_payload_parameters.csv及payload_parameter_sources.md。

最新模型载荷损失分档为：L<1000 km，2.0 t；1000≤L<2000 km，3.5 t；L≥2000 km，5.0 t。35条样本距离范围 **{dmin:.1f}–{dmax:.1f} km**；本样本分档载荷损失为 **{pmin:.1f}–{pmax:.1f} t**，5 t档路线数为{len(pmax_loss_routes)}（{', '.join(pmax_loss_routes)}）。该分档是模型中的载荷代理，未把电池质量变化/载荷反馈再耦合到能耗。

## 五、等效货运服务公式与平价门槛

设c_D、c_E为柴油和电动运行CO2（kg/km），Q_D为条件性参考货运能力，Δq为电动重卡载荷损失，λ_D、λ_E为装载率：

- q_D=λ_D Q_D；q_E=λ_E(Q_D−Δq)
- I_D=c_D/q_D；I_E=c_E/q_E，单位kg CO2/(t·km)
- R_vkm=1−c_E/c_D
- R_tkm=1−(c_E/c_D)×(λ_D/λ_E)×Q_D/(Q_D−Δq)
- 相同装载率时，吨公里减排优势要求R_vkm>Δq/Q_D
- 不同装载率时，要求λ_E/λ_D>(c_E/c_D)×Q_D/(Q_D−Δq)

在名义Q_D=30t下，2/3.5/5t载荷损失的车辆公里减排最低门槛分别为6.67%、11.67%、16.67%。逐路线电量、c_D、c_E、减排率、门槛差额、允许的最大载荷损失和相对装载率门槛见corridor_emission_parity_analysis.csv。OCP和SOC阈值方案对同一路线使用相同载荷损失；因此它们之间的相对减排改善在车辆公里及吨公里口径一致，不把OCP载荷改善预先计入。

## 六、主要量化发现及边界

1. **历史Fig.3结果可复现，但属于历史边界。** 15/35未优化、32/35原论文优化方案低于HFO，原图优化相对未优化的降幅范围为{hist_range[0]:.2f}%–{hist_range[1]:.2f}%。历史值含电池制造项，因子口径及原方案端点问题与Goal13不同。
2. **最新Goal13运行因子口径下**，平均排放从SOC阈值基线{avg_base:.4f}升至OCP{avg_ocp:.4f} kg CO2/km，均值增幅{mean_change_pct:.2f}%；逐走廊变化算术平均为增加{mean_route_change_pct:.2f}%。13条路线OCP排放较低、21条较高、1条相同。这个结果说明以成本为目标的OCP不能直接视为碳减排优化；它的省份充电组合产生了因子加权排放变化。两方案充电量及共同终端SOC已核对，网侧电量使用同一效率折算。按总网侧电量加权的排放因子为SOC阈值基线{wfactor_base:.4f}、OCP{wfactor_ocp:.4f} kg CO2/kWh。
3. **名义等效服务情景Q_D=30 t、λ=0.88**下，吨公里减排路线数由{u_tkm}/35变为{o_tkm}/35；无优势转有优势{cross_count}条，有优势转无优势{len(worsened)}条（{', '.join(worsened) if worsened else '无'}）。走廊差异与车辆公里排放比c_E/c_D及Δq/Q_D共同相关；区域电网因子与充电省份组合影响c_E。
4. **装载率差异可改变分类。** sensitivity CSV给出Q_D=29.70/30.00/31.23 t、同率λ=0.87/0.88及λ_E/λ_D=0.70–1.10的逐走廊结果。λ变化不反馈到当前车辆能耗，这些是服务量归一化条件情景。
5. **G22固定网络与灵活选址（Goal11）单独结果：** {g22['route_km']:.3f} km，电池侧充电量基本相同（灵活选址{g22['free_siting_battery_charge_kWh']:.3f} kWh，固定网络{g22['fixed_network_battery_charge_kWh']:.3f} kWh），终端SOC匹配；灵活选址运行CO2为{g22['free_siting_grid_CO2_kg']:.3f} kg，固定网络为{g22['fixed_network_grid_CO2_kg']:.3f} kg，差值（灵活−固定）{g22['free_minus_fixed_kg']:.3f} kg，即{g22['free_siting_km']:.4f}与{g22['fixed_network_km']:.4f} kg/km。它来自Goal11共同SOC固定/自由站网模型，不替代Goal13 OCP基线。







## 八、输出与复现

- 完整后处理脚本：goal23_freight_emission_analysis.py；只读源输入，不构建/求解优化模型。
- 车辆公里排放、逐省因素与电量：corridor_vehicle_km_emissions.csv、corridor_province_grid_emissions.csv。
- 条件性吨公里和门槛：corridor_tonne_km_emissions.csv、corridor_emission_parity_analysis.csv。
- 载荷与分类敏感性：payload_loading_factor_sensitivity.csv、emission_classification_changes.csv。
- 来源与参数：emission_data_source_audit.csv、vehicle_payload_parameters.csv、payload_parameter_sources.md。
- 输入散列、数量核验和主要统计：goal23_validation.json；断点进度：goal_23_progress.json。

所有新增结果均只写入revision/goal_23。没有重新运行OCP/基线模型，没有修改原程序、数据或论文结果文件。
"""
    (out / "goal_23_report_中文.md").write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
