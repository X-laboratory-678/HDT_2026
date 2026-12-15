from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import os
import glob
import json
import pandas as pd
import numpy as np
import time
import math
from pyomo.environ import (
    ConcreteModel, RangeSet, Var, NonNegativeReals, Binary, NonNegativeIntegers,
    Objective, Constraint, SolverFactory, value, minimize, TerminationCondition
)

# ==========================================
# 1. 全局配置 (已确认为最终版)
# ==========================================
WIRELESS_PARAMS = {
    "P_max_kW": 200.0,
    "eta": 0.85,  # 无线效率
    "coverage": 1.0,  # 覆盖率 (0~1)
    "toll_per_km": 2.5,  # [关键] 基建过路费 (元/km)
    "premium": 0.2,  # [关键] 运维溢价 (元/kWh)
    "battery_cap": 250.0,  # 小电池
    "loss_tons": 0.5  # 低货损
}

GRACE_PCT_LIST = [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50]

# ==========================================
# 2. 辅助函数
# ==========================================
SEG_INFO = [(0, 0, 0.0, 7.0), (1, 0, 23.0, 24.0), (2, 1, 7.0, 10.0),
            (3, 1, 15.0, 17.0), (4, 1, 21.0, 23.0), (5, 2, 10.0, 15.0), (6, 2, 17.0, 21.0)]
SEG_IDS = [s[0] for s in SEG_INFO]
SEG_BAND = {s[0]: s[1] for s in SEG_INFO}
SEG_LOW = {s[0]: s[2] for s in SEG_INFO}
SEG_UP = {s[0]: s[3] for s in SEG_INFO}


def assign_pfv_band(hour):
    h = int(hour)
    return 0 if h in [0, 1, 2, 3, 4, 5, 6, 23] else (1 if h in [7, 8, 9, 15, 16, 21, 22] else 2)


def calculate_diesel_time(route_df, truck_v_kmh, max_drive_h=4.0, rest_h=0.5):
    km = route_df["km_marker"].values
    total_dist = km[-1] - km[0]
    drive_time = total_dist / truck_v_kmh
    num_rests = int((drive_time - 1e-6) / max_drive_h)
    return drive_time + num_rests * rest_h, total_dist


# ==========================================
# 3. 核心优化函数
# ==========================================
def optimize_route_toll_mode(route_file, prices_df, truck_params, mode='station', deadline_hours=None,
                             solver_options=None):
    try:
        route_df = pd.read_csv(route_file).sort_values("km_marker").reset_index(drop=True)
    except:
        return None

    N = len(route_df)
    prov = {i: str(route_df.loc[i, "province"]) for i in range(N)}
    km = {i: float(route_df.loc[i, "km_marker"]) for i in range(N)}
    dist = {i: (km[i + 1] - km[i]) if i < N - 1 else 0.0 for i in range(N)}
    total_dist = sum(dist.values())
    v_kmh = float(truck_params["v_kmh"])

    # 参数分支
    if mode == 'wireless':
        Cap = WIRELESS_PARAMS["battery_cap"]
        loss_tons = WIRELESS_PARAMS["loss_tons"]
        eta_w = WIRELESS_PARAMS["eta"]
        P_w = WIRELESS_PARAMS["P_max_kW"]
        cov = WIRELESS_PARAMS["coverage"]
        toll_price = WIRELESS_PARAMS["toll_per_km"]
        premium = WIRELESS_PARAMS["premium"]
        e_km_final = float(truck_params["e_per_km_kWh"])
        charge_time_coeff = 0.0

        # 兼容站充
        station_Pmax = float(truck_params["P_max_kW"])
        station_eta = float(truck_params["eta_ch"])
        station_charge_time_coeff = 1.0 / (station_eta * station_Pmax)
    else:  # Station
        Cap = float(truck_params["Cap_kWh"])
        e_km_base = float(truck_params["e_per_km_kWh"])
        if total_dist < 1000:
            loss_tons, e_km_final = 2.0, e_km_base
        elif total_dist < 2000:
            loss_tons, e_km_final = 3.5, e_km_base + 1.5 * 0.04
        else:
            loss_tons, e_km_final = 5.0, e_km_base + 3.0 * 0.04

        station_eta = float(truck_params["eta_ch"])
        station_Pmax = float(truck_params["P_max_kW"])
        station_charge_time_coeff = 1.0 / (station_eta * station_Pmax)
        charge_time_coeff = station_charge_time_coeff
        # 归零
        eta_w, P_w, cov, toll_price, premium = 0, 0, 0, 0, 0

    SOC0, SOCm = float(truck_params["SOC0"]), float(truck_params["SOCmin"])
    depart, rest_min, max_drive = float(truck_params.get("depart_hour0", 6)), float(
        truck_params.get("rest_min_hours", 0.5)), float(truck_params.get("max_drive_hours", 4))

    grid_cost_base = float(truck_params.get("grid_cost_per_kWh", 0.0))
    batt_cost = float(truck_params.get("batt_cost_per_km", 0.0))
    if mode == 'wireless': batt_cost *= 0.5
    cargo_cost_total = loss_tons * 0.3 * total_dist
    drive_time = {i: dist[i] / v_kmh for i in range(N)}

    # 电价Map
    price_cols = [c for c in prices_df.columns if "price" in c.lower()]
    tmp = prices_df.copy()
    tmp["band"] = tmp["hour"].astype(int).apply(assign_pfv_band)
    grp = tmp.groupby(["province", "band"], as_index=False)[price_cols[0]].mean()
    p_map = {(str(r["province"]), int(r["band"])): float(r[price_cols[0]]) for _, r in grp.iterrows()}

    def get_price(p, b):
        return p_map.get((p, int(b)), 0.0)

    # Pyomo 建模
    m = ConcreteModel()
    m.I, m.B, m.SEG = RangeSet(0, N - 1), RangeSet(0, 2), RangeSet(0, len(SEG_INFO) - 1)

    m.y, m.r, m.z, m.s = Var(m.I, within=Binary), Var(m.I, within=Binary), Var(m.I, m.B, within=Binary), Var(m.I, m.SEG,
                                                                                                             within=Binary)
    m.q, m.qb = Var(m.I, within=NonNegativeReals), Var(m.I, m.B, within=NonNegativeReals)
    m.w = Var(m.I, within=NonNegativeReals)
    m.SOC, m.t = Var(m.I, within=NonNegativeReals), Var(m.I, within=NonNegativeReals)
    m.kday, m.t_day = Var(m.I, within=NonNegativeIntegers), Var(m.I, within=NonNegativeReals, bounds=(0, 24))
    m.drive, m.rest = Var(m.I, within=NonNegativeReals), Var(m.I, within=NonNegativeReals)
    m.cost_s_ene = Var(m.I, within=NonNegativeReals)
    m.cost_w_var = Var(m.I, within=NonNegativeReals)

    m.t[0].fix(depart);
    m.SOC[0].fix(SOC0 * Cap);
    m.drive[0].fix(0);
    m.rest[0].fix(0);
    m.r[0].fix(0);
    m.kday[0].fix(0);
    m.t_day[0].fix(depart % 24)

    # 约束
    if mode == 'wireless':
        def w_rule(m, i):
            if i == N - 1: return m.w[i] == 0
            limit = P_w * (dist[i] / v_kmh) * eta_w * cov
            return m.w[i] <= limit

        m.c_w_lim = Constraint(m.I, rule=w_rule)

        def w_cost_rule(m, i):
            p_base = get_price(prov[i], 1)
            return m.cost_w_var[i] == (m.w[i] / eta_w) * (p_base + premium)

        m.c_w_cost = Constraint(m.I, rule=w_cost_rule)
    else:
        m.c_w_lim = Constraint(m.I, rule=lambda m, i: m.w[i] == 0)
        m.c_w_cost = Constraint(m.I, rule=lambda m, i: m.cost_w_var[i] == 0)

    m.c_soc = Constraint(m.I,
                         rule=lambda m, i: Constraint.Skip if i == 0 else m.SOC[i] == m.SOC[i - 1] - e_km_final * dist[
                             i - 1] + m.q[i - 1] + m.w[i - 1])
    m.c_soc_rng = Constraint(m.I, rule=lambda m, i: (SOCm * Cap, m.SOC[i], Cap))
    # Goal 21 physical correction: q[i] is a stationary charge at node i.
    # Bound the battery immediately after that lumped charge; the original
    # source only bounded arrival-node SOC and could allow transient overfill.
    m.c_post_charge_cap = Constraint(m.I, rule=lambda m, i: m.SOC[i] + m.q[i] <= Cap)

    if mode == 'wireless':
        coeff_q = station_charge_time_coeff
    else:
        coeff_q = station_charge_time_coeff
    m.c_time = Constraint(m.I,
                          rule=lambda m, i: Constraint.Skip if i == 0 else m.t[i] == m.t[i - 1] + drive_time[i - 1] +
                                                                           m.rest[i - 1])
    m.c_rt = Constraint(m.I,
                        rule=lambda m, i: Constraint.Skip if i == 0 else m.rest[i] == coeff_q * m.q[i] + rest_min * m.r[
                            i])
    if deadline_hours: m.c_dline = Constraint(expr=m.t[N - 1] <= depart + deadline_hours)

    m.c_td = Constraint(m.I, rule=lambda m, i: m.t[i] == 24 * m.kday[i] + m.t_day[i])
    m.c_z = Constraint(m.I, rule=lambda m, i: sum(m.z[i, b] for b in m.B) == m.y[i])
    m.c_s = Constraint(m.I, m.B, rule=lambda m, i, b: sum(m.s[i, s] for s in SEG_IDS if SEG_BAND[s] == b) == m.z[i, b])
    # Exact deactivation bound: t_day is constrained to [0, 24], so M=24
    # is sufficient to relax every inactive time-of-day segment constraint.
    M = 24.0
    m.c_slo = Constraint(m.I, m.SEG, rule=lambda m, i, s: m.t_day[i] >= SEG_LOW[s] - M * (1 - m.s[i, s]))
    m.c_sup = Constraint(m.I, m.SEG, rule=lambda m, i, s: m.t_day[i] <= SEG_UP[s] + M * (1 - m.s[i, s]))
    m.c_q = Constraint(m.I, rule=lambda m, i: m.q[i] == sum(m.qb[i, b] for b in m.B))
    m.c_qlim = Constraint(m.I, m.B, rule=lambda m, i, b: m.qb[i, b] <= Cap * m.z[i, b])
    m.c_r = Constraint(m.I, rule=lambda m, i: m.r[i] <= m.y[i])
    m.c_drv = Constraint(m.I,
                         rule=lambda m, i: Constraint.Skip if i == 0 else m.drive[i] >= m.drive[i - 1] + drive_time[
                             i - 1] - max_drive * m.r[i])
    m.c_dlim = Constraint(m.I, rule=lambda m, i: m.drive[i] <= max_drive)

    # 修正后的 cost_s_ene
    m.c_cs = Constraint(m.I, rule=lambda m, i: m.cost_s_ene[i] == sum(m.qb[i, b] * get_price(prov[i], b) for b in m.B))

    # 目标函数
    def obj_rule(m):
        c_station = sum(m.cost_s_ene[i] for i in m.I) + grid_cost_base * sum(m.q[i] for i in m.I)
        c_wireless_var = sum(m.cost_w_var[i] for i in m.I)
        c_toll = toll_price * (total_dist * cov) if mode == 'wireless' else 0.0
        c_others = batt_cost * total_dist + cargo_cost_total
        return (c_station + c_wireless_var + c_toll + c_others) / (total_dist + 1e-6)

    m.OBJ = Objective(rule=obj_rule, sense=minimize)

    # Solve with the Goal 3 strict tolerances unless an explicit option map is passed.
    solver = SolverFactory("highs")
    effective_options = solver_options or {"mip_rel_gap": 1e-9, "mip_abs_gap": 1e-9,
                                           "time_limit": 900.0, "threads": 2}
    for option, option_value in effective_options.items():
        solver.options[option] = option_value
    try:
        res = solver.solve(m, tee=False)
    except Exception as exc:
        if "NoFeasibleSolutionError" in f"{type(exc).__name__}: {exc}":
            try:
                res = solver.solve(m, tee=False, load_solutions=False)
            except Exception as diagnostic_exc:
                return {"ok": False, "termination_condition": "solver_error_no_solution_diagnostic",
                        "solver_error": repr(exc), "diagnostic_error": repr(diagnostic_exc),
                        "effective_solver_options": effective_options}
        else:
            return {"ok": False, "termination_condition": "solver_error", "solver_error": repr(exc),
                    "effective_solver_options": effective_options}

    status = str(res.solver.status)
    termination = str(res.solver.termination_condition)
    objective_value = value(m.OBJ, exception=False)
    if objective_value is None:
        return {"ok": False, "solver_status": status, "termination_condition": termination,
                "solver_message": str(getattr(res.solver, "message", "")),
                "objective_UEC": None, "effective_solver_options": effective_options}

    def safe_value(component, idx):
        val = value(component[idx], exception=False)
        return None if val is None else float(val)

    uec = float(objective_value)
    q_values = [float(value(m.q[i])) for i in m.I]
    w_values = [float(value(m.w[i])) for i in m.I]
    soc_values = [float(value(m.SOC[i])) for i in m.I]
    rest_values = [float(value(m.rest[i])) for i in m.I]
    time_values = [float(value(m.t[i])) for i in m.I]
    drive_values = [float(value(m.drive[i])) for i in m.I]
    charge_duration = [q_values[i] / (station_eta * station_Pmax) for i in range(N)]
    q_total, w_total = sum(q_values), sum(w_values)
    travel_time_h = time_values[-1] - depart
    station_energy_cost = float(value(sum(m.cost_s_ene[i] for i in m.I)))
    grid_variable_cost = grid_cost_base * q_total
    wireless_variable_cost = float(value(sum(m.cost_w_var[i] for i in m.I)))
    wireless_toll_cost = toll_price * total_dist * cov if mode == "wireless" else 0.0
    battery_cost_total = batt_cost * total_dist
    cargo_cost_total = loss_tons * 0.3 * total_dist
    cost_components = {
        "station_energy_cost_yuan": station_energy_cost,
        "grid_variable_cost_yuan": grid_variable_cost,
        "wireless_variable_cost_yuan": wireless_variable_cost,
        "wireless_toll_cost_yuan": wireless_toll_cost,
        "battery_cost_yuan": battery_cost_total,
        "cargo_loss_cost_yuan": cargo_cost_total,
    }
    lower = getattr(res.problem, "lower_bound", None)
    upper = getattr(res.problem, "upper_bound", None)
    try:
        lower = float(lower) if lower is not None and math.isfinite(float(lower)) else None
    except Exception:
        lower = None
    try:
        upper = float(upper) if upper is not None and math.isfinite(float(upper)) else None
    except Exception:
        upper = None
    relative_gap = (abs(upper-lower) / max(abs(upper), 1e-12)
                    if lower is not None and upper is not None else None)

    plan = []
    for i in range(N):
        plan.append({
            "node_index_0based": int(i), "km_marker": float(km[i]), "province": prov[i],
            "arrival_absolute_h": time_values[i], "arrival_elapsed_h": time_values[i] - depart,
            "arrival_soc_kWh": soc_values[i], "station_charge_battery_side_kWh": q_values[i],
            "soc_immediately_after_station_charge_kWh": soc_values[i] + q_values[i],
            "station_charge_duration_h": charge_duration[i], "wireless_energy_battery_side_on_next_segment_kWh": w_values[i],
            "modeled_dwell_rest_h_at_node": rest_values[i], "continuous_drive_h_state": drive_values[i],
            "next_arrival_soc_kWh": soc_values[i+1] if i < N-1 else None,
            "next_segment_energy_kWh": e_km_final * dist[i] if i < N-1 else 0.0,
            "station_charge_event": bool(q_values[i] > 1e-6), "wireless_segment_active": bool(w_values[i] > 1e-6),
        })
    return {
        "ok": True, "solver_status": status, "termination_condition": termination,
        "optimality_proven": termination.lower() == "optimal",
        "objective_UEC": uec, "UEC_pure": uec, "objective_lower_bound": lower,
        "objective_upper_bound": upper, "relative_gap_from_bounds": relative_gap,
        "wall_time_seconds": float(getattr(res.solver, "time", 0.0) or 0.0),
        "effective_solver_options": effective_options,
        "electric_time_h": travel_time_h, "deadline_duration_h": deadline_hours,
        "station_charged_kWh": q_total, "wireless_energy_batt_kWh": w_total,
        "wireless_energy_grid_kWh": w_total / eta_w if mode == "wireless" else 0.0,
        "num_model_selected_sites": float(sum(value(m.y[i]) for i in m.I)),
        "num_positive_station_charge_events": int(sum(q > 1e-6 for q in q_values)),
        "num_positive_wireless_segments": int(sum(w > 1e-6 for w in w_values)),
        "initial_soc_kWh": soc_values[0], "terminal_soc_kWh": soc_values[-1],
        "minimum_arrival_soc_kWh": min(soc_values), "maximum_arrival_soc_kWh": max(soc_values),
        "maximum_immediate_post_station_charge_kWh": max(s + q for s, q in zip(soc_values, q_values)),
        "coverage": cov, "electrified_km": total_dist * cov, "eta_wireless": eta_w,
        "toll_per_km": toll_price, "premium_unit_price": premium,
        "cost_components_yuan": cost_components,
        "all_costs_yuan": sum(cost_components.values()), "route_distance_km": total_dist,
        "battery_capacity_kWh": Cap, "minimum_soc_fraction": SOCm, "initial_soc_fraction": SOC0,
        "energy_kWh_per_km": e_km_final, "charger_power_kW": station_Pmax,
        "station_charge_efficiency": station_eta, "mode": mode,
        "plan": plan,
    }


# ==========================================
# 4. 主程序: 批量循环
# ==========================================
if __name__ == "__main__":
    start_time = time.time()
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    f_price = os.path.join(BASE_DIR, "price", "prices.csv")
    f_truck = os.path.join(BASE_DIR, "truck.json")
    routes = sorted(glob.glob(os.path.join(BASE_DIR, "route", "kml", "g*.csv")))

    if not routes: exit("未找到路线文件！")

    print(f"检测到 {len(routes)} 条路线，开始批量计算...")
    print(f"无线参数: Toll={WIRELESS_PARAMS['toll_per_km']}, Premium={WIRELESS_PARAMS['premium']}")

    prices = pd.read_csv(f_price)
    with open(f_truck, "r", encoding='utf-8') as f:
        truck = json.load(f)

    all_data = []

    for idx, rf in enumerate(routes):
        route_id = os.path.basename(rf).split(".")[0]
        print(f"[{idx + 1}/{len(routes)}] 处理路线: {route_id} ...", end="", flush=True)

        try:
            r_df = pd.read_csv(rf).sort_values("km_marker")
            T0, dist_val = calculate_diesel_time(r_df, float(truck["v_kmh"]))
        except:
            print(" -> [Error] 读取或计算T0失败")
            continue

        cnt_ok = 0
        for g in GRACE_PCT_LIST:
            limit = T0 * (1 + g / 100)

            # 1. Station
            r1 = optimize_route_toll_mode(rf, prices, truck, 'station', limit)
            if r1["ok"]:
                all_data.append({
                    "route_id": route_id, "grace_period_pct": g, "mode": "Station",
                    "UEC_pure": r1["UEC_pure"], "total_dist_km": dist_val,
                    "diesel_time_h": T0, "electric_time_h": r1["electric_time_h"],
                    "station_charged_kWh": r1["station_charged_kWh"], "num_stops": r1["num_stops"],
                    "wireless_energy_batt_kWh": 0, "toll_cost_yuan": 0, "wireless_elec_cost_yuan": 0
                })
                cnt_ok += 1
            else:
                # 记录无解行以便画图
                all_data.append({
                    "route_id": route_id, "grace_period_pct": g, "mode": "Station",
                    "UEC_pure": np.nan, "total_dist_km": dist_val,
                    "diesel_time_h": T0, "electric_time_h": np.nan,
                    "station_charged_kWh": 0, "num_stops": 0,
                    "wireless_energy_batt_kWh": 0, "toll_cost_yuan": 0, "wireless_elec_cost_yuan": 0
                })

            # 2. Wireless
            r2 = optimize_route_toll_mode(rf, prices, truck, 'wireless', limit)
            if r2["ok"]:
                all_data.append({
                    "route_id": route_id, "grace_period_pct": g, "mode": "Wireless",
                    "UEC_pure": r2["UEC_pure"], "total_dist_km": dist_val,
                    "diesel_time_h": T0, "electric_time_h": r2["electric_time_h"],
                    "station_charged_kWh": r2["station_charged_kWh"], "num_stops": r2["num_stops"],
                    "wireless_energy_batt_kWh": r2["wireless_energy_batt_kWh"],
                    "toll_cost_yuan": r2["toll_cost_yuan"], "wireless_elec_cost_yuan": r2["wireless_elec_cost_yuan"]
                })
                cnt_ok += 1
            else:
                all_data.append({
                    "route_id": route_id, "grace_period_pct": g, "mode": "Wireless",
                    "UEC_pure": np.nan, "total_dist_km": dist_val,
                    "diesel_time_h": T0, "electric_time_h": np.nan,
                    "station_charged_kWh": 0, "num_stops": 0,
                    "wireless_energy_batt_kWh": 0, "toll_cost_yuan": 0, "wireless_elec_cost_yuan": 0
                })

        print(f" -> 完成 (有效解: {cnt_ok})")

    # 保存
    out_file = "final_fig4_data_toll.csv"
    pd.DataFrame(all_data).to_csv(out_file, index=False)

    elapsed = time.time() - start_time
    print(f"\n[全部完成] 耗时 {elapsed / 60:.1f} 分钟。结果已保存至 {out_file}")
