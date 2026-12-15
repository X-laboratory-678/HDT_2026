# -*- coding: utf-8 -*-
"""Goal 29: post-process Scope B environmental sensitivities.

No optimization is run. The script reuses Goal 23's saved, route-specific
province charging allocation and initial-energy attribution, preserves the
Goal 23 Scope B accounting boundary, and checkpoints each parameter family.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import math
import os
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
REV = ROOT / "revision"
OUT = Path(__file__).resolve().parent
GO23 = REV / "goal_23"
GO23S = GO23 / "supplement"
GO7 = REV / "goal_07"
GO6 = REV / "goal_06"
GO2 = REV / "goal_02"
GO15 = REV / "goal_15"
GO27S = REV / "goal_27" / "supplement"

FILES = {
    "vehicle": GO23S / "harmonized_vehicle_km_emissions.csv",
    "tonne": GO23S / "harmonized_tonne_km_emissions.csv",
    "province": GO23S / "province_energy_emission_cost_detail.csv",
    "initial": GO23S / "initial_battery_energy_accounting.csv",
    "goal23_payload": GO23S / "payload_loading_factor_sensitivity.csv",
    "goal7_factorial": GO7 / "emissions_factorial_35corridors.csv",
    "goal6_payload": GO6 / "figure3_payload_ratio_sensitivity.csv",
    "goal2_battery_life": GO2 / "g2_battery_life_sensitivity.csv",
    "goal27_jia": GO27S / "jia_pathway_corridor_emissions.csv",
    "goal27_li": REV / "goal_27" / "corridor_future_emissions.csv",
    "goal27_summary": GO27S / "jia_li_pathway_comparison.csv",
}

FACTOR_SCENARIOS = {
    "A_energy": {0.9: "0.9×基准能耗", 1.0: "1.0×基准能耗", 1.1: "1.1×基准能耗"},
    "B_payload_loss_offset": {-1.0: "载荷损失−1 t", 0.0: "基准载荷损失", 1.0: "载荷损失+1 t"},
    "C_efficiency": {0.90: "充电效率0.90", 0.95: "充电效率0.95", 0.98: "充电效率0.98"},
    "D_grid_factor": {0.8: "省级因子×0.8", 1.0: "省级因子×1.0", 1.2: "省级因子×1.2"},
}
FACTOR_UNITS = {
    "A_energy": "multiplier",
    "B_payload_loss_offset": "t",
    "C_efficiency": "fraction",
    "D_grid_factor": "multiplier",
}
BASE_LEVEL = {"A_energy": 1.0, "B_payload_loss_offset": 0.0, "C_efficiency": 0.95, "D_grid_factor": 1.0}
HDDT_VKM = 1.018
Q_D = 30.0
LAMBDA_D = 0.88
LAMBDA_E = 0.88
BASE_ENERGY_KWH_PER_KM = 1.50
ENERGY_ADJUSTMENT_KWH_PER_KM_PER_T = 0.04
CAPACITY_KWH = 750.0
INITIAL_SOC = 1.0
TERMINAL_SOC = 0.2
TOL = 1e-10


def read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def find_col(df: pd.DataFrame, exact: str | None = None, contains: str | None = None) -> str:
    if exact is not None and exact in df.columns:
        return exact
    matches = [str(c) for c in df.columns if contains is not None and contains in str(c)]
    if len(matches) != 1:
        raise KeyError(f"Expected one column exact={exact!r} contains={contains!r}; found {matches}")
    return matches[0]


def route_id(value: object) -> str:
    import re
    match = re.match(r"\s*([gG]\d+)", str(value))
    if not match:
        raise ValueError(f"Unrecognized corridor identifier {value!r}")
    return match.group(1).upper()


def operation(value: object) -> str:
    raw = str(value)
    if "SOC" in raw or "基线" in raw:
        return "SOC-threshold baseline"
    if "OCP" in raw or "优化" in raw:
        return "OCP"
    raise ValueError(f"Unrecognized Goal 23 operation label {raw!r}")


def atomic_csv(df: pd.DataFrame, name: str) -> None:
    target = OUT / name
    temp = target.with_suffix(target.suffix + ".tmp")
    df.to_csv(temp, index=False, encoding="utf-8-sig", float_format="%.12g")
    os.replace(temp, target)


def atomic_json(obj: dict, name: str) -> None:
    target = OUT / name
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, target)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_inputs() -> tuple[dict[str, dict], dict[str, dict], dict[str, dict], dict]:
    vehicle = read_csv(FILES["vehicle"])
    tonne = read_csv(FILES["tonne"])
    province = read_csv(FILES["province"])
    initial = read_csv(FILES["initial"])

    # The published Scope B comparison is tied to the ICCT 2024 diesel reference.
    v_ref = find_col(vehicle, exact="柴油基准ID")
    t_ref = find_col(tonne, exact="柴油基准ID")
    vehicle = vehicle[vehicle[v_ref].eq("ICCT_2024_46_49t")].copy()
    tonne = tonne[tonne[t_ref].eq("ICCT_2024_46_49t")].copy()
    if len(vehicle) != 35 or len(tonne) != 35:
        raise ValueError(f"Expected 35 rows per latest Goal 23 table; got {len(vehicle)}, {len(tonne)}")

    route_col_v = find_col(vehicle, exact="走廊编号")
    route_col_t = find_col(tonne, exact="走廊编号")
    vehicle[route_col_v] = vehicle[route_col_v].map(route_id)
    tonne[route_col_t] = tonne[route_col_t].map(route_id)
    if vehicle[route_col_v].duplicated().any() or tonne[route_col_t].duplicated().any():
        raise ValueError("Goal 23 ICCT route keys are not unique")

    p_route = find_col(province, exact="走廊编号")
    p_op = find_col(province, exact="运行方案")
    p_prov = find_col(province, contains="充电省份")
    p_q = find_col(province, contains="电池侧途中充电量")
    p_ef = find_col(province, contains="官方2023因子或既有西藏代理")
    province[p_route] = province[p_route].map(route_id)
    province["_operation"] = province[p_op].map(operation)
    if province.duplicated([p_route, "_operation", p_prov]).any():
        raise ValueError("Goal 23 province allocation has duplicate route/operation/province keys")

    i_route = find_col(initial, exact="走廊编号")
    i_op = find_col(initial, exact="运行方案")
    i_origin = find_col(initial, exact="路线起点省份")
    i_origin_ef = find_col(initial, exact="起点因子_kgCO2_per_kWh")
    i_initial = find_col(initial, exact="初始电池电量_kWh")
    i_terminal = find_col(initial, exact="终端电池电量_kWh")
    i_eta = find_col(initial, exact="充电效率")
    initial[i_route] = initial[i_route].map(route_id)
    initial["_operation"] = initial[i_op].map(operation)
    if initial.duplicated([i_route, "_operation"]).any():
        raise ValueError("Goal 23 initial inventory keys are not unique")

    v_name = find_col(vehicle, exact="走廊名称")
    v_dist = find_col(vehicle, exact="距离_km")
    v_diesel = find_col(vehicle, exact="柴油HDDT车辆公里CO2_kg_per_km")
    v_base = find_col(vehicle, exact="SOC阈值HBET_scopeB_kgCO2_per_km")
    v_ocp = find_col(vehicle, exact="OCP_HBET_scopeB_kgCO2_per_km")
    t_loss = find_col(tonne, exact="载荷损失_t")
    t_base = find_col(tonne, exact="SOC阈值HBET_scopeB_tkm_kgCO2_per_tkm")
    t_ocp = find_col(tonne, exact="OCP_HBET_scopeB_tkm_kgCO2_per_tkm")
    t_diesel = find_col(tonne, exact="柴油ScopeA_B吨公里排放_kgCO2_per_tkm")
    t_qd = find_col(tonne, exact="Q_D条件性最大有效载荷_t")
    t_lambda = find_col(tonne, exact="lambda_D=lambda_E")

    vmap = {r[route_col_v]: {"name": str(r[v_name]), "distance": float(r[v_dist]),
                              "diesel_vkm": float(r[v_diesel]),
                              "saved_base_vkm": float(r[v_base]), "saved_ocp_vkm": float(r[v_ocp])}
            for _, r in vehicle.iterrows()}
    tmap = {r[route_col_t]: {"loss": float(r[t_loss]), "saved_base_tkm": float(r[t_base]),
                              "saved_ocp_tkm": float(r[t_ocp]), "diesel_tkm": float(r[t_diesel]),
                              "qd": float(r[t_qd]), "lambda": float(r[t_lambda])}
            for _, r in tonne.iterrows()}
    if set(vmap) != set(tmap) or len(vmap) != 35:
        raise ValueError("Goal 23 vehicle-km and tonne-km route IDs do not match exactly")

    initial_map: dict[str, dict] = {}
    for _, r in initial.iterrows():
        route, op = r[i_route], r["_operation"]
        initial_map.setdefault(route, {})[op] = {
            "origin": str(r[i_origin]), "origin_ef": float(r[i_origin_ef]),
            "initial": float(r[i_initial]), "terminal": float(r[i_terminal]), "eta": float(r[i_eta]),
        }
    provincial_map: dict[str, dict[str, list[dict]]] = {}
    for _, r in province.iterrows():
        route, op = r[p_route], r["_operation"]
        provincial_map.setdefault(route, {}).setdefault(op, []).append({
            "province": str(r[p_prov]), "battery_kwh": float(r[p_q]), "ef": float(r[p_ef]),
        })

    routes: dict[str, dict] = {}
    for route in sorted(vmap, key=lambda x: int(x[1:])):
        routes[route] = {**vmap[route], **tmap[route], "operations": {}}
        for op in ("SOC-threshold baseline", "OCP"):
            if op not in initial_map.get(route, {}) or op not in provincial_map.get(route, {}):
                raise ValueError(f"Missing Goal 23 route detail for {route}/{op}")
            net = initial_map[route][op]["initial"] - initial_map[route][op]["terminal"]
            routes[route]["operations"][op] = {
                **initial_map[route][op], "net_start": net,
                "province_charges": provincial_map[route][op],
            }

    source_cols = {
        "province_file_columns": list(read_csv(FILES["province"]).columns),
        "initial_file_columns": list(read_csv(FILES["initial"]).columns),
        "vkm_file_columns": list(vehicle.columns),
        "tkm_file_columns": list(tonne.columns),
    }
    return routes, vmap, tmap, {"columns": source_cols, "selected_columns": {
        "province_route": p_route, "province_operation": p_op, "province_name": p_prov,
        "battery_side_charge": p_q, "official_or_proxy_ef": p_ef,
    }}


def base_energy(loss: float) -> float:
    return BASE_ENERGY_KWH_PER_KM + (loss - 2.0) * ENERGY_ADJUSTMENT_KWH_PER_KM_PER_T


def status(value: float, benchmark: float) -> str:
    if value < benchmark - 1e-12:
        return "Below diesel"
    if math.isclose(value, benchmark, rel_tol=0.0, abs_tol=1e-12):
        return "Equal to diesel"
    return "Above diesel"


def compare_baseline(routes: dict[str, dict]) -> tuple[pd.DataFrame, dict]:
    rows = []
    base_v, base_t = [], []
    for rid, r in routes.items():
        energy = base_energy(r["loss"])
        for op, d in r["operations"].items():
            q = sum(x["battery_kwh"] for x in d["province_charges"])
            expected_q = r["distance"] * energy - d["net_start"]
            residual = d["initial"] + q - d["terminal"] - r["distance"] * energy
            eta = d["eta"]
            scope_a = sum(x["battery_kwh"] / eta * x["ef"] for x in d["province_charges"])
            start_grid_kwh = d["net_start"] / eta
            start_emission = start_grid_kwh * d["origin_ef"]
            scope_b_trip = scope_a + start_emission
            vkm = scope_b_trip / r["distance"]
            cargo_d = Q_D * LAMBDA_D
            cargo_e = (Q_D - r["loss"]) * LAMBDA_E
            tkm = vkm / cargo_e
            saved_v = r["saved_base_vkm"] if op == "SOC-threshold baseline" else r["saved_ocp_vkm"]
            saved_t = r["saved_base_tkm"] if op == "SOC-threshold baseline" else r["saved_ocp_tkm"]
            rows.append({
                "走廊编号": rid, "走廊名称": r["name"], "运行方案": op,
                "距离_km": r["distance"], "载荷损失_t": r["loss"],
                "分档行驶能耗_kWh_per_km": energy,
                "柴油参考车辆公里排放_kgCO2_per_km": r["diesel_vkm"],
                "柴油参考吨公里排放_kgCO2_per_tkm": r["diesel_tkm"],
                "电池侧途中充电量_kWh": q, "能量平衡所需充电量_kWh": expected_q,
                "电量平衡残差_kWh": residual,
                "起点省份": d["origin"], "初始电池电量_kWh": d["initial"],
                "终端电池电量_kWh": d["terminal"], "初始净消耗_kWh": d["net_start"],
                "充电效率": eta, "起点排放因子_kgCO2_per_kWh": d["origin_ef"],
                "途中ScopeA排放_kgCO2": scope_a, "起点库存ScopeB排放_kgCO2": start_emission,
                "ScopeB单程排放_kgCO2": scope_b_trip,
                "ScopeB车辆公里排放_kgCO2_per_km": vkm,
                "Goal23保存车辆公里排放_kgCO2_per_km": saved_v,
                "车辆公里复现误差_kgCO2_per_km": vkm - saved_v,
                "柴油实际货重_t": cargo_d, "电动实际货重_t": cargo_e,
                "ScopeB吨公里排放_kgCO2_per_tkm": tkm,
                "Goal23保存吨公里排放_kgCO2_per_tkm": saved_t,
                "吨公里复现误差_kgCO2_per_tkm": tkm - saved_t,
                "起点电量来源说明": "按Goal23 Scope B将初始减终端净库存按起点省份因子归属；不是实测出发前充电。",
            })
            (base_v if op == "SOC-threshold baseline" else base_t).append(vkm if op == "SOC-threshold baseline" else tkm)
    result = pd.DataFrame(rows).sort_values(["走廊编号", "运行方案"])
    max_energy = float(result["电量平衡残差_kWh"].abs().max())
    max_v = float(result["车辆公里复现误差_kgCO2_per_km"].abs().max())
    max_t = float(result["吨公里复现误差_kgCO2_per_tkm"].abs().max())
    means = {}
    for op in ("SOC-threshold baseline", "OCP"):
        sub = result[result["运行方案"].eq(op)]
        means[op] = {
            "mean_vkm_kg_per_km": float(sub["ScopeB车辆公里排放_kgCO2_per_km"].mean()),
            "mean_tkm_kg_per_tkm": float(sub["ScopeB吨公里排放_kgCO2_per_tkm"].mean()),
            "vkm_below_count": int((sub["ScopeB车辆公里排放_kgCO2_per_km"] < HDDT_VKM).sum()),
            "tkm_below_count": int((sub["ScopeB吨公里排放_kgCO2_per_tkm"] < (HDDT_VKM / (Q_D * LAMBDA_D))).sum()),
        }
    checks = {
        "route_count": int(result["走廊编号"].nunique()), "rows": int(len(result)),
        "max_energy_balance_abs_kWh": max_energy,
        "max_vkm_reproduction_abs_error": max_v,
        "max_tkm_reproduction_abs_error": max_t,
        "means": means,
        "baseline_pass": max_energy < 1e-4 and max_v < 1e-8 and max_t < 1e-10,
    }
    if not checks["baseline_pass"]:
        raise ValueError(f"Goal 23 Scope B baseline does not reproduce: {checks}")
    return result, checks


def evaluate_sensitivities(routes: dict[str, dict], baseline: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    detail_rows: list[dict] = []
    progress = {"stage": "sensitivity_postprocessing", "status": "running", "families_completed": [],
                "last_checkpoint_local": datetime.now().astimezone().isoformat()}
    atomic_json(progress, "goal_29_progress.json")

    expected_checks = []
    for factor, level_map in FACTOR_SCENARIOS.items():
        for level, label in level_map.items():
            for rid, r in routes.items():
                base_e = base_energy(r["loss"])
                energy_mult = float(level) if factor == "A_energy" else 1.0
                energy = base_e * energy_mult
                scenario_loss = r["loss"] + (float(level) if factor == "B_payload_loss_offset" else 0.0)
                if scenario_loss <= 0 or Q_D <= scenario_loss:
                    raise ValueError(f"Invalid payload scenario for {rid}: {scenario_loss}")
                for op, d in r["operations"].items():
                    base_q = sum(x["battery_kwh"] for x in d["province_charges"])
                    if base_q <= 0:
                        raise ValueError(f"Non-positive saved provincial charge for {rid}/{op}")
                    q_expected = r["distance"] * energy - d["net_start"]
                    if q_expected <= 0:
                        raise ValueError(f"Energy sensitivity implies non-positive total charging for {rid}/{op}: {q_expected}")
                    q_factor = q_expected / base_q if factor == "A_energy" else 1.0
                    eta = float(level) if factor == "C_efficiency" else d["eta"]
                    ef_mult = float(level) if factor == "D_grid_factor" else 1.0
                    q_scenario = base_q * q_factor
                    charge_scope_a = sum(x["battery_kwh"] * q_factor / eta * x["ef"] * ef_mult
                                         for x in d["province_charges"])
                    initial_net = d["initial"] - d["terminal"]
                    initial_grid = initial_net / eta
                    initial_scope_b = initial_grid * d["origin_ef"] * ef_mult
                    scope_b_trip = charge_scope_a + initial_scope_b
                    vkm = scope_b_trip / r["distance"]
                    freight_d = Q_D * LAMBDA_D
                    freight_e = (Q_D - scenario_loss) * LAMBDA_E
                    tkm = vkm / freight_e
                    diesel_tkm = r["diesel_vkm"] / freight_d
                    balance = d["initial"] + q_scenario - d["terminal"] - r["distance"] * energy
                    if abs(balance) > 1e-5:
                        raise ValueError(f"Energy balance failed at {factor}/{level}/{rid}/{op}: {balance}")
                    if factor != "A_energy" and abs(q_scenario - base_q) > 1e-8:
                        raise ValueError(f"Non-energy scenario changed battery-side charging {factor}/{level}/{rid}")
                    if factor == "B_payload_loss_offset" and abs(vkm - (r["saved_base_vkm"] if op == "SOC-threshold baseline" else r["saved_ocp_vkm"])) > 1e-8:
                        raise ValueError(f"Payload-only scenario changed vehicle-km emission for {rid}/{op}")
                    if factor == "D_grid_factor":
                        ref_v = next(x["ScopeB车辆公里排放_kgCO2_per_km"] for _, x in baseline[
                            (baseline["走廊编号"].eq(rid)) & baseline["运行方案"].eq(op)].iterrows())
                        if abs(vkm - ref_v * ef_mult) > 1e-9:
                            raise ValueError(f"Grid factor scaling is not linear for {rid}/{op}/{level}")
                    expected_checks.append(abs(balance))
                    reduction_vkm = (1.0 - vkm / r["diesel_vkm"]) * 100.0
                    reduction_tkm = (1.0 - tkm / diesel_tkm) * 100.0
                    detail_rows.append({
                        "参数族": factor, "情景值": float(level), "情景单位": FACTOR_UNITS[factor],
                        "情景标签": label, "运行方案": op, "走廊编号": rid, "走廊名称": r["name"],
                        "距离_km": r["distance"], "基准载荷损失_t": r["loss"],
                        "情景载荷损失_t": scenario_loss, "柴油实际货重_t": freight_d,
                        "电动实际货重_t": freight_e, "基准能耗_kWh_per_km": base_e,
                        "情景能耗_kWh_per_km": energy, "情景总牵引能耗_kWh": r["distance"] * energy,
                        "基准电池侧途中充电量_kWh": base_q, "情景电池侧途中充电量_kWh": q_scenario,
                        "网侧途中购电量_kWh": q_scenario / eta,
                        "初始净消耗电池侧_kWh": initial_net, "起点初始净消耗网侧等效_kWh": initial_grid,
                        "充电效率": eta, "省级排放因子乘数": ef_mult,
                        "ScopeA途中购电排放_kgCO2": charge_scope_a,
                        "ScopeB初始净库存排放_kgCO2": initial_scope_b,
                        "ScopeB单程排放_kgCO2": scope_b_trip,
                        "ScopeB车辆公里排放_kgCO2_per_km": vkm,
                        "ScopeB吨公里排放_kgCO2_per_tkm": tkm,
                        "ScopeB吨公里排放_gCO2_per_tkm": tkm * 1000.0,
                        "柴油车辆公里基准_kgCO2_per_km": r["diesel_vkm"],
                        "柴油吨公里基准_kgCO2_per_tkm": diesel_tkm,
                        "车辆公里减排率_pct": reduction_vkm, "吨公里减排率_pct": reduction_tkm,
                        "车辆公里严格低于柴油": vkm < r["diesel_vkm"],
                        "吨公里严格低于柴油": tkm < diesel_tkm,
                        "车辆公里等于柴油_1e-12": math.isclose(vkm, r["diesel_vkm"], rel_tol=0.0, abs_tol=1e-12),
                        "吨公里等于柴油_1e-12": math.isclose(tkm, diesel_tkm, rel_tol=0.0, abs_tol=1e-12),
                        "车辆公里状态": status(vkm, r["diesel_vkm"]), "吨公里状态": status(tkm, diesel_tkm),
                        "电量平衡残差_kWh": balance,
                        "沿途排放方法": "固定原方案省级充电分配比例，仅按参数重标度电池侧途中总电量；不重优化或验证时空可行性。" if factor == "A_energy" else "沿用Goal23原方案省级电池侧充电量；仅重算当前敏感参数。",
                    })
        # Durable family-level checkpoints permit resumption without recomputing prior families.
        family_done = pd.DataFrame(detail_rows)
        atomic_csv(family_done, "sensitivity_corridor_results_checkpoint.csv")
        progress["families_completed"].append(factor)
        progress["last_checkpoint_local"] = datetime.now().astimezone().isoformat()
        atomic_json(progress, "goal_29_progress.json")

    detail = pd.DataFrame(detail_rows).sort_values(["参数族", "情景值", "运行方案", "走廊编号"])
    if len(detail) != 4 * 3 * 2 * 35:
        raise ValueError(f"Expected 840 corridor-scenario rows, got {len(detail)}")

    baseline_lookup = baseline.set_index(["走廊编号", "运行方案"])
    summary_rows = []
    transitions = []
    baseline_levels = BASE_LEVEL
    for factor, levels in FACTOR_SCENARIOS.items():
        for level in levels:
            for op in ("SOC-threshold baseline", "OCP"):
                sub = detail[detail["参数族"].eq(factor) & detail["情景值"].eq(float(level)) & detail["运行方案"].eq(op)].copy()
                sub = sub.sort_values("走廊编号")
                base_sub = detail[detail["参数族"].eq(factor) & detail["情景值"].eq(float(baseline_levels[factor])) & detail["运行方案"].eq(op)].set_index("走廊编号")
                base_v = base_sub["ScopeB车辆公里排放_kgCO2_per_km"]
                base_t = base_sub["ScopeB吨公里排放_kgCO2_per_tkm"]
                curr = sub.set_index("走廊编号")
                diesel_v = curr["柴油车辆公里基准_kgCO2_per_km"]
                diesel_t = curr["柴油吨公里基准_kgCO2_per_tkm"]
                mean_v = float(curr["ScopeB车辆公里排放_kgCO2_per_km"].mean())
                mean_t = float(curr["ScopeB吨公里排放_kgCO2_per_tkm"].mean())
                base_mean_v = float(base_v.mean())
                base_mean_t = float(base_t.mean())
                v_route_pct = (curr["ScopeB车辆公里排放_kgCO2_per_km"] / base_v - 1.0) * 100.0
                t_route_pct = (curr["ScopeB吨公里排放_kgCO2_per_tkm"] / base_t - 1.0) * 100.0
                vkm_below = curr["ScopeB车辆公里排放_kgCO2_per_km"] < diesel_v
                tkm_below = curr["ScopeB吨公里排放_kgCO2_per_tkm"] < diesel_t
                ref = detail[(detail["参数族"].eq(factor)) & detail["情景值"].eq(float(level)) & detail["运行方案"].eq("SOC-threshold baseline")].set_index("走廊编号")
                op_pair = detail[(detail["参数族"].eq(factor)) & detail["情景值"].eq(float(level)) & detail["运行方案"].eq("OCP")].set_index("走廊编号")
                pair_v = float(op_pair["ScopeB车辆公里排放_kgCO2_per_km"].mean() - ref["ScopeB车辆公里排放_kgCO2_per_km"].mean())
                pair_t = float(op_pair["ScopeB吨公里排放_kgCO2_per_tkm"].mean() - ref["ScopeB吨公里排放_kgCO2_per_tkm"].mean())
                summary_rows.append({
                    "参数族": factor, "情景值": float(level), "情景单位": FACTOR_UNITS[factor],
                    "情景标签": FACTOR_SCENARIOS[factor][level], "运行方案": op, "走廊数": int(len(sub)),
                    "平均车辆公里排放_kgCO2_per_km": mean_v,
                    "平均吨公里排放_kgCO2_per_tkm": mean_t,
                    "平均吨公里排放_gCO2_per_tkm": mean_t * 1000.0,
                    "柴油平均车辆公里基准_kgCO2_per_km": float(diesel_v.mean()),
                    "柴油平均吨公里基准_kgCO2_per_tkm": float(diesel_t.mean()),
                    "平均车辆公里减排率_均值比_pct": (1.0 - mean_v / float(diesel_v.mean())) * 100.0,
                    "逐走廊车辆公里减排率算术平均_pct": float(curr["车辆公里减排率_pct"].mean()),
                    "平均吨公里减排率_均值比_pct": (1.0 - mean_t / float(diesel_t.mean())) * 100.0,
                    "逐走廊吨公里减排率算术平均_pct": float(curr["吨公里减排率_pct"].mean()),
                    "车辆公里低于柴油走廊数": int(vkm_below.sum()),
                    "吨公里低于柴油走廊数": int(tkm_below.sum()),
                    "车辆公里等于柴油走廊数": int(curr["车辆公里等于柴油_1e-12"].sum()),
                    "吨公里等于柴油走廊数": int(curr["吨公里等于柴油_1e-12"].sum()),
                    "车辆公里低于柴油走廊名单": ", ".join(curr.index[vkm_below].tolist()),
                    "吨公里低于柴油走廊名单": ", ".join(curr.index[tkm_below].tolist()),
                    "平均车辆公里排放相对本参数基准变化_pct": (mean_v / base_mean_v - 1.0) * 100.0,
                    "逐走廊车辆公里相对变化率算术平均_pct": float(v_route_pct.mean()),
                    "平均吨公里排放相对本参数基准变化_pct": (mean_t / base_mean_t - 1.0) * 100.0,
                    "逐走廊吨公里相对变化率算术平均_pct": float(t_route_pct.mean()),
                    "OCP减SOC基线平均车辆公里差_kgCO2_per_km": pair_v,
                    "OCP减SOC基线平均吨公里差_gCO2_per_tkm": pair_t * 1000.0,
                    "OCP相对SOC基线平均车辆公里差_pct": pair_v / float(ref["ScopeB车辆公里排放_kgCO2_per_km"].mean()) * 100.0,
                    "OCP相对SOC基线平均吨公里差_pct": pair_t / float(ref["ScopeB吨公里排放_kgCO2_per_tkm"].mean()) * 100.0,
                    "能耗筛查可行性说明": "Scope B排放后处理；车辆SOC/站点时序可行性未通过重新优化验证。",
                })

                for unit, col, bench_col in [
                    ("vehicle-km", "ScopeB车辆公里排放_kgCO2_per_km", "柴油车辆公里基准_kgCO2_per_km"),
                    ("tonne-km", "ScopeB吨公里排放_kgCO2_per_tkm", "柴油吨公里基准_kgCO2_per_tkm"),
                ]:
                    for rid, row in curr.iterrows():
                        current_status = status(float(row[col]), float(row[bench_col]))
                        base_row = base_sub.loc[rid]
                        prior_status = status(float(base_row[col]), float(base_row[bench_col]))
                        if current_status != prior_status:
                            transitions.append({
                                "比较类型": "同一运行方案：敏感性相对本参数基准",
                                "参数族": factor, "情景值": float(level), "情景单位": FACTOR_UNITS[factor],
                                "情景标签": FACTOR_SCENARIOS[factor][level],
                                "运行方案": op, "功能单位": unit, "走廊编号": rid,
                                "基准排放强度": float(base_row[col]), "情景排放强度": float(row[col]),
                                "柴油基准": float(row[bench_col]), "基准状态": prior_status, "情景状态": current_status,
                                "竞争力变化": "获得低于柴油优势" if current_status == "Below diesel" else "失去低于柴油优势" if prior_status == "Below diesel" else "穿越平价状态",
                            })
                # Record OCP-versus-rule-baseline classification differences under each condition.
                if op == "SOC-threshold baseline" and (float(level) != float(BASE_LEVEL[factor]) or factor == "A_energy"):
                    ocp_scenario = detail[(detail["参数族"].eq(factor)) & detail["情景值"].eq(float(level)) & detail["运行方案"].eq("OCP")].set_index("走廊编号")
                    for unit, col, bench_col in [
                        ("vehicle-km", "ScopeB车辆公里排放_kgCO2_per_km", "柴油车辆公里基准_kgCO2_per_km"),
                        ("tonne-km", "ScopeB吨公里排放_kgCO2_per_tkm", "柴油吨公里基准_kgCO2_per_tkm"),
                    ]:
                        for rid, row in curr.iterrows():
                            ocp_status = status(float(ocp_scenario.loc[rid, col]), float(ocp_scenario.loc[rid, bench_col]))
                            base_status = status(float(row[col]), float(row[bench_col]))
                            if ocp_status != base_status:
                                transitions.append({
                                    "比较类型": ("基准参数下OCP相对SOC阈值基线" if level == float(BASE_LEVEL[factor])
                                                else "同一情景下OCP相对SOC阈值基线"),
                                    "参数族": factor, "情景值": float(level), "情景单位": FACTOR_UNITS[factor],
                                    "情景标签": FACTOR_SCENARIOS[factor][level],
                                    "运行方案": "OCP vs SOC-threshold baseline", "功能单位": unit, "走廊编号": rid,
                                    "基准排放强度": float(row[col]), "情景排放强度": float(ocp_scenario.loc[rid, col]),
                                    "柴油基准": float(row[bench_col]), "基准状态": base_status, "情景状态": ocp_status,
                                    "竞争力变化": "OCP获得低于柴油优势" if ocp_status == "Below diesel" else "OCP失去低于柴油优势" if base_status == "Below diesel" else "OCP改变平价状态",
                                })

    summary = pd.DataFrame(summary_rows).sort_values(["参数族", "情景值", "运行方案"])
    transition_df = pd.DataFrame(transitions, columns=[
        "比较类型", "参数族", "情景值", "情景单位", "情景标签", "运行方案", "功能单位", "走廊编号",
        "基准排放强度", "情景排放强度", "柴油基准", "基准状态", "情景状态", "竞争力变化",
    ])
    checks = {
        "rows": int(len(detail)), "scenario_keys": int(detail[["参数族", "情景值", "运行方案", "走廊编号"]].drop_duplicates().shape[0]),
        "parameter_families": list(FACTOR_SCENARIOS), "scenarios_per_parameter": 3,
        "max_abs_energy_balance_residual_kWh": float(max(expected_checks)),
        "all_rows_finite": bool(np.isfinite(detail.select_dtypes(include=[np.number]).to_numpy()).all()),
        "all_ev_freight_masses_positive": bool((detail["电动实际货重_t"] > 0).all()),
        "all_rows_strict_below_defined_from_unrounded_values": True,
        "baseline_operation_differences": {},
    }
    for factor, levels in FACTOR_SCENARIOS.items():
        for op in ("SOC-threshold baseline", "OCP"):
            vsets = []
            tsets = []
            for level in levels:
                sub = detail[detail["参数族"].eq(factor) & detail["情景值"].eq(float(level)) & detail["运行方案"].eq(op)]
                vsets.append(int(sub["车辆公里严格低于柴油"].sum()))
                tsets.append(int(sub["吨公里严格低于柴油"].sum()))
            checks["baseline_operation_differences"][f"{factor}|{op}"] = {"vehicle_km_counts": vsets, "tonne_km_counts": tsets}
    progress.update({"status": "complete", "families_completed": list(FACTOR_SCENARIOS),
                     "completed_local": datetime.now().astimezone().isoformat()})
    atomic_json(progress, "goal_29_progress.json")
    return detail, summary, transition_df, checks


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    inputs = read_inputs()
    routes, _, _, source_meta = inputs
    baseline, baseline_checks = compare_baseline(routes)
    atomic_csv(baseline, "baseline_verification.csv")

    detail, summary, transitions, sens_checks = evaluate_sensitivities(routes, baseline)
    atomic_csv(detail, "sensitivity_corridor_results.csv")
    atomic_csv(summary, "sensitivity_summary.csv")
    atomic_csv(transitions, "competitiveness_transitions.csv")

    # Validate requested base summaries and scope-specific reference values.
    expected = {
        "SOC-threshold baseline": {"vkm": 0.868473, "tkm_g": 38.055, "vkm_count": 30, "tkm_count": 17},
        "OCP": {"vkm": 0.885108, "tkm_g": 38.774, "vkm_count": 30, "tkm_count": 16},
    }
    for op, exp in expected.items():
        got = baseline_checks["means"][op]
        if abs(got["mean_vkm_kg_per_km"] - exp["vkm"]) > 1e-5 or abs(got["mean_tkm_kg_per_tkm"] * 1000 - exp["tkm_g"]) > 0.01:
            raise ValueError(f"Goal 23 base means do not match cross-check values for {op}: {got}")
        if got["vkm_below_count"] != exp["vkm_count"] or got["tkm_below_count"] != exp["tkm_count"]:
            raise ValueError(f"Goal 23 base counts do not match cross-check values for {op}: {got}")


if __name__ == "__main__":
    main()
